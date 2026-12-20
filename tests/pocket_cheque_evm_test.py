#!/usr/bin/env python3
"""Local test of QuantumSafeWallet v2 (offline pocket, cheque serials, expiry,
close delays, fraud bond). No node needed: the compiled bytecode runs on py-evm
(Cancun rules) with the ML-DSA-65 precompile at 0x...0900 simulated by
dilithium-py, and the test moves the block clock forward to cross the real
delays (48 h expiry, 72 h pocket delay, 8 days bond delay / claim window).

    pip install py-evm dilithium-py eth-abi eth-keys
    python3 tests/pocket_cheque_evm_test.py <QuantumSafeWallet.json of version 2>
"""
import json, secrets, sys, os
from eth_abi import encode, decode
from eth_utils import keccak, to_canonical_address, function_signature_to_4byte_selector as sel
from eth_keys import keys
from dilithium_py.ml_dsa import ML_DSA_65
from eth import constants
from eth.chains.base import MiningChain
from eth.db.atomic import AtomicDB
from eth.vm.forks.cancun import CancunVM
from eth.vm.forks.cancun.computation import CancunComputation
from eth.vm.forks.cancun.state import CancunState
from eth.vm.spoof import SpoofTransaction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = json.load(open(sys.argv[1] if len(sys.argv) > 1 else ROOT + "/contracts/build/QuantumSafeWallet.json"))
PRE = to_canonical_address("0x0000000000000000000000000000000000000900")
PK_SIZE, SIG_SIZE = 1952, 3309
H = 3600
DAY = 24 * H
ME, GRACE, PD, BD = 48 * H, 1 * H, 72 * H, 8 * DAY
QDM = 10**18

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
sk_deployer = keys.PrivateKey(secrets.token_bytes(32)); deployer = sk_deployer.public_key.to_canonical_address()
people = {n: to_canonical_address("0x" + c * 20) for n, c in (("alice", "a1"), ("bob", "b2"), ("carol", "c3"), ("dave", "d4"), ("erin", "e5"), ("mallory", "66"))}
T0 = 1_900_000_000
genesis_params = {"coinbase": constants.ZERO_ADDRESS, "difficulty": 0, "gas_limit": 30_000_000,
                  "timestamp": T0, "extra_data": b"", "nonce": b"\x00" * 8, "mix_hash": b"\x00" * 32}
state = {a: {"balance": 10**27, "nonce": 0, "code": b"", "storage": {}} for a in (relayer, deployer)}
chain = Chain.from_genesis(AtomicDB(), genesis_params, state)

def now(): return chain.header.timestamp
def warp(t): chain.set_header_timestamp(t)
bal = lambda a: chain.get_vm().state.get_balance(a)

def revert_reason(comp):
    try:
        data = comp.error.args[0] if comp.error.args else b""
        if isinstance(data, (bytes, bytearray)) and data[:4] == bytes.fromhex("08c379a0"):
            return decode(["string"], data[4:])[0]
        return str(comp.error)
    except Exception:
        return str(comp.error)

def send(sk, to, value, data, gas=8_000_000):
    sender = sk.public_key.to_canonical_address()
    n = chain.get_vm().state.get_nonce(sender)
    tx = chain.get_vm().create_unsigned_transaction(nonce=n, gas_price=10**9, gas=gas, to=to, value=value, data=data).as_signed_transaction(sk, chain_id=CHAIN_ID)
    t = now()
    block, receipt, comp = chain.apply_transaction(tx)
    chain.mine_block()
    warp(t + 5)
    return receipt, comp

def call(to, data):
    tx = SpoofTransaction(chain.get_vm().create_unsigned_transaction(nonce=chain.get_vm().state.get_nonce(relayer), gas_price=0, gas=5_000_000, to=to, value=0, data=data), from_=relayer)
    return chain.get_transaction_result(tx, chain.get_canonical_head())

results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (("  " + detail) if detail else ""))

CHEQUE_T = "(uint256,uint32,uint64,address,uint128,uint64)"
CHEQUE_DOMAIN = keccak(b"Qedem.OfflineCheque.v2")
DOMAIN = keccak(b"OwnershipNetwork.QuantumSafeWallet.v1")
VIEW_T = "(uint32,uint8,uint8,uint64,uint64,bytes32,uint256,uint256,uint256,uint256,uint256,uint256,uint64,uint64,uint64,uint64)"
VIEW_F = ("epoch phase settled closeAt frozenAt deviceTag pocket funded bond claimTotal claims spendable "
          "maxExpiry expiryGrace pocketDelay bondDelay").split()

