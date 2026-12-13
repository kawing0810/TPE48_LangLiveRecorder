# LangLiveRecorder Alpha6 (`6.0.0-alpha`)

這是一套給 Windows 值班用的 Lang Live 自動監控與錄影工具，同時支援直播（`Y`）跟聲播（`A`）。

`Alpha6` 放在獨立的 `E:\LangLiveRecorder_Alpha6` 資料夾裡，跟原本正在跑的 `Alpha5` 完全分開。**切記不要對同一個房號同時開兩套錄影器，不然會互相搶流。**

---

## 這版改了什麼？

`Alpha6` 主要是把過去值班遇到的幾個痛點一次整理掉：

1. **換掉舊的 Tkinter 介面**：改用 `PySide6` 重新寫了一個深色桌面主控台，操作跟視覺都順眼很多。
2. **保留「強制分段」但把反應調快**：直播最怕硬接造成整場影音不同步、有畫沒聲或有聲沒畫，所以我們一樣維持「遇到異常就斷開另開新檔」。這版針對下播斷流做了加速（先查 API、再做輕量預檢，加上 10 秒逾時跟自動刪掉 `0 bytes` 空檔），也把 A/V 時長差檢查拉嚴到預設 `1.0 秒`（連續 2 次才切段）並補上「有畫無聲」偵測。
3. **FFmpeg 可以安全更新跟回滾**：內建檢查與更新工具，會確認當下完全沒有錄影在跑才替換，舊版會先備份，覺得怪怪的可以一鍵退回。
4. **手動封包健檢跟清洗**：錄完後如果想檢查某支 `.ts` 有沒有破包、或開頭是不是缺少關鍵幀，可以直接在主控台手動掃描跟無損重封裝（會另存成 `*_clean.ts`，絕不覆蓋原檔）。

---

## 需要先準備什麼？

- Windows 環境 + Python 3.9 以上
- `PySide6`（沒裝的話跑 `pip install PySide6`）
- `ffmpeg.exe` 跟 `ffprobe.exe` 直接放在這層資料夾底下就行

---

## 平常怎麼用？

直接雙擊或執行 **`run.bat`**，它會幫你把「PySide6 主控台」跟「開播輪詢（`ttp_checker.py`，每 6 秒查一次名單）」一起開起來。

如果你只想單獨開某個功能或跑指令：

- 只開桌面主控台：`python pyside_dashboard.py`
- 手動補錄單一成員：`record.bat <房號ID> live`（直播）或 `record_bypass.bat <房號ID>`（聲播目前平台走 TRTC、沒有 m3u8 串流，預設透過 `ttp_audio_bypass.py` 側錄系統播放聲音）
- 檢查／更新／回滾 FFmpeg：
  ```powershell
  python ffmpeg_updater.py --check
  python ffmpeg_updater.py --update
  python ffmpeg_updater.py --rollback
  ```
- 手動掃描／清洗錄影檔：
  ```powershell
  python packet_sanitizer.py --scan 某支錄影檔.ts
  python packet_sanitizer.py --clean 某支錄影檔.ts
  ```

---

## 裡面有哪些主要檔案？

- **`pyside_dashboard.py`**：桌面主控台（看開播狀態、手動錄／停、封包清洗、FFmpeg 更新、調設定都在這）。
- **`ttp_checker.py`**：盯著 `members.json` 輪詢開播狀態，發現開播就叫錄影器起來錄。
- **`ttp_recorder.py` & `recorder_core.py`**：實際拉流錄影的核心，負責分段、A/V 異常檢查、預檢、爆碟換碟（預設空間不夠會改存 `G:\LangLiveRecorder_Alpha5`）跟清舊 log。
- **`ffmpeg_updater.py`**：負責比對 `BtbN` / `gyan.dev` 的最新版本並安全替換 `ffmpeg.exe` / `ffprobe.exe`。
- **`packet_sanitizer.py`**：手動健檢跟無損清洗 `.ts` / `.mkv` 壞包。
- **`config.json`**：所有錄影超時、A/V 門檻、輸出路徑跟磁碟下限都在這裡改（也能直接在主控台改）。

---

## 更多細節

如果你要改參數、查錯誤代碼，或是想看為什麼要這樣設計：

- 系統架構跟分段邏輯為什麼這樣設計 → [docs/architecture.md](docs/architecture.md)
- 值班操作、Log 常見錯誤對照、跟遇到源頭跳幀怎麼手動救回來 → [docs/operations_runbook.md](docs/operations_runbook.md)
- 後續還想排進來的優化清單 → [docs/alpha6_backlog.md](docs/alpha6_backlog.md)
- 發版跟回滾流程 → [docs/release_train.md](docs/release_train.md)

改完程式想確認沒壞掉，跑一下測試就好：

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```
