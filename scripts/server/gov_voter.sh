#!/usr/bin/env bash
# Runs ON a validator server, as root, for the length of a test run (scripts/server/attack_live.sh).
# Votes YES with this server's own validator key on every proposal in its voting period that was
# submitted by the test proposer. The key never leaves the server.
#
#   gov_voter.sh <proposer address> <seconds to run>
#
# Voting YES on everything from all validators is the worst case for the attack tests: a fully
# captured validator set. The constitution guard must still refuse what it forbids.
set -uo pipefail
PROPOSER="${1:?proposer address}"; DURATION="${2:-3000}"
BASE=/opt/ownership-network
H=$BASE/data/node
CHAIN_ID="${CHAIN_ID:-qedem-testnet-1}"
cli() { (cd "$BASE/data" && HOME="$BASE" runuser -u ownership -- "$BASE/bin/ownershipd-pq" "$@"); }

voted=" "
end=$((SECONDS + DURATION))
echo "$(date -u +%T) voter up, proposer $PROPOSER, for ${DURATION}s"
while ((SECONDS < end)); do
  ids="$(cli q gov proposals --proposal-status voting-period --node tcp://127.0.0.1:26657 -o json 2>/dev/null |
         python3 -c "import sys,json
try: d=json.load(sys.stdin)
except Exception: sys.exit(0)
for p in d.get('proposals') or []:
    if p.get('proposer') == sys.argv[1]: print(p['id'])" "$PROPOSER")"
  for id in $ids; do
    [[ "$voted" == *" $id "* ]] && continue
    out="$(cli tx gov vote "$id" yes --from val --keyring-backend test --home "$H" --chain-id "$CHAIN_ID" \
            --node tcp://127.0.0.1:26657 --gas 300000 --gas-prices "10000000000${DENOM:-aqdm}" -y -o json 2>&1)"
    code="$(python3 -c "import sys,json; print(json.loads(sys.argv[1]).get('code', 1))" "$out" 2>/dev/null || echo 1)"
    if [[ "$code" == 0 ]]; then voted="$voted$id "; echo "$(date -u +%T) voted YES on proposal $id"
    else echo "$(date -u +%T) vote on $id failed: ${out:0:200}"; fi
  done
  sleep 3
done
echo "$(date -u +%T) voter done"