class Wallet:
    def __init__(self, timing=(ME, GRACE, PD, BD), fund=20 * QDM):
        self.pk, self.sk = ML_DSA_65.keygen()
        code = bytes.fromhex(ART["bytecode"][2:]) + encode(["bytes32", "uint64", "uint64", "uint64", "uint64"], [keccak(self.pk), *timing])
        r, c = send(sk_deployer, b"", 0, code, gas=12_000_000)
        assert c.is_success, revert_reason(c)
        self.addr = c.msg.storage_address
        self.deploy_gas = r.gas_used
        if fund:
            send(sk_deployer, self.addr, fund, b"")
        self.tag = secrets.token_bytes(32)

    def state(self):
        out = call(self.addr, sel("pocketState()"))
        return dict(zip(VIEW_F, decode([VIEW_T], out)[0]))

    def execute(self, to, value, data):
        n = decode(["uint256"], call(self.addr, sel("nonce()")))[0]
        msg = keccak(encode(["bytes32", "uint256", "address", "uint256", "address", "uint256", "bytes32"], [DOMAIN, CHAIN_ID, self.addr, n, to, value, keccak(data)]))
        sig = ML_DSA_65.sign(self.sk, msg)
        d = sel("execute(address,uint256,bytes,bytes,bytes)") + encode(["address", "uint256", "bytes", "bytes", "bytes"], [to, value, data, self.pk, sig])
        return send(sk_relayer, self.addr, 0, d)

    def self_call(self, sig, types=(), args=()):
        return self.execute(self.addr, 0, sel(sig) + (encode(list(types), list(args)) if types else b""))

    def fund_pocket(self, pocket, bond, tag=None):
        return self.self_call("fundPocket(uint128,uint128,bytes32)", ["uint128", "uint128", "bytes32"], [pocket, bond, tag or self.tag])

    def cheque(self, epoch, serial, to, amount, expiry, chain_id=CHAIN_ID, sign_as=None, sk=None, pk=None):
        c = (chain_id, epoch, serial, to, amount, expiry)
        d = keccak(encode(["bytes32", "uint256", "address", "uint32", "uint64", "address", "uint128", "uint64"], [CHEQUE_DOMAIN, chain_id, sign_as or self.addr, epoch, serial, to, amount, expiry]))
        return c, d, (pk or self.pk), ML_DSA_65.sign(sk or self.sk, d)

    def cash(self, ch, sender=None):
        c, d, pk, sig = ch
        data = sel(f"cash({CHEQUE_T},bytes,bytes)") + encode([CHEQUE_T, "bytes", "bytes"], [c, pk, sig])
        r, comp = send(sender or sk_relayer, self.addr, 0, data)
        res = decode(["uint8"], comp.output)[0] if comp.is_success else None
        return r, comp, res

def ok(c): return c.is_success
def why(c): return "" if c.is_success else revert_reason(c)

# ── Deployment ────────────────────────────────────────────────────────────────
pk_tmp, _ = ML_DSA_65.keygen()
bad = bytes.fromhex(ART["bytecode"][2:]) + encode(["bytes32", "uint64", "uint64", "uint64", "uint64"], [keccak(pk_tmp), ME, GRACE, ME + GRACE, BD])
r, c = send(sk_deployer, b"", 0, bad, gas=12_000_000)
check("P-01 a pocket delay not longer than expiry + grace is refused at creation", not ok(c) and why(c) == "bad timing", why(c))

w = Wallet()
print("deployed v2 wallet 0x" + w.addr.hex(), "deploy gas", w.deploy_gas)
d_contract = call(w.addr, sel(f"chequeDigest({CHEQUE_T})") + encode([CHEQUE_T], [(CHAIN_ID, 1, 7, people["alice"], 3, 12345)]))
d_local = keccak(encode(["bytes32", "uint256", "address", "uint32", "uint64", "address", "uint128", "uint64"], [CHEQUE_DOMAIN, CHAIN_ID, w.addr, 1, 7, people["alice"], 3, 12345]))
check("P-02 the cheque digest computed off chain equals the contract's", d_contract == d_local)

