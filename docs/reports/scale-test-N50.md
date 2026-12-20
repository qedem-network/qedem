# Scale test: 50 post-quantum validators on one machine

- Date: 2026-12-07T22:47:16Z
- Machine: 20 CPU threads, 31 GB RAM, Linux 6.18.58.1-microsoft-standard-WSL2
- Chain: qedem-scale-1, ml_dsa_65 block keys, block gas limit 10,000,000, pruning keeps 2000 blocks
- Binary: `ownershipd-pq`, sha256 f174c8ace32f91a3…
- How: `N=50 scripts/scale_test.sh` (soak 180 s, load 0). Failed: 0

| ID | Test | Result | Evidence |
|---|---|---|---|
| START | 50 validators start from one genesis and make blocks | PASS | height 6 after 124s, 50 in the validator set |
| SOAK | Every node keeps up for 180 s | PASS | 71 blocks, 3.15 s per block, slowest node at most 1 blocks behind |
| SIZE | Resources at 50 validators | INFO | block ~141 KB (signatures), memory 426 MB max per node / 19784 MB total, disk 17008 MB |
| FAULT-1 | 16 of 50 offline: blocks continue | PASS | 3.22 s per block with 16 offline |
| FAULT-2 | 17 of 50 offline: blocks stop (no fork) | PASS | height stays at 79 |
| FAULT-3 | All back: blocks resume and every node catches up | PASS | height 87, slowest node 0 blocks behind |
