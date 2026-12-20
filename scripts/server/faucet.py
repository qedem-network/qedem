#!/usr/bin/env python3
"""Qedem testnet faucet. Python standard library only; runs as the `ownership` user.

Listens on 127.0.0.1 (nginx is the public front door and sets X-Real-IP):
  GET  /api/info              {"amount", "symbol", "balance", "chain_id", "evm_chain_id", "address"}
  POST /api/claim {"address"} sends AMOUNT QDM to a 0x... or cosmos1... address

Rules (all limits survive a restart: state.json in the faucet home):
  - one claim per address per 24 hours
  - at most IP_LIMIT claims per IP per 24 hours; IPs are kept only as salted hashes
  - at most DAILY_CAP QDM a day in total
  - one send at a time, with the account sequence tracked here, so claims in the
    same block never collide

The coins are testnet coins with no value. The key is in a TEST keyring on this
server only (FAUCET_HOME); refill it from the devnet reserve with node.sh send.
"""
import hashlib, hmac, json, os, re, secrets, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.environ.get("FAUCET_BIN", "/opt/ownership-network/bin/ownershipd-pq")
HOME = os.environ.get("FAUCET_HOME", "/opt/ownership-network/data/faucet")
NODE = os.environ.get("FAUCET_NODE", "tcp://127.0.0.1:26667")
REST = os.environ.get("FAUCET_REST", "http://127.0.0.1:1327")
CHAIN_ID = os.environ.get("CHAIN_ID", "qedem-testnet-1")
EVM_CHAIN_ID = int(os.environ.get("EVM_CHAIN_ID", "16180339"))
DENOM = os.environ.get("DENOM", "aqdm")
PREFIX = os.environ.get("BECH32_PREFIX", "cosmos")
AMOUNT = int(os.environ.get("FAUCET_AMOUNT", "10"))          # whole QDM per claim
DAILY_CAP = int(os.environ.get("FAUCET_DAILY_CAP", "5000"))  # whole QDM per day, all claims
IP_LIMIT = int(os.environ.get("FAUCET_IP_LIMIT", "3"))
GAS_PRICE = os.environ.get("GAS_PRICE", "10000000000")
PORT = int(os.environ.get("FAUCET_PORT", "8090"))
DAY = 86400
UNIT = 10 ** 18
STATE = os.path.join(HOME, "state.json")
KR = ["--keyring-backend", "test", "--home", HOME]

# ---- bech32 (BIP-173), for turning a 0x address into the same account's cosmos1 address ----
CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _polymod(values):
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        b = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if ((b >> i) & 1) else 0
    return chk


def _hrp_expand(hrp):
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data, frombits, tobits, pad=True):
    acc = bits = 0
    ret, maxv = [], (1 << tobits) - 1
    for value in data:
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad and bits:
        ret.append((acc << (tobits - bits)) & maxv)
    elif not pad and (bits >= frombits or ((acc << (tobits - bits)) & maxv)):
        return None
    return ret


def bech32_encode(hrp, raw20):
    data = _convertbits(raw20, 8, 5)
    pm = _polymod(_hrp_expand(hrp) + data + [0] * 6) ^ 1
    return hrp + "1" + "".join(CHARSET[d] for d in data + [(pm >> 5 * (5 - i)) & 31 for i in range(6)])


def bech32_decode(s):
    s = s.lower()
    if not re.fullmatch(r"[a-z0-9]+1[" + CHARSET + r"]{6,}", s):
        return None, None
    hrp, d = s.rsplit("1", 1)
    data = [CHARSET.find(c) for c in d]
    if _polymod(_hrp_expand(hrp) + data) != 1:
        return None, None
    raw = _convertbits(data[:-6], 5, 8, False)
    return hrp, bytes(raw) if raw is not None else None


def to_cosmos(address):
    """Return (cosmos1..., 0x...) for a 0x or bech32 account address, or (None, None)."""
    a = address.strip()
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", a):
        raw = bytes.fromhex(a[2:])
    else:
        hrp, raw = bech32_decode(a)
        if hrp != PREFIX or raw is None or len(raw) != 20:
            return None, None
    if raw == b"\x00" * 20:
        return None, None
    return bech32_encode(PREFIX, raw), "0x" + raw.hex()


# ---- state ------------------------------------------------------------------------------------
lock = threading.Lock()
state = {"salt": secrets.token_hex(16), "addr": {}, "ip": {}, "day": "", "sent_today": 0}
if os.path.exists(STATE):
    try:
        state.update(json.load(open(STATE)))
    except Exception:
        pass


def save():
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


def prune(now):
    state["addr"] = {k: t for k, t in state["addr"].items() if now - t < DAY}
    state["ip"] = {k: [t for t in ts if now - t < DAY] for k, ts in state["ip"].items()}
    state["ip"] = {k: ts for k, ts in state["ip"].items() if ts}
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    if state["day"] != today:
        state["day"], state["sent_today"] = today, 0


def ip_key(ip):
    return hmac.new(state["salt"].encode(), ip.encode(), hashlib.sha256).hexdigest()[:24]


