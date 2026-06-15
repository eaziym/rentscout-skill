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
`--query` (free-text ranking), `--limit`. Add `--json` for machine output;
each result carries `id` (needed by the settlement skill), `rent_sgd`,
`room_type`, `area`, `distance_km`, `summary` (one-line English), `body` (full
original post text), `url`, a cover `image` URL, and `images` (all photos for
the listing, in order, as public Supabase Storage URLs).

**Agent guidance:** translate the user's request into flags, run with `--json`,
then summarise the top results in the user's language. The `id` field is the
listing id to pass to settlement. **Render the `images` and lean on `body` /
`summary` rather than the XHS `url`** — that link usually requires being logged
in and often 404s, so the mirrored images and the returned post text are the
reliable content for the user. Note `body` is the raw post and may include
user-posted contact details; surface it on request rather than dumping it for
every result.

The image URLs are public, CORS-open, inline JPEGs — embed them directly with
`![](url)`. Only download to a local path if your client sandboxes messages and
can't render remote images (some chat UIs do); the skill itself never writes
files, so that download is a client-side presentation step, not part of search.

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
