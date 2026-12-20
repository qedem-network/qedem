#!/usr/bin/env python3
"""CoinPay button + server checks with PaymentRouterV2 (native coin and ERC-20, merchant cashback).

No node needed: the compiled contracts run on py-evm behind a tiny JSON-RPC server, and a real
browser (Playwright) clicks the buttons with a test wallet.

  CP2-01..03  the button's call data, token decimals and v2 event parsing
  CP2-04..06  Python and Node checks: accept real v2 payments, refuse wrong token, amount, invoice,
              merchant and router; v1 payments still pass
  CP2-07..08  a browser pays in the native coin and in a token (approve, then pay)
  CP2-09      the demo shop (site/pay/demo.html) in v2 mode: cashback on the button, pays in both
  CP2-10      no wallet in the browser: one clear help box (open in the wallet app on a phone,
              install a wallet on a computer), error code NO_WALLET, no second box on a second click

    pip install py-evm eth-abi eth-keys playwright
    python3 tests/coinpay_v2_test.py            # add --no-browser to skip CP2-07..08
"""
import json, os, secrets, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from eth_abi import encode, decode
from eth_utils import keccak, to_canonical_address, function_signature_to_4byte_selector as sel
from eth_keys import keys
from eth import constants
from eth.chains.base import MiningChain
from eth.db.atomic import AtomicDB
from eth.vm.forks.cancun import CancunVM
from eth.vm.spoof import SpoofTransaction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
art = lambda p: json.load(open(os.path.join(ROOT, "contracts", "build", p)))
CHAIN_ID, COIN, GP = 16180339, 10 ** 18, 10 ** 9
Chain = MiningChain.configure(__name__="CoinPayV2", vm_configuration=((0, CancunVM),), chain_id=CHAIN_ID)
sk_dep, sk_cust, sk_att, sk_merch = (keys.PrivateKey(secrets.token_bytes(32)) for _ in range(4))
addr = lambda sk: sk.public_key.to_canonical_address()
hx = lambda b: "0x" + bytes(b).hex()
genesis = {"coinbase": constants.ZERO_ADDRESS, "difficulty": 0, "gas_limit": 30_000_000, "timestamp": 1_800_000_000,
           "extra_data": b"", "nonce": b"\x00" * 8, "mix_hash": b"\x00" * 32}
chain = Chain.from_genesis(AtomicDB(), genesis, {addr(k): {"balance": 1000 * COIN, "nonce": 0, "code": b"", "storage": {}}
                                                  for k in (sk_dep, sk_cust, sk_att, sk_merch)})
lock = threading.RLock()
RECEIPTS = {}
bal = lambda a: chain.get_vm().state.get_balance(a)


def send(sk, to, value, data, gas=600_000):
    with lock:
        vm = chain.get_vm()
        tx = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(addr(sk)), gas_price=GP, gas=gas, to=to, value=value,
                                            data=data).as_signed_transaction(sk, chain_id=CHAIN_ID)
        block, receipt, comp = chain.apply_transaction(tx)
        chain.mine_block()
        RECEIPTS[hx(tx.hash)] = {"transactionHash": hx(tx.hash), "status": "0x1" if comp.is_success else "0x0",
                                 "blockNumber": hex(block.header.block_number), "gasUsed": hex(receipt.gas_used),
                                 "logs": [{"address": hx(l.address), "data": hx(l.data),
                                           "topics": ["0x" + t.to_bytes(32, "big").hex() for t in l.topics]} for l in receipt.logs]}
        return hx(tx.hash), comp


def call(to, data, frm=None):
    with lock:
        vm = chain.get_vm()
        f = frm or addr(sk_cust)
        t = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(f), gas_price=0, gas=300_000, to=to, value=0, data=data)
        return chain.get_transaction_result(SpoofTransaction(t, from_=f), chain.get_canonical_head())


