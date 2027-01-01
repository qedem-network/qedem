# Run a Qedem testnet validator

Last checked: 27 December 2026, with the `testnet-2` binary. Steps 2 to 4 (install, create, configure) were run on
a fresh node, which joined the live chain by state sync in about three minutes. Steps 5 to 8 (systemd, account, create the
validator, unjail) were checked on 20 December, with the version before.
Every node keeps at least the last 100,000 blocks (about 5.6 days), so a new node starts from a recent snapshot, not from block 1.

Qedem is an EVM chain whose validators sign every block with **ML-DSA-65**, the NIST post-quantum
signature standard. This guide takes a Linux server from zero to an active testnet validator in
about 30 minutes.

> **Testnet only.** Testnet QDM have no value. Independent operators can share a pool of 3,000,000 QDM
> at mainnet: see [Reward for testnet validators](#reward-for-testnet-validators). How the mainnet
> genesis validator set is chosen will be published before mainnet. The Qedem team will **never** ask for your mnemonic, passphrase or key files.

## 0. What you need
| | Minimum |
|---|---|
| Server | 2 vCPU, 4 GB RAM, 80 GB SSD (our smallest testnet validators run on 1 vCPU / 2 GB) |
| System | Linux x86-64: Ubuntu 22.04, 24.04 or 26.04 |
| Network | Always on, a public IP, TCP port **26656** open inbound |
| Binary | `ownershipd-pq`, from the public GitHub release (step 2), checked by SHA-256 |
| Stake | Testnet QDM: gas from the faucet, stake from the team (step 6) |

Network facts used below:

| | |
|---|---|
| Chain ID (Cosmos) | `qedem-testnet-1` |
| EVM chain ID | `16180339` |
| Denom | `aqdm` (1 QDM = 10^18 aqdm) |
| Gas price floor | 10 gwei = `10000000000aqdm` |
| Public RPC | https://rpc.qedem.net (`/comet/`, `/rest/`) |
| Faucet / explorer | https://faucet.qedem.net · https://explorer.qedem.net |

## 1. Prepare the server
Run as root once, then work as the new `qedem` user.

```bash
apt update && apt install -y curl jq python3
adduser --disabled-password --gecos "" qedem

# firewall: SSH and P2P only. RPC, REST, gRPC and metrics stay on 127.0.0.1
ufw default deny incoming
ufw allow OpenSSH
ufw allow 26656/tcp
ufw enable

# the clock must be right: block times and signatures depend on it
timedatectl set-ntp true && timedatectl | grep -i synchronized
```

Use SSH keys and turn off password login (`PasswordAuthentication no` in `/etc/ssh/sshd_config`).

## 2. Install the binary
```bash
# one file for Ubuntu 22.04 and newer (glibc 2.34+):
REL=https://github.com/qedem-network/qedem/releases/download/testnet-2
curl -fLo /tmp/ownershipd-pq.gz $REL/qedemd-linux-amd64.gz
echo "a4f731956e3818669210edc4773fa6e130384b1d0bd6755f322beb1cf16cef00  /tmp/ownershipd-pq.gz" | sha256sum -c -
gunzip -c /tmp/ownershipd-pq.gz > /usr/local/bin/ownershipd-pq
chmod 755 /usr/local/bin/ownershipd-pq
```
Do not continue if `sha256sum` does not print `OK`.

## 3. Create the node (as `qedem`)
```bash
su - qedem
export MONIKER="your-validator-name"     # public, shown on the explorer
export QHOME=$HOME/.qedem

ownershipd-pq init "$MONIKER" --chain-id qedem-testnet-1 --consensus-key-algo ml_dsa_65 --home $QHOME
```
`--consensus-key-algo ml_dsa_65` is required. The chain accepts only ML-DSA-65 validator keys, so
a node created without it can never become a validator.

Use a name without quotes.

Fetch the genesis from the public RPC and check it:
```bash
curl -sf https://rpc.qedem.net/comet/genesis \
  | python3 -c "import json,sys; json.dump(json.load(sys.stdin)['result']['genesis'], open(sys.argv[1], 'w'))" \
    $QHOME/config/genesis.json
ownershipd-pq genesis validate-genesis --home $QHOME
grep -o '"chain_id": *"[^"]*"' $QHOME/config/genesis.json      # must print qedem-testnet-1
```
Use `python3` as shown, not `jq`: `jq` 1.6 can round very large numbers.

## 4. Configure
```bash
PEERS="6a862f3539f55950f69bcc6b2eae01215d9887a3@rpc.qedem.net:26656"    # the node finds the other validators from here
MYIP=$(curl -s https://api.ipify.org)

sed -i -e "s|^persistent_peers = .*|persistent_peers = \"$PEERS\"|" \
       -e "s|^external_address = .*|external_address = \"$MYIP:26656\"|" \
       -e 's|^type = "flood"|type = "app"|' \
       -e 's|^timeout_commit = .*|timeout_commit = "4s"|' $QHOME/config/config.toml

# state sync: start from a snapshot the validators take every 1,000 blocks
TRUST=$(curl -sf https://rpc.qedem.net/comet/block | python3 -c "import json,sys; print(int(json.load(sys.stdin)['result']['block']['header']['height']) - 2000)")
TRUST_HASH=$(curl -sf "https://rpc.qedem.net/comet/block?height=$TRUST" | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['block_id']['hash'])")
sed -i -e '/^\[statesync\]/,/^\[/ s|^enable = .*|enable = true|' \
       -e "s|^rpc_servers = .*|rpc_servers = \"https://rpc.qedem.net:443/comet/,https://rpc.qedem.net:443/comet/\"|" \
       -e "s|^trust_height = .*|trust_height = $TRUST|" \
       -e "s|^trust_hash = .*|trust_hash = \"$TRUST_HASH\"|" $QHOME/config/config.toml

sed -i -e 's|^minimum-gas-prices = .*|minimum-gas-prices = "0aqdm"|' \
       -e 's|^pruning = .*|pruning = "custom"|' \
       -e 's|^pruning-keep-recent = .*|pruning-keep-recent = "100"|' \
       -e 's|^pruning-interval = .*|pruning-interval = "10"|' \
       -e 's|^min-retain-blocks = .*|min-retain-blocks = 51840|' \
       -e 's|^iavl-cache-size = .*|iavl-cache-size = 100000|' \
       -e 's|^evm-chain-id = .*|evm-chain-id = 16180339|' $QHOME/config/app.toml
```

| Setting | Why |
|---|---|
| `type = "app"` | Qedem's EVM mempool needs CometBFT's app mempool |
| `timeout_commit = "4s"` | the network makes a block every ~5 s. Another value makes the blocks you propose faster or slower than the rest |
| `[statesync]` | blocks older than the last ~100,000 (about 5.6 days) are pruned on every node, so a new node starts from a verified snapshot. The light client checks it against the validators' ML-DSA signatures |
| `evm-chain-id = 16180339` | the default (262144) is wrong for Qedem |
| `minimum-gas-prices = "0aqdm"` | the chain itself enforces the 10 gwei floor |
| pruning and `min-retain-blocks` | keeps the disk small. The setting is 51,840 blocks, but a node never drops blocks newer than the chain's evidence limit: 100,000 blocks, about 5.6 days |
| `iavl-cache-size = 100000` | the default cache grew our nodes to 1.5 GB of memory |

## 5. Run it under systemd (as root)
```bash
cat > /etc/systemd/system/qedemd.service <<'EOF'
[Unit]
Description=Qedem testnet node
After=network-online.target

[Service]
User=qedem
WorkingDirectory=/home/qedem
ExecStart=/usr/local/bin/ownershipd-pq start --home /home/qedem/.qedem --chain-id qedem-testnet-1 --minimum-gas-prices=0aqdm --evm.min-tip=0
Restart=on-failure
RestartSec=5
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload && systemctl enable --now qedemd
journalctl -u qedemd -f        # Ctrl+C to leave
```

Wait until the node has caught up:
```bash
curl -s localhost:26657/status | jq '.result.sync_info | {latest_block_height, catching_up}'
```
Go on only when `catching_up` is `false` **and** `latest_block_height` matches https://explorer.qedem.net.
`catching_up` turns `false` right after the snapshot, up to 1,000 blocks early. The whole sync takes minutes.

## 6. Create your account and get testnet QDM (as `qedem`)
```bash
su - qedem                               # a new shell, so set these two again
export MONIKER="your-validator-name"     # the same name as in step 3
export QHOME=$HOME/.qedem

ownershipd-pq keys add val --algo eth_secp256k1 --keyring-backend file --home $QHOME
```
- **Write the 24-word mnemonic on paper.** It is the only way to recover this account.
- The passphrase protects the key file on the server.

```bash
ownershipd-pq keys show val -a --keyring-backend file --home $QHOME              # cosmos1...
ownershipd-pq debug addr $(ownershipd-pq keys show val -a --keyring-backend file --home $QHOME)
```
The second command also prints the same account as a 0x address. MetaMask and the faucet use
that one.

- **For gas:** https://faucet.qedem.net gives 10 QDM a day.
- **For stake:** apply in the validator form on qedem.org, or write to contact@qedem.org with your
  `cosmos1...` address and moniker. The team sends 1,100 testnet QDM: 1,000 to stake and 100 for gas.

## 7. Become a validator
```bash
cat > $QHOME/validator.json <<EOF
{"pubkey": $(ownershipd-pq comet show-validator --home $QHOME),
 "amount": "1000000000000000000000aqdm",
 "moniker": "$MONIKER",
 "commission-rate": "0.10", "commission-max-rate": "0.20", "commission-max-change-rate": "0.01",
 "min-self-delegation": "1"}
EOF
```
- `amount` is your stake in aqdm. The example is 1,000 QDM: keep some QDM for gas.
- Commission is your choice. The values above are a common start.

```bash
ownershipd-pq tx staking create-validator $QHOME/validator.json --from val \
  --chain-id qedem-testnet-1 --keyring-backend file --home $QHOME \
  --node tcp://127.0.0.1:26657 --gas 1000000 --gas-prices 10000000000aqdm -y
```

Check that you are in the set:
```bash
curl -s localhost:26657/status | jq -r '.result.validator_info.voting_power'    # above 0 = active
```
If it stays 0 after a minute, see why: `ownershipd-pq q tx <txhash> --node tcp://127.0.0.1:26657`

## 8. Keep it running: the rules that cost stake
Testnet values, read from the chain on 20 December 2026:

| Event | What happens |
|---|---|
| Missing more than 5,000 of the last 10,000 blocks (about 6.5 hours offline) | **Jailed for at least 10 minutes and 0.01% of the stake is slashed** |
| Signing two different blocks at the same height (double signing) | **5% slashed and removed for good** (tombstoned) |
| Unbonding | 21 days |
| Validator set | at most 100 validators, by stake |

Mainnet values will be published before mainnet.

**After a jail,** once the 10 minutes have passed:
```bash
export QHOME=$HOME/.qedem      # as `qedem`; needed again in every new shell
ownershipd-pq tx slashing unjail --from val --chain-id qedem-testnet-1 --keyring-backend file \
  --home $QHOME --node tcp://127.0.0.1:26657 --gas 300000 --gas-prices 10000000000aqdm -y
```

**Your validator key is `~/.qedem/config/priv_validator_key.json`:**
- Keep one copy offline, encrypted, for example on a USB stick in a safe place. **Never in cloud storage, never sent to anyone.**
- **Never run two nodes with the same key at the same time.** That is double signing.
- **To move servers:** stop the old node and make sure it cannot restart. Copy `config/priv_validator_key.json` and the
  latest `data/priv_validator_state.json` to the new server, and only then start the new node. The second file records the
  last block you signed, and it protects you from double signing.

**Watch it:**
- `journalctl -u qedemd -f` shows the log.
- The `latest_block_height` from step 5 must keep rising.
- An alert when the height stops for over a minute catches most problems before a jail.

## 9. Upgrades
Every upgrade is an on-chain vote. When it passes, the whole network switches at the same block. Upgrades are also
announced on the Qedem channels.

**Automatic (recommended).** Your node fetches the voted version ahead of time and switches by itself. As root:
```bash
git clone --depth 1 https://github.com/qedem-network/qedem /opt/qedem-tools
/opt/qedem-tools/scripts/validator/auto_upgrade.sh on        # restarts the node once
```

What happens then:
1. The plan on the chain names the file and its SHA-256, so what you run is exactly what was voted for.
2. Every minute your node looks for a plan. It downloads the file, checks the SHA-256 and tries it on your machine.
3. At the upgrade block the node stops by itself, and the new version starts in its place within seconds.

- **If the file can't be fetched or is wrong,** it is not installed. The node stops at the upgrade block, tries again every minute and goes on by itself once the file is right.
- **To get a message** when an upgrade is ready or fails, turn it on with `ALERT_URL=https://ntfy.sh/a-name-only-you-know` before the command, and subscribe to that name in the ntfy app. Anyone who knows the name can read it, so choose a long random one.
- **State now:** `/opt/qedem-tools/scripts/validator/auto_upgrade.sh status`
- **To go back to installing by hand:** the same command with `off`.
- **Your own build:** put it at `~/.qedem/versions/<plan name>/bin/ownershipd-pq` before the upgrade block. It is used as it is.
- **What it can't do:** it never installs anything without a passed vote, never touches your keys, and doesn't run as root. Today the Qedem team's validators hold most of the voting power, so read the announcement before each upgrade. That is also why we want more independent validators.
- **If you already use Cosmovisor,** keep it: the plan has the file in the format it reads.

**By hand.** At the upgrade block your node stops by itself and logs `UPGRADE NEEDED`. Not before that:
1. Stop the node: `systemctl stop qedemd`.
2. Replace `/usr/local/bin/ownershipd-pq` and check its SHA-256.
3. Start it again: `systemctl start qedemd`.

A node that is late misses blocks and is jailed after about 6.5 hours. The rest of the network goes on.

## Reward for testnet validators
Independent operators who run a testnet validator share a pool of **3,000,000 QDM** at mainnet genesis.

**To qualify:**
- **Sign at least 95% of blocks,** from the day your validator joins until the testnet period ends. Blocks made while your validator is jailed count as missed.
- **Install upgrades on time,** within the window given in each announcement.
- **Never double sign.**

**Check where you stand:** InnoS, an independent validator, shows every validator's uptime since it joined: https://explorer.innos.one/qedem-testnet/staking. You don't need to connect a wallet to see it. Our own signing record decides who qualifies.

**How it is paid:**
- **As locked stake.** You can stake it from mainnet genesis, but you can't transfer it until it unlocks. It unlocks gradually over 12 months.
- **One share per operator,** however many validators you run, up to 150,000 QDM. If the cap leaves part of the pool unused, that part stays in the community allocation.
- **Not to us.** Validators run by the Qedem team get nothing from this pool.

**Before you decide:**
- It is paid only if mainnet launches, and only where the law allows it. The mainnet date is not final.
- We will publish the end date, the exact split and the unlock schedule before mainnet.
- QDM is not traded anywhere, and we promise nothing about its future value.
- You never have to pay anything or share your keys to receive it.

## Help
- **Questions:** contact@qedem.org.
- **Security issues** (privately): security@qedem.org.
- **Official channels** are only those linked on https://qedem.org.
