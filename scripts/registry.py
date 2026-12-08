#!/usr/bin/env python3
"""Download MOE short-term cram school registries and enrich phone numbers (stdlib only)."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presets import CITIES, extract_districts_from_registry_records, get_city_districts, load_preset, resolve_cities
from twaddr import contains_any

BSB_OPENDATA_URL = "https://bsb.kh.edu.tw/afterschool/opendata/afterschool_json.jsp?city={code}"
BSB_QUERY_URL = "https://bsb.kh.edu.tw/showpage.jsp"
TAIPEI_DATASET_API = "https://data.gov.tw/api/v2/rest/dataset/130907"
TAIPEI_CSV_FALLBACK = (
    "https://data.taipei/api/dataset/b124a967-fc88-4c45-bea8-41b4ef158a15/"
    "resource/4c2d87de-a09b-4636-8a7d-7eec71dc873d/download"
)


def fetch_bytes(url: str, timeout: int = 30, ua: str = "Mozilla/5.0") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def download_city_registry(city_code: str, out_dir: Path) -> list[dict]:
    url = BSB_OPENDATA_URL.format(code=city_code)
    raw = fetch_bytes(url, timeout=45).decode("utf-8", "ignore")
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError(f"Unexpected JSON structure from {url}")
    out_path = out_dir / f"city_{city_code}.json"
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def download_taipei_csv(out_dir: Path) -> Path:
    dl_url = TAIPEI_CSV_FALLBACK
    try:
        meta = json.loads(fetch_bytes(TAIPEI_DATASET_API, timeout=20).decode("utf-8", "ignore"))
        dists = meta.get("result", {}).get("distribution", [])
        for d in dists:
            if d.get("resourceFormat", "").upper() == "CSV" and d.get("resourceDownloadUrl"):
                dl_url = d["resourceDownloadUrl"]
                break
    except Exception:
        pass

    csv_bytes = fetch_bytes(dl_url, timeout=45)
    out_path = out_dir / "taipei_edu.csv"
    out_path.write_bytes(csv_bytes)
    return out_path


def query_bsb_phone_by_name(name: str, city_name: str) -> list[list[str]]:
    payload = urllib.parse.urlencode({"p_name": name, "m": "1"}).encode("utf-8")
    req = urllib.request.Request(
        BSB_QUERY_URL,
        data=payload,
        headers={"User-Agent": "curl/8.0", "Accept": "*/*"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        text = resp.read().decode("utf-8", "ignore")

    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S)
    hits: list[list[str]] = []
    target_city = city_name.replace("台", "臺")
    for row in rows:
        cells = [
            re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)
        ]
        u = re.search(r"detail\.jsp\?u=(\d+)", row)
        if len(cells) >= 5 and cells[1].replace("台", "臺") == target_city:
            hits.append(cells[:7] + [u.group(1) if u else ""])
    return hits


def enrich_bsb_phones(
    city_info: dict[str, str],
    records: list[dict],
    preset: dict,
    out_dir: Path,
    delay: float = 1.5,
    max_queries: int = 0,
) -> tuple[Path, int, int]:
    code = city_info["code"]
    city_name = city_info["name"]
    out_path = out_dir / f"bsb_phones_{code}.json"

    existing: dict[str, list] = {}
    if out_path.exists():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    official_cats = set(preset.get("official_categories") or [])
    name_kws = preset.get("name_keywords") or []

    candidates: list[str] = []
    seen_cand: set[str] = set()
    for r in records:
        cat = r.get("短期補習班類別", "").strip()
        raw_name = r.get("短期補習班名稱", "").strip()
        clean_name = html.unescape(raw_name).strip()
        if cat in official_cats or contains_any(clean_name, name_kws):
            if clean_name and clean_name not in seen_cand:
                seen_cand.add(clean_name)
                candidates.append(clean_name)

    pending = [n for n in candidates if n not in existing]
    if max_queries > 0:
        pending = pending[:max_queries]

    total = len(pending)
    for idx, name in enumerate(pending, start=1):
        try:
            hits = query_bsb_phone_by_name(name, city_name)
        except Exception as exc:
            print(f"[{city_name}] ERR {idx}/{total} {name}: {exc}", flush=True)
            hits = []
        existing[name] = hits
        if idx % 20 == 0 or idx == total:
            out_path.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[{city_name}] bsb phone progress {idx}/{total}", flush=True)
        if idx < total and delay > 0:
            time.sleep(delay)

    if not out_path.exists():
        out_path.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
    return out_path, len(candidates), len(pending)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download MOE cram school registries and enrich phone numbers.")
    parser.add_argument("--cities", help="Comma-separated city names or codes (e.g. 臺北市,新北市 or 20,21)")
    parser.add_argument("--preset", default="dance_music", help="Preset name (dance_music, art) or JSON path")
    parser.add_argument("--out-dir", help="Output directory for downloaded registry and phone files")
    parser.add_argument("--skip-phones", action="store_true", help="Only download MOE JSON; skip Taipei CSV & bsb lookup")
    parser.add_argument("--delay", type=float, default=1.5, help="Delay seconds between bsb showpage.jsp calls (default 1.5)")
    parser.add_argument("--max-bsb", type=int, default=0, help="Cap bsb showpage.jsp lookups per city (0 = no limit)")
    parser.add_argument("--list-cities", action="store_true", help="Print all 22 Taiwan city codes and exit")
    parser.add_argument("--print-districts", action="store_true", help="Print inferred districts for selected cities")
    args = parser.parse_args()

    if args.list_cities:
        for c in CITIES:
            print(f"{c['code']}\t{c['name']}\tiyp={c['iyp_city']}\tarea={c['area_code']}")
        return

    if not args.cities or not args.out_dir:
        parser.error("--cities and --out-dir are required (unless --list-cities is used).")

    cities = resolve_cities(args.cities)
    preset = load_preset(args.preset)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for c in cities:
        code = c["code"]
        name = c["name"]
        records = download_city_registry(code, out_dir)
        print(f"Downloaded city_{code}.json ({name}): {len(records)} records", flush=True)

        if args.print_districts:
            dists = get_city_districts(c, registry_dir=out_dir) or extract_districts_from_registry_records(records, name)
            print(f"Districts ({name}, {len(dists)}): {','.join(dists)}", flush=True)

        if args.skip_phones:
            continue

        if code == "20":
            tpe_path = download_taipei_csv(out_dir)
            print(f"Downloaded {tpe_path.name} for {name}", flush=True)
        else:
            bsb_path, total_cand, queried = enrich_bsb_phones(
                c, records, preset, out_dir, delay=args.delay, max_queries=args.max_bsb
            )
            print(
                f"Phone lookup {bsb_path.name} ({name}): {total_cand} candidates, queried {queried} new",
                flush=True,
            )


if __name__ == "__main__":
    main()
