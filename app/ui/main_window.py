#!/usr/bin/python
# coding=utf-8
"""V9 Braun MainWindow coordinating LivePoller, RecorderManager, MiniWindows, and Tools."""

import os
import re
import shutil
import subprocess
import threading

from PySide6.QtCore import QPoint, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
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
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.checker.poller import LivePoller
from app.core.config import (
    DEFAULT_RECORDER_CONFIG,
    disk_free_bytes,
    load_config_file,
    normalize_recorder_config,
    resolve_output_roots,
    save_config_file,
)
from app.core.database import RecorderDatabase
from app.core.langlive_api import LangLiveClient
from app.core.status_copy import advice_with_category, is_success_record, output_drive
from app.recorder.manager import RecorderManager
from app.tools.ffmpeg_updater import (
    check_remote_ffmpeg_version,
    get_backup_info,
    get_local_ffmpeg_info,
    rollback_ffmpeg,
    update_ffmpeg,
)
from app.tools.packet_sanitizer import inspect_media_packets, sanitize_media_file
from app.ui.recorder_window import RecorderMiniWindow
from app.ui.session_dialog import (
    RecordCardWidget,
    SessionDetailDialog,
    SessionDetailPanel,
    format_duration_hm,
)
from app.ui.theme import build_qss, create_braun_app_icon
from app.ui.tray import SystemTrayController


def _fmt_gb(b):
    if b is None:
        return "?"
    gb = b / (1024 ** 3)
    return f"{gb:.1f}G" if gb >= 1.0 else f"{b / (1024 ** 2):.0f}M"


def _parse_uid_input(text):
    raw = (text or "").strip()
    m = re.search(r"(\d{5,10})", raw)
    return m.group(1) if m else raw


class _SortItem(QTableWidgetItem):
    """QTableWidgetItem supporting numeric sort keys via Qt.UserRole."""

    def __init__(self, text, sort_val=None):
        super().__init__(str(text))
        if sort_val is not None:
            self.setData(Qt.UserRole, sort_val)

    def __lt__(self, other):
        v1 = self.data(Qt.UserRole)
        v2 = other.data(Qt.UserRole)
        if v1 is not None and v2 is not None:
            try:
                return float(v1) < float(v2)
            except (TypeError, ValueError):
                return str(v1) < str(v2)
        return super().__lt__(other)


class AddMemberDialog(QDialog):
    def __init__(self, parent=None, groups=None):
        super().__init__(parent)
        self.setWindowTitle("新增監控成員")
        self.resize(340, 160)
        layout = QFormLayout(self)
        self.ed_uid = QLineEdit()
        self.ed_uid.setPlaceholderText("例如 6708969")
        self.ed_nick = QLineEdit()
        self.ed_nick.setPlaceholderText("可留空，開播後自動補齊")
        self.cmb_grp = QComboBox()
        self.cmb_grp.setEditable(True)
        self.cmb_grp.addItems(groups or ["akb48ttp", "other"])
        self.chk_auto = QCheckBox("自動錄影")
        self.chk_auto.setChecked(True)
        layout.addRow("房號 UID：", self.ed_uid)
        layout.addRow("暱稱：", self.ed_nick)
        layout.addRow("群組：", self.cmb_grp)
        layout.addRow("", self.chk_auto)
        btns = QHBoxLayout()
        ok = QPushButton("儲存")
        ok.setObjectName("BraunOrangeBtn")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.setObjectName("SecondaryBtn")
        cancel.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(ok)
        layout.addRow(btns)


class MoveGroupDialog(QDialog):
    def __init__(self, count, groups, parent=None):
        super().__init__(parent)
        self.setWindowTitle("移至群組")
        self.resize(320, 120)
        layout = QFormLayout(self)
        layout.addRow(QLabel(f"將已選取的 {count} 位成員移至："))
        self.cmb_grp = QComboBox()
        self.cmb_grp.setEditable(True)
        self.cmb_grp.addItems(groups or ["akb48ttp", "other"])
        self.cmb_grp.setToolTip("可直接選擇現有群組，或輸入新的群組名稱")
        layout.addRow("目標群組：", self.cmb_grp)
        btns = QHBoxLayout()
        ok = QPushButton("確定搬移")
        ok.setObjectName("BraunOrangeBtn")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.setObjectName("SecondaryBtn")
        cancel.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(ok)
        layout.addRow(btns)


class SanitizeWorker(QThread):
    log_sig = Signal(str)
    done_sig = Signal()

    def __init__(self, mode, files, base_dir, trim_kf=True):
        super().__init__()
        self.mode = mode
        self.files = files
        self.base_dir = base_dir
        self.trim_kf = trim_kf

    def run(self):
        for i, p in enumerate(self.files, start=1):
            name = os.path.basename(p)
            if self.mode == "scan":
                self.log_sig.emit(f"[{i}/{len(self.files)}] 掃描：{name}")
                r = inspect_media_packets(p, base_dir=self.base_dir)
                if r.get("ok"):
                    self.log_sig.emit(
                        f"  -> 錯誤={r.get('total_errors')} (壞包={r.get('corrupt_packet_count')}) | "
                        f"AV差={r.get('av_gap_seconds', 0):.2f}s | 首關鍵幀={r.get('first_keyframe_pts')}"
                    )
                else:
                    self.log_sig.emit(f"  -> 失敗：{r.get('error')}")
            else:
                self.log_sig.emit(f"[{i}/{len(self.files)}] 清洗：{name}")
                r = sanitize_media_file(p, base_dir=self.base_dir, trim_leading_non_keyframe=self.trim_kf)
                self.log_sig.emit(f"  -> {r.get('message') if r.get('ok') else r.get('error')}")
        self.done_sig.emit()


class FFmpegWorker(QThread):
    status_sig = Signal(str)
    prog_sig = Signal(int, int)
    done_sig = Signal(dict)

    def __init__(self, action, base_dir, source="btbn", is_idle_fn=None):
        super().__init__()
        self.action = action
        self.base_dir = base_dir
        self.source = source
        self.is_idle_fn = is_idle_fn

    def run(self):
        try:
            if self.action == "check":
                rem = check_remote_ffmpeg_version(source=self.source)
                self.done_sig.emit({"action": "check", "ok": True, "remote": rem})
            elif self.action == "update":
                res = update_ffmpeg(
                    self.base_dir,
                    source=self.source,
                    is_idle_fn=self.is_idle_fn,
                    progress_cb=lambda d, t: self.prog_sig.emit(d, t),
                    status_cb=lambda m: self.status_sig.emit(m),
                )
                self.done_sig.emit({"action": "update", **res})
            elif self.action == "rollback":
                res = rollback_ffmpeg(self.base_dir, is_idle_fn=self.is_idle_fn)
                self.done_sig.emit({"action": "rollback", **res})
        except Exception as exc:
            self.done_sig.emit({"action": self.action, "ok": False, "message": str(exc)})


