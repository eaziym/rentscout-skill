<p align="center">
  <img src="assets/logo.png" width="120" alt="RentScout logo">
</p>

<h1 align="center">RentScout</h1>

<p align="center">
  A Skill-to-Agent dual cascade for Singapore rentals:<br>
  <b>discover</b> real listings, then <b>settle</b> the deposit on Pharos.
</p>

---

Renting in Singapore means scrubbing hundreds of Xiaohongshu (Little Red Book)
and PropertyGuru posts — mostly in Chinese, prices hidden behind「私聊」, no map,
no structured fields. RentScout turns that into two composable agent skills.

- **Discovery skill** (`scripts/search_rentals.py`) — read-only search over
  ~2,000 listings that have already been ingested, LLM-structured (rent, room
  type, area, availability, amenities), geocoded against Singapore's OneMap, and
  embedded for semantic ranking. One HTTPS call, no keys, no setup.
- **Settlement skill** (`scripts/settle_deposit.py`) — builds the on-chain
  transaction that escrows a rental deposit on **Pharos** via
  [`RentalEscrow.sol`](pharos/RentalEscrow.sol). Dry-run by default; reads no
  keys, broadcasts nothing.

An agent composes them: *find a 1b1b near NUS under S$2k → confirm with the
user → escrow the deposit on Pharos.*

## Live demo

A conversational agent already runs on this data: **https://xhs.shiyao.dev**
Try「靠近NUS、可养宠物的1b1b，预算2000以内」.

## Quickstart

```bash
git clone https://github.com/eaziym/rentscout-skill
cd rentscout-skill

# Discovery — pet-friendly, near NUS, under S$2000
python3 scripts/search_rentals.py --near-nus --pet-friendly --max-rent 2000 --limit 5

# ...or as a ready-made comparison table for the agent to enrich
python3 scripts/search_rentals.py --near nus --room common --max-rent 1300 --format md

# Settlement — verify crypto primitives, then build a deposit tx (dry run)
python3 scripts/settle_deposit.py --selftest
python3 scripts/settle_deposit.py --listing <id-from-search> \
    --landlord 0x<landlord> --amount 2.5 --chain-id <pharos-chain-id>
```

No dependencies — both scripts are pure Python standard library.

## Why this shape (the "dual cascade")

The hackathon's framing is *skills first, agents second*: build reusable,
production-grade primitives rather than one-off demos. RentScout deliberately
splits the value chain into two skills with a clean seam — the listing `id`
returned by discovery is exactly the `bytes32` the settlement skill hashes into
the escrow. Either skill is independently useful; together they're an agent.

## Security posture

Designed to pass a security scanner cleanly:

| Concern | RentScout |
| --- | --- |
| Shell execution | none |
| Filesystem writes | none |
| Network access | discovery: one declared HTTPS host (Supabase REST); settlement: none unless `--probe` |
| Secrets | none read; discovery ships the **public** anon key (RLS = SELECT-only) |
| Eval / dynamic code | none |
| Private keys | never read; settlement never signs or broadcasts |

The vendored keccak-256 in the settlement skill self-tests against the standard
empty-string and `"abc"` vectors at runtime (`--selftest`).

## Architecture

```
  user / agent
       │
       ▼
  search_rentals.py ──HTTPS──▶ Supabase RPC `listings`  (~2k geocoded,
       │  (read-only)              LLM-structured SG rental posts)
       │  returns listing id
       ▼
  settle_deposit.py ──builds──▶ EIP-1559 tx → RentalEscrow.deposit(
       (dry-run)                   bytes32 listingId, address landlord)  on Pharos
```

The ingestion pipeline (scraping, extraction, geocoding, embeddings) lives in
the upstream project and is intentionally **out of this skill's trust boundary**
— RentScout only ever reads the published listings API.

## License

MIT — see [LICENSE](LICENSE).