# ── Pocket: only the owner, only through execute ─────────────────────────────
r, c = send(sk_relayer, w.addr, 0, sel("fundPocket(uint128,uint128,bytes32)") + encode(["uint128", "uint128", "bytes32"], [QDM, QDM, w.tag]))
check("P-03 fundPocket called directly (not via an ML-DSA-signed execute) is refused", not ok(c) and why(c) == "only via execute", why(c))
r, c = w.fund_pocket(10 * QDM, 5 * QDM)
s = w.state()
check("P-04 owner locks 10 QDM pocket + 5 QDM bond: epoch 1, open", ok(c) and s["epoch"] == 1 and s["phase"] == 1 and s["pocket"] == 10 * QDM and s["bond"] == 5 * QDM and s["spendable"] == 5 * QDM, f"{s['pocket']} {s['bond']} {s['spendable']}")

# ── Honest cheque survives the payer emptying the vault online ───────────────
t_sign = now()
honest = w.cheque(1, 1, people["alice"], 3 * QDM, t_sign + ME - 600)
r, c = w.execute(people["mallory"], 20 * QDM, b"")
check("P-05 the owner cannot spend the locked pocket/bond with execute", not ok(c) and why(c) == "locked for offline cheques", why(c))
r, c = w.execute(people["mallory"], 5 * QDM, b"")
check("P-06 the owner empties the vault online (all 5 spendable QDM)", ok(c) and w.state()["spendable"] == 0)
a0 = bal(people["alice"])
r, c, res = w.cash(honest)
check("P-07 TEST 1: the honest cheque still pays from the pocket after the vault was emptied", ok(c) and res == 1 and bal(people["alice"]) - a0 == 3 * QDM, f"gas {r.gas_used}")
cash_gas = r.gas_used

r, c, res = w.cash(honest)
check("P-08 TEST 5: replaying the same cheque is refused", not ok(c) and why(c) == "already cashed", why(c))
other_chain = w.cheque(1, 2, people["alice"], QDM, now() + H, chain_id=1618033)
r, c, res = w.cash(other_chain)
check("P-09 TEST 5: a cheque for another chain id (1618033, mainnet) is refused", not ok(c) and why(c) == "wrong chain", why(c))
w2 = Wallet()
w2.fund_pocket(5 * QDM, 2 * QDM)
foreign = w.cheque(1, 3, people["alice"], QDM, now() + H, sign_as=w2.addr)  # signed for w2's address
r, c, res = w.cash(foreign)
check("P-10 a cheque signed for another wallet address is refused (signature does not match)", not ok(c) and why(c) == "invalid post-quantum signature", why(c))
cc, dd, pk, sig = w.cheque(1, 4, people["bob"], QDM, now() + H)
tampered = ((cc[0], cc[1], cc[2], cc[3], 2 * QDM, cc[5]), dd, pk, sig)
r, c, res = w.cash(tampered)
check("P-11 a cheque with a changed amount is refused", not ok(c) and why(c) == "invalid post-quantum signature", why(c))
pk_x, sk_x = ML_DSA_65.keygen()
stranger = w.cheque(1, 5, people["bob"], QDM, now() + H, sk=sk_x, pk=pk_x)
r, c, res = w.cash(stranger)
check("P-12 a cheque signed by another ML-DSA key is refused", not ok(c) and why(c) == "wrong key", why(c))

# ── Expiry ───────────────────────────────────────────────────────────────────
short = w.cheque(1, 6, people["bob"], QDM, now() + 60)
warp(now() + 120)
r, c, res = w.cash(short)
check("P-13 TEST 3: an expired cheque is refused", not ok(c) and why(c) == "expired", why(c))
r, c, res = w.cash(w.cheque(1, 6, people["bob"], QDM, now() + H))
check("P-14 a serial counts as used only once a cheque on it is paid", ok(c) and res == 1)

# ── Serials in any order ─────────────────────────────────────────────────────
r1 = w.cash(w.cheque(1, 900, people["carol"], QDM, now() + H))
r2 = w.cash(w.cheque(1, 7, people["dave"], QDM, now() + H))
check("P-15 serials are used in any order (900, then 7)", r1[2] == 1 and r2[2] == 1 and w.state()["pocket"] == 4 * QDM, str(w.state()["pocket"]))

