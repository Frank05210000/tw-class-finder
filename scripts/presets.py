"""City metadata (all 22 Taiwan cities/counties), built-in districts, and preset definitions."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from twaddr import extract_dist_from_addr

# Full 22-city list from data.gov.tw dataset 16461 (bsb.kh.edu.tw opendata)
CITIES: list[dict[str, str]] = [
    {"code": "20", "name": "臺北市", "iyp_city": "Taipei", "area_code": "02"},
    {"code": "21", "name": "新北市", "iyp_city": "NewTaipei", "area_code": "02"},
    {"code": "24", "name": "基隆市", "iyp_city": "Keelung", "area_code": "02"},
    {"code": "33", "name": "桃園市", "iyp_city": "Taoyuan", "area_code": "03"},
    {"code": "35", "name": "新竹市", "iyp_city": "Hsinchu", "area_code": "03"},
    {"code": "36", "name": "新竹縣", "iyp_city": "Hsinchu", "area_code": "03"},
    {"code": "37", "name": "苗栗縣", "iyp_city": "Miaoli", "area_code": "037"},
    {"code": "38", "name": "花蓮縣", "iyp_city": "Hualien", "area_code": "03"},
    {"code": "39", "name": "宜蘭縣", "iyp_city": "Yilan", "area_code": "03"},
    {"code": "42", "name": "臺中市", "iyp_city": "Taichung", "area_code": "04"},
    {"code": "47", "name": "彰化縣", "iyp_city": "Changhua", "area_code": "04"},
    {"code": "49", "name": "南投縣", "iyp_city": "Nantou", "area_code": "049"},
    {"code": "52", "name": "嘉義市", "iyp_city": "Chiayi", "area_code": "05"},
    {"code": "53", "name": "嘉義縣", "iyp_city": "Chiayi", "area_code": "05"},
    {"code": "55", "name": "雲林縣", "iyp_city": "Yunlin", "area_code": "05"},
    {"code": "62", "name": "臺南市", "iyp_city": "Tainan", "area_code": "06"},
    {"code": "69", "name": "澎湖縣", "iyp_city": "all", "area_code": "06"},
    {"code": "70", "name": "高雄市", "iyp_city": "Kaohsiung", "area_code": "07"},
    {"code": "82", "name": "金門縣", "iyp_city": "Kinmen", "area_code": "082"},
    {"code": "83", "name": "連江縣", "iyp_city": "all", "area_code": "0836"},
    {"code": "87", "name": "屏東縣", "iyp_city": "Pingtung", "area_code": "08"},
    {"code": "89", "name": "臺東縣", "iyp_city": "Taitung", "area_code": "089"},
]

CITY_BY_CODE = {c["code"]: c for c in CITIES}
CITY_BY_NAME = {c["name"]: c for c in CITIES}

TAIPEI_DISTRICTS = [
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
]

NEW_TAIPEI_DISTRICTS = [
    "板橋區", "三重區", "中和區", "永和區", "新莊區", "新店區",
    "樹林區", "鶯歌區", "三峽區", "淡水區", "汐止區", "瑞芳區",
    "土城區", "蘆洲區", "五股區", "泰山區", "林口區", "深坑區",
    "石碇區", "坪林區", "三芝區", "石門區", "八里區", "平溪區",
    "雙溪區", "貢寮區", "金山區", "萬里區", "烏來區",
]

BUILTIN_DISTRICTS: dict[str, list[str]] = {
    "20": TAIPEI_DISTRICTS,
    "21": NEW_TAIPEI_DISTRICTS,
}


def resolve_city(token: str) -> dict[str, str]:
    """Resolve city name (臺/台, with or without 市/縣) or bsb city code to city dict."""
    t = token.strip().replace("台", "臺")
    if t in CITY_BY_CODE:
        return CITY_BY_CODE[t]
    if t in CITY_BY_NAME:
        return CITY_BY_NAME[t]
    for c in CITIES:
        if c["name"].rstrip("市縣") == t:
            return c
    raise ValueError(f"Unknown Taiwan city/county: {token!r}")


def resolve_cities(spec: str) -> list[dict[str, str]]:
    """Parse comma-separated city names or codes into deduplicated ordered list."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for part in re.split(r"[,，、\s]+", spec.strip()):
        if not part:
            continue
        c = resolve_city(part)
        if c["code"] not in seen:
            seen.add(c["code"])
            out.append(c)
    if not out:
        raise ValueError("No valid cities specified.")
    return out


