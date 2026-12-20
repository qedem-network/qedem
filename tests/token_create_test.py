#!/usr/bin/env python3
"""Test of the "Create a token" page and contracts/QedemToken.sol. No node needed.

Runs the real compiled QedemToken on py-evm (Cancun rules), with the ML-DSA-65
precompile at 0x...0900 simulated by dilithium-py, and checks:

  TOK-01  the page's call data is exactly the bytecode plus Solidity's ABI
          encoding of (name, symbol, supply, recipient)   [needs --page-cases]
  TOK-02  deploying that data creates the token: name, symbol, 18 decimals,
          the whole supply at the recipient, one Transfer from address zero
  TOK-03  transfer works; overspending and sending to address zero revert
  TOK-04  approve / transferFrom work; an unlimited allowance is not used up;
          spending above the allowance reverts
  TOK-05  no admin: the contract exposes only the ERC-20 functions
          (no mint, owner, pause, blacklist, upgrade)
  TOK-06  the constructor refuses an empty or 65-byte name, a 12-byte symbol,
          a zero supply and the zero recipient
  TOK-07  a QuantumSafeWallet can hold the token; it moves only with a valid
          ML-DSA-65 signature, and a forged signature moves nothing
  TOK-09  the factory refuses the symbols of well-known coins (QDM, USDC,
          USDT, ETH, BTC...) in any letter case
  TOK-08  QedemTokenFactory: the exact fee creates the token for the caller and
          goes straight to the fee recipient; a wrong fee, or a recipient that
          refuses money, creates nothing; fee 0 is free; no admin functions

    pip install py-evm dilithium-py eth-abi eth-keys eth-utils
    python3 tests/token_create_test.py [--page-cases tok-cases.json]

--page-cases is the JSON the headless-browser harness writes after clicking
"Create token" on site/qedem/create.html with a mock wallet.
"""
import argparse, json, os, secrets, sys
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
TOKEN = json.load(open(os.path.join(ROOT, "contracts", "build", "QedemToken.json")))
VAULT = json.load(open(os.path.join(ROOT, "contracts", "build", "QuantumSafeWallet.json")))
FACTORY = json.load(open(os.path.join(ROOT, "contracts", "build", "QedemTokenFactory.json")))
PRE = to_canonical_address("0x0000000000000000000000000000000000000900")
PK_SIZE, SIG_SIZE = 1952, 3309
CHAIN_ID = 16180339
UNIT = 10 ** 18
ZERO = b"\x00" * 20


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


PQVM = CancunVM.configure(_state_class=CancunState.configure(computation_class=PQComputation))
Chain = MiningChain.configure(__name__="QedemChain", vm_configuration=((0, PQVM),), chain_id=CHAIN_ID)

sks = {n: keys.PrivateKey(secrets.token_bytes(32)) for n in ("creator", "bob", "carol", "relayer")}
addr = {n: k.public_key.to_canonical_address() for n, k in sks.items()}
genesis = {"coinbase": constants.ZERO_ADDRESS, "difficulty": 0, "gas_limit": 30_000_000, "timestamp": 1_800_000_000,
           "extra_data": b"", "nonce": b"\x00" * 8, "mix_hash": b"\x00" * 32}
chain = Chain.from_genesis(AtomicDB(), genesis,
                           {a: {"balance": 10 ** 24, "nonce": 0, "code": b"", "storage": {}} for a in addr.values()})


def send(who, to, data, gas=3_000_000, value=0):
    sk = sks[who]
    vm = chain.get_vm()
    tx = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(addr[who]), gas_price=10 ** 9, gas=gas, to=to,
                                        value=value, data=data).as_signed_transaction(sk, chain_id=CHAIN_ID)
    _, receipt, comp = chain.apply_transaction(tx)
    chain.mine_block()
    return receipt, comp


def call(to, sig, types=(), args=(), out=("uint256",)):
    vm = chain.get_vm()
    tx = vm.create_unsigned_transaction(nonce=vm.state.get_nonce(addr["relayer"]), gas_price=0, gas=1_000_000, to=to,
                                        value=0, data=sel(sig) + encode(list(types), list(args)))
    raw = chain.get_transaction_result(SpoofTransaction(tx, from_=addr["relayer"]), chain.get_canonical_head())
    res = decode(list(out), raw)
    return res[0] if len(res) == 1 else res


