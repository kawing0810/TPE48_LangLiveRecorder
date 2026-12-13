# Alpha5 備援錄影規格書（Y 先行）

**狀態：** 規格定稿中（**通過前禁止當正式功能擴寫／改行為**）  
**版本：** Spec 1.0-draft  
**日期：** 2026-10-07  
**範圍裁決：** 首版只做 **直播 Y**；聲播 A **不納入實作**（僅預留介面，見 §12）

---

## 1. 目的與非目標

### 1.1 目的

在主錄影器（ffmpeg）之外，提供一條 **不依賴 ffmpeg** 的並行備援路徑，使：

- ffmpeg 崩潰、卡死、產生壞檔／不可播檔時，仍可能留有可救回的串流資料；
- 備援輸出與主錄 **實體分開**，避免互相覆寫或值班誤刪；
- 與主錄 **同步啟動／同步結束意圖**（同一房、同一場直播）。

### 1.2 非目標（本規格明確不做）

| 項目 | 說明 |
|------|------|
| 取代主錄 | 主錄仍是預設與正式交付路徑；備援是保險 |
| 使用 ffmpeg／ffprobe | 備援行程內禁止呼叫 |
| 聲播 A | 首版不做；見 §12 |
| FLV 來源 | 僅支援 HLS（m3u8）；非 HLS 則備援拒絕啟動並記錄原因 |
| AES-encrypted HLS（EXT-X-KEY） | 首版不支援；偵測到加密則優雅結束並標記失敗原因 |
| 自動修複／轉碼主錄壞檔 | 不自動用備援覆蓋主檔；由值班決定是否取用 |
| 跨機／遠端備援 | 本機同機並行即可 |

---

## 2. 名詞

| 名詞 | 定義 |
|------|------|
| 主錄 | `ttp_recorder.py` + ffmpeg，輸出 `{id}Y_時間.ts` |
| 備援 | 純 Python HLS 分段下載器，輸出至 **備援根目錄** |
| 同步錄影 | checker／`record.bat` 啟動主錄時，**同一次操作**一併啟動備援（可設定關閉） |
| 備援根目錄 | 與主專案錄影輸出分開的獨立資料夾（見 §4） |
| Y | 直播（langweb → `liveurl_hls`），檔名標記 `Y` |

---

## 3. 產品行為（值班視角）

1. 名單開播為 **直播 Y** 時：主錄啟動 → 備援也啟動（預設開）。
2. 兩條線各自有視窗標題，可分別在工作管理員辨識／用 UI 停止（Alpha4 式 `taskkill` 視窗標題）。
3. 主錄檔在專案目錄（或現行 output 路徑）；備援檔在 **備援根目錄**。
4. Dashboard 可看到「備援中」與最近備援歷史（成功／失敗原因）。
5. 環境變數 `SKIP_BACKUP=1`（或設定開關）可關閉同步備援，不影響主錄。
6. 手動僅備援：`backup.bat {room_id} live`（adhoc 可另入口）；首版 **不提供 audio 正式路徑**。

---

## 4. 目錄與檔名

### 4.1 備援根目錄（定案提案）

預設：

```
E:\LangLiveRecorder_Alpha5_Backup\
```

規則：

