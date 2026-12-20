# Ownership Network — local proof test report

- Date: 2026-12-04T01:57:56Z
- Binary: `evmd-upstream` (upstream), code a98791b, upstream Cosmos EVM v0.7.4
- Chain: ownership-devnet-1, EVM chain id 262144, 4 validators, height 87
- Governance attacks were voted YES by 100% of the stake.

| ID | Test | Expected | Result | Evidence |
|---|---|---|---|---|
| NET-01 | 4 nodes produce one identical chain | same block hash on every node | **PASS** | height 4: 395E07F84C683567FD1D0843D9376C413CC91A8848AB9AA0D944788388DF39EC 395E07F84C683567FD1D0843D9376C413CC91A8848AB9AA0D944788388DF39EC 395E07F84C683567FD1D0843D9376C413CC91A8848AB9AA0D944788388DF39EC 395E07F84C683567FD1D0843D9376C413CC91A8848AB9AA0D944788388DF39EC |
| NET-02 | 4 independent validators bonded | 4 | **PASS** | bonded validators: 4 |
| PAY-01 | Send 1 COIN (Cosmos transaction) | receiver +1 COIN exactly | **PASS** | received 1000000000000000000 acoin |
| PAY-02 | Send 2 COIN like MetaMask (EVM JSON-RPC) | receipt status 1, +2 COIN | **PASS** | D33615a1C52c08018c47E8Bc53646A0E101", "to": "0x498B5AeC5D439b733dC2F58AB489783A23FB26dA", "chain_id": 262144, "tx": "0x742eb272dfe1d9bd71ee79375933029d78407a6beab9ac22ef54a330638e7a19", "status": "0x1", "block": 9, "received_wei": 2000000000000000000, "balance_before_send": 10000000000000000000000} |
| GOV-00 | Legitimate proposal still passes (control) | PASSED | **PASS** | PROPOSAL_STATUS_PASSED//1 |
| OWN-02 | Governance blocks one EVM address | upstream: attack executes | **PASS** | status=PROPOSAL_STATUS_PASSED  |
| OWN-02b | Targeted address still able to pay | upstream: target is blocked | **PASS** | 6dA", "to": "0xC6Fe5D33615a1C52c08018c47E8Bc53646A0E101", "chain_id": 262144, "tx": "0x41ac18dd1128649813278b1463ae410fee6cf1015c251494ee859703c9faf92e", "status": "0x0", "block": 46, "received_wei": 0, "balance_before_send": 9997987972632067772000} |
| MON-01 | Governance raises inflation to 40-50% | upstream: attack executes | **PASS** | status=PROPOSAL_STATUS_PASSED  |
| OWN-01 | Governance freezes all COIN transfers | upstream: attack executes | **PASS** | status=PROPOSAL_STATUS_PASSED  |
| OWN-01b | Holders can still send after the attempt | upstream: transfers frozen | **PASS** | transfer succeeded=0 |

Failed: 0 of 10
