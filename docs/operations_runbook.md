# 值班操作與故障排除手冊（Alpha6）

## 1. 日常值班操作

### 啟動與監控
1. 雙擊或執行 `run.bat`，會同時開啟 **PySide6 主控台（A6-GUI）** 與 **`ttp_checker.py`（每 6 秒輪詢）**。
2. 在 **監控總覽** 分頁：
   - 預設勾選「僅顯示值班關注」，僅列出開播中、錄影中與近期失敗的成員。
   - 可手動點擊「錄Y」（直播）、「錄A」（聲播）或「停止」。
   - 頂部 KPI 卡片會顯示主輸出磁碟與備援磁碟剩餘空間；當主碟低於 `disk_min_free_mb`（預設 `2048 MB`）時，會自動切換寫入 `fallback_output_dir`（預設 `G:\LangLiveRecorder_Alpha5`）。

### FFmpeg 安全更新與回滾
- 進入 PySide6 主控台 **FFmpeg 更新** 分頁，點擊「檢查更新」。
- 點擊「安全下載並更新」時，程式會自動確認**目前無任何錄影進行中**才會替換 `ffmpeg.exe` / `ffprobe.exe`，並將舊版備份至 `ffmpeg_backup/prev/`。
- 若新版有相容性問題，可隨時在無錄影時點擊「回滾上一版」。

---

## 2. `config.json` 核心參數說明

| 區塊 / 參數 | 預設值 | 說明 |
|---|---|---|
| `recorder.ffmpeg_reconnect` | `false` | **請維持 `false`**，避免單檔承受串流波動導致整檔影音不同步 |
| `recorder.stall_seconds` | `15` | 檔案大小停止增長超過此秒數判定卡頓重啟 |
| `recorder.av_check_interval_seconds` | `3` | 錄影中每幾秒用 `ffprobe` 檢查一次 A/V 狀態 |
| `recorder.max_av_duration_gap_seconds` | `1.0` | A/V 時長差容許上限（可設 `0.5`–`600.0` 秒） |
| `recorder.av_gap_consecutive_count` | `2` | 連續幾次探測超過時長差才強制分段 |
| `recorder.audio_only_probe_fail_count` | `1` | 連續幾次「有聲無畫」觸發分段 |
| `recorder.video_only_probe_fail_count` | `2` | 連續幾次「有畫無聲」觸發分段（不影響手動靜音） |
| `recorder.disk_min_free_mb` | `2048` | 低於此剩餘空間（MB）即換碟續錄 |

---

## 3. Log 問題分級與排除對照（整理自 1,985 份實測 Log）

| 等級 | Log 關鍵字 | 實測出現頻率 | 成因與處理方式 |
|---|---|---|---|
| **P0** | `No space left` / `Disk full` | 0 份 | 已由 `disk_min_free_mb` 自動換碟防堵 |
| **P1** | `Error reading HTTP response: End of file` / `404` | 1,480 份 | 主播下播或 CDN 切流；`Alpha6` 會先查 API 再做輕量預檢快速退場 |
| **P1** | `Failed to resolve hostname *.100ycdn.com` | 95 份 | 本機或 ISP DNS 暫時解析失敗；檢查本機 DNS（可改用 `1.1.1.1` / `8.8.8.8`） |
| **P1** | `TLS Error in the pull function` / `-138` / `-10054` | ~25 份 | 網路連線逾時或遠端重置；由退避重試自動接回 |
| **P2** | `Non-monotonic DTS` / `out of order` | 71 份 | 來源端時間戳亂序；嚴重時搭配 `av_gap` 切段，或錄後用 `packet_sanitizer.py` 清洗 |
| **P2** | `Packet corrupt` / `error while decoding` | 15 份 | 傳輸破包或 H.264 殘缺幀；可用「封包健檢與清洗」剔除 |
| **P2** | `AAC bitstream not in ADTS format and extradata missing` | 2 份 | 音訊標頭遺失；已由 `video_only_probe_fail_count` 觸發切段保護 |

---

## 4. 手動後製修復 SOP

### 情境 A：懷疑檔案有壞包、開頭綠屏或播放器 Seek 卡頓
1. 開啟 PySide6 主控台 **封包健檢與清洗** 分頁（或執行 `python packet_sanitizer.py --scan <檔案>`）。
2. **解讀報告**：
   - `muxer_dts_warnings`：為 `null` muxer 對 VFR/B-frame `.ts` 的嚴格檢查假警報，**不代表不同步**。
   - `corrupt_packet_count` / `first_keyframe_pts > 0.5s`：若存在真實解碼壞包或開頭無關鍵幀，可勾選「修剪開頭無關鍵幀」後點擊「執行無損壞包清洗」，產出獨立的 `*_clean.ts`（絕不覆蓋原檔）。

### 情境 B：主播源頭端中途跳幀，導致後半段固定偏移（封包時間戳卻正常）
若遇到像「前半段正常，從 `HH:MM:SS`（例如 `02:16:47`）之後聲音固定慢 `1.848s`」的檔案，可用 **`.mkv` + `-itsoffset` + `-c copy`** 無損切開、平移音軌後再無損拼接：

```powershell
# 1. 查詢切點附近的關鍵幀位置（扣掉 format start_time）
ffprobe -v error -read_intervals 8205%+5 -select_streams v:0 -skip_frame nokey -show_entries frame=pts_time -of csv=p=0 input.ts

# 2. 無損切出前半段與後半段
ffmpeg -i input.ts -to 8206.928 -map 0:v:0 -map 0:a:0 -c copy part1.mkv
ffmpeg -ss 8206.928 -i input.ts -map 0:v:0 -map 0:a:0 -c copy -copyts part2_raw.mkv

# 3. 後半段無損平移音訊（負數=音訊提前；正數=音訊延後）
ffmpeg -i part2_raw.mkv -itsoffset -1.848 -i part2_raw.mkv -map 0:v:0 -map 1:a:0 -c copy part2.mkv

# 4. 建立清單並無損接回完整 MKV
# concat.txt 內容為：
# file 'part1.mkv'
# file 'part2.mkv'
ffmpeg -f concat -safe 0 -i concat.txt -c copy output_full_sync.mkv
```
