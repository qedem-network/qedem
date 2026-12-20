# Explorer test: Blockscout on Ownership Network

- Date: 2026-12-05T22:29:48Z, images: ghcr.io/blockscout/blockscout:latest, ghcr.io/blockscout/frontend:latest

| ID | Check | Result | Evidence |
|---|---|---|---|
| EXP-01 | Blockscout indexes our blocks | **PASS** | explorer latest block 327, chain height 327 |
| EXP-02 | Blockscout shows our transactions | **PASS** | transactions on first page: 50; latest 0x8dda52d15e147bbd4c6db4ce65771b8d9603cbac56ab83512e24d94740364bd8 |
| EXP-03 | Blockscout shows balances in COIN | **PASS** | explorer balance 10005287763750000000200 acoin, node balance 10005287763750000000200 acoin (may differ by the newest blocks) |
| EXP-04 | Network statistics page | **PASS** | {"total_blocks":"297","total_transactions":"215","total_addresses":"0","average_block_time":0.0} |
| EXP-05 | Explorer web site is up | **PASS** | GET http://127.0.0.1:3000/ -> 200 |
| EXP-06 | Screenshots of the explorer | **PASS** | explorer-home.png explorer-blocks.png explorer-address.png explorer-transaction.png  |
