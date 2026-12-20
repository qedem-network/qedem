#!/usr/bin/env python3
"""Put the security fund into a genesis file (docs/TOKENOMICS.md, decided 7 December 2026).

    genesis_fund.py <genesis.json> <denom>
    genesis_fund.py --address          prints the monetary module address

10,000,000 QDM of the 100,000,000 genesis supply become a bank balance of the
`monetary` module account, which has no private key. Only the module's own code
can move them: 10,000,000 QDM over 10 years to stakers, 1.9M in year 1 falling
by 0.2M a year to 0.1M in year 10.

Why not `genesis add-genesis-account`: it would also create an ordinary account
at the module's address, and the chain would then refuse to treat that address
as a module account. Here only the balance is written; the chain creates the
module account itself the first time it needs it.

The script also raises the bank supply by the same amount (the bank module
checks supply == sum of balances at genesis) and sets monetary.security_fund.
It refuses to run twice on the same file. Python standard library only, so it
runs on a bare server.
"""
import hashlib
import json
import os
import sys

ONE_COIN = 10**18
FUND = 10_000_000 * ONE_COIN
MODULE = "monetary"
HRP = "cosmos"

_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _polymod(values):
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if ((top >> i) & 1) else 0
    return chk


def _bech32(hrp: str, data: bytes) -> str:
    acc, bits, five = 0, 0, []
    for b in data:
        acc = (acc << 8) | b
        bits += 8
        while bits >= 5:
            bits -= 5
            five.append((acc >> bits) & 31)
    if bits:
        five.append((acc << (5 - bits)) & 31)
    expanded = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    pm = _polymod(expanded + five + [0] * 6) ^ 1
    checksum = [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_CHARSET[d] for d in five + checksum)


def module_address(name: str = MODULE, hrp: str = HRP) -> str:
    # x/auth NewModuleAddress: first 20 bytes of sha256(module name)
    return _bech32(hrp, hashlib.sha256(name.encode()).digest()[:20])


def add_fund(genesis: dict, denom: str) -> str:
    addr = module_address()
    app = genesis["app_state"]
    bank, monetary = app["bank"], app.setdefault("monetary", {})

    for acc in app.get("auth", {}).get("accounts", []):
        if addr in (acc.get("address"), acc.get("base_account", {}).get("address")):
            raise SystemExit(f"genesis already has an ordinary account at the {MODULE} module address {addr}")
    if any(b["address"] == addr for b in bank.get("balances", [])):
        raise SystemExit(f"genesis already has a balance at the {MODULE} module address {addr} (run once only)")
    if monetary.get("security_fund") not in (None, "", "0", str(FUND)):
        raise SystemExit(f"unexpected monetary.security_fund {monetary.get('security_fund')}")

    bank.setdefault("balances", []).append({"address": addr, "coins": [{"denom": denom, "amount": str(FUND)}]})
    supply = bank.setdefault("supply", [])
    if supply:  # an empty supply is computed by the bank module from the balances
        for c in supply:
            if c["denom"] == denom:
                c["amount"] = str(int(c["amount"]) + FUND)
                break
        else:
            supply.append({"denom": denom, "amount": str(FUND)})
            supply.sort(key=lambda c: c["denom"])

    monetary["security_fund"] = str(FUND)
    monetary["security_fund_released"] = "0"
    return addr


def main(argv) -> int:
    if argv[1:] == ["--address"]:
        print(module_address())
        return 0
    if len(argv) != 3:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    path, denom = argv[1], argv[2]
    with open(path, encoding="utf-8") as f:
        genesis = json.load(f)
    addr = add_fund(genesis, denom)
    tmp = path + ".fund.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(genesis, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    print(f"security fund: {FUND // ONE_COIN:,} QDM at {addr} (the {MODULE} module account)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
