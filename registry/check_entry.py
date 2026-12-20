#!/usr/bin/env python3
"""Check the Qedem chain-registry draft (registry/chain-registry/testnets/qedemtestnet).

  1. validates chain.json and assetlist.json against the schemas currently on cosmos/chain-registry master
  2. repeats the registry CI rules that matter for this entry (folder name, fee and staking denoms, gas
     price order, endpoint formats, images)
  3. asks every listed endpoint a real question and compares the answer with the JSON

Run:   python -I registry/check_entry.py          (needs: pip install "jsonschema[format-nongpl]")
Exit code 0 only if everything passed. Read-only: it posts nothing to GitHub.
"""
import json
import socket
import ssl
import struct
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from jsonschema import Draft7Validator, FormatChecker

EVM_CHAIN_ID = 16180339          # docs/reports/chain-id.md; the registry schema has no field for it
DIR = Path(__file__).resolve().parent / "chain-registry" / "testnets" / "qedemtestnet"
RAW = "https://raw.githubusercontent.com/cosmos/chain-registry/master/"
IMG_PREFIX = RAW + "testnets/qedemtestnet/"
failures = 0


def check(cond, msg, detail=""):
    global failures
    failures += 0 if cond else 1
    print(("PASS  " if cond else "FAIL  ") + msg + (f"   [{detail}]" if detail else ""))
    return cond


def fetch(url, data=None, headers=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "qedem-registry-check", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def get_json(url):
    return json.loads(fetch(url)[1])


def evm(url, method, params=()):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    return json.loads(fetch(url, body, {"Content-Type": "application/json"})[1])["result"]


def ws_handshake(url):
    u = urlparse(url)
    with socket.create_connection((u.hostname, u.port or 443), 10) as s, \
            ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname) as t:
        t.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        return t.recv(64).split(b"\r\n")[0].decode()


# ---------------------------------------------------------------- 1. schemas
chain = json.loads((DIR / "chain.json").read_text(encoding="utf-8"))
assets = json.loads((DIR / "assetlist.json").read_text(encoding="utf-8"))
fmt = FormatChecker()
check("uri" in fmt.checkers and "uri-reference" in fmt.checkers, "format checker can check uri and uri-reference")
for name, doc in (("chain", chain), ("assetlist", assets)):
    schema = json.loads(fetch(f"{RAW}{name}.schema.json")[1])
    errs = sorted(Draft7Validator(schema, format_checker=fmt).iter_errors(doc), key=lambda e: list(e.path))
    check(not errs, f"{name}.json is valid against the live {name}.schema.json",
          "; ".join(f"{'/'.join(map(str, e.path))}: {e.message[:90]}" for e in errs[:3]))

# ---------------------------------------------------------------- 2. registry CI rules
check(chain["chain_name"] == assets["chain_name"] == DIR.name, "chain_name matches the folder and the assetlist", DIR.name)
check(DIR.parent.name == "testnets" and chain["network_type"] == "testnet", "testnet lives in testnets/")
bases = {a["base"] for a in assets["assets"]}
ft = chain["fees"]["fee_tokens"][0]
check(ft["denom"] in bases and all(t["denom"] in bases for t in chain["staking"]["staking_tokens"]),
      "fee and staking denoms exist in the assetlist")
prices = [ft[k] for k in ("fixed_min_gas_price", "low_gas_price", "average_gas_price", "high_gas_price")]
check(prices == sorted(prices), "gas prices are ordered fixed_min <= low <= average <= high", str(prices))
asset = assets["assets"][0]
units = {u["denom"]: u["exponent"] for u in asset["denom_units"]}
check(units.get(asset["base"]) == 0 and asset["display"] in units, "base unit has exponent 0, display unit exists")
for kind, urls in chain["apis"].items():
    pat_ok = all(u["address"].startswith(("wss://", "ws://") if kind == "wss" else ("https://", "http://")) for u in urls)
    check(pat_ok, f"apis.{kind} addresses have the right scheme")
