#!/usr/bin/env bash
# How much machine does one validator really use? Measures the running devnet:
# memory (RSS) and CPU of each node, how fast its data folder grows per block
# (and which part grows), and how many bytes it sends and receives over P2P,
# so we can tell how small a VPS can be and whether its monthly traffic is enough.
# Writes $OUT_DIR/RESOURCES.md. Always exits 0.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
OUT_DIR="${OUT_DIR:-$ROOT/resources-out}"
GAP="${GAP:-180}"
BLOCK_S="${BLOCK_S:-5}"   # block time the network will run with (decided: 5 s)
mkdir -p "$OUT_DIR"

snap() {  # node -> "height bytes rss_kb cpu%"
  local h pid
  h="$(node_home "$1")"; pid="$(cat "$h.pid" 2>/dev/null)"
  echo "$(height_of "$1") $(du -sb "$h/data" 2>/dev/null | cut -f1) $(ps -o rss= -p "$pid" 2>/dev/null | tr -d ' ') $(ps -o %cpu= -p "$pid" 2>/dev/null | tr -d ' ')"
}
net() { python3 "$ROOT/scripts/lib/p2p_metrics.py" "$((26660 + 10 * $1))"; }
dirs() {  # node -> JSON {subfolder: bytes}
  python3 - "$(node_home "$1")/data" <<'EOF'
import json, os, sys
root = sys.argv[1]; out = {}
for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
    p = os.path.join(root, name); total = 0
    for dp, _, fs in os.walk(p) if os.path.isdir(p) else [(root, [], [name])]:
        for f in fs:
            try: total += os.path.getsize(os.path.join(dp, f))
            except OSError: pass
    out[name] = total
print(json.dumps(out))
EOF
}
lo_tx() { awk '/^ *lo:/{print $10}' /proc/net/dev; }

declare -a A B NA NB
for ((i = 0; i < N_VALIDATORS; i++)); do A[i]="$(snap "$i")"; NA[i]="$(net "$i")"; done
DA="$(dirs 0)"; LA="$(lo_tx)"
t0=$(date +%s)
sleep "$GAP"
for ((i = 0; i < N_VALIDATORS; i++)); do B[i]="$(snap "$i")"; NB[i]="$(net "$i")"; done
DB="$(dirs 0)"; LB="$(lo_tx)"
t1=$(date +%s)

