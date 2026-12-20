# Resource use of one validator (devnet, idle after the proof tests)

- Date: 2026-12-06T01:25:18Z; machine: 2 vCPU, 7 GB RAM, shared by all 4 validators
- Consensus keys: ed25519; sampling window: 181 s; monthly figures assume a block every 5 s

| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |
|---|---|---|---|---|---|---|---|
| node0 | 417 | 11 MB | 2035 KB | 13893 | 49 | 319 MB | 2.1% |
| node1 | 417 | 11 MB | 2025 KB | 13827 | 49 | 313 MB | 1.9% |
| node2 | 417 | 10 MB | 5068 KB | 34601 | 49 | 283 MB | 1.9% |
| node3 | 417 | 10 MB | 5051 KB | 34714 | 49 | 284 MB | 1.9% |

## Network traffic per validator (P2P bytes counted by CometBFT)

Counter family: `p2p_message_*_bytes_total`. Every validator here has 3 peers (the other validators).

| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every 5 s (sent+received) |
|---|---|---|---|---|---|
| node0 | 3 | 3.5 KB | 3.7 KB | 2.4 KB | 3.8 |
| node1 | 3 | 3.6 KB | 3.6 KB | 2.4 KB | 3.8 |
| node2 | 3 | 3.6 KB | 3.5 KB | 2.4 KB | 3.8 |
| node3 | 3 | 3.7 KB | 3.6 KB | 2.5 KB | 3.9 |

Average: 7.2 KB per block, about **4 GB per month** for one validator with 3 peers.
Consensus gossip grows roughly with the number of peers: about 1 GB per month per extra peer.

Cross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): 51.0 KB per block per node, about 27 GB per month.

What node0's traffic is made of (sent+received, per block):

| message | KB per block | share |
|---|---|---|
| consensus_Vote | 3.0 | 42% |
| consensus_BlockPart | 2.7 | 37% |
| consensus_Proposal | 0.6 | 8% |
| consensus_HasVote | 0.4 | 5% |
| consensus_NewValidBlock | 0.3 | 4% |
| consensus_NewRoundStep | 0.2 | 3% |
| consensus_VoteSetMaj23 | 0.0 | 0% |
| consensus_VoteSetBits | 0.0 | 0% |

## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)

| folder | size now | growth per block | what it is |
|---|---|---|---|
| application.db | 3.7 MB | 13.7 KB | app state; with `pruning = custom, keep-recent = 100` it stops growing |
| tx_index.db | 3.1 MB | 4.8 KB | transaction index; off on validators (`indexer = null`) |
| cs.wal | 2.2 MB | 5.0 KB | consensus write-ahead log; CometBFT caps it at about 1 GB |
| blockstore.db | 1.1 MB | 2.4 KB | the blocks themselves (kept for `min-retain-blocks`) |
| state.db | 1.0 MB | -12.6 KB | consensus state and block results (pruned together with the blocks) |
| evidence.db | 0.0 MB | 0.0 KB | evidence of misbehaviour |
| snapshots | 0.0 MB | 0.0 KB | state-sync snapshots |
| priv_validator_state.json | 0.0 MB | 0.0 KB |  |

What a validator keeps per block with the lean settings (blocks + state store): **-10.2 KB**.

| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |
|---|---|---|---|
| 2 days | 34,560 | -0.4 GB | about 2 GB |
| 3 days | 51,840 | -0.5 GB | about 1 GB |
| 7 days | 120,960 | -1.3 GB | about 1 GB |
