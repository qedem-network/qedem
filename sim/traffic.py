#!/usr/bin/env python3
"""Will a cheap VPS run out of traffic? Monthly traffic of one validator,
from what we measured on the post-quantum devnet (docs/reports/resources-pq.md).

Measured (4 validators, ML-DSA-65 consensus keys, every node with 3 peers):
  147.1 KB per block per node on the wire (sent + received, loopback interface,
  so it includes TCP/IP and encryption overhead). Sent and received are about
  equal, so outgoing is about half.

Consensus gossip crosses every peer link once per vote and once per block part,
so traffic grows about linearly with the number of peers, and with the number
of validators (more votes and bigger commits in every block).
"""
WIRE_KB_PER_BLOCK = 147.1     # measured, 3 peers, 4 validators
MEASURED_PEERS = 3
MEASURED_VALIDATORS = 4
BLOCK_S = 5                   # decided
BLOCKS_PER_MONTH = 86400 / BLOCK_S * 30

PROVIDERS = [  # name, included outgoing GB per month (None = unlimited), what is counted, at the limit, € per extra TB
    ("Contabo Sydney", 10_000, "outgoing only", "no extra charge", 0.0),
    ("OVHcloud Vienna (Local Zone)", None, "-", "unlimited", 0.0),
    ("IONOS USA", None, "-", "unlimited, no overage fees", 0.0),
    ("Bluehost Singapore", None, "-", "unmetered (confirmed in their chat, 6 Dec 2026)", 0.0),
]

# Disk kept per block grows with the validator set: every block stores its
# commit twice (LastCommit in the block, and the SeenCommit), one ML-DSA-65
# signature (3,309 bytes) plus address and time per validator.
# Measured at 4 validators: 36.7 KB blockstore + 21.6 KB state store per block.
KEPT_FIXED_KB = 36.7 - 4 * 6.8 + 21.6   # header, block data, block results
KEPT_PER_VALIDATOR_KB = 6.8             # 2 commits x ~3.4 KB


def monthly_gb(peers: int, validators: int) -> tuple[float, float]:
    per_peer = WIRE_KB_PER_BLOCK / MEASURED_PEERS * validators / MEASURED_VALIDATORS
    both = per_peer * peers * 1024 * BLOCKS_PER_MONTH / 1e9
    return both, both / 2


def main() -> None:
    print(f"Blocks per month at one every {BLOCK_S} s: {BLOCKS_PER_MONTH:,.0f}\n")
    print("| validators | peers per validator | GB per month, both directions | GB per month, outgoing |")
    print("|---|---|---|---|")
    rows = [(4, 3), (4, 5), (4, 10), (4, 15), (4, 50), (7, 15), (25, 15), (25, 8), (100, 15)]
    for v, p in rows:
        both, out = monthly_gb(p, v)
        print(f"| {v} | {p} | {both:,.0f} | {out:,.0f} |")
    print()
    for v in (4, 25, 100):
        both, out = monthly_gb(15, v)
        print(f"\n{v} validators, peers capped at 15 (about {both * 8e9 / (30 * 86400) / 1e6:,.1f} Mbit/s on average, both directions):")
        for name, cap, counted, limit, eur_tb in PROVIDERS:
            need = both if "both" in counted else out
            if cap is None:
                print(f"  {name}: about {need:,.0f} GB -> unlimited")
                continue
            extra = max(0.0, need - cap) / 1000 * eur_tb
            print(f"  {name}: about {need:,.0f} GB ({counted}) -> {100 * need / cap:.0f}% of {cap:,} GB; extra €{extra:,.2f} per month ({limit})")

    print("\nDisk a validator keeps (blocks + state store), by validator set and how long blocks are kept:")
    print("| validators | KB per block | 2 days | 3 days | 7 days |")
    print("|---|---|---|---|---|")
    for v in (4, 25, 50, 100):
        kb = KEPT_FIXED_KB + KEPT_PER_VALIDATOR_KB * v
        days = [kb * 1024 * d * 86400 / BLOCK_S / 1e9 for d in (2, 3, 7)]
        print(f"| {v} | {kb:,.0f} | {days[0]:,.1f} GB | {days[1]:,.1f} GB | {days[2]:,.1f} GB |")

    eur = 1.15
    plans = [("Contabo Cloud VPS 10, Sydney", 6.55 * eur), ("OVHcloud VPS-1 LZ, Vienna", 5.55),
             ("IONOS VPS S+, USA", 6.00), ("Bluehost NVMe 2, Singapore (first year; renews at $5.69)", 4.49)]
    old = [6.55 * eur, 3.81 * eur, 7.00, 7.02]  # OVH was priced in France (EUR 3.81)  # previous plan: VPSDime in Dallas, Cherry Cloud VPS 2 in Singapore
    print("\nPlans per year (USD, EUR at 1.15), compared with the plan before (VPSDime in Dallas, Cherry in Singapore):")
    for (name, m), o in zip(plans, old):
        print(f"  {name}: {m * 12:,.2f} (was {o * 12:,.2f})")
    new_total = sum(m for _, m in plans) * 12 + 10
    old_total = sum(old) * 12 + 10
    print(f"  with a $10 domain: {new_total:,.2f} (was {old_total:,.2f}); saved {old_total - new_total:,.2f}; left of $500: {500 - new_total:,.2f}")


if __name__ == "__main__":
    main()
