#!/usr/bin/env python3
"""Generate every wallet / directory listing file from wallets/network.json.

  python3 wallets/render.py [--config wallets/network.json] [--out wallets/out] [--check]

network.json describes the MAINNET at the top level (EVM 1618033, qedem-1) and the public testnet
under "testnet" (EVM 16180339, qedem-testnet-1), whose keys override the top level. A network is
rendered only into the listings its data supports: with no RPC (mainnet today) there is no Keplr
file, no add-network button and no wallet-params; with no explorer, no Trust Wallet info.

Writes, per network:
  chainlist/eip155-<id>.json                    -> PR to github.com/ethereum-lists/chains (Chainlist, MetaMask, Rabby, viem…)
  keplr/cosmos/<cosmos_chain_id>.json           -> github.com/chainapsis/keplr-chain-registry
And for the mainnet only:
  trustwallet/blockchains/<slug>/info/info.json -> github.com/trustwallet/assets (coin info; native support needs Trust Wallet BD)
  chain-registry/<slug>/chain.json, assetlist.json -> github.com/cosmos/chain-registry (Keplr, Leap, Cosmos explorers)
  (the testnet chain-registry entry is curated by hand in registry/chain-registry/testnets/qedemtestnet)
Plus, for every network with an RPC:
  add-network.html                              -> one-click "Add network" page (EIP-3085 + Keplr suggestChain)
  wallet-params.txt                             -> what a user types into "Add custom network" by hand

--check asks every listed endpoint whether it really is that network (EVM chain id, CometBFT and
REST chain id, explorer, faucet, logo) and exits 1 if any answer is wrong. A mainnet entry that
pointed at the testnet RPC is exactly what MetaMask and Rabby refuse to add.
"""
import argparse
import html
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def networks(cfg):
    """[(kind, config)]: the top level (mainnet), then the testnet merged over it.

    The testnet is skipped when it has the top level's EVM chain id: scripts/lib/wallet_compat.py
    points the top level at a test network and reads back that chain id's files, and the top level
    must win there.
    """
    top = {k: v for k, v in cfg.items() if k != "testnet"}
    out = [("mainnet", top)]
    if cfg.get("testnet") and cfg["testnet"].get("evm_chain_id") != top["evm_chain_id"]:
        out.append(("testnet", {**top, **cfg["testnet"]}))
    return out


def chainlist(c):
    entry = {
        "name": c["name"],
        "chain": c["symbol"],
        "rpc": c["rpc"],
        "faucets": c["faucets"],
        "nativeCurrency": {"name": c["coin_name"], "symbol": c["symbol"], "decimals": c["decimals"]},
        "features": [{"name": "EIP155"}, {"name": "EIP1559"}],
        "infoURL": c["website"],
        "shortName": c["short_name"],
        "chainId": c["evm_chain_id"],
        "networkId": c["evm_chain_id"],
        # ethereum-lists gives every testnet slip44 1; the wallet still derives keys on coin type 60.
        "slip44": c.get("chainlist_slip44", c["slip44"]),
    }
    if c["explorer"]:
        entry["explorers"] = [{"name": f"{c['coin_name']} Explorer", "url": c["explorer"],
                               "standard": c.get("explorer_standard", "EIP3091")}]
    entry["status"] = c["status"]
    return entry


def trustwallet(c):
    return {
        "name": c["name"],
        "website": c["website"],
        "description": c["description"],
        "explorer": c["explorer"],
        "symbol": c["symbol"],
        "type": "coin",
        "decimals": c["decimals"],
        "status": "active",
        "links": [{"name": "github", "url": c["github"]}],
    }


def chain_registry(c):
    apis = {k: [{"address": u} for u in c[src]] for k, src in
            [("rpc", "cosmos_rpc"), ("rest", "rest"), ("grpc", "grpc"), ("evm-http-jsonrpc", "rpc")] if c[src]}
    chain = {
        "$schema": "../chain.schema.json",
        "chain_name": c["slug"],
        "status": "upcoming" if c["status"] == "incubating" else "live",
        "network_type": "mainnet",
        "pretty_name": c["name"],
        "chain_type": "cosmos",
        "chain_id": c["cosmos_chain_id"],
        "bech32_prefix": c["bech32_prefix"],
        "daemon_name": "ownershipd",
        "slip44": c["slip44"],
        "key_algos": ["ethsecp256k1"],
        "extra_codecs": ["ethermint"],
        "fees": {"fee_tokens": [{"denom": c["base_denom"], "fixed_min_gas_price": c["min_gas_price"],
                                  "low_gas_price": c["min_gas_price"], "average_gas_price": c["min_gas_price"] * 2,
                                  "high_gas_price": c["min_gas_price"] * 4}]},
        "staking": {"staking_tokens": [{"denom": c["base_denom"]}]},
        "codebase": {"git_repo": c["github"]},
        "description": c["description"],
    }
    if apis:
        chain["apis"] = apis
    if c["explorer"]:
        chain["explorers"] = [{"kind": "blockscout", "url": c["explorer"]}]
    assets = {
        "$schema": "../assetlist.schema.json",
        "chain_name": c["slug"],
        "assets": [{
            "description": c["description"],
            "denom_units": [{"denom": c["base_denom"], "exponent": 0},
                            {"denom": c["display_denom"], "exponent": c["decimals"]}],
            "base": c["base_denom"],
            "name": c["coin_name"],
            "display": c["display_denom"],
            "symbol": c["symbol"],
            "type_asset": "sdk.coin",
            # chain-registry only accepts logos stored in its own repo: add <slug>/images/<slug>.png to the PR
            "logo_URIs": {"png": f"https://raw.githubusercontent.com/cosmos/chain-registry/master/{c['slug']}/images/{c['slug']}.png"},
            "images": [{"png": f"https://raw.githubusercontent.com/cosmos/chain-registry/master/{c['slug']}/images/{c['slug']}.png"}],
        }],
    }
    return chain, assets


