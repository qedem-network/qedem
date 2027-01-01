# Resource use of one validator (devnet, idle after the proof tests)

- Date: 2027-01-01T13:06:29Z; machine: 4 vCPU, 15 GB RAM, shared by all 4 validators
- Consensus keys: ed25519; sampling window: 181 s; monthly figures assume a block every 5 s

| node | height | data folder | growth in window | bytes per block | blocks per minute | RAM (RSS) | CPU (avg since start) |
|---|---|---|---|---|---|---|---|
| node0 | 452 | 13 MB | 2561 KB | 17259 | 50 | 326 MB | 2.1% |
| node1 | 452 | 13 MB | 2731 KB | 18402 | 50 | 328 MB | 1.9% |
| node2 | 452 | 11 MB | 5685 KB | 38302 | 50 | 286 MB | 2.0% |
| node3 | 452 | 11 MB | 5709 KB | 38464 | 50 | 290 MB | 2.0% |

## Network traffic per validator (P2P bytes counted by CometBFT)

Counter family: `p2p_message_*_bytes_total`. Every validator here has 3 peers (the other validators).

| node | peers | sent per block | received per block | per peer per block (sent+received) | GB per month at a block every 5 s (sent+received) |
|---|---|---|---|---|---|
| node0 | 3 | 4.1 KB | 3.4 KB | 2.5 KB | 4.0 |
| node1 | 3 | 3.5 KB | 4.3 KB | 2.6 KB | 4.1 |
| node2 | 3 | 4.1 KB | 3.9 KB | 2.7 KB | 4.2 |
| node3 | 3 | 3.9 KB | 4.0 KB | 2.6 KB | 4.2 |

Average: 7.8 KB per block, about **4 GB per month** for one validator with 3 peers.
Consensus gossip grows roughly with the number of peers: about 1 GB per month per extra peer.

Cross-check on the wire (loopback interface, includes TCP/IP and encryption overhead and local RPC polling): 47.0 KB per block per node, about 25 GB per month.

What node0's traffic is made of (sent+received, per block):

| message | KB per block | share |
|---|---|---|
| consensus_Vote | 3.2 | 43% |
| consensus_BlockPart | 2.7 | 37% |
| consensus_Proposal | 0.6 | 7% |
| consensus_HasVote | 0.4 | 5% |
| consensus_NewValidBlock | 0.3 | 4% |
| consensus_NewRoundStep | 0.2 | 3% |
| p2p_PexAddrs | 0.0 | 0% |
| consensus_VoteSetMaj23 | 0.0 | 0% |

## Which part of the data folder grows (node0, devnet settings: no pruning, transaction index on)

| folder | size now | growth per block | what it is |
|---|---|---|---|
| application.db | 4.6 MB | 14.7 KB | app state; with `pruning = custom, keep-recent = 100` it stops growing |
| tx_index.db | 3.7 MB | 5.9 KB | transaction index; off on validators (`indexer = null`) |
| cs.wal | 2.3 MB | 4.7 KB | consensus write-ahead log; CometBFT caps it at about 1 GB |
| state.db | 1.9 MB | -10.7 KB | consensus state and block results (pruned together with the blocks) |
| blockstore.db | 1.2 MB | 2.5 KB | the blocks themselves (kept for `min-retain-blocks`) |
| snapshots | 0.0 MB | 0.0 KB | state-sync snapshots |
| evidence.db | 0.0 MB | 0.0 KB | evidence of misbehaviour |
| priv_validator_state.json | 0.0 MB | 0.0 KB |  |

What a validator keeps per block with the lean settings (blocks + state store): **-8.3 KB**.

| keep blocks for | blocks | blocks + state store | plus app state, WAL (≤1 GB) and margin |
|---|---|---|---|
| 2 days | 34,560 | -0.3 GB | about 2 GB |
| 3 days | 51,840 | -0.4 GB | about 2 GB |
| 7 days | 120,960 | -1.0 GB | about 1 GB |