def deploy(a, types=(), args=()):
    _, c = send(sk_dep, b"", 0, bytes.fromhex(a["bytecode"][2:]) + (encode(list(types), list(args)) if types else b""), gas=3_000_000)
    assert c.is_success, c.error
    return c.msg.storage_address


fn = lambda sig, types, args: sel(sig) + encode(types, args)
router = deploy(art("PaymentRouterV2.json"))
router_v1 = deploy(art("PaymentRouter.json"))
usd = deploy(art("QedemToken.json"), ("string", "string", "uint256", "address"), ("Test Dollar", "TUSD", 1_000_000 * COIN, addr(sk_cust)))
fake = deploy(art("QedemToken.json"), ("string", "string", "uint256", "address"), ("Fake Dollar", "FUSD", 1_000_000 * COIN, addr(sk_att)))
send(sk_merch, router, 0, fn("setCashback(uint16)", ["uint16"], [200]))  # the shop gives 2% back
M, R, R1, USD, FAKE = hx(addr(sk_merch)), hx(router), hx(router_v1), hx(usd), hx(fake)
NATIVE = "0x" + "0" * 40
tbal = lambda t, a: decode(["uint256"], call(t, fn("balanceOf(address)", ["address"], [a])))[0]
oid = lambda order: __import__("hashlib").sha256(order.encode()).digest()
results = {}


def node(js):
    return json.loads(subprocess.run(["node", "-e", f"const p = require({json.dumps(os.path.join(ROOT, 'site', 'pay', 'coinpay.js'))});\n" + js],
                                     capture_output=True, text=True, check=True).stdout)


# CP2-01: call data equals Solidity ABI encoding
inv = oid("order-2001")
out = node(f"""console.log(JSON.stringify({{
  n: p.encodePayNative({json.dumps(M)}, {json.dumps(hx(inv))}, 1767225600, 200),
  t: p.encodePayToken({json.dumps(USD)}, {json.dumps(M)}, {json.dumps(hx(inv))}, (20n * 10n ** 6n).toString(), 0, 200),
  a: p.encodeApprove({json.dumps(R)}, "19600000"),
  w6: p.toWei("20", 6).toString(), w18: p.toWei("0.5").toString() }}));""")
results["CP2-01 button call data (payNative, payToken, approve) equals the ABI encoding"] = \
    out["n"] == hx(fn("payNative(address,bytes32,uint64,uint16)", ["address", "bytes32", "uint64", "uint16"], [addr(sk_merch), inv, 1767225600, 200])) \
    and out["t"] == hx(fn("payToken(address,address,bytes32,uint256,uint64,uint16)", ["address", "address", "bytes32", "uint256", "uint64", "uint16"],
                          [usd, addr(sk_merch), inv, 20 * 10 ** 6, 0, 200])) \
    and out["a"] == hx(fn("approve(address,uint256)", ["address", "uint256"], [router, 19_600_000]))