def deploy_token(data_hex, who="creator"):
    r, c = send(who, b"", bytes.fromhex(data_hex[2:] if data_hex.startswith("0x") else data_hex))
    return (c.msg.storage_address if c.is_success else None), r, c


def ctor_data(name, symbol, supply, recipient):
    return TOKEN["bytecode"] + encode(["string", "string", "uint256", "address"], [name, symbol, supply, recipient]).hex()


results = {}


def check(key, ok, note=""):
    results[key] = results.get(key, True) and bool(ok)
    if not ok:
        print("   detail:", key, note)


ap = argparse.ArgumentParser()
ap.add_argument("--page-cases")
a = ap.parse_args()

# ---- TOK-01 / TOK-02: the page's own transactions -------------------------
PAGE_FROM = to_canonical_address("0x1111111111111111111111111111111111111111")
cases = []
if a.page_cases:
    page = json.load(open(a.page_cases, encoding="utf-8"))
    for c in page["ok"]:
        recipient = to_canonical_address(c["to"]) if c.get("dest") == "other" else PAGE_FROM
        supply = int(c["supply"].replace(",", "")) * UNIT
        expect = ctor_data(c["tokname"].strip(), c["symbol"].strip().upper(), supply, recipient)
        check("TOK-01 page call data equals Solidity ABI encoding", c["data"] == expect, c["symbol"])
        cases.append((c["data"], c["tokname"].strip(), c["symbol"].strip().upper(), supply, recipient))
    check("TOK-01 page blocks every invalid input", all(not b["sent"] for b in page["bad"]) and len(page["bad"]) >= 10)
    check("TOK-01 page adds the Qedem network with chain id 0xf6e473",
          page["added"] and page["added"]["chainId"] == "0xf6e473" and page["added"]["nativeCurrency"]["symbol"] == "QDM")
else:
    print("(no --page-cases: TOK-01 skipped, using locally encoded transactions)")
    for name, sym, sup in [("Olive Grove Points", "OLIVE", 10 ** 6), ("שקל זהב 🪙 Gold", "ZAHAV", 21 * 10 ** 6),
                           ("A" * 64, "ABCDEFGHIJK", 10 ** 15)]:
        cases.append((ctor_data(name, sym, sup * UNIT, addr["creator"]), name, sym, sup * UNIT, addr["creator"]))

first = None
for data, name, sym, supply, recipient in cases:
    token, r, c = deploy_token(data)
    ok = token is not None
    if ok:
        logs = c.get_log_entries()
        ok = (call(token, "name()", out=("string",)) == name and call(token, "symbol()", out=("string",)) == sym
              and call(token, "decimals()", out=("uint8",)) == 18 and call(token, "totalSupply()") == supply
              and call(token, "balanceOf(address)", ["address"], [recipient]) == supply
              and len(logs) == 1 and logs[0][1][0] == int.from_bytes(keccak(b"Transfer(address,address,uint256)"), "big")
              and logs[0][1][1] == 0)
    check("TOK-02 deploy creates the token exactly as asked", ok, f"{sym} gas={r.gas_used}")
    print(f"   deployed {sym}: gas {r.gas_used}")

# A token owned by our test creator, for the behaviour tests.
T, r, _ = deploy_token(ctor_data("Test Token", "TST", 1000 * UNIT, addr["creator"]))
bal = lambda who: call(T, "balanceOf(address)", ["address"], [who])

# ---- TOK-03 transfer -------------------------------------------------------
_, c = send("creator", T, sel("transfer(address,uint256)") + encode(["address", "uint256"], [addr["bob"], 100 * UNIT]))
check("TOK-03 transfer works", c.is_success and bal(addr["bob"]) == 100 * UNIT and bal(addr["creator"]) == 900 * UNIT)
_, c = send("bob", T, sel("transfer(address,uint256)") + encode(["address", "uint256"], [addr["carol"], 101 * UNIT]))
check("TOK-03 overspending reverts", (not c.is_success) and bal(addr["bob"]) == 100 * UNIT)
_, c = send("bob", T, sel("transfer(address,uint256)") + encode(["address", "uint256"], [ZERO, 1]))
check("TOK-03 transfer to zero reverts", not c.is_success)

