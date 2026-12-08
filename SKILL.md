---
name: tw-class-finder
description: 替台灣任何縣市收集指定類別教室或短期補習班（如舞蹈教室、音樂教室、鋼琴教室、美術畫室、書法、圍棋、安親、程式等）的名稱、地址與電話，整併教育部立案名冊、中華黃頁與 Google 地圖三個來源，附上性質分類與 A/B/C 信心等級並輸出可篩選的 Excel（.xlsx）。當使用者說要找舞蹈教室、音樂教室、才藝班、補習班的名單、地址、電話，或問「某地區有哪些 XX 教室／補習班」、需要「含工作室與立案補習班且可用篩選器區分」的地區名單時使用。Use for building cross-verified directories of Taiwanese cram schools and talent/dance/music/art studios with addresses, phones, category labels, and A/B/C confidence scores.
---

# 台灣才藝教室／補習班名單收集

目標：從**教育部立案名冊**、**中華黃頁**、**Google 地圖**三個來源收集目標地區的教室與補習班，合併去重後輸出含「名單」「說明」「地圖其他結果」三張工作表的 Excel，讓使用者直接用篩選器區分立案補習班、兼營班、未立案工作室與可能附設教學的店家。

> **重要原則**：所有抓取的暫存檔與輸出檔都放在工作資料夾（例如 `/tmp/work` 或使用者指定的目錄），**不要寫進 skill 資料夾內**；也不要在對話或文件裡留存名冊內的個人電子郵件。

---

## 第 0 步：先確認需求與環境（開始抓資料前一定要做）

0. **先確定子 Agent**：如果使用者沒有指定要用哪一家的 CLI 當子 Agent，開始前先問清楚。建議用 Google 的 AGY CLI（agy）來省主 agent 的 token：寫程式、跑檔、合併這類實作交給它，主 agent 只負責派工、抽查驗收（見下方「分工與驗收」）和回報。也可以選 Codex CLI、其他 CLI，或不用子 Agent、全部自己做。
1. **確認目標與範圍**：
   - **哪幾個縣市？**（支援全台 22 縣市；代碼表見 [references/sources.md](references/sources.md)）
   - **哪一類教室？** 內建 `dance_music`（舞蹈／音樂）與 `art`（美術／書法／攝影／美工設計／圍棋）；其他類別可依 [references/presets.md](references/presets.md) 建立自訂 preset JSON。
   - **先跑全區還是先試點？** 地圖搜尋耗時最長（見下方估時），動手前先用 `maps.py --dry-run` 算出查詢總數和預估時間，問清楚使用者要**全部跑**、**精簡關鍵字**，還是**先試一兩個行政區**。
2. **檢查可用環境**（不要自己全域安裝套件）：
   - `registry.py`、`yellow.py`、`build.py` 只用 Python 3 標準函式庫。
   - 只有 `maps.py` 需要 Playwright；若尚未安裝，提醒使用者用 venv 安裝：
     ```bash
     python3 -m venv ~/.venvs/tw-class-finder
     source ~/.venvs/tw-class-finder/bin/activate
     pip install playwright && playwright install chromium
     ```

---

## 執行流程與各步驟估時

| 步驟 | 腳本 | 做什麼 | 實測參考耗時 |
|---|---|---|---|
| 1. 官方名冊與補電話 | `scripts/registry.py` | 下載教育部名冊；臺北市另抓 `data.taipei` CSV 補電話；其他縣市用 `bsb.kh.edu.tw` 依名稱查電話（每筆間隔 1.5 秒） | 臺北約 10 秒；新北等需逐筆查詢之縣市約 **10 分鐘** |
| 2. 中華黃頁 | `scripts/yellow.py` | 依 preset 分類爬取 `iyp.com.tw` 的 `ld+json` 店家資料（每頁間隔 2～3.5 秒） | 約 **10 分鐘**（雙北 6 分類） |
| 3. Google 地圖 | `scripts/maps.py` | 以「關鍵字 × 行政區」捲動抓卡片（突破單次 120 筆上限），支援中斷續跑 | **每個查詢約 1 分鐘**（臺北 12 區＋新北 29 區 × 9 關鍵字 ＝ 369 查詢，約 **6 小時**） |
| 4. 合併輸出 | `scripts/build.py` | 跨來源比對去重、性質與類型判斷、信心分級，輸出 `.xlsx`（純標準函式庫即可寫出） | 約數秒～十秒 |

> 其他縣市的行政區清單：若非臺北／新北，先跑完 `registry.py` 後，在 `maps.py` 與 `build.py` 傳入 `--registry-dir`，程式會自動從名冊地址抽出鄉鎮市區清單；也可直接用 `--districts` 指定。

### 常用指令範本

