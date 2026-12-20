#!/usr/bin/env python3
"""How hard is it to stop the network?

CometBFT keeps producing blocks while MORE than 2/3 of the staked voting power is online.
So the network stops only if 1/3 or more of the stake goes offline at the same time.
What matters is not the number of computers but how many INDEPENDENT parties hold that 1/3:
operators, hosting providers, countries. The smallest such number is the Nakamoto coefficient.

Run: python3 sim/resilience.py
"""
import math
import random


def max_offline_equal(n):
    """Validators with equal stake: how many can be offline and blocks still come."""
    return math.ceil(n / 3) - 1


def nakamoto(weights):
    """Smallest number of groups whose combined stake reaches 1/3 (enough to halt)."""
    total = sum(weights)
    acc, k = 0.0, 0
    for w in sorted(weights, reverse=True):
        acc += w
        k += 1
        if acc >= total / 3:
            return k
    return k


def by(validators, key):
    groups = {}
    for v in validators:
        groups[v[key]] = groups.get(v[key], 0) + v["stake"]
    return list(groups.values())


def allocate(shares, n, rnd):
    """Exactly round(share*n) validators per group (largest remainder), in random order."""
    raw = {k: v * n for k, v in shares.items()}
    counts = {k: int(x) for k, x in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - counts[k], reverse=True)[: n - sum(counts.values())]:
        counts[k] += 1
    out = [k for k, c in counts.items() for _ in range(c)]
    rnd.shuffle(out)
    return out


def scenario(name, n_validators, n_operators, providers, countries, stake_skew, seed=7):
    """providers / countries: dict name -> share of validators placed there.
    stake_skew: exponent of a power law; 0 = equal stake, higher = more concentrated."""
    rnd = random.Random(seed)
    prov = allocate(providers, n_validators, rnd)
    ctry = allocate(countries, n_validators, rnd)
    vals = []
    for i in range(n_validators):
        vals.append({
            "stake": 1.0 / (i + 1) ** stake_skew,
            "operator": f"op{i % n_operators}",
            "provider": prov[i],
            "country": ctry[i],
            "_i": i,
        })
    for v in vals:  # home / own hardware: every such validator is its own independent "provider"
        if v["provider"].startswith(("home", "regional")):
            v["provider"] = f"home{v['_i']}"
    nc = {k: nakamoto(by(vals, k)) for k in ("operator", "provider", "country")}
    nc["validator"] = nakamoto([v["stake"] for v in vals])
    servers = n_validators * 3  # signing node + 2 sentry nodes each
    return name, n_validators, n_operators, servers, nc


if __name__ == "__main__":
    print("1) Equal stake: how many validators can go offline and the chain keeps running")
    print(f"{'validators':>10} | {'may be offline':>14} | {'offline that stops blocks':>25}")
    for n in (4, 7, 10, 22, 50, 100, 150):
        f = max_offline_equal(n)
        print(f"{n:>10} | {f:>14} | {f + 1:>25}")

    print("\n2) Real life: stake, hosting and countries are NOT equal. Nakamoto coefficient = how many")
    print("   independent parties must fail together to stop the chain (higher is better).")
    rows = [
        scenario("devnet today", 4, 1, {"one machine": 1}, {"one place": 1}, 0),
        scenario("weak launch", 50, 20, {"AWS": .45, "OVH": .3, "Vultr": .15, "home": .1},
                 {"US": .45, "DE": .35, "NL": .1, "other": .1}, 1.1),
        scenario("recommended launch", 60, 40,
                 {"AWS": .08, "GCP": .07, "OVH": .15, "Cherry": .15, "Latitude": .12, "Vultr": .13, "home/bare metal": .30},
                 {"US": .13, "DE": .12, "SG": .1, "JP": .1, "BR": .1, "IL": .09, "IN": .09, "ZA": .09, "CA": .09, "AU": .09}, 0.5),
        scenario("target (year 1)", 150, 120,
                 {"AWS": .07, "GCP": .06, "OVH": .12, "Cherry": .12, "Latitude": .1, "Vultr": .1, "Azure": .05,
                  "regional hosts": .08, "home/bare metal": .30},
                 {"US": .12, "DE": .1, "SG": .09, "JP": .09, "BR": .09, "IL": .08, "IN": .08, "ZA": .08, "CA": .09, "AU": .09,
                  "AE": .09}, 0.4),
    ]
    print(f"{'scenario':>20} | {'validators':>10} | {'operators':>9} | {'servers':>7} | "
          f"{'by validator':>12} | {'by operator':>11} | {'by hosting':>10} | {'by country':>10} | {'weakest':>7}")
    for name, n, ops, servers, nc in rows:
        print(f"{name:>20} | {n:>10} | {ops:>9} | {servers:>7} | {nc['validator']:>12} | {nc['operator']:>11} | "
              f"{nc['provider']:>10} | {nc['country']:>10} | {min(nc.values()):>7}")
    print("\n'weakest' is what an attacker really needs: e.g. 2 means taking down 2 hosting companies "
          "(or 2 countries) at once stops the chain.")