# ── Close: delays ────────────────────────────────────────────────────────────
r, c = send(sk_relayer, w.addr, 0, sel("release()"))
check("P-16 TEST 4: release before any close request is refused", not ok(c) and why(c) == "not closing", why(c))
before_close = w.cheque(1, 8, people["erin"], QDM, now() + ME - 600)  # signed while open
r, c = w.self_call("requestClose()")
close_at = w.state()["closeAt"]
check("P-17 the owner asks to close the pocket", ok(c) and w.state()["phase"] == 2)
r, c = w.fund_pocket(QDM, 0)
check("P-18 no top-up while closing", not ok(c))
warp(close_at + ME - 700)
e0 = bal(people["erin"])
r, c, res = w.cash(before_close)
check("P-19 a cheque signed before the close request still pays during closing", ok(c) and res == 1 and bal(people["erin"]) - e0 == QDM)
warp(close_at + PD - 30)
r, c = send(sk_relayer, w.addr, 0, sel("release()"))
check("P-20 TEST 4: early withdrawal (30 s before the 72 h pocket delay) is refused", not ok(c) and why(c) == "too early", why(c))
r, c = w.execute(people["mallory"], QDM, b"")
check("P-21 TEST 4: execute still cannot take the pocket while closing", not ok(c))
warp(close_at + PD + 5)
r, c = send(sk_relayer, w.addr, 0, sel("release()"))
s = w.state()
check("P-22 after 72 h the pocket returns to the vault; the bond stays", ok(c) and s["pocket"] == 0 and s["bond"] == 5 * QDM and s["spendable"] == 3 * QDM, f"{s}")
r, c = send(sk_relayer, w.addr, 0, sel("release()"))
check("P-23 the bond cannot leave before 8 days", not ok(c) and why(c) == "too early", why(c))
warp(close_at + BD + 5)
r, c = send(sk_relayer, w.addr, 0, sel("release()"))
s = w.state()
check("P-24 after 8 days the bond returns; the pocket is idle", ok(c) and s["bond"] == 0 and s["phase"] == 0 and s["spendable"] == 8 * QDM, f"{s['spendable']}")
r, c, res = w.cash(w.cheque(1, 10, people["bob"], QDM, close_at + ME))
check("P-25 a cheque of the finished pocket that expires within the rule is long dead (expired)", not ok(c) and why(c) == "expired", why(c))
r, c = w.fund_pocket(2 * QDM, QDM)
check("P-26 a new pocket opens as epoch 2", ok(c) and w.state()["epoch"] == 2)
r, c, res = w.cash(w.cheque(1, 11, people["bob"], QDM, now() + H))
check("P-27 a cheque signed on pocket 1 after it closed is proof of fraud (claim on the current bond)", ok(c) and res == 4 and w.state()["frozenAt"] > 0)

# ── TEST 2: two cheques on one serial ────────────────────────────────────────
v = Wallet()
v.fund_pocket(10 * QDM, 5 * QDM)
t = now()
first = v.cheque(1, 1, people["bob"], 4 * QDM, t + ME - 600)
second = v.cheque(1, 1, people["carol"], 3 * QDM, t + ME - 600)  # same serial: only a tampered app does this
b0, c0 = bal(people["bob"]), bal(people["carol"])
r, c, res = v.cash(first)
check("P-28 TEST 2: the first cheque on serial 1 is paid from the pocket", ok(c) and res == 1 and bal(people["bob"]) - b0 == 4 * QDM)
r, c, res = v.cash(second)
s = v.state()
check("P-29 TEST 2: the second cheque on serial 1 is proof of fraud: a claim, pocket frozen", ok(c) and res == 2 and s["frozenAt"] > 0 and s["claims"] == 1 and s["claimTotal"] == 3 * QDM, f"res {res}")
r, c, res = v.cash(second)
check("P-30 the same claim cannot be filed twice", not ok(c) and why(c) == "already claimed", why(c))
r, c = v.fund_pocket(QDM, QDM)
r2, c2 = v.self_call("requestClose()")
r3, c3 = send(sk_relayer, v.addr, 0, sel("release()"))
check("P-31 a frozen pocket cannot be topped up, closed or released", not ok(c) and not ok(c2) and not ok(c3), f"{why(c)} / {why(c2)} / {why(c3)}")
r, c = v.self_call("rotateKey(bytes32)", ["bytes32"], [keccak(b"new")])
check("P-32 the key cannot be rotated while claims are open", not ok(c))
d0 = bal(people["dave"])
r, c, res = v.cash(v.cheque(1, 2, people["dave"], 2 * QDM, now() + H))
check("P-33 an honest cheque on another serial still pays from the pocket while frozen", ok(c) and res == 1 and bal(people["dave"]) - d0 == 2 * QDM)
r, c = send(sk_relayer, v.addr, 0, sel("settle()"))
check("P-34 settling before the claim window ends is refused", not ok(c) and why(c) == "claims still open", why(c))
frozen_at = v.state()["frozenAt"]
warp(frozen_at + BD + 5)
r, c, res = v.cash(v.cheque(1, 1, people["erin"], QDM, now() + H))
check("P-35 a claim after the window is refused", not ok(c) and why(c) == "claims closed", why(c))
spend0 = v.state()["spendable"]
r, c = send(sk_relayer, v.addr, 0, sel("settle()"))
s = v.state()
check("P-36 after 8 days the claims (3) fit in the bond (5): paid in full; rest of bond + pocket back to the vault",
      ok(c) and s["settled"] == 1 and s["spendable"] == spend0 + 2 * QDM + 4 * QDM, f"spendable {spend0} -> {s['spendable']}")
