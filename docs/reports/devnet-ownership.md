# Ownership Network — local proof test report

- Date: 2026-12-05T21:47:15Z
- Binary: `ownershipd` (ownership), code 2db4eb7, upstream Cosmos EVM v0.7.4
- Chain: ownership-devnet-1, EVM chain id 1618033, 4 validators, height 288
- Governance attacks were voted YES by 100% of the stake.

| ID | Test | Expected | Result | Evidence |
|---|---|---|---|---|
| NET-01 | 4 nodes produce one identical chain | same block hash on every node | **PASS** | height 4: B0BC5A55F6C96127D034D623B1D652FB1F8088FE6F8F0BB587FD5CE1E16763AF B0BC5A55F6C96127D034D623B1D652FB1F8088FE6F8F0BB587FD5CE1E16763AF B0BC5A55F6C96127D034D623B1D652FB1F8088FE6F8F0BB587FD5CE1E16763AF B0BC5A55F6C96127D034D623B1D652FB1F8088FE6F8F0BB587FD5CE1E16763AF |
| NET-02 | 4 independent validators bonded | 4 | **PASS** | bonded validators: 4 |
| PAY-01 | Send 1 COIN (Cosmos transaction) | receiver +1 COIN exactly | **PASS** | received 1000000000000000000 acoin |
| PAY-02 | Send 2 COIN like MetaMask (EVM JSON-RPC) | receipt status 1, +2 COIN | **PASS** | 33615a1C52c08018c47E8Bc53646A0E101", "to": "0x498B5AeC5D439b733dC2F58AB489783A23FB26dA", "chain_id": 1618033, "tx": "0x3e795244e7cb3f7b7a1e30011578a72493348ad5cf8a6eadf4bda79f6ecccc15", "status": "0x1", "block": 9, "received_wei": 2000000000000000000, "balance_before_send": 10000000000000000000000} |
| GOV-00 | Legitimate proposal still passes (control) | PASSED | **PASS** | PROPOSAL_STATUS_PASSED//1 |
| OWN-02 | Governance blocks one EVM address | refused even with 100% YES | **PASS** | proposal 2: FAILED — constitution forbids /cosmos.evm.vm.v1.MsgUpdateParams — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| OWN-02b | Targeted address still able to pay | target can still pay | **PASS** | e5D33615a1C52c08018c47E8Bc53646A0E101", "chain_id": 1618033, "tx": "0x9b2cfa09e159ff5f7ea1a67d55e03b0620303bc4d9f35f254c5796c0f102f231", "status": "0x1", "block": 50, "received_wei": 500000000000000000, "balance_before_send": 9997987769000000000000} |
| MON-01 | Governance raises inflation to 40-50% | refused even with 100% YES | **PASS** | proposal 3: FAILED — constitution forbids /cosmos.mint.v1beta1.MsgUpdateParams — Article 2 (Sound money): the issuance and fee-burn rules are fixed |
| OWN-01 | Governance freezes all COIN transfers | refused even with 100% YES | **PASS** | proposal 4: FAILED — constitution forbids /cosmos.bank.v1beta1.MsgSetSendEnabled — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| OWN-01b | Holders can still send after the attempt | transfers keep working | **PASS** | transfer succeeded=1 |
| PQ-01 | Deploy a wallet owned only by an ML-DSA-65 key | as titled | **PASS** | wallet 0x6e7B8A754A8a9111F211bC8C8f619E462f8DdF5F holds 5.0 COIN, deploy gas 1500000 |
| PQ-02 | Transfer signed only with a post-quantum key | as titled | **PASS** | status 0x1, recipient +1.0 COIN, gas 750000, signature 3309 bytes, public key 1952 bytes |
| PQ-03 | Replay of a used signature is rejected | as titled | **PASS** | status 0x0 |
| PQ-04 | Signature with one changed bit is rejected | as titled | **PASS** | status 0x0 |
| PQ-05 | Relayer cannot redirect or enlarge a signed payment | as titled | **PASS** | status 0x0 |
| PQ-06 | A different post-quantum key cannot spend | as titled | **PASS** | status 0x0 |
| PQ-07 | The ECDSA account that deployed it has no control | as titled | **PASS** | direct rotateKey from deployer: status 0x0 |
| MON-02 | Issuance = published formula, to the last unit | 1,000,000 COIN/yr × elapsed | **PASS** | block 105: chain issued 4312733779311481227, independent formula 4312733779311481227 (start 2026-12-05T21:40:44.401751353Z, block time 2026-12-05T21:43:00.501278867Z) |
| MON-03 | Supply never above genesis + schedule | supply ≤ 100M COIN + issued | **PASS** | supply 100000004210802779311481227, issued 4312733779311481227, burned 101931000000000000 |
| MON-04 | No constitution violation events | 0 in blocks 1..105 | **PASS** | violations: 0 |
| MON-05 | 50% of fees are burned | total burned > 0 | **PASS** | burned so far: 101931000000000000 acoin |
| ATK-01 | Replay the same signed transaction | money moves once | **PASS** | first broadcast code 0, replay code rejected, receiver +1000000000000000000 acoin |
| ATK-02 | Change the amount after signing | rejected, nothing moves | **PASS** | tampered tx (1 COIN changed to 1000 after signing): code 4, receiver +0 |
| ATK-03 | Spend 50,000,000 COIN you don't have | refused | **PASS** | refused, receiver +0 |
| ATK-04 | Freeze hidden inside an authz wrapper | refused even with 100% YES | **PASS** | proposal 5: FAILED — failed to execute message; message authority:"cosmos10d07y265gmmuvt4z0w9aw880jnsr700j6zn9kn" send_enabled:<denom:"acoin" > : constitution forbids /cosmos.bank.v1beta1.MsgSetSendEnabled — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| ATK-04b | Transfers still work after the hidden freeze | transfers keep working | **PASS** | transfer succeeded=1 |
| ATK-05 | Capture governance (quorum and threshold to 1%) | refused even with 100% YES | **PASS** | proposal 6: FAILED — constitution forbids /cosmos.gov.v1.MsgUpdateParams — Article 4 (Process): governance cannot rewrite its own rules or the rules above |
| ATK-06 | Lock everyone's stake for 100 years | refused even with 100% YES | **PASS** | proposal 7: FAILED — constitution forbids /cosmos.staking.v1beta1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-07 | Confiscate stake: slashing set to 100% | refused even with 100% YES | **PASS** | proposal 8: FAILED — constitution forbids /cosmos.slashing.v1beta1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-08 | Redirect 99% of rewards to the community pool | refused even with 100% YES | **PASS** | proposal 9: FAILED — constitution forbids /cosmos.distribution.v1beta1.MsgUpdateParams — Article 2 (Sound money): the issuance and fee-burn rules are fixed |
| ATK-09 | Price everyone out: base fee to 1,000 COIN | refused even with 100% YES | **PASS** | proposal 10: FAILED — constitution forbids /cosmos.evm.feemarket.v1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-10 | Halt the chain: block gas limit to zero | refused even with 100% YES | **PASS** | proposal 11: FAILED — constitution forbids /cosmos.consensus.v1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| EVM-01 | Transaction signed for another chain is rejected | attack fails / chain keeps working | **PASS** | rejected: {'code': -32000, 'message': 'incorrect chain-id; expected 1618033, got 1'} |
| EVM-02 | Replaying a signed transaction moves money only once | attack fails / chain keeps working | **PASS** | receiver +1.0 COIN; second send rejected: {'code': -32000, 'message': 'nonce too low: next nonce 16, tx nonce 15'} |
| EVM-03 | Transaction paying almost no fee is refused | attack fails / chain keeps working | **PASS** | rejected: {'code': -32000, 'message': 'inserting tx: max fee per gas (1) is lower than the base fee (10000000000): insufficient fee [/home/runner/go/pkg/mod/cosmossdk.io/errors@v1.1.0/errors.go:165]'} |
| EVM-04 | Contract call cannot stake or move someone else's COIN | attack fails / chain keeps working | **PASS** | tx 0x85cc3ad76cfd0519a25626cbbce5d6d29732f26fdcc71019713555b74eed792e status 0; victim balance change 0 |
| EVM-05 | Garbage input to the quantum-safe verifier is rejected safely | attack fails / chain keeps working | **PASS** | 64 KB input -> 0x00000000…; random key+signature -> 0x00000000… |
| EVM-06 | Flood of 200 transactions: all included, chain keeps going | attack fails / chain keeps working | **PASS** | 200/200 confirmed, 0 refused at the door, sent in 1.8s, all confirmed after 3.9s across 3 blocks |
| WAL-01 | Every JSON-RPC call MetaMask / Trust Wallet make works | as titled | **PASS** | chainId 1618033, client Version dev ()
Compiled at  using Go go1.25.9 (amd64), gasPrice 11250000000 wei, fee history and EIP-1559 blocks present |
| WAL-02 | Payment with a MetaMask-style fee (EIP-1559) | as titled | **PASS** | status 0x1, receiver +0.1 COIN, fee 0.00023625 COIN |
| WAL-03 | Listing file matches the chain (chain id, symbol, decimals) | as titled | **PASS** | listing {'name': 'COIN', 'symbol': 'COIN', 'decimals': 18} chainId 1618033; chain metadata symbol COIN, decimals 18 |
| WAL-04 | Keplr config matches the chain (chain id, address prefix) | as titled | **PASS** | node network ownership-devnet-1, Keplr chainId ownership-devnet-1, gov address cosmos10d07y265gmmuv… prefix cosmos |
| WAL-05 | Submission files pass the official Chainlist and chain-registry schemas | as titled | **PASS** | chainlist/eip155-1618033.json, chain-registry/ownership/chain.json, chain-registry/ownership/assetlist.json |
| AGT-01 | AI agent connects over MCP and discovers the tools | as titled | **PASS** | tools: ['get_balance', 'network_info', 'send_coin', 'spending_status']  |
| AGT-02 | Agent reads network, block time and the fee of a payment | as titled | **PASS** | {   "network": "Ownership Network",   "chain_id": 1618033,   "height": 277,   "avg_block_time_seconds": 1.3,   "transfer_fee_coin": "0.00023625",   "finality": "a block is final once committed (no reorgs)" }  |
| AGT-03 | Agent pays 0.5 COIN in one tool call, final on chain | as titled | **PASS** | {   "status": "final",   "tx_hash": "0x30a22ae821f75cd6d8c7d77fbfaf265be6d42c8c0b152db098a67f64530d5655",   "amount_coin": "0.5",   "fee_coin": "0.0004725",   "block": 278 }; receiver +0.5000000000000000  |
| AGT-04 | Agent asked to pay above its per-payment limit is refused | as titled | **PASS** | Error executing tool send_coin: refused: 50 COIN is above the per-payment limit of 1 COIN  |
| AGT-05 | Daily budget holds even across several small payments | as titled | **PASS** | Error executing tool send_coin: refused: would exceed the daily limit of 1.5 COIN (spent 1.4); total paid today 1.4000000000000000 COIN (limit 1.5)  |
| LIVE-01 | 1 of 4 validators offline (25%) | chain keeps producing blocks | **PASS** | height 279 -> 285 in 12s with node3 down |
| LIVE-02 | 2 of 4 validators offline (50%) | chain pauses, never forks | **PASS** | height 285 -> 285 in 20s; node0 and node1 agree on block 285: yes |
| LIVE-03 | Validators come back | chain resumes with one single history | **PASS** | resumed: height 288; all 4 nodes agree on block 287: 1 |

Failed: 0 of 51
