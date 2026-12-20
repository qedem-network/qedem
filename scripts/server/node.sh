#!/usr/bin/env bash
# Runs ON a server, as root. One Ownership Network validator per server, run by the
# unprivileged user `ownership` under systemd. Every key is created on the server
# itself and never leaves it; only public data (addresses, node ids, gentx, genesis)
# is passed between servers by scripts/server/testnet.sh.
#
#   node.sh install                    binary from /tmp, user, systemd unit (not started)
#   node.sh init <moniker>             node home + validator account key; prints addr/node id
#   node.sh pregenesis <addr>...       coordinator only: genesis with balances (needs jq)
#   node.sh gentx <public-ip>          sign this validator's genesis transaction
#   node.sh collect                    coordinator only: gentxs -> final genesis
#   node.sh config <public-ip> <peers> <kv|null>
#   node.sh send <address> <QDM>      coordinator: fund an address from the devnet reserve
#   node.sh validator <QDM>           a synced late joiner stakes and becomes a validator
#   node.sh start | stop | status
#
# On a shared server (Contabo) the unit joins ownership.slice (CPU/RAM caps) and the
# node can only write inside /opt/ownership-network/data.
set -euo pipefail
U=ownership
BASE=/opt/ownership-network
BIN=$BASE/bin/ownershipd-pq
H=$BASE/data/node
CHAIN_ID="${CHAIN_ID:-qedem-testnet-1}"
CONSENSUS_KEY_ALGO=ml_dsa_65
STAKE_COIN=500000
VAL_COIN=1000000
DEV_COIN=10000
FUND_COIN=10000000   # security fund: monetary module account, released to stakers by code

# Run as the node user, with its own HOME and a working directory it can write to.
as_u() { (cd "$BASE/data" && HOME="$BASE" runuser -u "$U" -- "$@"); }
toml() { as_u python3 "$BASE/toml_set.py" "$@"; }
coin() { python3 -c "print($1 * 10**18)"; }
# shellcheck disable=SC1091  # copied next to this script by testnet.sh
[ -f "$BASE/env.sh" ] && { ROOT=$BASE; source "$BASE/env.sh"; }   # DENOM, KR, ALGO, GAS_PRICE, DEV_MNEMONICS
DENOM="${DENOM:-aqdm}"

cmd="${1:-}"; shift || true
case "$cmd" in
install)
  id "$U" >/dev/null 2>&1 || useradd --system --home-dir "$BASE" --no-create-home \
    --shell /bin/bash --comment "Ownership Network node" "$U"
  passwd -l "$U" >/dev/null
  mkdir -p "$BASE/bin" "$BASE/data"
  chown "$U:$U" "$BASE" "$BASE/data"; chmod 750 "$BASE"
  if [ -f /tmp/ownershipd-pq ]; then install -m 755 -o root -g root /tmp/ownershipd-pq "$BIN"; fi
  [ -x "$BIN" ] || { echo "no binary at $BIN"; exit 1; }
  install -m 644 -o root -g root /tmp/toml_set.py "$BASE/toml_set.py"
  install -m 644 -o root -g root /tmp/genesis_fund.py "$BASE/genesis_fund.py"
  install -m 644 -o root -g root /tmp/env.sh "$BASE/env.sh"
  install -m 755 -o root -g root /tmp/node.sh "$BASE/node.sh"
  rm -f /tmp/ownershipd-pq /tmp/toml_set.py /tmp/genesis_fund.py /tmp/env.sh /tmp/node.sh
  extra=""
  if systemctl cat ownership.slice >/dev/null 2>&1; then extra=$'Slice=ownership.slice\nNice=5'; fi
  cat > /etc/systemd/system/ownershipd.service <<UNIT
[Unit]
Description=Ownership Network validator ($CHAIN_ID)
After=network-online.target
Wants=network-online.target

