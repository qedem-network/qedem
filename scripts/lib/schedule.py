#!/usr/bin/env python3
"""Independent re-implementation of the QDM issuance schedule.

Used by the attack tests to check the live chain against the published rule
without trusting the chain's own code. Must match protocol/monetary exactly
(checked by tests/test_schedule_crosscheck.py against vectors from the Go code).

  issued(t) = 1,000,000 QDM * t / year   for 0 <= t < 100 years
  issued(t) = 100,000,000 QDM            afterwards

Security fund (10,000,000 QDM set aside at genesis, not new money):
  one amount per year, falling: 1.9M, 1.7M, ... 0.1M QDM (sum 10M),
  spread linearly inside each year; 10,000,000 QDM after 10 years

  schedule.py <start> <now>          cumulative issuance
  schedule.py --fund <start> <now>   cumulative security fund release
"""
from datetime import datetime, timezone

ONE_COIN = 10**18
GENESIS_SUPPLY = 100_000_000 * ONE_COIN
ANNUAL_ISSUANCE = 1_000_000 * ONE_COIN
YEARS = 100
YEAR_NS = 31_557_600 * 10**9  # Julian year
CAP = ANNUAL_ISSUANCE * YEARS
FUND = 10_000_000 * ONE_COIN
FUND_YEARS = 10
FUND_TRANCHES = [c * 100_000 * ONE_COIN for c in (19, 17, 15, 13, 11, 9, 7, 5, 3, 1)]
assert sum(FUND_TRANCHES) == FUND and len(FUND_TRANCHES) == FUND_YEARS


def cumulative_issuance(elapsed_ns: int) -> int:
    if elapsed_ns <= 0:
        return 0
    if elapsed_ns >= YEARS * YEAR_NS:
        return CAP
    return ANNUAL_ISSUANCE * elapsed_ns // YEAR_NS


def fund_released(elapsed_ns: int) -> int:
    if elapsed_ns <= 0:
        return 0
    if elapsed_ns >= FUND_YEARS * YEAR_NS:
        return FUND
    years, rest = divmod(elapsed_ns, YEAR_NS)
    return sum(FUND_TRANCHES[:years]) + FUND_TRANCHES[years] * rest // YEAR_NS


def parse_rfc3339_ns(ts: str) -> int:
    """RFC 3339 timestamp with up to nanosecond precision -> unix nanoseconds."""
    ts = ts.strip()
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    main, frac, tz = ts, "", "+00:00"
    # split timezone
    for sign in ("+", "-"):
        idx = ts.rfind(sign)
        if idx > 10:
            main, tz = ts[:idx], ts[idx:]
            break
    if "." in main:
        main, frac = main.split(".", 1)
    dt = datetime.fromisoformat(main + tz)
    frac_ns = int((frac + "000000000")[:9]) if frac else 0
    return int(dt.astimezone(timezone.utc).timestamp()) * 10**9 + frac_ns


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    fn = cumulative_issuance
    if args and args[0] == "--fund":
        fn, args = fund_released, args[1:]
    start, now = parse_rfc3339_ns(args[0]), parse_rfc3339_ns(args[1])
    print(fn(now - start))
