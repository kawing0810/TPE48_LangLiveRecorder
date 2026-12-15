#!/usr/bin/python
# coding=utf-8
"""V9 Braun per-ID RecorderMiniWindow with Live Img and always-expanded Log."""

import html
import os
import ssl
import subprocess
import urllib.request

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import create_braun_app_icon


class ImageFetchThread(QThread):
    loaded = Signal(bytes)

    def __init__(self, url, cache_path):
        super().__init__()
        self.url = url
        self.cache_path = cache_path

    def run(self):
        if not self.url:
            return
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(self.url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, context=ctx, timeout=8) as resp:
                data = resp.read()
            if data:
                os.makedirs(os.path.dirname(self.cache_path) or ".", exist_ok=True)
                with open(self.cache_path, "wb") as f:
                    f.write(data)
                self.loaded.emit(data)
        except Exception:
            pass


def _fmt_duration(seconds):
    s = max(0, int(seconds or 0))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


def _fmt_size(b):
    mb = (b or 0) / (1024 * 1024)
    return f"{mb:.1f} MB"


class RecorderMiniWindow(QWidget):
    """Compact Braun-styled per-ID popup window; clicking X hides without stopping."""

    stop_requested = Signal(str)

    def __init__(self, uid, nickname="", liveimg_url="", base_dir=".", parent=None):
        super().__init__(parent)
        self.uid = str(uid)
        self.nickname = nickname or self.uid
        self.liveimg_url = liveimg_url
        self.base_dir = base_dir
        self._img_thread = None
        self._finished = False
        self._current_output_file = ""
        self._auto_close_timer = QTimer(self)
        self._auto_close_timer.setSingleShot(True)
        self._auto_close_timer.timeout.connect(self._auto_hide_if_finished)

        self.setWindowTitle(f"{self.nickname} ({self.uid})")
        self.setWindowIcon(create_braun_app_icon())
        self.resize(500, 340)
        self.setMinimumSize(440, 300)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QFrame()
        header.setObjectName("HeaderBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(6)
        self.lbl_dot = QLabel("●")
        self.lbl_dot.setStyleSheet("color: #EA580C; font-size: 13px;")
        self.lbl_title = QLabel(f"{self.nickname} ({self.uid})")
        self.lbl_title.setStyleSheet("font-weight: 700;")
        self.lbl_pid = QLabel("PID --")
        self.lbl_pid.setStyleSheet("font-family: Consolas; color: #78716C;")
        hl.addWidget(self.lbl_dot)
        hl.addWidget(self.lbl_title)
        hl.addStretch()
        hl.addWidget(self.lbl_pid)
        root.addWidget(header)

        # Middle: Live Img + 4 Telemetry Tiles
        mid = QWidget()
        ml = QHBoxLayout(mid)
        ml.setContentsMargins(12, 10, 12, 10)
        ml.setSpacing(12)

        self.live_img_box = QLabel("LIVE IMG")
        self.live_img_box.setFixedSize(102, 118)
        self.live_img_box.setAlignment(Qt.AlignCenter)
        self.live_img_box.setStyleSheet(
            "background-color: #1C1C1A; color: #E5E5E0; border: 1px solid #8A8A82; border-radius: 6px; font-family: Consolas; font-size: 11px;"
        )
        self.live_badge = QLabel("LIVE", self.live_img_box)
        self.live_badge.move(5, 5)
        self.live_badge.setStyleSheet(
            "background-color: #EA580C; color: #FFFFFF; border-radius: 3px; padding: 1px 4px; font-family: Consolas; font-size: 9px; font-weight: 700;"
        )
        ml.addWidget(self.live_img_box)

        right = QVBoxLayout()
        right.setSpacing(8)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.val_time = self._make_tile(grid, 0, 0, "TIME", "00:00:00")
        self.val_size = self._make_tile(grid, 0, 1, "SIZE", "0.0 MB")
        self.val_gap = self._make_tile(grid, 1, 0, "AV_GAP", "--")
        self.val_drive = self._make_tile(grid, 1, 1, "DRIVE", "E:\\ (R0)")
        right.addLayout(grid)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self.lbl_file = QLabel("等待開錄...")
        self.lbl_file.setStyleSheet("font-family: Consolas; color: #78716C; font-size: 11px;")
        self.btn_open_dir = QPushButton("開位置")
        self.btn_open_dir.setObjectName("SecondaryBtn")
        self.btn_open_dir.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        self.btn_open_dir.clicked.connect(self._open_output_location)
        self.btn_stop = QPushButton("■ STOP")
        self.btn_stop.setObjectName("BraunRoundStopBtn")
        self.btn_stop.clicked.connect(lambda: self.stop_requested.emit(self.uid))
        ctrl_row.addWidget(self.lbl_file, 1)
        ctrl_row.addWidget(self.btn_open_dir)
        ctrl_row.addWidget(self.btn_stop)
        right.addLayout(ctrl_row)
        ml.addLayout(right, 1)
        root.addWidget(mid)

        # Bottom: Fixed Always-Expanded Charcoal Log Screen
        self.log_view = QTextEdit()
        self.log_view.setObjectName("LogWell")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(110)
        root.addWidget(self.log_view, 1)

        self.load_live_image(liveimg_url)

    def _make_tile(self, grid, row, col, title, init_val):
        box = QFrame()
        box.setObjectName("TelemetryTile")
        vl = QVBoxLayout(box)
        vl.setContentsMargins(8, 5, 8, 5)
        vl.setSpacing(1)
        t = QLabel(title)
        t.setStyleSheet("color: #78716C; font-family: Consolas; font-size: 10px; font-weight: 700;")
        v = QLabel(init_val)
        v.setStyleSheet("font-family: Consolas; font-size: 13px; font-weight: 700;")
        vl.addWidget(t)
        vl.addWidget(v)
        grid.addWidget(box, row, col)
        return v

    def _set_rounded_live_pixmap(self, pix):
        w, h = 102, 118
        scaled = pix.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        cx = max(0, (scaled.width() - w) // 2)
        cy = max(0, (scaled.height() - h) // 2)
        cropped = scaled.copy(cx, cy, w, h)
        out = QPixmap(w, h)
        out.fill(Qt.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, w, h, 6, 6)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, cropped)
        painter.end()
        self.live_img_box.setPixmap(out)

    def _open_output_location(self):
        target = self._current_output_file
        if target and os.path.isfile(target):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(target)])
            return
        folder = os.path.dirname(target) if target else os.path.join(self.base_dir, "recordings")
        if os.path.isdir(folder):
            subprocess.Popen(["explorer", os.path.normpath(folder)])

    def load_live_image(self, url):
        if not url:
            return
        self.liveimg_url = url
        cache_path = os.path.join(self.base_dir, "data", "liveimg_cache", f"{self.uid}.jpg")
        if os.path.isfile(cache_path):
            pix = QPixmap(cache_path)
            if not pix.isNull():
                self._set_rounded_live_pixmap(pix)
        self._img_thread = ImageFetchThread(url, cache_path)
        self._img_thread.loaded.connect(self._on_image_bytes)
        self._img_thread.start()

    def _on_image_bytes(self, data):
        pix = QPixmap()
        if pix.loadFromData(data):
            self._set_rounded_live_pixmap(pix)

    def append_log(self, line):
        txt = str(line or "")
        safe = html.escape(txt)
        low = txt.lower()
        if any(k in low for k in ("error", "fail", "失敗", "異常", "中斷")):
            color = "#F87171"
        elif any(k in low for k in ("warn", "retry", "重連", "jitter", "警告")):
            color = "#FB923C"
        elif "[av-guard]" in low or "(ok)" in low:
            color = "#4ADE80"
        else:
            color = "#D6D3CD"
        self.log_view.append(f'<span style="color:{color};">{safe}</span>')

    def update_progress(self, info):
        nick = info.get("nickname") or self.nickname
        if nick != self.nickname:
            self.nickname = nick
            self.setWindowTitle(f"{nick} ({self.uid})")
            self.lbl_title.setText(f"{nick} ({self.uid})")
        pid = info.get("pid") or 0
        self.lbl_pid.setText(f"PID {pid}" if pid else "PID --")
        self.val_time.setText(_fmt_duration(info.get("elapsed_seconds")))
        self.val_size.setText(_fmt_size(info.get("size_bytes")))
        gap = info.get("av_gap")
        if gap is None:
            self.val_gap.setText("--")
        else:
            self.val_gap.setText(f"{gap:.2f}s OK" if gap <= 1.0 else f"{gap:.2f}s !")
            self.val_gap.setStyleSheet(
                "font-family: Consolas; font-size: 13px; font-weight: 700; color: #15803D;"
                if gap <= 1.0
                else "font-family: Consolas; font-size: 13px; font-weight: 700; color: #EA580C;"
            )
        restarts = info.get("restart_count", 0)
        drv = info.get("drive_label", "E:\\")
        self.val_drive.setText(f"{drv} (R{restarts})")
        out_f = info.get("output_file") or ""
        if out_f:
            self._current_output_file = out_f
            self.lbl_file.setText(os.path.basename(out_f))

    def mark_active(self):
        self._finished = False
        self._auto_close_timer.stop()
        self.lbl_dot.setStyleSheet("color: #EA580C; font-size: 13px;")
        self.live_badge.setVisible(True)
        self.btn_stop.setEnabled(True)
        self.btn_stop.setText("■ STOP")

    def _auto_hide_if_finished(self):
        if self._finished:
            self.hide()

    def mark_finished(self, res):
        self._finished = True
        self.lbl_dot.setStyleSheet("color: #78716C; font-size: 13px;")
        self.live_badge.setVisible(False)
        self.btn_stop.setEnabled(False)
        self.btn_stop.setText("已結束")
        self.append_log(f"** 錄影結束：{res.get('reason', '')} (耗時 {res.get('elapsed_seconds', 0)}s)")
        self._auto_close_timer.start(3000)

    def closeEvent(self, event):
        # Hide only; keep background recording running safely.
        event.ignore()
        self.hide()
