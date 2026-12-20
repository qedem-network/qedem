#!/usr/bin/env python3
"""Post-quantum wallet test on the live network, over the standard EVM JSON-RPC.

1. Generates an ML-DSA-65 key (dilithium-py, an implementation independent of
   the Go code inside the node).
2. Deploys QuantumSafeWallet owned ONLY by that key and funds it with QDM.
3. A relayer (an ordinary account that just pays gas) submits transfers.
   Only transfers signed with the post-quantum key may move the money.

Prints one JSON object per test: {"id", "title", "ok", "evidence"}.
Needs: pip install eth-account dilithium-py
"""
import argparse
import json
import os
import sys
import time
import urllib.request

from dilithium_py.ml_dsa import ML_DSA_65
from eth_abi import encode
from eth_account import Account
from eth_utils import function_signature_to_4byte_selector as selector, keccak, to_checksum_address

Account.enable_unaudited_hdwallet_features()
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ART = json.load(open(os.path.join(ROOT, "contracts", "build", "QuantumSafeWallet.json")))
COIN = 10**18


class Rpc:
    def __init__(self, url):
        self.url = url

    def __call__(self, method, *params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            out = json.load(r)
        if out.get("error"):
            raise RuntimeError(f"{method}: {out['error']}")
        return out["result"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--deployer-mnemonic", required=True)
    ap.add_argument("--relayer-mnemonic", required=True)
    ap.add_argument("--recipient", required=True)
    a = ap.parse_args()

    rpc = Rpc(a.rpc)
    chain_id = int(rpc("eth_chainId"), 16)
    deployer = Account.from_mnemonic(a.deployer_mnemonic)
    relayer = Account.from_mnemonic(a.relayer_mnemonic)
    recipient = to_checksum_address(a.recipient)
    results = []

    def record(tid, title, ok, evidence):
        results.append({"id": tid, "title": title, "ok": bool(ok), "evidence": evidence})

    def send(acct, to, value, data, gas):
        nonce = int(rpc("eth_getTransactionCount", acct.address, "pending"), 16)
        price = int(rpc("eth_gasPrice"), 16)
        tx = {"type": 2, "chainId": chain_id, "nonce": nonce, "value": value, "data": data, "gas": gas,
              "maxFeePerGas": price * 2 + 10**9, "maxPriorityFeePerGas": 10**9}
        if to:
            tx["to"] = to
        signed = acct.sign_transaction(tx)
        raw = getattr(signed, "raw_transaction", None) or getattr(signed, "rawTransaction")
        h = rpc("eth_sendRawTransaction", "0x" + raw.hex().removeprefix("0x"))
        for _ in range(60):
            receipt = rpc("eth_getTransactionReceipt", h)
            if receipt:
                return receipt
            time.sleep(1)
        raise RuntimeError(f"no receipt for {h}")

    def balance(addr):
        return int(rpc("eth_getBalance", addr, "latest"), 16)

    def digest(wallet, to, value, data, n):
        call = selector("digest(address,uint256,bytes,uint256)") + encode(
            ["address", "uint256", "bytes", "uint256"], [to, value, data, n])
        return bytes.fromhex(rpc("eth_call", {"to": wallet, "data": "0x" + call.hex()}, "latest")[2:])

    def execute(wallet, to, value, data, pk, sig):
        call = selector("execute(address,uint256,bytes,bytes,bytes)") + encode(
            ["address", "uint256", "bytes", "bytes", "bytes"], [to, value, data, pk, sig])
        return send(relayer, wallet, 0, call, 1_500_000)

    # --- deploy a wallet owned only by a post-quantum key ---
    pq_pk, pq_sk = ML_DSA_65.keygen()
    code = bytes.fromhex(ART["bytecode"][2:]) + encode(["bytes32"], [keccak(pq_pk)])
    receipt = send(deployer, None, 0, code, 3_000_000)
    wallet = receipt.get("contractAddress")
    if receipt.get("status") != "0x1" or not wallet:
        record("PQ-01", "Deploy a quantum-safe wallet", False, f"deploy failed: {receipt}")
        print(json.dumps(results[-1]))
        return 1
    wallet = to_checksum_address(wallet)
    send(deployer, wallet, 5 * COIN, b"", 100_000)
    record("PQ-01", "Deploy a wallet owned only by an ML-DSA-65 key", balance(wallet) == 5 * COIN,
           f"wallet {wallet} holds {balance(wallet) / COIN} QDM, deploy gas {int(receipt['gasUsed'], 16)}")

    # --- PQ-02: a valid post-quantum signature moves money ---
    before = balance(recipient)
    d0 = digest(wallet, recipient, COIN, b"", 0)
    sig0 = ML_DSA_65.sign(pq_sk, d0)
    r = execute(wallet, recipient, COIN, b"", pq_pk, sig0)
    got = balance(recipient) - before
    record("PQ-02", "Transfer signed only with a post-quantum key", r["status"] == "0x1" and got == COIN,
           f"status {r['status']}, recipient +{got / COIN} QDM, gas {int(r['gasUsed'], 16)}, "
           f"signature {len(sig0)} bytes, public key {len(pq_pk)} bytes")

    # --- PQ-03: replaying the same signature fails ---
    before = balance(recipient)
    r = execute(wallet, recipient, COIN, b"", pq_pk, sig0)
    record("PQ-03", "Replay of a used signature is rejected", r["status"] == "0x0" and balance(recipient) == before,
           f"status {r['status']}")

    # --- PQ-04: one flipped bit in the signature fails ---
    d1 = digest(wallet, recipient, COIN, b"", 1)
    bad = bytearray(ML_DSA_65.sign(pq_sk, d1))
    bad[1234] ^= 0x01
    r = execute(wallet, recipient, COIN, b"", pq_pk, bytes(bad))
    record("PQ-04", "Signature with one changed bit is rejected", r["status"] == "0x0", f"status {r['status']}")

    # --- PQ-05: the relayer cannot redirect a signed payment to itself ---
    good = ML_DSA_65.sign(pq_sk, d1)
    r = execute(wallet, relayer.address, 2 * COIN, b"", pq_pk, good)
    record("PQ-05", "Relayer cannot redirect or enlarge a signed payment", r["status"] == "0x0",
           f"status {r['status']}")

    # --- PQ-06: someone else's post-quantum key cannot spend ---
    o_pk, o_sk = ML_DSA_65.keygen()
    r = execute(wallet, recipient, COIN, b"", o_pk, ML_DSA_65.sign(o_sk, d1))
    record("PQ-06", "A different post-quantum key cannot spend", r["status"] == "0x0", f"status {r['status']}")

    # --- PQ-07: the ECDSA deployer has no power over the wallet ---
    rot = selector("rotateKey(bytes32)") + encode(["bytes32"], [keccak(o_pk)])
    r = send(deployer, wallet, 0, rot, 200_000)
    record("PQ-07", "The ECDSA account that deployed it has no control", r["status"] == "0x0",
           f"direct rotateKey from deployer: status {r['status']}")

    for x in results:
        print(json.dumps(x))
    return 0 if all(x["ok"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
