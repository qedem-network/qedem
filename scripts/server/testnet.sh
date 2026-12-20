#!/usr/bin/env bash
# Runs on the operator's computer (Git Bash / Linux). Creates a multi-server devnet:
# one validator per server, keys made on each server, only public data relayed.
# The first host is the genesis coordinator (needs jq; setup.sh installs it).
#
#   scripts/server/testnet.sh up     BIN_GZ=path/ownershipd-pq.gz  HOSTS="us:192.0.2.10 sg:192.0.2.20"
#   scripts/server/testnet.sh status HOSTS="..."
#
# Per host (by name): BIN_GZ_<name> overrides the binary (e.g. BIN_GZ_eu for the glibc 2.35
# build on Contabo) and INDEXER_<name> the tx indexer (e.g. INDEXER_eu=null on a small disk).
#
# SSH: root with ~/.ssh/ownership_deploy, except hosts listed in ROOT_KEY_DEFAULT
# (shared servers where root uses the operator's normal key).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
HOSTS="${HOSTS:?HOSTS=\"name:ip name:ip ...\"}"
CHAIN_ID="${CHAIN_ID:-qedem-testnet-1}"
ROOT_KEY_DEFAULT="${ROOT_KEY_DEFAULT:-192.0.2.30}"
WORK="${WORK:-$ROOT/.localnet-servers}"
mkdir -p "$WORK"

ssh_opts() { # ip
  local o=(-o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=20)
  case " $ROOT_KEY_DEFAULT " in *" $1 "*) ;; *) o+=(-o IdentitiesOnly=yes -i "$HOME/.ssh/ownership_deploy") ;; esac
  printf '%s\n' "${o[@]}"
}
on()   { local ip=$1; shift; mapfile -t o < <(ssh_opts "$ip"); ssh "${o[@]}" "root@$ip" "CHAIN_ID=$CHAIN_ID $*"; }
put()  { local ip=$1 src=$2 dst=$3; mapfile -t o < <(ssh_opts "$ip"); scp -q "${o[@]}" "$src" "root@$ip:$dst"; }
get()  { local ip=$1 src=$2 dst=$3; mapfile -t o < <(ssh_opts "$ip"); scp -q "${o[@]}" "root@$ip:$src" "$dst"; }
log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
node() { local ip=$1; shift; on "$ip" "bash /opt/ownership-network/node.sh $*"; }
H=/opt/ownership-network/data/node

read -ra LIST <<< "$HOSTS"
names=(); ips=()
for e in "${LIST[@]}"; do names+=("${e%%:*}"); ips+=("${e#*:}"); done
coord="${ips[0]}"

bin_gz()  { local v="BIN_GZ_$1"; echo "${!v:-$BIN_GZ}"; }          # host name -> binary
indexer() { local v="INDEXER_$1"; echo "${!v:-${INDEXER:-kv}}"; }  # host name -> tx indexer

up() {
  BIN_GZ="${BIN_GZ:?BIN_GZ=path to ownershipd-pq.gz}"
  log "1/7 install binary + systemd unit (not started)"
  for i in "${!ips[@]}"; do
    ip="${ips[i]}"; gz="$(bin_gz "${names[i]}")"
    BIN_SHA="$(gzip -dc "$gz" | sha256sum | cut -d" " -f1)"
    if on "$ip" "systemctl is-active --quiet ownershipd"; then echo "$ip: a node is already running here, stop it first"; exit 1; fi
    if [ "$(on "$ip" "sha256sum /opt/ownership-network/bin/ownershipd-pq 2>/dev/null | cut -d' ' -f1")" = "$BIN_SHA" ]; then
      echo "  $ip: same binary already installed, not uploading"
    else
      echo "  $ip: uploading $(basename "$gz")"
      put "$ip" "$gz" /tmp/ownershipd-pq.gz && on "$ip" "gunzip -f /tmp/ownershipd-pq.gz"
    fi
    put "$ip" "$HERE/node.sh" /tmp/node.sh
    put "$ip" "$ROOT/scripts/lib/toml_set.py" /tmp/toml_set.py
    put "$ip" "$ROOT/scripts/lib/genesis_fund.py" /tmp/genesis_fund.py
    put "$ip" "$ROOT/scripts/lib/env.sh" /tmp/env.sh
    on "$ip" "bash /tmp/node.sh install" | sed "s/^/  $ip: /"
  done

  log "2/7 keys on each server (they never leave it)"
  addrs=(); ids=()
  for i in "${!ips[@]}"; do
    out="$(node "${ips[i]}" init "val-${names[i]}")"
    addrs+=("$(sed -n 's/^addr=//p' <<< "$out")"); ids+=("$(sed -n 's/^node_id=//p' <<< "$out")")
    echo "  ${names[i]} ${ips[i]}  ${addrs[i]}  node ${ids[i]}"
  done

  log "3/7 genesis balances on the coordinator (${names[0]})"
  node "$coord" pregenesis "${addrs[@]}"
  get "$coord" "$H/config/genesis.json" "$WORK/pregenesis.json"

  log "4/7 every validator signs its own genesis transaction"
  node "$coord" gentx "$coord" | sed 's/^/  /'
  for i in "${!ips[@]}"; do
    [ "$i" -eq 0 ] && continue
    ip="${ips[i]}"
    put "$ip" "$WORK/pregenesis.json" /tmp/genesis.json
    on "$ip" "install -m 644 -o ownership -g ownership /tmp/genesis.json $H/config/genesis.json && rm /tmp/genesis.json"
    f="$(node "$ip" gentx "$ip" | tail -1)"
    get "$ip" "$f" "$WORK/gentx-${names[i]}.json"
    put "$coord" "$WORK/gentx-${names[i]}.json" "/tmp/gentx-${names[i]}.json"
    on "$coord" "install -m 644 -o ownership -g ownership /tmp/gentx-${names[i]}.json $H/config/gentx/ && rm /tmp/gentx-${names[i]}.json"
  done

  log "5/7 final genesis"
  node "$coord" collect | sed 's/^/  /'
  get "$coord" "$H/config/genesis.json" "$WORK/genesis.json"
  for i in "${!ips[@]}"; do
    [ "$i" -eq 0 ] && continue
    put "${ips[i]}" "$WORK/genesis.json" /tmp/genesis.json
    on "${ips[i]}" "install -m 644 -o ownership -g ownership /tmp/genesis.json $H/config/genesis.json && rm /tmp/genesis.json"
  done
  sha256sum "$WORK/genesis.json" | sed 's/^/  local copy: /'

  log "6/7 config: P2P on 26656, everything else on 127.0.0.1"
  for i in "${!ips[@]}"; do
    peers=()
    for k in "${!ips[@]}"; do [ "$k" -ne "$i" ] && peers+=("${ids[k]}@${ips[k]}:26656"); done
    node "${ips[i]}" config "${ips[i]}" "$(IFS=,; echo "${peers[*]}")" "$(indexer "${names[i]}")" | sed "s/^/  ${names[i]}: /"
  done

  log "7/7 start"
  for ip in "${ips[@]}"; do echo "  $ip: $(node "$ip" start)"; done
  sleep 20
  status
}

status() {
  for i in "${!ips[@]}"; do echo "  ${names[i]} ${ips[i]}: $(node "${ips[i]}" status)"; done
}

case "${1:-}" in
  up) up ;;
  status) status ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