```bash
SKILL=~/.claude/skills/tw-class-finder
WORK=/tmp/tw_class_work

# 1. 官方名冊＋補電話（其他縣市可加上 --print-districts 查看抽出的行政區）
python3 "$SKILL/scripts/registry.py" --cities 臺北市,新北市 --preset dance_music --out-dir "$WORK/data"

# 2. 中華黃頁
python3 "$SKILL/scripts/yellow.py" --cities 臺北市,新北市 --preset dance_music --out "$WORK/data/iyp_all.csv"

# 3. Google 地圖：先 dry-run 看數量與估時，經使用者同意再執行
python3 "$SKILL/scripts/maps.py" --cities 臺北市,新北市 --preset dance_music --registry-dir "$WORK/data" --dry-run
~/.venvs/tw-class-finder/bin/python "$SKILL/scripts/maps.py" --cities 臺北市,新北市 --preset dance_music --registry-dir "$WORK/data" --out "$WORK/data/gm_all.jsonl"

# 4. 合併輸出 Excel（即使只有名冊與黃頁，省略 --maps 也能先產出一版）
python3 "$SKILL/scripts/build.py" --cities 臺北市,新北市 --preset dance_music \
  --registry-dir "$WORK/data" --yellow "$WORK/data/iyp_all.csv" --maps "$WORK/data/gm_all.jsonl" \
  --out "$WORK/教室名單.xlsx"
```

---

## 分工與驗收方式（省 Token 做法）

- **實作與合併交給外部 CLI（AGY / Codex）**：若需客製新規則、新增 preset 或針對大量資料跑合併與統計摘要，建議將需求寫成明確 brief 派給外部 `agy` 或 `codex` CLI 實作並回報統計數字，可大幅節省主對話的 token。
- **主 Agent 負責驗收抽查**：收到產出後不要重跑全量，聚焦抽查以下三類風險：
  1. **共用總機錯合**：檢查備註出現「與『…』同電話、不同地址」的列，確認連鎖品牌或分館沒有被錯併成同一筆。
  2. **健身房／非教學空間混入**：抽查主表名稱含健身、運動、瑜伽、錄音、租借、空間、畫廊的項目，確認該移到「地圖其他結果」的都已移出。
  3. **只在黃頁的過時資料**：抽查信心等級 `C` 且電話來源只有「黃頁」的資料（特別是「補習班（名冊查無，可能停業或改名）」），確認沒有漏合官方名冊。

---

## 性質分類與信心等級（完整規則見 [references/rules.md](references/rules.md)）

### 性質（主表「性質」欄，方便 Excel 篩選）

- **立案補習班**：教育部名冊中屬於該 preset 主類別者。
- **立案補習班（兼營）**：教育部名冊中登記為其他類別（如文理類、外語類），但班名命中關鍵字者。
- **補習班（名冊查無，可能停業或改名）**：官方名冊沒有這家，但黃頁或地圖名稱含「補習班」字樣（不應標為工作室）。
- **工作室・未立案教室**：黃頁或地圖的教室／工作室／個人導師，或名稱／簡介含「教學、教室、課程」等字樣者。
- **附設教學店家**（依 preset 命名，如 `樂器行（可能附設教學）`、`畫廊（可能附設教學）`）：未明確寫出教學字樣但常附設課程的店家。

### 信心等級（A / B / C）

| 等級 | 定義 |
|---|---|
| **A** | **兩個以上不同來源**的電話一致 |
| **B** | 只有「官方名冊」或「Google 地圖」其中一個來源有電話 |
| **C** | 沒有電話、**只有黃頁有電話**（資料可能過時），或不同來源電話完全不一致（兩者並陳於備註） |

---

## 已知陷阱（務必留意）

1. **全國 OpenData 沒有電話欄位**：必須靠 `registry.py` 依縣市補齊（臺北市用 `data.taipei` CSV；其他縣市對候選名單用 `bsb.kh.edu.tw` 逐筆查詢，**每筆間隔 1.5 秒**）。
2. **名冊只記主類別**：名稱有目標關鍵字的「文理類」「外語類」要靠名稱關鍵字撈出並標為「兼營」。
3. **Google 地圖列表上限 120 筆**：單一城市大查詢一定會漏，必須拆成「關鍵字 × 行政區」；且地圖卡片地址通常不含「區／鄉／鎮」，行政區是依查詢字串推定，跨界結果可能標錯區（合併到官方或黃頁時會以官方／黃頁區名為準）。
4. **同電話不同地址不合併**：百貨專櫃、連鎖教室常用同一支總機，比對電話時會同時檢查「路名＋門牌」，不同路名或門牌絕不合併；同一棟大樓不同樓層（有明確樓層且無交集時）也不合併。
5. **黃頁過時率高**：只出現在黃頁的資料一律給 `C` 並加註警語；黃頁裡名稱含「補習班」但名冊查無者，獨立標為「補習班（名冊查無，可能停業或改名）」。
6. **排除非教學地點**：健身房（`健身房`、`健身`、`Fitness`、`GYM`）、純瑜珈（無舞蹈關鍵字）、場地租借、錄音室、器材用品店，黃頁端直接剔除，地圖端移入「地圖其他結果」工作表。
