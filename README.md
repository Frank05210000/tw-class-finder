# tw-class-finder｜台灣各類才藝教室／補習班名單收集 Skill

一個給 Claude Code（或其他支援 Agent Skills 的工具）用的 skill：
替台灣**任何縣市**收集指定類別教室或補習班（預設提供「舞蹈／音樂」`dance_music` 與「美術／書法／圍棋／攝影」`art`，也可自訂成安親、程式、語言等）的**名稱、地址、電話**，自動跨來源合併去重、標記性質分類與 **A／B／C 信心等級**，並輸出可直接開篩選器的 Excel（`.xlsx`）。

## 特色

- **三個公開來源交叉比對**：
  1. **教育部全國短期補習班名冊**（`bsb.kh.edu.tw` 全台 22 縣市 OpenData，搭配臺北市教育局 CSV 或教育部系統查詢補齊電話）
  2. **中華黃頁**（`iyp.com.tw` 分類爬取）
  3. **Google 地圖**（Playwright 列表搜尋，依「行政區 × 關鍵字」拆開以突破單次 120 筆上限）
- **工作室也收錄，性質清楚區分**：區分「立案補習班」「立案補習班（兼營）」「補習班（名冊查無，可能停業或改名）」「工作室・未立案教室」「附設教學店家（如樂器行）」，方便在 Excel 用自動篩選器快速過濾。
- **防錯合與過時提醒**：
  - 同電話但不同地址（如連鎖總機、百貨櫃位）不強制合併，並在備註提醒。
  - 同一棟大樓不同樓層不合併。
  - 只出現在黃頁的資料標記為信心等級 C（資料可能過時）。
  - 健身房、瑜珈教室（無舞蹈）、場地租借、錄音室自動移至「地圖其他結果」工作表，不污染主表。
- **只用 Python 標準函式庫即可產出 `.xlsx`**：合併與寫出 Excel 內建純標準函式庫 OpenXML 寫入器（若環境有裝 `openpyxl` 也會自動優先使用）；僅 Google 地圖列表爬取需安裝 Playwright。

## 信心等級

| 等級 | 定義 |
|---|---|
| **A** | 兩個以上不同來源的電話一致 |
| **B** | 只有「官方名冊」或「Google 地圖」其中一個來源有電話 |
| **C** | 沒有電話、只有黃頁有電話（資料可能過時），或不同來源電話不一致（兩者皆列出於備註） |

## 安裝

```bash
git clone https://github.com/Frank05210000/tw-class-finder ~/.claude/skills/tw-class-finder
```

若需要執行 Google 地圖列表搜尋（`scripts/maps.py`），建議在獨立 venv 安裝 Playwright：

```bash
python3 -m venv ~/.venvs/tw-class-finder
source ~/.venvs/tw-class-finder/bin/activate
pip install playwright
playwright install chromium
```

`registry.py`、`yellow.py`、`build.py` 只需 Python 3 標準函式庫即可執行。

## 快速上手

以「臺北市＋新北市、舞蹈／音樂教室（`dance_music`）」為例（建議將資料存放在工作目錄，例如 `/tmp/work`，不要留在 skill 資料夾內）：

```bash
SKILL=~/.claude/skills/tw-class-finder
WORK=/tmp/tw_class_work

# 1. 下載官方名冊並補齊電話
python3 $SKILL/scripts/registry.py --cities 臺北市,新北市 --preset dance_music --out-dir $WORK/data

# 2. 爬取中華黃頁
python3 $SKILL/scripts/yellow.py --cities 臺北市,新北市 --preset dance_music --out $WORK/data/iyp_all.csv

# 3. 預覽 Google 地圖查詢數量與預估時間，再實際執行（可中斷續跑）
python3 $SKILL/scripts/maps.py --cities 臺北市,新北市 --preset dance_music --registry-dir $WORK/data --dry-run
~/.venvs/tw-class-finder/bin/python $SKILL/scripts/maps.py --cities 臺北市,新北市 --preset dance_music --registry-dir $WORK/data --out $WORK/data/gm_all.jsonl

# 4. 合併去重並輸出 Excel（含「名單」「說明」「地圖其他結果」三張工作表）
python3 $SKILL/scripts/build.py --cities 臺北市,新北市 --preset dance_music \
  --registry-dir $WORK/data --yellow $WORK/data/iyp_all.csv --maps $WORK/data/gm_all.jsonl \
  --out $WORK/舞蹈音樂教室_台北新北.xlsx
```

## 檔案結構

```text
SKILL.md                主流程、耗時估計、分工建議、已知陷阱
references/
  sources.md            三個來源網址、欄位、全台 22 縣市代碼表與限制
  rules.md              性質分類、跨來源合併、共用總機保護、信心等級 A/B/C 規則
  presets.md            內建 preset（dance_music / art）與自訂 JSON 格式、Playwright 安裝
scripts/
  twaddr.py             台灣地址、電話、名稱正規化與比對工具（純標準函式庫）
  presets.py            22 縣市代碼、預設行政區、內建 preset 與行政區自動抽取
  registry.py           下載教育部名冊，並透過 data.taipei CSV 或 bsb 查詢補電話
  yellow.py             爬取中華黃頁分類（ld+json）
  maps.py               Google 地圖列表搜尋（Playwright，支援斷點續跑）
  build.py              跨來源合併、分類、分級並輸出 .xlsx（純標準函式庫）
```

## 注意事項

- 請遵守各網站使用規範，各腳本預設均已加入請求間隔（bsb 1.5 秒、黃頁 2～3.5 秒、地圖每查詢 2 秒），請勿移除間隔或大量併發抓取。
- 公開名冊與網路資料仍有更新時間差，實際營業狀態與電話請以撥打確認為準。
- Google 地圖網頁結構偶爾會改版；若 `maps.py` 抓到的筆數突然全空，請檢查開頭的 CSS 選擇器（`div[role="feed"]`、`div.Nv2PK`、`a.hfpxzc`）。

## 授權

MIT
