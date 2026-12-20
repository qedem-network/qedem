#!/usr/bin/env bash
# Runs Blockscout — the open-source alternative to Etherscan — against the RUNNING local network
# and checks that it indexes our chain: blocks, transactions, balances. Then opens the web UI
# and takes screenshots.
#
# Needs docker. Writes EXPLORER_REPORT.md and explorer/*.png (and logs) into $OUT_DIR.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need docker; need curl; need jq
OUT_DIR="${OUT_DIR:-$ROOT/explorer-out}"
mkdir -p "$OUT_DIR"
RPC="http://127.0.0.1:$(evm_port 0)"
WS="ws://127.0.0.1:$(ws_port 0)"
API="http://127.0.0.1:4000"
UI="http://127.0.0.1:3000"
BS_BACKEND="${BS_BACKEND:-ghcr.io/blockscout/blockscout:latest}"
BS_FRONTEND="${BS_FRONTEND:-ghcr.io/blockscout/frontend:latest}"
RESULTS=()
rec() { RESULTS+=("| $1 | $2 | **$([[ "$3" == 1 ]] && echo PASS || echo FAIL)** | ${4//|//} |"); echo "$1 $([[ "$3" == 1 ]] && echo PASS || echo FAIL) $2 — $4"; }

docker rm -f bs-db bs-backend bs-frontend >/dev/null 2>&1
docker run -d --name bs-db --network host -e POSTGRES_USER=blockscout -e POSTGRES_PASSWORD=blockscout \
  -e POSTGRES_DB=blockscout postgres:17 >/dev/null
for _ in $(seq 1 60); do docker exec bs-db pg_isready -U blockscout >/dev/null 2>&1 && break; sleep 1; done

docker run -d --name bs-backend --network host \
  -e DATABASE_URL=postgresql://blockscout:blockscout@127.0.0.1:5432/blockscout -e ECTO_USE_SSL=false \
  -e ETHEREUM_JSONRPC_VARIANT=geth -e ETHEREUM_JSONRPC_HTTP_URL="$RPC" -e ETHEREUM_JSONRPC_TRACE_URL="$RPC" \
  -e ETHEREUM_JSONRPC_WS_URL="$WS" -e CHAIN_ID="$EVM_CHAIN_ID" -e QDM=QDM -e COIN_NAME=QDM \
  -e NETWORK="Ownership Network" -e SUBNETWORK=devnet -e PORT=4000 \
  -e SECRET_KEY_BASE=56NtB48ear7+wMSf0IQuWDAAazhpb31qyc7GiyspBP2vh7t5zlCsF5QDv76chXeN \
  -e INDEXER_DISABLE_INTERNAL_TRANSACTIONS_FETCHER=true -e INDEXER_DISABLE_PENDING_TRANSACTIONS_FETCHER=true \
  -e DISABLE_EXCHANGE_RATES=true -e API_V2_ENABLED=true \
  "$BS_BACKEND" sh -c 'bin/blockscout eval "Elixir.Explorer.ReleaseTasks.create_and_migrate()" && bin/blockscout start' >/dev/null

blocks=0
for _ in $(seq 1 120); do
  blocks="$(curl -s "$API/api/v2/blocks" | jq '.items | length' 2>/dev/null || echo 0)"
  [[ "${blocks:-0}" -gt 0 ]] && break
  sleep 3
done
latest="$(curl -s "$API/api/v2/blocks" | jq -r '.items[0].height // empty' 2>/dev/null)"
chain_h="$(height_of 0)"
[[ "${blocks:-0}" -gt 0 ]] && ok=1 || ok=0
rec EXP-01 "Blockscout indexes our blocks" "$ok" "explorer latest block ${latest:-none}, chain height $chain_h"

sleep 20
txs="$(curl -s "$API/api/v2/transactions" | jq '.items | length' 2>/dev/null || echo 0)"
first_tx="$(curl -s "$API/api/v2/transactions" | jq -r '.items[0].hash // empty' 2>/dev/null)"
[[ "${txs:-0}" -gt 0 ]] && ok=1 || ok=0
rec EXP-02 "Blockscout shows our transactions" "$ok" "transactions on first page: ${txs:-0}; latest ${first_tx:-none}"

bal="$(curl -s "$API/api/v2/addresses/${DEV_EVM_ADDR[2]}" | jq -r '.coin_balance // empty' 2>/dev/null)"
rpc_bal="$(curl -s -X POST -H 'Content-Type: application/json' "$RPC" \
  -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"eth_getBalance\",\"params\":[\"${DEV_EVM_ADDR[2]}\",\"latest\"]}" | jq -r .result)"
