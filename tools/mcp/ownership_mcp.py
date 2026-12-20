#!/usr/bin/env python3
"""MCP server: lets an AI agent (Claude, ChatGPT, any MCP client) use Qedem.

Tools
  network_info()                -> chain id, height, block time, fee of a transfer in QDM
  get_balance(address?)         -> QDM balance (the agent's own wallet if no address)
  send_coin(to, amount_coin)    -> pays, waits for finality, returns hash + fee
  spending_status()             -> limits and what is left today

Safety: the spending limits are enforced HERE, in code, before anything is
signed. A prompt cannot talk the server past them:
  OWN_MAX_PER_TX    largest single payment in QDM    (default 10)
  OWN_MAX_PER_DAY   total per UTC day in QDM          (default 100)
  OWN_ALLOWLIST     optional comma-separated addresses; if set, payments go only there

Configuration (environment)
  OWN_RPC           EVM JSON-RPC endpoint, e.g. http://127.0.0.1:8545
  OWN_MNEMONIC or OWN_PRIVATE_KEY   the agent's own wallet (give it a small budget, not your savings)
  OWN_STATE         file that remembers today's spending (default ~/.ownership-mcp.json)

Run: python3 ownership_mcp.py   (stdio transport; add it to your MCP client config)
Needs: pip install "mcp==2.3.0" eth-account
"""
import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from eth_account import Account
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError  # message is shown to the agent

Account.enable_unaudited_hdwallet_features()
ONE = Decimal(10) ** 18

server = MCPServer(
    name="ownership-network",
    instructions=(
        "Pay and check balances on Qedem (QDM). Fees are a fraction of a cent and payments "
        "are final in about a second. Every payment is checked against hard spending limits before signing."
    ),
)


def _rpc(method, params):
    url = os.environ.get("OWN_RPC", "http://127.0.0.1:8545")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        out = json.load(r)
    if out.get("error"):
        raise RuntimeError(f"{method}: {out['error'].get('message', out['error'])}")
    return out["result"]


def _account():
    if os.environ.get("OWN_PRIVATE_KEY"):
        return Account.from_key(os.environ["OWN_PRIVATE_KEY"])
    if os.environ.get("OWN_MNEMONIC"):
        return Account.from_mnemonic(os.environ["OWN_MNEMONIC"])
    raise ToolError("no wallet configured: set OWN_MNEMONIC or OWN_PRIVATE_KEY")


def _limit(name, default):
    return Decimal(os.environ.get(name, default))


def _state_path():
    return os.environ.get("OWN_STATE", os.path.expanduser("~/.ownership-mcp.json"))


def _spent_today():
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        with open(_state_path()) as f:
            s = json.load(f)
        return Decimal(s.get("spent", "0")) if s.get("day") == today else Decimal(0)
    except (OSError, ValueError):
        return Decimal(0)


def _add_spent(amount):
    today = datetime.now(timezone.utc).date().isoformat()
    total = _spent_today() + amount
    with open(_state_path(), "w") as f:
        json.dump({"day": today, "spent": str(total)}, f)
    return total


def _coin(wei):
    return str((Decimal(wei) / ONE).normalize())


@server.tool()
def network_info() -> dict:
    """Chain id, latest block, and the cost of a simple transfer in QDM."""
    chain_id = int(_rpc("eth_chainId", []), 16)
    height = int(_rpc("eth_blockNumber", []), 16)
    gas_price = int(_rpc("eth_gasPrice", []), 16)
    b1 = _rpc("eth_getBlockByNumber", [hex(height), False])
    b0 = _rpc("eth_getBlockByNumber", [hex(max(height - 10, 1)), False])
    block_time = (int(b1["timestamp"], 16) - int(b0["timestamp"], 16)) / max(height - max(height - 10, 1), 1)
    return {"network": "Qedem", "chain_id": chain_id, "height": height,
            "avg_block_time_seconds": round(block_time, 2), "transfer_fee_coin": _coin(21000 * gas_price),
            "finality": "a block is final once committed (no reorgs)"}


@server.tool()
def get_balance(address: str = "") -> dict:
    """QDM balance of an address. Empty address = this agent's own wallet."""
    addr = address or _account().address
    wei = int(_rpc("eth_getBalance", [addr, "latest"]), 16)
    return {"address": addr, "balance_coin": _coin(wei)}


@server.tool()
def spending_status() -> dict:
    """The hard limits this agent runs under and how much is left today."""
    per_day = _limit("OWN_MAX_PER_DAY", "100")
    spent = _spent_today()
    allow = [a for a in os.environ.get("OWN_ALLOWLIST", "").split(",") if a]
    return {"max_per_payment_coin": str(_limit("OWN_MAX_PER_TX", "10")), "max_per_day_coin": str(per_day),
            "spent_today_coin": str(spent), "left_today_coin": str(max(per_day - spent, Decimal(0))),
            "allowlist": allow or "any address"}


@server.tool()
def send_coin(to: str, amount_coin: str) -> dict:
    """Send QDM to an address. Refused if it breaks the spending limits. Waits until the payment is final."""
    try:
        amount = Decimal(str(amount_coin))
    except InvalidOperation:
        raise ToolError(f"amount_coin must be a number, got {amount_coin!r}")
    if amount <= 0:
        raise ToolError("amount must be positive")
    per_tx, per_day = _limit("OWN_MAX_PER_TX", "10"), _limit("OWN_MAX_PER_DAY", "100")
    if amount > per_tx:
        raise ToolError(f"refused: {amount} QDM is above the per-payment limit of {per_tx} QDM")
    if _spent_today() + amount > per_day:
        raise ToolError(f"refused: would exceed the daily limit of {per_day} QDM (spent {_spent_today()})")
    allow = [a.lower() for a in os.environ.get("OWN_ALLOWLIST", "").split(",") if a]
    if allow and to.lower() not in allow:
        raise ToolError(f"refused: {to} is not on the allowlist")
    if not (to.startswith("0x") and len(to) == 42):
        raise ToolError("to must be a 0x… address")

    acct = _account()
    chain_id = int(_rpc("eth_chainId", []), 16)
    gas_price = int(_rpc("eth_gasPrice", []), 16) * 2
    nonce = int(_rpc("eth_getTransactionCount", [acct.address, "pending"]), 16)
    tx = {"nonce": nonce, "gasPrice": gas_price, "gas": 21000, "to": to,
          "value": int(amount * ONE), "data": b"", "chainId": chain_id}
    raw = acct.sign_transaction(tx).raw_transaction.hex()
    tx_hash = _rpc("eth_sendRawTransaction", ["0x" + raw.removeprefix("0x")])
    _add_spent(amount)
    for _ in range(60):
        r = _rpc("eth_getTransactionReceipt", [tx_hash])
        if r:
            fee = int(r["gasUsed"], 16) * int(r.get("effectiveGasPrice", hex(gas_price)), 16)
            return {"status": "final" if int(r["status"], 16) == 1 else "failed", "tx_hash": tx_hash,
                    "amount_coin": str(amount), "fee_coin": _coin(fee), "block": int(r["blockNumber"], 16)}
        time.sleep(0.5)
    return {"status": "pending", "tx_hash": tx_hash, "amount_coin": str(amount)}


if __name__ == "__main__":
    server.run()
