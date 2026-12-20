#!/usr/bin/env python3
"""Deploy QedemTokenFactory (contracts/build/QedemTokenFactory.json) to a live chain
and check it, without creating any token: the checks are eth_call simulations.

The factory has no owner, so the deployer key matters only for paying gas once.
A throwaway key is made in --key-file (mode 600) if the file does not exist.

  deploy_factory.py --rpc https://rpc.qedem.net --key-file ~/.qedem-factory-deployer \
                    [--fee-wei 0] [--fee-recipient 0x0...] [--expect-chain-id 16180339]

Exit 2 with {"fund": "cosmos1..."} when the deployer has no QDM for gas yet.
Needs: eth-account, eth-abi (no web3).
"""
import argparse
import hashlib
import json
import os
import pathlib
import sys
import time
import urllib.request

from eth_abi import decode, encode
from eth_account import Account
from eth_utils import keccak

ROOT = pathlib.Path(__file__).resolve().parents[2]
BUILD = ROOT / "contracts" / "build" / "QedemTokenFactory.json"
ZERO = "0x" + "00" * 20


def rpc(url, method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        out = json.load(r)
    if out.get("error"):
        raise RuntimeError(f"{method}: {out['error']}")
    return out["result"]


def bech32(hrp, data20):
    charset = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"

    def polymod(values):
        gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
        chk = 1
        for v in values:
            b = chk >> 25
            chk = (chk & 0x1FFFFFF) << 5 ^ v
            for i in range(5):
                chk ^= gen[i] if ((b >> i) & 1) else 0
        return chk

    acc = bits = 0
    data = []
    for b in data20:
        acc = (acc << 8) | b
        bits += 8
        while bits >= 5:
            bits -= 5
            data.append((acc >> bits) & 31)
    if bits:
        data.append((acc << (5 - bits)) & 31)
    hrp_exp = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    pm = polymod(hrp_exp + data + [0] * 6) ^ 1
    return hrp + "1" + "".join(charset[d] for d in data + [(pm >> 5 * (5 - i)) & 31 for i in range(6)])


def sel(sig):
    return keccak(text=sig)[:4]


def call(url, to, data, frm=None, value=0):
    tx = {"to": to, "data": "0x" + data.hex()}
    if frm:
        tx["from"] = frm
    if value:
        tx["value"] = hex(value)
    return bytes.fromhex(rpc(url, "eth_call", [tx, "latest"])[2:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--key-file", required=True)
    ap.add_argument("--fee-wei", type=int, default=0)
    ap.add_argument("--fee-recipient", default=ZERO)
    ap.add_argument("--expect-chain-id", type=int)
    ap.add_argument("--timeout", type=int, default=90)
    a = ap.parse_args()

    kf = pathlib.Path(os.path.expanduser(a.key_file))
    if not kf.exists():
        kf.write_text(Account.create().key.hex())
        kf.chmod(0o600)
    acct = Account.from_key(kf.read_text().strip())

    chain_id = int(rpc(a.rpc, "eth_chainId", []), 16)
    if a.expect_chain_id is not None and chain_id != a.expect_chain_id:
        print(json.dumps({"ok": False, "error": f"chain id {chain_id} != {a.expect_chain_id}"}))
        return 1
    if int(rpc(a.rpc, "eth_getBalance", [acct.address, "latest"]), 16) < 10**17:
        print(json.dumps({"ok": False, "deployer": acct.address,
                          "fund": bech32("cosmos", bytes.fromhex(acct.address[2:]))}))
        return 2

    art = json.loads(BUILD.read_text())
    init = bytes.fromhex(art["bytecode"].removeprefix("0x")) + encode(
        ["uint256", "address"], [a.fee_wei, a.fee_recipient])
    nonce = int(rpc(a.rpc, "eth_getTransactionCount", [acct.address, "pending"]), 16)
    gas = int(rpc(a.rpc, "eth_estimateGas", [{"from": acct.address, "data": "0x" + init.hex()}]), 16)
    base_fee = int(rpc(a.rpc, "eth_getBlockByNumber", ["latest", False]).get("baseFeePerGas", "0x0"), 16)
    gas_price = int(rpc(a.rpc, "eth_gasPrice", []), 16)
    tx = {"type": 2, "chainId": chain_id, "nonce": nonce, "value": 0,
          "data": init, "gas": gas * 13 // 10,
          "maxPriorityFeePerGas": 10**9, "maxFeePerGas": max(gas_price, base_fee) * 2 + 10**9}
    raw = acct.sign_transaction(tx).raw_transaction
    h = rpc(a.rpc, "eth_sendRawTransaction", ["0x" + raw.hex()])
    rcpt = None
    end = time.time() + a.timeout
    while time.time() < end and not rcpt:
        time.sleep(2)
        rcpt = rpc(a.rpc, "eth_getTransactionReceipt", [h])
    if not rcpt or int(rcpt["status"], 16) != 1:
        print(json.dumps({"ok": False, "tx": h, "receipt": rcpt}))
        return 1
    fac = rcpt["contractAddress"]

    code = bytes.fromhex(rpc(a.rpc, "eth_getCode", [fac, "latest"])[2:])
    want_code = bytes.fromhex(art["deployedBytecode"].removeprefix("0x"))
    checks = {}
    # immutables are filled in at deploy, so compare length only
    checks["code_deployed"] = len(code) == len(want_code)
    checks["fee"] = decode(["uint256"], call(a.rpc, fac, sel("fee()")))[0] == a.fee_wei
    checks["fee_recipient"] = decode(["address"], call(a.rpc, fac, sel("feeRecipient()")))[0].lower() == a.fee_recipient.lower()
    args = ["string", "string", "uint256", "address"]
    ok_sim = call(a.rpc, fac, sel("create(string,string,uint256,address)") + encode(
        args, ["Check Token", "CHK", 1000 * 10**18, acct.address]), frm=acct.address, value=a.fee_wei)
    checks["create_simulates"] = len(ok_sim) == 32 and ok_sim[:12] == b"\0" * 12
    try:
        call(a.rpc, fac, sel("create(string,string,uint256,address)") + encode(
            args, ["Tether", "usdt", 1, acct.address]), frm=acct.address, value=a.fee_wei)
        checks["usdt_refused"] = False
    except RuntimeError:
        checks["usdt_refused"] = True
    print(json.dumps({"ok": all(checks.values()), "factory": fac, "tx": h,
                      "block": int(rcpt["blockNumber"], 16), "gas_used": int(rcpt["gasUsed"], 16),
                      "code_sha256": hashlib.sha256(code).hexdigest(), "checks": checks}))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