# ---- TOK-04 approve / transferFrom ----------------------------------------
send("bob", T, sel("approve(address,uint256)") + encode(["address", "uint256"], [addr["carol"], 30 * UNIT]))
tf = lambda frm, to, v: sel("transferFrom(address,address,uint256)") + encode(["address", "address", "uint256"], [frm, to, v])
_, c = send("carol", T, tf(addr["bob"], addr["carol"], 20 * UNIT))
check("TOK-04 transferFrom within allowance", c.is_success and bal(addr["carol"]) == 20 * UNIT
      and call(T, "allowance(address,address)", ["address", "address"], [addr["bob"], addr["carol"]]) == 10 * UNIT)
_, c = send("carol", T, tf(addr["bob"], addr["carol"], 11 * UNIT))
check("TOK-04 above allowance reverts", not c.is_success)
send("creator", T, sel("approve(address,uint256)") + encode(["address", "uint256"], [addr["carol"], 2 ** 256 - 1]))
send("carol", T, tf(addr["creator"], addr["carol"], 5 * UNIT))
check("TOK-04 unlimited allowance is not used up",
      call(T, "allowance(address,address)", ["address", "address"], [addr["creator"], addr["carol"]]) == 2 ** 256 - 1)
check("TOK-04 supply never changes", call(T, "totalSupply()") == 1000 * UNIT)

# ---- TOK-05 no admin functions --------------------------------------------
fns = sorted(f["name"] for f in TOKEN["abi"] if f["type"] == "function")
check("TOK-05 only ERC-20 functions, no admin", fns == sorted(["allowance", "approve", "balanceOf", "decimals", "name",
                                                               "symbol", "totalSupply", "transfer", "transferFrom"]), fns)
for bad in ("mint(address,uint256)", "owner()", "pause()", "burn(uint256)", "transferOwnership(address)"):
    _, c = send("creator", T, sel(bad) + b"\x00" * 64)
    check("TOK-05 only ERC-20 functions, no admin", not c.is_success, bad)

# ---- TOK-06 constructor limits --------------------------------------------
for why, args in [("empty name", ("", "X", 1, addr["creator"])), ("65-byte name", ("A" * 65, "X", 1, addr["creator"])),
                  ("12-byte symbol", ("X", "ABCDEFGHIJKL", 1, addr["creator"])), ("zero supply", ("X", "X", 0, addr["creator"])),
                  ("zero recipient", ("X", "X", 1, ZERO))]:
    t, _, _ = deploy_token(ctor_data(*args))
    check("TOK-06 constructor refuses bad input", t is None, why)

# ---- TOK-07 token held in a quantum-safe vault ----------------------------
pq_pk, pq_sk = ML_DSA_65.keygen()
_, c = send("creator", b"", bytes.fromhex(VAULT["bytecode"][2:]) + encode(["bytes32"], [keccak(pq_pk)]))
vault = c.msg.storage_address
PQT, _, _ = deploy_token(ctor_data("Vault Token", "VLT", 500 * UNIT, vault))
check("TOK-07 supply can go straight to a quantum-safe vault",
      call(PQT, "balanceOf(address)", ["address"], [vault]) == 500 * UNIT)
pay = sel("transfer(address,uint256)") + encode(["address", "uint256"], [addr["bob"], 40 * UNIT])
dg = call(vault, "digest(address,uint256,bytes,uint256)", ["address", "uint256", "bytes", "uint256"], [PQT, 0, pay, 0], out=("bytes32",))
ex = lambda s: sel("execute(address,uint256,bytes,bytes,bytes)") + encode(["address", "uint256", "bytes", "bytes", "bytes"], [PQT, 0, pay, pq_pk, s])
forged = bytearray(ML_DSA_65.sign(pq_sk, dg)); forged[77] ^= 1
_, c = send("relayer", vault, ex(bytes(forged)))
check("TOK-07 forged post-quantum signature moves nothing",
      (not c.is_success) and call(PQT, "balanceOf(address)", ["address"], [vault]) == 500 * UNIT)
_, c = send("relayer", vault, ex(ML_DSA_65.sign(pq_sk, dg)))
check("TOK-07 valid ML-DSA-65 signature moves the token",
      c.is_success and call(PQT, "balanceOf(address)", ["address"], [addr["bob"]]) == 40 * UNIT)
