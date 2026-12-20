#!/usr/bin/env bash
# Proof and attack tests against the LIVE devnet servers (qedem-testnet-1, 4 validators).
# Runs on the operator's computer (Git Bash / Linux) and needs only ssh, scp and tar here.
#
#   bash scripts/server/attack_live.sh        -> docs/reports/devnet-servers-attacks.md
#   SKIP_LIVE=1 bash scripts/server/attack_live.sh     (no "validator goes offline" test)
#
# What runs where. No key ever leaves its server:
#   - scripts/attack_tests.sh runs ON the US server (the genesis coordinator: it holds the public
#     dev0..dev3 test keys and a kv transaction index), against that node's 127.0.0.1 ports.
#     Python tests use /root/qedem-tests/venv (eth-account, dilithium-py, eth-abi).
#   - Every validator votes YES on the test proposals FROM ITS OWN SERVER with its own key
#     (scripts/server/gov_voter.sh, stopped at the end): the worst case, 100% of stake captured.
#   - This computer checks from the outside: which node ports answer from the internet, garbage
#     on the P2P port, one identical chain on every server, and a validator going offline.
#
# The offline tests, with 4 equal validators (BFT needs more than 2/3 of the stake signing):
#   1 of 4 offline (25%)  -> the chain must KEEP producing blocks;
#   2 of 4 offline (50%)  -> the chain must PAUSE, never fork, and resume when they return.
# With only 3 validators, 1 offline is already more than BFT tolerates, so only the pause is tested.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
CHAIN_ID="${CHAIN_ID:-qedem-testnet-1}"
US="${US:-192.0.2.10}"; SG="${SG:-192.0.2.20}"; EU="${EU:-192.0.2.30}"; AU="${AU-192.0.2.40}"
ALL=("$US" "$SG" "$EU"); [[ -n "$AU" ]] && ALL+=("$AU")   # AU= (empty) for the old 3-server devnet
declare -A NAME=(["$US"]=US ["$SG"]=Singapore ["$EU"]=Germany)
[[ -n "$AU" ]] && NAME[$AU]=Sydney
NV=${#ALL[@]}
ROOT_KEY_DEFAULT="${ROOT_KEY_DEFAULT:-$EU}"
OUT="${OUT:-$ROOT/docs/reports/devnet-servers-attacks.md}"
LOGDIR="${LOGDIR:-$ROOT/.localnet-servers/attack-live}"
VOTE_SECONDS="${VOTE_SECONDS:-3600}"
REMOTE=/root/qedem-tests
H=/opt/ownership-network/data/node
mkdir -p "$LOGDIR"

ssh_opts() { # ip
  local o=(-o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=20)
  case " $ROOT_KEY_DEFAULT " in *" $1 "*) ;; *) o+=(-o IdentitiesOnly=yes -i "$HOME/.ssh/ownership_deploy") ;; esac
  printf '%s\n' "${o[@]}"
}
on()  { local ip=$1; shift; mapfile -t o < <(ssh_opts "$ip"); ssh "${o[@]}" "root@$ip" "CHAIN_ID=$CHAIN_ID $*"; }
put() { local ip=$1 src=$2 dst=$3; mapfile -t o < <(ssh_opts "$ip"); scp -q "${o[@]}" "$src" "root@$ip:$dst"; }
log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
# The node's CLI on a server, as the unprivileged node user (like node.sh).
cli() { local ip=$1; shift; on "$ip" "cd /opt/ownership-network/data && HOME=/opt/ownership-network runuser -u ownership -- /opt/ownership-network/bin/ownershipd-pq $*"; }
# A value from the node's own RPC (127.0.0.1 on that server). $3 is a Python expression on d = result.
rpc() { on "$1" "python3 -c 'import json,urllib.request as u
d=json.load(u.urlopen(\"http://127.0.0.1:26657$2\", timeout=5))[\"result\"]
print($3)'" 2>/dev/null | tr -d '\r'; }
height() { local h; h="$(rpc "$1" /status 'd["sync_info"]["latest_block_height"]')"; echo "${h:-0}"; }
bhash()  { rpc "$1" "/block?height=$2" 'd["block_id"]["hash"]'; }
peers()  { rpc "$1" /net_info 'd["n_peers"]'; }

PRE=(); POST=()
row() { # pre|post id title expected ok evidence
  local r=FAIL; [[ "$5" == 1 ]] && r=PASS
  local line="| $2 | $3 | $4 | **$r** | ${6//|//} |"
  if [[ "$1" == pre ]]; then PRE+=("$line"); else POST+=("$line"); fi
  printf '%-8s %-4s %s\n' "$2" "$r" "$3"; [[ "$r" == FAIL ]] && printf '         evidence: %s\n' "$6"
  return 0
}

log "Servers"
for ip in "${ALL[@]}"; do printf '%-10s height %s, peers %s\n' "${NAME[$ip]}" "$(height "$ip")" "$(peers "$ip")"; done
for ip in "${ALL[@]}"; do [[ "$(height "$ip")" -gt 2 ]] || { echo "${NAME[$ip]} is not answering, stopping"; exit 1; }; done

# ---------- EXT: from the internet ----------
log "Outside checks"
ev=""; ok=1
for ip in "${ALL[@]}"; do
  public="$(on "$ip" "ss -ltnpH | grep -F '\"ownershipd' | awk '{print \$4}' | grep -vE '^(127\.0\.0\.1|\[::1\]|\[::ffff:127\.0\.0\.1\]):' | sort -u | tr '\n' ' '" | tr -d '\r')"
  [[ "$(echo $public)" =~ ^((0\.0\.0\.0|\*|\[::\]):26656[[:space:]]?)+$ ]] || ok=0
  ev+="${NAME[$ip]}: node listens publicly on [${public% }]; "
done
row pre EXT-01 "Node exposes only its P2P port (26656) to the internet" "every other port on 127.0.0.1" "$ok" "$ev"

ev=""; ok=1
for ip in "${ALL[@]}"; do
  opened=""; other=""
  for p in 26657 26658 1317 9090 8545 8546 26660 6060 6065 8100; do
    timeout 4 bash -c "exec 3<>/dev/tcp/$ip/$p" 2>/dev/null || continue
    # On the shared server another program may own the same port number: only the node counts.
    if on "$ip" "ss -ltnpH 'sport = :$p' | grep -qF '\"ownershipd'"; then opened+="$p "; else other+="$p "; fi
  done
  p2p=closed; timeout 4 bash -c "exec 3<>/dev/tcp/$ip/26656" 2>/dev/null && p2p=open
  [[ -z "$opened" && "$p2p" == open ]] || ok=0
  ev+="${NAME[$ip]}: P2P 26656 $p2p, node API ports answering: ${opened:-none}${other:+ (other programs on $other)}; "
done
row pre EXT-02 "RPC, REST, gRPC, EVM JSON-RPC and metrics unreachable from outside" "only 26656 answers" "$ok" "$ev"

declare -A before
for ip in "${ALL[@]}"; do before[$ip]="$(height "$ip")"; done
for ip in "${ALL[@]}"; do
  for _ in $(seq 1 20); do timeout 5 bash -c "head -c 65536 /dev/urandom > /dev/tcp/$ip/26656" 2>/dev/null & done
done
wait; sleep 8
ev=""; ok=1
for ip in "${ALL[@]}"; do
  a="$(height "$ip")"; n="$(peers "$ip")"; act="$(on "$ip" "systemctl is-active ownershipd" | tr -d '\r')"
  [[ "$act" == active && "$a" -gt "${before[$ip]}" && "$n" -ge 2 ]] || ok=0
  ev+="${NAME[$ip]}: $act, height ${before[$ip]} -> $a, peers $n; "
done
row pre EXT-03 "Garbage on the P2P port (20 connections x 64 KB random, every node)" "nodes keep running, peers stay" "$ok" "$ev"

# ---------- NET-01: one chain on all servers ----------
m=999999999; for ip in "${ALL[@]}"; do h="$(height "$ip")"; ((h < m)) && m=$h; done
hs=(); for ip in "${ALL[@]}"; do hs+=("$(bhash "$ip" $((m - 1)))"); done
same=1; for x in "${hs[@]}"; do [[ -n "$x" && "$x" == "${hs[0]}" ]] || same=0; done
row pre NET-01 "$NV servers on $NV continents hold one identical chain" "same block hash on every server" "$same" "height $((m - 1)): ${hs[*]}"

# ---------- the suite, on the US server ----------
log "Uploading the test suite to the US server"
stage="$(mktemp -d)"
mkdir -p "$stage/scripts/lib" "$stage/bin"
cp "$ROOT/scripts/attack_tests.sh" "$stage/scripts/"
cp "$ROOT"/scripts/lib/*.py "$ROOT/scripts/lib/env.sh" "$stage/scripts/lib/"
cp -r "$ROOT/wallets" "$stage/wallets"
mkdir -p "$stage/contracts" && cp -r "$ROOT/contracts/build" "$stage/contracts/build"   # compiled contracts for the PQ wallet test
cat > "$stage/bin/ownershipd" <<'W'
#!/bin/bash
cd /opt/ownership-network/data && HOME=/opt/ownership-network exec runuser -u ownership -- /opt/ownership-network/bin/ownershipd-pq "$@"
W
chmod 755 "$stage/bin/ownershipd"
tar -C "$stage" --exclude=__pycache__ -cf - . | on "$US" "rm -rf $REMOTE/scripts $REMOTE/wallets $REMOTE/contracts $REMOTE/bin; mkdir -p $REMOTE && tar -xf - -C $REMOTE && chown -R root:root $REMOTE/scripts $REMOTE/wallets $REMOTE/contracts $REMOTE/bin"
rm -rf "$stage"
on "$US" "test -x $REMOTE/venv/bin/python" || { echo "no venv on the US server: apt-get install python3-venv; python3 -m venv $REMOTE/venv; $REMOTE/venv/bin/pip install eth-account dilithium-py eth-abi eth-utils jsonschema"; exit 1; }

log "Starting the voters (each validator votes YES from its own server)"
DEV0="$(cli "$US" keys show dev0 -a --keyring-backend test --home "$H" | tr -d '\r')"
[[ "$DEV0" == cosmos1* ]] || { echo "could not read the dev0 address: $DEV0"; exit 1; }
stop_voters() {
  for ip in "${ALL[@]}"; do
    on "$ip" "kill \$(cat /tmp/qedem-voter.pid 2>/dev/null) 2>/dev/null; sleep 1; cat /tmp/qedem-voter.log 2>/dev/null; rm -f /tmp/qedem-voter.sh /tmp/qedem-voter.pid /tmp/qedem-voter.log" \
      > "$LOGDIR/voter-${NAME[$ip]}.log" 2>&1
  done
}
trap stop_voters EXIT
for ip in "${ALL[@]}"; do
  put "$ip" "$HERE/gov_voter.sh" /tmp/qedem-voter.sh
  on "$ip" "nohup timeout $VOTE_SECONDS bash /tmp/qedem-voter.sh $DEV0 $VOTE_SECONDS > /tmp/qedem-voter.log 2>&1 < /dev/null & echo \$! > /tmp/qedem-voter.pid"
done
sleep 3
for ip in "${ALL[@]}"; do printf '%-10s %s\n' "${NAME[$ip]}" "$(on "$ip" "head -1 /tmp/qedem-voter.log" | tr -d '\r')"; done

# The security fund tests need a genesis that has the fund (devnet-2 predates it).
FUND="$(on "$US" "python3 -c \"import json; print(json.load(open('$H/config/genesis.json'))['app_state']['monetary'].get('security_fund') or 0)\"" 2>/dev/null | tr -d '\r')"
EXPECT_FUND=0; [[ -n "$FUND" && "$FUND" != 0 ]] && EXPECT_FUND=1
log "Running scripts/attack_tests.sh on the US server (governance tests take ~2.5 min each; security fund tests: $EXPECT_FUND)"
on "$US" "cd $REMOTE && rm -f suite.log suite.rc report.md && { nohup env PATH=$REMOTE/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  ROOT=$REMOTE BIN=$REMOTE/bin/ownershipd CHAIN_ID=$CHAIN_ID N_VALIDATORS=$NV H0=$H \
  EXTERNAL_VOTERS=1 SINGLE_NODE_VIEW=1 SKIP_LIVE=1 EXPECT_PQ_CONSENSUS=1 EXPECT_FUND=$EXPECT_FUND GOV_WAIT=200 REPORT=$REMOTE/report.md \
  bash -c 'bash scripts/attack_tests.sh > suite.log 2>&1; echo \$? > suite.rc' & } > /dev/null 2>&1 < /dev/null"
shown=0; t0=$SECONDS
until on "$US" "test -f $REMOTE/suite.rc" 2>/dev/null; do
  sleep 20
  n="$(on "$US" "wc -l < $REMOTE/suite.log" 2>/dev/null | tr -d '\r ')"
  if [[ -n "$n" && "$n" -gt "$shown" ]]; then on "$US" "sed -n '$((shown + 1)),${n}p' $REMOTE/suite.log"; shown=$n; fi
  ((SECONDS - t0 > 4500)) && { echo "suite still running after 75 min, stopping the wait"; break; }
done
on "$US" "sed -n '$((shown + 1)),\$p' $REMOTE/suite.log" 2>/dev/null
on "$US" "cat $REMOTE/suite.log" > "$LOGDIR/suite.log" 2>/dev/null
on "$US" "cat $REMOTE/report.md" > "$LOGDIR/suite-report.md" 2>/dev/null
stop_voters; trap - EXIT
for ip in "${ALL[@]}"; do printf '%-10s %s votes cast\n' "${NAME[$ip]}" "$(grep -c 'voted YES' "$LOGDIR/voter-${NAME[$ip]}.log")"; done

# ---------- LIVE: validators go offline ----------
# Waits until every server is past height $1 and checks they all agree on one block hash.
agree_after() {
  local target=$1 m h ok=0
  for _ in $(seq 1 90); do
    sleep 2; m=999999999
    for ip in "${ALL[@]}"; do h="$(height "$ip")"; ((h < m)) && m=$h; done
    ((m >= target)) && { ok=1; break; }
  done
  ((ok)) || { echo "0|did not resume within 180 s ($(for ip in "${ALL[@]}"; do printf '%s %s, ' "${NAME[$ip]}" "$(height "$ip")"; done))"; return; }
  local hs=() same=1
  for ip in "${ALL[@]}"; do hs+=("$(bhash "$ip" $((m - 1)))"); done
  for x in "${hs[@]}"; do [[ -n "$x" && "$x" == "${hs[0]}" ]] || same=0; done
  echo "$same|resumed, height $(height "$US"); all $NV servers agree on block $((m - 1)): $([[ $same == 1 ]] && echo yes || echo no)"
}
if [[ "${SKIP_LIVE:-0}" != 1 ]]; then
  if ((NV >= 4)); then
    log "Stopping the Singapore validator (1 of $NV) for ~30 s"
    on "$SG" "systemctl stop ownershipd"
    sleep 6; hc="$(height "$US")"; sleep 30; hd="$(height "$US")"
    hu="$(bhash "$US" "$hc")"; hE="$(bhash "$EU" "$hc")"
    [[ $((hd - hc)) -ge 3 && -n "$hu" && "$hu" == "$hE" ]] && ok=1 || ok=0
    row post LIVE-01 "1 of $NV validators offline (25%, within BFT tolerance)" "chain keeps producing blocks" "$ok" \
      "US height $hc -> $hd in 30 s; US and Germany agree on block $hc: $([[ "$hu" == "$hE" ]] && echo yes || echo no)"

    log "Also stopping the Sydney validator (2 of $NV, 50%) for ~30 s"
    on "$AU" "systemctl stop ownershipd"
    sleep 8; hc="$(height "$US")"; sleep 20; hd="$(height "$US")"
    hu="$(bhash "$US" "$hc")"; hE="$(bhash "$EU" "$hc")"
    [[ $((hd - hc)) -le 1 && -n "$hu" && "$hu" == "$hE" ]] && ok=1 || ok=0
    row post LIVE-02 "2 of $NV validators offline (50%, more than BFT tolerates)" "chain pauses, never forks" "$ok" \
      "US height $hc -> $hd in 20 s; US and Germany agree on block $hc: $([[ "$hu" == "$hE" ]] && echo yes || echo no)"
    on "$SG" "systemctl start ownershipd"; on "$AU" "systemctl start ownershipd"
    down_ids=(LIVE-03 LIVE-04)
  else
    log "Stopping the Singapore validator for ~30 s"
    on "$SG" "systemctl stop ownershipd"
    sleep 6; hc="$(height "$US")"; sleep 20; hd="$(height "$US")"
    hu="$(bhash "$US" "$hc")"; hE="$(bhash "$EU" "$hc")"
    [[ $((hd - hc)) -le 1 && -n "$hu" && "$hu" == "$hE" ]] && ok=1 || ok=0
    row post LIVE-01 "1 of $NV validators offline (33%, more than $NV validators can tolerate)" "chain pauses, never forks" "$ok" \
      "US height $hc -> $hd in 20 s; US and Germany agree on block $hc: $([[ "$hu" == "$hE" ]] && echo yes || echo no)"
    on "$SG" "systemctl start ownershipd"
    down_ids=(LIVE-02 LIVE-03)
  fi

  r="$(agree_after $((hd + 3)))"
  row post "${down_ids[0]}" "The stopped validators come back" "chain resumes with one single history" "${r%%|*}" "${r#*|}"

  sleep 10
  good="$(cli "$US" "q staking validators --node tcp://127.0.0.1:26657 -o json | jq -r '[.validators[] | select(.status==\"BOND_STATUS_BONDED\" and ((.jailed // false) | not))] | length'" | tr -d '\r')"
  [[ "$good" == "$NV" ]] && ok=1 || ok=0
  row post "${down_ids[1]}" "Nobody jailed or slashed for the outage" "$NV bonded, none jailed" "$ok" "bonded and not jailed: $good"
fi

# ---------- report ----------
rows="$(grep -E '^\| [A-Z]+-[0-9]' "$LOGDIR/suite-report.md" 2>/dev/null)"
rc="$(on "$US" "cat $REMOTE/suite.rc" 2>/dev/null | tr -d '\r')"
sha="$(on "$US" "sha256sum /opt/ownership-network/bin/ownershipd-pq" | cut -c1-16)"
all="$(printf '%s\n' "${PRE[@]}" "$rows" "${POST[@]}" | grep -E '^\| ')"
total="$(grep -c . <<<"$all")"; fails="$(grep -c '\*\*FAIL\*\*' <<<"$all")"
{
  echo "# Qedem devnet on live servers: proof and attack test report"
  echo
  echo "- Date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "- Chain: $CHAIN_ID, EVM chain id 16180339, $NV validators: US (IONOS), Singapore (Bluehost), Germany (Contabo)$([[ -n "$AU" ]] && echo ", Sydney (Bluehost)"), height $(height "$US")"
  echo "- Binary: \`ownershipd-pq\`, sha256 ${sha}…"
  echo "- Governance attacks: every validator voted YES from its own server, with its own key (100% of the stake)."
  echo "- How: \`scripts/server/attack_live.sh\`. It runs \`scripts/attack_tests.sh\` on the US server and the EXT, NET-01 and LIVE checks from the operator's computer.${rc:+ Suite exit code $rc.}"
  echo
  echo "| ID | Test | Expected | Result | Evidence |"
  echo "|---|---|---|---|---|"
  echo "$all"
  echo
  echo "Failed: $fails of $total"
} > "$OUT"
log "Failed: $fails of $total   — report: $OUT   (logs: $LOGDIR)"
exit "$fails"
