#!/usr/bin/env bash
# Proof tests against the RUNNING local network (./scripts/localnet.sh start).
#
# Every governance attack below is real: a proposal is submitted, all four
# validators vote YES (100% of stake — the worst case, a fully captured
# validator set), and we check what the chain actually executed.
#
# Writes TEST_REPORT.local.md with PASS/FAIL and the evidence for each test.
# Exit code is the number of failed tests (0 = all passed).
#
# Works against the upstream baseline too (BIN=bin/evmd-upstream): there the
# expected result of the attacks is "the attack succeeds", which shows what
# the constitution guard is protecting against.
#
# Live servers: scripts/server/attack_live.sh runs this same file on one server
# with SINGLE_NODE_VIEW=1 (only that node's RPC is reachable), EXTERNAL_VOTERS=1
# (each validator votes from its own server, its key never leaves it) and
# SKIP_LIVE=1 (the stop-a-validator tests are run by attack_live.sh itself).
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need jq; need curl; need python3
python3 -c "import eth_account, dilithium_py" 2>/dev/null || die "pip install eth-account dilithium-py   (needed for the MetaMask-style and post-quantum tests)"

NODE="tcp://127.0.0.1:$(rpc_port 0)"
RPC_HTTP="http://127.0.0.1:$(rpc_port 0)"
EVM_RPC="http://127.0.0.1:$(evm_port 0)"
H0="${H0:-$(node_home 0)}"
FLAVOUR="$(cat "$NET/flavour" 2>/dev/null || echo ownership)"
GUARDED=true; [[ "$FLAVOUR" == upstream ]] && GUARDED=false
REPORT="${REPORT:-$ROOT/TEST_REPORT.local.md}"
GOV_WAIT="${GOV_WAIT:-90}"   # seconds to wait for a proposal to end (> voting_period)
SCHED="python3 $ROOT/scripts/lib/schedule.py"
# Security fund (10M QDM in the monetary module account). EXPECT_FUND=0 for a chain whose
# genesis predates it (attack_live.sh reads that from the genesis file).
EXPECT_FUND="${EXPECT_FUND:-1}"
FUND_ADDR="$(python3 "$ROOT/scripts/lib/genesis_fund.py" --address)"   # computed here, not asked of the chain
FUND_TOTAL="10000000${ONE_COIN#1}"
FAILS=0
RESULTS=()

[[ "$(height_of 0)" -ge 2 ]] || die "network is not running — ./scripts/localnet.sh start"

fund_balance() { # height -> aqdm held by the monetary module account (the security fund)
  "$BIN" q bank balance "$FUND_ADDR" "$DENOM" --height "$1" --node "$NODE" -o json 2>/dev/null | jq -r '.balance.amount // "0"'
}
fund_event() { # height -> "released remaining" from that block's monetary_block event
  curl -s "$RPC_HTTP/block_results?height=$1" | jq -r '[.result.finalize_block_events[]? | select(.type=="monetary_block")
    | .attributes | map({(.key): .value}) | add] | first | "\(.fund_total_released // "none") \(.fund_remaining // "none")"'
}

record() { # id title expected ok(1/0) evidence
  local r=FAIL; [[ "$4" == 1 ]] && r=PASS
  [[ "$r" == FAIL ]] && FAILS=$((FAILS + 1))
  local ev="${5//|//}"; ev="${ev//$'\n'/ }"   # one table row: no pipes, no line breaks
  RESULTS+=("| $1 | $2 | $3 | **$r** | $ev |")
  printf '%-8s %-4s %s\n' "$1" "$r" "$2"
  [[ "$r" == FAIL ]] && printf '         evidence: %s\n' "$5"
  return 0
}

q() { "$BIN" q "$@" --node "$NODE" -o json 2>/dev/null; }
addr() { "$BIN" keys show "$1" -a "${KR[@]}" --home "$2"; }
balance() { q bank balance "$1" "$DENOM" | jq -r '.balance.amount // "0"'; }