def extract_districts_from_registry_records(records: list[dict[str, Any]], city_name: str = "") -> list[str]:
    """Infer valid district/township list from official registry addresses (ordered by frequency)."""
    counts: Counter[str] = Counter()
    for r in records:
        addr = r.get("地址", "")
        d = extract_dist_from_addr(addr, city_name=city_name)
        if d and (len(d) >= 3 or d.endswith("區")) and not re.search(r"[路街段巷弄號樓]", d):
            counts[d] += 1
    min_count = 2 if len(records) >= 50 else 1
    return [d for d, cnt in counts.most_common() if cnt >= min_count]


def get_city_districts(
    city_info: dict[str, str],
    registry_dir: Path | None = None,
    explicit_districts: list[str] | None = None,
) -> list[str]:
    """Return district list: explicit -> built-in -> auto-extracted from registry JSON."""
    if explicit_districts:
        return explicit_districts
    code = city_info["code"]
    if code in BUILTIN_DISTRICTS:
        return list(BUILTIN_DISTRICTS[code])
    if registry_dir is not None:
        reg_path = registry_dir / f"city_{code}.json"
        if reg_path.exists():
            data = json.loads(reg_path.read_text(encoding="utf-8"))
            return extract_districts_from_registry_records(data, city_name=city_info["name"])
    return []


BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "dance_music": {
        "id": "dance_music",
        "label": "舞蹈／音樂教室",
        "official_categories": ["音樂、舞蹈類"],
        "name_keywords": [
            "音樂", "舞", "鋼琴", "琴", "樂器", "芭蕾", "爵士", "街舞", "聲樂",
            "提琴", "管樂", "吉他", "打擊", "鼓", "山葉", "YAMAHA", "河合", "KAWAI",
            "奧福", "律動", "歌唱", "樂團",
        ],
        "dance_name_keywords": ["舞", "芭蕾", "街舞", "律動", "拉丁", "國標", "探戈", "佛朗明哥", "有氧"],
        "exclude_keywords": ["健身房", "健身", "FITNESS", "GYM"],
        "secondary_nature": "樂器行（可能附設教學）",
        "teach_keywords": ["教學", "教室", "音樂班", "課程"],
        "iyp_direct_cats": ["education/dancing-yoga", "leisure/music-class"],
        "iyp_secondary_cats": ["leisure/pianos", "leisure/musical-instruments"],
        "iyp_keyword_cats": ["education/talent-learning", "leisure/performance-groups"],
        "iyp_exclude_if_no_keyword": {
            "education/dancing-yoga": {
                "exclude_if": ["瑜珈", "瑜伽"],
                "unless": ["舞", "芭蕾", "街舞", "律動", "拉丁", "國標", "探戈", "佛朗明哥", "有氧"],
            }
        },
        "map_queries": [
            "舞蹈教室", "音樂教室", "鋼琴教室", "街舞教室", "芭蕾舞教室",
            "吉他教室", "小提琴教室", "打擊樂教室", "樂器行",
        ],
        "gm_teach_cats": [
            "舞蹈學院", "芭蕾舞學校", "音樂學校", "音樂學院", "鼓樂學校",
            "藝術學校", "教育機構", "教育中心", "補習班", "課後補習班", "學校中心",
            "鋼琴導師", "鋼琴老師", "音樂教練", "音樂教師", "結他導師", "吉他教師", "聲樂老師",
            "有氧舞蹈班", "舞蹈團", "舞蹈會館", "藝術工作室", "藝術中心",
            "藝術團體", "藝術表演團體", "私人教練",
        ],
        "gm_secondary_cats": [
            "樂器店", "樂器行", "結他店", "鋼琴店", "小提琴用品店",
            "二手樂器店", "樂器維修店",
        ],
        "gm_exclude_cats": [
            "多功能室設施", "排練工作室", "現場音樂表演場地", "演藝劇場", "表演場地",
            "音樂廳", "錄音室", "音樂製作", "瑜伽練習室", "普拉提中心", "瑜伽靜修中心",
            "健身室", "空中運動中心", "運動協會", "共同工作空間", "公司辦公室",
            "歌舞廳", "俱樂部", "畫室", "話劇團", "兒童活動小組", "協會或機構",
            "音樂協會", "政府辦事處", "社會福利中心", "工會", "經理人公司",
            "歷史建築", "舞蹈用品店", "鋼琴調音服務", "樂器租賃服務", "餐廳",
        ],
        "gm_teach_cat_patterns": [
            "學院", "學校", "導師", "教師", "老師", "教練", "補習班",
            "舞蹈班", "教室", "舞團", "舞蹈團", "藝術工作室", "舞蹈會館",
        ],
        "gm_secondary_cat_patterns": ["樂器行", "樂器店", "琴行", "琴店", "鋼琴店", "吉他店", "結他店", "提琴"],
        "gm_empty_cat_exclude_name": ["排練場"],
        "types": ["舞蹈", "音樂"],
        "combined_label": "舞蹈＋音樂",
        "default_type": "音樂",
        "type_ignore_phrases": ["爵士鼓"],
        "type_signals": {
            "舞蹈": [
                "舞", "芭蕾", "街舞", "有氧", "拉丁", "國標", "探戈", "佛朗明哥",
                "律動", "踢踏", "韻律", "爵士舞", "現代舞", "民族舞", "肚皮舞",
            ],
            "音樂": [
                "音樂", "鋼琴", "琴", "樂器", "聲樂", "提琴", "管樂", "吉他", "結他",
                "打擊", "鼓", "山葉", "YAMAHA", "河合", "KAWAI", "奧福", "歌唱",
                "樂團", "長笛", "烏克麗麗", "薩克斯風", "二胡", "國樂", "弦樂", "木琴",
                "合奏", "合唱", "演奏", "樂坊", "琴行", "琴房", "琴韻", "爵士樂", "豎琴",
                "口琴", "大提琴", "小提琴", "電吉他", "木吉他", "貝斯",
            ],
        },
        "iyp_cat_type_hints": {
            "education/dancing-yoga": "舞蹈",
            "leisure/music-class": "音樂",
            "leisure/pianos": "音樂",
            "leisure/musical-instruments": "音樂",
        },
        "generic_name_cores": [
            "教授鋼琴", "鋼琴教授", "山葉鋼琴", "山葉音樂教室", "山葉音樂",
            "功學社音樂中心", "功學社音樂中心股份", "梅苓全人音樂", "音樂教室", "舞蹈教室",
        ],
        "extra_strip_tokens": ["音樂", "舞蹈", "舞", "教室", "工作室", "學苑", "學院", "學校", "中心", "樂器", "樂坊"],
    },
    "art": {
        "id": "art",
        "label": "美術／書法／攝影／美工設計／圍棋教室",
        "official_categories": ["美術、書法、攝影、美工設計、圍棋類"],
        "name_keywords": [
            "美術", "畫室", "繪畫", "素描", "水彩", "油畫", "壓克力", "書法", "硬筆",
            "國畫", "水墨", "攝影", "美工", "設計", "圍棋", "棋院", "象棋",
            "陶藝", "捏塑", "黏土", "版畫", "插畫", "漫畫", "兒童美術", "創意美術", "藝文",
        ],
        "exclude_keywords": ["健身房", "健身", "FITNESS", "GYM"],
        "secondary_nature": "畫廊（可能附設教學）",
        "teach_keywords": ["教學", "教室", "課程", "美術班", "畫室", "研習"],
        "iyp_direct_cats": ["leisure/chess-clubs"],
        "iyp_secondary_cats": ["leisure/art-galleries"],
        "iyp_keyword_cats": ["education/talent-learning", "education/training-courses"],
        "iyp_exclude_if_no_keyword": {},
        "map_queries": ["美術教室", "畫室", "兒童美術", "書法教室", "圍棋教室", "攝影教室"],
        "gm_teach_cats": [
            "藝術學校", "藝術中心", "藝術工作室", "繪畫班", "畫室",
            "教育機構", "教育中心", "補習班", "課後補習班", "學校中心",
            "書法班", "圍棋學校", "攝影學校", "手工藝學校",
        ],
        "gm_secondary_cats": ["畫廊", "藝廊", "藝術畫廊"],
        "gm_exclude_cats": [
            "美術用品店", "文具店", "印刷店", "影印店", "攝影器材店", "照相館",
            "裱框店", "咖啡廳", "餐廳", "健身室", "瑜伽練習室", "共同工作空間",
            "公司辦公室", "博物館", "美術館", "政府辦事處",
        ],
        "gm_teach_cat_patterns": ["學院", "學校", "導師", "教師", "老師", "補習班", "教室", "畫室", "棋院", "藝術工作室"],
        "gm_secondary_cat_patterns": ["畫廊", "藝廊"],
        "gm_empty_cat_exclude_name": ["美術館", "博物館"],
        "types": ["美術・書法", "圍棋", "攝影・設計"],
        "combined_label": "綜合才藝",
        "default_type": "美術・書法",
        "type_ignore_phrases": [],
        "type_signals": {
            "美術・書法": [
                "美術", "畫室", "繪畫", "素描", "水彩", "油畫", "壓克力", "書法", "硬筆",
                "國畫", "水墨", "陶藝", "捏塑", "黏土", "版畫", "插畫", "漫畫", "畫廊", "藝術",
            ],
            "圍棋": ["圍棋", "棋院", "棋社", "棋藝", "象棋"],
            "攝影・設計": ["攝影", "美工", "設計", "平面設計", "室內設計", "視覺設計"],
        },
        "iyp_cat_type_hints": {
            "leisure/chess-clubs": "圍棋",
            "leisure/art-galleries": "美術・書法",
        },
        "generic_name_cores": ["美術教室", "畫室", "圍棋教室", "書法教室", "兒童美術"],
        "extra_strip_tokens": ["美術", "畫室", "書法", "攝影", "圍棋", "棋院", "教室", "工作室", "中心"],
    },
}


