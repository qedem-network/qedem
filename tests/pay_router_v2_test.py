#!/usr/bin/env python3
"""PaymentRouterV2: native coin or ERC-20 checkout with merchant-funded cashback.

No node needed: runs the compiled contract on py-evm (Cancun rules).

    pip install py-evm eth-abi eth-keys
    python3 tests/pay_router_v2_test.py
"""
import json, os, secrets, sys
from eth_abi import encode, decode
from eth_utils import keccak, function_signature_to_4byte_selector as sel
from eth_keys import keys
from eth import constants
from eth.chains.base import MiningChain
from eth.db.atomic import AtomicDB
from eth.vm.forks.cancun import CancunVM
from eth.vm.spoof import SpoofTransaction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
art = lambda p: json.load(open(os.path.join(ROOT, "contracts", "build", p)))
ROUTER, ERC20, NORET, FEE = art("PaymentRouterV2.json"), art("QedemToken.json"), art("test/NoReturnToken.json"), art("test/FeeToken.json")
CHAIN_ID, COIN, GP = 16180339, 10 ** 18, 10 ** 9
Chain = MiningChain.configure(__name__="PayV2", vm_configuration=((0, CancunVM),), chain_id=CHAIN_ID)

sk_dep, sk_cust, sk_att, sk_merch = (keys.PrivateKey(secrets.token_bytes(32)) for _ in range(4))
addr = lambda sk: sk.public_key.to_canonical_address()
cust, att, merch = addr(sk_cust), addr(sk_att), addr(sk_merch)
genesis = {"coinbase": constants.ZERO_ADDRESS, "difficulty": 0, "gas_limit": 30_000_000, "timestamp": 1_800_000_000,
           "extra_data": b"", "nonce": b"\x00" * 8, "mix_hash": b"\x00" * 32}
chain = Chain.from_genesis(AtomicDB(), genesis, {addr(k): {"balance": 1000 * COIN, "nonce": 0, "code": b"", "storage": {}}
                                                  for k in (sk_dep, sk_cust, sk_att, sk_merch)})
bal = lambda a: chain.get_vm().state.get_balance(a)


def send(sk, to, value, data, gas=600_000):
    vm = chain.get_vm()
    tx = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(addr(sk)), gas_price=GP, gas=gas, to=to, value=value,
                                        data=data).as_signed_transaction(sk, chain_id=CHAIN_ID)
    _, receipt, comp = chain.apply_transaction(tx)
    chain.mine_block()
    return receipt, comp


def call(to, data):
    vm = chain.get_vm()
    t = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(cust), gas_price=0, gas=200_000, to=to, value=0, data=data)
    return chain.get_transaction_result(SpoofTransaction(t, from_=cust), chain.get_canonical_head())


def deploy(a, types=(), args=()):
    _, c = send(sk_dep, b"", 0, bytes.fromhex(a["bytecode"][2:]) + (encode(list(types), list(args)) if types else b""), gas=3_000_000)
    assert c.is_success, c.error
    return c.msg.storage_address


def fn(sig, types, args):
    return sel(sig) + encode(types, args)


def err(comp, name):
    """True if the call reverted with the custom error `name()`."""
    return (not comp.is_success) and bytes(comp.output[:4]) == keccak(text=name + "()")[:4]


router = deploy(ROUTER)
tok = deploy(ERC20, ("string", "string", "uint256", "address"), ("Test Dollar", "TUSD", 1_000_000 * COIN, cust))
noret = deploy(NORET, ("address", "uint256"), (cust, 1_000_000 * COIN))
feetok = deploy(FEE, ("address", "uint256"), (cust, 1_000_000 * COIN))
inv = lambda s: keccak(text=s)
pay_native = lambda m, i, mn=0, exp=0: fn("payNative(address,bytes32,uint64,uint16)", ["address", "bytes32", "uint64", "uint16"], [m, i, exp, mn])
pay_token = lambda t, m, i, amt, mn=0, exp=0: fn("payToken(address,address,bytes32,uint256,uint64,uint16)",
                                                ["address", "address", "bytes32", "uint256", "uint64", "uint16"], [t, m, i, amt, exp, mn])
