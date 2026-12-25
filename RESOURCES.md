# Resource use of one validator (devnet, idle after the proof tests)

- Date: 2026-12-25T08:36:15Z; machine: 4 vCPU, 15 GB RAM, shared by all 4 validators
- Consensus keys: ml_dsa_65; sampling window: 181 s; monthly figures assume a block every 5 s

| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |
|---|---|---|---|---|---|---|---|
| node0 | 460 | 63 MB | 17974 KB | 118747 | 51 | 351 MB | 3.4% |
| node1 | 461 | 62 MB | 16226 KB | 106512 | 51 | 357 MB | 3.1% |
| node2 | 461 | 69 MB | 23875 KB | 157730 | 51 | 321 MB | 3.0% |
| node3 | 461 | 67 MB | 22727 KB | 150147 | 51 | 315 MB | 3.2% |

## Network traffic per validator (P2P bytes counted by CometBFT)

Counter family: `p2p_message_*_bytes_total`. Every validator here has 3 peers (the other validators).

| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every 5 s (sent+received) |
|---|---|---|---|---|---|
| node0 | 3 | 53.5 KB | 51.7 KB | 35.1 KB | 55.8 |
| node1 | 3 | 51.6 KB | 51.3 KB | 34.3 KB | 54.7 |
| node2 | 3 | 51.9 KB | 57.0 KB | 36.3 KB | 57.8 |
| node3 | 3 | 54.0 KB | 51.0 KB | 35.0 KB | 55.8 |

Average: 105.5 KB per block, about **56 GB per month** for one validator with 3 peers.
Consensus gossip grows roughly with the number of peers: about 19 GB per month per extra peer.

Cross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): 146.3 KB per block per node, about 78 GB per month.

What node0's traffic is made of (sent+received, per block):

| message | KB per block | share |
|---|---|---|
| consensus_Vote | 54.4 | 52% |
| consensus_BlockPart | 38.6 | 37% |
| consensus_Proposal | 11.2 | 11% |
| consensus_HasVote | 0.4 | 0% |
| consensus_NewValidBlock | 0.3 | 0% |
| consensus_NewRoundStep | 0.2 | 0% |
| consensus_VoteSetBits | 0.0 | 0% |
| consensus_VoteSetMaj23 | 0.0 | 0% |

## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)

| folder | size now | growth per block | what it is |
|---|---|---|---|
| cs.wal | 29.0 MB | 62.9 KB | consensus write-ahead log; CometBFT caps it at about 1 GB |
| blockstore.db | 16.7 MB | 36.8 KB | the blocks themselves (kept for `min-retain-blocks`) |
| application.db | 10.4 MB | 22.4 KB | app state; with `pruning = custom, keep-recent = 100` it stops growing |
| state.db | 4.2 MB | -12.4 KB | consensus state and block results (pruned together with the blocks) |
| tx_index.db | 3.8 MB | 5.9 KB | transaction index; off on validators (`indexer = null`) |
| priv_validator_state.json | 0.0 MB | 0.0 KB |  |
| evidence.db | 0.0 MB | 0.0 KB | evidence of misbehaviour |
| snapshots | 0.0 MB | 0.0 KB | state-sync snapshots |

What a validator keeps per block with the lean settings (blocks + state store): **24.4 KB**.

| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |
|---|---|---|---|
| 2 days | 34,560 | 0.9 GB | about 3 GB |
| 3 days | 51,840 | 1.3 GB | about 3 GB |
| 7 days | 120,960 | 3.0 GB | about 5 GB |