[[ -n "$bal" && "$bal" != null && "$bal" != 0 ]] && ok=1 || ok=0
rpc_dec="$(python3 -c "print(int('${rpc_bal:-0x0}', 16))" 2>/dev/null || echo "?")"
rec EXP-03 "Blockscout shows balances in QDM" "$ok" "explorer balance ${bal:-none} aqdm, node balance $rpc_dec aqdm (may differ by the newest blocks)"

stats="$(curl -s "$API/api/v2/stats" | jq -c '{total_blocks, total_transactions, total_addresses, average_block_time}' 2>/dev/null)"
rec EXP-04 "Network statistics page" "$([[ -n "$stats" && "$stats" != null ]] && echo 1 || echo 0)" "${stats:-none}"

# ---- the web site itself ----
docker run -d --name bs-frontend --network host \
  -e NEXT_PUBLIC_API_HOST=127.0.0.1 -e NEXT_PUBLIC_API_PORT=4000 -e NEXT_PUBLIC_API_PROTOCOL=http \
  -e NEXT_PUBLIC_API_WEBSOCKET_PROTOCOL=ws -e NEXT_PUBLIC_APP_HOST=127.0.0.1 -e NEXT_PUBLIC_APP_PORT=3000 \
  -e NEXT_PUBLIC_APP_PROTOCOL=http -e NEXT_PUBLIC_NETWORK_NAME="Ownership Network" \
  -e NEXT_PUBLIC_NETWORK_SHORT_NAME="Ownership" -e NEXT_PUBLIC_NETWORK_ID="$EVM_CHAIN_ID" \
  -e NEXT_PUBLIC_NETWORK_CURRENCY_NAME=QDM -e NEXT_PUBLIC_NETWORK_CURRENCY_SYMBOL=QDM \
  -e NEXT_PUBLIC_NETWORK_CURRENCY_DECIMALS=18 -e NEXT_PUBLIC_IS_TESTNET=true \
  -e NEXT_PUBLIC_NETWORK_RPC_URL="$RPC" -e PORT=3000 -e HOSTNAME=0.0.0.0 \
  "$BS_FRONTEND" >/dev/null
up=0
for _ in $(seq 1 90); do
  [[ "$(curl -s -o /dev/null -w '%{http_code}' "$UI/")" == 200 ]] && { up=1; break; }
  sleep 2
done
rec EXP-05 "Explorer web site is up" "$up" "GET $UI/ -> $(curl -s -o /dev/null -w '%{http_code}' "$UI/")"

if ((up)) && python3 -c "import playwright" 2>/dev/null; then
  python3 - "$UI" "$OUT_DIR" "${first_tx:-}" "${DEV_EVM_ADDR[2]}" <<'EOF' && shots=1 || shots=0
import sys, time
from playwright.sync_api import sync_playwright
ui, out, tx, addr = sys.argv[1:5]
pages = [("home", "/"), ("blocks", "/blocks"), ("address", f"/address/{addr}")]
if tx:
    pages.append(("transaction", f"/tx/{tx}"))
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1366, "height": 900})
    ok = 0
    for name, path in pages:
        try:
            pg.goto(ui + path, wait_until="load", timeout=60000)
            time.sleep(8)
            pg.screenshot(path=f"{out}/explorer-{name}.png", full_page=False)
            ok += 1
            print("screenshot", name)
        except Exception as e:  # keep going: one slow page must not lose the others
            print("screenshot failed", name, e)
    b.close()
    sys.exit(0 if ok else 1)
EOF
fi
rec EXP-06 "Screenshots of the explorer" "${shots:-0}" "$(find "$OUT_DIR" -maxdepth 1 -name '*.png' -printf '%f ' 2>/dev/null)"

docker logs bs-backend 2>&1 | tail -n 200 > "$OUT_DIR/blockscout-backend.log"
docker logs bs-frontend 2>&1 | tail -n 100 > "$OUT_DIR/blockscout-frontend.log"
{
  echo "# Explorer test: Blockscout on Ownership Network"
  echo
  echo "- Date: $(date -u +%Y-%m-%dT%H:%M:%SZ), images: $BS_BACKEND, $BS_FRONTEND"
  echo
  echo "| ID | Check | Result | Evidence |"
  echo "|---|---|---|---|"
  printf '%s\n' "${RESULTS[@]}"
} > "$OUT_DIR/EXPLORER_REPORT.md"
docker rm -f bs-db bs-backend bs-frontend >/dev/null 2>&1
exit 0
