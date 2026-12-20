# Scale test: 8 post-quantum validators on one machine

- Date: 2026-12-07T22:38:44Z
- Machine: 20 CPU threads, 31 GB RAM, Linux 6.18.58.1-microsoft-standard-WSL2
- Chain: qedem-scale-1, ml_dsa_65 block keys, block gas limit 10,000,000, pruning keeps 2000 blocks
- Binary: `ownershipd-pq`, sha256 f174c8ace32f91a3…
- How: `N=8 scripts/scale_test.sh` (soak 60 s, load 0). Failed: 0

| ID | Test | Result | Evidence |
|---|---|---|---|
| START | 8 validators start from one genesis and make blocks | PASS | height 5 after 27s, 8 in the validator set |
| SOAK | Every node keeps up for 60 s | PASS | 54 blocks, 1.25 s per block, slowest node at most 1 blocks behind |
| SIZE | Resources at 8 validators | INFO | block ~26 KB (signatures), memory 273 MB max per node / 2126 MB total, disk 217 MB |
| FAULT-1 | 2 of 8 offline: blocks continue | PASS | 1.91 s per block with 2 offline |
| FAULT-2 | 3 of 8 offline: blocks stop (no fork) | PASS | height stays at 74 |
| FAULT-3 | All back: blocks resume and every node catches up | PASS | height 80, slowest node 0 blocks behind |
