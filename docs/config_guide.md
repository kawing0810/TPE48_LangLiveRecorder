# `config.json` 設定檔說明（Alpha7 `7.0.0-alpha`）

`E:\LangLiveRecorder_Alpha7\config.json` 控制輪詢頻率、強制分段與 A/V 保護門檻、磁碟爆碟備援與介面外觀偏好。在主程式「選項(O) → 系統設定...」或「檢視(V)」修改後會自動回寫此檔。

---

## 1. `recorder`（錄影與監控核心）

| 欄位 | 預設值 | 說明 |
|---|---:|---|
| `poll_interval_seconds` | `6` | 監控名單自動輪詢間隔（秒） |
| `minimize_to_tray` | `true` | 無錄影時點右上角關閉是否縮小至系統托盤 |
| `output_dir` | `"recordings"` | 主錄影輸出資料夾（相對路徑以 Alpha7 目錄為基準） |
| `fallback_output_dir` | `"G:\\LangLiveRecorder_Alpha5"` | 主磁碟剩餘空間不足時自動切換的備援輸出資料夾 |
| `disk_min_free_mb` | `2048` | 主磁碟最低保留空間（MB），低於此值改寫入備援碟 |
| `disk_check_interval_seconds` | `15` | 錄影中檢查磁碟剩餘空間的間隔（秒） |
| `stall_seconds` | `15` | 串流無新封包寫入的停滯判定秒數 |
| `stall_check_after_seconds` | `5` | 開錄幾秒後才開始計算停滯 |
| `max_stall_restarts` | `20` | 單場最大自動重連分段次數 |
| `min_segment_seconds` | `120` | 視為有效片段的最短秒數參考值 |
| `fast_retry_limit` | `3` | 快速重試次數上限（超過改用指數退避） |
| `fast_retry_delay_seconds` | `2` | 快速重試等待秒數 |
| `backoff_base_seconds` | `5` | 退避重試起始秒數 |
| `backoff_max_seconds` | `60` | 退避重試最大等待秒數 |
| `output_mode` | `"remux"` | 輸出模式（原流直錄不轉碼） |
| `max_av_duration_gap_seconds` | `1.0` | A/V 時長差上限（秒），超過將觸發保護切段 |
| `av_gap_consecutive_count` | `2` | 連續幾次 A/V 時長差超標才強制切段 |
| `av_check_interval_seconds` | `3` | 錄影中執行 A/V 守護檢查的間隔（秒） |
| `audio_only_probe_fail_count` | `1` | 連續幾次偵測為「有聲無影」即切段 |
| `video_only_probe_fail_count` | `2` | 連續幾次偵測為「有影無聲」即切段（防成員短暫靜音誤判） |
| `ffmpeg_loglevel` | `"error"` | `ffmpeg` 子程序輸出層級 |
| `ffmpeg_reconnect` | `false` | 是否啟用 `ffmpeg` 內建 HTTP reconnect（預設關閉，改由外部 Guard 分段以防音畫漂移） |
| `use_dns_fallback_proxy` | `false` | 是否啟用 DNS fallback proxy |

---

## 2. `ui`（V9 Braun 介面偏好）

| 欄位 | 預設值 | 說明 |
|---|---:|---|
| `dark_mode` | `false` | `false` 為經典暖灰（Braun Light）；`true` 為炭黑夜間模式（Braun Dark） |
| `font_size` | `13` | 全域介面字級（`12` 緊湊 / `13` 標準 / `14` 舒適） |

---

## 3. `alpha5_gate` / `monthly_quality`（品質檢查門檻）

供 `alpha5_gate.py` 與 `monthly_quality_report.py` 評估錄影成功率、平均重啟次數與過短片段比例使用，預設至少 `30` 場、成功率 `>= 90%`、平均重啟 `<= 1.2`、過短比例 `<= 35%`。
