#!/usr/bin/env bash
# Scale test: many post-quantum validators on ONE Linux machine (the i9 test laptop, or WSL).
#
#   N=50 BIN=/path/to/ownershipd-pq bash scripts/scale_test.sh          soak + fault test + report
#   N=50 BIN=... LOAD=1 PY=/path/to/venv/bin/python bash scripts/scale_test.sh
#                                                                       also the staged TPS run
#   bash scripts/scale_test.sh stop                                     stop the nodes
#
# In order:
#   1. N validators start from one genesis (ML-DSA-65 block keys) and make blocks.
#   2. SOAK seconds of normal running: block time, how far the slowest node lags, memory, disk.
#   3. LOAD=1: scripts/lib/tps_test.py against node 0 (needs eth-account in PY).
#   4. Faults: the most validators BFT tolerates go offline, blocks must continue; one more,
#      blocks must stop (safety over liveness, no forks); all back, blocks resume and every
#      node catches up.
# Report: docs/reports/scale-test-N<N>.md. Test keyring, testnet coins only.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export N_VALIDATORS="${N:-50}" NET="${NET:-$(cd "$HERE/.." && pwd)/.localnet-scale}"
export CHAIN_ID="${CHAIN_ID:-qedem-scale-1}" CONSENSUS_KEY_ALGO="${CONSENSUS_KEY_ALGO:-ml_dsa_65}"
export MIN_RETAIN_BLOCKS="${MIN_RETAIN_BLOCKS:-2000}"
source "$HERE/lib/env.sh"
SOAK="${SOAK:-300}"; LOAD="${LOAD:-0}"; PY="${PY:-python3}"
REPORT="$ROOT/docs/reports/scale-test-N$N_VALIDATORS.md"
need jq; need curl; need python3

if [[ "${1:-run}" == stop ]]; then N_VALIDATORS="$N_VALIDATORS" bash "$HERE/localnet.sh" stop; exit; fi

pid_of() { cat "$NET/node$1.pid" 2>/dev/null || true; }
alive() { local p; p="$(pid_of "$1")"; [[ -n "$p" ]] && kill -0 "$p" 2>/dev/null; }
max_h() { local m=0 h; for ((i = 0; i < N_VALIDATORS; i++)); do alive $i || continue; h=$(height_of $i); ((h > m)) && m=$h; done; echo $m; }
lag() {   # how many blocks the slowest running node is behind the fastest
  local lo=999999999 hi=0 h
  for ((i = 0; i < N_VALIDATORS; i++)); do alive $i || continue; h=$(height_of $i); ((h < lo)) && lo=$h; ((h > hi)) && hi=$h; done
  echo $((hi - lo))
}
rss_mb() {  # "max total" resident memory of the running nodes, MB
  local pids=() p
  for ((i = 0; i < N_VALIDATORS; i++)); do p="$(pid_of $i)"; [[ -n "$p" ]] && pids+=("$p"); done
  ps -o rss= -p "$(IFS=,; echo "${pids[*]}")" | awk '{s+=$1; if ($1>m) m=$1} END {printf "%d %d", m/1024, s/1024}'
}
block_time() {  # average seconds per block over the last 20 blocks, from node $1
  local h; h=$(height_of "$1")
  curl -s "http://127.0.0.1:$(rpc_port "$1")/blockchain?minHeight=$((h - 20))&maxHeight=$h" | python3 -c '
import sys, json, calendar, time
def ts(s):   # CometBFT trims trailing zeros, so the fraction has any length
    main, _, frac = s.rstrip("Z").partition(".")
    return calendar.timegm(time.strptime(main, "%Y-%m-%dT%H:%M:%S")) + float("0." + (frac or "0"))
t = [ts(m["header"]["time"]) for m in json.load(sys.stdin)["result"]["block_metas"]]
print(f"{(max(t) - min(t)) / (len(t) - 1):.2f}" if len(t) > 1 else "0")'
}
block_kb() { local h; h=$(height_of 0); curl -s "http://127.0.0.1:$(rpc_port 0)/blockchain?minHeight=$((h - 5))&maxHeight=$h" | jq '[.result.block_metas[].block_size | tonumber] | add / length / 1024 | floor'; }
grows() {  # does the chain make blocks within $1 seconds? (any running node)
  local a b; a=$(max_h); sleep "$1"; b=$(max_h); ((b > a))
}
rows=()
row() { rows+=("| $1 | $2 | $3 | $4 |"); printf '%-8s %-6s %s\n' "$1" "$3" "$4"; }

# ---- 1. start ----
log "Starting $N_VALIDATORS validators in $NET (chain $CHAIN_ID, $CONSENSUS_KEY_ALGO)"
N_VALIDATORS="$N_VALIDATORS" bash "$HERE/localnet.sh" stop >/dev/null 2>&1 || true
t0=$(date +%s)
N_VALIDATORS="$N_VALIDATORS" bash "$HERE/localnet.sh" init >/dev/null
N_VALIDATORS="$N_VALIDATORS" bash "$HERE/localnet.sh" start >/dev/null
for _ in $(seq 1 120); do [[ $(max_h) -ge 5 ]] && break; sleep 2; done
up=$(( $(date +%s) - t0 ))
h=$(max_h); bonded=$(curl -s "http://127.0.0.1:$(rpc_port 0)/validators?per_page=100" | jq -r '.result.total')
((h >= 5 && bonded == N_VALIDATORS)) && r=PASS || r=FAIL
row START "$N_VALIDATORS validators start from one genesis and make blocks" $r "height $h after ${up}s, $bonded in the validator set"