r, c = send(sk_relayer, v.addr, 0, sel("payClaim(uint256)") + encode(["uint256"], [0]))
check("P-37 TEST 2: the second receiver is paid 3 QDM from the bond", ok(c) and bal(people["carol"]) - c0 == 3 * QDM)
r, c = send(sk_relayer, v.addr, 0, sel("payClaim(uint256)") + encode(["uint256"], [0]))
check("P-38 a claim is paid only once", not ok(c) and why(c) == "already paid", why(c))
r, c = v.fund_pocket(QDM, QDM)
check("P-39 the pocket stays frozen for good: no new pocket after settlement", not ok(c) and v.state()["epoch"] == 1, why(c))

# ── More signed than the pocket holds ────────────────────────────────────────
o = Wallet()
o.fund_pocket(5 * QDM, 3 * QDM)
r1 = o.cash(o.cheque(1, 1, people["bob"], 4 * QDM, now() + H))
r2 = o.cash(o.cheque(1, 2, people["carol"], 4 * QDM, now() + H))
check("P-40 cheques over the pocket (4 + 4 > 5): the first pays, the second is a claim", r1[2] == 1 and r2[2] == 3 and o.state()["frozenAt"] > 0, f"{r1[2]} {r2[2]}")

# ── A cheque that outlives the close request ─────────────────────────────────
l = Wallet()
l.fund_pocket(5 * QDM, 3 * QDM)
l.self_call("requestClose()")
ca = l.state()["closeAt"]
r, c, res = l.cash(l.cheque(1, 1, people["bob"], QDM, ca + ME + GRACE + 60))
check("P-41 a cheque expiring after close + 48 h + 1 h (signed after the close) is a claim", ok(c) and res == 4)
r, c = send(sk_relayer, l.addr, 0, sel("release()"))
check("P-42 and it stops the release", not ok(c) and why(c) == "frozen", why(c))

# ── Flooding: claims beyond the bond ─────────────────────────────────────────
f = Wallet()
f.fund_pocket(2 * QDM, 3 * QDM)
f.cash(f.cheque(1, 1, people["bob"], 2 * QDM, now() + H))
r1 = f.cash(f.cheque(1, 1, people["carol"], 2 * QDM, now() + H))   # victim
r2 = f.cash(f.cheque(1, 1, people["mallory"], 2 * QDM, now() + H)) # the cheater's own claim
check("P-43 two claims (2 + 2) against a 3 QDM bond", r1[2] == 2 and r2[2] == 2 and f.state()["claimTotal"] == 4 * QDM)
warp(f.state()["frozenAt"] + BD + 5)
send(sk_relayer, f.addr, 0, sel("settle()"))
s = f.state()
r, c = send(sk_relayer, f.addr, 0, sel("payClaim(uint256)") + encode(["uint256"], [1]))
check("P-44 claims over the bond: nobody is paid from it and the bond stays locked for ever", s["settled"] == 2 and not ok(c) and why(c) == "not payable", f"settled {s['settled']}")
r, c = f.execute(people["mallory"], s["spendable"] + 1, b"")
check("P-45 the forfeited bond cannot be spent by the owner", s["spendable"] == bal(f.addr) - 3 * QDM and not ok(c) and why(c) == "locked for offline cheques", why(c))
r, c = f.self_call("rotateKey(bytes32)", ["bytes32"], [keccak(b"new")])
check("P-46 after settlement the key can be rotated", ok(c), why(c))

passed = sum(1 for _, p in results if p)
print(f"\n{passed}/{len(results)} passed; cash() gas {cash_gas}; deploy gas {w.deploy_gas}")
sys.exit(0 if passed == len(results) else 1)