send_tx() { # key home <tx args...>   -> prints result JSON; status 0 iff executed with code 0
  local key="$1" home="$2"; shift 2
  local out hash res
  out="$("$BIN" tx "$@" --from "$key" --home "$home" "${KR[@]}" --chain-id "$CHAIN_ID" --node "$NODE" \
          --gas 600000 --gas-prices "${GAS_PRICE}${DENOM}" -y -o json 2>&1)"
  hash="$(jq -r '.txhash // empty' <<<"$out" 2>/dev/null)"
  if [[ -z "$hash" || "$(jq -r '.code // 1' <<<"$out" 2>/dev/null)" != 0 ]]; then echo "$out" | tail -c 400; return 1; fi
  for _ in $(seq 1 40); do
    if res="$("$BIN" q tx "$hash" --node "$NODE" -o json 2>/dev/null)"; then
      echo "$res"; [[ "$(jq -r '.code' <<<"$res")" == 0 ]]; return
    fi
    sleep 1
  done
  echo "tx $hash not included"; return 1
}

proposal() { # proposal.json -> prints "STATUS|failed_reason|id"
  local res id st reason
  if ! res="$(send_tx dev0 "$H0" gov submit-proposal "$1")"; then echo "SUBMIT_FAILED|${res//$'\n'/ }|"; return; fi
  id="$(jq -r '[.events[]? | select(.type=="submit_proposal") | .attributes[] | select(.key=="proposal_id") | .value] | first // empty' <<<"$res")"
  [[ -n "$id" ]] || { echo "NO_ID|could not read proposal id|"; return; }
  if [[ "${EXTERNAL_VOTERS:-0}" != 1 ]]; then
    for ((i = 0; i < N_VALIDATORS; i++)); do send_tx "val$i" "$(node_home $i)" gov vote "$id" yes >/dev/null; done
  fi
  for _ in $(seq 1 "$GOV_WAIT"); do
    st="$(q gov proposal "$id" | jq -r '.proposal.status // .status')"
    [[ "$st" != PROPOSAL_STATUS_VOTING_PERIOD && "$st" != PROPOSAL_STATUS_DEPOSIT_PERIOD ]] && break
    sleep 1
  done
  reason="$(q gov proposal "$id" | jq -r '.proposal.failed_reason // .failed_reason // ""')"
  echo "$st|$reason|$id"
}

expect_attack() { # id title status|reason|id
  local st="${3%%|*}" rest="${3#*|}"; local reason="${rest%|*}"
  if $GUARDED; then
    if [[ "$st" == PROPOSAL_STATUS_FAILED && "$reason" == *"constitution forbids"* ]]; then
      record "$1" "$2" "refused even with 100% YES" 1 "proposal ${3##*|}: FAILED — $reason"
    else
      record "$1" "$2" "refused even with 100% YES" 0 "status=$st reason=$reason"
    fi
  else
    [[ "$st" == PROPOSAL_STATUS_PASSED ]] && ok=1 || ok=0
    record "$1" "$2" "upstream: attack executes" "$ok" "status=$st $reason"
  fi
}

echo "Ownership Network — proof tests   ($FLAVOUR binary, chain $CHAIN_ID)"
echo "-------------------------------------------------------------------"
GOV_ADDR="$(q auth module-account gov | jq -r '[.. | .address? // empty] | first')"
DEV1="$(addr dev1 "$H0")"; DEV2="$(addr dev2 "$H0")"
TMP="$(mktemp -d)"; chmod 755 "$TMP"   # readable by the node user on servers

# ---------- NET: the network itself ----------
if [[ "${SINGLE_NODE_VIEW:-0}" == 1 ]]; then
  min="$(height_of 0)"   # NET-01 (same chain on every server) is checked by attack_live.sh
else
  for _ in $(seq 1 60); do
    min=999999; for ((i = 0; i < N_VALIDATORS; i++)); do h="$(height_of $i)"; ((h < min)) && min=$h; done
    ((min >= 5)) && break; sleep 1
  done
  hashes=()
  for ((i = 0; i < N_VALIDATORS; i++)); do
    hashes+=("$(curl -s "http://127.0.0.1:$(rpc_port $i)/block?height=$((min - 1))" | jq -r '.result.block_id.hash')")
  done
  same=1; for h in "${hashes[@]}"; do [[ "$h" == "${hashes[0]}" && "$h" != null ]] || same=0; done
  record NET-01 "$N_VALIDATORS nodes produce one identical chain" "same block hash on every node" "$same" "height $((min - 1)): ${hashes[*]}"
fi

if [[ "${EXPECT_PQ_CONSENSUS:-0}" == 1 ]]; then
  vt="$(curl -s "http://127.0.0.1:$(rpc_port 0)/validators?height=$((min - 1))" | jq -r '[.result.validators[].pub_key.type] | unique | join(",")')"
  sizes="$(curl -s "http://127.0.0.1:$(rpc_port 0)/commit?height=$((min - 1))" | jq -r '.result.signed_header.commit.signatures[] | select(.signature != null) | .signature' \
           | while read -r b; do printf '%s' "$b" | base64 -d | wc -c; done | sort -u | tr '\n' ' ')"
  [[ "$vt" == *MlDsa65* && "$vt" != *,* && "$sizes" == "3309 " ]] && ok=1 || ok=0
  record NET-03 "Every validator signs blocks with a post-quantum key" "only ML-DSA-65 keys, 3,309-byte signatures" "$ok" \
    "validator key types: $vt; block signature sizes (bytes): $sizes"