results["CP2-02 amounts use the token's decimals (20 with 6 decimals = 20,000,000)"] = out["w6"] == "20000000" and out["w18"] == str(COIN // 2)

# real payments for the checks: native with cashback, token with cashback, a fake token, and v1
txn, c1 = send(sk_cust, router, 10 * COIN, fn("payNative(address,bytes32,uint64,uint16)", ["address", "bytes32", "uint64", "uint16"],
                                              [addr(sk_merch), oid("order-2100"), 0, 200]))
send(sk_cust, usd, 0, fn("approve(address,uint256)", ["address", "uint256"], [router, 100 * COIN]))
txt, c2 = send(sk_cust, router, 0, fn("payToken(address,address,bytes32,uint256,uint64,uint16)", ["address", "address", "bytes32", "uint256", "uint64", "uint16"],
                                      [usd, addr(sk_merch), oid("order-2200"), 100 * COIN, 0, 200]))
send(sk_att, fake, 0, fn("approve(address,uint256)", ["address", "uint256"], [router, 100 * COIN]))
txf, c3 = send(sk_att, router, 0, fn("payToken(address,address,bytes32,uint256,uint64,uint16)", ["address", "address", "bytes32", "uint256", "uint64", "uint16"],
                                     [fake, addr(sk_merch), oid("order-2300"), 100 * COIN, 0, 0]))
tx1, c4 = send(sk_cust, router_v1, 7 * COIN, fn("pay(address,bytes32,uint64)", ["address", "bytes32", "uint64"], [addr(sk_merch), oid("order-2400"), 0]))
assert c1.is_success and c2.is_success and c3.is_success and c4.is_success

out = node(f"console.log(JSON.stringify(((h) => h && {{...h, amountWei: h.amountWei.toString(), cashbackWei: h.cashbackWei.toString()}})"
           f"(p.findPaid({json.dumps(RECEIPTS[txt])}, {json.dumps(R)}, {json.dumps(M)}, {json.dumps(hx(oid('order-2200')))}))));")
results["CP2-03 the button reads the v2 event: payer, token, amount, cashback"] = out["payer"] == hx(addr(sk_cust)) \
    and out["token"] == USD and out["amountWei"] == str(100 * COIN) and out["cashbackWei"] == str(2 * COIN)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/v2.html"):
            body = f"""<!doctype html><meta charset="utf-8"><title>v2 shop</title>
<script src="coinpay.js" data-router="{R}" data-router-version="2" data-rpc="/rpc"></script>
<button id="native" data-coinpay data-merchant="{M}" data-amount="12.5" data-order="order-2500">Pay 12.5 QDM</button>
<button id="token" data-coinpay data-token="{USD}" data-merchant="{M}" data-amount="40" data-order="order-2600">Pay 40 TUSD</button>
<pre id="result"></pre>
<script>document.addEventListener("coinpay:paid", e => {{ const r = document.getElementById("result");
  r.textContent += JSON.stringify(e.detail) + "\\n"; r.className = "ok" + r.textContent.split("\\n").length; }});
document.addEventListener("coinpay:error", e => {{ document.getElementById("result").textContent += "ERROR " + e.detail.message + "\\n"; }});</script>""".encode()
            self.send_response(200); self.send_header("content-type", "text/html"); self.end_headers(); self.wfile.write(body); return
        f = os.path.join(ROOT, "site", "pay", os.path.basename(self.path.split("?")[0]))
        if not os.path.exists(f):
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("content-type", "text/html" if f.endswith(".html") else "application/javascript"); self.end_headers()
        self.wfile.write(open(f, "rb").read())

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["content-length"])))
        m, params = req["method"], req.get("params", [])
        res = None
        if m == "eth_chainId":
            res = hex(CHAIN_ID)
        elif m in ("eth_requestAccounts", "eth_accounts"):
            res = [hx(addr(sk_cust))]
        elif m == "eth_call":
            res = hx(call(to_canonical_address(params[0]["to"]), bytes.fromhex(params[0]["data"][2:])))
        elif m == "eth_estimateGas":
            res = hex(250_000)
        elif m == "eth_sendTransaction":
            t = params[0]
            GAS_SEEN.append(int(t.get("gas", "0x0"), 16))
            res, _ = send(sk_cust, to_canonical_address(t["to"]), int(t.get("value", "0x0"), 16), bytes.fromhex(t["data"][2:]))
        elif m == "eth_getTransactionReceipt":
            res = RECEIPTS.get(params[0])
        body = json.dumps({"jsonrpc": "2.0", "id": req.get("id"), "result": res}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(body)


GAS_SEEN = []
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
RPC = f"http://127.0.0.1:{srv.server_address[1]}"
sys.path.insert(0, os.path.join(ROOT, "tools", "pay"))
from verify import verify_payment  # noqa: E402

v = lambda tx, order, amount, **k: verify_payment(RPC, k.pop("router", R), k.pop("merchant", M), tx, order=order, amount=amount, **k)
rn, rt = v(txn, "order-2100", "10"), v(txt, "order-2200", "100", token=USD)
results["CP2-04 Python check accepts v2 payments and reports cashback and what the shop received"] = \
    rn["ok"] and rn["cashbackWei"] == str(COIN // 5) and rn["receivedWei"] == str(98 * COIN // 10) \
    and rt["ok"] and rt["token"] == USD and rt["receivedWei"] == str(98 * COIN)
bad = [v(txt, "order-2200", "100"),                         # expects the native coin, was paid in a token
       v(txf, "order-2300", "100", token=USD),              # someone paid with a fake token of the same amount
       v(txn, "order-2100", "10.01"), v(txn, "order-9999", "10"),
       v(txn, "order-2100", "10", merchant=hx(addr(sk_att))), v(txn, "order-2100", "10", router=hx(addr(sk_att)))]
results["CP2-05 Python check refuses: other token, fake token, amount, invoice, merchant, router; v1 still passes"] = \
    not any(b["ok"] for b in bad) and bad[1]["reason"] == "paid in another coin or token" \
    and v(tx1, "order-2400", "7", router=R1)["ok"]


def node_verify(tx, *extra):
    return subprocess.run(["node", os.path.join(ROOT, "tools", "pay", "verify.mjs"), "--rpc", RPC, "--tx", tx, *extra],
                          capture_output=True, text=True).returncode


nd = [node_verify(txn, "--router", R, "--merchant", M, "--order", "order-2100", "--amount", "10") == 0,
      node_verify(txt, "--router", R, "--merchant", M, "--order", "order-2200", "--amount", "100", "--token", USD) == 0,
      node_verify(txt, "--router", R, "--merchant", M, "--order", "order-2200", "--amount", "100") == 1,
      node_verify(txf, "--router", R, "--merchant", M, "--order", "order-2300", "--amount", "100", "--token", USD) == 1,
      node_verify(txn, "--router", R, "--merchant", M, "--order", "order-2100", "--amount", "10.01") == 1,
      node_verify(tx1, "--router", R1, "--merchant", M, "--order", "order-2400", "--amount", "7") == 0]
results["CP2-06 Node check: the same accepts and refusals"] = all(nd)

if "--no-browser" not in sys.argv:
    from playwright.sync_api import sync_playwright
    mock = """window.ethereum = { request: async ({method, params}) => {
      const r = await fetch('/rpc', {method: 'POST', headers: {'content-type': 'application/json'},
        body: JSON.stringify({jsonrpc: '2.0', id: 1, method, params: params || []})});
      return (await r.json()).result; }};"""
    exe = "/usr/bin/google-chrome" if os.path.exists("/usr/bin/google-chrome") else None
    b_m, b_t = bal(addr(sk_merch)), tbal(usd, addr(sk_merch))
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = br.new_page()
        page.add_init_script(mock)
        page.goto(f"{RPC}/v2.html")
        page.wait_for_function("document.getElementById('native').textContent.includes('% back')", timeout=10000)
        label = page.inner_text("#native")
        page.click("#native")
        page.wait_for_selector("#result.ok2", timeout=20000)
        page.click("#token")
        page.wait_for_selector("#result.ok3", timeout=20000)
        lines = [json.loads(x) for x in page.inner_text("#result").strip().split("\n") if x.startswith("{")]
        page.screenshot(path=os.path.join(os.environ.get("PAY_SHOT_DIR", "/tmp"), "coinpay-v2.png"), full_page=True)
        n, t = lines[0], lines[1]
        allowance = lambda: decode(["uint256"], call(usd, fn("allowance(address,address)", ["address", "address"], [addr(sk_cust), router])))[0]
        results["CP2-07 browser, native coin: button shows '2% back', shop +12.25, customer got 0.25 back, check passes"] = \
            "2% back" in label and bal(addr(sk_merch)) - b_m == 1225 * COIN // 100 and n["cashbackWei"] == str(COIN // 4) \
            and v(n["txHash"], "order-2500", "12.5")["ok"] and all(0 < g < 1_000_000 for g in GAS_SEEN)
        results["CP2-08 browser, token: approve exactly the shop's share, then pay; shop +39.2, nothing left approved"] = \
            tbal(usd, addr(sk_merch)) - b_t == 392 * COIN // 10 and t["token"].lower() == USD.lower() \
            and allowance() == 0 and v(t["txHash"], "order-2600", "40", token=USD)["ok"]

        # CP2-09: the real demo shop page in v2 mode
        b_m, b_t = bal(addr(sk_merch)), tbal(usd, addr(sk_merch))
        page = br.new_page()
        page.add_init_script(mock)
        page.goto(f"{RPC}/demo.html?router={R}&version=2&rpc=/rpc&merchant={M}&token={USD}&symbol=TUSD")
        page.wait_for_function("document.getElementById('buy').textContent.includes('% back')", timeout=10000)
        labels = page.inner_text("#buy"), page.inner_text("#buyToken")
        page.click("#buy")
        page.wait_for_selector("#result.ok", timeout=20000)
        first = page.inner_text("#result")
        page.evaluate("document.getElementById('result').className = ''")
        page.click("#buyToken")
        page.wait_for_selector("#result.ok", timeout=20000)
        page.screenshot(path=os.path.join(os.environ.get("PAY_SHOT_DIR", "/tmp"), "coinpay-demo-v2.png"), full_page=True)
        results["CP2-09 demo shop (v2): both buttons show '2% back', QDM and token payments land, customer sees the QDM cashback"] = \
            all("2% back" in x for x in labels) and "You got 0.25 QDM back" in first \
            and bal(addr(sk_merch)) - b_m == 1225 * COIN // 100 and tbal(usd, addr(sk_merch)) - b_t == 196 * COIN // 10 \
            and allowance() == 0

        # CP2-10: a browser with no wallet (no mock), on a computer and on a phone
        seen = {}
        for kind, ua in (("computer", None),
                         ("phone", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148")):
            ctx = br.new_context(user_agent=ua) if ua else br.new_context()
            pg = ctx.new_page()
            pg.goto(f"{RPC}/demo.html?router={R}&version=2&rpc=/rpc&merchant={M}")
            pg.evaluate("window.__codes = []; document.addEventListener('coinpay:error', e => window.__codes.push(e.detail.code))")
            pg.click("#buy"); pg.wait_for_selector(".coinpay-help", timeout=5000)
            pg.click("#buy"); pg.wait_for_timeout(500)
            seen[kind] = {"boxes": pg.locator(".coinpay-help").count(), "text": pg.inner_text(".coinpay-help"),
                          "links": pg.eval_on_selector_all(".coinpay-help a", "as => as.map(a => a.href)"),
                          "codes": pg.evaluate("window.__codes"), "result": pg.inner_text("#result").strip(),
                          "enabled": pg.is_enabled("#buy")}
            ctx.close()
        c, ph = seen["computer"], seen["phone"]
        results["CP2-10 no wallet: one help box (install on a computer, open in the wallet app on a phone), code NO_WALLET"] = \
            c["boxes"] == 1 and ph["boxes"] == 1 and c["codes"] == ["NO_WALLET"] * 2 and ph["codes"] == ["NO_WALLET"] * 2 \
            and c["text"].startswith("To pay, you need a wallet.") and any("metamask.io/download" in h for h in c["links"]) \
            and ph["text"].startswith("To pay, you need a wallet app.") and ph["links"][0].startswith("https://metamask.app.link/dapp/") \
            and "demo.html" in ph["links"][0] and c["result"] == "" and ph["result"] == "" and c["enabled"] and ph["enabled"]
        if not results["CP2-10 no wallet: one help box (install on a computer, open in the wallet app on a phone), code NO_WALLET"]:
            print(json.dumps(seen, indent=1))
        br.close()

srv.shutdown()
for k, ok in results.items():
    print(("PASS " if ok else "FAIL ") + k)
print(f"{sum(results.values())}/{len(results)} passed")
sys.exit(0 if all(results.values()) else 1)
