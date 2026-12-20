#!/usr/bin/env python3
"""What do the servers cost? Two answers:
  1. The whole network (paid by ~40-120 independent validator operators, from their staking rewards).
  2. What WE (the foundation) pay: our few validators, public RPC, archive nodes, explorer, seeds, testnet.

Prices are USD per month, checked December 2026 (sources in docs/INFRASTRUCTURE.md).
Lines marked "est." are estimates, not quoted prices.
Run: python3 sim/infra_cost.py
"""

# Validator-class server: 8+ cores, 64 GB RAM, ~2 TB NVMe, 1 Gbps.
PROVIDERS = {
    #  name               $/month  note
    "OVHcloud":        (160, "Advance-2, EPYC 4344P 8c/16t, 64 GB, unmetered traffic"),
    "Cherry Servers":  (158, "Ryzen 7700X, 64 GB, 2x1 TB NVMe, 100 TB traffic"),
    "Latitude.sh":     (291, "f4.metal.small, 12 cores, 96 GB, 2x960 GB NVMe, 20 TB traffic"),
    "Vultr":           (350, "bare metal E-2388G, 128 GB, 2x1.92 TB NVMe (Tel Aviv price)"),
    "AWS":             (442, "m7i.2xlarge 1-yr reserved $182 + 1 TB disk ~$80 (est.) + 2 TB egress @ $0.09/GB"),
    "Google Cloud":    (584, "n2-standard-8 $284 + disk ~$100 (est.) + egress ~$200 (est.)"),
    "Own hardware":    (127, "est.: ~$2,400 server over 36 months + power and internet"),
}

# Share of validators per provider (cap 15% each; own hardware >= 30%), from docs/RESILIENCE.md.
MIX = {"OVHcloud": .15, "Cherry Servers": .15, "Latitude.sh": .12, "Vultr": .13,
       "AWS": .08, "Google Cloud": .07, "Own hardware": .30}

SERVERS_PER_VALIDATOR = 3  # 1 signing node + 2 sentry nodes

# What the foundation runs: (item, launch qty, year-1 qty, $/month each, note)
FOUNDATION = [
    ("Our validators (x3 servers each)", 9, 6, 203, "3 then 2 validators, on OVH/Cherry/Latitude (avg)"),
    ("Public RPC nodes (16c/128 GB)", 6, 9, 400, "2-3 per region: Europe, Americas, Asia"),
    ("Archive nodes (for explorer + history)", 2, 2, 455, "Latitude m4.metal.medium, 128 GB, ~4.6 TB NVMe"),
    ("Explorer: Blockscout + database", 1, 1, 350, "Vultr 128 GB, 2x1.92 TB NVMe"),
    ("Explorer web + Ping.pub (VM)", 1, 1, 69, "Latitude vm.small, 4 vCPU 16 GB"),
    ("Seed nodes (VM)", 3, 3, 69, "help new nodes find peers"),
    ("Snapshot / state-sync server", 1, 1, 158, "fast start for new validators"),
    ("Monitoring + public status page (VM)", 1, 1, 69, "Prometheus/Grafana, alerts"),
    ("Testnet validators", 6, 6, 107, "OVH Advance-1"),
    ("Backup storage (per TB)", 2, 4, 8.5, "object storage"),
]

OPERATOR_SUPPORT = (25, 500)  # optional: 25 early operators x $500/month cash, year 1 only


def blended():
    return sum(PROVIDERS[p][0] * s for p, s in MIX.items())


def network(validators):
    servers = validators * SERVERS_PER_VALIDATOR
    return servers, servers * blended()


def foundation(col):
    return sum(row[col] * row[3] for row in FOUNDATION)


if __name__ == "__main__":
    assert abs(sum(MIX.values()) - 1) < 1e-9
    b = blended()
    print(f"Blended price of one validator-class server: ${b:,.0f}/month\n")
    print("1) Whole network (paid by independent operators, not by us)")
    for label, v, ops in (("launch", 60, 40), ("year 1", 150, 120)):
        s, m = network(v)
        print(f"   {label:7}: {v} validators x {SERVERS_PER_VALIDATOR} = {s} servers  ->  ${m:,.0f}/month, "
              f"${m*12:,.0f}/year  (~${m/ops:,.0f}/month per operator, {ops} operators)")
    print("\n2) What the foundation pays")
    for col, label in ((1, "launch"), (2, "year 1")):
        m = foundation(col)
        n = sum(r[col] for r in FOUNDATION if "per TB" not in r[0])
        print(f"   {label:7}: {n} servers  ->  ${m:,.0f}/month, ${m*12:,.0f}/year")
    k, usd = OPERATOR_SUPPORT
    print(f"   optional cash support for {k} early operators: ${k*usd:,.0f}/month, ${k*usd*12:,.0f} in year 1")
    print("\nProvider prices used:")
    for p, (usd, note) in PROVIDERS.items():
        print(f"   {p:15} ${usd:>4}/month  {int(MIX[p]*100):>2}% of validators  {note}")
