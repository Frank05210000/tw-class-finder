#!/usr/bin/env python3
"""Google Maps list search (Playwright, resumable across 'keyword x district' queries)."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presets import get_city_districts, load_preset, resolve_cities

PHONE_RE = re.compile(r"(0\d{1,2}[ -]?\d{3,4}[ -]?\d{3,4}|09\d{2}[ -]?\d{3}[ -]?\d{3})")


def build_queries(
    cities_spec: str | None,
    preset_spec: str,
    keywords_override: str | None,
    districts_override: str | None,
    districts_file: str | None,
    registry_dir: str | None,
    queries_file: str | None,
    explicit_queries: list[str],
) -> list[str]:
    if explicit_queries:
        return [q.strip() for q in explicit_queries if q.strip()]
    if queries_file:
        return [
            line.strip()
            for line in Path(queries_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    if not cities_spec:
        raise ValueError("Provide --cities (with optional --districts/--registry-dir), --queries-file, or --queries.")

    preset = load_preset(preset_spec)
    keywords = (
        [k.strip() for k in re.split(r"[,，\s]+", keywords_override) if k.strip()]
        if keywords_override
        else list(preset.get("map_queries") or [])
    )
    if not keywords:
        raise ValueError("No map query keywords configured.")

    explicit_dists: list[str] | None = None
    if districts_override:
        explicit_dists = [d.strip() for d in re.split(r"[,，\s]+", districts_override) if d.strip()]
    elif districts_file:
        explicit_dists = [
            line.strip()
            for line in Path(districts_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    reg_path = Path(registry_dir) if registry_dir else None
    cities = resolve_cities(cities_spec)
    queries: list[str] = []
    for c in cities:
        dists = get_city_districts(c, registry_dir=reg_path, explicit_districts=explicit_dists)
        if not dists:
            raise ValueError(
                f"No districts known for {c['name']}. Provide --districts, --districts-file, or --registry-dir with city_{c['code']}.json."
            )
        for d in dists:
            for kw in keywords:
                queries.append(f"{kw} {c['name']}{d}")
    return queries


def load_done_queries(out_path: Path) -> set[str]:
    done: set[str] = set()
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                q = json.loads(line).get("query")
                if q:
                    done.add(q)
            except Exception:
                continue
    empty_path = Path(str(out_path) + ".empty")
    if empty_path.exists():
        for line in empty_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                done.add(line.strip())
    return done


def run_maps_queries(queries: list[str], out_path: Path, headless: bool = True, delay: float = 2.0) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise SystemExit(
            "Playwright is not installed in this Python environment.\n"
            "Install it in a dedicated venv:\n"
            "  python3 -m venv ~/.venvs/tw-class-finder\n"
            "  source ~/.venvs/tw-class-finder/bin/activate\n"
            "  pip install playwright && playwright install chromium"
        ) from exc

    done = load_done_queries(out_path)
    pending = [q for q in queries if q not in done]
    print(f"Total queries: {len(queries)}, already done: {len(done)}, pending: {len(pending)}", flush=True)
    if not pending:
        return

    out_path.parent.mkdir(parents=True, exist_ok=True)
    empty_path = Path(str(out_path) + ".empty")

    with sync_playwright() as p, open(out_path, "a", encoding="utf-8") as f:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page(locale="zh-TW")
        for idx, q in enumerate(pending, start=1):
            url = "https://www.google.com/maps/search/" + urllib.parse.quote(q) + "?hl=zh-TW"
            page.goto(url, timeout=60000)
            try:
                page.wait_for_selector('div[role="feed"]', timeout=12000)
            except Exception:
                print(f"[{idx}/{len(pending)}] {q} -> no feed", flush=True)
                with open(empty_path, "a", encoding="utf-8") as ef:
                    ef.write(q + "\n")
                continue

            last = -1
            same = 0
            for _ in range(60):
                page.eval_on_selector('div[role="feed"]', "e => e.scrollBy(0, 4000)")
                time.sleep(1.3)
                n = len(page.query_selector_all("a.hfpxzc"))
                if page.query_selector("span.HlvSq"):
                    break
                same = same + 1 if n == last else 0
                last = n
                if same >= 4:
                    break

            cards = page.query_selector_all("div.Nv2PK")
            if not cards:
                with open(empty_path, "a", encoding="utf-8") as ef:
                    ef.write(q + "\n")
            for c in cards:
                a = c.query_selector("a.hfpxzc")
                if not a:
                    continue
                name = a.get_attribute("aria-label")
                href = (a.get_attribute("href") or "").split("?")[0]
                lines = [line.strip() for line in c.inner_text().split("\n") if line.strip()]
                body = " | ".join(lines)
                m = PHONE_RE.search(body)
                rec = {
                    "query": q,
                    "name": name,
                    "phone": m.group(1) if m else None,
                    "card": body,
                    "url": href,
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(f"[{idx}/{len(pending)}] {q} -> {len(cards)} cards", flush=True)
            if idx < len(pending) and delay > 0:
                time.sleep(delay)
        browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Search Google Maps lists by keyword x district (resumable).")
    parser.add_argument("--out", help="Output JSONL path (required unless --dry-run)")
    parser.add_argument("--cities", help="Comma-separated city names or codes (e.g. 臺北市,新北市)")
    parser.add_argument("--preset", default="dance_music", help="Preset name (dance_music, art) or JSON path")
    parser.add_argument("--keywords", help="Comma-separated keywords overriding preset map_queries")
    parser.add_argument("--districts", help="Comma-separated districts (e.g. 大安區,信義區)")
    parser.add_argument("--districts-file", help="Text file with one district per line")
    parser.add_argument("--registry-dir", help="Directory containing city_<code>.json to auto-extract districts")
    parser.add_argument("--queries-file", help="Text file with one full query per line")
    parser.add_argument("--queries", nargs="*", default=[], help="Explicit full query strings")
    parser.add_argument("--max-queries", type=int, default=0, help="Run at most N pending queries (0 = all)")
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds between queries (default 2.0)")
    parser.add_argument("--no-headless", action="store_true", help="Show Chromium window instead of headless")
    parser.add_argument("--dry-run", action="store_true", help="Print query count, time estimate, and queries without running")
    args = parser.parse_args()

    queries = build_queries(
        cities_spec=args.cities,
        preset_spec=args.preset,
        keywords_override=args.keywords,
        districts_override=args.districts,
        districts_file=args.districts_file,
        registry_dir=args.registry_dir,
        queries_file=args.queries_file,
        explicit_queries=args.queries,
    )

    if args.dry_run:
        est_min = len(queries)
        print(f"Total queries: {len(queries)} (estimated ~{est_min} min / ~{est_min / 60:.1f} hr)")
        for q in queries[:30]:
            print(" ", q)
        if len(queries) > 30:
            print(f"  ... ({len(queries) - 30} more)")
        return

    if not args.out:
        parser.error("--out is required unless --dry-run is specified.")

    out_path = Path(args.out)
    if args.max_queries > 0:
        done = load_done_queries(out_path)
        pending = [q for q in queries if q not in done][: args.max_queries]
        queries = pending

    run_maps_queries(queries, out_path, headless=not args.no_headless, delay=args.delay)


if __name__ == "__main__":
    main()
