# Explorer test: Blockscout on Ownership Network

- Date: 2026-12-25T08:37:25Z, images: ghcr.io/blockscout/blockscout:latest, ghcr.io/blockscout/frontend:latest

| ID | Check | Result | Evidence |
|---|---|---|---|
| EXP-01 | Blockscout indexes our blocks | **PASS** | explorer latest block 486, chain height 486 |
| EXP-02 | Blockscout shows our transactions | **PASS** | transactions on first page: 50; latest 0xfce0d29f9c93fd935796ea2f3614e4a9ca520613bf366044f9a42c5559f1d4ba |
| EXP-03 | Blockscout shows balances in QDM | **PASS** | explorer balance 10005287763750000000200 aqdm, node balance 10005287763750000000200 aqdm (may differ by the newest blocks) |
| EXP-04 | Network statistics page | **PASS** | {"total_blocks":"448","total_transactions":"215","total_addresses":"0","average_block_time":0.0} |
| EXP-05 | Explorer web site is up | **PASS** | GET http://127.0.0.1:3000/ -> 200 |
| EXP-06 | Screenshots of the explorer | **PASS** | explorer-home.png explorer-blocks.png explorer-address.png explorer-transaction.png  |
