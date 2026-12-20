#!/usr/bin/env python3
"""Cross-check: the Python schedule used by the attack tests must agree with
the Go protocol code on every vector. Run: python3 tests/test_schedule_crosscheck.py
(generates vectors with `go run ./cmd/vectors` inside protocol/)."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts", "lib"))
import schedule  # noqa: E402


def main() -> int:
    out = subprocess.run(
        ["go", "run", "./cmd/vectors"], cwd=os.path.join(ROOT, "protocol"),
        check=True, capture_output=True, text=True,
        env={**os.environ, "GOTOOLCHAIN": os.environ.get("GOTOOLCHAIN", "local")},
    ).stdout
    vectors = json.loads(out)
    bad = [v for v in vectors if schedule.cumulative_issuance(v["elapsed_ns"]) != int(v["cumulative"])
           or schedule.fund_released(v["elapsed_ns"]) != int(v["fund"])]
    for v in bad[:5]:
        print("MISMATCH", v, schedule.cumulative_issuance(v["elapsed_ns"]), schedule.fund_released(v["elapsed_ns"]))
    assert schedule.cumulative_issuance(schedule.YEAR_NS) == 1_000_000 * 10**18
    assert schedule.fund_released(schedule.YEAR_NS) == 1_900_000 * 10**18
    assert schedule.fund_released(5 * schedule.YEAR_NS) == 7_500_000 * 10**18
    assert schedule.fund_released(10 * schedule.YEAR_NS) == schedule.fund_released(50 * schedule.YEAR_NS) == 10_000_000 * 10**18
    assert schedule.parse_rfc3339_ns("2027-01-01T00:00:01.5Z") - schedule.parse_rfc3339_ns("2027-01-01T00:00:00Z") == 1_500_000_000
    assert schedule.parse_rfc3339_ns("2027-01-01T02:00:00+02:00") == schedule.parse_rfc3339_ns("2027-01-01T00:00:00Z")
    print(f"{len(vectors) - len(bad)}/{len(vectors)} vectors match the Go implementation")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
