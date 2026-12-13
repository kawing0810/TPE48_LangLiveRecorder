#!/usr/bin/python
# coding=utf-8
"""Modern PySide6 desktop control center for LangLiveRecorder Alpha6."""

import json
import os
import subprocess
import sys
from datetime import datetime

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QDoubleSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ffmpeg_updater import (
    check_remote_ffmpeg_version,
    get_backup_info,
    get_local_ffmpeg_info,
    has_active_recordings,
    rollback_ffmpeg,
    update_ffmpeg,
)
from packet_sanitizer import inspect_media_packets, sanitize_media_file
from recorder_core import (
    DEFAULT_RECORDER_CONFIG,
    atomic_write_json,
    disk_free_bytes,
    is_success_record,
    normalize_recorder_config,
    resolve_output_roots,
    stop_recording_by_uid,
)
from status_copy import (
    advice_with_category,
    drive_label,
    is_duty_failure,
    is_fallback_drive,
    member_is_focus,
    onair_label,
    recent_fail_uids,
    recording_state_label,
    result_label,
)

CURRENT_PATH = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_PATH, "data")
os.makedirs(DATA_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(CURRENT_PATH, "config.json")
MEMBERS_FILE = os.path.join(CURRENT_PATH, "members.json")
CHECKER_STATE_FILE = os.path.join(DATA_DIR, "dashboard_state.json")
ACTIVE_RECORDINGS_FILE = os.path.join(DATA_DIR, "active_recordings.json")
RECORDING_HISTORY_FILE = os.path.join(DATA_DIR, "recording_history.json")

DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Microsoft JhengHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#Sidebar {
    background-color: #111827;
    border-right: 1px solid #1e293b;
}
QPushButton#NavBtn {
    text-align: left;
    padding: 12px 16px;
    border: none;
    border-radius: 8px;
    color: #94a3b8;
    font-weight: 600;
    background-color: transparent;
}
QPushButton#NavBtn:hover {
    background-color: #1e293b;
    color: #f8fafc;
}
QPushButton#NavBtn[active="true"] {
    background-color: #1d4ed8;
    color: #ffffff;
}
QFrame#Card {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 10px;
}
QPushButton {
    background-color: #2563eb;
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #3b82f6;
}
QPushButton:disabled {
    background-color: #334155;
    color: #64748b;
}
QPushButton#SecondaryBtn {
    background-color: #334155;
    color: #e2e8f0;
}
QPushButton#SecondaryBtn:hover {
    background-color: #475569;
}
QPushButton#DangerBtn {
    background-color: #dc2626;
    color: #ffffff;
}
QPushButton#DangerBtn:hover {
    background-color: #ef4444;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QListWidget {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 8px;
    color: #f1f5f9;
}
QTableWidget {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
    gridline-color: #334155;
    selection-background-color: #1d4ed8;
}
QHeaderView::section {
    background-color: #0f172a;
    color: #94a3b8;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: 700;
}
QGroupBox {
    border: 1px solid #334155;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 700;
    color: #93c5fd;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QProgressBar {
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    background-color: #0f172a;
    height: 20px;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 5px;
}
"""


def load_json_safe(path, default):
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def read_version_string():
    vfile = os.path.join(CURRENT_PATH, "VERSION.txt")
    if os.path.isfile(vfile):
        try:
            with open(vfile, "r", encoding="utf-8-sig") as f:
                return f.read().strip()
        except Exception:
            pass
    return "6.0.0-alpha"


def format_mb(bytes_val):
    if bytes_val is None:
        return "?"
    gb = bytes_val / (1024 ** 3)
    if gb >= 1.0:
        return f"{gb:.1f} GB"
    return f"{bytes_val / (1024 ** 2):.0f} MB"


class SanitizeWorker(QThread):
    log_signal = Signal(str)
    done_signal = Signal(dict)

    def __init__(self, mode, files, trim_kf=True):
        super().__init__()
        self.mode = mode  # "scan" or "clean"
        self.files = files
        self.trim_kf = trim_kf

    def run(self):
        results = []
        for idx, path in enumerate(self.files, start=1):
            name = os.path.basename(path)
            if self.mode == "scan":
                self.log_signal.emit(f"[{idx}/{len(self.files)}] 掃描中：{name} ...")
                res = inspect_media_packets(path, base_dir=CURRENT_PATH)
                results.append(res)
                if res.get("ok"):
                    status = "⚠ 建議清洗" if res.get("needs_clean") else "✅ 良好"
                    self.log_signal.emit(
                        f"  -> {status} | 總錯誤={res.get('total_errors')} "
                        f"(壞包={res.get('corrupt_packet_count')}, 時間戳={res.get('pts_error_count')}) "
                        f"| A/V差={res.get('av_gap_seconds', 0):.1f}s | 首關鍵幀={res.get('first_keyframe_pts')}"
                    )
                    for err in (res.get("sample_errors") or [])[:3]:
                        self.log_signal.emit(f"     · {err}")
                else:
                    self.log_signal.emit(f"  -> 掃描失敗：{res.get('error')}")
            else:
                self.log_signal.emit(f"[{idx}/{len(self.files)}] 清洗中：{name} ...")
                res = sanitize_media_file(
                    path,
                    base_dir=CURRENT_PATH,
                    trim_leading_non_keyframe=self.trim_kf,
                )
                results.append(res)
                if res.get("ok"):
                    self.log_signal.emit(f"  -> {res.get('message')} (輸出: {res.get('output_path')})")
                else:
                    self.log_signal.emit(f"  -> 清洗失敗：{res.get('error')}")
        self.done_signal.emit({"mode": self.mode, "results": results})


class FFmpegUpdateWorker(QThread):
    status_signal = Signal(str)
    progress_signal = Signal(int, int)
    done_signal = Signal(dict)

    def __init__(self, action, source="btbn", force=False):
        super().__init__()
        self.action = action  # "check", "update", "rollback"
        self.source = source
        self.force = force

    def run(self):
        try:
            if self.action == "check":
                local_info = get_local_ffmpeg_info(CURRENT_PATH)
                remote_info = check_remote_ffmpeg_version(source=self.source)
                self.done_signal.emit({
                    "action": "check",
                    "ok": True,
                    "local": local_info,
                    "remote": remote_info,
                })
            elif self.action == "update":
                res = update_ffmpeg(
                    CURRENT_PATH,
                    source=self.source,
                    force=self.force,
                    progress_cb=lambda d, t: self.progress_signal.emit(d, t),
                    status_cb=lambda msg: self.status_signal.emit(msg),
                )
                self.done_signal.emit({"action": "update", **res})
            elif self.action == "rollback":
                res = rollback_ffmpeg(CURRENT_PATH)
                self.done_signal.emit({"action": "rollback", **res})
        except Exception as exc:
            self.done_signal.emit({"action": self.action, "ok": False, "message": str(exc)})


class KpiCard(QFrame):
    def __init__(self, title, value="--", sub=""):
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 600;")
        self.val_lbl = QLabel(value)
        self.val_lbl.setStyleSheet("color: #f8fafc; font-size: 22px; font-weight: 700;")
        self.sub_lbl = QLabel(sub)
        self.sub_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(self.title_lbl)
        layout.addWidget(self.val_lbl)
        layout.addWidget(self.sub_lbl)

    def set_data(self, value, sub=""):
        self.val_lbl.setText(str(value))
        self.sub_lbl.setText(str(sub))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.version = read_version_string()
        self.setWindowTitle(f"LangLiveRecorder {self.version} — PySide6 主控台")
        self.resize(1220, 780)
        self.nav_buttons = []
        self.worker = None

        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QHBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 16, 12, 16)
        sb_layout.setSpacing(6)

        brand = QLabel(f"LangLiveRecorder\n{self.version}")
        brand.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: 800; padding: 6px 8px 14px 8px;")
        sb_layout.addWidget(brand)

        self.stack = QStackedWidget()
        pages = [
            ("📡  監控總覽", self._build_monitor_page()),
            ("🧹  封包健檢與清洗", self._build_sanitizer_page()),
            ("🔄  FFmpeg 更新", self._build_updater_page()),
            ("⚙  系統設定", self._build_settings_page()),
        ]
        for idx, (label, page) in enumerate(pages):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setProperty("active", idx == 0)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)
            self.stack.addWidget(page)

        sb_layout.addStretch()
        self.sb_status = QLabel("就緒")
        self.sb_status.setStyleSheet("color: #64748b; font-size: 11px; padding: 6px;")
        sb_layout.addWidget(self.sb_status)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(self.stack, 1)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_monitor_data)
        self.refresh_timer.start(3000)
        self.refresh_monitor_data()
        self.refresh_local_ffmpeg_ui()
        self.load_settings_to_ui()

    def _switch_page(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == idx)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    # ---------- Page 1: Monitor ----------
    def _build_monitor_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        kpi_row = QHBoxLayout()
        self.kpi_active = KpiCard("錄影中", "0", "直播 0 / 聲播 0")
        self.kpi_fail = KpiCard("需注意失敗", "0", "近期錄影異常")
        self.kpi_disk = KpiCard("輸出磁碟剩餘", "--", "")
        self.kpi_checker = KpiCard("Checker 更新", "--", "")
        for c in (self.kpi_active, self.kpi_fail, self.kpi_disk, self.kpi_checker):
            kpi_row.addWidget(c)
        layout.addLayout(kpi_row)

        toolbar = QHBoxLayout()
        self.chk_focus_only = QCheckBox("僅顯示值班關注（開播／錄影中／近期失敗）")
        self.chk_focus_only.setChecked(True)
        self.chk_focus_only.stateChanged.connect(self.refresh_monitor_data)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("搜尋 UID 或暱稱...")
        self.search_box.setFixedWidth(220)
        self.search_box.textChanged.connect(self.refresh_monitor_data)
        btn_refresh = QPushButton("立即重新整理")
        btn_refresh.setObjectName("SecondaryBtn")
        btn_refresh.clicked.connect(self.refresh_monitor_data)
        toolbar.addWidget(self.chk_focus_only)
        toolbar.addStretch()
        toolbar.addWidget(self.search_box)
        toolbar.addWidget(btn_refresh)
        layout.addLayout(toolbar)

        self.member_table = QTableWidget(0, 6)
        self.member_table.setHorizontalHeaderLabels(["UID", "暱稱", "開播狀態", "錄影狀態", "輸出磁碟", "操作"])
        self.member_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.member_table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.member_table, 3)

        hist_lbl = QLabel("近期錄影歷史（最新 20 筆）")
        hist_lbl.setStyleSheet("font-weight: 700; color: #93c5fd;")
        layout.addWidget(hist_lbl)

        self.history_table = QTableWidget(0, 6)
        self.history_table.setHorizontalHeaderLabels(["暱稱", "模式", "結果", "輸出碟", "值班建議", "結束時間"])
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.history_table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.history_table, 2)
        return page

    def refresh_monitor_data(self):
        raw_cfg = load_json_safe(CONFIG_FILE, {})
        cfg = normalize_recorder_config(raw_cfg.get("recorder") if isinstance(raw_cfg.get("recorder"), dict) else raw_cfg)
        primary_root, fallback_root = resolve_output_roots(
            cfg.get("output_dir", ""),
            cfg.get("fallback_output_dir", ""),
            CURRENT_PATH,
        )
        primary_free = disk_free_bytes(primary_root)
        fallback_free = disk_free_bytes(fallback_root)
        self.kpi_disk.set_data(
            format_mb(primary_free),
            f"備援碟: {format_mb(fallback_free)}",
        )

        snap = load_json_safe(CHECKER_STATE_FILE, {})
        active_map = load_json_safe(ACTIVE_RECORDINGS_FILE, {})
        history = load_json_safe(RECORDING_HISTORY_FILE, [])
        if not isinstance(history, list):
            history = []

        updated_at = snap.get("updated_at") or "--"
        self.kpi_checker.set_data(updated_at[-8:] if len(updated_at) >= 8 else updated_at, snap.get("group", ""))

        live_cnt = sum(1 for v in active_map.values() if isinstance(v, dict) and v.get("mode") != "audio")
        audio_cnt = sum(1 for v in active_map.values() if isinstance(v, dict) and v.get("mode") == "audio")
        self.kpi_active.set_data(str(len(active_map)), f"直播 {live_cnt} / 聲播 {audio_cnt}")

        recent_fails = [r for r in history[-30:] if is_duty_failure(r)]
        self.kpi_fail.set_data(str(len(recent_fails)), "最近 30 筆內")

        fail_uids = recent_fail_uids(history)
        active_uids = {
            str(v.get("uid", "")) for v in active_map.values() if isinstance(v, dict)
        }
        members = snap.get("members") or []
        focus_only = self.chk_focus_only.isChecked()
        q = self.search_box.text().strip().lower()

        filtered = []
        for m in members:
            uid = str(m.get("uid", ""))
            nick = str(m.get("nickname", ""))
            is_rec = uid in active_uids or uid in active_map or f"{uid}_A" in active_map or f"{uid}_A_bypass" in active_map
            if focus_only and not member_is_focus(m, active_map, active_uids, fail_uids):
                continue
            if q and q not in uid.lower() and q not in nick.lower():
                continue
            filtered.append((m, is_rec))

        self.member_table.setRowCount(len(filtered))
        for row, (m, is_rec) in enumerate(filtered):
            uid = str(m.get("uid", ""))
            nick = str(m.get("nickname", ""))
            rec_info = active_map.get(uid) or active_map.get(f"{uid}_A") or active_map.get(f"{uid}_A_bypass") or {}
            out_file = rec_info.get("output_file", "")

            self.member_table.setItem(row, 0, QTableWidgetItem(uid))
            self.member_table.setItem(row, 1, QTableWidgetItem(nick))
            self.member_table.setItem(row, 2, QTableWidgetItem(onair_label(
                is_live=bool(m.get("is_live")),
                is_audio=bool(m.get("is_audio")),
                mode=m.get("mode"),
                kind=m.get("kind"),
            )))
            self.member_table.setItem(row, 3, QTableWidgetItem(recording_state_label(
                is_rec, launched=bool(m.get("launched_recorder"))
            )))
            self.member_table.setItem(row, 4, QTableWidgetItem(drive_label(out_file) if out_file else "-"))

            act_widget = QWidget()
            act_layout = QHBoxLayout(act_widget)
            act_layout.setContentsMargins(4, 2, 4, 2)
            act_layout.setSpacing(4)
            if is_rec:
                btn_stop = QPushButton("停止")
                btn_stop.setObjectName("DangerBtn")
                btn_stop.clicked.connect(lambda _=False, u=uid: self._stop_uid(u))
                act_layout.addWidget(btn_stop)
            else:
                btn_y = QPushButton("錄Y")
                btn_y.clicked.connect(lambda _=False, u=uid: self._start_uid(u, "live"))
                btn_a = QPushButton("錄A")
                btn_a.setObjectName("SecondaryBtn")
                btn_a.clicked.connect(lambda _=False, u=uid: self._start_uid(u, "audio"))
                act_layout.addWidget(btn_y)
                act_layout.addWidget(btn_a)
            self.member_table.setCellWidget(row, 5, act_widget)

        recent_hist = list(reversed(history[-20:]))
        self.history_table.setRowCount(len(recent_hist))
        for row, r in enumerate(recent_hist):
            mode_txt = "聲播 A" if r.get("mode") == "audio" else "直播 Y"
            ok_rec = is_success_record(r)
            self.history_table.setItem(row, 0, QTableWidgetItem(str(r.get("nickname") or r.get("uid") or "")))
            self.history_table.setItem(row, 1, QTableWidgetItem(mode_txt))
            self.history_table.setItem(row, 2, QTableWidgetItem(result_label(ok_rec)))
            self.history_table.setItem(row, 3, QTableWidgetItem(drive_label(r.get("output_file", ""))))
            self.history_table.setItem(row, 4, QTableWidgetItem(advice_with_category(
                r.get("failure_category", ""),
                r.get("reason", ""),
                success=ok_rec,
            )))
            self.history_table.setItem(row, 5, QTableWidgetItem(str(r.get("ended_at", ""))[-8:]))

    def _start_uid(self, uid, mode):
        try:
            if mode == "audio":
                raw_cfg = load_json_safe(CONFIG_FILE, {})
                rec_cfg = raw_cfg.get("recorder") if isinstance(raw_cfg.get("recorder"), dict) else {}
                engine = str(rec_cfg.get("audio_record_engine", "bypass") or "bypass").strip().lower()
                if engine != "hls":
                    subprocess.Popen(["cmd", "/c", "record_bypass.bat", str(uid)], cwd=CURRENT_PATH)
                    self.sb_status.setText(f"已啟動聲播 Bypass {uid}")
                    return
            subprocess.Popen(["cmd", "/c", "start", f"A6-{mode.upper()}-{uid}", "record.bat", str(uid), mode], cwd=CURRENT_PATH)
            self.sb_status.setText(f"已啟動 {uid} ({mode})")
        except Exception as exc:
            QMessageBox.warning(self, "啟動失敗", str(exc))

    def _stop_uid(self, uid):
        stop_recording_by_uid(uid, CURRENT_PATH)
        self.sb_status.setText(f"已送出停止訊號：{uid}")
        QTimer.singleShot(800, self.refresh_monitor_data)

    # ---------- Page 2: Packet Sanitizer ----------
    def _build_sanitizer_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        info = QLabel("手動挑選 .ts / .mkv 錄影檔進行封包健檢與無損壞包清洗（產出 *_clean.ts，絕不覆蓋原始檔）。")
        info.setStyleSheet("color: #94a3b8;")
        layout.addWidget(info)

        btn_row = QHBoxLayout()
        btn_pick = QPushButton("選擇媒體檔案...")
        btn_pick.clicked.connect(self._pick_sanitize_files)
        btn_recent = QPushButton("帶入近期錄影檔")
        btn_recent.setObjectName("SecondaryBtn")
        btn_recent.clicked.connect(self._load_recent_files_to_sanitizer)
        btn_clear = QPushButton("清空清單")
        btn_clear.setObjectName("SecondaryBtn")
        btn_clear.clicked.connect(lambda: self.san_list.clear())
        btn_row.addWidget(btn_pick)
        btn_row.addWidget(btn_recent)
        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.san_list = QListWidget()
        self.san_list.setMaximumHeight(160)
        layout.addWidget(self.san_list)

        opt_row = QHBoxLayout()
        self.chk_trim_kf = QCheckBox("修剪開頭無關鍵幀前的殘缺片段（改善開頭綠屏/不同步）")
        self.chk_trim_kf.setChecked(True)
        self.btn_scan = QPushButton("1. 掃描封包健康度")
        self.btn_scan.setObjectName("SecondaryBtn")
        self.btn_scan.clicked.connect(lambda: self._run_sanitizer("scan"))
        self.btn_clean = QPushButton("2. 執行無損壞包清洗")
        self.btn_clean.clicked.connect(lambda: self._run_sanitizer("clean"))
        opt_row.addWidget(self.chk_trim_kf)
        opt_row.addStretch()
        opt_row.addWidget(self.btn_scan)
        opt_row.addWidget(self.btn_clean)
        layout.addLayout(opt_row)

        self.san_log = QTextEdit()
        self.san_log.setReadOnly(True)
        layout.addWidget(self.san_log, 1)
        return page

    def _pick_sanitize_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "選擇錄影檔", CURRENT_PATH, "Media Files (*.ts *.mkv *.mp4 *.flv);;All Files (*)"
        )
        existing = {self.san_list.item(i).text() for i in range(self.san_list.count())}
        for f in files:
            if f not in existing:
                self.san_list.addItem(f)

    def _load_recent_files_to_sanitizer(self):
        history = load_json_safe(RECORDING_HISTORY_FILE, [])
        existing = {self.san_list.item(i).text() for i in range(self.san_list.count())}
        added = 0
        for rec in reversed(history[-20:]):
            p = rec.get("output_file") or ""
            if p and os.path.isfile(p) and p not in existing:
                self.san_list.addItem(p)
                existing.add(p)
                added += 1
        self.san_log.append(f"已從近期紀錄帶入 {added} 個存在於本機的檔案。")

    def _run_sanitizer(self, mode):
        files = [self.san_list.item(i).text() for i in range(self.san_list.count())]
        if not files:
            QMessageBox.information(self, "提示", "請先加入至少一個媒體檔案。")
            return
        self.btn_scan.setEnabled(False)
        self.btn_clean.setEnabled(False)
        self.worker = SanitizeWorker(mode, files, trim_kf=self.chk_trim_kf.isChecked())
        self.worker.log_signal.connect(self.san_log.append)
        self.worker.done_signal.connect(self._on_sanitize_done)
        self.worker.start()

    def _on_sanitize_done(self, _res):
        self.btn_scan.setEnabled(True)
        self.btn_clean.setEnabled(True)
        self.san_log.append("=== 作業完成 ===\n")

    # ---------- Page 3: FFmpeg Updater ----------
    def _build_updater_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        self.lbl_ff_local = QLabel("--")
        self.lbl_ff_remote = QLabel("尚未檢查")
        self.lbl_ff_backup = QLabel("--")
        self.cmb_ff_source = QComboBox()
        self.cmb_ff_source.addItems(["btbn (GitHub GPL Zip - 推薦)", "gyan (gyan.dev Essentials Zip)"])
        form.addRow("本機 FFmpeg 版本：", self.lbl_ff_local)
        form.addRow("遠端最新版本：", self.lbl_ff_remote)
        form.addRow("上一版備份：", self.lbl_ff_backup)
        form.addRow("下載來源：", self.cmb_ff_source)
        layout.addWidget(card)

        btn_row = QHBoxLayout()
        self.btn_ff_check = QPushButton("檢查更新")
        self.btn_ff_check.setObjectName("SecondaryBtn")
        self.btn_ff_check.clicked.connect(lambda: self._run_ff_action("check"))
        self.btn_ff_update = QPushButton("安全下載並更新（無錄影時執行）")
        self.btn_ff_update.clicked.connect(lambda: self._run_ff_action("update"))
        self.btn_ff_rollback = QPushButton("回滾上一版")
        self.btn_ff_rollback.setObjectName("DangerBtn")
        self.btn_ff_rollback.clicked.connect(lambda: self._run_ff_action("rollback"))
        btn_row.addWidget(self.btn_ff_check)
        btn_row.addWidget(self.btn_ff_update)
        btn_row.addWidget(self.btn_ff_rollback)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.ff_progress = QProgressBar()
        self.ff_progress.setValue(0)
        layout.addWidget(self.ff_progress)

        self.ff_log = QTextEdit()
        self.ff_log.setReadOnly(True)
        layout.addWidget(self.ff_log, 1)
        return page

    def refresh_local_ffmpeg_ui(self):
        info = get_local_ffmpeg_info(CURRENT_PATH)
        ver = info.get("version") or info.get("error") or "未安裝"
        self.lbl_ff_local.setText(f"{ver}  (建置日期: {info.get('build_date') or '未知'})")
        binfo = get_backup_info(CURRENT_PATH)
        if binfo["has_backup"]:
            meta = binfo.get("meta") or {}
            self.lbl_ff_backup.setText(f"有備份 ({meta.get('version') or '未知版本'}, {meta.get('backed_up_at') or ''})")
        else:
            self.lbl_ff_backup.setText("尚無備份")

    def _run_ff_action(self, action):
        src = "gyan" if self.cmb_ff_source.currentIndex() == 1 else "btbn"
        if action in ("update", "rollback"):
            active, cnt = has_active_recordings(CURRENT_PATH)
            if active:
                QMessageBox.warning(self, "錄影進行中", f"目前有 {cnt} 個錄影進行中，已阻止替換 FFmpeg。")
                return
        self.btn_ff_check.setEnabled(False)
        self.btn_ff_update.setEnabled(False)
        self.btn_ff_rollback.setEnabled(False)
        self.ff_progress.setValue(0)
        self.worker = FFmpegUpdateWorker(action, source=src)
        self.worker.status_signal.connect(self.ff_log.append)
        self.worker.progress_signal.connect(self._on_ff_progress)
        self.worker.done_signal.connect(self._on_ff_done)
        self.worker.start()

    def _on_ff_progress(self, downloaded, total):
        if total > 0:
            self.ff_progress.setMaximum(100)
            self.ff_progress.setValue(int(downloaded * 100 / total))

    def _on_ff_done(self, res):
        self.btn_ff_check.setEnabled(True)
        self.btn_ff_update.setEnabled(True)
        self.btn_ff_rollback.setEnabled(True)
        if res.get("action") == "check" and res.get("ok"):
            rem = res["remote"]
            self.lbl_ff_remote.setText(f"{rem.get('version')} ({rem.get('source')})")
            self.ff_log.append(f"檢查完成：遠端 {rem.get('version')} / 建置 {rem.get('build_date')}")
        else:
            self.ff_log.append(res.get("message") or str(res))
        self.refresh_local_ffmpeg_ui()

    # ---------- Page 4: Settings ----------
    def _build_settings_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        g1 = QGroupBox("L1：輸出路徑與磁碟保護")
        f1 = QFormLayout(g1)
        self.ed_output_dir = QLineEdit()
        self.ed_fallback_dir = QLineEdit()
        self.sp_disk_min = QSpinBox()
        self.sp_disk_min.setRange(256, 102400)
        self.cmb_audio_engine = QComboBox()
        self.cmb_audio_engine.addItems(["bypass", "hls"])
        f1.addRow("主輸出目錄 (留空為專案根目錄)：", self.ed_output_dir)
        f1.addRow("爆碟備援目錄：", self.ed_fallback_dir)
        f1.addRow("最小保留空間 (MB)：", self.sp_disk_min)
        f1.addRow("聲播錄影引擎：", self.cmb_audio_engine)
        layout.addWidget(g1)

        g2 = QGroupBox("L2：強制分段與 A/V 同步保護（建議維持嚴格門檻以防整檔不同步）")
        f2 = QFormLayout(g2)
        self.sp_stall_sec = QSpinBox()
        self.sp_stall_sec.setRange(5, 120)
        self.sp_av_interval = QSpinBox()
        self.sp_av_interval.setRange(3, 30)
        self.sp_av_gap = QDoubleSpinBox()
        self.sp_av_gap.setRange(0.5, 600.0)
        self.sp_av_gap.setSingleStep(0.5)
        self.sp_av_gap.setDecimals(1)
        self.sp_av_gap_consecutive = QSpinBox()
        self.sp_av_gap_consecutive.setRange(1, 10)
        self.sp_audio_only_cnt = QSpinBox()
        self.sp_audio_only_cnt.setRange(1, 10)
        self.sp_video_only_cnt = QSpinBox()
        self.sp_video_only_cnt.setRange(1, 10)
        self.chk_reconnect = QCheckBox("啟用 ffmpeg_reconnect（注意：直播啟用可能導致單檔影音不同步）")
        f2.addRow("卡頓判定秒數 (stall_seconds)：", self.sp_stall_sec)
        f2.addRow("A/V 檢查間隔秒數：", self.sp_av_interval)
        f2.addRow("A/V 最大時長差容許 (秒)：", self.sp_av_gap)
        f2.addRow("A/V 時長差連續超標次數：", self.sp_av_gap_consecutive)
        f2.addRow("連續無畫面觸發分段次數：", self.sp_audio_only_cnt)
        f2.addRow("連續無聲音觸發分段次數：", self.sp_video_only_cnt)
        f2.addRow(self.chk_reconnect)
        layout.addWidget(g2)

        btn_save = QPushButton("儲存設定（含二次確認）")
        btn_save.clicked.connect(self.save_settings_from_ui)
        layout.addWidget(btn_save)
        layout.addStretch()

        scroll.setWidget(container)
        return scroll

    def load_settings_to_ui(self):
        raw = load_json_safe(CONFIG_FILE, {})
        rec = normalize_recorder_config(raw)
        self.ed_output_dir.setText(rec.get("output_dir", ""))
        self.ed_fallback_dir.setText(rec.get("fallback_output_dir", ""))
        self.sp_disk_min.setValue(int(rec.get("disk_min_free_mb", 2048)))
        idx = self.cmb_audio_engine.findText(str(rec.get("audio_record_engine", "bypass")))
        self.cmb_audio_engine.setCurrentIndex(max(0, idx))
        self.sp_stall_sec.setValue(int(rec.get("stall_seconds", 15)))
        self.sp_av_interval.setValue(int(rec.get("av_check_interval_seconds", 3)))
        self.sp_av_gap.setValue(float(rec.get("max_av_duration_gap_seconds", 1.0)))
        self.sp_av_gap_consecutive.setValue(int(rec.get("av_gap_consecutive_count", 2)))
        self.sp_audio_only_cnt.setValue(int(rec.get("audio_only_probe_fail_count", 1)))
        self.sp_video_only_cnt.setValue(int(rec.get("video_only_probe_fail_count", 2)))
        self.chk_reconnect.setChecked(bool(rec.get("ffmpeg_reconnect", False)))

    def save_settings_from_ui(self):
        reply = QMessageBox.question(
            self, "確認儲存", "確定要將目前設定寫入 config.json 嗎？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return
        raw = load_json_safe(CONFIG_FILE, {})
        rec = raw.get("recorder") if isinstance(raw.get("recorder"), dict) else dict(DEFAULT_RECORDER_CONFIG)
        rec["output_dir"] = self.ed_output_dir.text().strip()
        rec["fallback_output_dir"] = self.ed_fallback_dir.text().strip()
        rec["disk_min_free_mb"] = self.sp_disk_min.value()
        rec["audio_record_engine"] = self.cmb_audio_engine.currentText()
        rec["stall_seconds"] = self.sp_stall_sec.value()
        rec["av_check_interval_seconds"] = self.sp_av_interval.value()
        rec["max_av_duration_gap_seconds"] = round(self.sp_av_gap.value(), 2)
        rec["av_gap_consecutive_count"] = self.sp_av_gap_consecutive.value()
        rec["audio_only_probe_fail_count"] = self.sp_audio_only_cnt.value()
        rec["video_only_probe_fail_count"] = self.sp_video_only_cnt.value()
        rec["ffmpeg_reconnect"] = self.chk_reconnect.isChecked()
        raw["recorder"] = rec
        atomic_write_json(CONFIG_FILE, raw, indent=2)
        QMessageBox.information(self, "完成", "設定已儲存。")


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