def keplr(c):
    cur = {"coinDenom": c["symbol"], "coinMinimalDenom": c["base_denom"], "coinDecimals": c["decimals"]}
    p = c["bech32_prefix"]
    return {
        "rpc": c["cosmos_rpc"][0],
        "rest": c["rest"][0],
        "evm": {"chainId": c["evm_chain_id"], "rpc": c["rpc"][0]},
        "chainId": c["cosmos_chain_id"],
        "chainName": c["name"],
        "chainSymbolImageUrl": c["logo_url"],
        "stakeCurrency": cur,
        "bip44": {"coinType": c["slip44"]},
        "bech32Config": {"bech32PrefixAccAddr": p, "bech32PrefixAccPub": p + "pub",
                         "bech32PrefixValAddr": p + "valoper", "bech32PrefixValPub": p + "valoperpub",
                         "bech32PrefixConsAddr": p + "valcons", "bech32PrefixConsPub": p + "valconspub"},
        "currencies": [cur],
        "feeCurrencies": [{**cur, "gasPriceStep": {"low": c["min_gas_price"], "average": c["min_gas_price"] * 2,
                                                   "high": c["min_gas_price"] * 4}}],
        # eth-secp256k1-cosmos: Keplr requires it for chains built on github.com/cosmos/evm (accounts are
        # /cosmos.evm.crypto.v1.ethsecp256k1.PubKey). Without it Keplr signs Cosmos txs with the wrong key type.
        "features": ["eth-address-gen", "eth-key-sign", "eth-secp256k1-cosmos"],
    }


def evm_add(c):
    return {"chainId": hex(c["evm_chain_id"]), "chainName": c["name"],
            "nativeCurrency": {"name": c["coin_name"], "symbol": c["symbol"], "decimals": c["decimals"]},
            "rpcUrls": c["rpc"], **({"blockExplorerUrls": [c["explorer"]]} if c["explorer"] else {})}


def add_network_page(nets):
    """nets: [(config, keplr json)] for every network that has an RPC."""
    sections = []
    for i, (c, _) in enumerate(nets):
        rows = "".join(f"<tr><th>{html.escape(a)}</th><td><code>{html.escape(str(b))}</code></td></tr>"
                       for a, b in [("Network name", c["name"]), ("RPC URL", c["rpc"][0]), ("Chain ID", c["evm_chain_id"]),
                                    ("Currency symbol", c["symbol"]), ("Decimals", c["decimals"]),
                                    ("Block explorer", c["explorer"] or "none yet")])
        faucet = (f'<p>Free test {html.escape(c["symbol"])}: <a href="{html.escape(c["faucets"][0])}">'
                  f'{html.escape(c["faucets"][0])}</a></p>') if c["faucets"] else ""
        sections.append(f"""<section>
<h2>{html.escape(c['name'])}</h2>
<button data-evm="{i}">Add to my EVM wallet</button><button data-keplr="{i}">Add to Keplr</button>
{faucet}<table>{rows}</table>
</section>""")
    title = " / ".join(c["name"] for c, _ in nets)
    symbol = nets[0][0]["symbol"]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Add {html.escape(title)} to your wallet</title>
