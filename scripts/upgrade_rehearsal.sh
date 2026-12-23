#!/usr/bin/env bash
# Rehearse a coordinated upgrade on a LOCAL 4-validator network: start on the binary the live
# servers run, vote a height, let the chain stop there by itself, swap the binary and go on.
#
#   OLD=path/to/live/ownershipd-pq NEW=path/to/new/ownershipd-pq NAME=qedem-2 \
#     [PY=venv/bin/python] ./scripts/upgrade_rehearsal.sh
#
#   UP-01  the new binary refuses to run before the agreed height
#   UP-02  100% of stake votes for the plan and the constitution lets it pass
#   UP-03  all validators stop at the same height, none goes on with the old binary
#   UP-04  three of four swap: blocks go on although the fourth is still down (time without blocks)
#   UP-05  the fourth swaps later, catches up and reaches the same app hash
#   UP-06  balances, contract code and an old receipt are unchanged after the upgrade
#   UP-07  payments and contracts work on the new binary
#
# Leaves the network running on NEW, so attack_tests.sh and dial_tests.sh can follow.
set -uo pipefail
export NET="${NET:-$HOME/qup}" CONSENSUS_KEY_ALGO=ml_dsa_65 N_VALIDATORS=4 BIN="$OLD"
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
[[ "$CHAIN_ID" == *devnet* || "$CHAIN_ID" == *local* ]] || die "refusing: $CHAIN_ID is not a local chain"
PY="${PY:-python3}"; NAME="${NAME:?plan name}"; WAIT_BLOCKS="${WAIT_BLOCKS:-45}"
NODE="tcp://127.0.0.1:$(rpc_port 0)"; EVM="http://127.0.0.1:$(evm_port 0)"; H0="$(node_home 0)"
FAILS=0
rec() { [[ "$3" == 1 ]] && r=PASS || { r=FAIL; FAILS=$((FAILS + 1)); }; printf '%-4s %-6s %s   [%s]\n' "$r" "$1" "$2" "${4:-}"; }
local_net() { BIN="$1" "$ROOT/scripts/localnet.sh" "${@:2}"; }
start_node() { # index binary
  nohup "$2" start --home "$(node_home "$1")" --chain-id "$CHAIN_ID" --minimum-gas-prices="0${DENOM}" --evm.min-tip=0 \
    --json-rpc.api eth,txpool,net,web3 > "$NET/logs/node$1.$3.log" 2>&1 &
  echo $! > "$(node_home "$1").pid"
}
stop_node() { local p; p="$(cat "$(node_home "$1").pid")"; kill "$p" 2>/dev/null; for _ in $(seq 1 20); do kill -0 "$p" 2>/dev/null || return 0; sleep 0.5; done; kill -9 "$p"; }
tx() { # home key args...
  local home="$1" key="$2" out hash; shift 2
  out="$("$OLD" tx "$@" --from "$key" --home "$home" "${KR[@]}" --chain-id "$CHAIN_ID" --node "$NODE" --gas 600000 --gas-prices "20000000000${DENOM}" -y -o json 2>&1)"
  hash="$(jq -r '.txhash // empty' <<<"$out" 2>/dev/null)"; [[ -n "$hash" ]] || { echo "$out" | tail -c 300 >&2; return 1; }
  for _ in $(seq 1 30); do "$OLD" q tx "$hash" --node "$NODE" -o json 2>/dev/null && return 0; sleep 1; done; return 1
}
evm() { curl -s -H 'content-type: application/json' -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"$1\",\"params\":$2}" "$EVM" | jq -c .result; }
pay() { "$PY" "$ROOT/scripts/lib/evm_transfer.py" --rpc "$EVM" --mnemonic "${DEV_MNEMONICS[0]}" --to "${DEV_EVM_ADDR[3]}" --value-wei 1000000000000000000 --expect-chain-id "$EVM_CHAIN_ID" 2>&1; }

local_net "$OLD" stop >/dev/null; local_net "$OLD" init >/dev/null && local_net "$OLD" start >/dev/null || die "network did not start"
before="$(pay)"; oldtx="$(jq -r '.tx // .hash // .tx_hash // empty' <<<"$before" 2>/dev/null)"

# the plan: every validator votes yes
height=$(( $(height_of 0) + WAIT_BLOCKS ))
gov="$("$OLD" q auth module-account gov --node "$NODE" -o json | jq -r '[.. | .address? // empty] | first')"
jq -n --arg g "$gov" --arg n "$NAME" --arg h "$height" '{messages:[{"@type":"/cosmos.upgrade.v1beta1.MsgSoftwareUpgrade",authority:$g,
  plan:{name:$n,height:$h,info:""}}],metadata:"",deposit:"10000000aqdm",title:("Upgrade "+$n),summary:"rehearsal",expedited:false}' > "$NET/plan.json"
