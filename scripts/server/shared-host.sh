#!/usr/bin/env bash
# Prepares a node on a SHARED server (one that already runs sites, VoIP, etc.)
# without touching anything else on it. Run as root; safe to run again.
#   bash shared-host.sh "<contents of ownership_deploy.pub>" [size, default 8G]
#
# What it does:
#   - system user `ownership`, password locked, home /opt/ownership-network
#   - the node's data on a fixed-size disk image mounted at /opt/ownership-network/data,
#     so the node can never fill the server's own disk
#   - the deploy key is authorized for `ownership` only, never for root
#   - systemd slice ownership.slice that caps CPU, memory and tasks for the node
# What it does NOT do: change the firewall, sshd settings, swap, or any other service.
set -euo pipefail
PUB="${1:?usage: shared-host.sh \"<public key>\" [size]}"
SIZE="${2:-8G}"
USER_=ownership
DIR=/opt/ownership-network
DATA="$DIR/data"
IMG=/var/lib/ownership-network.img

case "$PUB" in ssh-ed25519\ *|ssh-rsa\ *) ;; *) echo "not a public key"; exit 2 ;; esac

id "$USER_" >/dev/null 2>&1 || useradd --system --home-dir "$DIR" --no-create-home \
  --shell /bin/bash --comment "Ownership Network node" "$USER_"
passwd -l "$USER_" >/dev/null
mkdir -p "$DIR"
chown "$USER_:$USER_" "$DIR"; chmod 750 "$DIR"

if [ ! -f "$IMG" ]; then
  need_kb=$(numfmt --from=iec "$SIZE" | awk '{print int($1/1024)}')
  free_kb=$(df --output=avail -k /var/lib | tail -1)
  [ "$free_kb" -gt $((need_kb + 4*1024*1024)) ] || { echo "refused: less than $SIZE + 4G free on /var/lib"; exit 1; }
  fallocate -l "$SIZE" "$IMG"; chmod 600 "$IMG"
  mkfs.ext4 -q -F -m 0 -L ownership-data "$IMG"
fi
mkdir -p "$DATA"
cp -n /etc/fstab /etc/fstab.before-ownership
grep -q "[[:space:]]$DATA[[:space:]]" /etc/fstab || \
  echo "$IMG $DATA ext4 loop,nofail,noatime 0 0" >> /etc/fstab
systemctl daemon-reload
mountpoint -q "$DATA" || mount "$DATA"
chown "$USER_:$USER_" "$DATA"; chmod 750 "$DATA"

install -d -m 700 -o "$USER_" -g "$USER_" "$DIR/.ssh"
touch "$DIR/.ssh/authorized_keys"
grep -qF "$PUB" "$DIR/.ssh/authorized_keys" || printf '%s\n' "$PUB" >> "$DIR/.ssh/authorized_keys"
chown "$USER_:$USER_" "$DIR/.ssh/authorized_keys"; chmod 600 "$DIR/.ssh/authorized_keys"

cat > /etc/systemd/system/ownership.slice <<'UNIT'
[Unit]
Description=Ownership Network node, capped so the server's other services keep their share

[Slice]
CPUQuota=200%
MemoryHigh=2G
MemoryMax=3G
TasksMax=512
IOWeight=50
UNIT
systemctl daemon-reload

echo "user: $(id "$USER_")"
echo "data: $(df -h --output=size,used,avail,target "$DATA" | tail -1)"
echo "fstab: $(grep "[[:space:]]$DATA[[:space:]]" /etc/fstab)"
echo "slice: $(systemctl show ownership.slice -p CPUQuotaPerSecUSec -p MemoryMax --value | tr '\n' ' ')"
