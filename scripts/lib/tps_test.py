#!/usr/bin/env python3
"""Throughput test: how many plain QDM transfers per second the chain actually includes.

Run on the operator's PC against ONE node's own ports, reached through an SSH tunnel
(never through the public RPC: nginx limits it to 25 requests/s per IP):

  ssh -N -L 18545:127.0.0.1:8545 -L 26657:127.0.0.1:26657 -L 11317:127.0.0.1:1317 root@<node>
  python tps_test.py senders --count 200          # prints the cosmos addresses to fund
  python tps_test.py run --rates 25,50,100,200,400 --seconds 30

Stages run from the lowest rate up. Every stage waits until all its transactions are in
blocks, then reports what the chain included per second. The test stops early when the chain
struggles: a block gap over --max-gap seconds, or any validator missing over --max-missed blocks.
Senders are fresh keys derived from --seed (testnet only, never real money).
"""
import argparse, hashlib, json, sys, time, urllib.request
from concurrent.futures import ProcessPoolExecutor

from eth_account import Account

GAS = 21000


def http(url, payload, timeout=60):
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def get(url, timeout=20):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def rpc(url, method, params):
    r = http(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    if "error" in r:
        raise RuntimeError(r["error"])
    return r["result"]


def keys(seed, n):
    return [hashlib.sha256(f"{seed}/{i}".encode()).hexdigest() for i in range(n)]


# --- bech32 (BIP-173), to print the cosmos address of each sender for funding ---
CH = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _polymod(v):
    g = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    c = 1
    for x in v:
        b = c >> 25
        c = (c & 0x1FFFFFF) << 5 ^ x
        for i in range(5):
            c ^= g[i] if (b >> i) & 1 else 0
    return c


def bech32(hrp, data20):
    acc = bits = 0
    five = []
    for b in data20:
        acc = (acc << 8) | b
        bits += 8
        while bits >= 5:
            bits -= 5
            five.append((acc >> bits) & 31)
    if bits:
        five.append((acc << (5 - bits)) & 31)
    hv = [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]
    pm = _polymod(hv + five + [0] * 6) ^ 1
    return hrp + "1" + "".join(CH[d] for d in five + [(pm >> 5 * (5 - i)) & 31 for i in range(6)])


def sign_chunk(args):
    """Sign `count` transfers for one sender, nonces start..start+count-1 (runs in a worker process)."""
    key, start, count, chain_id, to, max_fee, tip = args
    acct = Account.from_key(key)
    out = []
    for k in range(count):
        tx = {"chainId": chain_id, "nonce": start + k, "to": to, "value": 1, "gas": GAS, "type": 2,
              "maxFeePerGas": max_fee, "maxPriorityFeePerGas": tip}
        out.append("0x" + acct.sign_transaction(tx).raw_transaction.hex().removeprefix("0x"))
    return out


def missed(rest):
    try:
        info = get(rest + "/cosmos/slashing/v1beta1/signing_infos?pagination.limit=200")["info"]
        return {i["address"]: int(i["missed_blocks_counter"]) for i in info}
    except Exception:
        return {}


def block_info(comet, h):
    b = get(f"{comet}/block?height={h}")["result"]["block"]
    t = b["header"]["time"]
    # 2026-12-07T21:49:37.123456789Z -> seconds (fraction kept to microseconds)
    main, frac = t.rstrip("Z").split(".") if "." in t else (t.rstrip("Z"), "0")
    ts = time.mktime(time.strptime(main, "%Y-%m-%dT%H:%M:%S")) + float("0." + frac[:6])
    return ts, len(b["data"]["txs"] or [])


def cmd_senders(a):
    for k in keys(a.seed, a.count):
        addr = Account.from_key(k).address
        print(bech32("cosmos", bytes.fromhex(addr[2:])), addr)


def cmd_run(a):
    chain_id = int(rpc(a.rpc, "eth_chainId", []), 16)
    ks = keys(a.seed, a.senders)
    addrs = [Account.from_key(k).address for k in ks]
    to = addrs[0]
    nonces = [int(rpc(a.rpc, "eth_getTransactionCount", [x, "pending"]), 16) for x in addrs]
    rates = [int(r) for r in a.rates.split(",")]
    max_fee, tip = a.max_fee_gwei * 10**9, 10**9
    print(f"chain {chain_id}, {len(ks)} senders, stages {rates} tx/s x {a.seconds} s", flush=True)
    results = []
    m0 = missed(a.rest)
    with ProcessPoolExecutor() as pool:
        for rate in rates:
            total = rate * a.seconds
            use = min(len(ks), total)                       # senders used in this stage
            per = -(-total // use)                          # each sender's share, rounded up
            t_sign = time.time()
            chunks = list(pool.map(sign_chunk, [(ks[i], nonces[i], per, chain_id, to, max_fee, tip) for i in range(use)]))
            sign_s = time.time() - t_sign
            # interleave: slice j carries every sender's j-th transaction, so nonces stay in order
            order = [chunks[i][j] for j in range(per) for i in range(use)][:total]
            h0 = int(get(a.comet + "/status")["result"]["sync_info"]["latest_block_height"])
            t0 = time.time()
            sent = refused = 0
            errors = {}
            slice_s = 0.5
            per_slice = max(1, int(rate * slice_s))
            for s in range(0, len(order), per_slice):
                batch = order[s:s + per_slice]
                body = [{"jsonrpc": "2.0", "id": i, "method": "eth_sendRawTransaction", "params": [tx]} for i, tx in enumerate(batch)]
                try:
                    resp = http(a.rpc, body, timeout=60)
                    for r in resp:
                        if "error" in r:
                            refused += 1
                            msg = str(r["error"].get("message", ""))[:60]
                            errors[msg] = errors.get(msg, 0) + 1
                        else:
                            sent += 1
                except Exception as e:
                    refused += len(batch)
                    errors[str(e)[:60]] = errors.get(str(e)[:60], 0) + len(batch)
                target = t0 + (s // per_slice + 1) * slice_s
                time.sleep(max(0, target - time.time()))
            send_s = time.time() - t0
            # count what was used, so the next stage starts at the right nonce
            for i in range(use):   # the last slice was cut at `total`: later senders sent one less
                nonces[i] += per if (per - 1) * use + i < total else per - 1
            # wait until every sender's last transaction is in a block (or the timeout)
            deadline = time.time() + a.drain
            while time.time() < deadline:
                done = all(int(rpc(a.rpc, "eth_getTransactionCount", [addrs[i], "latest"]), 16) >= nonces[i] for i in range(0, use, max(1, use // 10)))
                if done:
                    break
                time.sleep(1)
            h1 = int(get(a.comet + "/status")["result"]["sync_info"]["latest_block_height"])
            blocks = [block_info(a.comet, h) for h in range(h0, h1 + 1)]
            included = sum(n for _, n in blocks[1:])
            span = blocks[-1][0] - blocks[0][0] if len(blocks) > 1 else 0
            gaps = [blocks[i][0] - blocks[i - 1][0] for i in range(1, len(blocks))]
            busy = [n for _, n in blocks[1:] if n]
            m1 = missed(a.rest)
            worst_miss = max([m1.get(k, 0) - m0.get(k, 0) for k in m1] or [0])
            base_fee = int(rpc(a.rpc, "eth_gasPrice", []), 16) / 1e9
            res = {"rate": rate, "txs": total, "accepted": sent, "refused": refused, "send_s": round(send_s, 1),
                   "sign_s": round(sign_s, 1), "included": included, "blocks": len(blocks) - 1,
                   "tps": round(included / span, 1) if span else 0,
                   "max_block_txs": max(busy or [0]), "avg_gap_s": round(sum(gaps) / len(gaps), 2) if gaps else 0,
                   "max_gap_s": round(max(gaps or [0]), 2), "worst_missed": worst_miss, "gas_price_gwei": round(base_fee, 2),
                   "errors": errors}
            results.append(res)
            print(json.dumps(res), flush=True)
            if res["max_gap_s"] > a.max_gap or worst_miss > a.max_missed:
                print(f"STOP: the chain struggled at {rate} tx/s (max gap {res['max_gap_s']} s, worst missed {worst_miss})", flush=True)
                break
            time.sleep(a.rest_s)
    best = max(results, key=lambda r: r["tps"]) if results else None
    print("RESULT " + json.dumps({"best_tps": best["tps"] if best else 0, "stages": results}), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", default="qedem-tps-2026-12-08")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("senders"); s.add_argument("--count", type=int, default=200)
    r = sub.add_parser("run")
    r.add_argument("--rpc", default="http://127.0.0.1:18545")
    r.add_argument("--comet", default="http://127.0.0.1:26657")
    r.add_argument("--rest", default="http://127.0.0.1:11317")
    r.add_argument("--senders", type=int, default=200)
    r.add_argument("--rates", default="25,50,100,200,400")
    r.add_argument("--seconds", type=int, default=30)
    r.add_argument("--drain", type=int, default=90)
    r.add_argument("--rest-s", dest="rest_s", type=int, default=10)
    r.add_argument("--max-fee-gwei", dest="max_fee_gwei", type=int, default=2000)
    r.add_argument("--max-gap", dest="max_gap", type=float, default=8.0)
    r.add_argument("--max-missed", dest="max_missed", type=int, default=15)
    a = ap.parse_args()
    {"senders": cmd_senders, "run": cmd_run}[a.cmd](a)


if __name__ == "__main__":
    main()
