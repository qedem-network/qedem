#!/usr/bin/env python3
"""Can existing wallets (MetaMask, Trust Wallet, Rabby, Keplr…) use the live network?

Renders the real listing files (wallets/render.py) with this devnet's endpoints and checks them,
and the chain, the way wallets do. Prints one JSON line per check.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

from eth_account import Account

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
Account.enable_unaudited_hdwallet_features()


def report(id_, title, ok, evidence):
    print(json.dumps({"id": id_, "title": title, "ok": bool(ok), "evidence": str(evidence)[:300]}), flush=True)


def rpc(url, method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        out = json.load(r)
    if out.get("error"):
        raise RuntimeError(f"{method}: {out['error']}")
    return out["result"]


def rest(url, path):
    with urllib.request.urlopen(url.rstrip("/") + path, timeout=20) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--evm-rpc", required=True)
    ap.add_argument("--cosmos-rpc", required=True)
    ap.add_argument("--rest", required=True)
    ap.add_argument("--cosmos-chain-id", required=True)
    ap.add_argument("--evm-chain-id", type=int, required=True)
    ap.add_argument("--payer-mnemonic", required=True)
    ap.add_argument("--receiver", required=True)
    a = ap.parse_args()

    # Render the real listing files with this devnet's endpoints.
    cfg = json.load(open(os.path.join(ROOT, "wallets", "network.json")))
    cfg.update({"evm_chain_id": a.evm_chain_id, "cosmos_chain_id": a.cosmos_chain_id, "rpc": [a.evm_rpc],
                "cosmos_rpc": [a.cosmos_rpc], "rest": [a.rest]})
    tmp = tempfile.mkdtemp()
    cfg_path = os.path.join(tmp, "network.json")
    json.dump(cfg, open(cfg_path, "w"))
    subprocess.run([sys.executable, os.path.join(ROOT, "wallets", "render.py"), "--config", cfg_path, "--out", tmp],
                   check=True, capture_output=True)
    chainlist = json.load(open(os.path.join(tmp, "chainlist", f"eip155-{a.evm_chain_id}.json")))
    keplr = json.load(open(os.path.join(tmp, "keplr", "cosmos", f"{a.cosmos_chain_id}.json")))

    # WAL-01: every JSON-RPC call MetaMask / Trust Wallet make when you add a network and open it.
    url = a.evm_rpc
    got, bad = {}, []
    checks = {
        "eth_chainId": lambda r: int(r, 16) == a.evm_chain_id,
        "net_version": lambda r: str(r) == str(a.evm_chain_id),
        "eth_blockNumber": lambda r: int(r, 16) > 0,
        "eth_gasPrice": lambda r: int(r, 16) >= cfg["min_gas_price"],
        "eth_maxPriorityFeePerGas": lambda r: int(r, 16) >= 0,
        "web3_clientVersion": lambda r: isinstance(r, str) and len(r) > 0,
        "eth_syncing": lambda r: r is False,
    }
    for m, ok in checks.items():
        try:
            got[m] = rpc(url, m)
            if not ok(got[m]):
                bad.append(f"{m}={got[m]}")
        except Exception as e:  # noqa: BLE001
            bad.append(f"{m}: {e}")
    try:
        fh = rpc(url, "eth_feeHistory", ["0x4", "latest", [25, 50, 75]])
        if not fh.get("baseFeePerGas"):
            bad.append("eth_feeHistory has no baseFeePerGas")
        blk = rpc(url, "eth_getBlockByNumber", ["latest", False])
        if "baseFeePerGas" not in blk:
            bad.append("latest block has no baseFeePerGas (EIP-1559)")
        acct = Account.from_mnemonic(a.payer_mnemonic)
        est = int(rpc(url, "eth_estimateGas", [{"from": acct.address, "to": a.receiver, "value": hex(10**17)}]), 16)
        if est != 21000:
            bad.append(f"eth_estimateGas for a transfer = {est}, expected 21000")
        if rpc(url, "eth_getCode", [a.receiver, "latest"]) not in ("0x", "0x0"):
            bad.append("eth_getCode of a plain account is not empty")
    except Exception as e:  # noqa: BLE001
        bad.append(str(e))
    report("WAL-01", "Every JSON-RPC call MetaMask / Trust Wallet make works", not bad,
           "; ".join(bad) or f"chainId {int(got['eth_chainId'], 16)}, client {got['web3_clientVersion']}, "
                              f"gasPrice {int(got['eth_gasPrice'], 16)} wei, fee history and EIP-1559 blocks present")

    # WAL-02: a fee calculated the way MetaMask does it (fee history + priority fee, type-2 transaction) goes through.
    try:
        base = int(rpc(url, "eth_getBlockByNumber", ["latest", False])["baseFeePerGas"], 16)
        tip = int(rpc(url, "eth_maxPriorityFeePerGas"), 16)
        acct = Account.from_mnemonic(a.payer_mnemonic)
        before = int(rpc(url, "eth_getBalance", [a.receiver, "latest"]), 16)
        tx = {"type": 2, "chainId": a.evm_chain_id, "nonce": int(rpc(url, "eth_getTransactionCount", [acct.address, "pending"]), 16),
              "to": a.receiver, "value": 10**17, "gas": 21000, "maxPriorityFeePerGas": tip, "maxFeePerGas": base * 2 + tip}
        h = rpc(url, "eth_sendRawTransaction", ["0x" + acct.sign_transaction(tx).raw_transaction.hex().removeprefix("0x")])
        rec = None
        for _ in range(40):
            rec = rpc(url, "eth_getTransactionReceipt", [h])
            if rec:
                break
            import time
            time.sleep(0.5)
        after = int(rpc(url, "eth_getBalance", [a.receiver, "latest"]), 16)
        fee = int(rec["gasUsed"], 16) * int(rec["effectiveGasPrice"], 16) if rec else 0
        report("WAL-02", "Payment with a MetaMask-style fee (EIP-1559)", rec and int(rec["status"], 16) == 1 and after - before == 10**17,
               f"status {rec and rec['status']}, receiver +{(after - before) / 1e18} QDM, fee {fee / 1e18} QDM")
    except Exception as e:  # noqa: BLE001
        report("WAL-02", "Payment with a MetaMask-style fee (EIP-1559)", False, e)

    # WAL-03: what the listing says is what the chain is (so wallets show the right name, symbol and decimals).
    try:
        md = rest(a.rest, f"/cosmos/bank/v1beta1/denoms_metadata/{cfg['base_denom']}")["metadata"]
        exp = max(u.get("exponent", 0) for u in md["denom_units"])
        ok = (chainlist["chainId"] == a.evm_chain_id and chainlist["nativeCurrency"]["decimals"] == exp
              and chainlist["nativeCurrency"]["symbol"] == md["symbol"])
        report("WAL-03", "Listing file matches the chain (chain id, symbol, decimals)", ok,
               f"listing {chainlist['nativeCurrency']} chainId {chainlist['chainId']}; chain metadata symbol {md['symbol']}, decimals {exp}")
    except Exception as e:  # noqa: BLE001
        report("WAL-03", "Listing file matches the chain (chain id, symbol, decimals)", False, e)

    # WAL-04: Keplr config matches the Cosmos side (chain id and address prefix).
    try:
        net = rest(a.rest, "/cosmos/base/tendermint/v1beta1/node_info")["default_node_info"]["network"]
        gov = rest(a.rest, "/cosmos/auth/v1beta1/module_accounts/gov")
        addr = json.dumps(gov).split('"address": "')[1].split('"')[0]
        prefix = keplr["bech32Config"]["bech32PrefixAccAddr"]
        report("WAL-04", "Keplr config matches the chain (chain id, address prefix)",
               net == keplr["chainId"] and addr.startswith(prefix + "1"),
               f"node network {net}, Keplr chainId {keplr['chainId']}, gov address {addr[:20]}… prefix {prefix}")
    except Exception as e:  # noqa: BLE001
        report("WAL-04", "Keplr config matches the chain (chain id, address prefix)", False, e)

    # WAL-05: the files we would submit pass the official schemas of ethereum-lists and the Cosmos chain-registry.
    try:
        from jsonschema import validators
        sd = os.path.join(ROOT, "wallets", "schemas")
        pairs = [("ethereum-lists.chainSchema.json", f"chainlist/eip155-{a.evm_chain_id}.json"),
                 ("chain-registry.chain.schema.json", f"chain-registry/{cfg['slug']}/chain.json"),
                 ("chain-registry.assetlist.schema.json", f"chain-registry/{cfg['slug']}/assetlist.json")]
        errs = []
        for s, d in pairs:
            schema = json.load(open(os.path.join(sd, s)))
            doc = json.load(open(os.path.join(tmp, d)))
            for e in validators.validator_for(schema)(schema).iter_errors(doc):
                errs.append(f"{d}: {e.message[:80]}")
        report("WAL-05", "Submission files pass the official Chainlist and chain-registry schemas", not errs,
               "; ".join(errs[:3]) or ", ".join(d for _, d in pairs))
    except ImportError:
        report("WAL-05", "Submission files pass the official schemas", False, "pip install jsonschema")


if __name__ == "__main__":
    main()