class MainWindow(QMainWindow):
    sig_rec_started = Signal(str, str, str)
    sig_rec_log = Signal(str, str)
    sig_rec_progress = Signal(str, dict)
    sig_rec_finished = Signal(str, dict)
    sig_poll_done = Signal(dict)

    def __init__(self, base_dir):
        super().__init__()
        self.base_dir = os.path.abspath(base_dir)
        self.config_path = os.path.join(self.base_dir, "config.json")
        self.db = RecorderDatabase(os.path.join(self.base_dir, "data", "recorder.db"))
        self.db.migrate_from_alpha6_json(
            os.path.join(self.base_dir, "members.json"),
            os.path.join(self.base_dir, "data", "recording_history.json"),
        )
        self.api = LangLiveClient()
        self.manager = RecorderManager(
            base_dir=self.base_dir,
            config_getter=self.get_recorder_config,
            api_client=self.api,
            db=self.db,
            on_started=lambda u, n, img: self.sig_rec_started.emit(u, n, img),
            on_log=lambda u, ln: self.sig_rec_log.emit(u, ln),
            on_progress=lambda u, info: self.sig_rec_progress.emit(u, info),
            on_finished=lambda u, res: self.sig_rec_finished.emit(u, res),
        )
        self.poller = LivePoller(self.db, self.api, self.manager, max_workers=8)

        self.mini_windows = {}
        self.progress_map = {}
        self.last_snapshot = []
        self.polling_paused = False
        self._poll_running = False
        self._force_quit = False
        self._countdown = self.get_recorder_config()["poll_interval_seconds"]
        self._bg_worker = None

        self.sig_rec_started.connect(self._on_rec_started)
        self.sig_rec_log.connect(self._on_rec_log)
        self.sig_rec_progress.connect(self._on_rec_progress)
        self.sig_rec_finished.connect(self._on_rec_finished)
        self.sig_poll_done.connect(self._on_poll_done)

        self.setWindowTitle("BRAUN-7 // LangLiveRecorder Alpha7")
        self.setWindowIcon(create_braun_app_icon())
        self.resize(1060, 700)

        ui_cfg = (load_config_file(self.config_path).get("ui") or {})
        self._dark_mode = bool(ui_cfg.get("dark_mode", False))
        self._font_size = int(ui_cfg.get("font_size", 13) or 13)
        self._apply_ui_theme(persist=False)

        self.tray_ctrl = SystemTrayController(self)
        self.tray_ctrl.show_main_requested.connect(self.bring_to_front)
        self.tray_ctrl.toggle_poll_requested.connect(self.toggle_polling)
        self.tray_ctrl.quit_requested.connect(self.quit_application)

        self._build_menubar()
        self._build_ui()
        self.load_settings_to_ui()
        self.refresh_local_ffmpeg_ui()
        self.refresh_history_table()
        self._refresh_group_combo()
        self._render_member_table()

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self._on_second_tick)
        self.tick_timer.start(1000)
        QTimer.singleShot(300, self.trigger_poll)

    def _apply_ui_theme(self, persist=True):
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(dark=self._dark_mode, font_size=self._font_size))
        if persist:
            raw = load_config_file(self.config_path)
            raw["ui"] = {"dark_mode": self._dark_mode, "font_size": self._font_size}
            save_config_file(self.config_path, raw)

    def _build_menubar(self):
        mb = self.menuBar()
        mb.clear()

        m_file = mb.addMenu("檔案(F)")
        act_poll = QAction("立即輪詢", self)
        act_poll.setShortcut(QKeySequence("F5"))
        act_poll.triggered.connect(self.trigger_poll)
        act_open_rec = QAction("開啟錄影資料夾", self)
        act_open_rec.triggered.connect(self._open_recordings_folder)
        act_tray = QAction("縮小至系統托盤", self)
        act_tray.setShortcut(QKeySequence("Esc"))
        act_tray.triggered.connect(self.hide)
        act_quit = QAction("結束程式", self)
        act_quit.triggered.connect(self.quit_application)
        m_file.addAction(act_poll)
        m_file.addAction(act_open_rec)
        m_file.addSeparator()
        m_file.addAction(act_tray)
        m_file.addAction(act_quit)

        m_grp = mb.addMenu("群組(G)")
        act_add = QAction("新增成員...", self)
        act_add.triggered.connect(self._on_add_member)
        act_move = QAction("將選取成員移至群組...", self)
        act_move.setShortcut(QKeySequence("Ctrl+M"))
        act_move.triggered.connect(self._on_move_group)
        m_grp.addAction(act_add)
        m_grp.addAction(act_move)

        m_tools = mb.addMenu("工具(T)")
        act_san = QAction("封包清洗", self)
        act_san.triggered.connect(lambda: self._switch_tab(3))
        self.act_ff_menu = QAction("FFmpeg 管理", self)
        self.act_ff_menu.triggered.connect(lambda: self._switch_tab(4))
        m_tools.addAction(act_san)
        m_tools.addAction(self.act_ff_menu)

        m_opt = mb.addMenu("選項(O)")
        act_cfg = QAction("系統設定...", self)
        act_cfg.setShortcut(QKeySequence("Ctrl+,"))
        act_cfg.triggered.connect(lambda: self._switch_tab(5))
        m_opt.addAction(act_cfg)

        m_view = mb.addMenu("檢視(V)")
        for idx, name in [(0, "監控名單"), (1, "錄影紀錄"), (2, "開播統計")]:
            a = QAction(name, self)
            a.triggered.connect(lambda _=False, i=idx: self._switch_tab(i))
            m_view.addAction(a)
        m_view.addSeparator()

        m_font = m_view.addMenu("字體密度")
        fg = QActionGroup(self)
        fg.setExclusive(True)
        for label, sz in [("緊湊 (12px)", 12), ("標準 (13px)", 13), ("舒適 (14px)", 14)]:
            fa = QAction(label, self, checkable=True)
            fa.setChecked(self._font_size == sz)
            fa.triggered.connect(lambda _=False, s=sz: self._set_font_size(s))
            fg.addAction(fa)
            m_font.addAction(fa)

        self.act_dark_mode = QAction("夜間模式 (Braun Dark)", self, checkable=True)
        self.act_dark_mode.setChecked(self._dark_mode)
        self.act_dark_mode.triggered.connect(self._toggle_dark_mode)
        m_view.addAction(self.act_dark_mode)

    def _set_font_size(self, sz):
        self._font_size = int(sz)
        self._apply_ui_theme(persist=True)

    def _toggle_dark_mode(self, checked):
        self._dark_mode = bool(checked)
        self._apply_ui_theme(persist=True)

    def _open_recordings_folder(self):
        cfg = self.get_recorder_config()
        prim, _ = resolve_output_roots(cfg["output_dir"], cfg["fallback_output_dir"], self.base_dir)
        if os.path.isdir(prim):
            subprocess.Popen(["explorer", os.path.normpath(prim)])

    def get_recorder_config(self):
        return normalize_recorder_config(load_config_file(self.config_path))

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        main_v = QVBoxLayout(root)
        main_v.setContentsMargins(0, 0, 0, 0)
        main_v.setSpacing(0)

        # Header
        header = QFrame()
        header.setObjectName("HeaderBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 8, 14, 8)
        dot = QLabel("●")
        dot.setStyleSheet("color: #EA580C; font-size: 14px;")
        title = QLabel("BRAUN-7 // LANGLIVE MONITOR")
        title.setStyleSheet("font-weight: 700; letter-spacing: 0.5px;")
        self.lbl_poll = QLabel("POLL 06s")
        self.lbl_poll.setStyleSheet("font-family: Consolas; color: #444440;")
        self.lbl_active = QLabel("ACTIVE 00")
        self.lbl_active.setStyleSheet("font-family: Consolas; font-weight: 700; color: #EA580C;")
        self.btn_pause = QPushButton("暫停輪詢")
        self.btn_pause.setObjectName("SecondaryBtn")
        self.btn_pause.clicked.connect(self.toggle_polling)
        btn_tray = QPushButton("縮小托盤")
        btn_tray.setObjectName("SecondaryBtn")
        btn_tray.clicked.connect(self.hide)
        hl.addWidget(dot)
        hl.addWidget(title)
        hl.addStretch()
        hl.addWidget(self.lbl_poll)
        hl.addWidget(self.lbl_active)
        hl.addWidget(self.btn_pause)
        hl.addWidget(btn_tray)
        main_v.addWidget(header)

        # Manual Input Bar
        mbar = QFrame()
        mbar.setObjectName("ManualBar")
        ml = QHBoxLayout(mbar)
        ml.setContentsMargins(14, 8, 14, 8)
        lbl_m = QLabel("MANUAL INPUT")
        lbl_m.setStyleSheet("font-family: Consolas; font-weight: 700; color: #444440;")
        self.ed_quick_uid = QLineEdit()
        self.ed_quick_uid.setPlaceholderText("INPUT ROOM ID OR URL (e.g. 6708969)")
        self.ed_quick_uid.returnPressed.connect(self._on_quick_record)
        btn_rec = QPushButton("● REC")
        btn_rec.clicked.connect(self._on_quick_record)
        ml.addWidget(lbl_m)
        ml.addWidget(self.ed_quick_uid, 1)
        ml.addWidget(btn_rec)
        main_v.addWidget(mbar)

        # Tabs + Group Controls
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(10)

        tab_row = QHBoxLayout()
        self.tab_btns = []
        self.stack = QStackedWidget()
        pages = [
            ("監控名單", self._build_monitor_tab(), True),
            ("紀錄", self._build_history_tab(), True),
            ("統計", self._build_analytics_tab(), True),
            ("封包清洗", self._build_sanitizer_tab(), False),
            ("FFmpeg", self._build_ffmpeg_tab(), False),
            ("設定", self._build_settings_tab(), False),
        ]
        for idx, (label, widget, in_tab_bar) in enumerate(pages):
            self.stack.addWidget(widget)
            if in_tab_bar:
                b = QPushButton(label)
                b.setObjectName("TabBtn")
                b.setProperty("active", idx == 0)
                b.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
                tab_row.addWidget(b)
                self.tab_btns.append(b)
        tab_row.addStretch()
        bl.addLayout(tab_row)
        bl.addWidget(self.stack, 1)
        main_v.addWidget(body, 1)

        # Footer
        footer = QFrame()
        footer.setObjectName("FooterBar")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(14, 5, 14, 5)
        fl.setSpacing(8)
        self.lbl_disk = QLabel("DISK --")
        self.lbl_disk.setStyleSheet("font-family: Consolas;")
        self.bar_disk_prim = QProgressBar()
        self.bar_disk_prim.setObjectName("MiniDiskBar")
        self.bar_disk_prim.setTextVisible(False)
        self.lbl_disk_fb = QLabel("")
        self.lbl_disk_fb.setStyleSheet("font-family: Consolas;")
        self.bar_disk_fb = QProgressBar()
        self.bar_disk_fb.setObjectName("MiniDiskBar")
        self.bar_disk_fb.setTextVisible(False)
        self.bar_disk_fb.setVisible(False)
        self.lbl_guard = QLabel("SQLITE WAL · AV_GAP <= 1.0s")
        self.lbl_guard.setStyleSheet("font-family: Consolas;")
        fl.addWidget(self.lbl_disk)
        fl.addWidget(self.bar_disk_prim)
        fl.addWidget(self.lbl_disk_fb)
        fl.addWidget(self.bar_disk_fb)
        fl.addStretch()
        fl.addWidget(self.lbl_guard)
        main_v.addWidget(footer)

    def _switch_tab(self, idx):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.tab_btns):
            b.setProperty("active", i == idx)
            b.style().unpolish(b)
            b.style().polish(b)
        if idx == 1:
            self.refresh_history_table()
        elif idx == 2:
            self.refresh_analytics()

    def _build_monitor_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        ctrl = QHBoxLayout()
        self.cmb_group = QComboBox()
        self.cmb_group.addItems(["all", "akb48ttp", "other"])
        self.cmb_group.setCurrentText("akb48ttp")
        self.cmb_group.currentTextChanged.connect(lambda _: self._render_member_table())
        self.chk_live_only = QCheckBox("僅顯示開播 / 錄影中")
        self.chk_live_only.stateChanged.connect(lambda _: self._render_member_table())
        btn_poll = QPushButton("立即輪詢")
        btn_poll.setObjectName("SecondaryBtn")
        btn_poll.clicked.connect(self.trigger_poll)
        btn_move = QPushButton("移至群組")
        btn_move.setObjectName("SecondaryBtn")
        btn_move.clicked.connect(self._on_move_group)
        btn_add = QPushButton("+ 新增成員")
        btn_add.setObjectName("SecondaryBtn")
        btn_add.clicked.connect(self._on_add_member)
        ctrl.addWidget(QLabel("群組："))
        ctrl.addWidget(self.cmb_group)
        ctrl.addWidget(self.chk_live_only)
        ctrl.addStretch()
        ctrl.addWidget(btn_poll)
        ctrl.addWidget(btn_move)
        ctrl.addWidget(btn_add)
        v.addLayout(ctrl)

        self.member_table = QTableWidget(0, 6)
        self.member_table.setHorizontalHeaderLabels(["AUTO", "UID", "MEMBER", "STATUS", "TELEMETRY", "SWITCH"])
        self.member_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.member_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.member_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.member_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.member_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.member_table.customContextMenuRequested.connect(self._on_member_context_menu)
        v.addWidget(self.member_table, 1)
        return w

    def _build_history_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.btn_hist_rec = QPushButton("錄影紀錄")
        self.btn_hist_sess = QPushButton("開播紀錄")
        self._hist_sub_btns = [self.btn_hist_rec, self.btn_hist_sess]
        self._hist_sub_mode = "rec"
        self._selected_record_key = ""
        self._card_widgets = {}
        self._record_items = {}
        for idx, b in enumerate(self._hist_sub_btns):
            b.setObjectName("TabBtn")
            b.setProperty("active", idx == 0)
            b.clicked.connect(lambda _=False, i=idx: self._switch_history_subtab(i))
            bar.addWidget(b)

        self.cmb_hist_member = QComboBox()
        self.cmb_hist_member.addItem("全部成員", "ALL")
        self.cmb_hist_member.currentIndexChanged.connect(self._render_records_view)
        bar.addWidget(self.cmb_hist_member)

        self.cmb_hist_status = QComboBox()
        self.cmb_hist_status.addItem("全部狀態", "ALL")
        self.cmb_hist_status.addItem("僅正常", "OK")
        self.cmb_hist_status.addItem("異常／多次切段", "ISSUE")
        self.cmb_hist_status.currentIndexChanged.connect(self._render_records_view)
        bar.addWidget(self.cmb_hist_status)

        bar.addStretch(1)
        self.inp_hist_search = QLineEdit()
        self.inp_hist_search.setPlaceholderText("搜尋標題 / 暱稱 / UID...")
        self.inp_hist_search.setMaximumWidth(210)
        self.inp_hist_search.textChanged.connect(self._render_records_view)
        bar.addWidget(self.inp_hist_search)

        self.cmb_hist_limit = QComboBox()
        self.cmb_hist_limit.addItem("最新 50 筆", 50)
        self.cmb_hist_limit.addItem("最新 200 筆", 200)
        self.cmb_hist_limit.addItem("最新 500 筆", 500)
        self.cmb_hist_limit.addItem("全部紀錄", 100000)
        self.cmb_hist_limit.currentIndexChanged.connect(self.refresh_history_table)
        bar.addWidget(self.cmb_hist_limit)
        v.addLayout(bar)

        splitter = QSplitter(Qt.Horizontal)
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setFrameShape(QFrame.NoFrame)
        cards_host = QWidget()
        self.cards_layout = QVBoxLayout(cards_host)
        self.cards_layout.setContentsMargins(0, 0, 6, 0)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)
        self.cards_scroll.setWidget(cards_host)
        splitter.addWidget(self.cards_scroll)

        self.detail_panel = SessionDetailPanel(base_dir=self.base_dir)
        self.detail_panel.open_folder_requested.connect(self._open_file_folder)
        self.detail_panel.send_to_sanitizer_requested.connect(self._send_file_to_sanitizer)
        splitter.addWidget(self.detail_panel)
        splitter.setStretchFactor(0, 11)
        splitter.setStretchFactor(1, 10)
        v.addWidget(splitter, 1)
        return w

    def _switch_history_subtab(self, idx):
        self._hist_sub_mode = "sess" if idx == 1 else "rec"
        for i, b in enumerate(self._hist_sub_btns):
            b.setProperty("active", i == idx)
            b.style().unpolish(b)
            b.style().polish(b)
        self._selected_record_key = ""
        self.refresh_history_table()

    def _build_analytics_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        top = QHBoxLayout()
        self.cmb_stats_days = QComboBox()
        self.cmb_stats_days.addItems(["最近 7 天", "最近 30 天", "最近 90 天", "全部歷史"])
        self.cmb_stats_days.setCurrentIndex(1)
        self.cmb_stats_days.currentIndexChanged.connect(self.refresh_analytics)
        btn_ref = QPushButton("重新計算")
        btn_ref.setObjectName("SecondaryBtn")
        btn_ref.clicked.connect(self.refresh_analytics)
        top.addWidget(QLabel("統計區間："))
        top.addWidget(self.cmb_stats_days)
        top.addStretch()
        top.addWidget(btn_ref)
        v.addLayout(top)

        kpi_row = QHBoxLayout()
        self.st_sessions = self._make_kpi_tile("TOTAL SESSIONS", "--")
        self.st_hours = self._make_kpi_tile("TOTAL HOURS", "--")
        self.st_rate = self._make_kpi_tile("SUCCESS RATE", "--")
        self.st_restarts = self._make_kpi_tile("AVG RESTARTS", "--")
        self.st_gap = self._make_kpi_tile("AVG AV_GAP", "--")
        for box, _lbl in (self.st_sessions, self.st_hours, self.st_rate, self.st_restarts, self.st_gap):
            kpi_row.addWidget(box)
        v.addLayout(kpi_row)

        # 24h Start-Hour Bar Chart (Braun style)
        hr_box = QGroupBox("24 小時開播時段分佈（起始小時）")
        hr_layout = QHBoxLayout(hr_box)
        hr_layout.setSpacing(4)
        self.hour_bars = []
        for h in range(24):
            col = QVBoxLayout()
            col.setSpacing(2)
            cnt_lbl = QLabel("0")
            cnt_lbl.setAlignment(Qt.AlignCenter)
            cnt_lbl.setStyleSheet("font-family: Consolas; font-size: 10px; color: #57534E;")
            bar_wrap = QFrame()
            bar_wrap.setFixedHeight(56)
            bar_wrap.setStyleSheet("background-color: #D8D8D1; border-radius: 2px;")
            bw_l = QVBoxLayout(bar_wrap)
            bw_l.setContentsMargins(0, 0, 0, 0)
            bw_l.addStretch()
            fill = QFrame()
            fill.setFixedHeight(2)
            fill.setStyleSheet("background-color: #EA580C; border-radius: 2px;")
            bw_l.addWidget(fill)
            h_lbl = QLabel(f"{h:02d}")
            h_lbl.setAlignment(Qt.AlignCenter)
            h_lbl.setStyleSheet("font-family: Consolas; font-size: 10px; color: #444440;")
            col.addWidget(cnt_lbl)
            col.addWidget(bar_wrap)
            col.addWidget(h_lbl)
            hr_layout.addLayout(col)
            self.hour_bars.append((cnt_lbl, bar_wrap, fill))
        v.addWidget(hr_box)

        self.analytics_table = QTableWidget(0, 7)
        self.analytics_table.setHorizontalHeaderLabels(["成員", "UID", "場次", "累積時數", "平均單場(分)", "平均重啟", "最後開播"])
        self.analytics_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.analytics_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.analytics_table.setSortingEnabled(True)
        v.addWidget(self.analytics_table, 1)
        return w

    def _make_kpi_tile(self, title, val):
        box = QFrame()
        box.setObjectName("TelemetryTile")
        vl = QVBoxLayout(box)
        vl.setContentsMargins(10, 6, 10, 6)
        t = QLabel(title)
        t.setStyleSheet("color: #78716C; font-family: Consolas; font-size: 10px; font-weight: 700;")
        v = QLabel(val)
        v.setStyleSheet("font-family: Consolas; font-size: 16px; font-weight: 700; color: #1C1C1A;")
        vl.addWidget(t)
        vl.addWidget(v)
        return box, v

    def refresh_analytics(self):
        days_map = {0: 7, 1: 30, 2: 90, 3: 0}
        days = days_map.get(self.cmb_stats_days.currentIndex(), 30)
        data = self.db.get_analytics(days=days)
        s = data["summary"]

        def _trend(cur, prev):
            if prev is None or prev <= 0:
                return ""
            pct = round((cur - prev) * 100.0 / prev)
            if pct > 0:
                return f" ▲+{pct}%"
            if pct < 0:
                return f" ▼{pct}%"
            return " ─0%"

        self.st_sessions[1].setText(f"{s['total_sessions']}{_trend(s['total_sessions'], s.get('prev_sessions'))}")
        self.st_hours[1].setText(f"{s['total_hours']}h{_trend(s['total_hours'], s.get('prev_hours'))}")
        self.st_rate[1].setText(f"{s['success_rate']}%")
        self.st_restarts[1].setText(str(s["avg_restarts"]))
        self.st_gap[1].setText(f"{s['avg_av_gap']}s" if s["avg_av_gap"] is not None else "--")

        counts = data["hour_counts"]
        peak = max(counts) if counts else 0
        for h, (cnt_lbl, bar_wrap, fill) in enumerate(self.hour_bars):
            c = counts[h]
            cnt_lbl.setText(str(c) if c > 0 else "")
            bar_wrap.setToolTip(f"{h:02d}:00 - {h:02d}:59：共 {c} 場開播")
            px = int((c / peak) * 52) if peak > 0 and c > 0 else 2
            fill.setFixedHeight(max(2, px))

        members = data["members"]
        was_sorting = self.analytics_table.isSortingEnabled()
        self.analytics_table.setSortingEnabled(False)
        self.analytics_table.setRowCount(len(members))
        mono = QFont("Consolas")
        for i, m in enumerate(members):
            self.analytics_table.setItem(i, 0, _SortItem(m["nickname"], m["nickname"]))
            it_uid = _SortItem(m["uid"], m["uid"])
            it_uid.setFont(mono)
            self.analytics_table.setItem(i, 1, it_uid)
            it_sess = _SortItem(m["sessions"], m["sessions"])
            it_sess.setFont(mono)
            self.analytics_table.setItem(i, 2, it_sess)
            it_hrs = _SortItem(f"{m['total_hours']} h", m["total_hours"])
            it_hrs.setFont(mono)
            self.analytics_table.setItem(i, 3, it_hrs)
            it_avg = _SortItem(f"{m['avg_minutes']} m", m["avg_minutes"])
            it_avg.setFont(mono)
            self.analytics_table.setItem(i, 4, it_avg)
            it_rst = _SortItem(m["avg_restarts"], m["avg_restarts"])
            it_rst.setFont(mono)
            self.analytics_table.setItem(i, 5, it_rst)
            it_end = _SortItem(str(m["last_ended_at"])[:16].replace("T", " "), str(m["last_ended_at"]))
            it_end.setFont(mono)
            self.analytics_table.setItem(i, 6, it_end)
        self.analytics_table.setSortingEnabled(was_sorting)

    def _build_sanitizer_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        btn_pick = QPushButton("選擇 .ts / .mkv...")
        btn_pick.setObjectName("SecondaryBtn")
        btn_pick.clicked.connect(self._pick_sanitize_files)
        btn_clr = QPushButton("清空")
        btn_clr.setObjectName("SecondaryBtn")
        btn_clr.clicked.connect(lambda: self.san_list.clear())
        self.chk_trim_kf = QCheckBox("修剪開頭非關鍵幀")
        self.chk_trim_kf.setChecked(True)
        self.btn_scan = QPushButton("掃描封包")
        self.btn_scan.setObjectName("SecondaryBtn")
        self.btn_scan.clicked.connect(lambda: self._run_sanitize("scan"))
        self.btn_clean = QPushButton("無損清洗")
        self.btn_clean.setObjectName("BraunOrangeBtn")
        self.btn_clean.clicked.connect(lambda: self._run_sanitize("clean"))
        row.addWidget(btn_pick)
        row.addWidget(btn_clr)
        row.addWidget(self.chk_trim_kf)
        row.addStretch()
        row.addWidget(self.btn_scan)
        row.addWidget(self.btn_clean)
        v.addLayout(row)
        self.san_list = QListWidget()
        self.san_list.setMaximumHeight(130)
        v.addWidget(self.san_list)
        self.san_log = QTextEdit()
        self.san_log.setObjectName("LogWell")
        self.san_log.setReadOnly(True)
        v.addWidget(self.san_log, 1)
        return w

    def _build_ffmpeg_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.lbl_ff_local = QLabel("--")
        self.lbl_ff_remote = QLabel("尚未檢查")
        self.lbl_ff_backup = QLabel("--")
        self.cmb_ff_src = QComboBox()
        self.cmb_ff_src.addItems(["btbn (GitHub GPL Zip)", "gyan (gyan.dev Essentials)"])
        form.addRow("本機版本：", self.lbl_ff_local)
        form.addRow("遠端版本：", self.lbl_ff_remote)
        form.addRow("上一版備份：", self.lbl_ff_backup)
        form.addRow("來源：", self.cmb_ff_src)
        v.addLayout(form)

        row = QHBoxLayout()
        self.btn_ff_chk = QPushButton("檢查更新")
        self.btn_ff_chk.setObjectName("SecondaryBtn")
        self.btn_ff_chk.clicked.connect(lambda: self._run_ff("check"))
        self.btn_ff_upd = QPushButton("安全更新（無錄影時）")
        self.btn_ff_upd.setObjectName("BraunOrangeBtn")
        self.btn_ff_upd.clicked.connect(lambda: self._run_ff("update"))
        self.btn_ff_rb = QPushButton("回滾上一版")
        self.btn_ff_rb.clicked.connect(lambda: self._run_ff("rollback"))
        row.addWidget(self.btn_ff_chk)
        row.addWidget(self.btn_ff_upd)
        row.addWidget(self.btn_ff_rb)
        row.addStretch()
        v.addLayout(row)
        self.ff_prog = QProgressBar()
        v.addWidget(self.ff_prog)
        self.ff_log = QTextEdit()
        self.ff_log.setObjectName("LogWell")
        self.ff_log.setReadOnly(True)
        v.addWidget(self.ff_log, 1)
        return w

    def _build_settings_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        box = QWidget()
        v = QVBoxLayout(box)

        g1 = QGroupBox("L1：輪詢與儲存")
        f1 = QFormLayout(g1)
        self.sp_poll = QSpinBox()
        self.sp_poll.setRange(3, 300)
        self.ed_out_dir = QLineEdit()
        self.ed_fb_dir = QLineEdit()
        self.sp_disk_min = QSpinBox()
        self.sp_disk_min.setRange(256, 102400)
        f1.addRow("輪詢間隔 (秒)：", self.sp_poll)
        f1.addRow("主輸出目錄：", self.ed_out_dir)
        f1.addRow("備援輸出目錄：", self.ed_fb_dir)
        f1.addRow("最小保留空間 (MB)：", self.sp_disk_min)
        v.addWidget(g1)

        g2 = QGroupBox("L2：強制分段與 A/V 保護")
        f2 = QFormLayout(g2)
        self.sp_stall = QSpinBox()
        self.sp_stall.setRange(5, 300)
        self.sp_av_gap = QDoubleSpinBox()
        self.sp_av_gap.setRange(0.5, 600.0)
        self.sp_av_gap.setSingleStep(0.5)
        self.sp_av_gap.setDecimals(1)
        self.sp_av_consec = QSpinBox()
        self.sp_av_consec.setRange(1, 10)
        self.sp_video_only = QSpinBox()
        self.sp_video_only.setRange(1, 10)
        self.chk_reconn = QCheckBox("啟用 ffmpeg_reconnect（不建議，可能導致整檔不同步）")
        f2.addRow("卡頓秒數：", self.sp_stall)
        f2.addRow("A/V 最大時長差 (秒)：", self.sp_av_gap)
        f2.addRow("連續超標次數：", self.sp_av_consec)
        f2.addRow("連續有畫無聲次數：", self.sp_video_only)
        f2.addRow(self.chk_reconn)
        v.addWidget(g2)

        btn_save = QPushButton("儲存設定")
        btn_save.setObjectName("BraunOrangeBtn")
        btn_save.clicked.connect(self.save_settings_from_ui)
        v.addWidget(btn_save)
        v.addStretch()
        scroll.setWidget(box)
        return scroll

    # ---- Logic & Slots ----
    def _on_second_tick(self):
        cfg = self.get_recorder_config()
        prim, fb = resolve_output_roots(cfg["output_dir"], cfg["fallback_output_dir"], self.base_dir)
        self.lbl_disk.setText(f"DISK {prim} ({_fmt_gb(disk_free_bytes(prim))} FREE)")
        try:
            u_prim = shutil.disk_usage(prim if os.path.exists(prim) else self.base_dir)
            self.bar_disk_prim.setValue(int((u_prim.used * 100) / max(1, u_prim.total)))
        except Exception:
            self.bar_disk_prim.setValue(0)
        if fb:
            self.lbl_disk_fb.setText(f"· FB {fb} ({_fmt_gb(disk_free_bytes(fb))})")
            self.bar_disk_fb.setVisible(True)
            try:
                u_fb = shutil.disk_usage(fb if os.path.exists(fb) else prim)
                self.bar_disk_fb.setValue(int((u_fb.used * 100) / max(1, u_fb.total)))
            except Exception:
                self.bar_disk_fb.setValue(0)
        else:
            self.lbl_disk_fb.setText("")
            self.bar_disk_fb.setVisible(False)
        self.lbl_active.setText(f"ACTIVE {self.manager.active_count():02d}")
        if self.polling_paused:
            self.lbl_poll.setText("POLL PAUSED")
            return
        self._countdown -= 1
        if self._countdown <= 0:
            self._countdown = cfg["poll_interval_seconds"]
            self.trigger_poll()
        self.lbl_poll.setText(f"POLL {self._countdown:02d}s")

    def toggle_polling(self):
        self.polling_paused = not self.polling_paused
        self.btn_pause.setText("恢復輪詢" if self.polling_paused else "暫停輪詢")
        self.tray_ctrl.set_polling_paused(self.polling_paused)

    def trigger_poll(self):
        if self._poll_running:
            return
        self._poll_running = True

        def _work():
            try:
                res = self.poller.poll_once(group_name="all")
            except Exception:
                res = {"elapsed": 0, "members": self.last_snapshot, "newly_live": []}
            self.sig_poll_done.emit(res)

        threading.Thread(target=_work, daemon=True).start()

    def _on_poll_done(self, res):
        self._poll_running = False
        self.last_snapshot = res.get("members") or []
        for item in res.get("newly_live") or []:
            self.tray_ctrl.notify("開播自動錄影", f"{item['nickname']} ({item['uid']}) 已開始錄影")
        self._render_member_table()
        if self.stack.currentIndex() == 1 and self._hist_sub_mode == "sess":
            self.refresh_history_table()

    def _render_member_table(self):
        grp = self.cmb_group.currentText()
        live_only = self.chk_live_only.isChecked()
        rows = self.last_snapshot or [
            {
                "uid": m["uid"],
                "nickname": m["nickname"] or m["uid"],
                "group_name": m["group_name"],
                "auto_record": bool(m["auto_record"]),
                "is_live": False,
                "is_recording": self.manager.is_recording(m["uid"]),
                "liveimg_url": m.get("liveimg_url", ""),
            }
            for m in self.db.list_members("all")
        ]
        filtered = []
        for m in rows:
            if grp != "all" and m.get("group_name") != grp:
                continue
            is_rec = self.manager.is_recording(m["uid"])
            if live_only and not (m.get("is_live") or is_rec):
                continue
            filtered.append((m, is_rec))

        # #16 Sort recording -> live -> offline
        filtered.sort(key=lambda pair: (0 if pair[1] else (1 if pair[0].get("is_live") else 2), str(pair[0]["uid"])))

        self.member_table.setRowCount(len(filtered))
        mono_font = QFont("Consolas")
        bold_font = QFont()
        bold_font.setBold(True)
        for r, (m, is_rec) in enumerate(filtered):
            uid = m["uid"]
            chk = QCheckBox()
            chk.setChecked(bool(m.get("auto_record")))
            chk.stateChanged.connect(lambda st, u=uid: self.db.set_member_auto_record(u, st == Qt.Checked.value))
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setAlignment(Qt.AlignCenter)
            wl.addWidget(chk)
            self.member_table.setCellWidget(r, 0, wrap)

            it_uid = QTableWidgetItem(uid)
            it_uid.setFont(mono_font)
            it_uid.setTextAlignment(Qt.AlignCenter)
            self.member_table.setItem(r, 1, it_uid)

            it_nick = QTableWidgetItem(m.get("nickname") or uid)
            if is_rec:
                it_nick.setFont(bold_font)
            self.member_table.setItem(r, 2, it_nick)

            st_txt = "● 錄影中" if is_rec else ("● 直播中" if m.get("is_live") else "離線")
            it_st = QTableWidgetItem(st_txt)
            it_st.setTextAlignment(Qt.AlignCenter)
            if is_rec:
                it_st.setForeground(QColor("#EA580C"))
                it_st.setFont(bold_font)
            elif m.get("is_live"):
                it_st.setForeground(QColor("#15803D"))
                it_st.setFont(bold_font)
            else:
                it_st.setForeground(QColor("#78716C"))
            self.member_table.setItem(r, 3, it_st)

            p = self.progress_map.get(uid) or {}
            tel = (
                f"{p.get('elapsed_seconds', 0)}s · {(p.get('size_bytes', 0) / (1024*1024)):.1f}M · {p.get('drive_label', '')}"
                if is_rec
                else "-"
            )
            it_tel = QTableWidgetItem(tel)
            it_tel.setFont(mono_font)
            it_tel.setTextAlignment(Qt.AlignCenter)
            self.member_table.setItem(r, 4, it_tel)

            act = QWidget()
            al = QHBoxLayout(act)
            al.setContentsMargins(4, 2, 4, 2)
            al.setSpacing(4)
            if is_rec:
                b_win = QPushButton("小窗")
                b_win.setObjectName("SecondaryBtn")
                b_win.setFixedHeight(22)
                b_win.clicked.connect(lambda _=False, u=uid: self._show_mini_window(u))
                b_off = QPushButton("OFF")
                b_off.setFixedHeight(22)
                b_off.clicked.connect(lambda _=False, u=uid: self.manager.stop_recording(u))
                al.addWidget(b_win)
                al.addWidget(b_off)
            else:
                b_rec = QPushButton("錄影")
                b_rec.setObjectName("BraunOrangeBtn")
                b_rec.setFixedHeight(22)
                b_rec.clicked.connect(lambda _=False, u=uid: self.manager.start_recording(u))
                b_del = QPushButton("刪")
                b_del.setObjectName("SecondaryBtn")
                b_del.setFixedHeight(22)
                b_del.clicked.connect(lambda _=False, u=uid: self._delete_member(u))
                al.addWidget(b_rec)
                al.addWidget(b_del)
            self.member_table.setCellWidget(r, 5, act)

    def _available_groups(self):
        groups = ["akb48ttp", "other"]
        for g in self.db.list_groups():
            if g and g not in groups:
                groups.append(g)
        return groups

    def _refresh_group_combo(self):
        cur = self.cmb_group.currentText() or "akb48ttp"
        items = ["all"] + self._available_groups()
        self.cmb_group.blockSignals(True)
        self.cmb_group.clear()
        self.cmb_group.addItems(items)
        self.cmb_group.setCurrentText(cur if cur in items else "akb48ttp")
        self.cmb_group.blockSignals(False)

    def _selected_member_uids(self):
        rows = sorted({idx.row() for idx in self.member_table.selectedIndexes()})
        uids = []
        for r in rows:
            it = self.member_table.item(r, 1)
            if it and it.text():
                uids.append(it.text())
        return uids

    def _on_move_group(self):
        uids = self._selected_member_uids()
        if not uids:
            QMessageBox.information(self, "提示", "請先在監控名單點選要搬移的成員（可按住 Ctrl 多選）。")
            return
        dlg = MoveGroupDialog(len(uids), self._available_groups(), self)
        if dlg.exec() == QDialog.Accepted:
            target = dlg.cmb_grp.currentText().strip() or "akb48ttp"
            self.db.update_members_group(uids, target)
            self.last_snapshot = []
            self._refresh_group_combo()
            self._render_member_table()
        if self.tabs.currentIndex() == 1 and self.history_stack.currentIndex() == 1:
            self.refresh_sessions_table()

    def _on_member_context_menu(self, pos):
        row = self.member_table.rowAt(pos.y())
        if row < 0:
            return
        it_uid = self.member_table.item(row, 1)
        if not it_uid:
            return
        uid = it_uid.text()
        if uid not in self._selected_member_uids():
            self.member_table.selectRow(row)
        is_rec = self.manager.is_recording(uid)
        menu = QMenu(self)
        if is_rec:
            act_win = menu.addAction("開啟錄影小視窗")
            act_win.triggered.connect(lambda: self._show_mini_window(uid))
            act_stop = menu.addAction("停止錄影")
            act_stop.triggered.connect(lambda: self.manager.stop_recording(uid))
        else:
            act_rec = menu.addAction("▶ 立即開始錄影")
            act_rec.triggered.connect(lambda: self.manager.start_recording(uid))
        menu.addSeparator()
        act_move = menu.addAction("⇄ 移至群組...")
        act_move.triggered.connect(self._on_move_group)
        act_copy = menu.addAction("📋 複製 UID")
        act_copy.triggered.connect(lambda: QApplication.clipboard().setText(uid))
        act_del = menu.addAction("✕ 移除成員")
        act_del.triggered.connect(lambda: self._delete_member(uid))
        menu.exec(self.member_table.viewport().mapToGlobal(pos))

    def _on_quick_record(self):
        uid = _parse_uid_input(self.ed_quick_uid.text())
        if not uid:
            return
        self.ed_quick_uid.clear()
        self.manager.start_recording(uid)

    def _on_add_member(self):
        dlg = AddMemberDialog(self, groups=self._available_groups())
        if dlg.exec() == QDialog.Accepted:
            uid = _parse_uid_input(dlg.ed_uid.text())
            if not uid:
                return
            self.db.upsert_member(
                uid,
                nickname=dlg.ed_nick.text().strip(),
                group_name=dlg.cmb_grp.currentText().strip() or "akb48ttp",
                auto_record=dlg.chk_auto.isChecked(),
            )
            self.last_snapshot = []
            self._refresh_group_combo()
            self._render_member_table()
        if self.tabs.currentIndex() == 1 and self.history_stack.currentIndex() == 1:
            self.refresh_sessions_table()

    def _delete_member(self, uid):
        if QMessageBox.question(self, "確認", f"要從名單移除 {uid} 嗎？") == QMessageBox.Yes:
            self.db.delete_member(uid)
            self.last_snapshot = [m for m in self.last_snapshot if m["uid"] != uid]
            self._render_member_table()
        if self.tabs.currentIndex() == 1 and self.history_stack.currentIndex() == 1:
            self.refresh_sessions_table()

    # ---- MiniWindow Management ----
    def _ensure_mini_window(self, uid, nickname="", liveimg_url=""):
        win = self.mini_windows.get(uid)
        if win is None:
            win = RecorderMiniWindow(uid, nickname=nickname, liveimg_url=liveimg_url, base_dir=self.base_dir)
            win.stop_requested.connect(self.manager.stop_recording)
            idx = len([w for w in self.mini_windows.values() if w.isVisible()])
            base_pt = self.pos() + QPoint(40 + idx * 34, 40 + idx * 34)
            win.move(base_pt)
            self.mini_windows[uid] = win
        return win

    def _show_mini_window(self, uid):
        win = self._ensure_mini_window(uid)
        win.show()
        win.raise_()
        win.activateWindow()

    def _on_rec_started(self, uid, nickname, liveimg_url):
        win = self._ensure_mini_window(uid, nickname, liveimg_url)
        win.mark_active()
        win.show()
        self._render_member_table()
        if self.stack.currentIndex() == 1 and self._hist_sub_mode == "sess":
            self.refresh_history_table()

    def _on_rec_log(self, uid, line):
        win = self.mini_windows.get(uid)
        if win:
            win.append_log(line)

    def _on_rec_progress(self, uid, info):
        self.progress_map[uid] = info
        win = self.mini_windows.get(uid)
        if win:
            win.update_progress(info)

    def _on_rec_finished(self, uid, res):
        self.progress_map.pop(uid, None)
        win = self.mini_windows.get(uid)
        if win:
            win.mark_finished(res)
        self.refresh_history_table()
        self._render_member_table()
        if self.stack.currentIndex() == 1 and self._hist_sub_mode == "sess":
            self.refresh_history_table()

    def _history_limit(self):
        if hasattr(self, "cmb_hist_limit"):
            return int(self.cmb_hist_limit.currentData() or 50)
        return 50

    def refresh_history_table(self):
        limit = self._history_limit()
        self._cached_recordings = self.db.list_history(limit=limit)
        self._cached_sessions = self.db.list_live_sessions(limit=limit)
        self._sync_member_filter_options()
        self._render_records_view()

    def refresh_sessions_table(self):
        self.refresh_history_table()

    def _sync_member_filter_options(self):
        prev = self.cmb_hist_member.currentData() or "ALL"
        source = getattr(self, "_cached_sessions", []) if self._hist_sub_mode == "sess" else getattr(self, "_cached_recordings", [])
        nicks = sorted({str(r.get("nickname") or r.get("uid") or "") for r in source if (r.get("nickname") or r.get("uid"))})
        self.cmb_hist_member.blockSignals(True)
        self.cmb_hist_member.clear()
        self.cmb_hist_member.addItem(f"全部成員 ({len(nicks)})", "ALL")
        for n in nicks:
            self.cmb_hist_member.addItem(n, n)
        idx = self.cmb_hist_member.findData(prev)
        self.cmb_hist_member.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_hist_member.blockSignals(False)

    def _render_records_view(self):
        while self.cards_layout.count() > 1:
            it = self.cards_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._card_widgets = {}
        self._record_items = {}

        mf = self.cmb_hist_member.currentData() or "ALL"
        sf = self.cmb_hist_status.currentData() or "ALL"
        q = self.inp_hist_search.text().strip().lower()

        if self._hist_sub_mode == "sess":
            rows = getattr(self, "_cached_sessions", [])
            for r in rows:
                nick = str(r.get("nickname") or r.get("uid") or "")
                uid = str(r.get("uid") or "")
                title = str(r.get("title") or "")
                if mf != "ALL" and nick != mf:
                    continue
                is_live = bool(r.get("is_active"))
                has_peak = int(r.get("peak_hotvalue") or 0) > 0
                if sf == "OK" and is_live:
                    continue
                if sf == "ISSUE" and not is_live:
                    continue
                if q and not (q in nick.lower() or q in uid.lower() or q in title.lower()):
                    continue

                sid = str(r.get("session_id") or "")
                st_s = str(r.get("started_at") or "").replace("T", " ")[:16] or "-"
                en_s = str(r.get("ended_at") or "").replace("T", " ")[:16] or ("直播中" if is_live else "-")
                dur_s = format_duration_hm(r.get("started_at", ""), r.get("ended_at", ""))
                badges = [(dur_s, "live" if is_live else "neutral")]
                if has_peak:
                    badges.append(("有人氣曲線", "info"))
                sub = f"開播 {st_s} ~ {en_s[-5:] if len(en_s) >= 16 else en_s}"
                key = f"sess:{sid}"
                self._record_items[key] = ("sess", r)
                card = RecordCardWidget(key, nick, title or "-", sub, badges, uid=uid, base_dir=self.base_dir)
                card.clicked.connect(self._on_record_card_clicked)
                self._card_widgets[key] = card
                self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
        else:
            rows = getattr(self, "_cached_recordings", [])
            for r in rows:
                nick = str(r.get("nickname") or r.get("uid") or "")
                uid = str(r.get("uid") or "")
                title = str(r.get("title") or os.path.basename(r.get("output_file") or "") or "-")
                ok = is_success_record(r)
                restarts = int(r.get("restart_count") or 0)
                is_issue = (not ok) or restarts > 2 or bool(r.get("error_summary"))
                if mf != "ALL" and nick != mf:
                    continue
                if sf == "OK" and is_issue:
                    continue
                if sf == "ISSUE" and not is_issue:
                    continue
                if q and not (q in nick.lower() or q in uid.lower() or q in title.lower()):
                    continue

                gap = r.get("av_gap_seconds")
                gap_str = f"AV {gap:.2f}s" if gap is not None else "AV -"
                drv = output_drive(r.get("output_file") or "")
                badges = [
                    ("正常完成" if ok else "異常", "ok" if ok else "warn"),
                    (gap_str, "neutral"),
                ]
                if restarts > 2:
                    badges.append((f"切段 {restarts}x", "warn"))
                if drv and drv != "-":
                    badges.append((drv, "neutral"))
                ended_s = str(r.get("ended_at") or "").replace("T", " ")[:16] or "-"
                sub = f"結束 {ended_s} ｜ {r.get('reason') or '-'}"
                key = f"rec:{r.get('id')}"
                self._record_items[key] = ("rec", r)
                card = RecordCardWidget(key, nick, title, sub, badges, uid=uid, base_dir=self.base_dir)
                card.clicked.connect(self._on_record_card_clicked)
                self._card_widgets[key] = card
                self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)

        if self._selected_record_key in self._card_widgets:
            self._on_record_card_clicked(self._selected_record_key)
        elif self._card_widgets:
            first_key = next(iter(self._card_widgets))
            self._on_record_card_clicked(first_key)
        else:
            self._selected_record_key = ""
            self.detail_panel.clear()

    def _on_record_card_clicked(self, key):
        self._selected_record_key = key
        for k, card in self._card_widgets.items():
            card.set_selected(k == key)
        entry = self._record_items.get(key)
        if not entry:
            self.detail_panel.clear()
            return
        kind, row = entry
        if kind == "sess":
            detail = self.db.get_live_session_detail(row.get("session_id") or "")
            self.detail_panel.show_session_detail(detail)
        else:
            sid = row.get("session_id") or ""
            detail = self.db.get_live_session_detail(sid) if sid else None
            self.detail_panel.show_recording_detail(row, detail)

    def _open_file_folder(self, path):
        if path and os.path.isfile(path):
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                os.startfile(os.path.dirname(path))

    def _send_file_to_sanitizer(self, path):
        if path and os.path.isfile(path):
            self.san_list.addItem(path)
            self._switch_tab(3)
        else:
            QMessageBox.information(self, "提示", "找不到該場次的本地錄影檔案（可能已移動或刪除）。")

    # ---- Tools & Settings ----
    def _pick_sanitize_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "選擇檔案", self.base_dir, "Media (*.ts *.mkv *.mp4)")
        for f in files:
            self.san_list.addItem(f)

    def _run_sanitize(self, mode):
        files = [self.san_list.item(i).text() for i in range(self.san_list.count())]
        if not files:
            return
        self.btn_scan.setEnabled(False)
        self.btn_clean.setEnabled(False)
        self._bg_worker = SanitizeWorker(mode, files, self.base_dir, self.chk_trim_kf.isChecked())
        self._bg_worker.log_sig.connect(self.san_log.append)
        self._bg_worker.done_sig.connect(lambda: (self.btn_scan.setEnabled(True), self.btn_clean.setEnabled(True)))
        self._bg_worker.start()

    def refresh_local_ffmpeg_ui(self):
        info = get_local_ffmpeg_info(self.base_dir)
        ok = bool(info.get("ok") or info.get("version"))
        if ok:
            self.lbl_ff_local.setText(f"● 就緒 · {info.get('version')} ({info.get('build_date') or ''})")
            self.lbl_ff_local.setStyleSheet("color: #15803D; font-weight: 700;")
            if hasattr(self, "act_ff_menu"):
                self.act_ff_menu.setText("FFmpeg 管理 (● 就緒)")
        else:
            self.lbl_ff_local.setText(f"● 未就緒 · {info.get('error') or '找不到 ffmpeg'}")
            self.lbl_ff_local.setStyleSheet("color: #EA580C; font-weight: 700;")
            if hasattr(self, "act_ff_menu"):
                self.act_ff_menu.setText("FFmpeg 管理 (● 未就緒)")
        b = get_backup_info(self.base_dir)
        self.lbl_ff_backup.setText(b["meta"].get("version") if b["has_backup"] else "無備份")

    def _run_ff(self, action):
        src = "gyan" if self.cmb_ff_src.currentIndex() == 1 else "btbn"
        self._bg_worker = FFmpegWorker(action, self.base_dir, source=src, is_idle_fn=self.manager.is_idle)
        self._bg_worker.status_sig.connect(self.ff_log.append)
        self._bg_worker.prog_sig.connect(lambda d, t: self.ff_prog.setValue(int(d * 100 / t)) if t > 0 else None)
        self._bg_worker.done_sig.connect(self._on_ff_done)
        self._bg_worker.start()

    def _on_ff_done(self, res):
        if res.get("action") == "check" and res.get("ok"):
            self.lbl_ff_remote.setText(res["remote"].get("version", ""))
        else:
            self.ff_log.append(res.get("message") or str(res))
        self.refresh_local_ffmpeg_ui()

    def load_settings_to_ui(self):
        c = self.get_recorder_config()
        self.sp_poll.setValue(c["poll_interval_seconds"])
        self.ed_out_dir.setText(c["output_dir"])
        self.ed_fb_dir.setText(c["fallback_output_dir"])
        self.sp_disk_min.setValue(c["disk_min_free_mb"])
        self.sp_stall.setValue(c["stall_seconds"])
        self.sp_av_gap.setValue(float(c["max_av_duration_gap_seconds"]))
        self.sp_av_consec.setValue(c["av_gap_consecutive_count"])
        self.sp_video_only.setValue(c["video_only_probe_fail_count"])
        self.chk_reconn.setChecked(c["ffmpeg_reconnect"])

    def save_settings_from_ui(self):
        if QMessageBox.question(self, "確認", "確定要儲存設定嗎？") != QMessageBox.Yes:
            return
        raw = load_config_file(self.config_path)
        rec = raw.get("recorder") if isinstance(raw.get("recorder"), dict) else dict(DEFAULT_RECORDER_CONFIG)
        rec["poll_interval_seconds"] = self.sp_poll.value()
        rec["output_dir"] = self.ed_out_dir.text().strip() or "recordings"
        rec["fallback_output_dir"] = self.ed_fb_dir.text().strip()
        rec["disk_min_free_mb"] = self.sp_disk_min.value()
        rec["stall_seconds"] = self.sp_stall.value()
        rec["max_av_duration_gap_seconds"] = round(self.sp_av_gap.value(), 2)
        rec["av_gap_consecutive_count"] = self.sp_av_consec.value()
        rec["video_only_probe_fail_count"] = self.sp_video_only.value()
        rec["ffmpeg_reconnect"] = self.chk_reconn.isChecked()
        raw["recorder"] = rec
        save_config_file(self.config_path, raw)
        QMessageBox.information(self, "完成", "設定已儲存。")

    def bring_to_front(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self._force_quit:
            event.accept()
            return
        cnt = self.manager.active_count()
        if cnt > 0:
            box = QMessageBox(self)
            box.setWindowTitle("錄影進行中")
            box.setText(f"目前尚有 {cnt} 路錄影正在進行中，請問要如何處理？")
            btn_tray = box.addButton("縮小至系統托盤（繼續錄影）", QMessageBox.AcceptRole)
            btn_quit = box.addButton("停止錄影並結束", QMessageBox.DestructiveRole)
            box.addButton("取消", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_tray:
                event.ignore()
                self.hide()
                return
            if clicked == btn_quit:
                event.ignore()
                self.manager.stop_all()
                self._force_quit = True
                self.tray_ctrl.tray.hide()
                QApplication.quit()
                return
            event.ignore()
            return
        if self.get_recorder_config().get("minimize_to_tray", True):
            event.ignore()
            self.hide()
            self.tray_ctrl.notify("Alpha7 背景運行中", "已縮小至系統匣，欲結束請從系統匣右鍵點「結束程式」。")
            return
        event.accept()

    def quit_application(self):
        cnt = self.manager.active_count()
        if cnt > 0:
            if QMessageBox.question(
                self, "確認結束", f"目前尚有 {cnt} 路錄影進行中，確定要停止所有錄影並結束嗎？"
            ) != QMessageBox.Yes:
                return
        self.manager.stop_all()
        self._force_quit = True
        self.tray_ctrl.tray.hide()
        QApplication.quit()