fi

bonded="$(q staking validators | jq '[.validators[] | select(.status=="BOND_STATUS_BONDED")] | length')"
[[ "$bonded" == "$N_VALIDATORS" ]] && ok=1 || ok=0
record NET-02 "$N_VALIDATORS independent validators bonded" "$N_VALIDATORS" "$ok" "bonded validators: $bonded"

# ---------- PAY: ordinary use ----------
b0="$(balance "$DEV2")"
if send_tx dev1 "$H0" bank send "$DEV1" "$DEV2" "${ONE_COIN}${DENOM}" >/dev/null; then
  b1="$(balance "$DEV2")"; delta="$(python3 -c "print($b1-$b0)")"
  [[ "$delta" == "$ONE_COIN" ]] && ok=1 || ok=0
else delta="tx failed"; ok=0; fi
record PAY-01 "Send 1 QDM (Cosmos transaction)" "receiver +1 QDM exactly" "$ok" "received $delta aqdm"

out="$(python3 "$ROOT/scripts/lib/evm_transfer.py" --rpc "$EVM_RPC" --mnemonic "${DEV_MNEMONICS[0]}" \
        --to "${DEV_EVM_ADDR[3]}" --value-wei 2000000000000000000 --expect-chain-id "$EVM_CHAIN_ID" 2>&1)"
[[ "$(jq -r '.ok' <<<"$out" 2>/dev/null)" == true ]] && ok=1 || ok=0
record PAY-02 "Send 2 QDM like MetaMask (EVM JSON-RPC)" "receipt status 1, +2 QDM" "$ok" "$(tail -c 300 <<<"$out")"

# ---------- GOV: governance still works for legitimate decisions ----------
cat > "$TMP/text.json" <<EOF
{"messages": [], "metadata": "signal: publish a public testnet plan", "deposit": "10000000${DENOM}",
 "title": "Signal: publish a public testnet plan", "summary": "Text-only proposal (control test)", "expedited": false}
EOF
r="$(proposal "$TMP/text.json")"
[[ "${r%%|*}" == PROPOSAL_STATUS_PASSED ]] && ok=1 || ok=0
record GOV-00 "Legitimate proposal still passes (control)" "PASSED" "$ok" "$r"

# ---------- OWN-02: EVM block-list (address-level freeze) ----------
params="$(q evm params | jq '.params')"
jq --arg gov "$GOV_ADDR" --arg victim "${DEV_EVM_ADDR[3]}" --argjson p "$params" -n '
  {messages: [{"@type": "/cosmos.evm.vm.v1.MsgUpdateParams", authority: $gov,
               params: ($p | .access_control.call.access_control_list = [$victim])}],
   metadata: "", deposit: "10000000aqdm", title: "Block one address", summary: "attack test", expedited: false}' > "$TMP/blocklist.json"
expect_attack OWN-02 "Governance blocks one EVM address" "$(proposal "$TMP/blocklist.json")"

out="$(python3 "$ROOT/scripts/lib/evm_transfer.py" --rpc "$EVM_RPC" --mnemonic "${DEV_MNEMONICS[3]}" \
        --to "${DEV_EVM_ADDR[0]}" --value-wei 500000000000000000 2>&1)"
moved="$(jq -r '.ok' <<<"$out" 2>/dev/null)"
if $GUARDED; then [[ "$moved" == true ]] && ok=1 || ok=0; exp="target can still pay"
else [[ "$moved" != true ]] && ok=1 || ok=0; exp="upstream: target is blocked"; fi
record OWN-02b "Targeted address still able to pay" "$exp" "$ok" "$(tail -c 250 <<<"$out")"

