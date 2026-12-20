# Shared settings for the local network scripts. Sourced, not executed.
# shellcheck disable=SC2034  # variables are used by the scripts that source this file
# shellcheck shell=bash

ROOT="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
BIN="${BIN:-$ROOT/bin/ownershipd}"
NET="${NET:-$ROOT/.localnet}"
CHAIN_ID="${CHAIN_ID:-ownership-devnet-1}"
# EVM chain id. Testnet 16180339 (one more digit of the golden ratio, 1.6180339; checked free on
# chainid.network 2026-12-07). 1618033 (1.618033…, checked free 2026-12-05) is reserved for mainnet.
# Register it in ethereum-lists/chains before a public testnet (the first merged PR owns the id).
EVM_CHAIN_ID="${EVM_CHAIN_ID:-16180339}"
DENOM="aqdm"             # base unit: 1 QDM = 10^18 aqdm
CONSENSUS_KEY_ALGO="${CONSENSUS_KEY_ALGO:-}"   # empty = upstream default (ed25519); ml_dsa_65 = post-quantum
N_VALIDATORS="${N_VALIDATORS:-4}"
KR=(--keyring-backend test)   # TEST keyring: keys unencrypted. Devnet only!
ALGO=(--algo eth_secp256k1)
GAS_PRICE="10000000000"       # 10 gwei, in aqdm per gas
ONE_COIN="1000000000000000000"

# Well-known PUBLIC test keys from upstream Cosmos EVM (never use with real value).
DEV_MNEMONICS=(
  "copper push brief egg scan entry inform record adjust fossil boss egg comic alien upon aspect dry avoid interest fury window hint race symptom"
  "maximum display century economy unlock van census kite error heart snow filter midnight usage egg venture cash kick motor survey drastic edge muffin visual"
  "will wear settle write dance topic tape sea glory hotel oppose rebel client problem era video gossip glide during yard balance cancel file rose"
  "doll midnight silk carpet brush boring pluck office gown inquiry duck chief aim exit gain never tennis crime fragile ship cloud surface exotic patch"
)
DEV_EVM_ADDR=(
  0xC6Fe5D33615a1C52c08018c47E8Bc53646A0E101
  0x963EBDf2e1f8DB8707D05FC75bfeFFBa1B5BaC17
  0x40a0cb1C63e026A81B55EE1308586E21eec1eFa9
  0x498B5AeC5D439b733dC2F58AB489783A23FB26dA
)

node_home() { echo "$NET/node$1"; }
p2p_port()  { echo $((26656 + 10 * $1)); }
rpc_port()  { echo $((26657 + 10 * $1)); }
app_port()  { echo $((26658 + 10 * $1)); }
api_port()  { echo $((1317 + $1)); }
grpc_port() { echo $((9900 + $1)); }   # 9900+: the EVM ports (8545 + 10i) reach 9095 at node 55
evm_port()  { echo $((8545 + 10 * $1)); }
ws_port()   { echo $((8546 + 10 * $1)); }

toml_set() { python3 "$ROOT/scripts/lib/toml_set.py" "$@"; }

log()  { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "'$1' is required (install it first)"; }

height_of() { # node index
  curl -s "http://127.0.0.1:$(rpc_port "$1")/status" | jq -r '.result.sync_info.latest_block_height // 0' 2>/dev/null || echo 0
}
