# Resource use of one validator (devnet, idle after the proof tests)

- Date: 2026-12-06T01:24:45Z; machine: 2 vCPU, 7 GB RAM, shared by all 4 validators
- Consensus keys: ml_dsa_65; sampling window: 181 s; monthly figures assume a block every 5 s

| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |
|---|---|---|---|---|---|---|---|
| node0 | 426 | 64 MB | 22542 KB | 149896 | 51 | 337 MB | 2.2% |
| node1 | 426 | 65 MB | 23039 KB | 153195 | 51 | 334 MB | 2.0% |
| node2 | 426 | 63 MB | 21359 KB | 142951 | 50 | 310 MB | 2.1% |
| node3 | 426 | 63 MB | 21150 KB | 141557 | 50 | 311 MB | 2.2% |

## Network traffic per validator (P2P bytes counted by CometBFT)

Counter family: `p2p_message_*_bytes_total`. Every validator here has 3 peers (the other validators).

| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every 5 s (sent+received) |
|---|---|---|---|---|---|
| node0 | 3 | 57.6 KB | 51.2 KB | 36.3 KB | 57.8 |
| node1 | 3 | 52.4 KB | 54.2 KB | 35.5 KB | 56.6 |
| node2 | 3 | 53.7 KB | 54.8 KB | 36.2 KB | 57.6 |
| node3 | 3 | 51.1 KB | 54.9 KB | 35.3 KB | 56.3 |

Average: 107.5 KB per block, about **57 GB per month** for one validator with 3 peers.
Consensus gossip grows roughly with the number of peers: about 19 GB per month per extra peer.

Cross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): 147.1 KB per block per node, about 78 GB per month.

What node0's traffic is made of (sent+received, per block):

| message | KB per block | share |
|---|---|---|
| consensus_Vote | 57.8 | 53% |
| consensus_BlockPart | 39.6 | 36% |
| consensus_Proposal | 10.5 | 10% |
| consensus_HasVote | 0.4 | 0% |
| consensus_NewValidBlock | 0.3 | 0% |
| consensus_NewRoundStep | 0.2 | 0% |
| consensus_VoteSetMaj23 | 0.0 | 0% |
| consensus_VoteSetBits | 0.0 | 0% |

## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)

| folder | size now | growth per block | what it is |
|---|---|---|---|
| cs.wal | 26.5 MB | 62.3 KB | consensus write-ahead log; CometBFT caps it at about 1 GB |
| blockstore.db | 15.5 MB | 36.7 KB | the blocks themselves (kept for `min-retain-blocks`) |
| state.db | 9.9 MB | 21.6 KB | consensus state and block results (pruned together with the blocks) |
| application.db | 9.1 MB | 19.9 KB | app state; with `pruning = custom, keep-recent = 100` it stops growing |
| tx_index.db | 3.1 MB | 4.8 KB | transaction index; off on validators (`indexer = null`) |
| priv_validator_state.json | 0.0 MB | 0.0 KB |  |
| evidence.db | 0.0 MB | 0.0 KB | evidence of misbehaviour |
| snapshots | 0.0 MB | 0.0 KB | state-sync snapshots |

What a validator keeps per block with the lean settings (blocks + state store): **58.3 KB**.

| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |
|---|---|---|---|
| 2 days | 34,560 | 2.1 GB | about 4 GB |
| 3 days | 51,840 | 3.1 GB | about 5 GB |
| 7 days | 120,960 | 7.2 GB | about 9 GB |
