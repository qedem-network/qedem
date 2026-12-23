#!/usr/bin/env bash
# Build the Ownership Network node (ownershipd).
#
# What it does, step by step (nothing hidden):
#   1. downloads Cosmos EVM at a pinned release and checks the exact commit;
#   2. copies in our code (ownership/ = money schedule + constitution guard);
#   3. applies our small, readable patch to the example chain (chain/patches/);
#   4. runs our unit tests inside the real build, then builds bin/ownershipd.
#
# Needs: git, Go >= 1.25 (Go downloads the exact toolchain itself), make, gcc.
# Linux or macOS; on Windows use WSL2 (Ubuntu).
#
#   ./scripts/build.sh              build bin/ownershipd
#   ./scripts/build.sh --baseline   also build the unmodified upstream node as
#                                   bin/evmd-upstream, to run the same attacks
#                                   against stock Cosmos EVM for comparison
#   TRACK=pq ./scripts/build.sh     build bin/ownershipd-pq on Cosmos EVM's
#                                   SDK v0.55 / CometBFT v0.40 line, where
#                                   validators can sign blocks with ML-DSA-65
#                                   (post-quantum) keys.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UPSTREAM_REPO="https://github.com/cosmos/evm"
TRACK="${TRACK:-stable}"
case "$TRACK" in
  stable) # latest Cosmos EVM release: SDK v0.54, CometBFT v0.39
    UPSTREAM_REF="v0.7.4"; UPSTREAM_COMMIT="ba66d3106a52f84b1c1ede8d9683c2df98d742ef"; BIN_NAME="ownershipd" ;;
  pq)     # v0.8.0 (2026-12-15): SDK v0.55.2, CometBFT v0.40.1, ML-DSA-65 validators. The testnet's first binary was
          # built from commit 115bbedf (2026-11-13), before v0.8.0 existed; the plan qedem-2 moves the chain here.
    UPSTREAM_REF="v0.8.0"; UPSTREAM_COMMIT="1c66b7619e68d300c69127c7db9697f4ace9eee9"; BIN_NAME="ownershipd-pq" ;;
  *) echo "unknown TRACK=$TRACK (stable|pq)" >&2; exit 1 ;;
esac
BUILD_DIR="${BUILD_DIR:-$ROOT/.build}"   # where upstream is cloned and compiled
BIN_DIR="${BIN_DIR:-$ROOT/bin}"         # where the binaries go
SRC="$BUILD_DIR/cosmos-evm-$TRACK"
BASELINE=false
[[ "${1:-}" == "--baseline" ]] && BASELINE=true

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed"
command -v go  >/dev/null || die "Go is not installed (https://go.dev/dl/, version 1.25 or newer)"
# The Go version the released testnet binary was built with; Go downloads it if needed. A newer
# Go builds too, but bytedance/sonic v1.15 does not support 1.27 and then prints a warning on every command.
if [[ "$TRACK" == pq ]]; then export GOTOOLCHAIN="${GOTOOLCHAIN:-go1.26.12}"; else export GOTOOLCHAIN="${GOTOOLCHAIN:-go1.26.10}"; fi

log "1/4  Upstream Cosmos EVM $UPSTREAM_REF ($TRACK track)"
if [[ ! -d "$SRC/.git" ]]; then
  mkdir -p "$SRC"
  git -C "$SRC" init -q
  git -C "$SRC" remote add origin "$UPSTREAM_REPO"
  git -C "$SRC" fetch -q --depth 1 origin "$UPSTREAM_COMMIT"
  git -C "$SRC" checkout -q FETCH_HEAD
fi
got="$(git -C "$SRC" rev-parse HEAD)"
[[ "$got" == "$UPSTREAM_COMMIT" ]] || die "upstream commit is $got, expected $UPSTREAM_COMMIT (tag moved?)"
git -C "$SRC" checkout -q -- .
git -C "$SRC" clean -qfd evmd
echo "pinned at $got"

mkdir -p "$BIN_DIR"
if $BASELINE && [[ "$TRACK" == stable ]]; then
  log "     baseline: building unmodified upstream evmd -> bin/evmd-upstream"
  (cd "$SRC/evmd" && go build -o "$BIN_DIR/evmd-upstream" ./cmd/evmd)
fi

log "2/4  Copy Ownership Network code into the tree"
cp -R "$ROOT/chain/overlay/ownership" "$SRC/evmd/ownership"
mkdir -p "$SRC/evmd/ownership/protocol"
cp -R "$ROOT/protocol/monetary" "$ROOT/protocol/constitution" "$SRC/evmd/ownership/protocol/"

log "3/4  Apply patches"
for p in "$ROOT"/chain/patches/"$TRACK"/*.patch; do
  echo "  $(basename "$p")"
  git -C "$SRC" apply --whitespace=nowarn "$p"
done
git -C "$SRC" diff --stat

log "4/4  Test and build"
# Post-quantum signatures (ML-DSA-65, FIPS 204) for the 0x...0900 precompile
(cd "$SRC/evmd" && go get github.com/cloudflare/circl@v1.6.5)
(cd "$SRC/evmd" && go test -mod=mod -count=1 ./ownership/...)
if [[ "$TRACK" == pq ]]; then (cd "$SRC" && go test -mod=mod -tags=test -count=1 ./mempool -run 'FallingBehind|CloseWhileBehind'); fi
(cd "$SRC/evmd" && go build -mod=mod -o "$BIN_DIR/$BIN_NAME" ./cmd/evmd)
"$BIN_DIR/$BIN_NAME" version --long 2>/dev/null | head -5 || true
log "Built $BIN_DIR/$BIN_NAME"
echo "Next: ./scripts/localnet.sh start   (4 validators on this machine)"
