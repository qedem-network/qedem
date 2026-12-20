#!/usr/bin/env bash
# Runs on the GitHub Actions runner: copies the server scripts to each host and
# runs them over SSH with the deploy key. Writes one JSON report per host to out/.
#   remote.sh probe 1.2.3.4,5.6.7.8
#   remote.sh setup 1.2.3.4,5.6.7.8
set -euo pipefail
ACTION="$1"; HOSTS="$2"
case "$ACTION" in probe|setup) ;; *) echo "unknown action: $ACTION"; exit 2 ;; esac
IFS=, read -ra H <<< "$HOSTS"
for h in "${H[@]}"; do [[ "$h" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "not an IPv4 address: $h"; exit 2; }; done
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$ROOT/out"
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=yes)
status=0
for h in "${H[@]}"; do
  others=(); for o in "${H[@]}"; do [ "$o" != "$h" ] && others+=("$o"); done
  echo "== $h"
  if ! "${SSH[@]}" "root@$h" 'mkdir -p /root/ownership' 2>"$ROOT/out/$h.err"; then
    echo "   cannot log in with the deploy key"; jq -n --arg h "$h" --arg e "$(cat "$ROOT/out/$h.err")" '{host:$h, error:$e}' > "$ROOT/out/$h.json"; status=1; continue
  fi
  scp -q -o BatchMode=yes -o StrictHostKeyChecking=yes "$ROOT"/scripts/server/{setup,probe}.sh "root@$h:/root/ownership/"
  if [ "$ACTION" = setup ]; then
    "${SSH[@]}" "root@$h" 'bash /root/ownership/setup.sh' > "$ROOT/out/$h.setup.json" || status=1
    cat "$ROOT/out/$h.setup.json"
  fi
  "${SSH[@]}" "root@$h" "bash /root/ownership/probe.sh ${others[*]:-}" > "$ROOT/out/$h.json" || status=1
  cat "$ROOT/out/$h.json"
  rm -f "$ROOT/out/$h.err"
done
exit $status