approve = lambda t, sk, amt: send(sk, t, 0, fn("approve(address,uint256)", ["address", "uint256"], [router, amt]))
tbal = lambda t, a: decode(["uint256"], call(t, fn("balanceOf(address)", ["address"], [a])))[0]
is_paid = lambda m, i, t, amt: decode(["bool"], call(router, fn("isPaid(address,bytes32,address,uint256)",
                                                                 ["address", "bytes32", "address", "uint256"], [m, i, t, amt])))[0]
set_cb = lambda sk, bps: send(sk, router, 0, fn("setCashback(uint16)", ["uint16"], [bps]))
cb_of = lambda m: decode(["uint16"], call(router, fn("cashbackBps(address)", ["address"], [m])))[0]
PAID = int.from_bytes(keccak(text="Paid(address,bytes32,address,address,uint256,uint256)"), "big")
NATIVE = b"\x00" * 20
R = {}

# ---- native coin ----
b_m, b_c = bal(merch), bal(cust)
rc, c = send(sk_cust, router, 10 * COIN, pay_native(merch, inv("o1")))
R["V2-01 native, no cashback: merchant gets all 10, router keeps 0"] = c.is_success and bal(merch) - b_m == 10 * COIN \
    and bal(router) == 0 and is_paid(merch, inv("o1"), NATIVE, 10 * COIN)

set_cb(sk_merch, 200)  # 2%
b_m, b_c = bal(merch), bal(cust)
rc, c = send(sk_cust, router, 100 * COIN, pay_native(merch, inv("o2"), 200))
lg = rc.logs[-1] if rc.logs else None
cashback = decode(["address", "uint256", "uint256"], lg.data)[2] if lg else None
R["V2-02 native, 2% cashback: merchant +98, customer pays only 98, event says 2"] = c.is_success \
    and bal(merch) - b_m == 98 * COIN and b_c - bal(cust) == 98 * COIN + rc.gas_used * GP \
    and lg.topics[0] == PAID and cashback == 2 * COIN and bal(router) == 0

_, c = set_cb(sk_merch, 2501)
_, c2 = set_cb(sk_att, 2500)
R["V2-03 cashback over 25% refused; a stranger can only set their own rate"] = err(c, "CashbackTooHigh") and c2.is_success \
    and cb_of(merch) == 200 and cb_of(att) == 2500

set_cb(sk_merch, 100)  # merchant lowers to 1% after the wallet showed 2%
b_c = bal(cust)
rc, c = send(sk_cust, router, 50 * COIN, pay_native(merch, inv("o4"), 200))
R["V2-04 merchant lowered cashback after the quote: payment refused, customer keeps coins"] = \
    err(c, "CashbackBelowQuote") and b_c - bal(cust) == rc.gas_used * GP and not is_paid(merch, inv("o4"), NATIVE, 50 * COIN)
set_cb(sk_merch, 200)

_, c = send(sk_cust, router, 100 * COIN, pay_native(merch, inv("o2"), 200))
R["V2-05 same invoice, same coin and amount twice: refused"] = err(c, "AlreadyPaid")

send(sk_att, router, 1, pay_native(merch, inv("o6")))
_, c = send(sk_cust, router, 5 * COIN, pay_native(merch, inv("o6")))
R["V2-06 a stranger's 1-wei payment does not block the real one"] = c.is_success

ts = chain.get_vm().state.timestamp
_, c = send(sk_cust, router, COIN, pay_native(merch, inv("o7"), 0, ts - 10))
_, c2 = send(sk_cust, router, COIN, pay_native(merch, inv("o7b"), 0, ts + 3600))
R["V2-07 expired invoice refused, valid one accepted"] = err(c, "Expired") and c2.is_success

_, c = send(sk_dep, b"", 0, bytes.fromhex("6005600c60003960056000f360006000fd"), gas=200_000)  # runtime: always revert
rejecter = c.msg.storage_address
b_c = bal(cust)
rc, c = send(sk_cust, router, 2 * COIN, pay_native(rejecter, inv("o8")))
R["V2-08 merchant that cannot receive: whole payment reverts, nothing lost"] = err(c, "TransferFailed") \
    and b_c - bal(cust) == rc.gas_used * GP and bal(router) == 0

_, c = send(sk_cust, router, 0, pay_native(merch, inv("o9")))
_, c2 = send(sk_cust, router, COIN, pay_native(NATIVE, inv("o9")))
R["V2-09 zero amount and zero merchant refused"] = err(c, "ZeroAmount") and err(c2, "ZeroMerchant")

