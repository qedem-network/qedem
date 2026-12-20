#!/usr/bin/env bash
# Runs ON a server, as root, next to a validator that node.sh installed.
# A second, NON-validator node that serves the public RPC, so that public traffic
# never reaches the validator's own RPC. It peers only with the validator on the
# same machine (127.0.0.1): the other validators refuse a second peer from the
# same IP (allow_duplicate_ip = false), and the validator relays everything.
#
#   rpcnode.sh install     home, config, genesis, systemd unit ownershipd-rpc (caps: CPU/RAM)
#   rpcnode.sh start | stop | status
#   rpcnode.sh reset       wipe the chain data (keeps config), e.g. after a new genesis
#   rpcnode.sh clone       copy the validator's chain data (validator stops for ~20 s;
#                          far lighter than replaying every block next to a validator)
#
# Every port listens on 127.0.0.1 only; nginx (public.sh) is the public front door.
#   EVM JSON-RPC 8555, EVM websocket 8556, Comet RPC 26667, REST 1327, gRPC 9190
set -euo pipefail
U=ownership
BASE=/opt/ownership-network
BIN=$BASE/bin/ownershipd-pq
VH=$BASE/data/node            # the validator's home (genesis + node id come from it)
R=$BASE/data/rpc              # this node's home
CHAIN_ID="${CHAIN_ID:-qedem-testnet-1}"
EVM_CHAIN_ID="${EVM_CHAIN_ID:-16180339}"
DENOM="${DENOM:-aqdm}"

as_u() { (cd "$BASE/data" && HOME="$BASE" runuser -u "$U" -- "$@"); }
toml() { as_u python3 "$BASE/toml_set.py" "$@"; }

cmd="${1:-}"; shift || true
case "$cmd" in
install)
  [ -x "$BIN" ] && [ -f "$VH/config/genesis.json" ] || { echo "install the validator first (node.sh)"; exit 1; }
  if [ ! -f "$R/config/config.toml" ]; then
    as_u "$BIN" init rpc-public --chain-id "$CHAIN_ID" --home "$R" --consensus-key-algo ml_dsa_65 >/dev/null 2>&1
  fi
  install -m 644 -o "$U" -g "$U" "$VH/config/genesis.json" "$R/config/genesis.json"
  vid="$(as_u "$BIN" comet show-node-id --home "$VH")"
  c="$R/config/config.toml"; a="$R/config/app.toml"
  toml "$c" "" moniker '"rpc-public"'
  toml "$c" "" proxy_app '"tcp://127.0.0.1:26668"'
  toml "$c" rpc laddr '"tcp://127.0.0.1:26667"'
  toml "$c" rpc pprof_laddr '""' --optional
  toml "$c" rpc max_open_connections 200 --optional
  toml "$c" rpc max_subscription_clients 20 --optional
  toml "$c" rpc timeout_broadcast_tx_commit '"10s"' --optional
  toml "$c" p2p laddr '"tcp://127.0.0.1:26666"'
  toml "$c" p2p external_address '""'
  toml "$c" p2p persistent_peers "\"$vid@127.0.0.1:26656\""
  toml "$c" p2p pex false
  toml "$c" p2p addr_book_strict false
  toml "$c" p2p allow_duplicate_ip false
  toml "$c" mempool type '"app"'
  toml "$c" tx_index indexer '"kv"'
  toml "$c" instrumentation prometheus false --optional
  toml "$a" "" minimum-gas-prices "\"0$DENOM\""
  toml "$a" "" pruning '"custom"'
  toml "$a" "" pruning-keep-recent '"2000"'
  toml "$a" "" pruning-interval '"10"'
  toml "$a" "" min-retain-blocks 51840
  # 8 Dec 2026: was 200000. On au (2 GB, validator + this node) the two nodes reached ~860 + ~780 MB,
  # memory sat at 7% available with swap climbing; the cache is the part of the heap that keeps growing.
  toml "$a" "" iavl-cache-size 50000 --optional
  toml "$a" api enable true
  toml "$a" api address '"tcp://127.0.0.1:1327"'
  toml "$a" api enabled-unsafe-cors false --optional
  toml "$a" grpc address '"127.0.0.1:9190"'
  toml "$a" grpc-web enable false --optional
  toml "$a" json-rpc enable true
  toml "$a" json-rpc address '"127.0.0.1:8555"'
  toml "$a" json-rpc ws-address '"127.0.0.1:8556"'
  toml "$a" json-rpc api '"eth,net,web3"'
  toml "$a" json-rpc gas-cap 10000000 --optional
  toml "$a" json-rpc evm-timeout '"5s"' --optional
  toml "$a" json-rpc txfee-cap 10 --optional
  toml "$a" json-rpc filter-cap 100 --optional
  toml "$a" json-rpc logs-cap 2000 --optional
  toml "$a" json-rpc block-range-cap 2000 --optional
  toml "$a" json-rpc http-timeout '"15s"' --optional
  toml "$a" json-rpc max-open-connections 200 --optional
  toml "$a" json-rpc metrics-address '"127.0.0.1:6075"' --optional
  toml "$a" evm evm-chain-id "$EVM_CHAIN_ID"
  toml "$a" evm geth-metrics-address '"127.0.0.1:8110"' --optional
  extra=""
  if systemctl cat ownership.slice >/dev/null 2>&1; then extra="Slice=ownership.slice"; fi
  cat > /etc/systemd/system/ownershipd-rpc.service <<UNIT