- 與 `E:\LangLiveRecorder_Alpha5\` **同層獨立資料夾**（非專案內子目錄混放主錄檔）。
- 路徑可由 `config.json` 的 `backup_root` 覆寫；未設定則用上述預設（或相對專案 `..\LangLiveRecorder_Alpha5_Backup`）。
- 啟動時若不存在則建立。
- **鎖檔、臨時檔** 也放在備援根目錄（或 `backup_root\locks\`），不得寫入主錄輸出區造成混淆。

> 現況落差：目前草稿把 `*_bak.ts` 寫在專案根目錄。規格通過後的實作必須改為備援根目錄。

### 4.2 輸出命名

```
{room_id}Y_{yy}{mm}{dd}_{HH}_{MM}_{SS}_bak.ts
```

例：`6709608Y_261007_02_41_03_bak.ts`

- 副檔名固定 `.ts`（MPEG-TS 分段串接；多數播放器可直接播）。
- `_bak` 後綴強制，避免與主錄 `{id}Y_時間.ts` 混淆。
- **禁止** 與主錄同檔名。

### 4.3 鎖檔

```
{room_id}Y_{session_id}_bak.lock
```

- 同一房同一 session 僅允許一個備援行程。
- 行程結束（含崩潰後的下次啟動清理策略見 §8）必須釋放鎖。

### 4.4 狀態檔（可留在主專案 `data\`）

| 檔案 | 用途 |
|------|------|
| `data/active_backups.json` | 目前備援中 |
| `data/backup_history.json` | 最近備援結果（建議保留 ≤200 筆） |

狀態仍由主專案 dashboard 讀取；**媒體檔本體**只在備援根目錄。

---

## 5. 啟動／結束契約

### 5.1 啟動入口

| 入口 | 行為 |
|------|------|
| `record.bat {id} live` | 啟動主錄；若未 `SKIP_BACKUP=1` 且 mode=live，再呼叫 `backup.bat {id} live` |
| checker 自動錄 | 等價於上述（經 `record.bat` 或同等參數） |
| `backup.bat {id} live` | 僅備援 |
| `backup.bat {id} audio` | **首版：拒絕或印出「A 未開放」後 exit ≠0**（不啟動） |

### 5.2 行程識別

- 視窗標題：`A5-BAK-Y {room_id}`
- 停止（`stop_recording_by_uid`）須能結束對應 `A5-BAK-Y`（以及主錄標題）

### 5.3 與主錄生命週期

| 事件 | 備援行為 |
|------|----------|
| 主錄啟動 | 同步啟動（預設） |
| 直播結束／playlist ENDLIST | 備援自行結束並寫 history |
| 使用者停止錄影 | 備援一併被殺；盡力清 lock／active（若來不及則下次啟動清殘鎖，見 §8） |
| 主錄 ffmpeg 重啟／換檔 | 備援 **不跟隨換檔**；同一場持續 append 同一 `_bak.ts`，直到本場結束 |
| 主錄失敗 | 備援不因此自動停止 |

---

## 6. 技術規格（引擎）

### 6.1 依賴

- Python 標準庫：`urllib`、`ssl`、`json`、`argparse` 等。
- 共用 API：`ttp_langLiveRecorder.getLiveInfo`（取得 HLS URL、session、暱稱）。
- **禁止**：ffmpeg、ffprobe、subprocess 呼叫外部轉碼器。

### 6.2 流程

```
getLiveInfo(room)
  → 無 URL / 非 m3u8 → 失敗退出（明確 reason）
  → 取鎖
  → 建立備援根目錄下輸出檔
  → 迴圈：
        GET playlist
        若 master → 選 variant（預設最高 BANDWIDTH）
        解析 media playlist
        若 EXT-X-KEY 非 NONE → 失敗退出
        下載未見過的 segment，依序 append 寫入 .ts
        依 targetduration 輪詢
        閒置達門檻 → 再查仍否在播；否 → 結束；是 → 可刷新 URL
  → 釋放鎖、寫 history
```

### 6.3 去重

- segment key = `(media_sequence 推得之 seq, URI path)`
- 已下載過的不重下、不重寫。

### 6.4 HTTP

- Headers：與主錄相同的 web Referer／UA 策略（`api.web_headers(room_id)`）。
- TLS：與專案現行策略一致（若主路徑允許自簽／關閉 verify，備援跟隨；規格不另開安全模型）。
- 預設 **直連**；不經過 DNS fallback proxy（與 Alpha5 網路定案一致）。

### 6.5 成功判定

備援判定成功，當且僅當：

1. 至少成功寫入 **1** 個非空 segment；且  
2. 輸出檔存在且大小 ≥ `min_bytes`（預設 1024）。

不在備援路徑呼叫 ffprobe。可播性以「TS 串接可被常見播放器打開」為目標；詳細 A/V 驗證屬主錄職責。

### 6.6 CLI（建議）

```
python ttp_backup.py {room_id} --mode live [--max-seconds N] [--idle-rounds N]
```

- `--mode audio`：首版直接拒絕。
- `--idle-rounds`：連續無新片段的輪詢次數門檻（預設建議 8）。
- `--max-seconds`：可選硬上限（測試用）。

---

## 7. 可觀測性

### 7.1 Console

定期印出：`seg#`、本段 duration、累計秒數、累計 bytes、輸出檔名。

### 7.2 active_backups.json（每筆）

```json
{
  "uid": "6709608",
  "kind": "Y",
  "mode": "live",
  "nickname": "...",
  "output_file": "E:\\LangLiveRecorder_Alpha5_Backup\\6709608Y_...._bak.ts",
  "engine": "hls-python",
  "started_at": "ISO-8601",
  "reason": "-"
}
```

key 建議：`{uid}_Y_bak`。

### 7.3 backup_history.json（每筆）

必含：`uid, nickname, kind, mode, output_file, elapsed_seconds, bytes, segments, success, reason, engine, ended_at`。

### 7.4 Dashboard

- 區塊「HLS 備份中（無 ffmpeg）」：顯示進行中。
- 最近備援歷史：成功／失敗與 reason。
- 首版可不做「一鍵只開備援」按鈕（手動用 bat 即可）。

---

## 8. 失敗與殘留處理

