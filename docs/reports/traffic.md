# Monthly traffic of one validator (computed by `sim/traffic.py` from `resources-pq.md`)

Blocks per month at one every 5 s: 518,400

| validators | peers per validator | GB per month, both directions | GB per month, outgoing |
|---|---|---|---|
| 4 | 3 | 78 | 39 |
| 4 | 5 | 130 | 65 |
| 4 | 10 | 260 | 130 |
| 4 | 15 | 390 | 195 |
| 4 | 50 | 1,301 | 651 |
| 7 | 15 | 683 | 342 |
| 25 | 15 | 2,440 | 1,220 |
| 25 | 8 | 1,301 | 651 |
| 100 | 15 | 9,761 | 4,880 |


4 validators, peers capped at 15 (about 1.2 Mbit/s on average, both directions):
  Contabo Sydney: about 195 GB (outgoing only) -> 2% of 10,000 GB; extra €0.00 per month (no extra charge)
  OVHcloud Vienna (Local Zone): about 195 GB -> unlimited
  IONOS USA: about 195 GB -> unlimited
  Bluehost Singapore: about 195 GB -> unlimited

25 validators, peers capped at 15 (about 7.5 Mbit/s on average, both directions):
  Contabo Sydney: about 1,220 GB (outgoing only) -> 12% of 10,000 GB; extra €0.00 per month (no extra charge)
  OVHcloud Vienna (Local Zone): about 1,220 GB -> unlimited
  IONOS USA: about 1,220 GB -> unlimited
  Bluehost Singapore: about 1,220 GB -> unlimited

100 validators, peers capped at 15 (about 30.1 Mbit/s on average, both directions):
  Contabo Sydney: about 4,880 GB (outgoing only) -> 49% of 10,000 GB; extra €0.00 per month (no extra charge)
  OVHcloud Vienna (Local Zone): about 4,880 GB -> unlimited
  IONOS USA: about 4,880 GB -> unlimited
  Bluehost Singapore: about 4,880 GB -> unlimited

Disk a validator keeps (blocks + state store), by validator set and how long blocks are kept:
| validators | KB per block | 2 days | 3 days | 7 days |
|---|---|---|---|---|
| 4 | 58 | 2.1 GB | 3.1 GB | 7.2 GB |
| 25 | 201 | 7.1 GB | 10.7 GB | 24.9 GB |
| 50 | 371 | 13.1 GB | 19.7 GB | 46.0 GB |
| 100 | 711 | 25.2 GB | 37.7 GB | 88.1 GB |

Plans per year (USD, EUR at 1.15), compared with the plan before (VPSDime in Dallas, Cherry in Singapore):
  Contabo Cloud VPS 10, Sydney: 90.39 (was 90.39)
  OVHcloud VPS-1 LZ, Vienna: 66.60 (was 52.58)
  IONOS VPS S+, USA: 72.00 (was 84.00)
  Bluehost NVMe 2, Singapore (first year; renews at $5.69): 53.88 (was 84.24)
  with a $10 domain: 292.87 (was 321.21); saved 28.34; left of $500: 207.13
