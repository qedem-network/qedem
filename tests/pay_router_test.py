#!/usr/bin/env python3
"""End-to-end test of CoinPay: contract, checkout button, and server checks.

No node needed. Runs the real compiled PaymentRouter on py-evm (Cancun rules),
serves the demo shop and a tiny JSON-RPC endpoint backed by that EVM, then:

  PAY-01..09  contract rules (forwarding, events, double pay, griefing,
              expiry, bad input, a merchant that cannot receive, refunds)
  PAY-10      the button's call data equals Solidity's ABI encoding
  PAY-11..12  the server checks (Node and Python) accept a real payment and
              reject wrong amount, invoice, merchant and router
  PAY-13      a browser clicks "Pay" on the demo shop and the shop gets paid

    pip install py-evm eth-abi eth-keys playwright
    python3 tests/pay_router_test.py            # add --no-browser to skip PAY-13
"""
import json, os, secrets, subprocess, sys, threading, hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from eth_abi import encode
from eth_utils import keccak, to_canonical_address, function_signature_to_4byte_selector as sel
from eth_keys import keys
from eth import constants
from eth.chains.base import MiningChain
from eth.db.atomic import AtomicDB
from eth.vm.forks.cancun import CancunVM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = json.load(open(os.path.join(ROOT, "contracts", "build", "PaymentRouter.json")))
CHAIN_ID = 16180339
COIN = 10 ** 18
Chain = MiningChain.configure(__name__="PayChain", vm_configuration=((0, CancunVM),), chain_id=CHAIN_ID)

sk_deployer, sk_customer, sk_attacker, sk_merchant = (keys.PrivateKey(secrets.token_bytes(32)) for _ in range(4))
addr = lambda sk: sk.public_key.to_canonical_address()
merchant = addr(sk_merchant)
genesis = {"coinbase": constants.ZERO_ADDRESS, "difficulty": 0, "gas_limit": 30_000_000, "timestamp": 1_800_000_000,
           "extra_data": b"", "nonce": b"\x00" * 8, "mix_hash": b"\x00" * 32}
state = {addr(k): {"balance": 1000 * COIN, "nonce": 0, "code": b"", "storage": {}} for k in (sk_deployer, sk_customer, sk_attacker, sk_merchant)}
chain = Chain.from_genesis(AtomicDB(), genesis, state)
lock = threading.Lock()
RECEIPTS = {}
bal = lambda a: chain.get_vm().state.get_balance(a)
hx = lambda b: "0x" + b.hex()


def send(sk, to, value, data, gas=500_000):
    with lock:
        sender = addr(sk)
        vm = chain.get_vm()
        tx = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(sender), gas_price=10 ** 9, gas=gas, to=to,
                                            value=value, data=data).as_signed_transaction(sk, chain_id=CHAIN_ID)
        block, receipt, comp = chain.apply_transaction(tx)
        chain.mine_block()
        RECEIPTS[hx(tx.hash)] = {
            "transactionHash": hx(tx.hash), "status": "0x1" if comp.is_success else "0x0",
            "blockNumber": hex(block.header.block_number), "gasUsed": hex(receipt.gas_used),
            "logs": [{"address": hx(l.address), "topics": ["0x" + t.to_bytes(32, "big").hex() for t in l.topics],
                      "data": hx(l.data)} for l in receipt.logs],
        }
        return hx(tx.hash), receipt, comp


# deploy
_, _, comp = send(sk_deployer, b"", 0, bytes.fromhex(ART["bytecode"][2:]), gas=2_000_000)
assert comp.is_success, comp.error
router = comp.msg.storage_address
print("router", hx(router))


def pay_data(m, inv, exp=0):
    return sel("pay(address,bytes32,uint64)") + encode(["address", "bytes32", "uint64"], [m, inv, exp])


def order_id(order):
    return hashlib.sha256(order.encode()).digest()


PAID = keccak(text="Paid(address,bytes32,address,uint256)")
results = {}

