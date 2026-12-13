# 系統架構與設計決策（Alpha6 / `6.0.0-alpha`）

## 1. 整體架構與資料流

```mermaid
flowchart TD
    RUN["run.bat"] --> GUI["pyside_dashboard.py (PySide6 主控台)"]
    RUN --> CHK["ttp_checker.py (輪詢與啟動器)"]
    CHK -->|"live (Y) / audio (A)"| REC["ttp_recorder.py (錄影主行程)"]
    REC -->|"組裝指令 / 預檢 / 原子寫入"| CORE["recorder_core.py"]
    REC -->|"寫入鎖檔與狀態"| DATA["data/*.json"]
    CHK -->|"寫入 dashboard_state.json"| DATA
    GUI -->|"每 3 秒讀取快照 / 寫入 config.json"| DATA
    GUI -->|"手動掃描 / 清洗"| SAN["packet_sanitizer.py"]
    GUI -->|"檢查 / 安全更新 / 回滾"| UPD["ffmpeg_updater.py"]
    UPD -->|"僅在 active_recordings=0 時替換"| BIN["ffmpeg.exe / ffprobe.exe"]
```

---

## 2. 核心設計原則：為何「強制分段」不可取代？

在直播錄影情境中，一旦來源端（主播手機推流或 CDN 轉碼）發生斷流、跳幀或單邊掉軌，若硬用 `ffmpeg -reconnect 1` 強行接在同一支檔案內，會導致整場數小時的錄影出現：
- **整檔影音不同步（A/V Desync）**
- **有聲無畫**（視訊卡死只剩音訊）
- **有畫無聲**（例如聯播／PK 結束切回單人流時音訊中斷）

因此 `Alpha6` **刻意維持 `ffmpeg_reconnect: false`**，採「寧可斷開另開新檔，也絕不讓異常污染整場錄影」的強制分段策略，並由以下機制構成完整防線：

### 2.1 P2：A/V 同步與單邊掉軌保護（實測數據依據）
我們對 `Alpha5` 根目錄 79 支有效 `.ts` 直播檔進行 `ffprobe` 取樣，測得正常檔案的 A/V 頭尾邊界差（`av_gap_seconds`）：
- **最小值**：`0.152s`｜**中位數 (P50)**：`0.344s`｜**P90**：`0.475s`
- **92.4%（73/79 支）** 皆 `<= 0.5s`；**94.9%（75/79 支）** `<= 1.0s`。
- 實測成員手動靜音樣本（`6166249Y_261212_18_31_21.ts`，單次靜音最長 39.88s）時，平台仍持續送出靜音 AAC 封包，`av_gap` 僅 `0.387s`，**不會被誤判**。

據此，`Alpha6` 的 `config.json` 與 `recorder_core.py` 採用以下保護參數：
- `max_av_duration_gap_seconds = 1.0`（下限支援至 `0.5s` 小數）：避開正常 `0.3s–0.45s` 邊界差異，同時即時攔截 `> 1.0s` 漂移。
- `av_gap_consecutive_count = 2`：連續 2 次探測（間隔 3s）皆超標才切段，防止單次寫入緩衝抖動誤殺。
- `audio_only_probe_fail_count = 1`：偵測「有聲無畫」立即切段。
- `video_only_probe_fail_count = 2`：偵測「有畫無聲」（例如聯播結束斷音）連續 2 次即切段。

### 2.2 P1：快速判定下播與斷流優化
1. **斷流優先查 API**：`ttp_recorder.py` 遇到 `open_failed` 或 `stalled` 時，先呼叫 `refresh_source_info()` 詢問 LangLive API `live_status`，若已下播立即結束，不浪費時間試完 `source_ladder`。
2. **輕量 HTTP/m3u8 預檢（`probe_stream_url_alive()`）**：若 API 延遲仍顯示開播中，備援線路（`HLS-HD` / `HLS` / `FLV`）先以 `<1–3s` HTTP 預檢確認存活（遇 404/EOF/`#EXT-X-ENDLIST` 直接略過），不啟動無謂的 `ffmpeg.exe`，連續 2 輪全數失敗即快速結束。
3. **錄影中逾時收斂**：`build_ffmpeg_record_cmd()` 設定 `-m3u8_hold_counters 8` 與 `-rw_timeout 10000000`（10 秒），避免主播下播後乾等過久。
4. **自動清理空檔**：`cleanup_empty_file()` 於重試失敗後自動刪除 `0 bytes` 空 `.ts` 檔。

---

## 3. 資料與併發安全

- **原子寫入（`atomic_write_json()`）**：所有寫入 `data/dashboard_state.json`、`data/active_recordings.json`、`data/recording_history.json` 與 `config.json` 的操作皆透過同目錄暫存檔 + `os.fsync` + `os.replace()` 進行，避免多行程同時讀寫造成 JSON 損毀。
- **日誌輪替（`cleanup_old_logs()`）**：每次錄影結束自動清理超過 `14` 天或超過 `200` 份的 `log/ffmpeg-*.log`。
- **FFmpeg 安全更新（`ffmpeg_updater.py`）**：強制檢查 `data/active_recordings.json` 為空才允許下載驗證並替換，並保留 `ffmpeg_backup/prev/` 供一鍵回滾。
