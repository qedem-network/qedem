#!/usr/bin/env bash
# Independent validators on one machine (separate data folders, keys and ports,
# talking to each other over the P2P network): 4 by default (the Sprint 1 devnet),
# up to 80 with N_VALIDATORS for scale tests (see scripts/scale_test.sh).
#
#   ./scripts/localnet.sh init     create keys + genesis (wipes .localnet/)
#   ./scripts/localnet.sh start    init if needed, then start all 4 nodes
#   ./scripts/localnet.sh stop     stop all nodes
#   ./scripts/localnet.sh status   block height of each node
#
# Genesis follows the constitution: exactly 100,000,000 QDM, no admin keys.
# The "reserve" account below stands in for the still-undecided distribution
# of the genesis supply; on a real network it must NOT be a personal key.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"

need jq; need curl; need python3
[[ -x "$BIN" ]] || die "node binary not found at $BIN — run ./scripts/build.sh first"

coin() { python3 -c "print($1 * 10**18)"; }

# Run a setup command; keep its output in logs/setup.log and show it on failure.
run() {
  echo "+ $*" >> "$NET/logs/setup.log"
  if ! "$@" >> "$NET/logs/setup.log" 2>&1; then
    echo "---- setup failed: $* ----" >&2; tail -n 25 "$NET/logs/setup.log" >&2; exit 1
  fi
}

