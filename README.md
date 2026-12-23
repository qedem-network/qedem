# Qedem

Qedem (coin: **QDM**) is an EVM blockchain whose validators sign every block with
**ML-DSA-65**, the post-quantum signature scheme standardised by NIST in FIPS 204.
It runs Solidity contracts and works with MetaMask and the usual Ethereum tools.

Credit where it is due: the node is [Cosmos EVM](https://github.com/cosmos/evm), and the ML-DSA-65
validator keys come from its upcoming Cosmos SDK v0.55 / CometBFT v0.40 line, which is not released
yet. We build from a pinned commit of that line (see `scripts/build.sh`). What this repository adds:
the money schedule, the constitution, an ML-DSA-65 verification precompile, the contracts and the tests.

A rule set built into the chain, the *constitution*, refuses any message that could freeze or
seize coins, or change the issuance, the fee burn or the validator rules, even if a
governance vote passes with 100% support.

> **Status: testnet.** The public testnet opens on 1 January 2027. Testnet QDM has no value.
> The code has not had an external audit yet. Do not use it to hold anything of value.

## The testnet

| | |
|---|---|
| Chain ID (Cosmos) | `qedem-testnet-1` |
| Chain ID (EVM) | `16180339` |
| JSON-RPC | https://rpc.qedem.net |
| Explorer | https://explorer.qedem.net |
| Faucet | https://faucet.qedem.net (10 test QDM per address per day) |
| Block time | about 5 seconds, final after one block |
| Validators | 4, on four continents, signing with ML-DSA-65 |

Website: https://qedem.org

## The rules, in code

| Rule | Where |
|---|---|
| Issuance: 1,000,000 QDM a year for 100 years, from 100,000,000 at genesis | `protocol/monetary` |
| 40% of every fee is burned | `protocol/monetary`, `chain/overlay` |
| The constitution: deny-by-default for parameter changes | `protocol/constitution` |
| Post-quantum block signatures (ML-DSA-65) | upstream CometBFT v0.40 line; `chain/patches/pq` wires our modules into it |
| ML-DSA-65 signature check for contracts, precompile at `0x0900` (flat 20,000 gas) | `chain/overlay/ownership/precompiles/mldsa` |

**Not post-quantum yet:** ordinary accounts are secp256k1 (ECDSA), so existing wallets work.
`contracts/QuantumSafeWallet.sol` is an opt-in wallet that moves funds only on a valid ML-DSA-65
signature, checked by the precompile.

`protocol/` uses the Go standard library only, so the money schedule and the constitution do
not depend on any third-party code. `go test ./...` inside `protocol/` checks them.

## What the testnet runs

The tag **`testnet-2`** is the code of the live testnet from the upgrade `qedem-2`, planned for 27 December 2026,
about 08:00 UTC. It is built on Cosmos EVM v0.8.0. Until that block the testnet runs the tag `testnet-1`.

With `testnet-2`, a passed vote may move three *dials*, only in one direction, by a bounded step and inside
fixed limits: the fee floor (down), the block gas limit (up, at most 100M) and the downtime penalty (milder).
See `protocol/constitution/dials.go`. Every other change of the fee market, block or slashing parameters is refused.

Validators: use the release binary or build the tag.

## Build and run a local network

Linux or macOS (on Windows: WSL2 with Ubuntu). You need git, Go 1.25 or newer, make, gcc,
jq, curl and Python 3.

```sh
# Build: downloads Cosmos EVM at a pinned release, checks the commit, adds our code,
# runs the unit tests inside the real build and writes bin/ownershipd
./scripts/build.sh

# Post-quantum track (Cosmos SDK v0.55 / CometBFT v0.40): writes bin/ownershipd-pq
TRACK=pq ./scripts/build.sh

# Four validators on one machine
./scripts/localnet.sh start
./scripts/attack_tests.sh      # transfers and real takeover attempts through governance votes
./scripts/localnet.sh stop
```

`./scripts/build.sh --baseline` also builds unmodified Cosmos EVM (`bin/evmd-upstream`), so you
can run the same attacks against it and see the difference.

The binary is still called `ownershipd`: Ownership Network was the project's working name.

## Run a validator

See [docs/VALIDATOR_GUIDE.md](docs/VALIDATOR_GUIDE.md). The genesis file and the peer list for
the testnet are published with each release.

## Repository layout

```
protocol/        money schedule and constitution, pure Go (go test ./...)
chain/overlay/   modules added to the node: x/monetary, x/guard, the ML-DSA precompile
chain/patches/   the only changes to Cosmos EVM code, one folder per track
contracts/       PaymentRouter(V2, with merchant cashback), QedemTokenFactory, QedemToken, QuantumSafeWallet
tools/pay/       payment checkers for shops (Node.js and Python)
tools/mcp/       MCP server so AI agents can pay, with spending limits in code
wallets/         listings for Chainlist, Keplr and Trust Wallet
scripts/         build, local network, attack tests, server scripts
tests/           cross-checks and live tests (offline payments, payment router, tokens)
sim/             security-budget and traffic models
docs/            validator guide, test reports
```

## Reports

The technical claims on the website come from tests in this repository. The results are in
`docs/reports/`: attack tests against the live testnet, the 50-validator scale test,
post-quantum resource use and traffic models.

## Security

Please report vulnerabilities privately to **security@qedem.org**, not in a public issue.

## License

Apache License 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). The Solidity contracts are MIT,
as their SPDX headers say.
