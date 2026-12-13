TPE48 LangLiveRecorder
======================================

本文件最後更新：2026-12-13

版本：6.0.0-alpha（PySide6 主控台；P1 快速下播；P2 A/V 1.0s 連續保護＋有畫無聲；FFmpeg 更新＋手動封包清洗）
資料夾：E:\LangLiveRecorder_Alpha6

本版與正在使用的 LangLiveRecorder_Alpha5 / Alpha4 分開，
請勿同時對同一房號開兩套錄影器以免搶流。

詳細說明請見 Markdown 文件：
- README.md
- docs/architecture.md（系統架構與強制分段設計）
- docs/operations_runbook.md（值班操作與故障排除手冊）

產品方向：
- 對標體驗：配信確認君（監控名單、開播狀態、自動／手動錄、錄中與歷史）
- 主控制面：Tk Dashboard（Round 5c 定案）；Web 儀表板降為選用（dashboard.bat）
- Tkinter：主值班面（監控＋設定）；不再「維護模式」
- adhoc.bat：保留（互動手動補錄入口；內部仍呼叫 record.bat）
- 網路策略：5.1 主路徑直連；dns_fallback_proxy.py 已封存至 tools/_archived
- 本機 Web 埠：預設 8787；占用則自動遞增（選用瀏覽器儀表板時）
- 爆碟續錄：主碟空間不足 → 自動改寫 G:\LangLiveRecorder_Alpha5 新檔繼續
- 5.2（已定 B，已實作）：狀態文案統一；失敗建議；輸出碟／換碟顯示
- 5.2.1：Web UX（首屏／過濾／歷史砍欄／HLS 預設藏）；Web 此後凍結新 UX
- 5.2.2（本版）：Tk 為主；run.bat 開 Tk；設定 L1／L2／L3；監控追平 5.2.1
- PKG／綠色 zip：下次會議再定
- 備援錄影：規格先審、實作掛 6.0；record.bat 預設不同步備援（ENABLE_BACKUP=1 才開）
- 團隊：核心 8 + 擴編 OPS（驗收）+ PKG（打包）；DOC 可兼職
- 版本路線（已定 A）：5.1 日常 → 5.2／5.2.1 Web 體驗 → 5.2.2 Tk 主控（本版）→ 5.3 綠色 exe → 6.0 備援 Y
- Round 3：Instagram／多平台計劃取消；ig_* 草稿已刪除
- Round 4：5.2＝B；proxy 封存；PKG 下次再定
- Round 5：Web UX Q1A–Q7A → 5.2.1
- Round 5c：Tk 主控 T1A T2A T3AB T4B T5C T6A → 5.2.2
- 最終目標：打包成 exe（內建／旁置 ffmpeg，雙擊即用）

5.2.2 重點：
- run.bat：開 A5-TK（tkinter_dashboard）＋ checker；不再自動開瀏覽器
- Tk 設定：L1 輸出／備援／爆碟門檻；L2 stall；L3 gate；儲存二次確認
- Tk 監控：錄影中 → 需注意 → 值班關注；篩選預設「值班關注」
- 歷史／錄影中：模式、輸出碟、值班建議（status_copy）
- Web：dashboard.bat 仍可用，凍結新 UX

5.2.1 重點：
- 首屏：錄影中 → 需注意失敗 → 關注名單 → 歷史；HLS 原型預設摺疊（?hls=1）
- 名單預設「僅值班關注」（開播／錄影／相關失敗）；可切「顯示全部」
- 歷史砍欄：暱稱｜模式｜結果｜碟｜建議（含分類）｜結束
- 維持 10 秒 meta refresh（保留 query）

5.2 重點：
- run.bat 曾開 Web dashboard（5.2.2 改 Tk）
- status_copy.py：離線／直播 Y／聲播 A／錄影中／成功／失敗＋失敗建議
- dashboard：輸出碟欄、備援碟計數、歷史「值班建議」欄
- 爆碟換 G: 行為承 5.1

5.1 重點：
- 主錄影路徑不再啟動 DNS fallback proxy（設定開關亦忽略）
- active／history 寫入 mode／kind（live·Y／audio·A）
- dashboard 顯示直播 Y／聲播 A 標籤與分開計數
- dashboard 埠預設 8787，衝突自動遞增
- gate 支援 --mode all|live|audio|split
- 磁碟空間不足時自動換到 G:\LangLiveRecorder_Alpha5 開新檔續錄
- Instagram 相關草稿已刪除