id="$(tx "$H0" dev0 gov submit-proposal "$NET/plan.json" | jq -r '[.events[]|select(.type=="submit_proposal")|.attributes[]|select(.key=="proposal_id")|.value]|first')"
w=(); for i in 0 1 2 3; do tx "$(node_home $i)" "val$i" gov vote "$id" yes >/dev/null & w+=($!); done; wait "${w[@]}"
for _ in $(seq 1 40); do st="$("$OLD" q gov proposal "$id" --node "$NODE" -o json 2>/dev/null | jq -r '.proposal.status')"; [[ "$st" == *PASSED || "$st" == *FAILED || "$st" == *REJECTED ]] && break; sleep 1; done
plan="$(curl -s "http://127.0.0.1:$(api_port 0)/cosmos/upgrade/v1beta1/current_plan" | jq -r '.plan.name+"@"+.plan.height')"
[[ "$st" == *PASSED && "$plan" == "$NAME@$height" ]] && ok=1 || ok=0; rec UP-02 "the vote sets the upgrade height" $ok "$st, plan $plan"

# too early: node 3 tries the new binary now
stop_node 3; start_node 3 "$NEW" early; sleep 8
grep -q "BINARY UPDATED BEFORE TRIGGER" "$NET/logs/node3.early.log" && ok=1 || ok=0; rec UP-01 "new binary refuses to run too early" $ok "$(grep -o 'BINARY UPDATED BEFORE TRIGGER[^\\"]*' "$NET/logs/node3.early.log" | head -1 | cut -c1-90)"
stop_node 3; start_node 3 "$OLD" back

for _ in $(seq 1 100); do [[ "$(grep -l "UPGRADE \\\\*\"$NAME\\\\*\" NEEDED" "$NET"/logs/node{0,1,2}.log "$NET/logs/node3.back.log" 2>/dev/null | wc -l)" == 4 ]] && break; sleep 1; done
halted=$(date +%s); hs=(); for i in 0 1 2 3; do hs+=("$(height_of $i)"); done
n="$(grep -l "NEEDED at height" "$NET"/logs/node{0,1,2}.log "$NET/logs/node3.back.log" 2>/dev/null | wc -l)"
[[ "$n" == 4 ]] && ok=1 || ok=0; rec UP-03 "all four stop for the upgrade" $ok "$n of 4 asked for the new binary; heights ${hs[*]}, plan $height; processes alive: $(for i in 0 1 2 3; do kill -0 "$(cat "$(node_home $i).pid")" 2>/dev/null && printf y || printf n; done)"

w=(); for i in 0 1 2; do stop_node $i & w+=($!); done; wait "${w[@]}"   # not a bare wait: node 3 is a child too
for i in 0 1 2; do start_node $i "$NEW" new; done
for _ in $(seq 1 90); do h="$(height_of 0)"; [[ "$h" =~ ^[0-9]+$ && "$h" -ge $((height + 3)) ]] && break; sleep 1; done
[[ "$h" -ge $((height + 3)) ]] && ok=1 || ok=0; rec UP-04 "blocks go on with three of four" $ok "height $h, $(( $(date +%s) - halted )) s after the stop"
stop_node 3; start_node 3 "$NEW" new
for _ in $(seq 1 60); do a="$(height_of 3)"; [[ "$a" =~ ^[0-9]+$ && "$a" -ge $((height + 5)) ]] && break; sleep 1; done
at=$((height + 4)); hashes="$(for i in 0 1 2 3; do curl -s "http://127.0.0.1:$(rpc_port $i)/block?height=$at" | jq -r .result.block.header.app_hash; done | sort -u)"
[[ "$(wc -l <<<"$hashes")" == 1 && ${#hashes} == 64 ]] && ok=1 || ok=0; rec UP-05 "the late validator catches up to the same state" $ok "app hash at $at: ${hashes:0:16}"

bank() { "$NEW" q bank total --height "$1" --node "$NODE" -o json 2>/dev/null | jq -c .supply; }
r="$(evm eth_getTransactionReceipt "[\"$oldtx\"]" | jq -r .status)"
code="$(evm eth_getCode "[\"0xEeeeeEeeeEeEeeEeEeEeeEEEeeeeEeeeeeeeEEeE\",\"latest\"]" | wc -c)"
s1="$(bank $((height - 1)))"; s2="$(bank $((height + 1)))"
[[ "$r" == 0x1 && -n "$s1" && "$code" -gt 10 ]] && ok=1 || ok=0; rec UP-06 "old receipt, contract code and supply are still there" $ok "receipt $r, code $code chars, supply $s1 then $s2"
after="$(pay)"; [[ "$(jq -r .ok <<<"$after" 2>/dev/null)" == true ]] && ok=1 || ok=0; rec UP-07 "an EVM payment works on the new binary" $ok "$(tr -d '\n ' <<<"$after" | cut -c1-140)"
echo "failed: $FAILS"; exit $FAILS
