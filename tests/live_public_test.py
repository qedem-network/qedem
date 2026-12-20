#!/usr/bin/env python3
"""End-to-end test of the PUBLIC testnet endpoints, as a brand-new user would use them.

  PUB-01  rpc.qedem.net answers: chain id 16180339, blocks moving, Comet RPC and REST up
  PUB-02  the RPC refuses what must stay private: unsafe/dial routes, personal_/debug_
  PUB-03  the faucet gives a fresh address 10 QDM, and refuses a second claim
  PUB-04  that address creates a token (QedemToken, the token page's contract) through
          the public RPC, with a fee paid in QDM
  PUB-05  the token reads back correctly and can be sent on
  PUB-06  the rate limit answers 429 to a burst, and the RPC keeps working afterwards
  PUB-07  the EVM websocket (/ws) and the Comet websocket (/comet/websocket) upgrade and answer
          (runs before PUB-06 so the burst does not rate-limit it)

    pip install eth-account eth-abi
    python3 tests/live_public_test.py [--base http://...] [--resolve 192.0.2.50]

--resolve sends every request to that IP with the right Host header, for testing
before DNS points at the server. Writes nothing secret: the test account is new and random.
"""
import argparse, json, os, secrets, sys, time, urllib.error, urllib.request
from eth_abi import encode, decode
from eth_account import Account
from eth_utils import to_checksum_address

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = json.load(open(os.path.join(ROOT, "contracts", "build", "QedemToken.json")))
ap = argparse.ArgumentParser()
ap.add_argument("--scheme", default="https")
ap.add_argument("--resolve", help="IP to send requests to (before DNS)")
a = ap.parse_args()
UNIT = 10 ** 18
results, notes = {}, []


def url(host, path=""):
    if a.resolve:
        return f"{a.scheme}://{a.resolve}{path}", {"Host": host}
    return f"{a.scheme}://{host}{path}", {}