def load_preset(spec: str) -> dict[str, Any]:
    """Load built-in preset by name or custom preset from a JSON file path."""
    if spec in BUILTIN_PRESETS:
        return json.loads(json.dumps(BUILTIN_PRESETS[spec], ensure_ascii=False))
    p = Path(spec)
    if not p.exists():
        avail = ", ".join(BUILTIN_PRESETS.keys())
        raise ValueError(f"Unknown preset {spec!r} (built-in: {avail}, or provide a JSON file path).")
    custom = json.loads(p.read_text(encoding="utf-8"))
    base = json.loads(json.dumps(BUILTIN_PRESETS["dance_music"], ensure_ascii=False))
    # Reset dance_music-specific defaults when loading a custom preset unless explicitly kept
    for k in (
        "official_categories", "name_keywords", "iyp_direct_cats", "iyp_secondary_cats",
        "iyp_keyword_cats", "iyp_exclude_if_no_keyword", "map_queries", "gm_teach_cats",
        "gm_secondary_cats", "gm_exclude_cats", "gm_teach_cat_patterns",
        "gm_secondary_cat_patterns", "gm_empty_cat_exclude_name", "types",
        "type_ignore_phrases", "type_signals", "iyp_cat_type_hints",
        "generic_name_cores", "extra_strip_tokens",
    ):
        if k not in custom:
            base[k] = [] if isinstance(base[k], list) else {}
    base.update(custom)
    return base
