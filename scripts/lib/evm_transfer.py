#!/usr/bin/env python3
"""Send QDM with an Ethereum-style signed transaction (exactly what MetaMask
does) through the JSON-RPC endpoint, and verify the receiver got it.

Needs: pip install eth-account   (no web3 needed)

Usage:
  evm_transfer.py --rpc http://127.0.0.1:8545 --mnemonic "..." --to 0x... \
                  --value-wei 1000000000000000000 [--expect-chain-id 16180339]
Prints one JSON line; exit code 0 only if the receiver's balance grew by
exactly the value sent.
"""
import argparse
import json
import sys
import time
import urllib.request

from eth_account import Account

Account.enable_unaudited_hdwallet_features()


def rpc(url, method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        out = json.load(r)
    if out.get("error"):
        raise RuntimeError(f"{method}: {out['error']}")
    return out["result"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--mnemonic", required=True)
    ap.add_argument("--to", required=True)
    ap.add_argument("--value-wei", type=int, required=True)
    ap.add_argument("--expect-chain-id", type=int)
    ap.add_argument("--timeout", type=int, default=60)
    a = ap.parse_args()

    acct = Account.from_mnemonic(a.mnemonic)  # m/44'/60'/0'/0/0, same as MetaMask
    chain_id = int(rpc(a.rpc, "eth_chainId", []), 16)
    if a.expect_chain_id is not None and chain_id != a.expect_chain_id:
        print(json.dumps({"ok": False, "error": f"chain id {chain_id} != {a.expect_chain_id}"}))
        return 1

    to = a.to
    before = int(rpc(a.rpc, "eth_getBalance", [to, "latest"]), 16)
    nonce = int(rpc(a.rpc, "eth_getTransactionCount", [acct.address, "pending"]), 16)
    gas_price = int(rpc(a.rpc, "eth_gasPrice", []), 16)
    latest = rpc(a.rpc, "eth_getBlockByNumber", ["latest", False])
    base_fee = int(latest.get("baseFeePerGas", "0x0"), 16)
    tip = 10**9
    max_fee = max(gas_price, base_fee) * 2 + tip

    tx = {
        "type": 2, "chainId": chain_id, "nonce": nonce, "to": to, "value": a.value_wei,
        "gas": 21_000, "maxFeePerGas": max_fee, "maxPriorityFeePerGas": tip,
    }
    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or getattr(signed, "rawTransaction")
    tx_hash = rpc(a.rpc, "eth_sendRawTransaction", ["0x" + raw.hex().removeprefix("0x")])

    receipt = None
    deadline = time.time() + a.timeout
    while time.time() < deadline:
        receipt = rpc(a.rpc, "eth_getTransactionReceipt", [tx_hash])
        if receipt:
            break
        time.sleep(1)
    if not receipt:
        print(json.dumps({"ok": False, "tx": tx_hash, "error": "no receipt"}))
        return 1

    after = int(rpc(a.rpc, "eth_getBalance", [to, receipt["blockNumber"]]), 16)
    before_at_block = int(rpc(a.rpc, "eth_getBalance", [to, hex(int(receipt["blockNumber"], 16) - 1)]), 16)
    ok = receipt.get("status") == "0x1" and after - before_at_block == a.value_wei
    print(json.dumps({
        "ok": ok, "from": acct.address, "to": to, "chain_id": chain_id, "tx": tx_hash,
        "status": receipt.get("status"), "block": int(receipt["blockNumber"], 16),
        "received_wei": after - before_at_block, "balance_before_send": before,
    }))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