[Service]
User=$U
Group=$U
WorkingDirectory=$BASE/data
Environment=HOME=$BASE
ExecStart=$BIN start --home $H --chain-id $CHAIN_ID --minimum-gas-prices=0$DENOM --evm.min-tip=0 --json-rpc.api eth,txpool,net,web3
Restart=on-failure
RestartSec=5
LimitNOFILE=65535
$extra
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$BASE/data

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  echo "installed: $(as_u "$BIN" version 2>&1 | head -1), unit ownershipd.service${extra:+ (in ownership.slice)}"
  ;;

init)
  moniker="${1:?moniker}"
  if [ ! -f "$H/config/genesis.json" ]; then
    as_u "$BIN" init "$moniker" --chain-id "$CHAIN_ID" --home "$H" \
      --consensus-key-algo "$CONSENSUS_KEY_ALGO" >/dev/null 2>&1
  fi
  if ! as_u "$BIN" keys show val -a "${KR[@]}" --home "$H" >/dev/null 2>&1; then
    as_u "$BIN" keys add val "${KR[@]}" "${ALGO[@]}" --home "$H" --output json > "$H/val.key.json" 2>&1
    chown "$U:$U" "$H/val.key.json"; chmod 600 "$H/val.key.json"
  fi
  echo "addr=$(as_u "$BIN" keys show val -a "${KR[@]}" --home "$H")"
  echo "node_id=$(as_u "$BIN" comet show-node-id --home "$H")"
  ;;

