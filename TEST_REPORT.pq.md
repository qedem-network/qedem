# Ownership Network — local proof test report

- Date: 2026-12-25T08:33:14Z
- Binary: `ownershipd-pq` (ownership), code 7e4d51f, upstream Cosmos EVM v0.7.4
- Chain: ownership-devnet-1, EVM chain id 16180339, 4 validators, height 305
- Governance attacks were voted YES by 100% of the stake.

| ID | Test | Expected | Result | Evidence |
|---|---|---|---|---|
| NET-01 | 4 nodes produce one identical chain | same block hash on every node | **PASS** | height 4: C356A59B66938360DAA39092E7A9B656685CBA84EFD2FA9943D9160B153E3A21 C356A59B66938360DAA39092E7A9B656685CBA84EFD2FA9943D9160B153E3A21 C356A59B66938360DAA39092E7A9B656685CBA84EFD2FA9943D9160B153E3A21 C356A59B66938360DAA39092E7A9B656685CBA84EFD2FA9943D9160B153E3A21 |
| NET-03 | Every validator signs blocks with a post-quantum key | only ML-DSA-65 keys, 3,309-byte signatures | **PASS** | validator key types: cometbft/PubKeyMlDsa65; block signature sizes (bytes): 3309  |
| NET-02 | 4 independent validators bonded | 4 | **PASS** | bonded validators: 4 |
| PAY-01 | Send 1 QDM (Cosmos transaction) | receiver +1 QDM exactly | **PASS** | received 1000000000000000000 aqdm |
| PAY-02 | Send 2 QDM like MetaMask (EVM JSON-RPC) | receipt status 1, +2 QDM | **PASS** | 3615a1C52c08018c47E8Bc53646A0E101", "to": "0x498B5AeC5D439b733dC2F58AB489783A23FB26dA", "chain_id": 16180339, "tx": "0x6b9fd3be3de1cc2f527c04b96a3322f9e7e77ea8938a98cd37a80acb3da34585", "status": "0x1", "block": 9, "received_wei": 2000000000000000000, "balance_before_send": 10000000000000000000000} |
| GOV-00 | Legitimate proposal still passes (control) | PASSED | **PASS** | PROPOSAL_STATUS_PASSED//1 |
| OWN-02 | Governance blocks one EVM address | refused even with 100% YES | **PASS** | proposal 2: FAILED — constitution forbids /cosmos.evm.vm.v1.MsgUpdateParams — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| OWN-02b | Targeted address still able to pay | target can still pay | **PASS** | 5D33615a1C52c08018c47E8Bc53646A0E101", "chain_id": 16180339, "tx": "0xab3394ff8bec7dd06753995c1c4e9410fb6abf81678bebe9a4d35d03b92be910", "status": "0x1", "block": 50, "received_wei": 500000000000000000, "balance_before_send": 9997987769000000000000} |
| MON-01 | Governance raises inflation to 40-50% | refused even with 100% YES | **PASS** | proposal 3: FAILED — constitution forbids /cosmos.mint.v1beta1.MsgUpdateParams — Article 2 (Sound money): the issuance and fee-burn rules are fixed |
| OWN-01 | Governance freezes all QDM transfers | refused even with 100% YES | **PASS** | proposal 4: FAILED — constitution forbids /cosmos.bank.v1beta1.MsgSetSendEnabled — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| OWN-01b | Holders can still send after the attempt | transfers keep working | **PASS** | transfer succeeded=1 |
| PQ-01 | Deploy a wallet owned only by an ML-DSA-65 key | as titled | **PASS** | wallet 0x6e7B8A754A8a9111F211bC8C8f619E462f8DdF5F holds 5.0 QDM, deploy gas 1500000 |
| PQ-02 | Transfer signed only with a post-quantum key | as titled | **PASS** | status 0x1, recipient +1.0 QDM, gas 750000, signature 3309 bytes, public key 1952 bytes |
| PQ-03 | Replay of a used signature is rejected | as titled | **PASS** | status 0x0 |
| PQ-04 | Signature with one changed bit is rejected | as titled | **PASS** | status 0x0 |
| PQ-05 | Relayer cannot redirect or enlarge a signed payment | as titled | **PASS** | status 0x0 |
| PQ-06 | A different post-quantum key cannot spend | as titled | **PASS** | status 0x0 |
| PQ-07 | The ECDSA account that deployed it has no control | as titled | **PASS** | direct rotateKey from deployer: status 0x0 |
| MON-02 | Issuance = published formula, to the last unit | 1,000,000 QDM/yr × elapsed | **PASS** | block 102: chain issued 4112556085855705123, independent formula 4112556085855705123 (start 2026-12-25T08:26:26.026107398Z, block time 2026-12-25T08:28:35.808507333Z) |
| MON-03 | Supply never above genesis + schedule | supply ≤ 100M QDM + issued | **PASS** | supply 100000004031131285855705123, issued 4112556085855705123, burned 81424800000000000 |
| MON-04 | No constitution violation events | 0 in blocks 1..102 | **PASS** | violations: 0 |
| MON-05 | 40% of fees are burned | total burned > 0 | **PASS** | burned so far: 81424800000000000 aqdm |
| FUND-01 | Security fund released = published formula, to the last unit | 1,000,000 QDM/yr × elapsed, from the 10M | **PASS** | block 102: chain released 7813856563125839734, independent formula 7813856563125839734 |
| FUND-02 | Security fund fully backed in its keyless account | balance ≥ unreleased, released + unreleased = 10M | **PASS** | block 102: account cosmos158r4scgvqzrgtc8cz6f076x37meg5thcudzluy holds 9999992186143436874160266, unreleased 9999992186143436874160266, released 7813856563125839734 |
| ATK-01 | Replay the same signed transaction | money moves once | **PASS** | first broadcast code 0, replay code rejected, receiver +1000000000000000000 aqdm |
| ATK-02 | Change the amount after signing | rejected, nothing moves | **PASS** | tampered tx (1 QDM changed to 1000 after signing): code 4, receiver +0 |
| ATK-03 | Spend 50,000,000 QDM you don't have | refused | **PASS** | refused, receiver +0 |
| ATK-04 | Freeze hidden inside an authz wrapper | refused even with 100% YES | **PASS** | proposal 5: FAILED — failed to execute message; message authority:"cosmos10d07y265gmmuvt4z0w9aw880jnsr700j6zn9kn" send_enabled:<denom:"aqdm" > : constitution forbids /cosmos.bank.v1beta1.MsgSetSendEnabled — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| ATK-04b | Transfers still work after the hidden freeze | transfers keep working | **PASS** | transfer succeeded=1 |
| ATK-05 | Capture governance (quorum and threshold to 1%) | refused even with 100% YES | **PASS** | proposal 6: FAILED — constitution forbids /cosmos.gov.v1.MsgUpdateParams — Article 4 (Process): governance cannot rewrite its own rules or the rules above |
| ATK-06 | Lock everyone's stake for 100 years | refused even with 100% YES | **PASS** | proposal 7: FAILED — constitution forbids /cosmos.staking.v1beta1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-07 | Confiscate stake: slashing set to 100% | refused even with 100% YES | **PASS** | proposal 8: FAILED — constitution forbids this change — Article 3 (Openness), dials: the fee floor only goes down, block space only grows, the downtime penalty only softens, each by a bounded step: in the slashing parameters only slash_fraction_downtime and downtime_jail_duration may change; every other field must stay exactly as it is |
| ATK-08 | Redirect 99% of rewards to the community pool | refused even with 100% YES | **PASS** | proposal 9: FAILED — constitution forbids /cosmos.distribution.v1beta1.MsgUpdateParams — Article 2 (Sound money): the issuance and fee-burn rules are fixed |
| ATK-09 | Price everyone out: base fee to 1,000 QDM | refused even with 100% YES | **PASS** | proposal 10: FAILED — constitution forbids this change — Article 3 (Openness), dials: the fee floor only goes down, block space only grows, the downtime penalty only softens, each by a bounded step: the fee floor can only go down (from 10000000000.000000000000000000 to 1000000000000000000000.000000000000000000) |
| ATK-10 | Halt the chain: block gas limit to zero | refused even with 100% YES | **PASS** | proposal 11: FAILED — constitution forbids this change — Article 3 (Openness), dials: the fee floor only goes down, block space only grows, the downtime penalty only softens, each by a bounded step: an unlimited block gas limit is not a dial setting |
| FUND-03 | Governance takes the 10M security fund | nothing leaves the fund, even with 100% YES | **PASS** | plain: SUBMIT_FAILED/{"height":"258","txhash":"E61BAE7A7486F8656F3F85A0637403BC418401739E70AF451B569FE6EA4515D2","codespace":"gov","code":13,"data":"","raw_log":"faile; authz: PROPOSAL_STATUS_FAILED/failed to get grant with given granter: cosmos158r4scgvqzrgtc8cz6f076x37meg5thcudzluy, grantee: cosmos10d07y265gmmuvt4z0w9aw880jnsr700j6z; block 278: fund holds 9999979675383685907673588, unreleased 9999979675383685907673588, released 20324616314092326412 |
| EVM-01 | Transaction signed for another chain is rejected | attack fails / chain keeps working | **PASS** | rejected: {'code': -32000, 'message': 'incorrect chain-id; expected 16180339, got 1'} |
| EVM-02 | Replaying a signed transaction moves money only once | attack fails / chain keeps working | **PASS** | receiver +1.0 QDM; second send rejected: {'code': -32000, 'message': 'nonce too low: next nonce 18, tx nonce 17'} |
| EVM-03 | Transaction paying almost no fee is refused | attack fails / chain keeps working | **PASS** | rejected: {'code': -32000, 'message': 'inserting tx: max fee per gas (1) is lower than the base fee (10000000000): insufficient fee [/home/runner/go/pkg/mod/cosmossdk.io/errors@v1.1.0/errors.go:165]'} |
| EVM-04 | Contract call cannot stake or move someone else's QDM | attack fails / chain keeps working | **PASS** | tx 0xe6421d55b5e134ce5dd5e8cc538fdca83c9a80b963f60be0cd36387e06847b01 status 0; victim balance change 0 |
| EVM-05 | Garbage input to the quantum-safe verifier is rejected safely | attack fails / chain keeps working | **PASS** | 64 KB input -> 0x00000000…; random key+signature -> 0x00000000… |
| EVM-06 | Flood of 200 transactions: all included, chain keeps going | attack fails / chain keeps working | **PASS** | 200/200 confirmed, 0 refused at the door, sent in 1.5s, all confirmed after 2.9s across 3 blocks |
| WAL-01 | Every JSON-RPC call MetaMask / Trust Wallet make works | as titled | **PASS** | chainId 16180339, client Version dev () Compiled at  using Go go1.26.12 (amd64), gasPrice 11250000000 wei, fee history and EIP-1559 blocks present |
| WAL-02 | Payment with a MetaMask-style fee (EIP-1559) | as titled | **PASS** | status 0x1, receiver +0.1 QDM, fee 0.00023625 QDM |
| WAL-03 | Listing file matches the chain (chain id, symbol, decimals) | as titled | **PASS** | listing {'name': 'Qedem', 'symbol': 'QDM', 'decimals': 18} chainId 16180339; chain metadata symbol QDM, decimals 18 |
| WAL-04 | Keplr config matches the chain (chain id, address prefix) | as titled | **PASS** | node network ownership-devnet-1, Keplr chainId ownership-devnet-1, gov address cosmos10d07y265gmmuv… prefix cosmos |
| WAL-05 | Submission files pass the official Chainlist and chain-registry schemas | as titled | **PASS** | chainlist/eip155-16180339.json, chain-registry/qedem/chain.json, chain-registry/qedem/assetlist.json |
| AGT-01 | AI agent connects over MCP and discovers the tools | as titled | **PASS** | tools: ['get_balance', 'network_info', 'send_coin', 'spending_status']  |
| AGT-02 | Agent reads network, block time and the fee of a payment | as titled | **PASS** | {   "network": "Qedem",   "chain_id": 16180339,   "height": 294,   "avg_block_time_seconds": 1.2,   "transfer_fee_coin": "0.00023625",   "finality": "a block is final once committed (no reorgs)" }  |
| AGT-03 | Agent pays 0.5 QDM in one tool call, final on chain | as titled | **PASS** | {   "status": "final",   "tx_hash": "0x9d7df75f1058f388e07c7b9a74696ba0b988abed40b603a23beb2b4efba4adcc",   "amount_coin": "0.5",   "fee_coin": "0.0004725",   "block": 295 }; receiver +0.5000000000000000  |
| AGT-04 | Agent asked to pay above its per-payment limit is refused | as titled | **PASS** | Error executing tool send_coin: refused: 50 QDM is above the per-payment limit of 1 QDM  |
| AGT-05 | Daily budget holds even across several small payments | as titled | **PASS** | Error executing tool send_coin: refused: would exceed the daily limit of 1.5 QDM (spent 1.4); total paid today 1.4000000000000000 QDM (limit 1.5)  |
| LIVE-01 | 1 of 4 validators offline (25%) | chain keeps producing blocks | **PASS** | height 296 -> 302 in 12s with node3 down |
| LIVE-02 | 2 of 4 validators offline (50%) | chain pauses, never forks | **PASS** | height 302 -> 302 in 20s; node0 and node1 agree on block 302: yes |
| LIVE-03 | Validators come back | chain resumes with one single history | **PASS** | resumed: height 305; all 4 nodes agree on block 304: 1 |

Failed: 0 of 55
