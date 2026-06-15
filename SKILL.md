---
name: rentscout
description: >-
  Search real Singapore rental listings and escrow a deposit on Pharos. Use
  when a user wants to find a room/flat in Singapore (by area, budget, room
  type like 1b1b/master/common, proximity to NUS/NTU, pet-friendly, etc.) or
  wants to lock a rental deposit on-chain once they pick a place. Backed by
  ~2,000 geocoded, LLM-structured listings scraped from Xiaohongshu and
  PropertyGuru.
license: MIT
---

# RentScout

RentScout is a **Skill-to-Agent dual cascade**: a read-only *discovery* skill
that finds listings, and a *settlement* skill that escrows the deposit on
Pharos. An agent composes the two — find a unit, then transact on it.

## Capability 1 — Discovery (`scripts/search_rentals.py`)

Read-only. Queries the public RentScout listings API (a Supabase RPC over
~2,000 geocoded, structured Singapore rental posts) and returns ranked matches.
No keys, no setup — it ships with the public anon key.

Common invocations:

```bash
# pet-friendly, near NUS, under S$2000
python3 scripts/search_rentals.py --near-nus --pet-friendly --max-rent 2000 --limit 5

# a 1b1b in a named area, as JSON for the agent to parse
python3 scripts/search_rentals.py --room 1b1b --area Clementi --json
```

Filters: `--side`, `--room`, `--area`, `--min-rent`, `--max-rent`,
`--pet-friendly`, `--near {nus,ntu,smu,city}` (or `--near-nus`), `--near-km`,
`--query` (free-text ranking), `--limit`. Output: `--format text` (default),
`--format md` (a ready-made comparison table), or `--format json` (= `--json`).
Each result carries `id` (needed by the settlement skill), `rent_sgd`,
`room_type`, `area`, `distance_km`, `available_from`, `gender_pref`,
`utilities_included`, `summary` (one-line English), `body` (full original post
text), `url`, a cover `image` URL, and `images` (all photos, in order, as public
Supabase Storage URLs).

**Agent guidance:** translate the user's request into flags, run with `--json`,
then present in the user's language. The `id` field is the listing id to pass to
settlement.

### Presenting results — the default

Don't dump a flat list. Default to a **ranked comparison table** (it's what
renters actually want), then a short shortlist. Use `--format md` as the
baseline and enrich it:

1. **Comparison table, ≤6 columns** so it doesn't wrap in chat. Recommended:
   `ID | Rent | Place·Type·Avail | Highlights | Watch-outs`. The `--format md`
   table gives you the structured columns; add **Highlights** and **Watch-outs**
   yourself from `body`.
2. **Highlights** = a 1–2 line reconstruction of the post: postal code,
   transport (bus/MRT), flatmate makeup, utilities, facilities. Rewrite
   concisely — **drop any contact details** (WeChat/phone) the body contains.
3. **Watch-outs** = the dealbreakers: gender restriction, landlord-lives-in,
   minimum lease, agent fee, sublet-only, short-term. These decide a listing
   faster than the price does.
4. **Rent**: show `S$X` or "price on request"; never invent a number.
5. **Images as links by default** (`[📷](url)`), since many chat clients sandbox
   remote images into broken boxes. Only embed `![](url)`, or download+attach,
   for a *specific* listing the user asks to see — not for every row.
6. **End with a 2–3 pick shortlist** + one-line rationale each (e.g. cheapest /
   best value / most complete). Turn the list into a decision.
7. **Match the user's language** (the query language), including the table.

The `body` is the real content behind the XHS `url`, which usually requires
login and often 404s — so reconstruct from `body`/`summary` rather than sending
users to the link. The skill never writes files; downloading an image is a
client-side presentation step, not part of search.

## Capability 2 — Settlement (`scripts/settle_deposit.py`)

Builds an EIP-1559 transaction that calls `RentalEscrow.deposit(bytes32
listingId, address landlord)` on Pharos (`pharos/RentalEscrow.sol`). **Dry-run
by default** — it prints the unsigned transaction and calldata; it never reads
a private key or broadcasts. Broadcasting is the host wallet's job.

```bash
# verify the vendored keccak + ABI selector
python3 scripts/settle_deposit.py --selftest

# build the deposit tx for a listing from capability 1
python3 scripts/settle_deposit.py \
    --listing <id-from-search> --landlord 0x<addr> --amount 2.5 \
    --chain-id <pharos-chain-id> --payer 0x<tenant>
```

Set `PHAROS_RPC_URL` + `--probe` to do a read-only `eth_chainId` / block-number
check against the network. Set `PHAROS_CHAIN_ID` / `RENTSCOUT_ESCROW_ADDR` for
the deployed escrow.

**Agent guidance:** only invoke settlement after the user has chosen a specific
listing and provided a landlord payout address and amount. Surface the dry-run
tx for the user to review before any signing happens.

## Security posture

- Discovery is stdlib-only, read-only, single HTTPS host, public anon key
  (RLS-restricted to SELECT). No shell, no filesystem writes, no eval.
- Settlement reads no secrets and broadcasts nothing; it only constructs and
  prints a transaction. The vendored keccak self-tests against known vectors.

See [README.md](README.md) for architecture and the live demo.