{
  echo "# Resource use of one validator (devnet, idle after the proof tests)"
  echo
  echo "- Date: $(date -u +%Y-%m-%dT%H:%M:%SZ); machine: $(nproc) vCPU, $(free -g | awk '/Mem:/{print $2}') GB RAM, shared by all $N_VALIDATORS validators"
  echo "- Consensus keys: ${CONSENSUS_KEY_ALGO:-ed25519}; sampling window: $((t1 - t0)) s; monthly figures assume a block every $BLOCK_S s"
  echo
  echo "| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |"
  echo "|---|---|---|---|---|---|---|---|"
  for ((i = 0; i < N_VALIDATORS; i++)); do
    read -r h0 b0 _ _ <<<"${A[i]}"; read -r h1 b1 r1 c1 <<<"${B[i]}"
    dh=$((h1 - h0)); db=$((b1 - b0))
    bpb=$(( dh > 0 ? db / dh : 0 ))
    echo "| node$i | $h1 | $((b1 / 1048576)) MB | $((db / 1024)) KB | $bpb | $(( dh * 60 / (t1 - t0) )) | $((r1 / 1024)) MB | ${c1}% |"
  done

  # ---- network ----
  heights="$(for ((i = 0; i < N_VALIDATORS; i++)); do read -r h0 _ _ _ <<<"${A[i]}"; read -r h1 _ _ _ <<<"${B[i]}"; printf '%s ' "$((h1 - h0))"; done)"
  python3 - "$BLOCK_S" "$((LB - LA))" "$heights" "${NA[@]}" "${NB[@]}" <<'EOF'
import json, sys
block_s = float(sys.argv[1]); lo = int(sys.argv[2] or 0); dh = [int(x) for x in sys.argv[3].split()]
n = len(dh); a = [json.loads(x) for x in sys.argv[4:4 + n]]; b = [json.loads(x) for x in sys.argv[4 + n:4 + 2 * n]]
per_month = 86400 / block_s * 30
print("\n## Network traffic per validator (P2P bytes counted by CometBFT)\n")
if all(x["source"] == "none" for x in b):
    print("Metrics were not available (Prometheus off or nodes down), so traffic was not measured.")
    sys.exit(0)
print(f"Counter family: `p2p_{b[0]['source']}_*_bytes_total`. Every validator here has {b[0]['peers']} peers (the other validators).\n")
print("| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every %g s (sent+received) |" % block_s)
print("|---|---|---|---|---|---|")
tot = []
for i in range(n):
    if dh[i] <= 0 or b[i]["source"] == "none":
        print(f"| node{i} | - | - | - | - | - |"); continue
    s = (b[i]["sent"] - a[i]["sent"]) / dh[i]; r = (b[i]["recv"] - a[i]["recv"]) / dh[i]
    peers = max(b[i]["peers"], 1); tot.append(s + r)
    print(f"| node{i} | {b[i]['peers']} | {s/1024:,.1f} KB | {r/1024:,.1f} KB | {(s+r)/peers/1024:,.1f} KB | {(s+r)*per_month/1e9:,.1f} |")
if tot:
    avg = sum(tot) / len(tot)
    print(f"\nAverage: {avg/1024:,.1f} KB per block, about **{avg*per_month/1e9:,.0f} GB per month** for one validator with {b[0]['peers']} peers.")
    peers = max(b[0]["peers"], 1)
    print(f"Consensus gossip grows roughly with the number of peers: about {avg/peers*per_month/1e9:,.0f} GB per month per extra peer.")
if lo > 0 and dh[0] > 0:
    wire = lo / dh[0] / n * 2   # every byte on loopback is sent by one node and received by another
    print(f"\nCross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): "
          f"{wire/1024:,.1f} KB per block per node, about {wire*per_month/1e9:,.0f} GB per month.")
types = {}
for k, (s, r) in b[0]["by_type"].items():
    s0, r0 = a[0]["by_type"].get(k, [0, 0]); types[k] = (s - s0) + (r - r0)
if dh[0] > 0 and types:
    print("\nWhat node0's traffic is made of (sent+received, per block):\n")
    print("| message | KB per block | share |")
    print("|---|---|---|")
    whole = sum(types.values()) or 1
    for k, v in sorted(types.items(), key=lambda kv: -kv[1])[:8]:
        print(f"| {k} | {v/dh[0]/1024:,.1f} | {100*v/whole:.0f}% |")
EOF

  # ---- disk, by folder ----
  read -r h0 b0 _ _ <<<"${A[0]}"; read -r h1 b1 _ _ <<<"${B[0]}"
  python3 - "$BLOCK_S" "$((h1 - h0))" "$h1" "$DA" "$DB" <<'EOF'
import json, sys
block_s = float(sys.argv[1]); dh = int(sys.argv[2]); h = int(sys.argv[3]); a = json.loads(sys.argv[4]); b = json.loads(sys.argv[5])
if dh <= 0 or not b:
    sys.exit(0)
day = 86400 / block_s
print(f"\n## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)\n")
print("| folder | size now | growth per block | what it is |")
print("|---|---|---|---|")
what = {"blockstore.db": "the blocks themselves (kept for `min-retain-blocks`)",
        "state.db": "consensus state and block results (pruned together with the blocks)",
        "application.db": "app state; with `pruning = custom, keep-recent = 100` it stops growing",
        "tx_index.db": "transaction index; off on validators (`indexer = null`)",
        "cs.wal": "consensus write-ahead log; CometBFT caps it at about 1 GB",
        "evidence.db": "evidence of misbehaviour", "snapshots": "state-sync snapshots"}
grow = {}
for k in sorted(b, key=lambda k: -b[k]):
    g = (b[k] - a.get(k, 0)) / dh; grow[k] = g
    print(f"| {k} | {b[k]/1048576:,.1f} MB | {g/1024:,.1f} KB | {what.get(k, '')} |")
kept = grow.get("blockstore.db", 0) + grow.get("state.db", 0)
print(f"\nWhat a validator keeps per block with the lean settings (blocks + state store): **{kept/1024:,.1f} KB**.\n")
print("| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |")
print("|---|---|---|---|")
for days in (2, 3, 7):
    n = int(days * day); base = kept * n / 1e9
    print(f"| {days} days | {n:,} | {base:,.1f} GB | about {base + 2:,.0f} GB |")
EOF
} > "$OUT_DIR/RESOURCES.md"
cat "$OUT_DIR/RESOURCES.md"
exit 0
