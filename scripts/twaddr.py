"""Taiwan address, phone number, and name normalization helpers (stdlib only)."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Iterable

CN_NUM_MAP = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

TAIWAN_CITIES_RE = (
    r"(?:臺北市|台北市|新北市|臺北縣|台北縣|基隆市|桃園市|桃園縣|"
    r"新竹市|新竹縣|苗栗縣|臺中市|台中市|臺中縣|台中縣|彰化縣|"
    r"南投縣|雲林縣|嘉義市|嘉義縣|臺南市|台南市|臺南縣|台南縣|"
    r"高雄市|高雄縣|屏東縣|宜蘭縣|花蓮縣|臺東縣|台東縣|澎湖縣|"
    r"金門縣|連江縣)"
)

BASE_STRIP_TOKENS = [
    "短期補習班", "補習班", "技藝", "文理", "語文", "美語",
    "英語", "美術", "珠心算", "圍棋", "書法", "電腦",
    "有限公司", "股份有限公司",
]

BASE_DISTINCTIVE_STRIP_TOKENS = [
    "短期補習班", "補習班", "技藝", "文理", "語文", "音樂", "舞蹈", "舞",
    "教室", "工作室", "學苑", "學院", "學校", "中心", "樂器", "樂坊",
    "畫室", "美術", "書法", "圍棋", "棋院", "有限公司", "股份有限公司",
    "私立",
]


def contains_any(text: str, keywords: Iterable[str]) -> bool:
    if not text:
        return False
    upper = text.upper()
    return any(kw.upper() in upper for kw in keywords if kw)


def cn_to_int_str(token: str) -> str:
    if token.isdigit():
        return str(int(token))
    if token in CN_NUM_MAP:
        return str(CN_NUM_MAP[token])
    if len(token) == 2 and token[0] == "十" and token[1] in CN_NUM_MAP:
        return str(10 + CN_NUM_MAP[token[1]])
    if len(token) == 2 and token[1] == "十" and token[0] in CN_NUM_MAP:
        return str(CN_NUM_MAP[token[0]] * 10)
    if (
        len(token) == 3
        and token[1] == "十"
        and token[0] in CN_NUM_MAP
        and token[2] in CN_NUM_MAP
    ):
        return str(CN_NUM_MAP[token[0]] * 10 + CN_NUM_MAP[token[2]])
    return token


def _prepend_default_area_code(digits: str, default_area_code: str) -> str:
    if not default_area_code or digits.startswith("0"):
        return digits
    if len(digits) == 9 and digits[0] == "9":
        return "0" + digits
    expected_local_lens: dict[str, tuple[int, ...]] = {
        "02": (8,),
        "04": (7, 8),
        "03": (7,),
        "05": (7,),
        "06": (7,),
        "07": (7,),
        "08": (7,),
        "049": (7,),
        "037": (6,),
        "082": (6,),
        "089": (6,),
        "0836": (5,),
    }
    allowed = expected_local_lens.get(default_area_code, (7, 8))
    if len(digits) in allowed:
        return default_area_code + digits
    return digits


def format_taiwan_phone(digits: str) -> str:
    if digits.startswith("09") and len(digits) == 10:
        return f"{digits[:4]}-{digits[4:7]}-{digits[7:]}"
    if digits.startswith("0800") and len(digits) == 10:
        return f"0800-{digits[4:7]}-{digits[7:]}"
    if digits.startswith("0836") and len(digits) == 9:
        return f"0836-{digits[4:]}"
    if len(digits) in (9, 10) and digits.startswith("0"):
        area_len = 3 if digits[:3] in ("037", "049", "082", "089") else 2
        return f"{digits[:area_len]}-{digits[area_len:-4]}-{digits[-4:]}"
    return digits


def parse_phones(raw: str, default_area_code: str = "02") -> list[tuple[str, str]]:
    """Return list of (normalized_digits, formatted_display) from raw phone string."""
    if not raw:
        return []
    results: list[tuple[str, str]] = []
    seen_digits: set[str] = set()
    norm_raw = unicodedata.normalize("NFKC", raw).strip()
    parts = re.split(r"[、,/;]|\s{2,}|(?<=\d)\s+(?=(?:\(0|0\d))", norm_raw)
    for part in parts:
        s = part.strip()
        if not s:
            continue
        ext = ""
        m_ext = re.search(r"(?:#|分機|轉)\s*(\d+)", s)
        if m_ext:
            ext = f"#{m_ext.group(1)}"
            s = s[:m_ext.start()]
        else:
            m_dash_ext = re.match(r"^(\d{7,8})-(\d{3,4})$", s)
            if m_dash_ext:
                s = m_dash_ext.group(1)
                ext = f"#{m_dash_ext.group(2)}"
        digits = re.sub(r"\D", "", s)
        if not digits:
            continue
        if digits.startswith("886"):
            digits = "0" + digits[3:]
        digits = _prepend_default_area_code(digits, default_area_code)
        if len(digits) < 9:
            continue

        fmt = format_taiwan_phone(digits)
        if ext:
            fmt = f"{fmt}{ext}"

        if digits not in seen_digits:
            seen_digits.add(digits)
            results.append((digits, fmt))
    return results


def extract_floors(addr: str) -> set[str]:
    if not addr:
        return set()
    s = unicodedata.normalize("NFKC", addr).upper()
    s = re.sub(r"([一二三四五六七八九十]+)(?=樓)", lambda m: cn_to_int_str(m.group(1)), s)
    floors: set[str] = set()
    for m in re.finditer(r"(B\d+|\d+)\s*(?:樓|F)\b|地下([一二三四五六七八九十\d]+)層|(\d+)層", s):
        if m.group(1):
            floors.add(m.group(1))
        elif m.group(2):
            floors.add("B" + cn_to_int_str(m.group(2)))
        elif m.group(3):
            floors.add(m.group(3))
    return floors


def _strip_city_and_district(s: str, known_districts: Iterable[str] = ()) -> str:
    s = re.sub(r"^\d{3,6}", "", s).strip()
    s = re.sub(rf"^{TAIWAN_CITIES_RE}", "", s).strip()
    for d in known_districts:
        if d and s.startswith(d):
            return s[len(d):].strip()
    m_dist = re.match(r"^([\u4e00-\u9fff]{1,3}?[區鄉鎮市])(?=.+?(?:大道|[路街]))", s)
    if m_dist:
        s = s[len(m_dist.group(1)):].strip()
    return s


def extract_street_keys(addr: str, known_districts: Iterable[str] = ()) -> set[str]:
    """Extract normalized '<road>[<sec>段][<lane>巷][<alley>弄]<num>號' keys (without district)."""
    if not addr:
        return set()
    s = unicodedata.normalize("NFKC", addr).strip().replace("台", "臺")
    s = _strip_city_and_district(s, known_districts)
    s_clean = re.sub(r"\bNo\.?\s*", "", s, flags=re.I)

    road_pat = r"(?:大道|[路街])"
    m_rev = re.search(
        rf"(\d+(?:[-之]\d+)?)\s*號.*?([^\d,，\s]+?{road_pat}(?:[一二三四五六七八九十\d]+段)?(?:\d+巷)?(?:\d+弄)?)",
        s_clean,
    )
    if m_rev and not re.match(rf"^[^\d]*?{road_pat}", s_clean):
        s_clean = f"{m_rev.group(2)}{m_rev.group(1)}號"
    else:
        m_rev2 = re.search(
            rf"(?:^|[,\s])(\d+)\s*([^\d,，\s]+?{road_pat}(?:[一二三四五六七八九十\d]+段)?(?:\d+巷)?(?:\d+弄)?)",
            s_clean,
        )
        if m_rev2 and not re.match(rf"^[^\d]*?{road_pat}", s_clean):
            s_clean = f"{m_rev2.group(2)}{m_rev2.group(1)}號"

    s_clean = re.sub(r"([一二三四五六七八九十]+)(?=[段巷弄號])", lambda m: cn_to_int_str(m.group(1)), s_clean)
    s_clean = re.sub(r"\s+", "", s_clean)
    s_clean = re.sub(r"號+", "號", s_clean)
    s_clean = re.sub(r"(\d+)之(\d+)號", r"\1-\2號", s_clean)
    s_clean = re.sub(r"(\d+)號之(\d+)", r"\1-\2號", s_clean)
    s_clean = re.sub(r"\d+", lambda m: str(int(m.group(0))), s_clean)

    keys: set[str] = set()
    last_road_sec = ""
    for seg in re.split(r"[、,，;；]", s_clean):
        seg = re.sub(r"^[樓號Ff]+", "", seg)
        m = re.search(
            rf"([^\d,，(（樓號Ff]+?{road_pat}(?:\d+段)?)(?:(\d+巷)?(\d+弄)?(\d+(?:-\d+)?號))",
            seg,
        )
        if m:
            last_road_sec = m.group(1)
            lane = m.group(2) or ""
            alley = m.group(3) or ""
            num = m.group(4)
            keys.add(f"{last_road_sec}{lane}{alley}{num}")
        elif last_road_sec:
            m2 = re.match(r"^(?:(\d+巷)?(\d+弄)?(\d+(?:-\d+)?號))", seg)
            if m2:
                lane = m2.group(1) or ""
                alley = m2.group(2) or ""
                num = m2.group(3)
                keys.add(f"{last_road_sec}{lane}{alley}{num}")
    return keys


def norm_addr_key(dist: str, addr: str, known_districts: Iterable[str] = ()) -> str:
    """Normalize address to '<dist>|<road>[<sec>段][<lane>巷][<alley>弄]<num>號'."""
    if not addr or not dist:
        return ""
    keys = extract_street_keys(addr, known_districts)
    if not keys:
        return ""
    primary = sorted(keys)[0]
    return f"{dist}|{primary}"


def format_full_address(city: str, dist: str, raw_addr: str) -> str:
    if not raw_addr:
        return ""
    s = unicodedata.normalize("NFKC", html.unescape(raw_addr)).strip().replace("台", "臺")
    s = re.sub(r"^\d{3,6}\s*", "", s)
    s = re.sub(rf"^{TAIWAN_CITIES_RE}\s*", "", s)
    if dist and s.startswith(dist):
        s = s[len(dist):].strip()
    if dist and s.startswith(dist):
        s = s[len(dist):].strip()
    prefix = f"{city}{dist}"
    return f"{prefix}{s}" if prefix else s


def extract_dist_from_addr(addr: str, city_name: str = "", known_districts: Iterable[str] = ()) -> str:
    """Extract township/district (e.g. '大安區', '竹北市', '永靖鄉') from address."""
    if not addr:
        return ""
    s = unicodedata.normalize("NFKC", html.unescape(addr)).strip().replace("台", "臺")
    s = re.sub(r"^\d{3,6}\s*", "", s)
    if city_name:
        norm_city = city_name.replace("台", "臺")
        if s.startswith(norm_city):
            s = s[len(norm_city):].strip()
    s = re.sub(rf"^{TAIWAN_CITIES_RE}\s*", "", s)
    for d in known_districts:
        if d and s.startswith(d):
            return d
    m = re.match(r"^([\u4e00-\u9fff]{1,3}?[區鄉鎮市])", s)
    if not m:
        return ""
    dist = m.group(1)
    if dist in {"本市", "本區", "本縣", "中市", "北市", "高市", "南市"}:
        return ""
    return dist


def norm_name_core(name: str, extra_strip_tokens: Iterable[str] = ()) -> str:
    s = unicodedata.normalize("NFKC", html.unescape(name)).strip()
    s = re.sub(r"\(.*?\)", "", s)
    s = re.split(r"[|｜]", s)[0]
    s = re.sub(r"^.*?附設", "", s)
    s = re.sub(rf"^{TAIWAN_CITIES_RE}", "", s)
    s = re.sub(r"^私立", "", s)
    tokens = list(BASE_STRIP_TOKENS) + [t for t in extra_strip_tokens if t not in BASE_STRIP_TOKENS]
    for tok in tokens:
        s = s.replace(tok, "")
    s = re.sub(r"第[一二三四五六七八九十\d]+分班$", "", s)
    s = re.sub(r"[\s\-_・·.。,、!！]+", "", s)
    return s.lower()


def distinctive_tokens(name: str, extra_strip_tokens: Iterable[str] = ()) -> tuple[set[str], set[str]]:
    s = unicodedata.normalize("NFKC", html.unescape(name)).lower()
    s = re.sub(rf"^{TAIWAN_CITIES_RE}.*?私立", "", s)
    s = re.sub(r"^.*?附設", "", s)
    tokens = list(BASE_DISTINCTIVE_STRIP_TOKENS) + [
        t for t in extra_strip_tokens if t not in BASE_DISTINCTIVE_STRIP_TOKENS
    ]
    for tok in tokens:
        s = s.replace(tok.lower(), " ")
    cjk = set(re.findall(r"[\u4e00-\u9fff]", s))
    eng = set(re.findall(r"[a-z]{3,}", s))
    return cjk, eng


def names_compatible_at_addr(n1: str, n2: str, extra_strip_tokens: Iterable[str] = ()) -> bool:
    c1, e1 = distinctive_tokens(n1, extra_strip_tokens)
    c2, e2 = distinctive_tokens(n2, extra_strip_tokens)
    if len(c1 & c2) >= 2 or len(e1 & e2) >= 1:
        return True
    if len(c1 & c2) >= 1 and (c1 <= c2 or c2 <= c1):
        return True
    return False