# ---- 2. soak ----
log "Soak: $SOAK s of normal running"
h0=$(max_h); worst=0; s0=$(date +%s)
while (( $(date +%s) - s0 < SOAK )); do l=$(lag); ((l > worst)) && worst=$l; sleep 10; done
h1=$(max_h); bt=$(block_time 0); kb=$(block_kb); read -r mx tot <<<"$(rss_mb)"
disk=$(du -sm "$NET" | cut -f1)
((h1 > h0 && worst <= 5)) && r=PASS || r=FAIL
row SOAK "Every node keeps up for $SOAK s" $r "$((h1 - h0)) blocks, $bt s per block, slowest node at most $worst blocks behind"
row SIZE "Resources at $N_VALIDATORS validators" INFO "block ~${kb} KB (signatures), memory ${mx} MB max per node / ${tot} MB total, disk ${disk} MB"

# ---- 3. load ----
if [[ "$LOAD" == 1 ]]; then
  log "Load: funding 200 senders and running the staged TPS test"
  addrs=$("$PY" "$HERE/lib/tps_test.py" senders --count 200 | cut -d' ' -f1 | tr '\n' ' ')
  # shellcheck disable=SC2086
  "$BIN" tx bank multi-send reserve $addrs 20000000000000000000"$DENOM" --chain-id "$CHAIN_ID" "${KR[@]}" \
    --home "$(node_home 0)" --node "tcp://127.0.0.1:$(rpc_port 0)" --gas 8000000 --gas-prices "${GAS_PRICE}${DENOM}" -y >/dev/null
  sleep 8
  out=$("$PY" -u "$HERE/lib/tps_test.py" run --rpc "http://127.0.0.1:$(evm_port 0)" --comet "http://127.0.0.1:$(rpc_port 0)" \
        --rest "http://127.0.0.1:$(api_port 0)" --rates "${RATES:-25,50,100,200,300}" --seconds 30 | tee "$NET/logs/tps.log" | grep '^RESULT ' | cut -c8-)
  best=$(jq -r '.best_tps' <<<"$out"); worst_gap=$(jq -r '[.stages[].max_gap_s] | max' <<<"$out")
  row LOAD "Staged transfer load on node 0" INFO "best ${best} TPS included, longest block gap ${worst_gap} s (stages in $NET/logs/tps.log)"
fi

# ---- 4. faults ----
f=$(( (N_VALIDATORS - 1) / 3 ))   # BFT tolerates f offline when N >= 3f + 1
log "Faults: stopping $f of $N_VALIDATORS validators (the most BFT tolerates)"
for ((i = N_VALIDATORS - f; i < N_VALIDATORS; i++)); do kill "$(pid_of $i)" 2>/dev/null || true; done
sleep 5
grows 30 && r=PASS || r=FAIL
row FAULT-1 "$f of $N_VALIDATORS offline: blocks continue" $r "$(block_time 0) s per block with $f offline"
victim=$((N_VALIDATORS - f - 1))
kill "$(pid_of $victim)" 2>/dev/null || true
sleep 15
grows 30 && r=FAIL || r=PASS
row FAULT-2 "$((f + 1)) of $N_VALIDATORS offline: blocks stop (no fork)" $r "height stays at $(max_h)"
log "Restarting the stopped validators"
N_VALIDATORS="$N_VALIDATORS" bash "$HERE/localnet.sh" start >/dev/null 2>&1 || true
ok=0
for _ in $(seq 1 60); do sleep 5; if grows 5 && (( $(lag) <= 3 )); then ok=1; break; fi; done
((ok)) && r=PASS || r=FAIL
row FAULT-3 "All back: blocks resume and every node catches up" $r "height $(max_h), slowest node $(lag) blocks behind"

# ---- report ----
fails=$(printf '%s\n' "${rows[@]}" | grep -c '| FAIL |' || true)
{
  echo "# Scale test: $N_VALIDATORS post-quantum validators on one machine"
  echo
  echo "- Date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "- Machine: $(nproc) CPU threads, $(free -g | awk '/Mem:/{print $2}') GB RAM, $(uname -sr)"
  echo "- Chain: $CHAIN_ID, $CONSENSUS_KEY_ALGO block keys, block gas limit 10,000,000, pruning keeps $MIN_RETAIN_BLOCKS blocks"
  echo "- Binary: \`$(basename "$BIN")\`, sha256 $(sha256sum "$BIN" | cut -c1-16)…"
  echo "- How: \`N=$N_VALIDATORS scripts/scale_test.sh\` (soak ${SOAK} s, load $LOAD). Failed: $fails"
  echo
  echo "| ID | Test | Result | Evidence |"
  echo "|---|---|---|---|"
  printf '%s\n' "${rows[@]}"
} > "$REPORT"
log "Report: $REPORT   (failed: $fails)"
if [[ "${KEEP:-0}" != 1 ]]; then N_VALIDATORS="$N_VALIDATORS" bash "$HERE/localnet.sh" stop >/dev/null; fi
[[ "$fails" == 0 ]]
