#!/usr/bin/env bash
# Set up a fresh WSL Ubuntu for Qedem work: build tools, Go, and the two Python
# environments the tests use. Run it inside Ubuntu, as your own user:
#
#   bash /mnt/d/dev/newcoin/scripts/wsl-setup.sh            # everything except zig
#   WITH_ZIG=1 bash /mnt/d/dev/newcoin/scripts/wsl-setup.sh  # also zig (only for the glibc 2.35 build)
#
# It asks for your Ubuntu password once (sudo, for apt). It creates no keys and
# touches nothing outside your Ubuntu home, apart from installing apt packages.
# Safe to run again: each step skips what is already there.
set -euo pipefail
log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

log "1/5 apt packages (git, make, gcc, curl, python3-venv, jq, rsync)"
sudo apt-get update -qq
sudo apt-get install -y -qq git make gcc build-essential curl ca-certificates rsync jq unzip xz-utils \
  python3 python3-venv python3-pip

log "2/5 Go in ~/.local/go (build.sh needs Go >= 1.25; Go fetches the exact toolchain itself)"
if ! "$HOME/.local/go/bin/go" version >/dev/null 2>&1; then
  GO_VER="$(curl -fsSL 'https://go.dev/VERSION?m=text' | head -1)"
  mkdir -p "$HOME/.local"
  curl -fsSL "https://go.dev/dl/${GO_VER}.linux-amd64.tar.gz" | tar -xz -C "$HOME/.local"
fi
grep -q '.local/go/bin' "$HOME/.bashrc" || echo 'export PATH="$HOME/.local/go/bin:$HOME/go/bin:$PATH"' >> "$HOME/.bashrc"
"$HOME/.local/go/bin/go" version

log "3/5 ~/evm-venv (EVM, payment and site tests, with a headless browser)"
[ -x "$HOME/evm-venv/bin/python" ] || python3 -m venv "$HOME/evm-venv"
"$HOME/evm-venv/bin/pip" install -q --upgrade pip
"$HOME/evm-venv/bin/pip" install -q py-evm eth-account eth-abi eth-keys eth-utils dilithium-py jsonschema playwright
"$HOME/evm-venv/bin/python" -m playwright install --with-deps chromium

log "4/5 ~/qedem-venv (node test suite and AI-agent tests)"
[ -x "$HOME/qedem-venv/bin/python" ] || python3 -m venv "$HOME/qedem-venv"
"$HOME/qedem-venv/bin/pip" install -q --upgrade pip
"$HOME/qedem-venv/bin/pip" install -q eth-account eth-abi eth-utils dilithium-py jsonschema mcp==2.3.0

log "5/5 zig (optional)"
if [ "${WITH_ZIG:-0}" = "1" ] && ! command -v "$HOME/.local/zig/zig" >/dev/null 2>&1; then
  ZIG_URL="$(curl -fsSL https://ziglang.org/download/index.json | python3 -c 'import json,sys; d=json.load(sys.stdin); v=[k for k in d if k!="master"]; v.sort(key=lambda s:[int(x) for x in s.split(".")]); print(d[v[-1]]["x86_64-linux"]["tarball"])')"
  mkdir -p "$HOME/.local/zig"
  curl -fsSL "$ZIG_URL" | tar -xJ -C "$HOME/.local/zig" --strip-components=1
  "$HOME/.local/zig/zig" version
else
  echo "skipped (run with WITH_ZIG=1 to install it)"
fi

mkdir -p "$HOME/qdials"
log "Done. Open a new Ubuntu window (or run: source ~/.bashrc) so Go is on PATH."
echo "Tip: back this Ubuntu up now and then from PowerShell:  wsl --export Ubuntu D:\\backups\\wsl\\ubuntu.tar"
