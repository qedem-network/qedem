#!/usr/bin/env python3
"""Fast local test of contracts/QuantumSafeWallet.sol — no node needed.

Runs the real compiled bytecode on py-evm (Cancun rules), with the ML-DSA-65
precompile at 0x...0900 simulated by dilithium-py, and checks 7 behaviours:
valid post-quantum signature pays; replay, a flipped bit, a redirected payment
and a foreign key are all rejected; the key can only be rotated by itself.

    pip install py-evm dilithium-py eth-abi eth-keys
    python3 tests/local_wallet_evm_test.py
"""
import json, secrets, sys
from eth_abi import encode
from eth_utils import keccak, to_canonical_address, function_signature_to_4byte_selector as sel
from eth_keys import keys
from dilithium_py.ml_dsa import ML_DSA_65
from eth import constants
from eth.chains.base import MiningChain
from eth.db.atomic import AtomicDB
from eth.vm.forks.cancun import CancunVM
from eth.vm.forks.cancun.computation import CancunComputation
from eth.vm.forks.cancun.state import CancunState

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
ART = json.load(open(sys.argv[1] if len(sys.argv) > 1 else ROOT + "/contracts/build/QuantumSafeWallet.json"))
PRE = to_canonical_address("0x0000000000000000000000000000000000000900")
PK_SIZE, SIG_SIZE = 1952, 3309

def mldsa_precompile(computation):
    computation.consume_gas(20000, reason="ML-DSA-65")
    data = computation.msg.data_as_bytes
    out = b"\x00" * 32
    if len(data) == 32 + PK_SIZE + SIG_SIZE:
        msg, pk, sig = data[:32], data[32:32 + PK_SIZE], data[32 + PK_SIZE:]
        if ML_DSA_65.verify(pk, msg, sig):
            out = b"\x00" * 31 + b"\x01"
    computation.output = out
    return computation

class PQComputation(CancunComputation):
    _precompiles = {**CancunComputation._precompiles, PRE: mldsa_precompile}

PQState = CancunState.configure(computation_class=PQComputation)
PQVM = CancunVM.configure(_state_class=PQState)
CHAIN_ID = 16180339
Chain = MiningChain.configure(__name__="PQChain", vm_configuration=((0, PQVM),), chain_id=CHAIN_ID)

sk_relayer = keys.PrivateKey(secrets.token_bytes(32)); relayer = sk_relayer.public_key.to_canonical_address()
sk_owner_eth = keys.PrivateKey(secrets.token_bytes(32)); deployer = sk_owner_eth.public_key.to_canonical_address()
alice = to_canonical_address("0x" + "aa" * 20)
genesis_params = {"coinbase": constants.ZERO_ADDRESS, "difficulty": 0, "gas_limit": 30_000_000,
                  "timestamp": 1_800_000_000, "extra_data": b"", "nonce": b"\x00" * 8, "mix_hash": b"\x00" * 32}
state = {a: {"balance": 10**24, "nonce": 0, "code": b"", "storage": {}} for a in (relayer, deployer)}
chain = Chain.from_genesis(AtomicDB(), genesis_params, state)

def send(sk, to, value, data, gas=2_000_000):
    sender = sk.public_key.to_canonical_address()
    nonce = chain.get_vm().state.get_nonce(sender)
    tx = chain.get_vm().create_unsigned_transaction(nonce=nonce, gas_price=10**9, gas=gas, to=to, value=value, data=data).as_signed_transaction(sk, chain_id=CHAIN_ID)
    block, receipt, comp = chain.apply_transaction(tx)
    chain.mine_block()
    return receipt, comp

pq_pk, pq_sk = ML_DSA_65.keygen()
code = bytes.fromhex(ART["bytecode"][2:]) + encode(["bytes32"], [keccak(pq_pk)])
receipt, comp = send(sk_owner_eth, b"", 0, code, gas=3_000_000)
assert comp.is_success, comp.error
wallet = comp.msg.storage_address
print("deployed wallet", "0x" + wallet.hex(), "deploy gas", receipt.gas_used)