輸出路徑：
- 預設寫在專案目錄（E:\LangLiveRecorder_Alpha5）
- 剩餘空間低於 disk_min_free_mb（預設 2048MB）→ 換碟至 fallback_output_dir
  （預設 G:\LangLiveRecorder_Alpha5，啟動時自動建立）
- 可在 config.json → recorder.output_dir / fallback_output_dir 調整

新增：
- 同一套 checker 同時看 langweb（直播）與 audiolive（聲播）
- 輸出檔名（定案）：聲播 `{id}A_時間.ts`，直播 `{id}Y_時間.ts`
- 視窗標題：A5-LIVE / A5-AUDIO，不與 Alpha4 的 TTP 標題衝突
- 聲播不套用「有聲無畫」失敗邏輯

名單：
- members.json 共用
- 平台前提：同一帳號不會同時進行直播與聲播
- checker 先查 langweb，沒開播再查 audiolive，用來判定當下模式（Y 或 A）

啟動：
> run.bat
  （自動開 Tk Dashboard＋checker）

單獨開 Tk：
> tkinter_dashboard.bat

選用瀏覽器儀表板（凍結新 UX）：
> dashboard.bat

手動：
> record.bat {room_id} live
> record.bat {room_id} audio


--------------------------------------
--------------------------------------
專案定位
--------------------------------------
TPE48 LangLiveRecorder 用於監控 Lang Live 開播狀態，並透過 ffmpeg 錄製直播內容，
同時提供本機儀表板、Tk 控制台、品質驗收與發版自動化流程。

核心流程：
1) Checker 讀取 members 名單並輪詢直播狀態
2) 發現開播時啟動 Recorder
3) Recorder 寫入錄影檔與歷史資料
4) Dashboard / Tkinter 顯示即時快照與操作入口


--------------------------------------
目前版本與追蹤方式
--------------------------------------
- 建議版本字串：5.2.2-alpha
- 建議 Git tag：v5.2.2-alpha
- 目前主要分支：alpha5-dev
- 正式發版基底：master

本機查詢：
> git describe --tags --always
> git log --oneline -10


--------------------------------------
環境需求
--------------------------------------
- Windows（主要運行平台）
- Python 3.9+（CI 使用 3.11）
- ffmpeg / ffprobe（可放專案根目錄或加入 PATH；ffprobe 為錄影中 A/V 即時檢查所需）


--------------------------------------
主要檔案
--------------------------------------
- ttp_checker.py：輪詢與啟動錄影器
- ttp_recorder.py：錄影主流程、卡住重啟、錄影結果驗證
- recorder_core.py：失敗分類、退避、參數正規化（可測試邏輯）
- dashboard.py：本機 Web 儀表板（5.2：建議／輸出碟）
- status_copy.py：狀態文案與失敗建議
- tkinter_dashboard.py：桌面控制台（監控總覽、設定、操作）
- docs/backup_recorder_spec.md：備援錄影完整規格（先 Y；通過前不實作）
- tools/_archived/：封存模組（dns_fallback_proxy.py）
- alpha5_gate.py：品質門檻檢查腳本
- monthly_quality_report.py：月度品質報告輸出


--------------------------------------
設定檔（config.json）
--------------------------------------
集中管理錄影穩定性與品質門檻，主要區塊如下：

- recorder.*：卡住秒數、重啟上限、分段與退避策略、output_mode（remux/copy）、max_av_duration_gap_seconds
- alpha5_gate.*：升版檢查門檻
- monthly_quality.*：月報門檻設定

Tkinter 控制台可直接載入、編輯、驗證與儲存設定。


--------------------------------------
啟動方式（批次檔）
--------------------------------------
1) 主監控（預設群組）
> run.bat

2) other 群組監控
> other.bat

3) 手動錄製單一成員
> record.bat {langlive_id}

4) 互動式輸入 UID 錄製
> adhoc.bat

5) 錄畫模式 MVP（快速手錄小窗）
> record_mvp.bat

