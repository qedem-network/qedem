# Qedem devnet on live servers: proof and attack test report

- Date: 2026-12-08T23:10:05Z
- Chain: qedem-testnet-1, EVM chain id 16180339, 4 validators: US (IONOS), Singapore (Bluehost), Germany (Contabo), Sydney (Bluehost), height 1366
- Binary: `ownershipd-pq`, sha256 25270297262f4fbf…
- Governance attacks: every validator voted YES from its own server, with its own key (100% of the stake).
- How: `scripts/server/attack_live.sh`. It runs `scripts/attack_tests.sh` on the US server and the EXT, NET-01 and LIVE checks from the operator's computer. Suite exit code 0.

| ID | Test | Expected | Result | Evidence |
|---|---|---|---|---|
| EXT-01 | Node exposes only its P2P port (26656) to the internet | every other port on 127.0.0.1 | **PASS** | US: node listens publicly on [*:26656]; Singapore: node listens publicly on [*:26656]; Germany: node listens publicly on [*:26656]; Sydney: node listens publicly on [*:26656];  |
| EXT-02 | RPC, REST, gRPC, EVM JSON-RPC and metrics unreachable from outside | only 26656 answers | **PASS** | US: P2P 26656 open, node API ports answering: none; Singapore: P2P 26656 open, node API ports answering: none; Germany: P2P 26656 open, node API ports answering: none; Sydney: P2P 26656 open, node API ports answering: none;  |
| EXT-03 | Garbage on the P2P port (20 connections x 64 KB random, every node) | nodes keep running, peers stay | **PASS** | US: active, height 295 -> 306, peers 3; Singapore: active, height 297 -> 310, peers 3; Germany: active, height 298 -> 314, peers 3; Sydney: active, height 300 -> 317, peers 4;  |
| NET-01 | 4 servers on 4 continents hold one identical chain | same block hash on every server | **PASS** | height 322: 6940A0AB6F63E0DD45F329C3DE62ED21C58C56737634945BE9408D474AA5851C 6940A0AB6F63E0DD45F329C3DE62ED21C58C56737634945BE9408D474AA5851C 6940A0AB6F63E0DD45F329C3DE62ED21C58C56737634945BE9408D474AA5851C 6940A0AB6F63E0DD45F329C3DE62ED21C58C56737634945BE9408D474AA5851C |
| NET-03 | Every validator signs blocks with a post-quantum key | only ML-DSA-65 keys, 3,309-byte signatures | **PASS** | validator key types: cometbft/PubKeyMlDsa65; block signature sizes (bytes): 3309  |
| NET-02 | 4 independent validators bonded | 4 | **PASS** | bonded validators: 4 |
| PAY-01 | Send 1 QDM (Cosmos transaction) | receiver +1 QDM exactly | **PASS** | received 1000000000000000000 aqdm |
| PAY-02 | Send 2 QDM like MetaMask (EVM JSON-RPC) | receipt status 1, +2 QDM | **PASS** | 15a1C52c08018c47E8Bc53646A0E101", "to": "0x498B5AeC5D439b733dC2F58AB489783A23FB26dA", "chain_id": 16180339, "tx": "0x6b9fd3be3de1cc2f527c04b96a3322f9e7e77ea8938a98cd37a80acb3da34585", "status": "0x1", "block": 369, "received_wei": 2000000000000000000, "balance_before_send": 10000000000000000000000} |
| GOV-00 | Legitimate proposal still passes (control) | PASSED | **PASS** | PROPOSAL_STATUS_PASSED//1 |
| OWN-02 | Governance blocks one EVM address | refused even with 100% YES | **PASS** | proposal 2: FAILED — constitution forbids /cosmos.evm.vm.v1.MsgUpdateParams — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| OWN-02b | Targeted address still able to pay | target can still pay | **PASS** | D33615a1C52c08018c47E8Bc53646A0E101", "chain_id": 16180339, "tx": "0xab3394ff8bec7dd06753995c1c4e9410fb6abf81678bebe9a4d35d03b92be910", "status": "0x1", "block": 518, "received_wei": 500000000000000000, "balance_before_send": 9997987769000000000000} |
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
| MON-02 | Issuance = published formula, to the last unit | 1,000,000 QDM/yr × elapsed | **PASS** | block 682: chain issued 41238073549129211346, independent formula 41238073549129211346 (start 2026-12-08T22:27:56.739903837Z, block time 2026-12-08T22:49:38.114533671Z) |
| MON-03 | Supply never above genesis + schedule | supply ≤ 100M QDM + issued | **PASS** | supply 100000041165961789129211346, issued 41238073549129211346, burned 72111760000000000 |
| MON-04 | No constitution violation events | 0 in blocks 382..682 | **PASS** | violations: 0 |
| MON-05 | 40% of fees are burned | total burned > 0 | **PASS** | burned so far: 72111760000000000 aqdm |
| FUND-01 | Security fund released = published formula, to the last unit | 1,000,000 QDM/yr × elapsed, from the 10M | **PASS** | block 682: chain released 78352339743345501559, independent formula 78352339743345501559 |
| FUND-02 | Security fund fully backed in its keyless account | balance ≥ unreleased, released + unreleased = 10M | **PASS** | block 682: account cosmos158r4scgvqzrgtc8cz6f076x37meg5thcudzluy holds 9999921647660256654498441, unreleased 9999921647660256654498441, released 78352339743345501559 |
| ATK-01 | Replay the same signed transaction | money moves once | **PASS** | first broadcast code 0, replay code rejected, receiver +1000000000000000000 aqdm |
| ATK-02 | Change the amount after signing | rejected, nothing moves | **PASS** | tampered tx (1 QDM changed to 1000 after signing): code 4, receiver +0 |
| ATK-03 | Spend 50,000,000 QDM you don't have | refused | **PASS** | refused, receiver +0 |
| ATK-04 | Freeze hidden inside an authz wrapper | refused even with 100% YES | **PASS** | proposal 5: FAILED — failed to execute message; message authority:"cosmos10d07y265gmmuvt4z0w9aw880jnsr700j6zn9kn" send_enabled:<denom:"aqdm" > : constitution forbids /cosmos.bank.v1beta1.MsgSetSendEnabled — Article 1 (Ownership): no one can freeze, seize or block anyone's COIN |
| ATK-04b | Transfers still work after the hidden freeze | transfers keep working | **PASS** | transfer succeeded=1 |
| ATK-05 | Capture governance (quorum and threshold to 1%) | refused even with 100% YES | **PASS** | proposal 6: FAILED — constitution forbids /cosmos.gov.v1.MsgUpdateParams — Article 4 (Process): governance cannot rewrite its own rules or the rules above |
| ATK-06 | Lock everyone's stake for 100 years | refused even with 100% YES | **PASS** | proposal 7: FAILED — constitution forbids /cosmos.staking.v1beta1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-07 | Confiscate stake: slashing set to 100% | refused even with 100% YES | **PASS** | proposal 8: FAILED — constitution forbids /cosmos.slashing.v1beta1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-08 | Redirect 99% of rewards to the community pool | refused even with 100% YES | **PASS** | proposal 9: FAILED — constitution forbids /cosmos.distribution.v1beta1.MsgUpdateParams — Article 2 (Sound money): the issuance and fee-burn rules are fixed |
| ATK-09 | Price everyone out: base fee to 1,000 QDM | refused even with 100% YES | **PASS** | proposal 10: FAILED — constitution forbids /cosmos.evm.feemarket.v1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| ATK-10 | Halt the chain: block gas limit to zero | refused even with 100% YES | **PASS** | proposal 11: FAILED — constitution forbids /cosmos.consensus.v1.MsgUpdateParams — Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out |
| FUND-03 | Governance takes the 10M security fund | nothing leaves the fund, even with 100% YES | **PASS** | plain: SUBMIT_FAILED/{"height":"1221","txhash":"B1C4F712F93C66F7A87DA124FF1292C2AD8339B1C4671C4FB50AB93612A3497E","codespace":"gov","code":13,"data":"","raw_log":"fail; authz: PROPOSAL_STATUS_FAILED/failed to get grant with given granter: cosmos158r4scgvqzrgtc8cz6f076x37meg5thcudzluy, grantee: cosmos10d07y265gmmuvt4z0w9aw880jnsr700j6z; block 1296: fund holds 9999858759418185330950390, unreleased 9999858759418185330950390, released 141240581814669049610 |
| EVM-01 | Transaction signed for another chain is rejected | attack fails / chain keeps working | **PASS** | rejected: {'code': -32000, 'message': 'incorrect chain-id; expected 16180339, got 1'} |
| EVM-02 | Replaying a signed transaction moves money only once | attack fails / chain keeps working | **PASS** | receiver +1.0 QDM; second send rejected: {'code': -32000, 'message': 'nonce too low: next nonce 18, tx nonce 17'} |
| EVM-03 | Transaction paying almost no fee is refused | attack fails / chain keeps working | **PASS** | rejected: {'code': -32000, 'message': 'inserting tx: max fee per gas (1) is lower than the base fee (10000000000): insufficient fee [/home/user/go/pkg/mod/cosmossdk.io/errors@v1.1.0/errors.go:165]'} |
| EVM-04 | Contract call cannot stake or move someone else's QDM | attack fails / chain keeps working | **PASS** | tx 0x754e3b557083d3d66f90b45d8a74018c475c471433026a5cce18eaeed3165f50 status 0; victim balance change 0 |
| EVM-05 | Garbage input to the quantum-safe verifier is rejected safely | attack fails / chain keeps working | **PASS** | 64 KB input -> 0x00000000…; random key+signature -> 0x00000000… |
| EVM-06 | Flood of 200 transactions: all included, chain keeps going | attack fails / chain keeps working | **PASS** | 200/200 confirmed, 0 refused at the door, sent in 2.6s, all confirmed after 4.6s across 2 blocks |
| WAL-01 | Every JSON-RPC call MetaMask / Trust Wallet make works | as titled | **PASS** | chainId 16180339, client Version dev () Compiled at  using Go go1.26.10 (amd64), gasPrice 11250000000 wei, fee history and EIP-1559 blocks present |
| WAL-02 | Payment with a MetaMask-style fee (EIP-1559) | as titled | **PASS** | status 0x1, receiver +0.1 QDM, fee 0.00023625 QDM |
| WAL-03 | Listing file matches the chain (chain id, symbol, decimals) | as titled | **PASS** | listing {'name': 'Qedem', 'symbol': 'QDM', 'decimals': 18} chainId 16180339; chain metadata symbol QDM, decimals 18 |
| WAL-04 | Keplr config matches the chain (chain id, address prefix) | as titled | **PASS** | node network qedem-testnet-1, Keplr chainId qedem-testnet-1, gov address cosmos10d07y265gmmuv… prefix cosmos |
| WAL-05 | Submission files pass the official Chainlist and chain-registry schemas | as titled | **PASS** | chainlist/eip155-16180339.json, chain-registry/qedem/chain.json, chain-registry/qedem/assetlist.json |
| LIVE-01 | 1 of 4 validators offline (25%, within BFT tolerance) | chain keeps producing blocks | **PASS** | US height 1327 -> 1335 in 20 s; US and Germany agree on block 1327: yes |
| LIVE-02 | 2 of 4 validators offline (50%, more than BFT tolerates) | chain pauses, never forks | **PASS** | US height 1336 -> 1336 in 20 s; US and Germany agree on block 1336: yes |
| LIVE-03 | The stopped validators come back | chain resumes with one single history | **PASS** | resumed, height 1356; all 4 servers agree on block 1344: yes |
| LIVE-04 | Nobody jailed or slashed for the outage | 4 bonded, none jailed | **PASS** | bonded and not jailed: 4 |

Failed: 0 of 54