# PAY-01/02/03: payment is forwarded in full, router keeps nothing, event and isPaid are right
inv = order_id("order-1")
before = bal(merchant)
txh, rc, c = send(sk_customer, router, 12 * COIN + COIN // 2, pay_data(merchant, inv))
results["PAY-01 merchant receives the full amount, router keeps 0"] = c.is_success and bal(merchant) - before == 12.5 * COIN and bal(router) == 0
lg = rc.logs[0] if rc.logs else None
results["PAY-02 Paid event: merchant, invoice, payer, amount"] = bool(lg) and lg.topics[0] == int.from_bytes(PAID, "big") \
    and lg.topics[1] == int.from_bytes(merchant, "big") and lg.topics[2] == int.from_bytes(inv, "big") \
    and lg.topics[3] == int.from_bytes(addr(sk_customer), "big") and int.from_bytes(lg.data, "big") == 12.5 * COIN
q = chain.get_transaction_result(__import__("eth").vm.spoof.SpoofTransaction(
    chain.get_vm().create_unsigned_transaction(nonce=chain.get_vm().state.get_nonce(addr(sk_customer)), gas_price=0, gas=100_000, to=router, value=0,
        data=sel("isPaid(address,bytes32,uint256)") + encode(["address", "bytes32", "uint256"], [merchant, inv, int(12.5 * COIN)])),
    from_=addr(sk_customer)), chain.get_canonical_head())
results["PAY-03 isPaid() is true for that exact payment"] = int.from_bytes(q, "big") == 1

# PAY-04: paying the same invoice with the same amount again is refused, money stays with the customer
b_c, b_m = bal(addr(sk_customer)), bal(merchant)
_, rc, c = send(sk_customer, router, int(12.5 * COIN), pay_data(merchant, inv))
results["PAY-04 double payment refused, customer keeps the coins"] = (not c.is_success) and bal(merchant) == b_m \
    and b_c - bal(addr(sk_customer)) == rc.gas_used * 10 ** 9

# PAY-05: a stranger paying 1 wei against the invoice cannot block the real payment
inv5 = order_id("order-5")
send(sk_attacker, router, 1, pay_data(merchant, inv5))
_, _, c = send(sk_customer, router, 3 * COIN, pay_data(merchant, inv5))
results["PAY-05 1-wei griefing does not block the real payment"] = c.is_success

# PAY-06: an expired quote is refused
ts = chain.get_vm().state.timestamp
_, _, c = send(sk_customer, router, COIN, pay_data(merchant, order_id("order-6"), ts - 10))
_, _, c2 = send(sk_customer, router, COIN, pay_data(merchant, order_id("order-6b"), ts + 3600))
results["PAY-06 expired quote refused, valid quote accepted"] = (not c.is_success) and c2.is_success

# PAY-07: zero merchant and zero amount are refused
_, _, c = send(sk_customer, router, COIN, pay_data(b"\x00" * 20, order_id("order-7")))
_, _, c2 = send(sk_customer, router, 0, pay_data(merchant, order_id("order-7")))
results["PAY-07 zero merchant and zero amount refused"] = (not c.is_success) and (not c2.is_success)

# PAY-08: a merchant contract that cannot receive makes the whole payment revert
_, _, c = send(sk_deployer, b"", 0, bytes.fromhex("6005600c60003960056000f360006000fd"), gas=200_000)  # runtime: revert
rejecter = c.msg.storage_address
b_c = bal(addr(sk_customer))
_, rc, c = send(sk_customer, router, 2 * COIN, pay_data(rejecter, order_id("order-8")))
results["PAY-08 merchant that cannot receive: payment reverts, nothing lost"] = (not c.is_success) and bal(rejecter) == 0 \
    and bal(router) == 0 and b_c - bal(addr(sk_customer)) == rc.gas_used * 10 ** 9

# PAY-09: refund goes to the customer and is linked to the invoice
b_c = bal(addr(sk_customer))
_, rc, c = send(sk_merchant, router, COIN, sel("refund(bytes32,address)") + encode(["bytes32", "address"], [inv, addr(sk_customer)]))
results["PAY-09 refund reaches the customer, Refunded event"] = c.is_success and bal(addr(sk_customer)) - b_c == COIN \
    and rc.logs[0].topics[0] == int.from_bytes(keccak(text="Refunded(address,bytes32,address,uint256)"), "big")

# PAY-10: the button builds exactly the ABI call data, amounts and invoice ids
js = f"""
const p = require({json.dumps(os.path.join(ROOT, 'site', 'pay', 'coinpay.js'))});
(async () => {{
  const id = await p.invoiceIdFromOrder("order-1042");
  console.log(JSON.stringify({{ data: p.encodePay({json.dumps(hx(merchant))}, id, 1767225600),
    wei: p.toWei("12.5").toString(), small: p.toWei("0.000000000000000001").toString(), id }}));
}})();
"""
out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
expect_id = hx(order_id("order-1042"))
results["PAY-10 button call data equals Solidity ABI encoding"] = out["data"] == hx(pay_data(merchant, order_id("order-1042"), 1767225600)) \
    and out["wei"] == str(int(12.5 * COIN)) and out["small"] == "1" and out["id"] == expect_id


# ---------- local JSON-RPC + static files ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0].lstrip("/") or "demo.html"
        f = os.path.join(ROOT, "site", "pay", os.path.basename(path))
        if not os.path.exists(f):
            self.send_response(404); self.end_headers(); return
        body = open(f, "rb").read()
        self.send_response(200)
        self.send_header("content-type", "text/html" if f.endswith(".html") else "application/javascript")
        self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["content-length"])))
        m, params = req["method"], req.get("params", [])
        if m == "eth_chainId":
            res = hex(CHAIN_ID)
        elif m in ("eth_requestAccounts", "eth_accounts"):
            res = [hx(addr(sk_customer))]
        elif m == "wallet_switchEthereumChain":
            res = None
        elif m == "eth_sendTransaction":
            t = params[0]
            res, _, _ = send(sk_customer, to_canonical_address(t["to"]), int(t["value"], 16), bytes.fromhex(t["data"][2:]))
        elif m == "eth_getTransactionReceipt":
            res = RECEIPTS.get(params[0])
        else:
            res = None
        body = json.dumps({"jsonrpc": "2.0", "id": req.get("id"), "result": res}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
RPC = f"http://127.0.0.1:{srv.server_address[1]}"

# a real payment for the server checks
inv11 = order_id("order-1100")
tx11, _, c = send(sk_customer, router, 7 * COIN, pay_data(merchant, inv11))
assert c.is_success
sys.path.insert(0, os.path.join(ROOT, "tools", "pay"))
from verify import verify_payment  # noqa: E402

R, M = hx(router), hx(merchant)
py = [verify_payment(RPC, R, M, tx11, order="order-1100", amount="7")["ok"],
      not verify_payment(RPC, R, M, tx11, order="order-1100", amount="7.01")["ok"],
      not verify_payment(RPC, R, M, tx11, order="order-9999", amount="7")["ok"],
      not verify_payment(RPC, R, hx(addr(sk_attacker)), tx11, order="order-1100", amount="7")["ok"],
      not verify_payment(RPC, hx(addr(sk_attacker)), M, tx11, order="order-1100", amount="7")["ok"]]
results["PAY-11 Python check: accepts the payment, rejects amount/invoice/merchant/router"] = all(py)


def node_verify(*extra):
    return subprocess.run(["node", os.path.join(ROOT, "tools", "pay", "verify.mjs"), "--rpc", RPC, "--tx", tx11, *extra],
                          capture_output=True, text=True).returncode


nd = [node_verify("--router", R, "--merchant", M, "--order", "order-1100", "--amount", "7") == 0,
      node_verify("--router", R, "--merchant", M, "--order", "order-1100", "--amount", "7.01") == 1,
      node_verify("--router", R, "--merchant", M, "--order", "order-9999", "--amount", "7") == 1,
      node_verify("--router", R, "--merchant", hx(addr(sk_attacker)), "--order", "order-1100", "--amount", "7") == 1,
      node_verify("--router", hx(addr(sk_attacker)), "--merchant", M, "--order", "order-1100", "--amount", "7") == 1]
results["PAY-12 Node check: accepts the payment, rejects amount/invoice/merchant/router"] = all(nd)

# PAY-13: a browser pays on the demo shop
if "--no-browser" not in sys.argv:
    from playwright.sync_api import sync_playwright
    mock = """
    window.ethereum = { request: async ({method, params}) => {
      const r = await fetch('/rpc', {method: 'POST', headers: {'content-type': 'application/json'},
        body: JSON.stringify({jsonrpc: '2.0', id: 1, method, params: params || []})});
      return (await r.json()).result;
    }};"""
    exe = "/usr/bin/google-chrome" if os.path.exists("/usr/bin/google-chrome") else None
    before = bal(merchant)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = b.new_page(viewport={"width": 1100, "height": 760})
        page.add_init_script(mock)
        page.goto(f"{RPC}/demo.html?router={R}&merchant={M}")
        page.click("#buy")
        page.wait_for_selector("#result.ok", timeout=20000)
        text = page.inner_text("#result")
        page.screenshot(path=os.path.join(os.environ.get("PAY_SHOT_DIR", "/tmp"), "coinpay-demo.png"), full_page=True)
        b.close()
    tx13 = [h for h in RECEIPTS if text.split("Transaction ")[1][:10] in h][0]
    results["PAY-13 browser pays on the demo shop; shop receives 12.5 COIN; server check passes"] = \
        bal(merchant) - before == 12.5 * COIN and verify_payment(RPC, R, M, tx13, order="order-1042", amount="12.5")["ok"]

srv.shutdown()
ok = all(results.values())
for k, v in results.items():
    print(("PASS " if v else "FAIL ") + k)
print(f"{sum(results.values())}/{len(results)} passed")
sys.exit(0 if ok else 1)
