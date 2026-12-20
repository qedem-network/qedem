#!/usr/bin/env python3
"""Security budget of the COIN money design — who pays the validators?

A proof-of-stake chain is safe only while (a) running validators pays, and
(b) buying a third of the staked coins costs more than an attacker can gain.
Both depend on the yearly rewards. This script puts numbers on it for the
current design (1,000,000 COIN/yr = 1% of genesis supply, falling to 0.5% by
year 100; 50% of fees burned) and for the recommended addition that does not
raise inflation: a pre-funded security reserve released by code.

All prices are hypothetical. Run: python3 sim/security_budget.py
"""

SUPPLY = 100_000_000            # COIN at genesis
ISSUANCE = 1_000_000            # COIN per year (fixed): 1% of genesis supply
COMMUNITY_TAX = 0.10            # share of rewards to the community pool
FEE_BURN = 0.50                 # share of fees destroyed
STAKED_RATIO = 0.50             # half of all COIN staked (typical PoS: 40-70%)
VALIDATORS = 100
SERVER_COST_USD = 3_000         # per validator per year (8 vCPU, 16 GB, NVMe, bandwidth)
FEE_PER_TX_USD = 0.001          # "very small fees"
RESERVE_PER_YEAR = 1_000_000    # recommended: 10M COIN reserve (10% of genesis) released over 10 years


def row(price, tx_per_day, extra_coin=0.0):
    staked = SUPPLY * STAKED_RATIO
    fees_coin = tx_per_day * 365 * FEE_PER_TX_USD / price
    to_stakers = (ISSUANCE + extra_coin + fees_coin * (1 - FEE_BURN)) * (1 - COMMUNITY_TAX)
    apr = to_stakers / staked
    budget_usd = to_stakers * price
    per_validator_usd = budget_usd / VALIDATORS
    attack_usd = staked / 3 * price       # buy 1/3 of the stake (no slippage)
    return apr, budget_usd, per_validator_usd, attack_usd, fees_coin * FEE_BURN


def fmt_usd(x):
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if x >= div:
            return f"${x / div:,.1f}{unit}"
    return f"${x:,.0f}"


def table(title, extra_coin):
    print(f"\n{title}")
    print(f"{'price':>7} {'tx/day':>9} | {'staking APR':>11} {'security budget/yr':>18} "
          f"{'per validator/yr':>16} {'covers server?':>14} {'cost of 1/3 stake':>17}")
    for price in (0.01, 0.10, 1.0, 10.0):
        for tx in (10_000, 1_000_000):
            apr, budget, per_val, attack, _ = row(price, tx, extra_coin)
            ok = "yes" if per_val >= SERVER_COST_USD else "NO"
            print(f"{'$'+format(price, 'g'):>7} {tx:>9,} | {apr:>10.2%} {fmt_usd(budget):>18} "
                  f"{fmt_usd(per_val):>16} {ok:>14} {fmt_usd(attack):>17}")


if __name__ == "__main__":
    print(f"Assumptions: {SUPPLY:,} COIN, {STAKED_RATIO:.0%} staked, {VALIDATORS} validators, "
          f"server ${SERVER_COST_USD:,}/yr each, fee ${FEE_PER_TX_USD}/tx, {FEE_BURN:.0%} of fees burned, "
          f"{COMMUNITY_TAX:.0%} community tax")
    table("A) CURRENT DESIGN — 1,000,000 COIN/yr issuance + fees", 0)
    table("B) RECOMMENDED — same issuance + 1M COIN/yr from a 10M pre-funded security "
          "reserve (10 years, no new coins)", RESERVE_PER_YEAR)
    _, _, _, _, burned = row(0.10, 1_000_000)
    print(f"\nFor the fee burn to cancel issuance (net zero supply growth) the chain must burn "
          f"{ISSUANCE:,} COIN/yr; at $0.10/COIN and $0.001/tx that needs "
          f"{ISSUANCE * 0.10 / FEE_PER_TX_USD / FEE_BURN / 365:,.0f} transactions per day "
          f"(1M tx/day burns {burned:,.0f} COIN/yr).")
