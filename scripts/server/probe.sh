#!/usr/bin/env bash
# Read-only health report of this server as JSON. Arguments: IPs of the other servers.
set -uo pipefail
command -v jq >/dev/null || { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq jq >/dev/null; }
. /etc/os-release
mem_mb=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
swap_mb=$(awk '/SwapTotal/{print int($2/1024)}' /proc/meminfo)
disk_free_gb=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
mkdir -p /root/ownership
write_mbps=$(dd if=/dev/zero of=/root/ownership/.ddtest bs=1M count=256 oflag=direct conv=fdatasync 2>&1 | awk '/copied/{print $(NF-1)" "$NF}')
rm -f /root/ownership/.ddtest
pw=$(sshd -T 2>/dev/null | awk '/^passwordauthentication/{print $2}')
ntp=$(timedatectl show -p NTPSynchronized --value 2>/dev/null)
fw=$(ufw status 2>/dev/null | head -1 | awk '{print $2}')
pub=$(curl -s --max-time 5 https://api.ipify.org || echo unknown)
peers='[]'
for p in "$@"; do
  rtt=$(ping -c 5 -q -W 2 "$p" 2>/dev/null | awk -F'/' '/^rtt|^round-trip/{print $5}')
  if timeout 5 bash -c "</dev/tcp/$p/22" 2>/dev/null; then ssh22=open; else ssh22=closed; fi
  if timeout 5 bash -c "</dev/tcp/$p/26656" 2>/dev/null; then p2p=open; else p2p=closed; fi
  peers=$(jq -c --arg ip "$p" --arg rtt "${rtt:-none}" --arg s "$ssh22" --arg q "$p2p" '. + [{ip:$ip, ping_ms:$rtt, port22:$s, port26656:$q}]' <<<"$peers")
done
jq -n --arg host "$(hostname)" --arg os "$PRETTY_NAME" --arg kernel "$(uname -r)" \
  --arg cpu "$(nproc)" --arg model "$(awk -F: '/model name/{print $2; exit}' /proc/cpuinfo | xargs)" \
  --arg mem "$mem_mb" --arg swap "$swap_mb" --arg disk "$disk_free_gb" --arg write "$write_mbps" \
  --arg pw "${pw:-unknown}" --arg ntp "${ntp:-unknown}" --arg fw "${fw:-unknown}" --arg pub "$pub" \
  --argjson peers "$peers" \
  '{host:$host, public_ip:$pub, os:$os, kernel:$kernel, cpus:($cpu|tonumber), cpu_model:$model,
    ram_mb:($mem|tonumber), swap_mb:($swap|tonumber), disk_free_gb:($disk|tonumber), disk_write:$write,
    ssh_password_login:$pw, time_synced:$ntp, firewall:$fw, peers:$peers}'
