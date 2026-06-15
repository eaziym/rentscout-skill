#!/usr/bin/env python3
"""settle_deposit.py — the RentScout settlement skill (Pharos, stub).

This is the second half of the "Skill-to-Agent Dual Cascade": once the
discovery skill (search_rentals.py) has found a unit, an agent calls this
skill to escrow the rental deposit on-chain on Pharos.

It builds a *real* EIP-1559 transaction that calls a RentalEscrow contract's
`deposit(bytes32 listingId, address landlord)` payable method (see
pharos/RentalEscrow.sol). By default it is a DRY RUN: it prints the fully
formed, unsigned transaction and its calldata, but does NOT sign or broadcast
— signing needs a wallet/secp256k1, which is deliberately out of scope for a
hackathon-safe primitive (no keys are read or required).

  python3 scripts/settle_deposit.py --listing 6a19485c00... \
      --landlord 0xAbc...123 --amount 2.5
  python3 scripts/settle_deposit.py --selftest
  PHAROS_RPC_URL=https://testnet.pharos... python3 scripts/settle_deposit.py ... --probe

Configure via flags or env: PHAROS_RPC_URL, PHAROS_CHAIN_ID,
RENTSCOUT_ESCROW_ADDR.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

MASK = (1 << 64) - 1
_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_ROT = [
    [0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56], [27, 20, 39, 8, 14],
]


def _rol(v: int, n: int) -> int:
    return ((v << n) | (v >> (64 - n))) & MASK


def _keccak_f(A):
    for rnd in range(24):
        C = [A[x][0] ^ A[x][1] ^ A[x][2] ^ A[x][3] ^ A[x][4] for x in range(5)]
        D = [C[(x - 1) % 5] ^ _rol(C[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                A[x][y] ^= D[x]
        B = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                B[y][(2 * x + 3 * y) % 5] = _rol(A[x][y], _ROT[x][y])
        for x in range(5):
            for y in range(5):
                A[x][y] = B[x][y] ^ ((~B[(x + 1) % 5][y]) & B[(x + 2) % 5][y])
        A[0][0] ^= _RC[rnd]
    return A


def keccak256(msg: bytes) -> bytes:
    """Ethereum keccak-256 (pad domain 0x01), pure stdlib."""
    rate = 136
    m = bytearray(msg)
    m.append(0x01)
    while len(m) % rate != 0:
        m.append(0x00)
    m[-1] ^= 0x80
    A = [[0] * 5 for _ in range(5)]
    for off in range(0, len(m), rate):
        for i in range(rate // 8):
            lane = int.from_bytes(m[off + i * 8: off + i * 8 + 8], "little")
            A[i % 5][i // 5] ^= lane
        A = _keccak_f(A)
    out = bytearray()
    i = 0
    while len(out) < 32:
        out += A[i % 5][i // 5].to_bytes(8, "little")
        i += 1
    return bytes(out[:32])


# ---- ABI encoding -----------------------------------------------------------

def selector(signature: str) -> bytes:
    return keccak256(signature.encode())[:4]


def _addr_word(addr: str) -> bytes:
    a = addr.lower().removeprefix("0x")
    if len(a) != 40 or any(c not in "0123456789abcdef" for c in a):
        raise ValueError(f"bad address: {addr!r}")
    return bytes(12) + bytes.fromhex(a)


def encode_deposit(listing_id: str, landlord: str) -> bytes:
    """calldata for deposit(bytes32 listingId, address landlord)."""
    listing32 = keccak256(listing_id.encode())  # deterministic on-chain id
    return selector("deposit(bytes32,address)") + listing32 + _addr_word(landlord)


def build_tx(*, listing_id: str, landlord: str, amount_eth: float,
             escrow: str, chain_id: int, payer: str | None,
             nonce: int = 0, gas: int = 120_000,
             max_fee_gwei: float = 1.5, prio_gwei: float = 1.0) -> dict:
    value = int(round(amount_eth * 1e18))
    tx = {
        "type": "0x2",
        "chainId": hex(chain_id),
        "to": escrow,
        "value": hex(value),
        "data": "0x" + encode_deposit(listing_id, landlord).hex(),
        "gas": hex(gas),
        "maxFeePerGas": hex(int(max_fee_gwei * 1e9)),
        "maxPriorityFeePerGas": hex(int(prio_gwei * 1e9)),
        "nonce": hex(nonce),
    }
    if payer:
        tx["from"] = payer
    return tx


# ---- optional read-only chain probe (never signs/sends) ---------------------

def _rpc(url: str, method: str, params: list):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode()).get("result")


def probe(url: str) -> dict:
    return {"chainId": _rpc(url, "eth_chainId", []),
            "blockNumber": _rpc(url, "eth_blockNumber", [])}


def _selftest() -> int:
    empty = keccak256(b"").hex()
    assert empty == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470", empty
    abc = keccak256(b"abc").hex()
    assert abc == "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45", abc
    sel = selector("deposit(bytes32,address)").hex()
    print(f"keccak256(\"\")  OK\nkeccak256(\"abc\") OK\ndeposit selector = 0x{sel}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="RentScout Pharos deposit settlement (stub)")
    ap.add_argument("--selftest", action="store_true", help="verify the vendored keccak + selector")
    ap.add_argument("--listing", help="listing id from search_rentals (post id)")
    ap.add_argument("--landlord", help="landlord payout address, 0x...")
    ap.add_argument("--amount", type=float, default=1.0, help="deposit amount in PROS")
    ap.add_argument("--payer", help="tenant address, 0x... (optional)")
    ap.add_argument("--escrow", default=os.environ.get("RENTSCOUT_ESCROW_ADDR",
                    "0x000000000000000000000000000000000000dEaD"))
    ap.add_argument("--chain-id", type=int,
                    default=int(os.environ.get("PHAROS_CHAIN_ID", "0")),
                    help="Pharos chain id (set via --chain-id or PHAROS_CHAIN_ID; confirm in Pharos docs)")
    ap.add_argument("--probe", action="store_true", help="read-only eth_chainId/blockNumber via PHAROS_RPC_URL")
    args = ap.parse_args()

    if args.selftest:
        return _selftest()
    if not (args.listing and args.landlord):
        ap.error("--listing and --landlord are required (or use --selftest)")

    tx = build_tx(listing_id=args.listing, landlord=args.landlord, amount_eth=args.amount,
                  escrow=args.escrow, chain_id=args.chain_id, payer=args.payer)

    print("DRY RUN — unsigned transaction (not broadcast):\n")
    print(json.dumps(tx, indent=2))
    if args.chain_id == 0:
        print("\n⚠  chainId is 0 — set --chain-id / PHAROS_CHAIN_ID to the real Pharos network id.", file=sys.stderr)

    rpc_url = os.environ.get("PHAROS_RPC_URL")
    if args.probe and rpc_url:
        try:
            print("\nchain probe:", json.dumps(probe(rpc_url)))
        except Exception as e:  # noqa: BLE001 — probe is best-effort, never fatal
            print(f"\nchain probe failed: {type(e).__name__}: {e}", file=sys.stderr)

    print("\nTo broadcast: sign this tx with the tenant wallet (e.g. web3.py "
          "Account.sign_transaction) and eth_sendRawTransaction. Signing is "
          "intentionally omitted from this skill — no private keys are read.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