def http(host, path="/", body=None, method=None):
    u, h = url(host, path)
    data = json.dumps(body).encode() if body is not None else None
    h = {**h, "Content-Type": "application/json", "User-Agent": "qedem-live-test"}
    req = urllib.request.Request(u, data=data, headers=h, method=method or ("POST" if data else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


rid = 0


def rpc(method, params=()):
    global rid
    rid += 1
    code, body = http("rpc.qedem.net", "/", {"jsonrpc": "2.0", "id": rid, "method": method, "params": list(params)})
    j = json.loads(body)
    if "error" in j:
        raise RuntimeError(j["error"])
    return j["result"]


def check(k, ok, note=""):
    results[k] = results.get(k, True) and bool(ok)
    print(("  ok  " if ok else "  FAIL ") + k + (f"  [{note}]" if note else ""))
    if note:
        notes.append(f"{k}: {note}")


def ws_rpc(host, path, method, params):
    """One JSON-RPC call over a websocket, standard library only. Returns (status line, reply or None)."""
    import base64, socket, ssl, struct
    s = socket.create_connection((a.resolve or host, 443 if a.scheme == "https" else 80), 15)
    if a.scheme == "https":
        s = ssl.create_default_context().wrap_socket(s, server_hostname=host)
    s.settimeout(15)
    s.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            break
        buf += chunk
    head, _, buf = buf.partition(b"\r\n\r\n")
    status = head.split(b"\r\n")[0].decode()
    if " 101 " not in status:
        return status, None
    msg = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    mask = os.urandom(4)
    size = bytes([0x80 | len(msg)]) if len(msg) < 126 else bytes([0x80 | 126]) + struct.pack(">H", len(msg))
    s.sendall(b"\x81" + size + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(msg)))

    def take(n):
        nonlocal buf
        while len(buf) < n:
            chunk = s.recv(4096)
            if not chunk:
                raise OSError("websocket closed")
            buf += chunk
        out, buf = buf[:n], buf[n:]
        return out
    n = take(2)[1] & 0x7F
    n = struct.unpack(">H", take(2))[0] if n == 126 else n
    reply = json.loads(take(n))
    s.close()
    return status, reply


def wait_receipt(h, secs=60):
    for _ in range(secs):
        r = rpc("eth_getTransactionReceipt", [h])
        if r:
            return r
        time.sleep(1)
    return None


def send_tx(acct, to, data, value=0, gas=None):
    nonce = int(rpc("eth_getTransactionCount", [acct.address, "pending"]), 16)
    base = int(rpc("eth_getBlockByNumber", ["latest", False])["baseFeePerGas"], 16)
    tx = {"chainId": 16180339, "nonce": nonce, "to": to_checksum_address(to) if to else None, "value": value, "data": data, "type": 2,
          "maxFeePerGas": base * 2, "maxPriorityFeePerGas": 0}
    tx["gas"] = gas or int(int(rpc("eth_estimateGas", [{"from": acct.address, "to": to, "data": data, "value": hex(value)}]), 16) * 1.3)
    if to is None:
        tx.pop("to")
    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    return rpc("eth_sendRawTransaction", ["0x" + raw.hex().removeprefix("0x")])


def eth_call(to, sig_hex, args_types=(), args=()):
    return rpc("eth_call", [{"to": to, "data": sig_hex + encode(list(args_types), list(args)).hex()}, "latest"])


# ---- PUB-01 ----
chain = int(rpc("eth_chainId"), 16)
h1 = int(rpc("eth_blockNumber"), 16); time.sleep(4); h2 = int(rpc("eth_blockNumber"), 16)
_, st = http("rpc.qedem.net", "/comet/status")
st = json.loads(st)["result"]
_, ni = http("rpc.qedem.net", "/rest/cosmos/base/tendermint/v1beta1/node_info")
check("PUB-01 public RPC up, chain 16180339, blocks moving", chain == 16180339 and h2 > h1, f"height {h2}, +{h2 - h1} blocks in 4 s")
check("PUB-01 Comet RPC and REST up, node synced", st["sync_info"]["catching_up"] is False
      and json.loads(ni)["default_node_info"]["network"] == st["node_info"]["network"], st["node_info"]["network"])

# ---- PUB-02 ----
c1, _ = http("rpc.qedem.net", "/comet/unsafe_flush_mempool")
c2, _ = http("rpc.qedem.net", "/comet/dial_seeds")
bad = []
for m in ("personal_listAccounts", "debug_traceBlockByNumber", "admin_peers", "miner_start", "txpool_content"):
    try:
        rpc(m, ["0x1"] if m.startswith("debug") else [])
        bad.append(m)
    except RuntimeError:
        pass
check("PUB-02 private routes and namespaces refused", c1 == 403 and c2 == 403 and not bad, ",".join(bad))

# ---- PUB-03 ----
user = Account.create(secrets.token_hex(32))
code, body = http("faucet.qedem.net", "/api/claim", {"address": user.address})
j = json.loads(body)
bal = 0
for _ in range(30):
    bal = int(rpc("eth_getBalance", [user.address, "latest"]), 16)
    if bal:
        break
    time.sleep(1)
check("PUB-03 faucet sends 10 QDM to a fresh address", code == 200 and j.get("ok") and bal == 10 * UNIT, j.get("message", ""))
code2, body2 = http("faucet.qedem.net", "/api/claim", {"address": user.address})
check("PUB-03 second claim for the same address is refused", code2 == 429, json.loads(body2).get("message", ""))
code3, _ = http("faucet.qedem.net", "/api/claim", {"address": "0x123"})
check("PUB-03 invalid address refused", code3 == 400)

# ---- PUB-04 ----
name, sym, supply = "Live Test " + secrets.token_hex(2), "LT" + secrets.token_hex(2).upper(), 1_000_000 * UNIT
data = TOKEN["bytecode"] + encode(["string", "string", "uint256", "address"], [name, sym, supply, user.address]).hex()
txh = send_tx(user, None, data)
rc = wait_receipt(txh)
token = rc and rc.get("contractAddress")
fee = int(rc["gasUsed"], 16) * int(rc["effectiveGasPrice"], 16) if rc else 0
check("PUB-04 a new user creates a token through the public RPC", rc and rc["status"] == "0x1" and token,
      f"{sym} at {token}, gas {int(rc['gasUsed'], 16) if rc else '-'}, fee {fee / UNIT:.6f} QDM, tx {txh}")

# ---- PUB-05 ----
if token:
    nm = decode(["string"], bytes.fromhex(eth_call(token, "0x06fdde03")[2:]))[0]
    sy = decode(["string"], bytes.fromhex(eth_call(token, "0x95d89b41")[2:]))[0]
    ts = int(eth_call(token, "0x18160ddd"), 16)
    mine = int(eth_call(token, "0x70a08231", ["address"], [user.address]), 16)
    check("PUB-05 token reads back: name, symbol, supply, owner balance", (nm, sy, ts, mine) == (name, sym, supply, supply))
    friend = Account.create().address
    t2 = send_tx(user, token, "0xa9059cbb" + encode(["address", "uint256"], [friend, 1234 * UNIT]).hex())
    r2 = wait_receipt(t2)
    fb = int(eth_call(token, "0x70a08231", ["address"], [friend]), 16)
    check("PUB-05 token transfer through the public RPC", r2 and r2["status"] == "0x1" and fb == 1234 * UNIT, f"tx {t2}")
    print(f"  token {token}  create tx {txh}  transfer tx {t2}  user {user.address}")

# ---- PUB-07 (before PUB-06: the websocket shares the RPC rate limit) ----
try:
    st1, r1 = ws_rpc("rpc.qedem.net", "/ws", "eth_chainId", [])
    st2, r2 = ws_rpc("rpc.qedem.net", "/comet/websocket", "status", {})
except OSError as e:
    st1 = st2 = str(e); r1 = r2 = None
check("PUB-07 EVM websocket /ws answers eth_chainId 16180339", r1 and int(r1.get("result", "0x0"), 16) == 16180339, st1)
check("PUB-07 Comet websocket answers status for the right chain", r2 and r2["result"]["node_info"]["network"] == st["node_info"]["network"], st2)

# ---- PUB-06 ----
import concurrent.futures as cf
with cf.ThreadPoolExecutor(40) as ex:
    codes = list(ex.map(lambda _: http("rpc.qedem.net", "/", {"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []})[0], range(160)))
time.sleep(3)
after = int(rpc("eth_blockNumber"), 16)
check("PUB-06 burst gets 429s, RPC still answers after", codes.count(429) > 0 and after >= h2,
      f"{codes.count(200)} x 200, {codes.count(429)} x 429")

print()
for k, v in results.items():
    print(("PASS " if v else "FAIL ") + k)
sys.exit(0 if all(results.values()) else 1)