<style>
 body{{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 20px;color:#1d1d1f}}
 button{{font:inherit;padding:12px 18px;margin:6px 8px 6px 0;border:0;border-radius:10px;background:#1d1d1f;color:#fff;cursor:pointer}}
 table{{border-collapse:collapse;margin-top:16px}} th,td{{text-align:left;padding:6px 12px 6px 0;border-bottom:1px solid #ddd}}
 #msg{{margin-top:12px;min-height:1.5em}}
</style></head><body>
<h1>Add {html.escape(title)}</h1>
<p>One click adds the network and the {html.escape(symbol)} coin to MetaMask, Trust Wallet (extension or in-app browser), Rabby, Coinbase Wallet, OKX or Keplr.</p>
<div id="msg"></div>
{''.join(sections)}
<h2>Or type it in by hand</h2>
<p>Trust Wallet app: Manage crypto → + → Network tab. MetaMask: Networks → Add network → Add manually.</p>
<script>
const ADD = {json.dumps([evm_add(c) for c, _ in nets])};
const KEPLR = {json.dumps([k for _, k in nets])};
const msg = t => document.getElementById('msg').textContent = t;
document.querySelectorAll('[data-evm]').forEach(b => b.onclick = async () => {{
  const add = ADD[b.dataset.evm];
  if (!window.ethereum) return msg('No wallet found in this browser. Open this page inside your wallet app, or add the network by hand below.');
  try {{ await window.ethereum.request({{method: 'wallet_addEthereumChain', params: [add]}}); msg('Added. Your wallet now shows ' + add.nativeCurrency.symbol + ' on ' + add.chainName + '.'); }}
  catch (e) {{ msg('Not added: ' + (e && e.message ? e.message : e)); }}
}});
document.querySelectorAll('[data-keplr]').forEach(b => b.onclick = async () => {{
  const k = KEPLR[b.dataset.keplr];
  if (!window.keplr) return msg('Keplr is not installed in this browser.');
  try {{ await window.keplr.experimentalSuggestChain(k); await window.keplr.enable(k.chainId); msg('Added to Keplr: ' + k.chainName + '.'); }}
  catch (e) {{ msg('Not added: ' + (e && e.message ? e.message : e)); }}
}});
</script></body></html>
"""


def wallet_params(nets):
    return "\n".join(f"Network name: {c['name']}\nRPC URL: {c['rpc'][0]}\nChain ID: {c['evm_chain_id']}\n"
                     f"Symbol: {c['symbol']}\nDecimals: {c['decimals']}\nBlock explorer: {c['explorer'] or 'none yet'}\n"
                     for c, _ in nets)


# ---- --check: ask every endpoint whether it really is the network the files say ----

def _get(url, body=None):
    req = urllib.request.Request(url, data=body, headers={"User-Agent": "qedem-render-check", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def check(kind, c):
    bad = []

    def probe(label, fn):
        try:
            ok, got = fn()
        except Exception as e:  # noqa: BLE001 — any failure is a failed check
            ok, got = False, f"{type(e).__name__}: {e}"
        print(f"  {'PASS' if ok else 'FAIL'}  {kind} {label}{'' if ok else '  -> ' + str(got)}")
        if not ok:
            bad.append(label)

    for u in c["rpc"]:
        def evm(u=u):
            _, _, b = _get(u, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}).encode())
            got = int(json.loads(b)["result"], 16)
            return got == c["evm_chain_id"], got
        probe(f"EVM RPC {u} is chain {c['evm_chain_id']}", evm)
    for u in c["cosmos_rpc"]:
        def comet(u=u):
            got = json.loads(_get(u.rstrip("/") + "/status")[2])["result"]["node_info"]["network"]
            return got == c["cosmos_chain_id"], got
        probe(f"CometBFT {u} is {c['cosmos_chain_id']}", comet)
    for u in c["rest"]:
        def rest(u=u):
            got = json.loads(_get(u.rstrip("/") + "/cosmos/base/tendermint/v1beta1/node_info")[2])["default_node_info"]["network"]
            return got == c["cosmos_chain_id"], got
        probe(f"REST {u} is {c['cosmos_chain_id']}", rest)
    for u in ([c["explorer"]] if c["explorer"] else []) + c["faucets"]:
        probe(f"{u} answers", lambda u=u: (_get(u)[0] == 200, "not 200"))
    if c["rpc"]:  # the logo is only shown by the listings a network with an RPC produces
        def logo():
            status, ctype, _ = _get(c["logo_url"])
            return status == 200 and ctype.startswith("image/"), f"{status} {ctype}"
        probe(f"logo {c['logo_url']} is an image", logo)
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "network.json"))
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--check", action="store_true", help="ask every listed endpoint whether it is that network")
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))

    def write(rel, obj):
        p = os.path.join(a.out, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
        return rel

    files, live = [], []
    for kind, c in networks(cfg):
        files.append(write(f"chainlist/eip155-{c['evm_chain_id']}.json", chainlist(c)))
        if kind == "mainnet":
            if c["explorer"]:
                files.append(write(f"trustwallet/blockchains/{c['slug']}/info/info.json", trustwallet(c)))
            chain, assets = chain_registry(c)
            files.append(write(f"chain-registry/{c['slug']}/chain.json", chain))
            files.append(write(f"chain-registry/{c['slug']}/assetlist.json", assets))
        if c["rpc"] and c["cosmos_rpc"] and c["rest"]:
            k = keplr(c)
            files.append(write(f"keplr/cosmos/{c['cosmos_chain_id']}.json", k))
            live.append((c, k))
    if live:
        files.append(write("add-network.html", add_network_page(live)))
        files.append(write("wallet-params.txt", wallet_params(live)))
    print("\n".join(os.path.join(a.out, f) for f in files))

    if a.check:
        print("\nlive check")
        bad = [b for kind, c in networks(cfg) for b in check(kind, c)]
        print(f"\n{'all endpoints match' if not bad else str(len(bad)) + ' check(s) failed'}")
        sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