_, c = send("relayer", PQT, sel("transferFrom(address,address,uint256)") + encode(["address", "address", "uint256"], [vault, addr["relayer"], 1]))
check("TOK-07 an ECDSA key cannot take tokens from the vault", not c.is_success)

# ---- TOK-08 factory with a fixed creation fee -----------------------------
FEE, TREASURY = 5 * UNIT, b"w" * 20
balance = lambda a: chain.get_vm().state.get_balance(a)


def new_factory(fee, recipient):
    _, c = send("creator", b"", bytes.fromhex(FACTORY["bytecode"][2:]) + encode(["uint256", "address"], [fee, recipient]))
    return c.msg.storage_address if c.is_success else None


def create(factory, value, name="Fee Token", symbol="FEE", supply=777 * UNIT, who="bob"):
    args = encode(["string", "string", "uint256", "address"], [name, symbol, supply, addr[who]])
    _, c = send(who, factory, sel("create(string,string,uint256,address)") + args, value=value)
    return (to_canonical_address(decode(["address"], c.output)[0]) if c.is_success else None), c


F = new_factory(FEE, TREASURY)
check("TOK-08 factory reports its fee and recipient",
      call(F, "fee()") == FEE and to_canonical_address(call(F, "feeRecipient()", out=("address",))) == TREASURY)
before = balance(TREASURY)
t, c = create(F, FEE)
check("TOK-08 exact fee creates the token for the caller", t is not None and call(t, "balanceOf(address)", ["address"], [addr["bob"]]) == 777 * UNIT
      and call(t, "symbol()", out=("string",)) == "FEE" and call(t, "totalSupply()") == 777 * UNIT)
check("TOK-08 the fee reaches the recipient and the factory keeps nothing",
      balance(TREASURY) - before == FEE and balance(F) == 0)
check("TOK-08 the creation is logged", c.is_success and len(c.get_log_entries()) == 2)
for wrong in (0, FEE - 1, FEE + 1):
    b0 = balance(TREASURY)
    t, c = create(F, wrong)
    check("TOK-08 a wrong fee creates nothing", t is None and balance(TREASURY) == b0, str(wrong))
free = new_factory(0, ZERO)
t, _ = create(free, 0, who="carol")
check("TOK-08 fee 0 is free", t is not None and call(t, "balanceOf(address)", ["address"], [addr["carol"]]) == 777 * UNIT)
t, _ = create(free, 1)
check("TOK-08 fee 0 refuses money", t is None)
check("TOK-08 a fee with no recipient is refused at deploy", new_factory(FEE, ZERO) is None)
refuser = new_factory(FEE, T)  # a QedemToken has no way to receive QDM
t, c = create(refuser, FEE)
check("TOK-08 a recipient that refuses the fee creates nothing", t is None and balance(refuser) == 0)
_, c = send("bob", F, sel("create(string,string,uint256,address)") + encode(["string", "string", "uint256", "address"],
            ["Vault Fee", "VF", 9 * UNIT, vault]), value=FEE)
vt = to_canonical_address(decode(["address"], c.output)[0]) if c.is_success else None
check("TOK-08 the factory can send the supply to a quantum-safe vault",
      vt is not None and call(vt, "balanceOf(address)", ["address"], [vault]) == 9 * UNIT)
fns = sorted(x["name"] for x in FACTORY["abi"] if x["type"] == "function")
check("TOK-08 factory has no admin functions", fns == ["create", "fee", "feeRecipient", "isReserved"], str(fns))
for fake in ("USDT", "usdc", "Qdm", "WETH", "eth", "QEDEM"):
    b0 = balance(TREASURY)
    t, _ = create(F, FEE, name="Totally Real", symbol=fake)
    check("TOK-09 symbols of well-known coins are refused, any case", t is None and balance(TREASURY) == b0, fake)
t, _ = create(F, FEE, name="Fine Coin", symbol="USDX")
check("TOK-09 similar but different symbols are allowed", t is not None)

for k, v in results.items():
    print(("PASS " if v else "FAIL ") + k)
sys.exit(0 if results and all(results.values()) else 1)
