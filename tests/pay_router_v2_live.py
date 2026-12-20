#!/usr/bin/env python3
"""PaymentRouterV2 on a real Qedem node (local devnet or testnet), through plain JSON-RPC.

Deploys the router and a test token, then a merchant sets 2% cashback and a customer pays in the
native coin and in the token. Checks balances and the Paid event on the real chain.

    python3 tests/pay_router_v2_live.py --rpc http://127.0.0.1:8545 --customer-key-file K1 --merchant-key-file K2
Each key file holds one hex private key. Use throwaway keys only.
"""
import argparse, json, pathlib, sys, time, urllib.request
from eth_account import Account
from eth_abi import encode, decode
from eth_utils import keccak, to_checksum_address, function_signature_to_4byte_selector as sel

ROOT = pathlib.Path(__file__).resolve().parent.parent
art = lambda n: json.loads((ROOT / "contracts" / "build" / n).read_text())
COIN = 10 ** 18


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--customer-key-file", required=True)
    ap.add_argument("--merchant-key-file", required=True)
    ap.add_argument("--router", help="use this deployed PaymentRouterV2 instead of deploying a new one")
    a = ap.parse_args()
    cust = Account.from_key(pathlib.Path(a.customer_key_file).read_text().strip())
    merch = Account.from_key(pathlib.Path(a.merchant_key_file).read_text().strip())

    def rpc(m, p):
        req = urllib.request.Request(a.rpc, json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(),
                                     {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=30))
        if "error" in r:
            raise RuntimeError(r["error"])
        return r["result"]

    chain_id = int(rpc("eth_chainId", []), 16)
    price = int(rpc("eth_gasPrice", []), 16) * 2

    def send(acct, to, data, value=0, gas=1_500_000):
        tx = {"chainId": chain_id, "nonce": int(rpc("eth_getTransactionCount", [acct.address, "pending"]), 16),
              "gasPrice": price, "gas": gas, "to": to, "value": value, "data": data}
        if to is None:
            del tx["to"]
        h = rpc("eth_sendRawTransaction", ["0x" + acct.sign_transaction(tx).raw_transaction.hex()])
        for _ in range(60):
            rc = rpc("eth_getTransactionReceipt", [h])
            if rc:
                return rc
            time.sleep(1)
        raise RuntimeError("not mined: " + h)

    def call(to, data):
        return bytes.fromhex(rpc("eth_call", [{"to": to, "data": "0x" + data.hex()}, "latest"])[2:])

    bal = lambda x: int(rpc("eth_getBalance", [x, "latest"]), 16)
    tbal = lambda t, x: decode(["uint256"], call(t, sel("balanceOf(address)") + encode(["address"], [x])))[0]
    R = {}

    if a.router:
        router = to_checksum_address(a.router)
        code = rpc("eth_getCode", [router, "latest"])
        rc = {"status": "0x1" if code[2:] == art("PaymentRouterV2.json")["deployedBytecode"][2:] else "0x0"}
    else:
        rc = send(cust, None, "0x" + art("PaymentRouterV2.json")["bytecode"][2:])
        router = to_checksum_address(rc["contractAddress"])
    rc2 = send(cust, None, art("QedemToken.json")["bytecode"] + encode(["string", "string", "uint256", "address"],
                                                                      ["Router Test Token", "RTT", 1000 * COIN, cust.address]).hex())
    tok = to_checksum_address(rc2["contractAddress"])
    R["LIVE-V2-01 router code matches the build (or deploys) and a test token deploys"] = rc["status"] == "0x1" and rc2["status"] == "0x1"
    print("chain", chain_id, "router", router, "token", tok)

    rc = send(merch, router, "0x" + (sel("setCashback(uint16)") + encode(["uint16"], [200])).hex(), gas=100_000)
    inv = keccak(text=f"live-{time.time()}")
    b_m = bal(merch.address)
    rc = send(cust, router, "0x" + (sel("payNative(address,bytes32,uint64,uint16)") +
                                    encode(["address", "bytes32", "uint64", "uint16"], [merch.address, inv, 0, 200])).hex(),
              value=COIN, gas=200_000)
    paid_topic = "0x" + keccak(text="Paid(address,bytes32,address,address,uint256,uint256)").hex()
    lg = [l for l in rc["logs"] if l["topics"][0] == paid_topic]
    cb = decode(["address", "uint256", "uint256"], bytes.fromhex(lg[0]["data"][2:]))[2] if lg else None
    R["LIVE-V2-02 pay 1 QDM with 2% cashback: merchant +0.98, event cashback 0.02, router 0"] = rc["status"] == "0x1" \
        and bal(merch.address) - b_m == 98 * COIN // 100 and cb == 2 * COIN // 100 and bal(router) == 0
    print("native pay gas", int(rc["gasUsed"], 16))

    send(cust, tok, "0x" + (sel("approve(address,uint256)") + encode(["address", "uint256"], [router, 100 * COIN])).hex(), gas=100_000)
    rc = send(cust, router, "0x" + (sel("payToken(address,address,bytes32,uint256,uint64,uint16)") +
                                    encode(["address", "address", "bytes32", "uint256", "uint64", "uint16"],
                                           [tok, merch.address, inv, 100 * COIN, 0, 200])).hex(), gas=250_000)
    R["LIVE-V2-03 pay 100 tokens with 2% cashback: merchant +98, customer -98"] = rc["status"] == "0x1" \
        and tbal(tok, merch.address) == 98 * COIN and tbal(tok, cust.address) == 902 * COIN and tbal(tok, router) == 0
    print("token pay gas", int(rc["gasUsed"], 16))

    rc = send(cust, router, "0x" + (sel("payNative(address,bytes32,uint64,uint16)") +
                                    encode(["address", "bytes32", "uint64", "uint16"], [merch.address, inv, 0, 200])).hex(),
              value=COIN, gas=200_000)
    R["LIVE-V2-04 the same payment again is refused on the real chain"] = rc["status"] == "0x0"

    for k, v in R.items():
        print(("PASS  " if v else "FAIL  ") + k)
    print(f"{sum(R.values())}/{len(R)} passed")
    return 0 if all(R.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
