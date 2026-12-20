#!/usr/bin/env python3
"""Double-spend test on a live chain, in two steps around a broadcast you drive yourself.

    python3 tests/double_spend_test.py prepare --rpc URL --key-file KEY --state FILE   > raws.json
    (broadcast raws.json: "race" to two different nodes at the same moment, "over" both at once, "unprot")
    python3 tests/double_spend_test.py check   --rpc URL --state FILE

prepare funds two throwaway accounts from KEY (about 2.1 QDM, testnet only) and signs, with no
further network use, the transactions below. FILE keeps the throwaway keys; delete it after.

  DS-01  two conflicting payments (same account, same nonce) sent at the same moment to two
         validators on different continents: exactly one pays, the other pays nothing
  DS-02  two payments that together spend more than the balance, sent together: the account
         never goes below zero and no QDM is created (at most one of them pays)
  DS-03  a transaction with no chain id (pre-EIP-155, replayable on other chains) is refused
"""
import argparse
import json
import pathlib
import sys
import time
import urllib.request

from eth_account import Account

ap = argparse.ArgumentParser()
ap.add_argument("step", choices=["prepare", "check"])
ap.add_argument("--rpc", required=True)
ap.add_argument("--state", required=True)
ap.add_argument("--key-file")
ap.add_argument("--chain-id", type=int, default=16180339)
a = ap.parse_args()
QDM = 10**18


def rpc(method, params):
    req = urllib.request.Request(a.rpc, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 {"content-type": "application/json", "user-agent": "qedem-double-spend-test"})
    r = json.load(urllib.request.urlopen(req, timeout=20))
    if "error" in r:
        raise RuntimeError(r["error"].get("message", r["error"]))
    return r["result"]


def bal(addr):
    return int(rpc("eth_getBalance", [addr, "latest"]), 16)


def nonce(addr):
    return int(rpc("eth_getTransactionCount", [addr, "latest"]), 16)


def raw(acct, to, value, n, gp, chain_id=True):
    tx = {"nonce": n, "gasPrice": gp, "gas": 21000, "to": to, "value": value}
    if chain_id:
        tx["chainId"] = a.chain_id
    s = acct.sign_transaction(tx)
    return "0x" + bytes(getattr(s, "raw_transaction", None) or s.rawTransaction).hex().removeprefix("0x")


def wait_receipt(h, sec=40):
    for _ in range(sec):
        r = rpc("eth_getTransactionReceipt", [h])
        if r:
            return r
        time.sleep(1)
    raise RuntimeError(f"no receipt for {h}")


if a.step == "prepare":
    funder = Account.from_key(pathlib.Path(a.key_file).expanduser().read_text().strip())
    gp = int(rpc("eth_gasPrice", []), 16) * 2
    t1, t2 = Account.create(), Account.create()
    shops = {k: Account.create().address for k in ("race_a", "race_b", "over_x", "over_y", "unprot")}
    n = int(rpc("eth_getTransactionCount", [funder.address, "pending"]), 16)
    for i, (who, amount) in enumerate(((t1, 2 * QDM), (t2, QDM // 10))):
        wait_receipt(rpc("eth_sendRawTransaction", [raw(funder, who.address, amount, n + i, gp)]))
    # From here on: no network. Race: nonce 0 twice. Overspend: nonces 1 and 2, 0.9 QDM each,
    # while about 1.7 QDM is left after the race. Unprotected: no chain id at all.
    out = {
        "race": [raw(t1, shops["race_a"], 3 * QDM // 10, 0, gp), raw(t1, shops["race_b"], 3 * QDM // 10, 0, gp)],
        "over": [raw(t1, shops["over_x"], 9 * QDM // 10, 1, gp), raw(t1, shops["over_y"], 9 * QDM // 10, 2, gp)],
        "unprot": raw(t2, shops["unprot"], QDM // 100, 0, gp, chain_id=False),
    }
    pathlib.Path(a.state).write_text(json.dumps({"t1": t1.key.hex(), "t2": t2.key.hex(), "shops": shops, "gp": gp}))
    print(json.dumps(out))
    sys.exit(0)

st = json.loads(pathlib.Path(a.state).read_text())
sh, t1 = st["shops"], Account.from_key(st["t1"])
rows = []


def row(id_, title, ok, evidence):
    rows.append({"id": id_, "title": title, "ok": bool(ok), "evidence": evidence})


ra, rb = bal(sh["race_a"]), bal(sh["race_b"])
row("DS-01", "Same coins sent to two validators at once: exactly one pays",
    sorted([ra, rb]) == [0, 3 * QDM // 10], f"receiver A +{ra / QDM} QDM, receiver B +{rb / QDM} QDM")
ox, oy, left = bal(sh["over_x"]), bal(sh["over_y"]), bal(t1.address)
fee = 21000 * st["gp"]
row("DS-02", "Spending more than the balance: never below zero, no QDM created",
    left >= 0 and ox + oy <= 9 * QDM // 10 and ra + rb + ox + oy + left + fee * nonce(t1.address) <= 2 * QDM,
    f"X +{ox / QDM}, Y +{oy / QDM}, left {left / QDM:.6f} QDM, nonce {nonce(t1.address)}")
u = bal(sh["unprot"])
row("DS-03", "Transaction without a chain id is refused", u == 0, f"receiver +{u / QDM} QDM")
for r in rows:
    print(json.dumps(r))
print(json.dumps({"passed": sum(r["ok"] for r in rows), "total": len(rows)}))
