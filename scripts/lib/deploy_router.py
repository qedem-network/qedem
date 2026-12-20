#!/usr/bin/env python3
"""Deploy PaymentRouter (contracts/build/PaymentRouter.json, CoinPay) to a live chain
and check it, the same way deploy_factory.py does for the token factory.

    python3 scripts/lib/deploy_router.py --rpc https://rpc.qedem.net \
        --key-file ~/.qedem-factory-deployer --expect-chain-id 16180339 [--v2]

--v2 deploys PaymentRouterV2 (native coin or ERC-20, merchant cashback) instead.

The router has no constructor arguments, no owner and no fee, and never holds
money, so the deployer key controls nothing after the deploy. Exit 2 with
{"fund": cosmos1...} when the deployer has no QDM for gas.
"""
import argparse
import hashlib
import json
import pathlib
import sys
import time

from eth_abi import decode, encode
from eth_account import Account

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from deploy_factory import bech32, call, rpc, sel  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
BUILD = ROOT / "contracts" / "build" / "PaymentRouter.json"
BUILD_V2 = ROOT / "contracts" / "build" / "PaymentRouterV2.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--key-file", required=True)
    ap.add_argument("--expect-chain-id", type=int)
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--v2", action="store_true", help="deploy PaymentRouterV2")
    a = ap.parse_args()

    acct = Account.from_key(pathlib.Path(a.key_file).expanduser().read_text().strip())
    chain_id = int(rpc(a.rpc, "eth_chainId", []), 16)
    if a.expect_chain_id is not None and chain_id != a.expect_chain_id:
        print(json.dumps({"ok": False, "error": f"chain id {chain_id} != {a.expect_chain_id}"}))
        return 1
    if int(rpc(a.rpc, "eth_getBalance", [acct.address, "latest"]), 16) < 10**16:
        print(json.dumps({"ok": False, "deployer": acct.address,
                          "fund": bech32("cosmos", bytes.fromhex(acct.address[2:]))}))
        return 2

    art = json.loads((BUILD_V2 if a.v2 else BUILD).read_text())
    init = bytes.fromhex(art["bytecode"].removeprefix("0x"))
    nonce = int(rpc(a.rpc, "eth_getTransactionCount", [acct.address, "pending"]), 16)
    gas = int(rpc(a.rpc, "eth_estimateGas", [{"from": acct.address, "data": "0x" + init.hex()}]), 16)
    gas_price = int(rpc(a.rpc, "eth_gasPrice", []), 16)
    tx = {"type": 2, "chainId": chain_id, "nonce": nonce, "value": 0, "data": init,
          "gas": gas * 13 // 10, "maxPriorityFeePerGas": 10**9, "maxFeePerGas": gas_price * 2 + 10**9}
    h = rpc(a.rpc, "eth_sendRawTransaction", ["0x" + acct.sign_transaction(tx).raw_transaction.hex()])
    rcpt, end = None, time.time() + a.timeout
    while time.time() < end and not rcpt:
        time.sleep(2)
        rcpt = rpc(a.rpc, "eth_getTransactionReceipt", [h])
    if not rcpt or int(rcpt["status"], 16) != 1:
        print(json.dumps({"ok": False, "tx": h, "receipt": rcpt}))
        return 1
    router = rcpt["contractAddress"]

    code = bytes.fromhex(rpc(a.rpc, "eth_getCode", [router, "latest"])[2:])
    want = bytes.fromhex(art["deployedBytecode"].removeprefix("0x"))
    merchant = "0x000000000000000000000000000000000000bEEF"
    invoice = hashlib.sha256(b"deploy-check").digest()
    expires = int(time.time()) + 3600
    if a.v2:
        native = "0x" + "0" * 40
        pay = sel("payNative(address,bytes32,uint64,uint16)") + encode(["address", "bytes32", "uint64", "uint16"],
                                                                       [merchant, invoice, expires, 0])
        checks = {
            "code_matches_build": code == want,
            "pay_simulates": call(a.rpc, router, pay, frm=acct.address, value=10**15) == b"",
            "not_paid_yet": decode(["bool"], call(a.rpc, router, sel("isPaid(address,bytes32,address,uint256)") +
                                                  encode(["address", "bytes32", "address", "uint256"],
                                                         [merchant, invoice, native, 10**15])))[0] is False,
            "max_cashback_25pct": decode(["uint16"], call(a.rpc, router, sel("MAX_CASHBACK_BPS()")))[0] == 2500,
            "router_holds_nothing": int(rpc(a.rpc, "eth_getBalance", [router, "latest"]), 16) == 0,
        }
    else:
        pay = sel("pay(address,bytes32,uint64)") + encode(["address", "bytes32", "uint64"], [merchant, invoice, expires])
        checks = {
            "code_matches_build": code == want,
            "pay_simulates": call(a.rpc, router, pay, frm=acct.address, value=10**15) == b"",
            "not_paid_yet": decode(["bool"], call(a.rpc, router, sel("isPaid(address,bytes32,uint256)") +
                                                  encode(["address", "bytes32", "uint256"], [merchant, invoice, 10**15])))[0] is False,
            "router_holds_nothing": int(rpc(a.rpc, "eth_getBalance", [router, "latest"]), 16) == 0,
        }
    print(json.dumps({"ok": all(checks.values()), "router": router, "tx": h,
                      "block": int(rcpt["blockNumber"], 16), "gas_used": int(rcpt["gasUsed"], 16),
                      "code_sha256": hashlib.sha256(code).hexdigest(), "checks": checks}, indent=1))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
