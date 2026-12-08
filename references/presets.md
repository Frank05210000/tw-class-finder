# Preset 設定說明與 Playwright 安裝

## 一、內建 Preset

### 1. `dance_music`（舞蹈／音樂教室）
- **教育部名冊主類別**：`音樂、舞蹈類`
- **名冊／跨類別兼營關鍵字**：音樂、舞、鋼琴、琴、樂器、芭蕾、爵士、街舞、聲樂、提琴、管樂、吉他、打擊、鼓、山葉、YAMAHA、河合、KAWAI、奧福、律動、歌唱、樂團
- **類型分類**：`舞蹈`、`音樂`、`舞蹈＋音樂`（會先忽略「爵士鼓」，避免誤判為「爵士舞」）
- **中華黃頁分類**：
  - 直接收錄（排除純瑜珈）：`education/dancing-yoga`、`leisure/music-class`
  - 樂器行（預設 `樂器行（可能附設教學）`，若含教學／教室／音樂班／課程則改為教室）：`leisure/pianos`、`leisure/musical-instruments`
  - 關鍵字過濾後收錄：`education/talent-learning`、`leisure/performance-groups`
- **Google 地圖查詢關鍵字（預設 9 組）**：
  `舞蹈教室`、`音樂教室`、`鋼琴教室`、`街舞教室`、`芭蕾舞教室`、`吉他教室`、`小提琴教室`、`打擊樂教室`、`樂器行`
  （若只需快速涵蓋主要教室，可在跑 `maps.py` 時用 `--keywords 舞蹈教室,音樂教室,鋼琴教室` 縮減查詢次數）

### 2. `art`（美術／書法／攝影／美工設計／圍棋教室）
- **教育部名冊主類別**：`美術、書法、攝影、美工設計、圍棋類`
- **名冊／跨類別兼營關鍵字**：美術、畫室、繪畫、素描、水彩、油畫、壓克力、書法、硬筆、國畫、水墨、攝影、美工、設計、圍棋、棋院、象棋、陶藝、捏塑、黏土、版畫、插畫、漫畫、藝文
- **類型分類**：`美術・書法`、`圍棋`、`攝影・設計`（複數命中時標示 `綜合才藝`）
- **中華黃頁分類**：
  - 直接收錄：`leisure/chess-clubs`
  - 附設教學店家（預設 `畫廊（可能附設教學）`，含教學／教室／課程時改為教室）：`leisure/art-galleries`
  - 關鍵字過濾後收錄：`education/talent-learning`、`education/training-courses`
- **Google 地圖查詢關鍵字（預設 6 組）**：
  `美術教室`、`畫室`、`兒童美術`、`書法教室`、`圍棋教室`、`攝影教室`

---

## 二、自訂 Preset JSON 格式

若要擴充成「安親」「程式」「語文」「武術」等其他才藝，只需建立一個 JSON 檔，執行各腳本時傳入 `--preset path/to/custom.json` 即可：

```json
{
  "id": "coding",
  "label": "程式／機器人教室",
  "official_categories": ["資訊類"],
  "name_keywords": ["程式", "Python", "Scratch", "機器人", "樂高", "STEAM", "創客", "AI", "編程", "電競", "APCS"],
  "dance_or_primary_exclude_keywords": [],
  "exclude_keywords": ["網咖", "維修", "租賃"],
  "secondary_nature": "相關店家（可能附設教學）",
  "teach_keywords": ["教學", "教室", "課程", "培訓", "夏令營", "冬令營"],
  "iyp_direct_cats": ["education/computers"],
  "iyp_secondary_cats": [],
  "iyp_keyword_cats": ["education/talent-learning", "education/training-courses"],
  "iyp_exclude_if_no_keyword": {},
  "map_queries": ["兒童程式教室", "機器人教室", "電腦補習班"],
  "gm_teach_cats": ["電腦培訓學校", "教育機構", "教育中心", "補習班", "課後補習班", "學校中心"],
  "gm_secondary_cats": [],
  "gm_exclude_cats": ["電腦店", "電腦維修服務", "網吧", "共同工作空間"],
  "gm_teach_cat_patterns": ["學院", "學校", "補習班", "教室", "中心", "培訓"],
  "gm_secondary_cat_patterns": [],
  "types": ["程式", "機器人"],
  "combined_label": "程式＋機器人",
  "default_type": "程式",
  "type_ignore_phrases": [],
  "type_signals": {
    "程式": ["程式", "Python", "Scratch", "APCS", "編程", "軟體", "資訊"],
    "機器人": ["機器人", "樂高", "創客", "積木", "STEAM"]
  },
  "iyp_cat_type_hints": {
    "education/computers": "程式"
  },
  "generic_name_cores": ["程式教室", "機器人教室", "電腦補習班"],
  "extra_strip_tokens": ["程式", "機器人", "資訊"]
}
```

> 教育部名冊實際存在的 14 個類別名稱（供設定 `official_categories` 參考）：
> `文理類`、`外語類`、`資訊類`、`音樂、舞蹈類`、`美術、書法、攝影、美工設計、圍棋類`、`商類：珠算、心算、會計`、`家政、插花、烹飪類`、`美容、美髮理髮類`、`縫紉類`、`瑜珈類`、`速讀類`、`法政類`、`電機、汽車修護、建築、工藝、製圖類`、`其他類`。

---

## 三、行政區清單說明

- **內建**：已內建 `臺北市`（12 區）與 `新北市`（29 區）完整行政區清單。
- **其他縣市**：
  1. 在 `maps.py` 傳入 `--registry-dir <名冊資料夾>`，會自動從下載的 `city_<代碼>.json` 地址中抽出該縣市的鄉鎮市區清單；或
  2. 直接用 `--districts 西屯區,北屯區,南屯區`（或 `--districts-file`）指定想跑的區域。

---

## 四、Playwright 安裝方式（建議使用 venv）

系統預設 Python 可能未安裝 `playwright`，建議用獨立虛擬環境安裝，避免影響全域套件：

```bash
python3 -m venv ~/.venvs/tw-class-finder
source ~/.venvs/tw-class-finder/bin/activate
pip install playwright
playwright install chromium
```

之後執行 Google 地圖查詢時使用該 venv 的 Python：

```bash
~/.venvs/tw-class-finder/bin/python scripts/maps.py --help
```

`registry.py`、`yellow.py`、`build.py` 不需要 Playwright，直接用系統 `python3` 即可執行。