send(sk_owner_eth, wallet, 5 * 10**18, b"")
bal = lambda a: chain.get_vm().state.get_balance(a)
assert bal(wallet) == 5 * 10**18

def digest(to, value, data, n):
    return chain.get_transaction_result(__import__("eth").vm.spoof.SpoofTransaction(chain.get_vm().create_unsigned_transaction(nonce=chain.get_vm().state.get_nonce(relayer), gas_price=0, gas=1_000_000, to=wallet, value=0,
        data=sel("digest(address,uint256,bytes,uint256)") + encode(["address", "uint256", "bytes", "uint256"], [to, value, data, n])), from_=relayer), chain.get_canonical_head())

def execute_data(to, value, data, pk, sig):
    return sel("execute(address,uint256,bytes,bytes,bytes)") + encode(["address", "uint256", "bytes", "bytes", "bytes"], [to, value, data, pk, sig])

results = {}
# PQ-1: valid post-quantum signature moves 1 COIN
d = digest(alice, 10**18, b"", 0); assert len(d) == 32
sig = ML_DSA_65.sign(pq_sk, d)
r, c = send(sk_relayer, wallet, 0, execute_data(alice, 10**18, b"", pq_pk, sig))
results["PQ-1 valid signature pays"] = c.is_success and bal(alice) == 10**18
print("execute gas", r.gas_used)
# PQ-2: replay of the same signature fails (nonce moved)
r, c = send(sk_relayer, wallet, 0, execute_data(alice, 10**18, b"", pq_pk, sig))
results["PQ-2 replay rejected"] = (not c.is_success) and bal(alice) == 10**18
# PQ-3: tampered signature fails
d1 = digest(alice, 10**18, b"", 1); s1 = bytearray(ML_DSA_65.sign(pq_sk, d1)); s1[50] ^= 1
r, c = send(sk_relayer, wallet, 0, execute_data(alice, 10**18, b"", pq_pk, bytes(s1)))
results["PQ-3 tampered rejected"] = (not c.is_success) and bal(alice) == 10**18
# PQ-4: signature for a different amount/recipient fails (relayer tries to redirect)
s2 = ML_DSA_65.sign(pq_sk, d1)
r, c = send(sk_relayer, wallet, 0, execute_data(relayer, 2 * 10**18, b"", pq_pk, s2))
results["PQ-4 redirect rejected"] = (not c.is_success)
# PQ-5: another ML-DSA key cannot spend
o_pk, o_sk = ML_DSA_65.keygen()
r, c = send(sk_relayer, wallet, 0, execute_data(alice, 10**18, b"", o_pk, ML_DSA_65.sign(o_sk, d1)))
results["PQ-5 foreign key rejected"] = (not c.is_success)
# PQ-6: rotateKey only via signed execute
r, c = send(sk_relayer, wallet, 0, sel("rotateKey(bytes32)") + encode(["bytes32"], [keccak(o_pk)]))
results["PQ-6 direct rotate rejected"] = (not c.is_success)
rot = sel("rotateKey(bytes32)") + encode(["bytes32"], [keccak(o_pk)])
s3 = ML_DSA_65.sign(pq_sk, digest(wallet, 0, rot, 1))
r, c = send(sk_relayer, wallet, 0, execute_data(wallet, 0, rot, pq_pk, s3))
s4 = ML_DSA_65.sign(o_sk, digest(alice, 10**18, b"", 2))
r, c = send(sk_relayer, wallet, 0, execute_data(alice, 10**18, b"", o_pk, s4))
results["PQ-7 rotated key works"] = c.is_success and bal(alice) == 2 * 10**18
for k, v in results.items(): print(("PASS " if v else "FAIL ") + k)
sys.exit(0 if all(results.values()) else 1)
