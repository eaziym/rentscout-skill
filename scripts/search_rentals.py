#!/usr/bin/env python3
"""search_rentals.py — the RentScout discovery skill (read-only).

Queries the public RentScout listings API (a Supabase RPC backed by ~2k
geocoded, LLM-structured Singapore rental posts) and returns ranked matches
for a natural-language-ish set of filters.

Security posture (this is deliberate — see README):
  * stdlib only (urllib); no shell, no filesystem writes, no eval.
  * exactly ONE outbound host, the public Supabase REST endpoint, over HTTPS.
  * uses the project's ANON key, which is public by design (RLS allows only
    SELECT on read tables). No secrets are needed or read.

CLI:
  python3 scripts/search_rentals.py --near-nus --room 1b1b --pet-friendly --max-rent 2000
  python3 scripts/search_rentals.py --area Clementi --side supply --limit 5
  python3 scripts/search_rentals.py --query "near NTU master room" --json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.request

# Public by design — same values the live frontend ships to every browser.
SUPABASE_URL = os.environ.get("RENTSCOUT_SUPABASE_URL", "https://zlvwlwapqhlqczooglji.supabase.co")
SUPABASE_ANON_KEY = os.environ.get(
    "RENTSCOUT_SUPABASE_ANON_KEY",
    # anon key: RLS-gated to SELECT-only; safe to publish (it already is, in the SPA).
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Inpsdndsd2FwcWhscWN6b29nbGppIiwicm9sZSI6ImFub24iLCJpYXQiOjE3Nzk5NTA4NzIsImV4cCI6MjA5NTUyNjg3Mn0.aT4EoqnKJc0TZD8nRC3Ng8GJs5WSgrnY16aZSP9EZh8",
)

# A few well-known anchors so an agent can say "near NUS" without geocoding.
ANCHORS = {
    "nus": (1.2966, 103.7764),
    "ntu": (1.3483, 103.6831),
    "smu": (1.2966, 103.8500),
    "city": (1.2840, 103.8510),
}
PET_KEYWORDS = ("pet", "pets", "pet-friendly", "pet friendly", "cat", "dog",
                "宠物", "养猫", "养狗", "可养", "可养宠")


def _haversine_km(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def fetch_listings(side: str | None = "supply", limit: int = 500, order: str = "first_seen") -> list[dict]:
    """Read-only RPC call. Returns a list of flat listing dicts."""
    body = json.dumps({"p_side": side, "p_limit": limit, "p_order": order}).encode()
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/rpc/listings",
        data=body,
        method="POST",
        headers={
            "apikey": SUPABASE_ANON_KEY,
            "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _haystack(row: dict) -> str:
    parts = [row.get("title") or "", row.get("body_snippet") or "", row.get("area") or "",
             row.get("summary_en") or ""]
    for key in ("amenities", "nearby", "tags"):
        v = row.get(key)
        if isinstance(v, list):
            parts.extend(str(x) for x in v)
    return " ".join(parts).lower()


def search(
    *,
    query: str | None = None,
    side: str | None = "supply",
    room_type: str | None = None,
    area: str | None = None,
    min_rent: int | None = None,
    max_rent: int | None = None,
    pet_friendly: bool = False,
    near: tuple[float, float] | None = None,
    near_km: float = 5.0,
    limit: int = 10,
) -> list[dict]:
    rows = fetch_listings(side=side, limit=500)
    scored: list[tuple[float, dict]] = []
    q_terms = [t for t in (query or "").lower().split() if len(t) > 1]

    for row in rows:
        if room_type and (row.get("room_type") or "") != room_type:
            continue
        rent = row.get("rent_sgd")
        if min_rent is not None and (rent is None or rent < min_rent):
            continue
        if max_rent is not None and rent is not None and rent > max_rent:
            continue

        hay = _haystack(row)
        if pet_friendly and not any(k in hay for k in PET_KEYWORDS):
            continue
        if area and area.lower() not in hay:
            continue

        dist = None
        if near is not None:
            lat, lng = row.get("latitude"), row.get("longitude")
            if lat is None or lng is None:
                continue
            dist = _haversine_km(near[0], near[1], lat, lng)
            if dist > near_km:
                continue

        # rank: query-term hits, then proximity, then recency
        score = sum(1.0 for t in q_terms if t in hay)
        if dist is not None:
            score += max(0.0, (near_km - dist) / near_km) * 2.0
        score += min(1.0, (row.get("first_seen_at") or 0) / 1e10) * 0.1
        row = {**row, "_distance_km": round(dist, 2) if dist is not None else None}
        scored.append((score, row))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored[:limit]]


def _image_urls(row: dict) -> list[str]:
    """Public Supabase Storage URLs for a listing's images, in order.

    XHS post URLs frequently 404 for anyone not logged in, so these mirrored
    images are the reliable visual for a result.
    """
    seqs = row.get("images") or []
    return [
        f"{SUPABASE_URL}/storage/v1/object/public/rental-images/{row['id']}/{seq}.jpg"
        for seq in seqs
    ]


def _slim(row: dict) -> dict:
    imgs = _image_urls(row)
    return {
        "id": row.get("id"),
        "title": row.get("title"),
        "rent_sgd": row.get("rent_sgd"),
        "room_type": row.get("room_type"),
        "area": row.get("area"),
        "distance_km": row.get("_distance_km"),
        "available_from": row.get("available_from"),
        "gender_pref": row.get("gender_pref"),               # key watch-out
        "utilities_included": row.get("rent_includes_utilities"),
        "summary": row.get("summary_en"),
        # Full original post text — the XHS url often 404s for logged-out
        # users, so this is the real content behind a dead link. Note it may
        # contain user-posted contact details (WeChat/phone) the structured
        # fields deliberately omit.
        "body": row.get("body_full") or row.get("body_snippet"),
        "url": row.get("url"),
        "image": imgs[0] if imgs else None,  # cover (back-compat)
        "images": imgs,                       # all mirrored images, in order
    }


def _md_table(results: list[dict]) -> str:
    """Deterministic comparison table of structured fields (no LLM).

    A baseline an agent enriches with body-derived 'highlights' / 'watch-outs'
    columns. Photos are links (render even where remote images are sandboxed).
    """
    def cell(v):
        return str(v) if v not in (None, "") else "—"

    head = "| Rent | Place · Type · Avail | Gender | Utilities | ID | Photo |"
    sep = "| --- | --- | --- | --- | --- | --- |"
    lines = [head, sep]
    for r in results:
        rent = f"S${r['rent_sgd']}" if r["rent_sgd"] else "ask"
        dist = f" ({r['distance_km']}km)" if r["distance_km"] is not None else ""
        place = f"{cell(r['room_type'])} · {cell(r['area'])}{dist} · {cell(r['available_from'])}"
        utils = {True: "incl", False: "extra", None: "—"}[r.get("utilities_included")]
        photo = f"[📷]({r['image']})" if r["image"] else "—"
        lines.append(
            f"| {rent} | {place} | {cell(r.get('gender_pref'))} | {utils} | `{r['id']}` | {photo} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="RentScout read-only listing search")
    ap.add_argument("--query", help="free-text terms to rank by")
    ap.add_argument("--side", default="supply", choices=["supply", "demand", "discussion"])
    ap.add_argument("--room", dest="room_type",
                    choices=["master", "common", "studio", "1b1b", "2b2b", "whole_unit", "shared_room"])
    ap.add_argument("--area", help="neighbourhood keyword, e.g. Clementi")
    ap.add_argument("--min-rent", type=int,
                    help="floor (SGD/mo); excludes unpriced listings — a hidden price can't be confirmed to meet it")
    ap.add_argument("--max-rent", type=int,
                    help="cap (SGD/mo); KEEPS unpriced 'price on request' listings — they can't be ruled out (~44%% of supply)")
    ap.add_argument("--pet-friendly", action="store_true")
    ap.add_argument("--near", help="anchor: " + ", ".join(ANCHORS))
    ap.add_argument("--near-nus", action="store_true", help="shortcut for --near nus")
    ap.add_argument("--near-km", type=float, default=5.0)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--format", choices=["text", "md", "json"], default="text",
                    help="text (default), md (comparison table), or json")
    ap.add_argument("--json", action="store_true", help="alias for --format json")
    args = ap.parse_args()
    fmt = "json" if args.json else args.format

    near = None
    anchor = "nus" if args.near_nus else args.near
    if anchor:
        if anchor.lower() not in ANCHORS:
            print(f"unknown anchor {anchor!r}; known: {', '.join(ANCHORS)}", file=sys.stderr)
            return 2
        near = ANCHORS[anchor.lower()]

    results = [_slim(r) for r in search(
        query=args.query, side=args.side, room_type=args.room_type, area=args.area,
        min_rent=args.min_rent, max_rent=args.max_rent, pet_friendly=args.pet_friendly,
        near=near, near_km=args.near_km, limit=args.limit,
    )]

    if fmt == "json":
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print("no matches.")
        return 0
    if fmt == "md":
        print(_md_table(results))
        return 0
    for r in results:
        rent = f"S${r['rent_sgd']}/mo" if r["rent_sgd"] else "price on request"
        dist = f" · {r['distance_km']}km" if r["distance_km"] is not None else ""
        print(f"• {r['title'] or '(untitled)'}")
        print(f"    {rent} · {r['room_type'] or '?'} · {r['area'] or '?'}{dist}")
        if r["summary"]:
            print(f"    {r['summary']}")
        if r["image"]:
            extra = f" (+{len(r['images']) - 1} more)" if len(r["images"]) > 1 else ""
            print(f"    photo: {r['image']}{extra}")
        print(f"    listing: {r['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
