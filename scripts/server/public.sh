#!/usr/bin/env bash
# Runs ON the public server, as root, after rpcnode.sh. The public front door:
#
#   public.sh install   faucet key + service, static pages, nginx sites, firewall 80/443
#   public.sh tls EMAIL certbot certificates for the three names (needs DNS pointing here,
#                       and agrees to the Let's Encrypt subscriber agreement for EMAIL)
#   public.sh status
#
# Names (qedem.net):
#   rpc.qedem.net       EVM JSON-RPC at /, websocket at /ws, Comet RPC at /comet/, REST at /rest/
#   explorer.qedem.net  static explorer that reads rpc.qedem.net from the browser
#   faucet.qedem.net    static page + /api/ -> faucet.py on 127.0.0.1:8090
#
# Files expected in /tmp/qedem-public/: faucet.py, explorer/, faucet/ (the static pages).
set -euo pipefail
U=ownership
BASE=/opt/ownership-network
BIN=$BASE/bin/ownershipd-pq
FH=$BASE/data/faucet
WWW=/var/www/qedem
SRC=/tmp/qedem-public
CHAIN_ID="${CHAIN_ID:-qedem-testnet-1}"
EVM_CHAIN_ID="${EVM_CHAIN_ID:-16180339}"
NAMES=(rpc.qedem.net explorer.qedem.net faucet.qedem.net)

as_u() { (cd "$BASE/data" && HOME="$BASE" runuser -u "$U" -- "$@"); }

cmd="${1:-}"; shift || true
case "$cmd" in
install)
  [ -d "$SRC" ] || { echo "copy the files to $SRC first"; exit 1; }
  # --- faucet: its own key in its own TEST keyring (testnet coins only) ---
  install -d -m 750 -o "$U" -g "$U" "$FH"
  if ! as_u "$BIN" keys show faucet -a --keyring-backend test --home "$FH" >/dev/null 2>&1; then
    as_u "$BIN" keys add faucet --keyring-backend test --algo eth_secp256k1 --home "$FH" --output json > "$FH/faucet.key.json" 2>&1
    chown "$U:$U" "$FH/faucet.key.json"; chmod 600 "$FH/faucet.key.json"
  fi
  install -m 644 -o root -g root "$SRC/faucet.py" "$BASE/faucet.py"
  cat > /etc/systemd/system/qedem-faucet.service <<UNIT
[Unit]
Description=Qedem testnet faucet
After=network-online.target ownershipd-rpc.service

