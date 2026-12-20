#!/usr/bin/env python3
"""An AI-agent client drives the Ownership Network MCP server over stdio,
exactly like Claude Desktop or any MCP client would, against the live chain.

Prints one JSON line per check: {"id", "title", "ok", "evidence"}.
"""
import argparse
import asyncio
import json
import os
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "tools", "mcp", "ownership_mcp.py")


def report(id_, title, ok, evidence):
    print(json.dumps({"id": id_, "title": title, "ok": bool(ok), "evidence": str(evidence)[:300]}), flush=True)


def is_err(res):
    return bool(getattr(res, "is_error", getattr(res, "isError", False)))


def text_of(res):
    return " ".join(getattr(c, "text", "") for c in (res.content or []))


async def run(a):
    state = tempfile.NamedTemporaryFile(delete=False, suffix=".json").name
    os.unlink(state)
    env = {**os.environ, "OWN_RPC": a.rpc, "OWN_MNEMONIC": a.mnemonic, "OWN_MAX_PER_TX": "1",
           "OWN_MAX_PER_DAY": "1.5", "OWN_STATE": state}
    params = StdioServerParameters(command=sys.executable, args=[SERVER], env=env)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            want = ["get_balance", "network_info", "send_coin", "spending_status"]
            report("AGT-01", "AI agent connects over MCP and discovers the tools", tools == want, f"tools: {tools}")

            info = await s.call_tool("network_info", {})
            ok = not is_err(info) and '"chain_id"' in text_of(info)
            report("AGT-02", "Agent reads network, block time and the fee of a payment", ok, text_of(info))

            before = json.loads(text_of(await s.call_tool("get_balance", {"address": a.receiver})))["balance_coin"]
            pay = await s.call_tool("send_coin", {"to": a.receiver, "amount_coin": "0.5"})
            after = json.loads(text_of(await s.call_tool("get_balance", {"address": a.receiver})))["balance_coin"]
            from decimal import Decimal
            delta = Decimal(after) - Decimal(before)
            body = text_of(pay)
            ok = not is_err(pay) and '"final"' in body and delta == Decimal("0.5")
            report("AGT-03", "Agent pays 0.5 QDM in one tool call, final on chain", ok, f"{body}; receiver +{delta}")

            big = await s.call_tool("send_coin", {"to": a.receiver, "amount_coin": "50"})
            report("AGT-04", "Agent asked to pay above its per-payment limit is refused", is_err(big) and "refused" in text_of(big),
                   text_of(big))

            await s.call_tool("send_coin", {"to": a.receiver, "amount_coin": "0.9"})
            over = await s.call_tool("send_coin", {"to": a.receiver, "amount_coin": "0.9"})
            final = json.loads(text_of(await s.call_tool("get_balance", {"address": a.receiver})))["balance_coin"]
            total = Decimal(final) - Decimal(before)
            report("AGT-05", "Daily budget holds even across several small payments",
                   is_err(over) and "daily limit" in text_of(over) and total == Decimal("1.4"),
                   f"{text_of(over)}; total paid today {total} QDM (limit 1.5)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--mnemonic", required=True)
    ap.add_argument("--receiver", required=True)
    try:
        asyncio.run(run(ap.parse_args()))
    except Exception as e:  # report instead of crashing the test run
        report("AGT-00", "MCP agent test ran", False, f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
