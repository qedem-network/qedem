#!/usr/bin/env python3
"""Attacks through the EVM (MetaMask-style) side of the live network.

Each attack prints one JSON line {"id", "title", "ok", "evidence"}; ok=true
means the network DEFENDED itself (the attack failed and nothing moved), or,
for the flood test, that the chain kept working.

Needs: pip install eth-account   (eth-abi comes with it)
"""
import argparse
import json
import os
import time
import urllib.request

from eth_abi import encode
from eth_account import Account
from eth_utils import keccak

Account.enable_unaudited_hdwallet_features()

STAKING = "0x0000000000000000000000000000000000000800"
MLDSA = "0x0000000000000000000000000000000000000900"


class RPCError(Exception):
    pass


def rpc(url, method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        out = json.load(r)
    if out.get("error"):
        raise RPCError(str(out["error"]))
    return out["result"]


def report(id_, title, ok, evidence):
    print(json.dumps({"id": id_, "title": title, "ok": bool(ok), "evidence": str(evidence)[:300]}), flush=True)


class Chain:
    def __init__(self, url):
        self.url = url
        self.chain_id = int(rpc(url, "eth_chainId", []), 16)
        self.gas_price = int(rpc(url, "eth_gasPrice", []), 16) * 2

    def balance(self, addr):
        return int(rpc(self.url, "eth_getBalance", [addr, "latest"]), 16)

    def nonce(self, addr):
        return int(rpc(self.url, "eth_getTransactionCount", [addr, "pending"]), 16)

    def height(self):
        return int(rpc(self.url, "eth_blockNumber", []), 16)

    def sign(self, acct, to, value=0, data=b"", gas=21000, nonce=None, chain_id=None, gas_price=None):
        tx = {
            "nonce": self.nonce(acct.address) if nonce is None else nonce,
            "gasPrice": self.gas_price if gas_price is None else gas_price,
            "gas": gas, "to": to, "value": value, "data": data,
            "chainId": self.chain_id if chain_id is None else chain_id,
        }
        return "0x" + acct.sign_transaction(tx).raw_transaction.hex().removeprefix("0x")

    def send_raw(self, raw):
        return rpc(self.url, "eth_sendRawTransaction", [raw])

    def receipt(self, h, timeout=40):
        end = time.time() + timeout
        while time.time() < end:
            r = rpc(self.url, "eth_getTransactionReceipt", [h])
            if r:
                return r
            time.sleep(0.5)
        return None


def selector(sig):
    return keccak(text=sig)[:4]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--attacker-mnemonic", required=True)
    ap.add_argument("--victim", required=True, help="EVM address whose QDM the attacker tries to move")
    ap.add_argument("--receiver", required=True)
    ap.add_argument("--validator", required=True, help="valoper address for the staking precompile attack")
    ap.add_argument("--flood", type=int, default=200)
    a = ap.parse_args()

    c = Chain(a.rpc)
    atk = Account.from_mnemonic(a.attacker_mnemonic)
    one = 10**18

    # EVM-01: a transaction signed for another chain (Ethereum mainnet, id 1) must not run here.
    before = c.balance(a.receiver)
    raw = c.sign(atk, a.receiver, value=one, chain_id=1)
    try:
        h = c.send_raw(raw)
        r = c.receipt(h, 15)
        moved = c.balance(a.receiver) - before
        report("EVM-01", "Transaction signed for another chain is rejected", r is None and moved == 0,
               f"accepted hash {h}, receipt {r and r.get('status')}, receiver delta {moved}")
    except RPCError as e:
        report("EVM-01", "Transaction signed for another chain is rejected", c.balance(a.receiver) == before, f"rejected: {e}")

    # EVM-02: the same signed transaction sent twice moves the money only once.
    before = c.balance(a.receiver)
    raw = c.sign(atk, a.receiver, value=one)
    h = c.send_raw(raw)
    c.receipt(h)
    try:
        h2 = c.send_raw(raw)
        second = f"second send returned {h2}"
    except RPCError as e:
        second = f"second send rejected: {e}"
    time.sleep(3)
    moved = c.balance(a.receiver) - before
    report("EVM-02", "Replaying a signed transaction moves money only once", moved == one,
           f"receiver +{moved / one} QDM; {second}")

    # EVM-03: a fee below the network minimum is refused (no free spam).
    try:
        h = c.send_raw(c.sign(atk, a.receiver, value=1, gas_price=1))
        r = c.receipt(h, 12)
        report("EVM-03", "Transaction paying almost no fee is refused", r is None, f"accepted {h}, receipt {r}")
    except RPCError as e:
        report("EVM-03", "Transaction paying almost no fee is refused", True, f"rejected: {e}")

    # EVM-04: the attacker asks the staking precompile to stake the VICTIM's coins.
    vbefore = c.balance(a.victim)
    data = selector("delegate(address,string,uint256)") + encode(
        ["address", "string", "uint256"], [a.victim, a.validator, 5 * one])
    try:
        h = c.send_raw(c.sign(atk, STAKING, data=data, gas=300000))
        r = c.receipt(h)
        status = r and int(r["status"], 16)
        ev = f"tx {h} status {status}"
    except RPCError as e:
        status, ev = None, f"rejected: {e}"
    vafter = c.balance(a.victim)
    report("EVM-04", "Contract call cannot stake or move someone else's QDM", status != 1 and vafter == vbefore,
           f"{ev}; victim balance change {vafter - vbefore}")

    # EVM-05: abusing the post-quantum precompile: huge or garbage input returns "invalid" without breaking anything.
    try:
        big = rpc(c.url, "eth_call", [{"to": MLDSA, "data": "0x" + "ab" * 65536, "gas": hex(5_000_000)}, "latest"])
        junk = rpc(c.url, "eth_call", [{"to": MLDSA, "data": "0x" + os.urandom(32 + 1952 + 3309).hex()}, "latest"])
        zero = "0x" + "00" * 32
        report("EVM-05", "Garbage input to the quantum-safe verifier is rejected safely",
               big == zero and junk == zero, f"64 KB input -> {big[:10]}…; random key+signature -> {junk[:10]}…")
    except RPCError as e:
        report("EVM-05", "Garbage input to the quantum-safe verifier is rejected safely", False, f"error: {e}")

    # EVM-06: flood — many transactions at once; the chain must include them all and keep producing blocks.
    n = a.flood
    start_nonce = c.nonce(atk.address)
    h0 = c.height()
    t0 = time.time()
    hashes, refused = [], 0
    for i in range(n):
        try:
            hashes.append(c.send_raw(c.sign(atk, a.receiver, value=1, nonce=start_nonce + i)))
        except RPCError:
            refused += 1
    sent_s = time.time() - t0
    ok_count = 0
    for h in hashes:
        r = c.receipt(h, 90)
        if r and int(r["status"], 16) == 1:
            ok_count += 1
    total_s = time.time() - t0
    # "Keeps going": a block after the flood. Larger blocks (gen3, 25M gas) can take all 200 in one block,
    # so wait for the next one instead of requiring the flood itself to span two blocks.
    h_done, end = c.height(), time.time() + 30
    while c.height() <= h_done and time.time() < end:
        time.sleep(1)
    blocks = c.height() - h0
    report("EVM-06", f"Flood of {n} transactions: all included, chain keeps going",
           ok_count == n and refused == 0 and blocks >= 2,
           f"{ok_count}/{n} confirmed, {refused} refused at the door, sent in {sent_s:.1f}s, "
           f"all confirmed after {total_s:.1f}s across {blocks} blocks")


if __name__ == "__main__":
    main()
