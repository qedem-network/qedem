# Resource use of one validator (devnet, idle after the proof tests)

- Date: 2026-12-25T08:35:27Z; machine: 4 vCPU, 15 GB RAM, shared by all 4 validators
- Consensus keys: ed25519; sampling window: 180 s; monthly figures assume a block every 5 s

| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |
|---|---|---|---|---|---|---|---|
| node0 | 448 | 13 MB | 2682 KB | 17719 | 51 | 328 MB | 1.5% |
| node1 | 448 | 13 MB | 2588 KB | 17101 | 51 | 324 MB | 1.3% |
| node2 | 448 | 11 MB | 5713 KB | 37746 | 51 | 292 MB | 1.3% |
| node3 | 448 | 11 MB | 5756 KB | 38033 | 51 | 293 MB | 1.3% |

## Network traffic per validator (P2P bytes counted by CometBFT)

Counter family: `p2p_message_*_bytes_total`. Every validator here has 3 peers (the other validators).

| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every 5 s (sent+received) |
|---|---|---|---|---|---|
| node0 | 3 | 3.4 KB | 3.7 KB | 2.4 KB | 3.8 |
| node1 | 3 | 4.0 KB | 3.2 KB | 2.4 KB | 3.8 |
| node2 | 3 | 3.8 KB | 3.7 KB | 2.5 KB | 4.0 |
| node3 | 3 | 3.5 KB | 4.0 KB | 2.5 KB | 4.0 |

Average: 7.3 KB per block, about **4 GB per month** for one validator with 3 peers.
Consensus gossip grows roughly with the number of peers: about 1 GB per month per extra peer.

Cross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): 43.6 KB per block per node, about 23 GB per month.

What node0's traffic is made of (sent+received, per block):

| message | KB per block | share |
|---|---|---|
| consensus_Vote | 3.1 | 43% |
| consensus_BlockPart | 2.6 | 36% |
| consensus_Proposal | 0.6 | 8% |
| consensus_HasVote | 0.4 | 5% |
| consensus_NewValidBlock | 0.3 | 4% |
| consensus_NewRoundStep | 0.2 | 3% |
| p2p_PexAddrs | 0.0 | 0% |
| consensus_VoteSetMaj23 | 0.0 | 0% |

## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)

| folder | size now | growth per block | what it is |
|---|---|---|---|
| application.db | 4.4 MB | 14.3 KB | app state; with `pruning = custom, keep-recent = 100` it stops growing |
| tx_index.db | 3.7 MB | 5.9 KB | transaction index; off on validators (`indexer = null`) |
| cs.wal | 2.4 MB | 5.1 KB | consensus write-ahead log; CometBFT caps it at about 1 GB |
| state.db | 1.9 MB | -10.4 KB | consensus state and block results (pruned together with the blocks) |
| blockstore.db | 1.2 MB | 2.5 KB | the blocks themselves (kept for `min-retain-blocks`) |
| evidence.db | 0.0 MB | 0.0 KB | evidence of misbehaviour |
| snapshots | 0.0 MB | 0.0 KB | state-sync snapshots |
| priv_validator_state.json | 0.0 MB | 0.0 KB |  |

What a validator keeps per block with the lean settings (blocks + state store): **-7.9 KB**.

| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |
|---|---|---|---|
| 2 days | 34,560 | -0.3 GB | about 2 GB |
| 3 days | 51,840 | -0.4 GB | about 2 GB |
| 7 days | 120,960 | -1.0 GB | about 1 GB |