pregenesis)
  [ $# -ge 1 ] || { echo "usage: pregenesis <validator address>..."; exit 2; }
  command -v jq >/dev/null || { echo "jq is required on the coordinator"; exit 1; }
  G="$H/config/genesis.json"
  # Same genesis rules as scripts/localnet.sh (constitution: exactly 100,000,000 QDM).
  jq --arg D "$DENOM" --arg A "$CONSENSUS_KEY_ALGO" '
    .app_state.staking.params.bond_denom = $D
    | (if .app_state.staking.params.key_rotation_fee then .app_state.staking.params.key_rotation_fee.denom = $D else . end)
    | .app_state.gov.params.min_deposit[0].denom = $D
    | .app_state.gov.params.expedited_min_deposit[0].denom = $D
    | .app_state.gov.params.voting_period = "120s"
    | .app_state.gov.params.max_deposit_period = "120s"
    | .app_state.gov.params.expedited_voting_period = "60s"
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
        "0x0000000000000000000000000000000000000806","0x0000000000000000000000000000000000000807",
        "0x0000000000000000000000000000000000000900"]
    | .app_state.erc20.native_precompiles = ["0xEeeeeEeeeEeEeeEeEeEeeEEEeeeeEeeeeeeeEEeE"]
    | .app_state.erc20.token_pairs = [{"contract_owner": 1,
        "erc20_address": "0xEeeeeEeeeEeEeeEeEeEeeEEEeeeeEeeeeeeeEEeE", "denom": $D, "enabled": true}]
    | .consensus.params.block.max_gas = "25000000"   # ~5 s blocks: about 240 transfers/s (9 Dec 2026)
    | .app_state.staking.params.min_commission_rate = "0.050000000000000000"
    | .app_state.slashing.params.signed_blocks_window = "10000"
    | .app_state.slashing.params.slash_fraction_downtime = "0.000100000000000000"
    | .app_state.mint.params.inflation_rate_change = "0.000000000000000000"
    | .app_state.mint.params.inflation_max = "0.000000000000000000"
    | .app_state.mint.params.inflation_min = "0.000000000000000000"
    | .app_state.mint.minter.inflation = "0.000000000000000000"
    | .app_state.mint.minter.annual_provisions = "0.000000000000000000"
    | .app_state.monetary.enforce_genesis_supply = true
    | .consensus.params.validator.pub_key_types = [$A]
  ' "$G" > "$G.tmp" && mv "$G.tmp" "$G" && chown "$U:$U" "$G"
  # Public upstream test keys (dev0..dev3) so the proof tests can send transactions.
  for ((j = 0; j < ${#DEV_MNEMONICS[@]}; j++)); do
    as_u "$BIN" keys show "dev$j" "${KR[@]}" --home "$H" >/dev/null 2>&1 || \
      echo "${DEV_MNEMONICS[j]}" | as_u "$BIN" keys add "dev$j" --recover "${KR[@]}" "${ALGO[@]}" --home "$H" >/dev/null 2>&1
  done
  as_u "$BIN" keys show reserve "${KR[@]}" --home "$H" >/dev/null 2>&1 || {
    as_u "$BIN" keys add reserve "${KR[@]}" "${ALGO[@]}" --home "$H" --output json > "$H/reserve.key.json" 2>&1
    chmod 600 "$H/reserve.key.json"; }
  n=$#
  reserve=$((100000000 - FUND_COIN - n * VAL_COIN - ${#DEV_MNEMONICS[@]} * DEV_COIN))
  for a in "$@"; do as_u "$BIN" genesis add-genesis-account "$a" "$(coin $VAL_COIN)$DENOM" --home "$H"; done
  for ((j = 0; j < ${#DEV_MNEMONICS[@]}; j++)); do
    as_u "$BIN" genesis add-genesis-account "dev$j" "$(coin $DEV_COIN)$DENOM" "${KR[@]}" --home "$H"
  done
  as_u "$BIN" genesis add-genesis-account reserve "$(coin $reserve)$DENOM" "${KR[@]}" --home "$H"
  as_u python3 "$BASE/genesis_fund.py" "$G" "$DENOM"
  jq -r --arg D "$DENOM" '.app_state.bank.balances[].coins[] | select(.denom==$D) | .amount' "$G" \
    | python3 -c "import sys; t=sum(int(x) for x in sys.stdin); assert t == 100_000_000 * 10**18, f'genesis total {t}'"
  echo "pregenesis ok: $n validators x $VAL_COIN QDM, security fund $FUND_COIN QDM, reserve $reserve QDM, total 100,000,000 QDM"
  ;;

gentx)
  ip="${1:?public ip}"
  rm -rf "$H/config/gentx"
  as_u "$BIN" genesis gentx val "$(coin $STAKE_COIN)$DENOM" --chain-id "$CHAIN_ID" "${KR[@]}" --home "$H" \
    --gas-prices "${GAS_PRICE}$DENOM" --ip "$ip" --p2p-port 26656 >/dev/null 2>&1
  ls "$H"/config/gentx/*.json
  ;;

collect)
  as_u "$BIN" genesis collect-gentxs --home "$H" >/dev/null 2>&1
  as_u "$BIN" genesis validate-genesis --home "$H"
  sha256sum "$H/config/genesis.json"
  ;;

config)
  ip="${1:?public ip}"; peers="${2:?peers}"; indexer="${3:-kv}"
  c="$H/config/config.toml"; a="$H/config/app.toml"
  toml "$c" "" proxy_app '"tcp://127.0.0.1:26658"'
  toml "$c" rpc laddr '"tcp://127.0.0.1:26657"'
  toml "$c" rpc pprof_laddr '"localhost:6060"' --optional
  toml "$c" p2p laddr '"tcp://0.0.0.0:26656"'
  toml "$c" p2p external_address "\"$ip:26656\""
  toml "$c" p2p persistent_peers "\"$peers\""
  toml "$c" p2p addr_book_strict true
  toml "$c" p2p allow_duplicate_ip false
  toml "$c" consensus timeout_commit '"4s"' --optional   # ~5 s blocks: PQ signatures make every block ~38KB (9 Dec 2026)
  toml "$c" mempool type '"app"'
  toml "$c" tx_index indexer "\"$indexer\""
  toml "$c" instrumentation prometheus true --optional
  toml "$c" instrumentation prometheus_listen_addr '"127.0.0.1:26660"' --optional
  toml "$a" "" minimum-gas-prices "\"0$DENOM\""
  toml "$a" "" pruning '"custom"'
  toml "$a" "" pruning-keep-recent '"100"'
  toml "$a" "" pruning-interval '"10"'
  toml "$a" "" min-retain-blocks 51840
  # The default IAVL cache (781250 nodes) filled 1.5 GB of heap within a day (7 Dec, heap
  # profile on US) and pushed the 2 GB servers into swap. 100000 nodes is plenty for this state.
  toml "$a" "" iavl-cache-size 100000 --optional
  toml "$a" api enable true
  toml "$a" api address '"tcp://127.0.0.1:1317"'
  toml "$a" grpc address '"127.0.0.1:9090"'
  toml "$a" json-rpc enable true
  toml "$a" json-rpc address '"127.0.0.1:8545"'
  toml "$a" json-rpc ws-address '"127.0.0.1:8546"'
  toml "$a" json-rpc metrics-address '"127.0.0.1:6065"' --optional
  toml "$a" evm evm-chain-id "${EVM_CHAIN_ID:-16180339}"
  toml "$a" evm geth-metrics-address '"127.0.0.1:8100"' --optional
  echo "config ok: external $ip:26656, indexer $indexer, every other port on 127.0.0.1"
  ;;

send) # coordinator: send QDM from the devnet reserve to a (new validator's) address
  to="${1:?address}"; amount="${2:?QDM}"
  as_u "$BIN" tx bank send reserve "$to" "$(coin "$amount")$DENOM" --chain-id "$CHAIN_ID" "${KR[@]}" --home "$H" \
    --node tcp://127.0.0.1:26657 --gas 200000 --gas-prices "${GAS_PRICE}$DENOM" -y --output json \
    | python3 -c "import sys,json; r=json.load(sys.stdin); print('txhash', r.get('txhash'), 'code', r.get('code'), r.get('raw_log',''))"
  ;;

validator) # a synced node that joined later: stake and become a validator
  amount="${1:?QDM to stake}"
  pk="$(as_u "$BIN" comet show-validator --home "$H")"
  moniker="$(sed -n 's/^moniker = "\(.*\)"/\1/p' "$H/config/config.toml")"
  as_u tee "$H/validator.json" >/dev/null <<JSON
{"pubkey": $pk, "amount": "$(coin "$amount")$DENOM", "moniker": "$moniker",
 "commission-rate": "0.10", "commission-max-rate": "0.20", "commission-max-change-rate": "0.01",
 "min-self-delegation": "1"}
JSON
  as_u "$BIN" tx staking create-validator "$H/validator.json" --from val --chain-id "$CHAIN_ID" "${KR[@]}" \
    --home "$H" --node tcp://127.0.0.1:26657 --gas 1000000 --gas-prices "${GAS_PRICE}$DENOM" -y --output json \
    | python3 -c "import sys,json; r=json.load(sys.stdin); print('txhash', r.get('txhash'), 'code', r.get('code'), r.get('raw_log',''))"
  ;;

unjail) # put a jailed validator back in the set (only after its jail time); signs with its own val key
  as_u "$BIN" tx slashing unjail --from val --chain-id "$CHAIN_ID" "${KR[@]}" --home "$H" \
    --node tcp://127.0.0.1:26657 --gas 300000 --gas-prices "${GAS_PRICE}$DENOM" -y --output json \
    | python3 -c "import sys,json; r=json.load(sys.stdin); print('txhash', r.get('txhash'), 'code', r.get('code'), r.get('raw_log',''))"
  ;;

start) systemctl enable --now ownershipd >/dev/null 2>&1; systemctl is-active ownershipd ;;
stop)  systemctl stop ownershipd; systemctl is-active ownershipd || true ;;
status)
  python3 - <<'PY'
import json, urllib.request
def get(p):
    return json.load(urllib.request.urlopen("http://127.0.0.1:26657" + p, timeout=5))["result"]
try:
    s = get("/status"); n = get("/net_info")
    si = s["sync_info"]
    print(f'height={si["latest_block_height"]} time={si["latest_block_time"][:19]} catching_up={si["catching_up"]} '
          f'peers={n["n_peers"]} ({", ".join(p["remote_ip"] for p in n["peers"])}) voting_power={s["validator_info"]["voting_power"]}')
except Exception as e:
    print("not answering:", e)
PY
  ;;
*) sed -n '2,20p' "$0"; exit 2 ;;
esac
