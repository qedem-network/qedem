#!/usr/bin/env bash
# One-time hardening of a fresh Ubuntu server for an Ownership Network node.
# Safe to run again. Run as root over an SSH *key* session.
#   - keys-only SSH (password login off), on whatever port sshd uses now
#   - firewall: only SSH and the P2P port 26656 open
#   - 4 GB swap when RAM is under 4 GB (builds and resyncs need it)
#   - time sync and automatic security updates, fail2ban for SSH
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

test -s /root/.ssh/authorized_keys || { echo '{"setup":"refused: no SSH key installed for root"}'; exit 1; }

# This script resets the firewall and turns off password login. On a server that
# already hosts other things (sites, VoIP, containers) that would break them, so it
# only runs on a dedicated node unless FORCE_SHARED=1 is set on purpose.
busy="$(for s in nginx apache2 asterisk docker mysql postgresql; do
  if systemctl is-active --quiet "$s" 2>/dev/null; then printf '%s ' "$s"; fi
done)"
if [ -n "$busy" ] && [ "${FORCE_SHARED:-0}" != 1 ]; then
  jq -n --arg s "$busy" '{setup:"refused: shared server, other services are running", services:$s}' 2>/dev/null \
    || echo "{\"setup\":\"refused: shared server, other services are running\",\"services\":\"$busy\"}"
  exit 1
fi

apt-get update -qq
apt-get install -y -qq jq curl ufw chrony unattended-upgrades fail2ban >/dev/null

if [ ! -f /swapfile ] && [ "$(awk '/MemTotal/{print $2}' /proc/meminfo)" -lt 4000000 ]; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

SSH_PORT="$(sshd -T 2>/dev/null | awk '/^port /{p=$2} END{print p}')"  # no early exit: with pipefail that is a SIGPIPE; SSH_PORT="${SSH_PORT:-22}"
cat > /etc/ssh/sshd_config.d/00-ownership.conf <<CONF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
CONF
sshd -t
systemctl reload ssh 2>/dev/null || systemctl reload sshd

ufw --force reset >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw allow "${SSH_PORT}/tcp" >/dev/null
ufw allow 26656/tcp >/dev/null
ufw --force enable >/dev/null

systemctl enable --now chrony >/dev/null 2>&1 || true
systemctl enable --now fail2ban >/dev/null 2>&1 || true
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true

jq -n --arg port "$SSH_PORT" '{setup:"ok", ssh_port:$port, password_login:"off", firewall:["ssh", "26656/tcp"]}'
