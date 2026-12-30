#!/usr/bin/env bash
# Automatic upgrades for a Qedem node installed with docs/VALIDATOR_GUIDE.md. Run as root on the node's server.
#
#   auto_upgrade.sh on       the node installs every upgrade that passes a vote (restarts the node once)
#   auto_upgrade.sh status   what runs now, and whether the next upgrade is ready
#   auto_upgrade.sh off      back to installing upgrades by hand (restarts the node once)
#
#   ALERT_URL=https://ntfy.sh/a-name-only-you-know auto_upgrade.sh on     also send a message when an upgrade is ready or fails
#
# The network still decides: nothing changes until an upgrade passes an on-chain vote, and the plan carries the SHA-256 of
# the file. Your keys are not read or moved, and nothing new runs as root. The work is done by qedem_upgrade.py.
set -euo pipefail
# a node installed differently from the guide: QEDEM_SERVICE, QEDEM_USER, QEDEM_HOME, QEDEM_BIN, QEDEM_RPC
SVC="${QEDEM_SERVICE:-qedemd}"; RUNAS="${QEDEM_USER:-qedem}"; NODEHOME="${QEDEM_HOME:-/home/$RUNAS/.qedem}"
BIN="${QEDEM_BIN:-/usr/local/bin/ownershipd-pq}"; PROG="$(basename "$BIN")"; RPC="${QEDEM_RPC:-http://127.0.0.1:26657}"
V="$NODEHOME/versions"; LIB=/usr/local/lib/qedem; U=/etc/systemd/system; DROP="$U/$SVC.service.d/auto-upgrade.conf"
die() { echo "ERROR: $*" >&2; exit 1; }
height() { curl -s -m 5 "$RPC/status" | grep -oE '"latest_block_height": ?"[0-9]+' | grep -oE '[0-9]+$' || echo 0; }
moving() { local a b; a="$(height)"; for _ in $(seq 1 45); do sleep 2; b="$(height)"; [ "$b" -gt "$((a > 0 ? a : b))" ] && return 0; [ "$a" -gt 0 ] || a="$b"; done; return 1; }
asnode() { runuser -u "$RUNAS" -- "$@"; }

case "${1:-}" in
on)
  [ "$(id -u)" = 0 ] || die "run as root"
  systemctl cat "$SVC" >/dev/null 2>&1 || die "no service named $SVC"
  [ ! -e "$DROP" ] || { echo "already on"; exit 0; }
  [ -x "$BIN" ] && [ -d "$NODEHOME/data" ] || die "expected the program at $BIN and the node at $NODEHOME"
  start="$(systemctl cat "$SVC" | grep '^ExecStart=' | tail -1)"; args="${start#ExecStart="$BIN"}"
  [ "$args" != "$start" ] || die "$SVC does not start $BIN"
  moving || die "the node is not following the chain now. Fix that first, then run this again."

  # versions/<name>/bin/<program>, and "current" points at the one that runs. A node that has been through an upgrade says
  # so in upgrade-info.json. The folder gets that name, or the old upgrade would look like a new one.
  now=first; info="$NODEHOME/data/upgrade-info.json"
  [ ! -s "$info" ] || now="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$info")"
  [[ "$now" =~ ^[a-z0-9][a-z0-9.-]*$ ]] || die "unexpected upgrade name in $info"
  asnode mkdir -p "$V/$now/bin"; asnode cp "$BIN" "$V/$now/bin/$PROG"; asnode ln -sfn "$now" "$V/current"

  install -D -m 755 "$(dirname "$0")/qedem_upgrade.py" "$LIB/qedem_upgrade.py"
  cat > $U/qedem-upgrade.service <<UNIT
[Unit]
Description=Qedem: fetch the next voted upgrade, and switch to it at its block

[Service]
Type=oneshot
User=$RUNAS
Environment=QHOME=$NODEHOME PROG=$PROG SERVICE=$SVC NODE=tcp://${RPC#http://}
${ALERT_URL:+Environment="ALERT_URL=$ALERT_URL"}
ExecStart=/usr/bin/python3 $LIB/qedem_upgrade.py
NoNewPrivileges=yes
SyslogIdentifier=qedem-upgrade
UNIT
  cat > $U/qedem-upgrade.timer <<UNIT
[Unit]
Description=Qedem: look for a voted upgrade every minute

[Timer]
OnBootSec=60
OnUnitActiveSec=60

[Install]
WantedBy=timers.target
UNIT
  cat > $U/qedem-upgrade.path <<UNIT
[Unit]
Description=Qedem: the node has stopped for an upgrade

[Path]
PathModified=$info

[Install]
WantedBy=paths.target
UNIT
  mkdir -p "$(dirname "$DROP")"
  cat > "$DROP" <<UNIT
[Service]
WorkingDirectory=$V
ExecStart=
ExecStart=$V/current/bin/$PROG$args
Restart=always
UNIT
  systemctl daemon-reload; systemctl restart "$SVC"
  if ! moving; then
    rm -f "$DROP" $U/qedem-upgrade.{service,timer,path}; systemctl daemon-reload; systemctl restart "$SVC"
    die "the node did not go on from its new place, so it is back to how it was. See: journalctl -u $SVC"
  fi
  systemctl enable -q --now qedem-upgrade.timer qedem-upgrade.path; systemctl start qedem-upgrade || true
  # the command line always uses the version that runs
  p="/home/$RUNAS/.profile"; grep -qs versions/current "$p" || echo "PATH=\"$V/current/bin:\$PATH\"   # Qedem: the version that runs now" | asnode tee -a "$p" >/dev/null
  echo "on: the node runs at block $(height). Upgrades that pass a vote install themselves." ;;
status)
  [ -e "$DROP" ] && echo "automatic upgrades: on" || echo "automatic upgrades: off"
  echo "node: $(systemctl is-active "$SVC"), block $(height), version $(basename "$(readlink "$V/current" 2>/dev/null || echo "by hand")")"
  [ ! -e "$DROP" ] || journalctl -t qedem-upgrade -n 1 -o cat --no-pager ;;
off)
  [ "$(id -u)" = 0 ] || die "run as root"
  [ -e "$DROP" ] || { echo "already off"; exit 0; }
  systemctl disable -q --now qedem-upgrade.timer qedem-upgrade.path; systemctl stop qedem-upgrade 2>/dev/null || true
  install -m 755 "$V/current/bin/$PROG" "$BIN.next" && mv "$BIN.next" "$BIN"      # keep the version that runs
  rm -f $U/qedem-upgrade.{service,timer,path} "$DROP"; sed -i '\|versions/current|d' "/home/$RUNAS/.profile" 2>/dev/null || true
  systemctl daemon-reload; systemctl restart "$SVC"; mv "$V" "$V.off-$(date +%s)"
  moving || die "the node does not follow the chain. See: journalctl -u $SVC"
  echo "off: the node runs at block $(height). Install the next upgrade by hand." ;;
*) sed -n '2,11p' "$0"; exit 1 ;;
esac
