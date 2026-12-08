#!/usr/bin/env python3
"""
Merge, deduplicate, classify, and score cram schools / studios from
MOE/city registries, IYP (中華黃頁), and Google Maps (.jsonl) into .xlsx.

Uses Python standard library only (with optional openpyxl if installed).
Outputs workbook with 3 sheets: 名單, 說明, 地圖其他結果.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presets import CITIES, get_city_districts, load_preset, resolve_cities
from twaddr import (
    contains_any,
    extract_dist_from_addr,
    extract_floors,
    extract_street_keys,
    format_full_address,
    names_compatible_at_addr,
    norm_addr_key,
    norm_name_core,
    parse_phones,
)


def determine_type(members: list[dict], preset: dict[str, Any]) -> str:
    types: list[str] = list(preset.get("types") or [])
    if not types:
        return preset.get("default_type") or preset.get("label") or "一般"

    combined_label = preset.get("combined_label") or "＋".join(types)
    default_type = preset.get("default_type") or types[0]
    ignore_phrases = preset.get("type_ignore_phrases") or []
    type_signals: dict[str, list[str]] = preset.get("type_signals") or {}
    iyp_hints: dict[str, str] = preset.get("iyp_cat_type_hints") or {}
    official_cats = set(preset.get("official_categories") or [])

    primary_texts: list[str] = []
    query_texts: list[str] = []
    has_official_umbrella = False

    for m in members:
        primary_texts.append(m["name"])
        if m.get("official_cat") in official_cats:
            has_official_umbrella = True
        if m.get("gm_cat"):
            primary_texts.append(m["gm_cat"])
        if m.get("iyp_cat") in iyp_hints:
            primary_texts.append(iyp_hints[m["iyp_cat"]])
        if m.get("desc"):
            primary_texts.append(m["desc"])
        if m.get("queries"):
            query_texts.extend(m["queries"])

    def detect_hits(text: str) -> list[str]:
        cleaned = text
        for ph in ignore_phrases:
            cleaned = cleaned.replace(ph, "")
        hits: list[str] = []
        for tp in types:
            sigs = type_signals.get(tp) or []
            # When an ignore_phrase existed (e.g. 爵士鼓), check cleaned for non-last or configured types
            check_text = cleaned if (ignore_phrases and tp == types[0]) else text
            if contains_any(check_text, sigs):
                hits.append(tp)
        return hits

    hits = detect_hits(" ".join(primary_texts))
    if not hits and query_texts:
        hits = detect_hits(" ".join(query_texts))

    if len(hits) >= 2:
        return combined_label
    if len(hits) == 1:
        return hits[0]
    if has_official_umbrella and len(types) >= 2:
        return combined_label
    return default_type


def classify_gm_category(cat: str, name: str, preset: dict[str, Any]) -> str:
    """Return 'teach', 'secondary', or 'other'."""
    exclude_kws = preset.get("exclude_keywords") or []
    if contains_any(cat, exclude_kws) or contains_any(name, exclude_kws):
        return "other"
    if cat in set(preset.get("gm_teach_cats") or []):
        return "teach"
    if cat in set(preset.get("gm_secondary_cats") or []):
        return "secondary"
    if cat in set(preset.get("gm_exclude_cats") or []):
        return "other"
    if cat == "":
        empty_ex = preset.get("gm_empty_cat_exclude_name") or []
        if contains_any(name, preset.get("name_keywords") or []) and not contains_any(name, empty_ex):
            return "teach"
        return "other"
    if any(k in cat for k in (preset.get("gm_teach_cat_patterns") or [])):
        return "teach"
    if any(k in cat for k in (preset.get("gm_secondary_cat_patterns") or [])):
        return "secondary"
    return "other"


def parse_gm_card(name: str, card: str) -> tuple[str, str, str]:
    """Parse (rating, category, address) from Google Maps card string."""
    rest = card or ""
    prefix = f"{name} | {name} | "
    if rest.startswith(prefix):
        rest = rest[len(prefix):]
    elif rest.startswith(f"{name} | 贊助商廣告"):
        marker = f" | {name} | "
        idx = rest.find(marker, len(name))
        if idx != -1:
            rest = rest[idx + len(marker):]

    parts = [p.strip() for p in rest.split(" | ")]
    rating = ""
    cat = ""
    addr = ""

    for i, p in enumerate(parts):
        if i == 0:
            m_rat = re.match(r"^(\d\.\d)(?:\(\d+\))?$", p)
            if m_rat:
                rating = m_rat.group(1)
                continue
            if p == "沒有任何評論":
                continue
        if any(p.startswith(k) for k in ("營業中", "已打烊", "24 小時", "暫時", "永久", "即將")):
            continue
        if p in ("\ue52e", "\ue80b", "規劃路線", "網站", "造訪網站", "\ue5d4", "贊助商廣告"):
            continue
        if re.match(r"^(0\d|09|\+886)", p):
            continue
        segs = [
            s.strip() for s in p.split("·")
            if s.strip() and not re.match(r"^[\ue000-\uf8ff]$", s.strip())
        ]
        if len(segs) >= 2:
            cat, addr = segs[0], segs[1]
        elif len(segs) == 1:
            seg = segs[0]
            if (
                re.search(r"\d+號|路|街|段|巷|弄", seg)
                and not re.search(
                    r"(學院|學校|中心|機構|工作室|補習班|導師|老師|教練|教室|畫室|店|行|團|場地|設施|廳|室|會館)$",
                    seg,
                )
            ):
                addr = seg
            else:
                cat = seg
        break

    return rating, cat, addr


def clean_iyp_url(url: str) -> str:
    u = url.strip()
    prefix = "https://www.iyp.com.twhttp"
    if u.startswith(prefix):
        return u[len("https://www.iyp.com.tw"):]
    return u


def _load_taipei_phone_lookup(reg_dir: Path) -> tuple[dict[str, dict], dict[str, dict], int]:
    for fname in ("taipei_edu.csv", "tpe.csv"):
        p = reg_dir / fname
        if p.exists():
            with open(p, encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            by_name = {r.get("補習班中文名稱", "").strip(): r for r in rows}
            by_code = {
                r.get("主管機關文件代碼", "").strip(): r
                for r in rows
                if r.get("主管機關文件代碼", "").strip()
            }
            return by_name, by_code, len(rows)
    return {}, {}, 0


def _load_bsb_phone_lookup(reg_dir: Path, code: str) -> tuple[dict[str, list], int]:
    candidates = [reg_dir / f"bsb_phones_{code}.json"]
    if code == "21":
        candidates.append(reg_dir / "ntpc_phone.json")
    for p in candidates:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            return {k.strip(): v for k, v in data.items()}, len(data)
    return {}, 0


def load_official_records(
    cities: list[dict[str, str]],
    preset: dict[str, Any],
    reg_dir: Path | None,
    known_districts: list[str],
) -> tuple[list[dict], dict[str, Any]]:
    stats: dict[str, Any] = {"cities": {}, "tpe_csv_read": 0}
    if reg_dir is None:
        return [], stats

    tpe_by_name, tpe_by_code, tpe_count = _load_taipei_phone_lookup(reg_dir)
    stats["tpe_csv_read"] = tpe_count

    official_cats = set(preset.get("official_categories") or [])
    name_kws = preset.get("name_keywords") or []
    extra_strip = preset.get("extra_strip_tokens") or []

    records: list[dict] = []
    for c in cities:
        code = c["code"]
        city_name = c["name"]
        area_code = c["area_code"]
        reg_path = reg_dir / f"city_{code}.json"
        if not reg_path.exists():
            print(f"Warning: {reg_path} not found, skipping official registry for {city_name}", file=sys.stderr)
            continue

        data = json.loads(reg_path.read_text(encoding="utf-8"))
        bsb_lookup, bsb_count = ({}, 0) if code == "20" else _load_bsb_phone_lookup(reg_dir, code)

        kept = 0
        for r in data:
            cat = r.get("短期補習班類別", "").strip()
            raw_name = r.get("短期補習班名稱", "").strip()
            name = html.unescape(raw_name).strip()
            if cat in official_cats:
                nature = "立案補習班"
            elif contains_any(name, name_kws):
                nature = "立案補習班（兼營）"
            else:
                continue

            kept += 1
            addr = html.unescape(r.get("地址", "")).strip()
            dist = extract_dist_from_addr(addr, city_name=city_name, known_districts=known_districts)

            raw_phone = ""
            if code == "20":
                tr = (
                    tpe_by_name.get(raw_name)
                    or tpe_by_name.get(name)
                    or tpe_by_code.get(r.get("主管機關文件單位代碼", "").strip())
                )
                if tr:
                    raw_phone = tr.get("電話", "").strip()
            else:
                hits = bsb_lookup.get(raw_name) or bsb_lookup.get(name) or []
                exact = [
                    it for it in hits
                    if len(it) > 4 and it[2].strip() in (raw_name, name) and it[4].strip()
                ]
                fallback = [it for it in hits if len(it) > 4 and it[4].strip()]
                if exact:
                    raw_phone = exact[0][4].strip()
                elif fallback:
                    raw_phone = fallback[0][4].strip()

            parsed_phones = parse_phones(raw_phone, default_area_code=area_code)
            records.append({
                "src": "官方名冊",
                "city": city_name,
                "dist": dist,
                "name": name,
                "nature": nature,
                "addr": addr,
                "full_addr": format_full_address(city_name, dist, addr),
                "phones": parsed_phones,
                "phone_digits": [d for d, _ in parsed_phones],
                "floors": extract_floors(addr),
                "street_keys": extract_street_keys(addr, known_districts),
                "addr_key": norm_addr_key(dist, addr, known_districts),
                "name_core": norm_name_core(name, extra_strip),
                "official_name": name,
                "official_cat": cat,
                "iyp_cat": "",
                "gm_cat": "",
                "gm_rating": "",
                "url": "",
                "desc": "",
                "queries": [],
            })

        stats["cities"][code] = {
            "name": city_name,
            "read": len(data),
            "kept": kept,
            "phone_lookup_entries": tpe_count if code == "20" else bsb_count,
        }

    return records, stats


def _resolve_iyp_city(
    iyp_city_val: str,
    addr: str,
    selected_cities: list[dict[str, str]],
) -> dict[str, str] | None:
    norm_addr = addr.replace("台", "臺")
    # If addr explicitly mentions one of the 22 cities, obey that first
    for c in CITIES:
        if c["name"] in norm_addr:
            return c if any(sc["code"] == c["code"] for sc in selected_cities) else None

    matches = [c for c in selected_cities if c["iyp_city"] == iyp_city_val]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        # Ambiguous (e.g. Hsinchu without 市/縣 in addr) -> cannot safely assign unless district hints it
        return matches[0]
    return None


def load_iyp_records(
    cities: list[dict[str, str]],
    preset: dict[str, Any],
    yellow_path: Path | None,
    known_districts: list[str],
) -> tuple[list[dict], dict[str, Any]]:
    stats: dict[str, Any] = {"iyp_read": 0, "iyp_kept_raw": 0, "iyp_kept": 0, "iyp_excluded": []}
    if yellow_path is None or not yellow_path.exists():
        return [], stats

    with open(yellow_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    stats["iyp_read"] = len(rows)

    direct_cats = set(preset.get("iyp_direct_cats") or [])
    secondary_cats = set(preset.get("iyp_secondary_cats") or [])
    keyword_cats = set(preset.get("iyp_keyword_cats") or [])
    cond_excl: dict[str, dict[str, list[str]]] = preset.get("iyp_exclude_if_no_keyword") or {}
    exclude_kws = preset.get("exclude_keywords") or []
    name_kws = preset.get("name_keywords") or []
    teach_kws = preset.get("teach_keywords") or []
    secondary_nature = preset.get("secondary_nature") or "相關店家（可能附設教學）"
    extra_strip = preset.get("extra_strip_tokens") or []

    known_dist_set = set(known_districts)
    by_url: dict[str, dict] = {}
    nature_rank = {"工作室・未立案教室": 2, secondary_nature: 1}

    for r in rows:
        cat = r.get("cat", "").strip()
        name = html.unescape(r.get("name", "")).strip()
        desc = html.unescape(r.get("desc", "")).strip()

        if contains_any(name, exclude_kws):
            stats["iyp_excluded"].append(name)
            continue

        if cat in direct_cats:
            rule = cond_excl.get(cat)
            if rule and contains_any(name, rule.get("exclude_if") or []) and not contains_any(name, rule.get("unless") or []):
                continue
            nature = "工作室・未立案教室"
        elif cat in secondary_cats:
            if contains_any(f"{name} {desc}", teach_kws):
                nature = "工作室・未立案教室"
            else:
                nature = secondary_nature
        elif cat in keyword_cats:
            if not contains_any(f"{name} {desc}", name_kws):
                continue
            nature = "工作室・未立案教室"
        else:
            continue

        addr = html.unescape(r.get("addr", "")).strip().replace("台", "臺")
        city_info = _resolve_iyp_city(r.get("city", "").strip(), addr, cities)
        if city_info is None:
            continue

        stats["iyp_kept_raw"] += 1
        raw_url = r.get("url", "").strip()
        url = clean_iyp_url(raw_url)
        city_name = city_info["name"]
        dist = extract_dist_from_addr(addr, city_name=city_name, known_districts=known_districts)
        if dist and known_dist_set and dist not in known_dist_set:
            # Keep if valid township suffix even if not in list, else clear
            if not re.match(r"^[\u4e00-\u9fff]{1,3}[區鄉鎮市]$", dist):
                dist = ""
        raw_phone = r.get("tel", "").strip()
        parsed_phones = parse_phones(raw_phone, default_area_code=city_info["area_code"])

        rec = {
            "src": "黃頁",
            "city": city_name,
            "dist": dist,
            "name": name,
            "nature": nature,
            "addr": addr,
            "full_addr": format_full_address(city_name, dist, addr) if dist else addr,
            "phones": parsed_phones,
            "phone_digits": [d for d, _ in parsed_phones],
            "floors": extract_floors(addr),
            "street_keys": extract_street_keys(addr, known_districts),
            "addr_key": norm_addr_key(dist, addr, known_districts),
            "name_core": norm_name_core(name, extra_strip),
            "official_name": "",
            "official_cat": "",
            "iyp_cat": cat,
            "gm_cat": "",
            "gm_rating": "",
            "url": url,
            "desc": desc,
            "queries": [],
        }

        dedup_key = raw_url or f"{city_name}|{name}|{raw_phone}"
        if dedup_key in by_url:
            existing = by_url[dedup_key]
            if nature_rank.get(rec["nature"], 0) > nature_rank.get(existing["nature"], 0):
                existing["nature"] = rec["nature"]
            if not existing["addr"] and rec["addr"]:
                existing["addr"] = rec["addr"]
                existing["dist"] = rec["dist"]
                existing["full_addr"] = rec["full_addr"]
                existing["addr_key"] = rec["addr_key"]
                existing["floors"] = rec["floors"]
            if len(rec["desc"]) > len(existing["desc"]):
                existing["desc"] = rec["desc"]
            continue
        by_url[dedup_key] = rec

    records = list(by_url.values())
    stats["iyp_kept"] = len(records)
    return records, stats


def load_gm_records(
    cities: list[dict[str, str]],
    preset: dict[str, Any],
    maps_path: Path | None,
    districts_by_city: dict[str, list[str]],
) -> tuple[list[dict], list[dict], dict[str, Any], Counter, Counter]:
    stats: dict[str, Any] = {
        "gm_read": 0,
        "gm_unique_url": 0,
        "gm_kept": 0,
        "gm_other": 0,
        "gm_excluded_moved": [],
    }
    if maps_path is None or not maps_path.exists():
        return [], [], stats, Counter(), Counter()

    rows = [json.loads(line) for line in maps_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    stats["gm_read"] = len(rows)

    by_url: dict[str, dict] = {}
    queries_by_url: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        u = (r.get("url") or "").strip()
        if not u:
            continue
        if r.get("query") and r["query"] not in queries_by_url[u]:
            queries_by_url[u].append(r["query"])
        if u not in by_url:
            by_url[u] = r
    stats["gm_unique_url"] = len(by_url)

    city_names = [c["name"] for c in cities]
    city_by_name = {c["name"]: c for c in cities}
    city_alt = "|".join(re.escape(n) + "|" + re.escape(n.replace("臺", "台")) for n in city_names)
    query_city_dist_re = re.compile(rf"({city_alt})([\u4e00-\u9fff]{{1,3}}[區鄉鎮市])")
    all_districts = [d for dists in districts_by_city.values() for d in dists]
    default_area = cities[0]["area_code"] if cities else "02"

    exclude_kws = preset.get("exclude_keywords") or []
    teach_kws = preset.get("teach_keywords") or []
    secondary_nature = preset.get("secondary_nature") or "相關店家（可能附設教學）"
    extra_strip = preset.get("extra_strip_tokens") or []

    main_records: list[dict] = []
    other_records: list[dict] = []
    cat_counts_main: Counter = Counter()
    cat_counts_other: Counter = Counter()

    for url, r in by_url.items():
        name = html.unescape(r.get("name") or "").strip()
        card = r.get("card") or ""
        rating, gm_cat, addr = parse_gm_card(name, card)
        queries = queries_by_url[url]

        chosen_query = r.get("query") or ""
        for q in queries:
            mq = query_city_dist_re.search(q)
            if mq and re.sub(r"[區鄉鎮市]$", "", mq.group(2)) in name:
                chosen_query = q
                break

        mq = query_city_dist_re.search(chosen_query)
        city_name = mq.group(1).replace("台", "臺") if mq else ""
        dist = mq.group(2) if mq else ""

        m_ad = query_city_dist_re.search(addr)
        if m_ad:
            city_name = m_ad.group(1).replace("台", "臺")
            dist = m_ad.group(2)
        elif not city_name:
            for c_name, dists in districts_by_city.items():
                for d in dists:
                    if d in addr:
                        city_name, dist = c_name, d
                        break
                if city_name:
                    break

        area_code = city_by_name[city_name]["area_code"] if city_name in city_by_name else default_area
        raw_phone = (r.get("phone") or "").strip()
        parsed_phones = parse_phones(raw_phone, default_area_code=area_code)
        full_addr = format_full_address(city_name, dist, addr) if addr else ""

        group = classify_gm_category(gm_cat, name, preset)
        if group == "other":
            if contains_any(gm_cat, exclude_kws) or contains_any(name, exclude_kws):
                stats["gm_excluded_moved"].append(f"{name}（{gm_cat or '無分類'}）")
            cat_counts_other[gm_cat or "(無分類)"] += 1
            other_records.append({
                "city": city_name,
                "dist": dist,
                "name": name,
                "gm_cat": gm_cat or "(無分類)",
                "gm_rating": rating,
                "addr": full_addr or addr,
                "phone": " / ".join(fmt for _, fmt in parsed_phones) if parsed_phones else raw_phone,
                "url": url,
                "query": "；".join(queries),
            })
            continue

        cat_counts_main[gm_cat or "(無分類)"] += 1
        if group == "secondary":
            nature = "工作室・未立案教室" if contains_any(name, teach_kws) else secondary_nature
        else:
            nature = "工作室・未立案教室"

        main_records.append({
            "src": "地圖",
            "city": city_name,
            "dist": dist,
            "name": name,
            "nature": nature,
            "addr": addr,
            "full_addr": full_addr,
            "phones": parsed_phones,
            "phone_digits": [d for d, _ in parsed_phones],
            "floors": extract_floors(addr),
            "street_keys": extract_street_keys(addr, all_districts),
            "addr_key": norm_addr_key(dist, addr, all_districts),
            "name_core": norm_name_core(name, extra_strip),
            "official_name": "",
            "official_cat": "",
            "iyp_cat": "",
            "gm_cat": gm_cat or "(無分類)",
            "gm_rating": rating,
            "url": url,
            "desc": "",
            "queries": queries,
        })

    stats["gm_kept"] = len(main_records)
    stats["gm_other"] = len(other_records)
    return main_records, other_records, stats, cat_counts_main, cat_counts_other


def merge_records(records: list[dict], preset: dict[str, Any]) -> tuple[list[dict], Counter]:
    """
    Merge records across Official, IYP, and Google Maps.
    Priority: 1) phone match (guarded by street_keys),
              2) same district + normalized street address (no floor conflict),
              3) same district/unique-city + non-generic name core.
    """
    generic_cores = set(preset.get("generic_name_cores") or [])
    extra_strip = preset.get("extra_strip_tokens") or []

    clusters: list[dict] = []
    phone_idx: dict[str, list[int]] = defaultdict(list)
    addr_idx: dict[str, list[int]] = defaultdict(list)
    dist_name_idx: dict[str, list[int]] = defaultdict(list)
    city_name_idx: dict[str, list[int]] = defaultdict(list)

    city_core_counts: Counter = Counter()
    for rec in records:
        if len(rec["name_core"]) >= 3 and rec["name_core"] not in generic_cores:
            city_core_counts[(rec["src"], rec["city"], rec["name_core"])] += 1

    merge_stats: Counter = Counter()

    for rec in records:
        cid: int | None = None
        reason: str | None = None

        # 1. Phone match (guarded by street_keys)
        for p in rec["phone_digits"]:
            for cand_cid in phone_idx.get(p, []):
                members = clusters[cand_cid]["members"]
                if rec["src"] == "官方名冊" and any(m["src"] == "官方名冊" for m in members):
                    continue
                if rec["src"] == "地圖" and any(m["src"] == "地圖" for m in members):
                    continue
                cluster_sks = set().union(*(m["street_keys"] for m in members if m["street_keys"]))
                if rec["street_keys"] and cluster_sks and not (rec["street_keys"] & cluster_sks):
                    continue
                cid = cand_cid
                reason = "phone"
                break
            if cid is not None:
                break

        # 2. Address match (cross-source only, same district, no floor conflict)
        if cid is None and rec["addr_key"]:
            for cand_cid in addr_idx.get(rec["addr_key"], []):
                members = clusters[cand_cid]["members"]
                if any(m["src"] == rec["src"] for m in members):
                    continue
                matched = False
                for m in members:
                    if m["addr_key"] != rec["addr_key"]:
                        continue
                    if m["floors"] and rec["floors"] and not (m["floors"] & rec["floors"]):
                        continue
                    if m["phone_digits"] and rec["phone_digits"]:
                        if names_compatible_at_addr(m["name"], rec["name"], extra_strip):
                            matched = True
                            break
                    else:
                        t_m = determine_type([m], preset)
                        t_r = determine_type([rec], preset)
                        if names_compatible_at_addr(m["name"], rec["name"], extra_strip) or t_m == t_r:
                            matched = True
                            break
                if matched:
                    cid = cand_cid
                    reason = "addr"
                    break

        # 3. Name core match (cross-source only, non-generic, no conflicting street address)
        nc = rec["name_core"]
        if cid is None and len(nc) >= 3 and nc not in generic_cores:
            if rec["dist"]:
                nk = f"{rec['dist']}|{nc}"
                for cand_cid in dist_name_idx.get(nk, []):
                    members = clusters[cand_cid]["members"]
                    if any(m["src"] == rec["src"] for m in members):
                        continue
                    for m in members:
                        if m["name_core"] != nc or m["dist"] != rec["dist"]:
                            continue
                        if m["street_keys"] and rec["street_keys"] and not (m["street_keys"] & rec["street_keys"]):
                            continue
                        if m["addr_key"] and rec["addr_key"] and m["addr_key"] != rec["addr_key"]:
                            continue
                        cid = cand_cid
                        reason = "name"
                        break
                    if cid is not None:
                        break

            if cid is None and rec["city"]:
                ck = f"{rec['city']}|{nc}"
                for cand_cid in city_name_idx.get(ck, []):
                    members = clusters[cand_cid]["members"]
                    if any(m["src"] == rec["src"] for m in members):
                        continue
                    for m in members:
                        if m["name_core"] != nc:
                            continue
                        if m["dist"] and rec["dist"]:
                            continue
                        if city_core_counts[(m["src"], m["city"], nc)] != 1:
                            continue
                        if city_core_counts[(rec["src"], rec["city"], nc)] != 1:
                            continue
                        cid = cand_cid
                        reason = "name"
                        break
                    if cid is not None:
                        break

        if cid is None:
            cid = len(clusters)
            clusters.append({"members": [rec], "merge_reasons": set(), "diff_addr_counterparts": []})
        else:
            merge_stats[reason] += 1
            clusters[cid]["members"].append(rec)
            clusters[cid]["merge_reasons"].add(reason)

        for p in rec["phone_digits"]:
            if cid not in phone_idx[p]:
                phone_idx[p].append(cid)
        if rec["addr_key"] and cid not in addr_idx[rec["addr_key"]]:
            addr_idx[rec["addr_key"]].append(cid)
        if len(nc) >= 3 and nc not in generic_cores:
            if rec["dist"]:
                nk = f"{rec['dist']}|{nc}"
                if cid not in dist_name_idx[nk]:
                    dist_name_idx[nk].append(cid)
            if rec["city"]:
                ck = f"{rec['city']}|{nc}"
                if cid not in city_name_idx[ck]:
                    city_name_idx[ck].append(cid)

    # Detect final distinct clusters sharing a phone number with different street addresses
    src_priority = {"官方名冊": 0, "黃頁": 1, "地圖": 2}
    cluster_names = [
        sorted(c["members"], key=lambda m: src_priority.get(m["src"], 9))[0]["name"]
        for c in clusters
    ]
    cluster_sks = [
        set().union(*(m["street_keys"] for m in c["members"] if m["street_keys"]))
        for c in clusters
    ]
    blocked_pairs: list[tuple[int, int, str]] = []
    seen_pair: set[tuple[int, int]] = set()
    for p, cids in phone_idx.items():
        if len(cids) < 2:
            continue
        for i in range(len(cids)):
            for j in range(i + 1, len(cids)):
                c1, c2 = cids[i], cids[j]
                if c1 == c2:
                    continue
                pair = (min(c1, c2), max(c1, c2))
                if pair in seen_pair:
                    continue
                if cluster_sks[c1] and cluster_sks[c2] and not (cluster_sks[c1] & cluster_sks[c2]):
                    seen_pair.add(pair)
                    blocked_pairs.append((c1, c2, p))
                    if cluster_names[c2] not in clusters[c1]["diff_addr_counterparts"]:
                        clusters[c1]["diff_addr_counterparts"].append(cluster_names[c2])
                    if cluster_names[c1] not in clusters[c2]["diff_addr_counterparts"]:
                        clusters[c2]["diff_addr_counterparts"].append(cluster_names[c1])

    merge_stats["blocked_phone_diff_addr"] = len(blocked_pairs)
    return clusters, merge_stats


def consolidate_cluster(cluster: dict, preset: dict[str, Any]) -> dict:
    members = cluster["members"]
    reasons = cluster["merge_reasons"]
    secondary_nature = preset.get("secondary_nature") or "相關店家（可能附設教學）"
    src_priority = {"官方名冊": 0, "黃頁": 1, "地圖": 2}
    nature_priority = {
        "立案補習班": 4,
        "立案補習班（兼營）": 3,
        "工作室・未立案教室": 2,
        secondary_nature: 1,
    }

    sorted_m = sorted(members, key=lambda m: src_priority.get(m["src"], 9))

    city = ""
    dist = ""
    for m in sorted_m:
        if m["city"] and m["dist"]:
            city, dist = m["city"], m["dist"]
            break
    if not city:
        city = next((m["city"] for m in sorted_m if m["city"]), "")

    name = sorted_m[0]["name"]

    if not any(m["src"] == "官方名冊" for m in members) and any("補習班" in m["name"] for m in members):
        nature = "補習班（名冊查無，可能停業或改名）"
    else:
        nature = max(members, key=lambda m: nature_priority.get(m["nature"], 0))["nature"]

    course_type = determine_type(members, preset)

    full_addr = ""
    for m in sorted_m:
        if m["src"] == "官方名冊" and m["full_addr"]:
            full_addr = m["full_addr"]
            break
    if not full_addr:
        for m in sorted_m:
            if m["full_addr"]:
                full_addr = format_full_address(city, dist, m["addr"]) if m["addr"] else m["full_addr"]
                break

    official_name = next((m["official_name"] for m in sorted_m if m["official_name"]), "")
    official_cat = next((m["official_cat"] for m in sorted_m if m["official_cat"]), "")
    gm_cat = next((m["gm_cat"] for m in sorted_m if m["gm_cat"]), "")
    gm_rating = next((m["gm_rating"] for m in sorted_m if m["gm_rating"]), "")

    urls: list[str] = []
    for m in sorted_m:
        if m["url"] and m["url"] not in urls:
            urls.append(m["url"])

    src_phones: dict[str, dict[str, str]] = {}
    for m in sorted_m:
        if m["phones"]:
            bucket = src_phones.setdefault(m["src"], {})
            for d, fmt in m["phones"]:
                bucket.setdefault(d, fmt)

    notes: list[str] = []
    if reasons == {"name"} or ("name" in reasons and "phone" not in reasons and "addr" not in reasons):
        notes.append("名稱比對合併")
    for other_name in cluster.get("diff_addr_counterparts", []):
        notes.append(f"與『{other_name}』同電話、不同地址（可能共用總機）")

    sources_with_phone = [s for s in ("官方名冊", "黃頁", "地圖") if s in src_phones]
    phone_source = "、".join(sources_with_phone)

    if len(sources_with_phone) == 0:
        confidence = "C"
        phone_display = ""
    elif len(sources_with_phone) == 1:
        bucket = src_phones[sources_with_phone[0]]
        phone_display = " / ".join(bucket.values())
        if sources_with_phone[0] == "黃頁":
            confidence = "C"
            notes.append("只出現在黃頁，資料可能過時")
        else:
            confidence = "B"
    else:
        digit_sets = [set(src_phones[s].keys()) for s in sources_with_phone]
        common_all = set.intersection(*digit_sets)
        if common_all:
            confidence = "A"
            agreed_fmts = [
                next(src_phones[s][d] for s in sources_with_phone if d in src_phones[s])
                for d in sorted(common_all)
            ]
            phone_display = " / ".join(agreed_fmts)
        else:
            pair_common: set[str] = set()
            for i in range(len(sources_with_phone)):
                for j in range(i + 1, len(sources_with_phone)):
                    pair_common |= (digit_sets[i] & digit_sets[j])
            all_fmts = []
            detail_parts = []
            seen_d: set[str] = set()
            for s in sources_with_phone:
                s_fmts = list(src_phones[s].values())
                detail_parts.append(f"{s}：{'/'.join(s_fmts)}")
                for d, fmt in src_phones[s].items():
                    if d not in seen_d:
                        seen_d.add(d)
                        all_fmts.append(fmt)
            phone_display = " / ".join(all_fmts)
            if pair_common:
                confidence = "A"
                notes.append(f"部分來源另有電話（{'；'.join(detail_parts)}）")
            else:
                confidence = "C"
                notes.append(f"電話不一致（{'；'.join(detail_parts)}）")

    return {
        "city": city,
        "dist": dist,
        "name": name,
        "type": course_type,
        "nature": nature,
        "addr": full_addr,
        "phone": phone_display,
        "confidence": confidence,
        "phone_source": phone_source,
        "official_name": official_name,
        "official_cat": official_cat,
        "gm_cat": gm_cat,
        "gm_rating": gm_rating,
        "url": " | ".join(urls),
        "note": "；".join(notes),
    }


def _col_letter(idx: int) -> str:
    res = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        res = chr(65 + rem) + res
    return res


def _sanitize_xml_text(val: object) -> str:
    if val is None:
        return ""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(val))


def write_xlsx_stdlib(sheets: list[dict], out_path: Path) -> None:
    """Write a valid ECMA-376 .xlsx workbook using only Python stdlib (zipfile + XML)."""
    content_types_parts = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    workbook_sheets = []
    workbook_rels = [
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    ]
    defined_names = []

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, sh in enumerate(sheets, start=1):
            sh_name = xml_escape(sh["name"])
            rows = sh["rows"]
            max_cols = max((len(r) for r in rows), default=1)
            max_rows = max(len(rows), 1)
            last_col = _col_letter(max_cols)

            content_types_parts.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            workbook_sheets.append(f'<sheet name="{sh_name}" sheetId="{idx}" r:id="rId{idx}"/>')
            workbook_rels.append(
                f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx}.xml"/>'
            )
            if sh.get("autofilter") and len(rows) >= 1:
                defined_names.append(
                    f'<definedName name="_xlnm._FilterDatabase" localSheetId="{idx - 1}" hidden="1">\'{sh_name}\'!$A$1:${last_col}${max_rows}</definedName>'
                )

            sheet_xml_parts = [
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">',
                f'<dimension ref="A1:{last_col}{max_rows}"/>',
                "<sheetViews>",
            ]
            if sh.get("freeze_top"):
                sheet_xml_parts.append(
                    f'<sheetView tabSelected="{1 if idx == 1 else 0}" workbookViewId="0">'
                    '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                    '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/>'
                    "</sheetView>"
                )
            else:
                sheet_xml_parts.append(f'<sheetView tabSelected="{1 if idx == 1 else 0}" workbookViewId="0"/>')
            sheet_xml_parts.append("</sheetViews>")
            sheet_xml_parts.append('<sheetFormatPr defaultRowHeight="18"/>')

            widths = sh.get("col_widths") or []
            if widths:
                sheet_xml_parts.append("<cols>")
                for c_idx, w in enumerate(widths, start=1):
                    sheet_xml_parts.append(f'<col min="{c_idx}" max="{c_idx}" width="{w}" customWidth="1"/>')
                sheet_xml_parts.append("</cols>")

            sheet_xml_parts.append("<sheetData>")
            for r_idx, row in enumerate(rows, start=1):
                style_id = "1" if (r_idx == 1 and sh.get("header_style", True)) else "0"
                sheet_xml_parts.append(f'<row r="{r_idx}">')
                for c_idx, val in enumerate(row, start=1):
                    ref = f"{_col_letter(c_idx)}{r_idx}"
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        sheet_xml_parts.append(f'<c r="{ref}" s="{style_id}"><v>{val}</v></c>')
                    else:
                        txt = _sanitize_xml_text(val)
                        if txt == "":
                            sheet_xml_parts.append(f'<c r="{ref}" s="{style_id}"/>')
                        else:
                            esc = xml_escape(txt)
                            preserve = ' xml:space="preserve"' if (txt[0].isspace() or txt[-1].isspace()) else ""
                            sheet_xml_parts.append(
                                f'<c r="{ref}" s="{style_id}" t="inlineStr"><is><t{preserve}>{esc}</t></is></c>'
                            )
                sheet_xml_parts.append("</row>")
            sheet_xml_parts.append("</sheetData>")

            if sh.get("autofilter") and len(rows) >= 1:
                sheet_xml_parts.append(f'<autoFilter ref="A1:{last_col}{max_rows}"/>')
            sheet_xml_parts.append("</worksheet>")

            zf.writestr(f"xl/worksheets/sheet{idx}.xml", "\n".join(sheet_xml_parts).encode("utf-8"))

        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.relationships+xml"/>\n'
            '<Default Extension="xml" ContentType="application/xml"/>\n'
            + "\n".join(content_types_parts)
            + "\n</Types>"
        )
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))

        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
            "</Relationships>"
        )
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))

        wb_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            "<sheets>\n" + "\n".join(workbook_sheets) + "\n</sheets>\n"
            + (f"<definedNames>\n" + "\n".join(defined_names) + "\n</definedNames>\n" if defined_names else "")
            + "</workbook>"
        )
        zf.writestr("xl/workbook.xml", wb_xml.encode("utf-8"))

        wb_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            + "\n".join(workbook_rels)
            + "\n</Relationships>"
        )
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml.encode("utf-8"))

        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
            '<fonts count="2">\n'
            '  <font><sz val="11"/><name val="Arial"/></font>\n'
            '  <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>\n'
            '</fonts>\n'
            '<fills count="3">\n'
            '  <fill><patternFill patternType="none"/></fill>\n'
            '  <fill><patternFill patternType="gray125"/></fill>\n'
            '  <fill><patternFill patternType="solid"><fgColor rgb="FF2F5597"/><bgColor indexed="64"/></patternFill></fill>\n'
            '</fills>\n'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>\n'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>\n'
            '<cellXfs count="2">\n'
            '  <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>\n'
            '  <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>\n'
            '</cellXfs>\n'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>\n'
            '</styleSheet>'
        )
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))


def write_workbook(sheets: list[dict], out_path: Path) -> str:
    """Use openpyxl if available; otherwise use pure-stdlib OpenXML writer."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import openpyxl  # type: ignore
        from openpyxl.styles import Font, PatternFill  # type: ignore

        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="2F5597", end_color="2F5597", fill_type="solid")

        for sh in sheets:
            ws = wb.create_sheet(title=sh["name"])
            for row in sh["rows"]:
                ws.append(row)
            if sh.get("header_style", True) and sh["rows"]:
                for cell in ws[1]:
                    cell.font = header_font
                    cell.fill = header_fill
            if sh.get("freeze_top"):
                ws.freeze_panes = "A2"
            if sh.get("autofilter") and sh["rows"]:
                last_col = _col_letter(len(sh["rows"][0]))
                ws.auto_filter.ref = f"A1:{last_col}{len(sh['rows'])}"
            for i, w in enumerate(sh.get("col_widths") or [], start=1):
                ws.column_dimensions[_col_letter(i)].width = w

        wb.save(out_path)
        return "openpyxl"
    except ImportError:
        write_xlsx_stdlib(sheets, out_path)
        return "stdlib_openxml"


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge sources and output .xlsx workbook.")
    parser.add_argument("--cities", required=True, help="Comma-separated city names or codes (e.g. 臺北市,新北市)")
    parser.add_argument("--preset", default="dance_music", help="Preset name (dance_music, art) or JSON path")
    parser.add_argument("--registry-dir", help="Directory containing city_<code>.json and phone lookup files")
    parser.add_argument("--yellow", help="Path to iyp_all.csv from yellow.py")
    parser.add_argument("--maps", help="Path to gm_all.jsonl from maps.py")
    parser.add_argument("--out", required=True, help="Output .xlsx file path")
    parser.add_argument("--districts", help="Optional comma-separated district list")
    parser.add_argument("--date", default=dt.date.today().isoformat(), help="Data date YYYY-MM-DD (default today)")
    parser.add_argument("--title", help="Optional custom title in 說明 sheet")
    args = parser.parse_args()

    cities = resolve_cities(args.cities)
    preset = load_preset(args.preset)
    reg_dir = Path(args.registry_dir) if args.registry_dir else None
    yellow_path = Path(args.yellow) if args.yellow else None
    maps_path = Path(args.maps) if args.maps else None
    out_xlsx = Path(args.out)

    explicit_dists = (
        [d.strip() for d in re.split(r"[,，\s]+", args.districts) if d.strip()]
        if args.districts
        else None
    )
    districts_by_city: dict[str, list[str]] = {}
    all_districts: list[str] = []
    for c in cities:
        dists = get_city_districts(c, registry_dir=reg_dir, explicit_districts=explicit_dists)
        districts_by_city[c["name"]] = dists
        for d in dists:
            if d not in all_districts:
                all_districts.append(d)

    official_recs, off_stats = load_official_records(cities, preset, reg_dir, all_districts)
    iyp_recs, iyp_stats = load_iyp_records(cities, preset, yellow_path, all_districts)
    gm_main_recs, gm_other_recs, gm_stats, gm_cats_main, gm_cats_other = load_gm_records(
        cities, preset, maps_path, districts_by_city
    )

    all_recs = official_recs + iyp_recs + gm_main_recs
    clusters, merge_stats = merge_records(all_recs, preset)
    consolidated = [consolidate_cluster(c, preset) for c in clusters]

    city_order = {c["name"]: idx for idx, c in enumerate(cities)}
    secondary_nature = preset.get("secondary_nature") or "相關店家（可能附設教學）"
    nature_list = [
        "立案補習班",
        "立案補習班（兼營）",
        "補習班（名冊查無，可能停業或改名）",
        "工作室・未立案教室",
        secondary_nature,
    ]
    nature_order = {n: idx for idx, n in enumerate(nature_list)}

    consolidated.sort(
        key=lambda r: (
            city_order.get(r["city"], 99),
            r["dist"],
            nature_order.get(r["nature"], 99),
            r["name"],
        )
    )

    main_headers = [
        "編號", "縣市", "行政區", "名稱", "類型", "性質",
        "地址", "電話", "信心等級", "電話來源",
        "立案名稱", "立案類別", "地圖分類", "地圖評分", "來源網址", "備註",
    ]
    main_rows: list[list[Any]] = [main_headers]
    for idx, r in enumerate(consolidated, start=1):
        main_rows.append([
            idx, r["city"], r["dist"], r["name"], r["type"], r["nature"],
            r["addr"], r["phone"], r["confidence"], r["phone_source"],
            r["official_name"], r["official_cat"], r["gm_cat"], r["gm_rating"],
            r["url"], r["note"],
        ])

    city_nature_counts: Counter = Counter((r["city"], r["nature"]) for r in consolidated)
    conf_counts: Counter = Counter(r["confidence"] for r in consolidated)
    type_counts: Counter = Counter(r["type"] for r in consolidated)
    city_counts: Counter = Counter(r["city"] for r in consolidated)
    nature_counts: Counter = Counter(r["nature"] for r in consolidated)

    city_label = "＋".join(c["name"] for c in cities)
    title = args.title or f"{city_label} {preset.get('label', preset['id'])}名單"
    type_options = list(preset.get("types") or [])
    if len(type_options) >= 2:
        type_options.append(preset.get("combined_label") or "＋".join(type_options))

    info_rows: list[list[Any]] = [
        ["項目", "說明 / 數值"],
        ["資料名稱", title],
        ["資料日期", args.date],
        ["資料來源 1", "教育部全國立案短期補習班 OpenData（bsb.kh.edu.tw），搭配臺北市教育局 CSV 或教育部查詢系統補齊電話"],
        ["資料來源 2", "中華黃頁（iyp.com.tw）"],
        ["資料來源 3", "Google 地圖列表搜尋"],
        ["", ""],
        ["【欄位說明】", ""],
        ["編號", "流水號（依縣市、行政區、性質、名稱排序）"],
        ["縣市", "／".join(c["name"] for c in cities)],
        ["行政區", "所屬行政區（地圖無區名時由搜尋 query 推定，若與官方或黃頁合併則採已驗證之行政區）"],
        ["名稱", "教室或店家名稱（優先順序：官方名冊＞黃頁＞地圖）"],
        ["類型", "／".join(type_options) if type_options else preset.get("default_type", "")],
        ["性質", "／".join(nature_list)],
        ["地址", "完整地址（含縣市及行政區）"],
        ["電話", "統一格式：市話含區碼（如 02-XXXX-XXXX），手機 09XX-XXX-XXX；若各來源不一致則並陳"],
        ["信心等級", "A／B／C（定義見下方）"],
        ["電話來源", "提供電話之資料來源（官方名冊、黃頁、地圖）"],
        ["立案名稱", "教育部立案短期補習班登記名稱（非立案者為空）"],
        ["立案類別", "教育部立案短期補習班登記類別（非立案者為空）"],
        ["地圖分類", "Google 地圖原始商家分類"],
        ["地圖評分", "Google 地圖星等評分"],
        ["來源網址", "中華黃頁／Google 地圖來源連結"],
        ["備註", "跨來源比對方式、同電話不同地址警示、僅黃頁電話警示或電話不一致明細"],
        ["", ""],
        ["【信心等級定義】", ""],
        ["A", "兩個以上不同來源的電話一致"],
        ["B", "只有官方名冊或地圖其中一個來源有電話"],
        ["C", "沒有電話、只有黃頁有電話（資料可能過時），或不同來源的電話完全不一致（兩者皆列出並註明於備註）"],
        ["", ""],
        ["【各來源筆數統計】", ""],
    ]

    for code, cstat in off_stats.get("cities", {}).items():
        info_rows.append([
            f"{cstat['name']}立案補習班（city_{code}.json）",
            f"讀入 {cstat['read']} 筆，收錄 {cstat['kept']} 筆",
        ])
    if yellow_path:
        info_rows.append([
            f"中華黃頁（{yellow_path.name}）",
            f"讀入 {iyp_stats['iyp_read']} 筆，符合條件 {iyp_stats['iyp_kept_raw']} 筆，同網址去重後收錄 {iyp_stats['iyp_kept']} 筆（另剔除排除類 {len(iyp_stats['iyp_excluded'])} 筆）",
        ])
    if maps_path:
        info_rows.append([
            f"Google 地圖（{maps_path.name}）",
            f"讀入 {gm_stats['gm_read']} 筆，同網址去重後 {gm_stats['gm_unique_url']} 筆；主表收錄 {gm_stats['gm_kept']} 筆，移入「地圖其他結果」 {gm_stats['gm_other']} 筆",
        ])
    info_rows.append([
        "合併後總筆數",
        f"{len(consolidated)} 筆（電話合併 {merge_stats['phone']}、地址合併 {merge_stats['addr']}、名稱合併 {merge_stats['name']}；同電話不同地址未合併 {merge_stats['blocked_phone_diff_addr']} 組）",
    ])
    info_rows.append(["", ""])
    info_rows.append(["【縣市 × 性質筆數】", ""])
    for c in cities:
        cname = c["name"]
        for n in nature_list:
            info_rows.append([f"{cname}｜{n}", city_nature_counts[(cname, n)]])
        info_rows.append([f"{cname} 小計", city_counts[cname]])
    info_rows.append(["", ""])
    info_rows.append(["【各性質總計】", ""])
    for n in nature_list:
        info_rows.append([n, nature_counts[n]])
    info_rows.append(["", ""])
    info_rows.append(["【信心等級分布】", ""])
    for lv in ["A", "B", "C"]:
        info_rows.append([f"信心等級 {lv}", conf_counts[lv]])
    info_rows.append(["", ""])
    info_rows.append(["【類型分布】", ""])
    for tp, cnt in type_counts.most_common():
        info_rows.append([tp, cnt])

    gm_other_recs.sort(key=lambda r: (city_order.get(r["city"], 99), r["dist"], r["gm_cat"], r["name"]))
    other_headers = ["編號", "縣市", "行政區", "名稱", "地圖分類", "地圖評分", "地址", "電話", "來源網址", "搜尋關鍵字"]
    other_rows: list[list[Any]] = [other_headers]
    for idx, r in enumerate(gm_other_recs, start=1):
        other_rows.append([
            idx, r["city"], r["dist"], r["name"], r["gm_cat"],
            r["gm_rating"], r["addr"], r["phone"], r["url"], r["query"],
        ])

    sheets = [
        {
            "name": "名單",
            "rows": main_rows,
            "autofilter": True,
            "freeze_top": True,
            "header_style": True,
            "col_widths": [7, 9, 9, 28, 12, 22, 34, 18, 10, 18, 30, 20, 14, 10, 38, 32],
        },
        {
            "name": "說明",
            "rows": info_rows,
            "autofilter": False,
            "freeze_top": False,
            "header_style": True,
            "col_widths": [38, 78],
        },
        {
            "name": "地圖其他結果",
            "rows": other_rows,
            "autofilter": True,
            "freeze_top": True,
            "header_style": True,
            "col_widths": [7, 9, 9, 30, 16, 10, 34, 18, 38, 28],
        },
    ]

    writer_used = write_workbook(sheets, out_xlsx)

    print(f"Wrote {out_xlsx} via {writer_used}", flush=True)
    print("Source stats:", json.dumps({
        "official": off_stats,
        "iyp_read": iyp_stats["iyp_read"],
        "iyp_kept": iyp_stats["iyp_kept"],
        "iyp_excluded_count": len(iyp_stats["iyp_excluded"]),
        "gm_read": gm_stats["gm_read"],
        "gm_unique_url": gm_stats["gm_unique_url"],
        "gm_kept": gm_stats["gm_kept"],
        "gm_other": gm_stats["gm_other"],
    }, ensure_ascii=False))
    print("Merge stats:", dict(merge_stats), "Total output:", len(consolidated))
    print("City x Nature:", {f"{k[0]}|{k[1]}": v for k, v in sorted(city_nature_counts.items())})
    print("Confidence:", dict(conf_counts))
    print("Type:", dict(type_counts))


if __name__ == "__main__":
    main()