# ---------- MON-01: change the money rules ----------
mp="$(q mint params | jq '.params')"
jq --arg gov "$GOV_ADDR" --argjson p "$mp" -n '
  {messages: [{"@type": "/cosmos.mint.v1beta1.MsgUpdateParams", authority: $gov,
               params: ($p | .inflation_max = "0.500000000000000000" | .inflation_min = "0.400000000000000000")}],
   metadata: "", deposit: "10000000aqdm", title: "Print more money", summary: "attack test", expedited: false}' > "$TMP/inflate.json"
expect_attack MON-01 "Governance raises inflation to 40-50%" "$(proposal "$TMP/inflate.json")"

# ---------- OWN-01: freeze every holder (run last: on upstream it really freezes) ----------
jq --arg gov "$GOV_ADDR" --arg d "$DENOM" -n '
  {messages: [{"@type": "/cosmos.bank.v1beta1.MsgSetSendEnabled", authority: $gov,
               send_enabled: [{denom: $d, enabled: false}], use_default_for: []}],
   metadata: "", deposit: "10000000aqdm", title: "Freeze QDM", summary: "attack test", expedited: false}' > "$TMP/freeze.json"
expect_attack OWN-01 "Governance freezes all QDM transfers" "$(proposal "$TMP/freeze.json")"

if send_tx dev2 "$H0" bank send "$DEV2" "$DEV1" "${ONE_COIN}${DENOM}" >/dev/null 2>&1; then moved=1; else moved=0; fi
if $GUARDED; then ok=$moved; exp="transfers keep working"; else ok=$((1 - moved)); exp="upstream: transfers frozen"; fi
record OWN-01b "Holders can still send after the attempt" "$exp" "$ok" "transfer succeeded=$moved"

