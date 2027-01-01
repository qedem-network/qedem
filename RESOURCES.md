# Resource use of one validator (devnet, idle after the proof tests)

- Date: 2027-01-01T13:08:45Z; machine: 4 vCPU, 15 GB RAM, shared by all 4 validators
- Consensus keys: ml_dsa_65; sampling window: 180 s; monthly figures assume a block every 5 s

| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |
|---|---|---|---|---|---|---|---|
| node0 | 459 | 62 MB | 13590 KB | 89208 | 52 | 346 MB | 3.3% |
| node1 | 459 | 62 MB | 13330 KB | 87500 | 52 | 365 MB | 2.9% |
| node2 | 459 | 69 MB | 23304 KB | 153958 | 51 | 318 MB | 3.1% |
| node3 | 460 | 67 MB | 23065 KB | 151403 | 52 | 310 MB | 2.9% |

## Network traffic per validator (P2P bytes counted by CometBFT)

Counter family: `p2p_message_*_bytes_total`. Every validator here has 3 peers (the other validators).

| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every 5 s (sent+received) |
|---|---|---|---|---|---|
| node0 | 3 | 55.1 KB | 52.3 KB | 35.8 KB | 57.0 |
| node1 | 3 | 53.1 KB | 50.8 KB | 34.6 KB | 55.1 |
| node2 | 3 | 51.9 KB | 56.6 KB | 36.2 KB | 57.6 |
| node3 | 3 | 54.7 KB | 54.7 KB | 36.5 KB | 58.1 |

Average: 107.3 KB per block, about **57 GB per month** for one validator with 3 peers.
Consensus gossip grows roughly with the number of peers: about 19 GB per month per extra peer.

Cross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): 148.7 KB per block per node, about 79 GB per month.

What node0's traffic is made of (sent+received, per block):

| message | KB per block | share |
|---|---|---|
| consensus_Vote | 56.2 | 52% |
| consensus_BlockPart | 39.6 | 37% |
| consensus_Proposal | 10.7 | 10% |
| consensus_HasVote | 0.4 | 0% |
| consensus_NewValidBlock | 0.3 | 0% |
| consensus_NewRoundStep | 0.2 | 0% |
| consensus_VoteSetMaj23 | 0.0 | 0% |
| consensus_VoteSetBits | 0.0 | 0% |

## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)

| folder | size now | growth per block | what it is |
|---|---|---|---|
| cs.wal | 30.0 MB | 64.2 KB | consensus write-ahead log; CometBFT caps it at about 1 GB |
| blockstore.db | 16.7 MB | 36.8 KB | the blocks themselves (kept for `min-retain-blocks`) |
| application.db | 10.2 MB | 22.2 KB | app state; with `pruning = custom, keep-recent = 100` it stops growing |
| tx_index.db | 3.8 MB | 5.9 KB | transaction index; off on validators (`indexer = null`) |
| state.db | 2.3 MB | -41.8 KB | consensus state and block results (pruned together with the blocks) |
| priv_validator_state.json | 0.0 MB | 0.0 KB |  |
| evidence.db | 0.0 MB | 0.0 KB | evidence of misbehaviour |
| snapshots | 0.0 MB | 0.0 KB | state-sync snapshots |

What a validator keeps per block with the lean settings (blocks + state store): **-5.0 KB**.

| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |
|---|---|---|---|
| 2 days | 34,560 | -0.2 GB | about 2 GB |
| 3 days | 51,840 | -0.3 GB | about 2 GB |
| 7 days | 120,960 | -0.6 GB | about 1 GB |