6) Web 儀表板
> dashboard.bat
瀏覽器： http://127.0.0.1:8787

7) Tkinter 控制台
> tkinter_dashboard.bat


--------------------------------------
輸出資料
--------------------------------------
- 錄影檔：{uid}Y_YYMMDD_HH_MM_SS.ts（stall 重啟會產生新檔，同秒重啟可能帶 _rN 後綴）
- 封面：liveimg/*_liveimg.*
- 快照：data/dashboard_state.json
- 錄影中：data/active_recordings.json
- 錄影歷史：data/recording_history.json
- 封面快取：data/liveimg_cache.json
- 月報輸出：data/reports/quality-YYYY-MM.md


--------------------------------------
品質驗收與測試
--------------------------------------
Alpha 5 gate：
> python alpha5_gate.py

指定期間 gate：
> python alpha5_gate.py --days 7 --min-records 10

月度品質報告：
> python monthly_quality_report.py --year 2026 --month 5

單元測試：
> python -m unittest discover -s tests -p "test_*.py"


--------------------------------------
CI / Release（GitHub Actions）
--------------------------------------
- .github/workflows/python-ci.yml
  - 語法檢查
  - gate smoke
  - tests/* 單元測試

- .github/workflows/release.yml
  - 推送 tag（v*）後建立 Release 與 zip 資產

- .github/workflows/monthly-quality-report.yml
  - 排程或手動產出月度品質報告 artifact


--------------------------------------
發版策略（摘要）
--------------------------------------
- master：可發版主幹
- alpha5-dev：整合與迭代分支
- feature/*：短生命週期分支，合併前需通過 CI
- tag：v主版.次版.修補[-alpha.N]

完整發版節奏與回滾流程請見：
docs/release_train.md


--------------------------------------
近期版本重點（6.0.0-alpha）
--------------------------------------
- 主控制面升級為 PySide6（pyside_dashboard.py）；run.bat 改開 A6-GUI＋checker
- P1 快速下播判定：斷流優先查 API、輕量 HTTP/m3u8 預檢、-rw_timeout 10s、自動清理 0 bytes 空檔
- P2 A/V 保護強化：max_av_duration_gap_seconds 支援 0.5s 小數（預設 1.0s 連續 2 次）、新增有畫無聲偵測
- 新增 ffmpeg_updater.py（無錄影時安全更新與回滾）與 packet_sanitizer.py（手動封包健檢與清洗）
- recorder_core.py 加入 atomic_write_json 與 log 自動清理（cleanup_old_logs）

上一版（5.2.2-alpha）重點：
- 主控制面改 Tk；run.bat 開 A5-TK＋checker
- Tk 設定 L1／L2／L3；監控追平 5.2.1（過濾／碟／建議）
- Web dashboard 降為選用並凍結新 UX

上一版（5.2.1-alpha）重點：
- UI/UX Round5：Web 首屏重排、名單預設過濾、歷史砍欄、HLS 預設藏
- 維持 meta refresh；皮膚本場跳過

上一版（5.2.0-alpha）重點：
- run.bat 單一入口：開 dashboard（自動開瀏覽器）＋ checker
- 狀態文案統一（status_copy.py）；歷史「值班建議」
- dashboard 顯示輸出碟／備援碟計數；換碟分類標示
- 承 5.1：直連、Y／A、埠遞增、爆碟換 G:

上一版（5.1.0-alpha）重點：
- 主路徑斷開 DNS fallback proxy（後封存至 tools/_archived）
- active／history 寫入 mode／kind；dashboard 顯示直播 Y／聲播 A
- alpha5_gate 支援 --mode all|live|audio|split
- record.bat 備援改為 ENABLE_BACKUP=1 才同步（正式備援仍掛 6.0）
- 版本字串統一 5.1.0-alpha

上一版（5.0.0-alpha）重點：
- 合併直播＋聲播；輸出 A_／Y_；checker 互斥偵測


--------------------------------------
Watchdog（Windows 排程）
--------------------------------------
建立：
> create_watchdog.bat

移除：
> remove_watchdog.bat


--------------------------------------
授權與使用提醒
--------------------------------------
請遵守平台條款與著作權規範。本工具僅用於合法授權範圍內的錄製與維運用途。