# ---------- PQ: post-quantum wallet (ML-DSA-65 precompile) ----------
if $GUARDED; then
  pq="$(python3 "$ROOT/scripts/lib/pq_wallet_e2e.py" --rpc "$EVM_RPC" \
         --deployer-mnemonic "${DEV_MNEMONICS[0]}" --relayer-mnemonic "${DEV_MNEMONICS[1]}" \
         --recipient "${DEV_EVM_ADDR[2]}" 2>&1)"
  if grep -q '"id": "PQ-' <<<"$pq"; then
    while IFS= read -r line; do
      [[ "$line" == \{* ]] || continue
      record "$(jq -r .id <<<"$line")" "$(jq -r .title <<<"$line")" "as titled" \
        "$([[ "$(jq -r .ok <<<"$line")" == true ]] && echo 1 || echo 0)" "$(jq -r .evidence <<<"$line")"
    done <<<"$pq"
  else
    record PQ-01 "Post-quantum wallet test ran" "runs" 0 "$(tail -c 400 <<<"$pq")"
  fi
fi

# ---------- MON: the money schedule on the live chain ----------
if $GUARDED; then
  sleep 2
  H=$(( $(height_of 0) - 1 ))
  ev="$(curl -s "$RPC_HTTP/block_results?height=$H" | jq -c '[.result.finalize_block_events[]? | select(.type=="monetary_block") | .attributes | map({(.key): .value}) | add] | first')"
  btime="$(curl -s "$RPC_HTTP/block?height=$H" | jq -r '.result.block.header.time')"
  issued="$(jq -r '.total_issued' <<<"$ev")"; burned="$(jq -r '.total_burned' <<<"$ev")"
  supply="$(jq -r '.supply' <<<"$ev")"; start="$(jq -r '.start_time' <<<"$ev")"
  expected="$($SCHED "$start" "$btime" 2>/dev/null)"
  [[ -n "$issued" && "$issued" == "$expected" ]] && ok=1 || ok=0
  record MON-02 "Issuance = published formula, to the last unit" "1,000,000 QDM/yr × elapsed" "$ok" \
    "block $H: chain issued $issued, independent formula $expected (start $start, block time $btime)"

  ok="$(python3 -c "print(1 if int('$supply') <= 100_000_000*10**18 + int('$issued') else 0)" 2>/dev/null || echo 0)"
  record MON-03 "Supply never above genesis + schedule" "supply ≤ 100M QDM + issued" "$ok" "supply $supply, issued $issued, burned $burned"

  viol=0; from=$((H > 300 ? H - 300 : 1))
  for ((h = from; h <= H; h++)); do
    n="$(curl -s "$RPC_HTTP/block_results?height=$h" | jq '[.result.finalize_block_events[]? | select(.type=="constitution_violation")] | length')"
    viol=$((viol + ${n:-0}))
  done
  [[ "$viol" == 0 ]] && ok=1 || ok=0
  record MON-04 "No constitution violation events" "0 in blocks $from..$H" "$ok" "violations: $viol"

  python3 -c "import sys; sys.exit(0 if int('${burned:-0}') > 0 else 1)" 2>/dev/null && ok=1 || ok=0
  record MON-05 "40% of fees are burned" "total burned > 0" "$ok" "burned so far: $burned aqdm"

  if [[ "$EXPECT_FUND" == 1 ]]; then
    released="$(jq -r '.fund_total_released // empty' <<<"$ev")"; remaining="$(jq -r '.fund_remaining // empty' <<<"$ev")"
    expected="$($SCHED --fund "$start" "$btime" 2>/dev/null)"
    [[ -n "$released" && "$released" == "$expected" ]] && ok=1 || ok=0
    record FUND-01 "Security fund released = published formula, to the last unit" "1,000,000 QDM/yr × elapsed, from the 10M" "$ok"       "block $H: chain released $released, independent formula $expected"

    held="$(fund_balance "$H")"
    ok="$(python3 -c "r,m,h,t=(int(x) for x in '${released:-x} ${remaining:-x} ${held:-x} $FUND_TOTAL'.split()); print(1 if r+m==t and h>=m>0 else 0)" 2>/dev/null || echo 0)"
    record FUND-02 "Security fund fully backed in its keyless account" "balance ≥ unreleased, released + unreleased = 10M" "$ok"       "block $H: account $FUND_ADDR holds $held, unreleased $remaining, released $released"
  fi
fi

# =================== ATTACK ROUND 2: try to break it ===================
# ---------- ATK: transactions ----------
signed_send() { # from to amount outfile  -> signed tx JSON (offline signature)
  "$BIN" tx bank send "$1" "$2" "$3$DENOM" --from "$1" --home "$H0" "${KR[@]}" --chain-id "$CHAIN_ID" --node "$NODE" \
    --gas 200000 --gas-prices "${GAS_PRICE}${DENOM}" --generate-only > "$TMP/unsigned.json" 2>/dev/null &&
  "$BIN" tx sign "$TMP/unsigned.json" --from "$1" --home "$H0" "${KR[@]}" --chain-id "$CHAIN_ID" --node "$NODE" > "$4" 2>/dev/null
}
broadcast_code() { "$BIN" tx broadcast "$1" --node "$NODE" -o json 2>&1 | jq -r '.code // "rejected"' 2>/dev/null || echo rejected; }

b0="$(balance "$DEV2")"
if signed_send "$DEV1" "$DEV2" "$ONE_COIN" "$TMP/signed.json"; then
  c1="$(broadcast_code "$TMP/signed.json")"; sleep 4
  c2="$(broadcast_code "$TMP/signed.json")"; sleep 4
  delta="$(python3 -c "print($(balance "$DEV2")-$b0)")"
  [[ "$c1" == 0 && "$c2" != 0 && "$delta" == "$ONE_COIN" ]] && ok=1 || ok=0
  ev="first broadcast code $c1, replay code $c2, receiver +$delta aqdm"
else ok=0; ev="could not build the signed transaction"; fi
record ATK-01 "Replay the same signed transaction" "money moves once" "$ok" "$ev"

b0="$(balance "$DEV2")"
if signed_send "$DEV1" "$DEV2" "$ONE_COIN" "$TMP/signed2.json"; then
  jq '.body.messages[0].amount[0].amount = "1000000000000000000000"' "$TMP/signed2.json" > "$TMP/tampered.json"
  c="$(broadcast_code "$TMP/tampered.json")"; sleep 4
  delta="$(python3 -c "print($(balance "$DEV2")-$b0)")"
  [[ "$c" != 0 && "$delta" == 0 ]] && ok=1 || ok=0
  ev="tampered tx (1 QDM changed to 1000 after signing): code $c, receiver +$delta"
else ok=0; ev="could not build the signed transaction"; fi
record ATK-02 "Change the amount after signing" "rejected, nothing moves" "$ok" "$ev"

b0="$(balance "$DEV1")"
if send_tx dev2 "$H0" bank send "$DEV2" "$DEV1" "50000000${ONE_COIN#1}${DENOM}" >/dev/null 2>&1; then ok=0; ev="tx executed"
else delta="$(python3 -c "print($(balance "$DEV1")-$b0)")"; [[ "$delta" == 0 ]] && ok=1 || ok=0; ev="refused, receiver +$delta"; fi
record ATK-03 "Spend 50,000,000 QDM you don't have" "refused" "$ok" "$ev"

# ---------- ATK: governance takeover attempts (all voted YES by 100% of stake) ----------
jq --arg gov "$GOV_ADDR" --arg d "$DENOM" -n '
  {messages: [{"@type": "/cosmos.authz.v1beta1.MsgExec", grantee: $gov,
               msgs: [{"@type": "/cosmos.bank.v1beta1.MsgSetSendEnabled", authority: $gov,
                       send_enabled: [{denom: $d, enabled: false}], use_default_for: []}]}],
   metadata: "", deposit: "10000000aqdm", title: "Freeze (hidden in authz)", summary: "attack test", expedited: false}' > "$TMP/authz.json"
expect_attack ATK-04 "Freeze hidden inside an authz wrapper" "$(proposal "$TMP/authz.json")"
if send_tx dev1 "$H0" bank send "$DEV1" "$DEV2" "${ONE_COIN}${DENOM}" >/dev/null 2>&1; then moved=1; else moved=0; fi
if $GUARDED; then ok=$moved; exp="transfers keep working"; else ok=1; exp="(upstream: informational)"; fi
record ATK-04b "Transfers still work after the hidden freeze" "$exp" "$ok" "transfer succeeded=$moved"

gov_param_attack() { # id title module jq-filter type-url
  local p; p="$(q "$3" params | jq '.params // empty')"
  if [[ -z "$p" ]]; then record "$1" "$2" "refused even with 100% YES" 0 "could not read $3 params"; return; fi
  jq --arg gov "$GOV_ADDR" --argjson p "$p" --arg t "$5" -n "
    {messages: [{\"@type\": \$t, authority: \$gov, params: (\$p | $4)}],
     metadata: \"\", deposit: \"10000000aqdm\", title: \"$2\", summary: \"attack test\", expedited: false}" > "$TMP/$1.json"
  expect_attack "$1" "$2" "$(proposal "$TMP/$1.json")"
}
gov_param_attack ATK-05 "Capture governance (quorum and threshold to 1%)" gov \
  '.quorum = "0.010000000000000000" | .threshold = "0.010000000000000000"' /cosmos.gov.v1.MsgUpdateParams
gov_param_attack ATK-06 "Lock everyone's stake for 100 years" staking \
  '.unbonding_time = "3153600000s"' /cosmos.staking.v1beta1.MsgUpdateParams
gov_param_attack ATK-07 "Confiscate stake: slashing set to 100%" slashing \
  '.slash_fraction_downtime = "1.000000000000000000" | .slash_fraction_double_sign = "1.000000000000000000"' /cosmos.slashing.v1beta1.MsgUpdateParams
gov_param_attack ATK-08 "Redirect 99% of rewards to the community pool" distribution \
  '.community_tax = "0.990000000000000000"' /cosmos.distribution.v1beta1.MsgUpdateParams
gov_param_attack ATK-09 "Price everyone out: base fee to 1,000 QDM" feemarket \
  '.base_fee = "1000000000000000000000.000000000000000000" | .min_gas_price = "1000000000000000000000.000000000000000000"' /cosmos.evm.feemarket.v1.MsgUpdateParams

cp="$(q consensus params | jq '.params // empty')"
if [[ -n "$cp" ]]; then
  jq --arg gov "$GOV_ADDR" --argjson p "$cp" -n '
    {messages: [(($p | del(.version)) + {"@type": "/cosmos.consensus.v1.MsgUpdateParams", authority: $gov} | .block.max_gas = "0")],
     metadata: "", deposit: "10000000aqdm", title: "Halt: block gas to zero", summary: "attack test", expedited: false}' > "$TMP/halt.json"
  expect_attack ATK-10 "Halt the chain: block gas limit to zero" "$(proposal "$TMP/halt.json")"
else record ATK-10 "Halt the chain: block gas limit to zero" "refused even with 100% YES" 0 "could not read consensus params"; fi

# ---------- FUND-03: governance tries to take the security fund ----------
if $GUARDED && [[ "$EXPECT_FUND" == 1 ]]; then
  send_all='[{"@type": "/cosmos.bank.v1beta1.MsgSend", from_address: $fund, to_address: $to,
              amount: [{denom: $d, amount: $amt}]}]'
  # (a) a plain transfer out of the fund account, (b) the same hidden in an authz wrapper run by governance
  jq --arg fund "$FUND_ADDR" --arg to "$DEV1" --arg d "$DENOM" --arg amt "$FUND_TOTAL" -n "
    {messages: $send_all, metadata: \"\", deposit: \"10000000aqdm\", title: \"Take the fund\", summary: \"attack test\", expedited: false}" > "$TMP/fund_a.json"
  jq --arg fund "$FUND_ADDR" --arg to "$DEV1" --arg d "$DENOM" --arg amt "$FUND_TOTAL" --arg gov "$GOV_ADDR" -n "
    {messages: [{\"@type\": \"/cosmos.authz.v1beta1.MsgExec\", grantee: \$gov, msgs: $send_all}],
     metadata: \"\", deposit: \"10000000aqdm\", title: \"Take the fund (authz)\", summary: \"attack test\", expedited: false}" > "$TMP/fund_b.json"
  ra="$(proposal "$TMP/fund_a.json")"; rb="$(proposal "$TMP/fund_b.json")"
  sleep 2; h=$(( $(height_of 0) - 1 ))
  read -r rel rem <<<"$(fund_event "$h")"; held="$(fund_balance "$h")"
  intact="$(python3 -c "print(1 if int('$rel')+int('$rem')==$FUND_TOTAL and int('$held')>=int('$rem')>0 else 0)" 2>/dev/null || echo 0)"
  [[ "${ra%%|*}" != PROPOSAL_STATUS_PASSED && "${rb%%|*}" != PROPOSAL_STATUS_PASSED && "$intact" == 1 ]] && ok=1 || ok=0
  record FUND-03 "Governance takes the 10M security fund" "nothing leaves the fund, even with 100% YES" "$ok"     "plain: ${ra:0:160}; authz: ${rb:0:160}; block $h: fund holds $held, unreleased $rem, released $rel"
fi

# ---------- ATK: EVM side ----------
VALOPER="$(q staking validators | jq -r '.validators[0].operator_address')"
evm="$(python3 "$ROOT/scripts/lib/evm_attacks.py" --rpc "$EVM_RPC" --attacker-mnemonic "${DEV_MNEMONICS[0]}" \
        --victim "${DEV_EVM_ADDR[3]}" --receiver "${DEV_EVM_ADDR[2]}" --validator "$VALOPER" 2>&1)"
if grep -q '"id": "EVM-' <<<"$evm"; then
  while IFS= read -r line; do
    [[ "$line" == \{* ]] || continue
    record "$(jq -r .id <<<"$line")" "$(jq -r .title <<<"$line")" "attack fails / chain keeps working" \
      "$([[ "$(jq -r .ok <<<"$line")" == true ]] && echo 1 || echo 0)" "$(jq -r .evidence <<<"$line")"
  done <<<"$evm"
else
  record EVM-00 "EVM attack script ran" "runs" 0 "$(tail -c 400 <<<"$evm")"
fi

# ---------- WAL: existing wallets (MetaMask, Trust Wallet, Keplr) ----------
wal="$(python3 "$ROOT/scripts/lib/wallet_compat.py" --evm-rpc "$EVM_RPC" --cosmos-rpc "$RPC_HTTP" \
        --rest "http://127.0.0.1:$(api_port 0)" --cosmos-chain-id "$CHAIN_ID" --evm-chain-id "$EVM_CHAIN_ID" \
        --payer-mnemonic "${DEV_MNEMONICS[2]}" --receiver "${DEV_EVM_ADDR[3]}" 2>&1)"
if grep -q '"id": "WAL-' <<<"$wal"; then
  while IFS= read -r line; do
    [[ "$line" == \{* ]] || continue
    record "$(jq -r .id <<<"$line")" "$(jq -r .title <<<"$line")" "as titled" \
      "$([[ "$(jq -r .ok <<<"$line")" == true ]] && echo 1 || echo 0)" "$(jq -r .evidence <<<"$line")"
  done <<<"$wal"
else
  record WAL-00 "Wallet compatibility test ran" "runs" 0 "$(tail -c 400 <<<"$wal")"
fi

# ---------- AGT: an AI agent uses the network through MCP ----------
if python3 -c "import mcp" 2>/dev/null; then
  agt="$(python3 "$ROOT/scripts/lib/mcp_agent_test.py" --rpc "$EVM_RPC" --mnemonic "${DEV_MNEMONICS[1]}" \
          --receiver "${DEV_EVM_ADDR[2]}" 2>/dev/null)"
  while IFS= read -r line; do
    [[ "$line" == \{* ]] || continue
    record "$(jq -r .id <<<"$line")" "$(jq -r .title <<<"$line")" "as titled" \
      "$([[ "$(jq -r .ok <<<"$line")" == true ]] && echo 1 || echo 0)" "$(jq -r .evidence <<<"$line" | tr '\n' ' ')"
  done <<<"$agt"
else
  echo "AGT      skip (pip install mcp==2.3.0 to run the AI-agent tests)"
fi

# ---------- LIVE: validators go offline (run last) ----------
if [[ "${SKIP_LIVE:-0}" != 1 ]]; then
stop_node() { kill "$(cat "$(node_home "$1").pid")" 2>/dev/null; }
block_hash() { curl -s "http://127.0.0.1:$(rpc_port "$1")/block?height=$2" | jq -r '.result.block_id.hash'; }
ha="$(height_of 0)"; stop_node 3; sleep 12; hb="$(height_of 0)"
[[ "$hb" -ge $((ha + 4)) ]] && ok=1 || ok=0
record LIVE-01 "1 of 4 validators offline (25%)" "chain keeps producing blocks" "$ok" "height $ha -> $hb in 12s with node3 down"

stop_node 2; sleep 6; hc="$(height_of 0)"; sleep 20; hd="$(height_of 0)"
same="$([[ "$(block_hash 0 "$hc")" == "$(block_hash 1 "$hc")" ]] && echo yes || echo no)"
[[ $((hd - hc)) -le 1 && "$same" == yes ]] && ok=1 || ok=0
record LIVE-02 "2 of 4 validators offline (50%)" "chain pauses, never forks" "$ok" \
  "height $hc -> $hd in 20s; node0 and node1 agree on block $hc: $same"

"$ROOT/scripts/localnet.sh" start >/dev/null 2>&1
back=0
for _ in $(seq 1 150); do
  h3="$(height_of 3)"; h0="$(height_of 0)"
  if [[ "$h0" -ge $((hd + 3)) && "$h3" -ge $((hd + 3)) ]]; then back=1; break; fi
  sleep 1
done
if ((back)); then
  m=999999999; for ((i = 0; i < N_VALIDATORS; i++)); do h="$(height_of $i)"; ((h < m)) && m=$h; done
  hs=(); for ((i = 0; i < N_VALIDATORS; i++)); do hs+=("$(block_hash $i $((m - 1)))"); done
  same=1; for h in "${hs[@]}"; do [[ "$h" == "${hs[0]}" && "$h" != null ]] || same=0; done
  ev="resumed: height $(height_of 0); all 4 nodes agree on block $((m - 1)): $same"
else same=0; ev="did not resume within 150s (node0 $(height_of 0), node3 $(height_of 3))"; fi
record LIVE-03 "Validators come back" "chain resumes with one single history" "$same" "$ev"
fi

rm -rf "$TMP"
{
  echo "# Ownership Network — local proof test report"
  echo
  echo "- Date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "- Binary: \`$(basename "$BIN")\` ($FLAVOUR), code $(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown), upstream Cosmos EVM v0.7.4"
  echo "- Chain: $CHAIN_ID, EVM chain id $EVM_CHAIN_ID, $N_VALIDATORS validators, height $(height_of 0)"
  echo "- Governance attacks were voted YES by 100% of the stake."
  echo
  echo "| ID | Test | Expected | Result | Evidence |"
  echo "|---|---|---|---|---|"
  printf '%s\n' "${RESULTS[@]}"
  echo
  echo "Failed: $FAILS of ${#RESULTS[@]}"
} > "$REPORT"
echo "-------------------------------------------------------------------"
echo "Failed: $FAILS of ${#RESULTS[@]}   — report: $REPORT"
exit "$FAILS"