# ---- ERC-20 tokens ----
approve(tok, sk_cust, 100 * COIN)
b_m, b_c = tbal(tok, merch), tbal(tok, cust)
rc, c = send(sk_cust, router, 0, pay_token(tok, merch, inv("t1"), 100 * COIN, 200))
R["V2-10 token with 2% cashback: merchant +98, customer -98, router holds 0"] = c.is_success \
    and tbal(tok, merch) - b_m == 98 * COIN and b_c - tbal(tok, cust) == 98 * COIN and tbal(tok, router) == 0 \
    and is_paid(merch, inv("t1"), tok, 100 * COIN)

approve(tok, sk_cust, 100 * COIN)
_, c = send(sk_cust, router, 0, pay_token(tok, merch, inv("t1"), 100 * COIN, 200))
R["V2-11 same token invoice twice: refused"] = err(c, "AlreadyPaid")

approve(noret, sk_cust, 100 * COIN)
_, c = send(sk_cust, router, 0, pay_token(noret, merch, inv("t1"), 100 * COIN))
R["V2-12 old-style token without a return value works; same invoice in another token is a separate payment"] = \
    c.is_success and tbal(noret, merch) == 98 * COIN and is_paid(merch, inv("t1"), noret, 100 * COIN)

approve(feetok, sk_cust, 100 * COIN)
b_c = tbal(feetok, cust)
_, c = send(sk_cust, router, 0, pay_token(feetok, merch, inv("t3"), 100 * COIN))
R["V2-13 token that takes a fee on transfer: refused, nothing moves"] = err(c, "TokenTookAFee") \
    and tbal(feetok, cust) == b_c and not is_paid(merch, inv("t3"), feetok, 100 * COIN)

approve(tok, sk_cust, 10 * COIN)
_, c = send(sk_cust, router, 0, pay_token(tok, merch, inv("t4"), 100 * COIN))
R["V2-14 not enough allowance: refused and not recorded as paid"] = err(c, "TransferFailed") \
    and not is_paid(merch, inv("t4"), tok, 100 * COIN)

_, c = send(sk_cust, router, 0, pay_token(att, merch, inv("t5"), COIN))
R["V2-15 an address with no code as the token: refused"] = err(c, "NotAToken")

# ---- refunds ----
b_c = bal(cust)
_, c = send(sk_merch, router, 98 * COIN, fn("refund(address,bytes32,address,uint256)", ["address", "bytes32", "address", "uint256"],
                                           [NATIVE, inv("o2"), cust, 98 * COIN]))
_, c2 = send(sk_merch, router, COIN, fn("refund(address,bytes32,address,uint256)", ["address", "bytes32", "address", "uint256"],
                                        [NATIVE, inv("o2"), cust, 2 * COIN]))
send(sk_merch, tok, 0, fn("approve(address,uint256)", ["address", "uint256"], [router, 98 * COIN]))
b_t = tbal(tok, cust)
_, c3 = send(sk_merch, router, 0, fn("refund(address,bytes32,address,uint256)", ["address", "bytes32", "address", "uint256"],
                                     [tok, inv("t1"), cust, 98 * COIN]))
R["V2-16 refunds in coin and token reach the customer; wrong value refused"] = c.is_success and bal(cust) - b_c == 98 * COIN \
    and err(c2, "WrongValue") and c3.is_success and tbal(tok, cust) - b_t == 98 * COIN

# ---- custody and control ----
R["V2-17 router holds no coins and no tokens after everything"] = bal(router) == 0 and all(tbal(t, router) == 0 for t in (tok, noret, feetok))
names = sorted(x["name"] for x in ROUTER["abi"] if x["type"] == "function")
R["V2-18 no owner, pause, block-list, withdraw or upgrade functions exist"] = names == sorted(
    ["MAX_CASHBACK_BPS", "NATIVE", "cashbackBps", "isPaid", "paid", "payNative", "payToken", "quote", "refund", "setCashback"])

w = max(len(k) for k in R)
for k, v in R.items():
    print(("PASS  " if v else "FAIL  ") + k)
ok = sum(R.values())
print(f"{ok}/{len(R)} passed")
sys.exit(0 if ok == len(R) else 1)