images = [i for i in chain["images"]] + asset["images"]
for img in images:
    for ext, url in ((e, img[e]) for e in ("png", "svg") if e in img):
        p = DIR / url.removeprefix(IMG_PREFIX) if url.startswith(IMG_PREFIX) else None
        check(p is not None and p.exists() and p.name == p.name.lower(), f"image {ext} exists, lowercase name", url[-40:])
        if p is not None and p.exists():
            check(p.stat().st_size < 250 * 1024, f"image {p.name} is under 250 KB", f"{p.stat().st_size} bytes")
            if ext == "png":
                w, h = struct.unpack(">II", p.read_bytes()[16:24])
            else:
                import re
                w, h = map(float, re.search(r'viewBox="[\d.]+ [\d.]+ ([\d.]+) ([\d.]+)"', p.read_text()).groups())
            check(w == h, f"image {p.name} is square", f"{w:g}x{h:g}")

# ---------------------------------------------------------------- 3. live endpoints
cid = chain["chain_id"]
rpc, rest = chain["apis"]["rpc"][0]["address"], chain["apis"]["rest"][0]["address"]
eth, wss = chain["apis"]["evm-http-jsonrpc"][0]["address"], chain["apis"]["wss"][0]["address"]
try:
    st = get_json(rpc + "/status")["result"]
    check(st["node_info"]["network"] == cid and not st["sync_info"]["catching_up"], "CometBFT RPC answers, right chain, not catching up",
          f"height {st['sync_info']['latest_block_height']}")
except Exception as e:
    check(False, "CometBFT RPC answers", repr(e))
try:
    check(get_json(rest + "/cosmos/base/tendermint/v1beta1/node_info")["default_node_info"]["network"] == cid, "REST node_info reports the chain id")
    check(get_json(rest + "/cosmos/auth/v1beta1/bech32")["bech32_prefix"] == chain["bech32_prefix"], "REST bech32 prefix equals chain.json")
    md = get_json(rest + "/cosmos/bank/v1beta1/denoms_metadata")["metadatas"][0]
    check(md["base"] == asset["base"] and md["display"] == asset["display"] and md["symbol"] == asset["symbol"]
          and md["name"] == asset["name"] and {u["denom"]: u["exponent"] for u in md["denom_units"]} == units,
          "on-chain bank metadata equals assetlist.json")
    sp = get_json(rest + "/cosmos/staking/v1beta1/params")["params"]
    check(sp["bond_denom"] == chain["staking"]["staking_tokens"][0]["denom"], "bond_denom equals staking token", sp["bond_denom"])
    check(int(sp["unbonding_time"].rstrip("s")) == 21 * 86400 and chain["staking"]["lock_duration"]["time"] == "21 days",
          "unbonding time is 21 days", sp["unbonding_time"])
    fm = get_json(rest + "/cosmos/evm/feemarket/v1/params")["params"]
    check(int(float(fm["min_gas_price"])) == ft["fixed_min_gas_price"], "feemarket min_gas_price equals fixed_min_gas_price", fm["min_gas_price"])
    bf = int(float(get_json(rest + "/cosmos/evm/feemarket/v1/base_fee")["base_fee"]))
    check(bf <= ft["low_gas_price"], "current base fee is not above low_gas_price", str(bf))
except Exception as e:
    check(False, "REST answers", repr(e))
try:
    check(int(evm(eth, "eth_chainId"), 16) == EVM_CHAIN_ID, "EVM JSON-RPC eth_chainId is 16180339")
    check(int(evm(eth, "eth_blockNumber"), 16) > 0, "EVM JSON-RPC returns a block number")
    gp = int(evm(eth, "eth_gasPrice"), 16)   # = base fee x 1.125 while blocks are not full
    check(ft["low_gas_price"] <= gp <= ft["high_gas_price"], "eth_gasPrice lies between low and high gas price", str(gp))
except Exception as e:
    check(False, "EVM JSON-RPC answers", repr(e))
try:
    line = ws_handshake(wss)
    check(" 101 " in line, "CometBFT websocket upgrades (101)", line)
except Exception as e:
    check(False, "CometBFT websocket upgrades", repr(e))
try:
    code, body = fetch(chain["explorers"][0]["url"])
    check(code == 200 and b"Qedem Explorer" in body, "explorer answers")
except Exception as e:
    check(False, "explorer answers", repr(e))
print("NOTE  not listed (no public endpoint exists): apis.grpc, peers, codebase. See README.md.")

print(f"\n{'ALL CHECKS PASSED' if not failures else str(failures) + ' CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)