init_net() {
  log "Creating a fresh $N_VALIDATORS-validator network in $NET"
  rm -rf "$NET"; mkdir -p "$NET/logs"

  # Does this binary contain the monetary module? (false for the upstream baseline)
  "$BIN" init probe --chain-id probe --home "$NET/probe" >/dev/null 2>&1
  if jq -e '.app_state | has("monetary")' "$NET/probe/config/genesis.json" >/dev/null; then
    echo "binary: Ownership Network (monetary module + constitution guard)"; echo ownership > "$NET/flavour"
  else
    echo "binary: upstream baseline (no monetary module, no guard)"; echo upstream > "$NET/flavour"
  fi
  rm -rf "$NET/probe"

  for ((i = 0; i < N_VALIDATORS; i++)); do
    h="$(node_home $i)"
    # CONSENSUS_KEY_ALGO=ml_dsa_65 gives each validator a post-quantum (FIPS 204)
    # block-signing key; needs the pq build track (SDK v0.55 / CometBFT v0.40).
    run "$BIN" init "val$i" --chain-id "$CHAIN_ID" --home "$h" \
      ${CONSENSUS_KEY_ALGO:+--consensus-key-algo "$CONSENSUS_KEY_ALGO"}
    "$BIN" keys add "val$i" "${KR[@]}" "${ALGO[@]}" --home "$h" --output json > "$h/val$i.key.json" 2>&1 \
      || { cat "$h/val$i.key.json" >&2; die "keys add val$i failed"; }
  done
  h0="$(node_home 0)"
  for ((j = 0; j < ${#DEV_MNEMONICS[@]}; j++)); do
    echo "${DEV_MNEMONICS[j]}" | "$BIN" keys add "dev$j" --recover "${KR[@]}" "${ALGO[@]}" --home "$h0" >> "$NET/logs/setup.log" 2>&1 \
      || die "keys add dev$j failed (see logs/setup.log)"
  done
  "$BIN" keys add reserve "${KR[@]}" "${ALGO[@]}" --home "$h0" --output json > "$h0/reserve.key.json" 2>&1

  G="$h0/config/genesis.json"
  jq --arg D "$DENOM" '
    .app_state.staking.params.bond_denom = $D
    | (if .app_state.staking.params.key_rotation_fee then .app_state.staking.params.key_rotation_fee.denom = $D else . end)
    | .app_state.gov.params.min_deposit[0].denom = $D
    | .app_state.gov.params.expedited_min_deposit[0].denom = $D
    | .app_state.gov.params.voting_period = "20s"
    | .app_state.gov.params.max_deposit_period = "20s"
    | .app_state.gov.params.expedited_voting_period = "10s"
    | .app_state.evm.params.evm_denom = $D
    | .app_state.mint.params.mint_denom = $D
    | .app_state.distribution.params.community_tax = "0.050000000000000000"
    | (if .app_state.feemarket then
         .app_state.feemarket.params.min_gas_price = "10000000000.000000000000000000"
         | .app_state.feemarket.params.base_fee = "10000000000.000000000000000000"
       else . end)
    | .app_state.bank.denom_metadata = [{
        "description": "QDM - the native coin of Qedem",
        "denom_units": [{"denom": $D, "exponent": 0, "aliases": ["attoqdm"]},
                        {"denom": "qdm", "exponent": 18, "aliases": []}],
        "base": $D, "display": "qdm", "name": "Qedem", "symbol": "QDM", "uri": "", "uri_hash": ""}]
    | .app_state.evm.params.active_static_precompiles = [
        "0x0000000000000000000000000000000000000100","0x0000000000000000000000000000000000000400",
        "0x0000000000000000000000000000000000000800","0x0000000000000000000000000000000000000801",
        "0x0000000000000000000000000000000000000802","0x0000000000000000000000000000000000000803",
        "0x0000000000000000000000000000000000000804","0x0000000000000000000000000000000000000805",
        "0x0000000000000000000000000000000000000806","0x0000000000000000000000000000000000000807"]
    | .app_state.erc20.native_precompiles = ["0xEeeeeEeeeEeEeeEeEeEeeEEEeeeeEeeeeeeeEEeE"]
    | .app_state.erc20.token_pairs = [{"contract_owner": 1,
        "erc20_address": "0xEeeeeEeeeEeEeeEeEeEeeEEEeeeeEeeeeeeeEEeE", "denom": $D, "enabled": true}]
    | .consensus.params.block.max_gas = "10000000"
  ' "$G" > "$G.tmp" && mv "$G.tmp" "$G"

  if [[ "$(cat "$NET/flavour")" == ownership ]]; then
    # x/mint is inert in this binary; zero its displayed inflation so queries tell the truth.
    jq '.app_state.mint.params.inflation_rate_change = "0.000000000000000000"
      | .app_state.mint.params.inflation_max = "0.000000000000000000"
      | .app_state.mint.params.inflation_min = "0.000000000000000000"
      | .app_state.mint.minter.inflation = "0.000000000000000000"
      | .app_state.mint.minter.annual_provisions = "0.000000000000000000"
      | .app_state.monetary.enforce_genesis_supply = true
      | .app_state.evm.params.active_static_precompiles += ["0x0000000000000000000000000000000000000900"]' "$G" > "$G.tmp" && mv "$G.tmp" "$G"
  fi

  if [[ -n "$CONSENSUS_KEY_ALGO" ]]; then
    # Only this key type may sign blocks: a validator cannot join with a quantum-vulnerable key.
    jq --arg A "$CONSENSUS_KEY_ALGO" '.consensus.params.validator.pub_key_types = [$A]' "$G" > "$G.tmp" && mv "$G.tmp" "$G"
  fi

  # ---- genesis balances: exactly 100,000,000 QDM ----
  (( N_VALIDATORS >= 1 && N_VALIDATORS <= 80 )) || die "N_VALIDATORS must be 1..80"
  # each validator 1,000,000 QDM (600,000 above 60 validators, so the 100M supply still adds up)
  VAL_BAL="$(coin $(( N_VALIDATORS <= 60 ? 1000000 : 600000 )))"
  DEV_BAL="$(coin 10000)"       # each test user 10,000 QDM
  ND=${#DEV_MNEMONICS[@]}
  # Security fund: 10,000,000 QDM in the monetary module account (no key), released to
  # stakers by code. The upstream baseline has no monetary module, so no fund there.
  FUND_BAL=0
  if [[ "$(cat "$NET/flavour")" == ownership ]]; then FUND_BAL="$(coin 10000000)"; fi
  RESERVE_BAL="$(python3 -c "print($(coin 100000000) - $N_VALIDATORS*$VAL_BAL - $ND*$DEV_BAL - $FUND_BAL)")"
  total="$(python3 -c "print($N_VALIDATORS*$VAL_BAL + $ND*$DEV_BAL + $RESERVE_BAL + $FUND_BAL)")"
  [[ "$total" == "$(coin 100000000)" ]] || die "genesis allocation does not add up to 100,000,000 QDM"

  for ((i = 0; i < N_VALIDATORS; i++)); do
    addr="$("$BIN" keys show "val$i" -a "${KR[@]}" --home "$(node_home $i)")"
    run "$BIN" genesis add-genesis-account "$addr" "${VAL_BAL}${DENOM}" --home "$h0"
  done
  for ((j = 0; j < ${#DEV_MNEMONICS[@]}; j++)); do
    run "$BIN" genesis add-genesis-account "dev$j" "${DEV_BAL}${DENOM}" "${KR[@]}" --home "$h0"
  done
  run "$BIN" genesis add-genesis-account reserve "${RESERVE_BAL}${DENOM}" "${KR[@]}" --home "$h0"
  if [[ "$FUND_BAL" != 0 ]]; then run python3 "$ROOT/scripts/lib/genesis_fund.py" "$G" "$DENOM"; fi
  jq -r --arg D "$DENOM" '.app_state.bank.balances[].coins[] | select(.denom==$D) | .amount' "$G" \
    | python3 -c "import sys; t=sum(int(x) for x in sys.stdin); assert t == 100_000_000 * 10**18, f'genesis total {t}'" \
    || die "genesis balances do not add up to 100,000,000 QDM"

  # ---- each validator signs its own genesis transaction (stakes 500,000 QDM) ----
  STAKE="$(coin 500000)"
  mkdir -p "$h0/config/gentx"
  for ((i = 0; i < N_VALIDATORS; i++)); do
    h="$(node_home $i)"
    if [[ $i -gt 0 ]]; then cp "$G" "$h/config/genesis.json"; fi
    run "$BIN" genesis gentx "val$i" "${STAKE}${DENOM}" --chain-id "$CHAIN_ID" "${KR[@]}" --home "$h" \
      --gas-prices "${GAS_PRICE}${DENOM}" --ip 127.0.0.1 --p2p-port "$(p2p_port $i)"
    if [[ $i -gt 0 ]]; then cp "$h"/config/gentx/*.json "$h0/config/gentx/"; fi
  done
  run "$BIN" genesis collect-gentxs --home "$h0"
  run "$BIN" genesis validate-genesis --home "$h0"

  # ---- same genesis everywhere; each node on its own ports ----
  peers=()
  for ((i = 0; i < N_VALIDATORS; i++)); do
    h="$(node_home $i)"
    if [[ $i -gt 0 ]]; then cp "$G" "$h/config/genesis.json"; fi
    peers+=("$("$BIN" comet show-node-id --home "$h")@127.0.0.1:$(p2p_port $i)")
  done
  for ((i = 0; i < N_VALIDATORS; i++)); do
    h="$(node_home $i)"; c="$h/config/config.toml"; a="$h/config/app.toml"
    others=()
    if (( N_VALIDATORS <= 20 )); then
      for ((k = 0; k < N_VALIDATORS; k++)); do
        if [[ $k -ne $i ]]; then others+=("${peers[k]}"); fi
      done
    else
      # a real network is not a full mesh: each node keeps 8 peers, its ring neighbours +-1, 2, 5, 10
      for d in 1 2 5 10; do
        others+=("${peers[(i + d) % N_VALIDATORS]}" "${peers[(i - d + N_VALIDATORS) % N_VALIDATORS]}")
      done
    fi
    toml_set "$c" "" proxy_app "\"tcp://127.0.0.1:$(app_port $i)\""
    toml_set "$c" rpc laddr "\"tcp://127.0.0.1:$(rpc_port $i)\""
    toml_set "$c" rpc pprof_laddr "\"localhost:$((6060 + i))\"" --optional
    toml_set "$c" p2p laddr "\"tcp://127.0.0.1:$(p2p_port $i)\""
    toml_set "$c" p2p persistent_peers "\"$(IFS=,; echo "${others[*]}")\""
    toml_set "$c" p2p allow_duplicate_ip true
    toml_set "$c" p2p addr_book_strict false
    toml_set "$c" consensus timeout_commit '"1s"' --optional
    # Cosmos EVM's own mempool requires CometBFT's mempool type "app"
    toml_set "$c" mempool type '"app"'
    toml_set "$c" instrumentation prometheus true --optional
    toml_set "$c" instrumentation prometheus_listen_addr "\":$((26660 + 10 * i))\"" --optional
    toml_set "$a" "" minimum-gas-prices "\"0${DENOM}\""
    toml_set "$a" api enable true
    toml_set "$a" api address "\"tcp://127.0.0.1:$(api_port $i)\""
    toml_set "$a" grpc address "\"127.0.0.1:$(grpc_port $i)\""
    toml_set "$a" json-rpc enable true
    toml_set "$a" json-rpc address "\"127.0.0.1:$(evm_port $i)\""
    toml_set "$a" json-rpc ws-address "\"127.0.0.1:$(ws_port $i)\""
    toml_set "$a" json-rpc metrics-address "\"127.0.0.1:$((7065 + i))\"" --optional
    toml_set "$a" evm evm-chain-id "$EVM_CHAIN_ID"
    # same memory setting as the live servers (the default cache grew the heap to 1.5 GB)
    toml_set "$a" "" iavl-cache-size 100000 --optional
    if [[ -n "${MIN_RETAIN_BLOCKS:-}" ]]; then
      # scale tests: with 50 post-quantum validators every block carries ~0.4 MB of signatures,
      # so keep only the last blocks or the disk fills within hours
      toml_set "$a" "" pruning '"custom"'
      toml_set "$a" "" pruning-keep-recent '"100"'
      toml_set "$a" "" pruning-interval '"10"'
      toml_set "$a" "" min-retain-blocks "$MIN_RETAIN_BLOCKS"
    fi
    toml_set "$a" evm geth-metrics-address "\"127.0.0.1:$((8100 + i))\"" --optional
  done
  log "Genesis ready: 100,000,000 QDM, $N_VALIDATORS validators x 500,000 QDM staked"
}

start_net() {
  [[ -f "$(node_home 0)/config/genesis.json" ]] || init_net
  for ((i = 0; i < N_VALIDATORS; i++)); do
    h="$(node_home $i)"
    if [[ -f "$h.pid" ]] && kill -0 "$(cat "$h.pid")" 2>/dev/null; then echo "node$i already running"; continue; fi
    nohup "$BIN" start --home "$h" --chain-id "$CHAIN_ID" \
      --minimum-gas-prices="0${DENOM}" --evm.min-tip=0 \
      --json-rpc.api eth,txpool,net,web3 \
      > "$NET/logs/node$i.log" 2>&1 &
    echo $! > "$h.pid"
  done
  log "Waiting for blocks"
  for _ in $(seq 1 90); do
    [[ "$(height_of 0)" -ge 3 ]] && break; sleep 1
  done
  [[ "$(height_of 0)" -ge 3 ]] || die "no blocks after 90s — see $NET/logs/node0.log"
  status_net
  cat <<EOF

Network is running.
  MetaMask / EVM RPC : http://127.0.0.1:$(evm_port 0)   chain id $EVM_CHAIN_ID   symbol QDM
  CometBFT RPC       : http://127.0.0.1:$(rpc_port 0)
  REST API           : http://127.0.0.1:$(api_port 0)
  Logs               : $NET/logs/
Next: ./scripts/attack_tests.sh
EOF
}

stop_net() {
  for ((i = 0; i < N_VALIDATORS; i++)); do
    p="$(node_home $i).pid"
    if [[ -f "$p" ]] && kill "$(cat "$p")" 2>/dev/null; then echo "stopped node$i"; fi
    rm -f "$p"
  done
  true
}

status_net() {
  for ((i = 0; i < N_VALIDATORS; i++)); do
    echo "node$i  height $(height_of $i)"
  done
}

case "${1:-start}" in
  init)   init_net ;;
  start)  start_net ;;
  stop)   stop_net ;;
  status) status_net ;;
  *) die "usage: $0 init|start|stop|status" ;;
esac
