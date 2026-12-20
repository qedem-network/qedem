#!/usr/bin/env python3
"""Offline payment test on a live chain: sign with no network, broadcast later, no double spend.

    python3 tests/offline_payment_test.py --rpc https://rpc.qedem.net --key-file KEY [--chain-id 16180339]

KEY is a funded throwaway key (hex). The script only reads the chain before signing
(nonce, gas price) - the same data a wallet stores while it still has signal.

  OFF-01  two conflicting payments (same nonce, different receivers) are signed with no RPC call
  OFF-02  the first one, broadcast later, is final: the receiver gets the exact amount
  OFF-03  the same signed payment sent again is refused and pays nothing twice (replay)
  OFF-04  the conflicting payment is refused: only one of the two ever pays (double spend)
  OFF-05  two conflicting payments sent at the same moment: exactly one is included
  OFF-06  a payment signed for another chain id (e.g. the mainnet) is refused here
"""
import argparse
import json
import pathlib
import sys
import threading
import time
import urllib.request

from eth_account import Account

ap = argparse.ArgumentParser()
ap.add_argument("--rpc", required=True)
ap.add_argument("--key-file", required=True)
ap.add_argument("--chain-id", type=int, default=16180339)
ap.add_argument("--delay", type=int, default=20, help="seconds between signing and broadcasting")
a = ap.parse_args()


def rpc(method, params):
    req = urllib.request.Request(a.rpc, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 {"content-type": "application/json", "user-agent": "qedem-offline-test"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def bal(addr):
    return int(rpc("eth_getBalance", [addr, "latest"])["result"], 16)


def wait_receipt(h, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        r = rpc("eth_getTransactionReceipt", [h]).get("result")
        if r:
            return r
        time.sleep(2)
    return None


results = []


def row(tid, name, ok, detail):
    results.append((tid, name, ok, detail))
    print(("PASS" if ok else "FAIL"), tid, name, "-", detail, flush=True)


acct = Account.from_key(pathlib.Path(a.key_file).expanduser().read_text().strip())
shop_a, shop_b, shop_c, shop_d = (Account.create().address for _ in range(4))
ONE = 10**18
QDM = lambda wei: f"{wei / ONE:g} QDM"

# ---- while online: what a wallet stores in advance ----
nonce = int(rpc("eth_getTransactionCount", [acct.address, "pending"])["result"], 16)
price = int(rpc("eth_gasPrice", [])["result"], 16)
if bal(acct.address) < 3 * ONE:
    print(json.dumps({"ok": False, "error": "the test key needs at least 3 QDM", "address": acct.address}))
    sys.exit(2)


def sign(to, n, chain=a.chain_id):
    tx = {"to": to, "value": ONE, "gas": 21000, "gasPrice": price, "nonce": n, "chainId": chain}
    return "0x" + acct.sign_transaction(tx).raw_transaction.hex().removeprefix("0x")


# ---- OFF-01: offline signing (no RPC between these lines) ----
pay_a = sign(shop_a, nonce)        # the real payment
pay_b = sign(shop_b, nonce)        # the double-spend attempt: same coins, other receiver
row("OFF-01", "Two conflicting payments signed with no network", bool(pay_a and pay_b and pay_a != pay_b),
    f"nonce {nonce}, gas price {price / 1e9:g} gwei, signed offline")

time.sleep(a.delay)  # "walks out of the dead zone"

# ---- OFF-02: broadcast later ----
r = rpc("eth_sendRawTransaction", [pay_a])
rc = wait_receipt(r.get("result")) if "result" in r else None
got_a = bal(shop_a)
row("OFF-02", "Broadcast later: the payment is final", bool(rc and rc["status"] == "0x1" and got_a == ONE),
    f"sent {a.delay}s after signing; block {int(rc['blockNumber'], 16) if rc else '-'}; receiver has {QDM(got_a)}")

# ---- OFF-03: replay of the same signed payment ----
r = rpc("eth_sendRawTransaction", [pay_a])
time.sleep(6)
row("OFF-03", "The same signed payment sent again is refused", "error" in r and bal(shop_a) == ONE,
    f"{r.get('error', {}).get('message', 'ACCEPTED')[:70]}; receiver still {QDM(bal(shop_a))}")

# ---- OFF-04: the conflicting payment ----
r = rpc("eth_sendRawTransaction", [pay_b])
time.sleep(6)
row("OFF-04", "The conflicting payment is refused (no double spend)", "error" in r and bal(shop_b) == 0,
    f"{r.get('error', {}).get('message', 'ACCEPTED')[:70]}; second receiver has {QDM(bal(shop_b))}")

# ---- OFF-05: both conflicting payments at the same moment ----
n2 = nonce + 1
race = [sign(shop_c, n2), sign(shop_d, n2)]
answers = [None, None]


def send(i):
    answers[i] = rpc("eth_sendRawTransaction", [race[i]])


ts = [threading.Thread(target=send, args=(i,)) for i in (0, 1)]
[t.start() for t in ts]
[t.join() for t in ts]
for ans in answers:
    if "result" in ans:
        wait_receipt(ans["result"])
time.sleep(8)
c, d = bal(shop_c), bal(shop_d)
row("OFF-05", "Two conflicting payments at once: exactly one pays", c + d == ONE,
    f"receiver C {QDM(c)}, receiver D {QDM(d)}")

# ---- OFF-06: signed for another chain ----
other = 1618033 if a.chain_id != 1618033 else 16180339
r = rpc("eth_sendRawTransaction", [sign(shop_a, nonce + 2, chain=other)])
row("OFF-06", f"A payment signed for chain {other} is refused here", "error" in r and bal(shop_a) == ONE,
    r.get("error", {}).get("message", "ACCEPTED")[:80])

fails = [x for x in results if not x[2]]
print(json.dumps({"ok": not fails, "passed": len(results) - len(fails), "total": len(results)}))
sys.exit(1 if fails else 0)
