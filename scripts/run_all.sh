#!/usr/bin/env bash
# One click, start to finish: tools -> unit tests -> build -> 4 validators ->
# proof tests -> report. Started by RUN-ON-WINDOWS.bat inside WSL (Ubuntu),
# also works on any Linux.
#
# Heavy files (Go, the upstream source, the compiled node, chain data) live on
# the Linux disk under ~/.ownership-network, which is much faster than the
# Windows drive. Progress, logs and the final report are written to ./results
# next to this project so they can be read from Windows.
# Needs no sudo: Go and jq are installed into ~/.local if missing.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$HOME/.ownership-network"
export BUILD_DIR="$WORK/build" BIN_DIR="$WORK/bin" NET="$WORK/localnet"
export BIN="$BIN_DIR/ownershipd"
export PATH="$HOME/.local/go/bin:$HOME/.local/bin:$HOME/go/bin:$PATH"
OUT="$ROOT/results"
mkdir -p "$OUT/logs" "$WORK" "$HOME/.local/bin"
exec > >(tee "$OUT/run.log") 2>&1

STATUS="$OUT/STATUS.txt"
echo "RUNNING since $(date '+%F %T')" > "$STATUS"
step() { echo; echo "=== [$(date +%T)] $*"; echo "$* ($(date +%T))" > "$OUT/STEP.txt"; }
collect() {
  cp "$NET"/logs/*.log "$OUT/logs/" 2>/dev/null
  cp "$ROOT/TEST_REPORT.local.md" "$OUT/" 2>/dev/null
  cp "$NET/node0/config/genesis.json" "$OUT/genesis.json" 2>/dev/null
  true
}
fail() {
  echo; echo "FAILED at: $*"
  echo "FAILED at: $* ($(date '+%F %T'))" > "$STATUS"
  bash "$ROOT/scripts/localnet.sh" stop >/dev/null 2>&1
  collect; exit 1
}

step "1/6 tools"
uname -a; nproc; free -g | head -2
for t in git curl python3 tar; do command -v "$t" >/dev/null || fail "'$t' missing — in Ubuntu run: sudo apt install -y $t"; done
GO_VER=1.25.9
if ! go version 2>/dev/null | grep -qE 'go1\.(2[1-9]|[3-9][0-9])'; then
  echo "Installing Go $GO_VER into ~/.local/go (download ~75 MB from go.dev)"
  curl -fSL "https://go.dev/dl/go${GO_VER}.linux-amd64.tar.gz" -o "$WORK/go.tgz" || fail "downloading Go"
  rm -rf "$HOME/.local/go" && tar -C "$HOME/.local" -xzf "$WORK/go.tgz" || fail "unpacking Go"
fi
export GOTOOLCHAIN=auto
go version || fail "Go not working"
if ! command -v jq >/dev/null; then
  echo "Installing jq into ~/.local/bin"
  curl -fSL https://github.com/jqlang/jq/releases/download/jq-1.7.1/jq-linux-amd64 -o "$HOME/.local/bin/jq" \
    && chmod +x "$HOME/.local/bin/jq" || fail "downloading jq"
fi
if ! python3 -c "import eth_account, dilithium_py" 2>/dev/null; then
  if ! python3 -m pip --version >/dev/null 2>&1; then
    echo "Installing pip for this user"
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "$WORK/get-pip.py" \
      && python3 "$WORK/get-pip.py" --user --break-system-packages --quiet || echo "WARNING: could not install pip"
  fi
  python3 -m pip install --user --break-system-packages --quiet eth-account dilithium-py "mcp==2.3.0" jsonschema \
    || echo "WARNING: eth-account not installed — the MetaMask-style test (PAY-02) will fail"
fi
command -v gcc >/dev/null || echo "note: no C compiler; Go builds without cgo"

step "2/6 unit tests (money rules + constitution)"
(cd "$ROOT/protocol" && go vet ./... && go test -count=1 -cover ./...) || fail "unit tests"
python3 "$ROOT/tests/test_schedule_crosscheck.py" || fail "Go/Python cross-check"

step "3/6 build the node (first time: downloads ~1 GB of Go packages, 5-20 min)"
bash "$ROOT/scripts/build.sh" || fail "build"

step "4/6 start 4 validators"
bash "$ROOT/scripts/localnet.sh" stop >/dev/null 2>&1
bash "$ROOT/scripts/localnet.sh" init || fail "creating the network"
bash "$ROOT/scripts/localnet.sh" start || fail "starting the network"

step "5/6 proof tests"
bash "$ROOT/scripts/attack_tests.sh"
FAILED=$?

step "6/6 stop and collect results"
bash "$ROOT/scripts/localnet.sh" stop
collect
if [[ $FAILED -eq 0 ]]; then
  echo "ALL TESTS PASSED ($(date '+%F %T'))" > "$STATUS"
else
  echo "TESTS FAILED: $FAILED ($(date '+%F %T'))" > "$STATUS"
fi
echo; cat "$STATUS"
echo "Report: results/TEST_REPORT.local.md"