| 情況 | reason 字串（建議固定，利於統計） | 行為 |
|------|----------------------------------|------|
| 未開播 | `未開播` | exit≠0 |
| 非 HLS | `非 HLS 來源` | exit≠0 |
| 加密流 | `串流有加密` | 結束 |
| playlist 連續失敗 | `播放清單連續失敗` | 結束 |
| 長時間無新片段且仍判定在播 | `長時間無新片段` | 結束（若已有資料可標 success） |
| ENDLIST | `收到 ENDLIST` | 正常結束 |
| 使用者中斷 | `使用者中斷` | finally 清鎖 |
| 鎖已存在 | `備援已在執行` | 不啟動第二個 |
| mode=audio | `聲播備援尚未開放` | exit≠0 |

殘鎖：若 lock 存在但對應 PID 不存在，下次啟動可刪殘鎖後繼續（實作時必須寫測試或明確註記）。

---

## 9. 與現有草稿的落差（實作前檢查清單）

倉庫內已有 `hls_backup_core.py`／`ttp_backup.py`／`backup.bat` 等，**視為原型**，不得視為規格已交付。通過規格後需對齊：

- [ ] 輸出改到 **獨立備援根目錄**（§4.1）
- [ ] CLI／bat **拒絕 audio**（或明確 no-op + 訊息）
- [ ] `record.bat` 同步備援僅在 `live`／Y
- [ ] `config.json` 支援 `backup_root`（可選但建議）
- [ ] 單元測試覆蓋：playlist 解析、variant 選擇、segment 去重、加密拒絕、成功判定
- [ ] 文件：`readme.txt` 說明備援目錄與 `SKIP_BACKUP`
- [ ] 確認 dashboard 路徑顯示為備援根目錄絕對路徑

---

## 10. 驗收標準（Y 首版）

1. **無 ffmpeg：** 行程模組與 bat 不呼叫 ffmpeg／ffprobe。  
2. **並行：** 同房主錄與備援可同時跑；檔名與目錄不衝突。  
3. **獨立目錄：** 所有 `_bak.ts` 落在備援根目錄。  
4. **同步啟動：** `record.bat {id} live` 預設帶起備援；`SKIP_BACKUP=1` 時不帶。  
5. **僅 Y：** `audio` 不啟動備援引擎。  
6. **可觀測：** active + history + dashboard 可見。  
7. **實測：** 對真實開播房連續備援 ≥10 分鐘，檔案可用常見播放器打開並有畫面／聲音（質性驗收）。  
8. **停止：** UI／`stop_recording_by_uid` 可停主錄與 `A5-BAK-Y`（Alpha4 式 taskkill，無 stop.bat）。

---

## 11. 實作排程（計劃，未核准前不動工）

**產品定案（2026-10-07）：備援 Y 實作掛版本線 6.0**（路線 A）。  
規格可於 5.x 期間審完；**不得搶在 5.1／5.2／5.3 當正式交付範圍。**

| 階段 | 內容 | 狀態 |
|------|------|------|
| S0 | 本規格撰寫與 PO／TL 確認 | **進行中** |
| S1 | 對齊目錄與 Y-only 契約；凍結 audio 入口 | 待規格通過（可於 5.x） |
| S2 | 補齊測試與 `backup_root` | 待 S1；目標進 **6.0** |
| S3 | 與 checker／record／stop／dashboard 回歸 | 待 S2；**6.0** |
| S4 | 真實房驗收＋寫入 6.0 release note | 待 S3 |
| 以後 | 聲播 A 備援（另開規格） | 未排程 |

**原則：S0 未標「通過」前，不新增備援功能、不改行為當正式版；通過後實作仍對齊 6.0。**

---

## 12. 預留：聲播 A（非本版）

未來若做 A：

- 輸出：`{id}A_時間_bak.ts` 至同一或可另設的備援根目錄；
- 來源：`getAudioLiveInfo`；
- 成功標準偏「有聲即可」；
- 須另開 `backup_recorder_spec_A.md` 或本文件升版，不得在 Y 首版順便做完。

---

## 13. 開放決策（規格確認時勾選）

- [ ] 備援根目錄預設是否採用 `E:\LangLiveRecorder_Alpha5_Backup\`？
- [ ] variant 預設 `highest` 是否接受（對齊主錄畫質優先）？
- [ ] 主錄 ffmpeg 換檔時，備援維持單檔是否接受？
- [ ] 殘鎖依 PID 清理是否接受？

---

## 14. 相關檔案（實作時會動到）

- `docs/backup_recorder_spec.md`（本文件）
- `hls_backup_core.py`、`ttp_backup.py`
- `backup.bat`、`backup_adhoc.bat`、`record.bat`；停止走 `stop_recording_by_uid`（無 stop.bat）
- `config.json`、`readme.txt`
- `dashboard.py`（顯示）
- `tests/test_hls_backup_core.py`（及後續契約測試）

---

**簽核欄（人工）**

| 角色 | 姓名 | 日期 | 結果 |
|------|------|------|------|
| PO | | | 通過／需修改 |
| TL | | | 通過／需修改 |
| QA | | | 驗收門檻同意／需修改 |
