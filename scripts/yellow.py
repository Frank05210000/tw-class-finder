#!/usr/bin/env python3
"""Scrape Chinese Yellow Pages (iyp.com.tw) ld+json business listings (stdlib only)."""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presets import load_preset, resolve_cities

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def preset_iyp_cats(preset: dict) -> list[str]:
    cats: list[str] = []
    for key in ("iyp_direct_cats", "iyp_secondary_cats", "iyp_keyword_cats"):
        for c in preset.get(key) or []:
            if c not in cats:
                cats.append(c)
    return cats


def normalize_iyp_item_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if u.startswith("http://") or u.startswith("https://"):
        return u
    if not u.startswith("/"):
        u = "/" + u
    return "https://www.iyp.com.tw" + u


def scrape_iyp(
    iyp_cities: list[str],
    cats: list[str],
    max_pages: int = 80,
    delay_min: float = 2.0,
    delay_max: float = 3.5,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()

    for cat in cats:
        for city in iyp_cities:
            for page in range(1, max_pages + 1):
                url = f"https://www.iyp.com.tw/{cat}.html?city={city}&page={page}"
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": UA})
                    html_text = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")
                except Exception as exc:
                    print(f"ERR {url}: {exc}", flush=True)
                    break

                new_count = 0
                for m in re.finditer(
                    r'<script type="application/ld\+json">\s*(\[.*?\])\s*</script>',
                    html_text,
                    re.S,
                ):
                    try:
                        arr = json.loads(m.group(1))
                    except Exception:
                        continue
                    for x in arr:
                        if x.get("@type") != "LocalBusiness":
                            continue
                        name = (x.get("name") or "").strip()
                        tel = (x.get("telephone") or "").strip()
                        key = (cat, name, tel)
                        if key in seen:
                            continue
                        seen.add(key)
                        new_count += 1
                        ad = (x.get("location") or {}).get("address") or {}
                        addr = ad.get("streetAddress", "") if isinstance(ad, dict) else str(ad)
                        out.append({
                            "cat": cat,
                            "city": city,
                            "name": name,
                            "tel": tel,
                            "addr": addr,
                            "url": normalize_iyp_item_url(x.get("url") or ""),
                            "desc": (x.get("description") or "")[:200],
                        })

                print(f"{cat} city={city} page={page} new={new_count}", flush=True)
                if new_count == 0:
                    break
                if page < max_pages:
                    time.sleep(random.uniform(delay_min, delay_max))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape iyp.com.tw listings into CSV.")
    parser.add_argument("--cities", required=True, help="Comma-separated city names or codes (e.g. 臺北市,新北市)")
    parser.add_argument("--preset", default="dance_music", help="Preset name (dance_music, art) or JSON path")
    parser.add_argument("--cats", help="Comma-separated IYP categories overriding preset (e.g. education/dancing-yoga,leisure/music-class)")
    parser.add_argument("--out", required=True, help="Output CSV path")
    parser.add_argument("--max-pages", type=int, default=80, help="Max pages per category+city (default 80)")
    parser.add_argument("--delay-min", type=float, default=2.0, help="Min sleep seconds between pages")
    parser.add_argument("--delay-max", type=float, default=3.5, help="Max sleep seconds between pages")
    args = parser.parse_args()

    cities = resolve_cities(args.cities)
    iyp_cities: list[str] = []
    for c in cities:
        ic = c["iyp_city"]
        if ic not in iyp_cities:
            iyp_cities.append(ic)

    preset = load_preset(args.preset)
    cats = [s.strip() for s in args.cats.split(",") if s.strip()] if args.cats else preset_iyp_cats(preset)
    if not cats:
        raise SystemExit("No IYP categories configured for this preset.")

    rows = scrape_iyp(
        iyp_cities=iyp_cities,
        cats=cats,
        max_pages=args.max_pages,
        delay_min=args.delay_min,
        delay_max=args.delay_max,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["cat", "city", "name", "tel", "addr", "url", "desc"]
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {out_path}", flush=True)


if __name__ == "__main__":
    main()