[Unit]
Description=Qedem public RPC node, not a validator ($CHAIN_ID)
After=network-online.target ownershipd.service
Wants=network-online.target

[Service]
User=$U
Group=$U
WorkingDirectory=$BASE/data
Environment=HOME=$BASE
Environment=GOMEMLIMIT=550MiB
ExecStart=$BIN start --home $R --chain-id $CHAIN_ID --minimum-gas-prices=0$DENOM --evm.min-tip=0 --json-rpc.api eth,net,web3
Restart=on-failure
RestartSec=5
LimitNOFILE=65535
# The validator comes first: this node gets a lower CPU/IO priority and hard caps.
# (The 7 Dec drill: a restart's catch-up at 60% CPU, with 35% steal on the OVH VPS, pushed
# the validator next to it to 38 of 100 missed blocks; it is jailed at 50.)
Nice=10
CPUWeight=20
IOWeight=20
CPUQuota=40%
# Sized for a 2 GB server shared with a validator (au, 8 Dec 2026): the Go heap stays under GOMEMLIMIT,
# the kernel reclaims this node's cache above MemoryHigh, and it can never take the validator's memory.
MemoryHigh=700M
MemoryMax=900M
$extra
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$R

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  # and the validator on this machine always wins the CPU and the disk (live, no restart)
  systemctl set-property ownershipd CPUWeight=1000 IOWeight=1000
  echo "rpc node installed: home $R, peer $vid@127.0.0.1:26656, EVM 127.0.0.1:8555"
  ;;
reset)
  systemctl stop ownershipd-rpc 2>/dev/null || true
  as_u "$BIN" comet unsafe-reset-all --home "$R" --keep-addr-book >/dev/null 2>&1
  install -m 644 -o "$U" -g "$U" "$VH/config/genesis.json" "$R/config/genesis.json"
  echo "rpc node data wiped; genesis copied again"
  ;;
clone)
  systemctl stop ownershipd-rpc 2>/dev/null || true
  for d in application.db blockstore.db state.db tx_index.db evidence.db snapshots cs.wal; do rm -rf "${R:?}/data/$d"; done
  t0=$(date +%s)
  systemctl stop ownershipd
  for d in application.db blockstore.db state.db tx_index.db evidence.db; do
    [ -e "$VH/data/$d" ] && cp -a "$VH/data/$d" "$R/data/$d"
  done
  systemctl start ownershipd
  echo "validator was stopped for $(( $(date +%s) - t0 )) s"
  chown -R "$U:$U" "$R/data"
  systemctl enable --now ownershipd-rpc >/dev/null 2>&1; systemctl is-active ownershipd-rpc
  ;;
start) systemctl enable --now ownershipd-rpc >/dev/null 2>&1; systemctl is-active ownershipd-rpc ;;
stop)  systemctl stop ownershipd-rpc; systemctl is-active ownershipd-rpc || true ;;
status)
  python3 - <<'PY'
import json, urllib.request
def get(p):
    return json.load(urllib.request.urlopen("http://127.0.0.1:26667" + p, timeout=5))["result"]
def evm(m, p=[]):
    req = urllib.request.Request("http://127.0.0.1:8555", json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(),
                                 {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=5)).get("result")
try:
    si = get("/status")["sync_info"]; n = get("/net_info")
    print(f'height={si["latest_block_height"]} catching_up={si["catching_up"]} peers={n["n_peers"]}', end=" ")
    print(f'evm_chain={int(evm("eth_chainId"), 16)} evm_block={int(evm("eth_blockNumber"), 16)}')
except Exception as e:
    print("not answering:", e)
PY
  ;;
*) sed -n '2,13p' "$0"; exit 2 ;;
esac
