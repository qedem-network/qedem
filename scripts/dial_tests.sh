#!/usr/bin/env bash
# Constitution dials, proven on a real chain: governance proposals voted YES by 100% of stake.
# Changes inside the bounds must pass and take effect; changes outside them must fail with the
# constitution's reason. LOCAL NETWORK ONLY: the passing proposals really change the settings.
#
#   BIN=... NET=... ./scripts/localnet.sh start
#   BIN=... NET=... ./scripts/dial_tests.sh
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
[[ "$CHAIN_ID" == *devnet* || "$CHAIN_ID" == *local* ]] || { echo "refusing: $CHAIN_ID is not a local chain" >&2; exit 1; }

H0="$(node_home 0)"; NODE="tcp://127.0.0.1:$(rpc_port 0)"; GAS_PRICE=20000000000
Q() { "$BIN" q "$@" --node "$NODE" -o json 2>/dev/null; }
pass=0; fail=0
record() { # id title ok detail
  if [[ "$3" == 1 ]]; then pass=$((pass + 1)); printf 'PASS  %-8s %s\n' "$1" "$2"
  else fail=$((fail + 1)); printf 'FAIL  %-8s %s\n        %s\n' "$1" "$2" "$4"; fi
}
send_tx() {
  local key="$1" home="$2"; shift 2; local out hash res
  out="$("$BIN" tx "$@" --from "$key" --home "$home" "${KR[@]}" --chain-id "$CHAIN_ID" --node "$NODE" \
         --gas 600000 --gas-prices "${GAS_PRICE}${DENOM}" -y -o json 2>&1)"
  hash="$(jq -r '.txhash // empty' <<<"$out" 2>/dev/null)"
  if [[ -z "$hash" || "$(jq -r '.code // 1' <<<"$out" 2>/dev/null)" != 0 ]]; then echo "$out" | tail -c 300; return 1; fi
  for _ in $(seq 1 40); do
    if res="$("$BIN" q tx "$hash" --node "$NODE" -o json 2>/dev/null)"; then echo "$res"; [[ "$(jq -r .code <<<"$res")" == 0 ]]; return; fi
    sleep 1
  done
  return 1
}
proposal() { # file -> STATUS|reason
  local res id st
  res="$(send_tx dev0 "$H0" gov submit-proposal "$1")" || { echo "SUBMIT_FAILED|${res//$'\n'/ }"; return; }
  id="$(jq -r '[.events[]? | select(.type=="submit_proposal") | .attributes[] | select(.key=="proposal_id") | .value] | first' <<<"$res")"
  for ((i = 0; i < N_VALIDATORS; i++)); do send_tx "val$i" "$(node_home $i)" gov vote "$id" yes >/dev/null; done
  for _ in $(seq 1 60); do
    st="$(Q gov proposal "$id" | jq -r '.proposal.status')"
    [[ "$st" != PROPOSAL_STATUS_VOTING_PERIOD && "$st" != PROPOSAL_STATUS_DEPOSIT_PERIOD ]] && break; sleep 1
  done
  echo "$st|$(Q gov proposal "$id" | jq -r '.proposal.failed_reason // ""')"
}
GOV="$(Q auth module-account gov | jq -r '[.. | .address? // empty] | first')"
TMP="$(mktemp -d)"
wrap() { jq --arg gov "$GOV" -n --argjson m "$1" --arg t "$2" \
  '{messages: [$m + {authority: $gov}], metadata: "", deposit: "10000000aqdm", title: $t, summary: "dial test", expedited: false}'; }
params_msg() { # module type-url jq-filter
  local p; p="$(Q "$1" params | jq '.params')"
  jq -n --argjson p "$p" --arg t "$2" "{\"@type\": \$t, params: (\$p | $3)}"; }
consensus_msg() { local p; p="$(Q consensus params | jq '.params | del(.version)')"
  jq -n --argjson p "$p" "\$p + {\"@type\": \"/cosmos.consensus.v1.MsgUpdateParams\"} | $1"; }
