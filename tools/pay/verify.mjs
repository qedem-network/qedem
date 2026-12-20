#!/usr/bin/env node
// Server-side check that a CoinPay payment really happened, before you ship.
// Node 18+, no dependencies.
//
//   import { verifyPayment } from "./verify.mjs";
//   const r = await verifyPayment({ rpc, router, merchant, txHash, order: "order-1042", amount: "12.5" });
//   if (r.ok) shipOrder();
//
// CLI:  node verify.mjs --rpc URL --router 0x.. --merchant 0x.. --tx 0x.. --order order-1042 --amount 12.5
//
// Works with PaymentRouter (v1) and PaymentRouterV2. With v2, a payment counts only if it was made in
// the coin you expect: the native coin by default, or pass token (and decimals) for a token. The
// result then also has token, cashbackWei and receivedWei (what reached you after the cashback).
//
// The chain finalizes every block (CometBFT), so one receipt with status 1 is final.
import { createHash } from "node:crypto";

export const PAID_TOPIC = "0xf1a05dd04c5cf4ccc375b9e0fec578c0538dc2941b2ba521d80a18b498894f09";
export const PAID_V2_TOPIC = "0x1ab2a60c23830e9e72dc084a27993e849e95752a3c3807c1c096e50438ed24bc";
const NATIVE = "0x" + "0".repeat(40);

export function invoiceIdFromOrder(order) {
  return "0x" + createHash("sha256").update(String(order), "utf8").digest("hex");
}

export function toWei(amount, decimals = 18) {
  const d = Number(decimals);
  const s = String(amount).trim();
  if (!/^\d+(\.\d+)?$/.test(s)) throw new Error("amount must be a plain number");
  const [whole, frac = ""] = s.split(".");
  if (frac.length > d) throw new Error(`more than ${d} decimals`);
  return BigInt(whole) * 10n ** BigInt(d) + (d ? BigInt((frac + "0".repeat(d)).slice(0, d)) : 0n);
}

const pad = (a) => "0x" + a.toLowerCase().replace(/^0x/, "").padStart(64, "0");

export async function verifyPayment({ rpc, router, merchant, txHash, order, invoiceId, amount, amountWei,
                                      token, decimals = 18, fetchImpl = fetch }) {
  const id = (invoiceId || invoiceIdFromOrder(order)).toLowerCase();
  const want = amountWei !== undefined ? BigInt(amountWei) : toWei(amount, decimals);
  const wantToken = (token || NATIVE).toLowerCase();
  const res = await fetchImpl(rpc, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "eth_getTransactionReceipt", params: [txHash] }),
  });
  const { result: r } = await res.json();
  if (!r) return { ok: false, reason: "not found yet" };
  if (r.status !== "0x1") return { ok: false, reason: "transaction failed" };
  for (const log of r.logs || []) {
    const t = (log.topics || []).map((x) => x.toLowerCase());
    if ((log.address || "").toLowerCase() !== router.toLowerCase()) continue;
    if ((t[0] !== PAID_TOPIC && t[0] !== PAID_V2_TOPIC) || t[1] !== pad(merchant) || t[2] !== id) continue;
    if (t[0] === PAID_V2_TOPIC) {
      const d = log.data.slice(2);
      const tok = "0x" + d.slice(24, 64), paid = BigInt("0x" + d.slice(64, 128)), cashback = BigInt("0x" + d.slice(128, 192));
      if (tok.toLowerCase() !== wantToken) return { ok: false, reason: "paid in another coin or token", token: tok };
      if (paid < want) return { ok: false, reason: "paid less than the invoice", amountWei: paid.toString() };
      return { ok: true, payer: "0x" + t[3].slice(26), amountWei: paid.toString(), token: tok, cashbackWei: cashback.toString(),
               receivedWei: (paid - cashback).toString(), blockNumber: parseInt(r.blockNumber, 16) };
    }
    if (wantToken !== NATIVE) continue; // v1 pays only in the native coin
    const paid = BigInt(log.data);
    if (paid < want) return { ok: false, reason: "paid less than the invoice", amountWei: paid.toString() };
    return { ok: true, payer: "0x" + t[3].slice(26), amountWei: paid.toString(), blockNumber: parseInt(r.blockNumber, 16) };
  }
  return { ok: false, reason: "no matching payment in this transaction" };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const a = Object.fromEntries(process.argv.slice(2).reduce((acc, v, i, arr) => (v.startsWith("--") ? [...acc, [v.slice(2), arr[i + 1]]] : acc), []));
  verifyPayment({ rpc: a.rpc, router: a.router, merchant: a.merchant, txHash: a.tx, order: a.order, invoiceId: a.invoice,
                  amount: a.amount, amountWei: a["amount-wei"], token: a.token, decimals: a.decimals ?? 18 })
    .then((r) => { console.log(JSON.stringify(r)); process.exit(r.ok ? 0 : 1); })
    .catch((e) => { console.error(e.message); process.exit(2); });
}