# ---- chain ------------------------------------------------------------------------------------
def run(args, timeout=30):
    p = subprocess.run([BIN] + args, capture_output=True, text=True, timeout=timeout, cwd=HOME)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


FAUCET_ADDR = None


def faucet_address():
    global FAUCET_ADDR
    if not FAUCET_ADDR:
        rc, out, err = run(["keys", "show", "faucet", "-a"] + KR)
        if rc != 0:
            raise RuntimeError("faucet key missing: " + err[-200:])
        FAUCET_ADDR = out
    return FAUCET_ADDR


def rest(path):
    with urllib.request.urlopen(REST + path, timeout=5) as r:
        return json.load(r)


def balance():
    b = rest(f"/cosmos/bank/v1beta1/balances/{faucet_address()}/by_denom?denom={DENOM}")
    return int(b["balance"]["amount"])


seq = {"account_number": None, "sequence": None}


def load_sequence():
    acc = rest(f"/cosmos/auth/v1beta1/accounts/{faucet_address()}")["account"]
    base = acc.get("base_account", acc)
    seq["account_number"], seq["sequence"] = int(base["account_number"]), int(base.get("sequence", 0))


def send(to_cosmos_addr):
    """Broadcast one bank send. Returns the tx hash or raises."""
    for attempt in range(2):
        if seq["sequence"] is None:
            load_sequence()
        rc, out, err = run(["tx", "bank", "send", "faucet", to_cosmos_addr, f"{AMOUNT * UNIT}{DENOM}",
                            "--chain-id", CHAIN_ID, "--node", NODE, "--gas", "200000",
                            "--gas-prices", f"{GAS_PRICE}{DENOM}", "--account-number", str(seq["account_number"]),
                            "--sequence", str(seq["sequence"]), "--broadcast-mode", "sync", "-y", "-o", "json"] + KR)
        try:
            r = json.loads(out)
        except Exception:
            r = {"code": -1, "raw_log": (err or out)[-300:]}
        if r.get("code") == 0 and r.get("txhash"):
            seq["sequence"] += 1
            return r["txhash"]
        seq["sequence"] = None  # wrong sequence or other error: reload once and retry
        if "sequence" not in str(r.get("raw_log", "")) or attempt:
            raise RuntimeError(str(r.get("raw_log", "send failed"))[:300])
    raise RuntimeError("send failed")


# ---- HTTP -------------------------------------------------------------------------------------
class H(BaseHTTPRequestHandler):
    server_version = "qedem-faucet"

    def log_message(self, fmt, *args):  # no IPs or addresses in the logs
        pass

    def reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] != "/api/info":
            return self.reply(404, {"ok": False, "message": "not found"})
        try:
            bal = balance() // UNIT
        except Exception:
            bal = None
        self.reply(200, {"ok": True, "amount": AMOUNT, "symbol": "QDM", "balance": bal, "chain_id": CHAIN_ID,
                         "evm_chain_id": EVM_CHAIN_ID, "per_address_hours": 24, "address": FAUCET_ADDR})

    def do_POST(self):
        if self.path != "/api/claim":
            return self.reply(404, {"ok": False, "message": "not found"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 2048:
                raise ValueError
            body = json.loads(self.rfile.read(n) or b"{}")
            address = str(body.get("address", ""))[:100]
        except Exception:
            return self.reply(400, {"ok": False, "message": "Send JSON: {\"address\": \"0x...\"}"})
        cosmos, evm = to_cosmos(address)
        if not cosmos:
            return self.reply(400, {"ok": False, "message": "That is not a valid address. Use your 0x... wallet address."})
        ip = self.headers.get("X-Real-IP") or self.client_address[0]
        with lock:
            now = time.time()
            prune(now)
            key, ipk = evm.lower(), ip_key(ip)
            if key in state["addr"]:
                left = int((DAY - (now - state["addr"][key])) / 3600) + 1
                return self.reply(429, {"ok": False, "message": f"This address already got QDM. Try again in about {left} hours."})
            if len(state["ip"].get(ipk, [])) >= IP_LIMIT:
                return self.reply(429, {"ok": False, "message": "Too many requests from your connection today. Try again tomorrow."})
            if state["sent_today"] + AMOUNT > DAILY_CAP:
                return self.reply(429, {"ok": False, "message": "The faucet reached today's limit. Try again tomorrow."})
            try:
                txhash = send(cosmos)
            except Exception as e:
                return self.reply(503, {"ok": False, "message": "The faucet could not send right now. Please try again in a minute.",
                                        "detail": str(e)[:200]})
            state["addr"][key] = now
            state["ip"].setdefault(ipk, []).append(now)
            state["sent_today"] += AMOUNT
            save()
        self.reply(200, {"ok": True, "message": f"Sent {AMOUNT} QDM to {evm}. It arrives in a few seconds.",
                         "txhash": txhash, "address": evm, "cosmos_address": cosmos})


if __name__ == "__main__":
    os.makedirs(HOME, exist_ok=True)
    try:
        faucet_address()
    except Exception as e:
        print("warning:", e)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