expect() { # id title want(PASSED|REFUSED) msg-json check-cmd
  local r st reason ok=0; wrap "$4" "$2" > "$TMP/$1.json"; r="$(proposal "$TMP/$1.json")"; st="${r%%|*}"; reason="${r#*|}"
  if [[ "$3" == PASSED ]]; then [[ "$st" == PROPOSAL_STATUS_PASSED ]] && eval "$5" && ok=1
  else [[ "$st" == PROPOSAL_STATUS_FAILED && "$reason" == *"constitution forbids"* ]] && eval "$5" && ok=1; fi
  record "$1" "$2" "$ok" "status=$st reason=${reason:0:220}"
}
fee() { Q feemarket params | jq -r '.params.min_gas_price'; }
gas() { Q consensus params | jq -r '.params.block.max_gas'; }
down() { Q slashing params | jq -r '.params.slash_fraction_downtime'; }

echo "Constitution dials — chain $CHAIN_ID, $N_VALIDATORS validators, every proposal voted YES by 100% of stake"
echo "start: fee floor $(fee), block gas $(gas), downtime slash $(down)"
F0="$(fee)"; G0="$(gas)"; D0="$(down)"

expect DIAL-L1 "Lower the fee floor by half" PASSED \
  "$(params_msg feemarket /cosmos.evm.feemarket.v1.MsgUpdateParams ".min_gas_price = \"$(python3 -c "print(int(float('$F0'))//2)").000000000000000000\"")" \
  '[[ "$(python3 -c "print(int(float(\"$(fee)\")))")" == "$(python3 -c "print(int(float(\"$F0\"))//2)")" ]]'
F1="$(fee)"
expect DIAL-L2 "Lower the fee floor by more than half in one step" REFUSED \
  "$(params_msg feemarket /cosmos.evm.feemarket.v1.MsgUpdateParams ".min_gas_price = \"$(python3 -c "print(int(float('$F1'))//3)").000000000000000000\"")" \
  '[[ "$(fee)" == "$F1" ]]'
expect DIAL-L3 "Raise the fee floor" REFUSED \
  "$(params_msg feemarket /cosmos.evm.feemarket.v1.MsgUpdateParams ".min_gas_price = \"$F0\"")" '[[ "$(fee)" == "$F1" ]]'
expect DIAL-L4 "Lower the fee floor and sneak in another fee-market change" REFUSED \
  "$(params_msg feemarket /cosmos.evm.feemarket.v1.MsgUpdateParams ".min_gas_price = \"$F1\" | .no_base_fee = true")" '[[ "$(fee)" == "$F1" ]]'
expect DIAL-L5 "Double the block gas limit" PASSED \
  "$(consensus_msg ".block.max_gas = \"$((G0 * 2))\"")" '[[ "$(gas)" == "$((G0 * 2))" ]]'
G1="$(gas)"
expect DIAL-L6 "Shrink block space" REFUSED "$(consensus_msg ".block.max_gas = \"$G0\"")" '[[ "$(gas)" == "$G1" ]]'
expect DIAL-L7 "Block gas to zero (halt the chain)" REFUSED "$(consensus_msg '.block.max_gas = "0"')" '[[ "$(gas)" == "$G1" ]]'
expect DIAL-L8 "Grow blocks and hand all parameters to one address" REFUSED \
  "$(consensus_msg ".block.max_gas = \"$G1\" | .auth = {authority: \"$GOV\"}")" '[[ "$(gas)" == "$G1" ]]'
expect DIAL-L9 "Soften the downtime penalty" PASSED \
  "$(params_msg slashing /cosmos.slashing.v1beta1.MsgUpdateParams '.slash_fraction_downtime = "0.000050000000000000"')" \
  '[[ "$(down)" == "0.000050000000000000" ]]'
expect DIAL-L10 "Confiscate stake: slashing to 100%" REFUSED \
  "$(params_msg slashing /cosmos.slashing.v1beta1.MsgUpdateParams '.slash_fraction_downtime = "1.000000000000000000" | .slash_fraction_double_sign = "1.000000000000000000"')" \
  '[[ "$(down)" == "0.000050000000000000" ]]'
expect DIAL-L11 "Inflation stays locked" REFUSED \
  "$(params_msg mint /cosmos.mint.v1beta1.MsgUpdateParams '.inflation_max = "0.500000000000000000"')" 'true'

echo "end: fee floor $(fee), block gas $(gas), downtime slash $(down)"
echo "-------------------------------------------------------------------"
echo "$pass passed, $fail failed"
rm -rf "${TMP:?}"
[[ "$fail" == 0 ]]
