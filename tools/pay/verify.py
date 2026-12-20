#!/usr/bin/env python3
"""Server-side check that a CoinPay payment really happened, before you ship.

Python 3.8+, standard library only.

    from verify import verify_payment
    r = verify_payment(rpc, router, merchant, tx_hash, order="order-1042", amount="12.5")
    if r["ok"]:
        ship_order()

CLI:
    python3 verify.py --rpc URL --router 0x.. --merchant 0x.. --tx 0x.. --order order-1042 --amount 12.5

Works with PaymentRouter (v1) and PaymentRouterV2. With v2, a payment counts only if it was made in
the coin you expect: the native coin by default, or pass token="0x.." (and decimals=) for a token.
The result then also has token, cashbackWei and receivedWei (what reached you after the cashback).

The chain finalizes every block (CometBFT), so one receipt with status 1 is final.
"""
import argparse, hashlib, json, re, sys, urllib.request
from decimal import Decimal

PAID_TOPIC = "0xf1a05dd04c5cf4ccc375b9e0fec578c0538dc2941b2ba521d80a18b498894f09"
PAID_V2_TOPIC = "0x1ab2a60c23830e9e72dc084a27993e849e95752a3c3807c1c096e50438ed24bc"
NATIVE = "0x" + "0" * 40


def invoice_id_from_order(order):
    return "0x" + hashlib.sha256(str(order).encode("utf-8")).hexdigest()


def to_wei(amount, decimals=18):
    s = str(amount).strip()
    if not re.fullmatch(r"\d+(\.\d+)?", s):
        raise ValueError("amount must be a plain number")
    if "." in s and len(s.split(".")[1]) > int(decimals):
        raise ValueError(f"more than {decimals} decimals")
    return int(Decimal(s) * (10 ** int(decimals)))


def _pad(addr):
    return "0x" + addr.lower().replace("0x", "").rjust(64, "0")


def _rpc(url, method, params):
    req = urllib.request.Request(url, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp).get("result")


def verify_payment(rpc, router, merchant, tx_hash, order=None, invoice_id=None, amount=None, amount_wei=None,
                   token=None, decimals=18):
    inv = (invoice_id or invoice_id_from_order(order)).lower()
    want = int(amount_wei) if amount_wei is not None else to_wei(amount, decimals)
    want_token = (token or NATIVE).lower()
    r = _rpc(rpc, "eth_getTransactionReceipt", [tx_hash])
    if not r:
        return {"ok": False, "reason": "not found yet"}
    if r.get("status") != "0x1":
        return {"ok": False, "reason": "transaction failed"}
    for log in r.get("logs", []):
        t = [x.lower() for x in log.get("topics", [])]
        if log.get("address", "").lower() != router.lower():
            continue
        if len(t) < 4 or t[0] not in (PAID_TOPIC, PAID_V2_TOPIC) or t[1] != _pad(merchant) or t[2] != inv:
            continue
        if t[0] == PAID_V2_TOPIC:
            d = log["data"][2:]
            tok, paid, cashback = "0x" + d[24:64], int(d[64:128], 16), int(d[128:192], 16)
            if tok.lower() != want_token:
                return {"ok": False, "reason": "paid in another coin or token", "token": tok}
            if paid < want:
                return {"ok": False, "reason": "paid less than the invoice", "amountWei": str(paid)}
            return {"ok": True, "payer": "0x" + t[3][26:], "amountWei": str(paid), "token": tok,
                    "cashbackWei": str(cashback), "receivedWei": str(paid - cashback),
                    "blockNumber": int(r["blockNumber"], 16)}
        if want_token != NATIVE:
            continue  # v1 pays only in the native coin
        paid = int(log["data"], 16)
        if paid < want:
            return {"ok": False, "reason": "paid less than the invoice", "amountWei": str(paid)}
        return {"ok": True, "payer": "0x" + t[3][26:], "amountWei": str(paid), "blockNumber": int(r["blockNumber"], 16)}
    return {"ok": False, "reason": "no matching payment in this transaction"}


def qr_amount_wei(amount, order):
    """Exact amount of a QR order: price + tag(order), the same rule as coinpay.js."""
    tag = int(invoice_id_from_order(order)[2:10], 16) % 999999 + 1
    return to_wei(amount) + tag * 10 ** 6


def verify_transfer(rpc, merchant, tx_hash, order, amount, ledger=None):
    """QR checkout: a plain transfer of exactly qr_amount_wei(amount, order) to the merchant.

    A plain transfer carries no order id, so one transfer must never be counted for two orders.
    Keep a unique index on the transaction hash in your own database, or pass ledger=PATH: a JSON
    file of accepted hashes. A hash already accepted for another order is refused.
    """
    tx_hash = tx_hash.lower()
    used = {}
    if ledger:
        try:
            with open(ledger, encoding="utf-8") as f:
                used = json.load(f)
        except FileNotFoundError:
            pass
        if used.get(tx_hash, str(order)) != str(order):
            return {"ok": False, "reason": "this payment was already used for another order"}
    r = _rpc(rpc, "eth_getTransactionReceipt", [tx_hash])
    if not r:
        return {"ok": False, "reason": "not found yet"}
    if r.get("status") != "0x1":
        return {"ok": False, "reason": "transaction failed"}
    t = _rpc(rpc, "eth_getTransactionByHash", [tx_hash]) or {}
    if (t.get("to") or "").lower() != merchant.lower():
        return {"ok": False, "reason": "paid to another address"}
    want = qr_amount_wei(amount, order)
    if int(t.get("value", "0x0"), 16) != want:
        return {"ok": False, "reason": "amount does not match this order"}
    if ledger:
        used[tx_hash] = str(order)
        with open(ledger, "w", encoding="utf-8") as f:
            json.dump(used, f, indent=1)
    return {"ok": True, "payer": t.get("from"), "amount_wei": str(want), "block": int(r["blockNumber"], 16)}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=("router", "qr"), default="router")
    for k in ("rpc", "merchant", "tx"):
        p.add_argument("--" + k, required=True)
    p.add_argument("--router")
    p.add_argument("--order"); p.add_argument("--invoice"); p.add_argument("--amount"); p.add_argument("--amount-wei")
    p.add_argument("--token", help="router v2: the token you expect (default: the native coin)")
    p.add_argument("--decimals", type=int, default=18, help="decimals of --token (default 18)")
    p.add_argument("--ledger", help="qr mode: JSON file of accepted transaction hashes (refuses reuse for another order)")
    a = p.parse_args()
    if a.mode == "qr":
        if not (a.order and a.amount):
            p.error("--mode qr needs --order and --amount")
        res = verify_transfer(a.rpc, a.merchant, a.tx, a.order, a.amount, a.ledger)
        print(json.dumps(res))
        sys.exit(0 if res["ok"] else 1)
    if not a.router:
        p.error("--router is required in router mode")
    res = verify_payment(a.rpc, a.router, a.merchant, a.tx, order=a.order, invoice_id=a.invoice, amount=a.amount,
                         amount_wei=a.amount_wei, token=a.token, decimals=a.decimals)
    print(json.dumps(res))
    sys.exit(0 if res["ok"] else 1)