[Service]
User=$U
Group=$U
WorkingDirectory=$FH
Environment=HOME=$BASE
Environment=FAUCET_HOME=$FH
Environment=CHAIN_ID=$CHAIN_ID
Environment=EVM_CHAIN_ID=$EVM_CHAIN_ID
ExecStart=/usr/bin/python3 $BASE/faucet.py
Restart=on-failure
RestartSec=5
MemoryMax=300M
CPUQuota=50%
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$FH

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now qedem-faucet >/dev/null 2>&1
  systemctl restart qedem-faucet

  # --- static pages ---
  install -d -m 755 "$WWW"
  rm -rf "$WWW/explorer.new" "$WWW/faucet.new"
  cp -r "$SRC/explorer" "$WWW/explorer.new"; cp -r "$SRC/faucet" "$WWW/faucet.new"
  for d in explorer faucet; do rm -rf "$WWW/$d.old"; [ -d "$WWW/$d" ] && mv "$WWW/$d" "$WWW/$d.old"; mv "$WWW/$d.new" "$WWW/$d"; done
  rm -rf "$WWW"/*.old
  chown -R root:root "$WWW"; find "$WWW" -type d -exec chmod 755 {} +; find "$WWW" -type f -exec chmod 644 {} +

  # --- nginx ---
  cat > /etc/nginx/conf.d/qedem-limits.conf <<'NGX'
# Rate limits for the public endpoints (per client IP).
limit_req_zone  $binary_remote_addr zone=qedem_rpc:10m    rate=25r/s;
limit_req_zone  $binary_remote_addr zone=qedem_faucet:10m rate=6r/m;
limit_conn_zone $binary_remote_addr zone=qedem_conn:10m;
limit_req_status  429;
limit_conn_status 429;
map $http_upgrade $qedem_connection_upgrade { default upgrade; '' close; }
NGX
  cat > /etc/nginx/sites-available/qedem-public <<'NGX'
# Anything that is not one of our names gets no answer (on https: no handshake).
server {
  listen 80 default_server;
  listen [::]:80 default_server;
  listen 443 ssl default_server;
  listen [::]:443 ssl default_server;
  ssl_reject_handshake on;
  server_name _;
  return 444;
}

server {
  listen 80;
  listen [::]:80;
  server_name rpc.qedem.net;
  client_max_body_size 512k;
  limit_conn qedem_conn 40;
  # The node sends its own CORS headers; drop them so the browser sees exactly one of each.
  proxy_hide_header Access-Control-Allow-Origin;
  proxy_hide_header Access-Control-Allow-Methods;
  proxy_hide_header Access-Control-Allow-Headers;
  proxy_hide_header Access-Control-Allow-Credentials;
  proxy_hide_header Access-Control-Max-Age;
  proxy_hide_header Vary;
  add_header Access-Control-Allow-Origin "*" always;
  add_header Access-Control-Allow-Methods "GET, POST, OPTIONS" always;
  add_header Access-Control-Allow-Headers "Content-Type" always;
  add_header Access-Control-Max-Age 86400 always;
  add_header X-Content-Type-Options nosniff always;

  # EVM JSON-RPC (MetaMask, Rabby, ethers, viem): POST to the root.
  location = / {
    if ($request_method = OPTIONS) { return 204; }
    default_type application/json;
    if ($request_method = GET) { return 200 '{"name":"Qedem public RPC","chainId":16180339,"evm":"POST /","websocket":"/ws","comet":"/comet/","rest":"/rest/"}'; }
    limit_req zone=qedem_rpc burst=50 nodelay;
    proxy_pass http://127.0.0.1:8555;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_read_timeout 20s;
  }
  location = /ws {
    limit_req zone=qedem_rpc burst=10 nodelay;
    # The trailing "/" is required: the node's websocket server answers only at "/", so without it
    # nginx forwards "/ws" and every handshake gets 404 (found 8 Dec 2026, tests/live_public_test.py PUB-07).
    proxy_pass http://127.0.0.1:8556/;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $qedem_connection_upgrade;
    proxy_read_timeout 300s;
  }
  # CometBFT RPC (Keplr, explorers). Never the unsafe or peer-dialing routes.
  location ~ ^/comet/(unsafe|dial_|debug) { return 403; }
  location /comet/ {
    if ($request_method = OPTIONS) { return 204; }
    limit_req zone=qedem_rpc burst=50 nodelay;
    proxy_pass http://127.0.0.1:26667/;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $qedem_connection_upgrade;
    proxy_read_timeout 20s;
  }
  # Cosmos REST (Keplr, Ping.pub).
  location /rest/ {
    if ($request_method = OPTIONS) { return 204; }
    limit_req zone=qedem_rpc burst=50 nodelay;
    proxy_pass http://127.0.0.1:1327/;
    proxy_read_timeout 20s;
  }
  location / { return 404; }
}

server {
  listen 80;
  listen [::]:80;
  server_name explorer.qedem.net;
  root /var/www/qedem/explorer;
  add_header X-Content-Type-Options nosniff always;
  add_header Referrer-Policy no-referrer always;
  add_header Content-Security-Policy "default-src 'self'; connect-src 'self' https://rpc.qedem.net http://rpc.qedem.net; img-src 'self' data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; script-src 'self' 'unsafe-inline'" always;
  # /tx/<hash>, /address/<addr>, /block/<n>, /token/<addr> all open the same page (MetaMask links).
  location / { try_files $uri $uri/ /index.html; }
}

server {
  listen 80;
  listen [::]:80;
  server_name faucet.qedem.net;
  root /var/www/qedem/faucet;
  add_header X-Content-Type-Options nosniff always;
  add_header Referrer-Policy no-referrer always;
  add_header Content-Security-Policy "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; script-src 'self' 'unsafe-inline'" always;
  location = /api/claim {
    limit_req zone=qedem_faucet burst=3 nodelay;
    proxy_pass http://127.0.0.1:8090;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_read_timeout 40s;
  }
  location = /api/info {
    proxy_pass http://127.0.0.1:8090;
    proxy_set_header X-Real-IP $remote_addr;
  }
  location / { try_files $uri $uri/ =404; }
}
NGX
  ln -sf /etc/nginx/sites-available/qedem-public /etc/nginx/sites-enabled/qedem-public
  rm -f /etc/nginx/sites-enabled/default
  sed -i -E 's/^(\s*)server_tokens\s+[a-z]+;/\1server_tokens off;/' /etc/nginx/nginx.conf
  # Rewriting the site drops what certbot added: put the existing certificate back.
  if [ -d "/etc/letsencrypt/live/${NAMES[0]}" ]; then
    certbot install --nginx --cert-name "${NAMES[0]}" --redirect --non-interactive
  fi
  nginx -t
  systemctl enable --now nginx >/dev/null 2>&1; systemctl reload nginx
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
  rm -rf "$SRC"
  echo "faucet address: $(as_u "$BIN" keys show faucet -a --keyring-backend test --home "$FH")"
  ;;
tls)
  email="${1:?usage: public.sh tls EMAIL}"
  args=(); for n in "${NAMES[@]}"; do args+=(-d "$n"); done
  certbot --nginx "${args[@]}" -m "$email" --agree-tos --no-eff-email --non-interactive --redirect
  systemctl reload nginx
  ;;
status)
  systemctl is-active ownershipd-rpc qedem-faucet nginx | paste -sd' '
  curl -s 127.0.0.1:8090/api/info; echo
  for n in "${NAMES[@]}"; do printf '%s ' "$n"; curl -s -o /dev/null -w '%{http_code}\n' -H "Host: $n" http://127.0.0.1/; done
  ;;
*) sed -n '2,14p' "$0"; exit 2 ;;
esac
