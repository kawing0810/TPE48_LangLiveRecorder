# LangLiveRecorder Alpha7 (`7.0.0-alpha`)

這是一套給 Windows 值班用的 Lang Live 直播自動監控與錄影工具（V9 Braun Industrial PySide6 桌面端＋SQLite WAL）。

`Alpha7` 放在獨立的 `E:\LangLiveRecorder_Alpha7` 資料夾裡，**切記不要對同一個房號同時開兩套錄影器，不然會互相搶流。**

---

## Alpha7 核心架構與特色

1. **單一進程桌面架構（`Alpha7.bat` / `run_alpha7.py`）**：整合 `LivePoller`（預設每 6 秒輪詢）、`RecorderManager`、`StreamRecorder` 與獨立的每 ID 錄影小視窗（`RecorderMiniWindow`）。
2. **SQLite WAL 資料庫（`data/recorder.db`）**：統一管理監控名單、群組、錄影紀錄與開播統計，並保留與舊版 JSON 的相容遷移。
3. **強制分段與 A/V 守護（AV-GUARD）**：直播遇到 A/V 時長差超過 `1.0s`（連續 2 次）、有影無聲／有聲無影或串流停滯時自動切段另開新檔，並支援主磁碟不足自動切換備援碟。
4. **工作管理員風格選單列與緊湊高密度表格**：支援 `檔案(F) / 群組(G) / 工具(T) / 選項(O) / 檢視(V)`、開播置頂排序、群組搬移與自訂新群組、Braun Dark 夜間模式及字體密度切換。
5. **內建工具**：封包掃描與無損清洗（`*_clean.ts`）、FFmpeg 安全更新與一鍵回滾、成員開播統計與 24 小時分佈圖。

---

## 需要先準備什麼？

- Windows 環境 + Python 3.9 以上
- `PySide6`（沒裝的話跑 `pip install PySide6`）
- `ffmpeg.exe` 跟 `ffprobe.exe` 放在 `E:\LangLiveRecorder_Alpha7` 根目錄

---

## 常用啟動與設定

- 啟動主程式：雙擊 **`Alpha7.bat`**（或執行 `python run_alpha7.py`）
- 設定檔說明：請見 [docs/config_guide.md](docs/config_guide.md) 與根目錄的 `config.json`
- 執行測試：
  ```powershell
  python -m unittest discover -s tests -p "test_*.py" -v
  ```
