#!/usr/bin/python
# coding=utf-8
"""Session detail panel, card widget, and QPainter popularity (hotvalue) curve."""

from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def format_duration_hm(started_at: str, ended_at: str) -> str:
    if not started_at:
        return "-"
    if not ended_at:
        return "直播中"
    try:
        s_dt = datetime.fromisoformat(str(started_at)[:19])
        e_dt = datetime.fromisoformat(str(ended_at)[:19])
        secs = max(0, int((e_dt - s_dt).total_seconds()))
        hh, rem = divmod(secs, 3600)
        mm = rem // 60
        return f"{hh:02d}:{mm:02d}"
    except Exception:
        return "-"


def _load_cover_pixmap(base_dir: str, uid: str, size: int) -> QPixmap | None:
    if not base_dir or not uid:
        return None
    cache_dir = os.path.join(base_dir, "data", "liveimg_cache")
    if not os.path.isdir(cache_dir):
        return None
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        cand = os.path.join(cache_dir, f"{uid}{ext}")
        if os.path.isfile(cand):
            pm = QPixmap(cand)
            if not pm.isNull():
                return pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return None


class HotvalueChartWidget(QWidget):
    """Lightweight QPainter line chart for per-minute hotvalue metrics."""

    def __init__(self, metrics=None, parent=None):
        super().__init__(parent)
        self._metrics = metrics or []
        self.setMinimumHeight(210)

    def set_metrics(self, metrics):
        self._metrics = metrics or []
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        h = self.height()

        painter.fillRect(0, 0, w, h, QColor("#FFFFFF"))
        painter.setPen(QPen(QColor("#CBD5E1"), 1))
        painter.drawRoundedRect(0, 0, w - 1, h - 1, 6, 6)

        if not self._metrics:
            painter.setPen(QColor("#64748B"))
            painter.setFont(QFont("Microsoft JhengHei", 10))
            painter.drawText(self.rect(), Qt.AlignCenter, "此場次無歷史人氣數據")
            return

        left, right, top, bottom = 64, 18, 22, 34
        pw = max(10, w - left - right)
        ph = max(10, h - top - bottom)

        vals = [max(0, int(m.get("hotvalue") or 0)) for m in self._metrics]
        max_v = max(vals) if vals else 1
        if max_v <= 0:
            max_v = 100

        painter.setFont(QFont("Consolas", 8))
        for step in range(5):
            frac = step / 4.0
            y = top + ph - frac * ph
            painter.setPen(QPen(QColor("#F1F5F9"), 1))
            painter.drawLine(int(left), int(y), int(left + pw), int(y))
            lbl_val = int(round(max_v * frac))
            painter.setPen(QColor("#64748B"))
            painter.drawText(4, int(y) - 7, left - 10, 14, Qt.AlignRight | Qt.AlignVCenter, f"{lbl_val:,}")

        n = len(self._metrics)
        pts = []
        for i, m in enumerate(self._metrics):
            x = left + (pw * i / max(1, n - 1)) if n > 1 else left + pw / 2.0
            v = max(0, int(m.get("hotvalue") or 0))
            y = top + ph - (v / max_v) * ph
            pts.append(QPointF(x, y))

        if len(pts) >= 2:
            area = QPainterPath()
            area.moveTo(pts[0].x(), top + ph)
            for p in pts:
                area.lineTo(p)
            area.lineTo(pts[-1].x(), top + ph)
            area.closeSubpath()
            grad = QLinearGradient(0, top, 0, top + ph)
            grad.setColorAt(0.0, QColor(234, 88, 12, 65))
            grad.setColorAt(1.0, QColor(234, 88, 12, 5))
            painter.fillPath(area, grad)

            line_path = QPainterPath()
            line_path.moveTo(pts[0])
            for p in pts[1:]:
                line_path.lineTo(p)
            painter.setPen(QPen(QColor("#EA580C"), 2))
            painter.drawPath(line_path)

        peak_idx = vals.index(max(vals))
        for i, p in enumerate(pts):
            if i == peak_idx:
                painter.setBrush(QColor("#DC2626"))
                painter.setPen(QPen(QColor("#FFFFFF"), 1.5))
                painter.drawEllipse(p, 4.5, 4.5)
            elif len(pts) <= 60:
                painter.setBrush(QColor("#EA580C"))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(p, 2.2, 2.2)

        painter.setPen(QColor("#64748B"))
        tick_count = min(6, n)
        if tick_count >= 1:
            indices = [0] if tick_count == 1 else [round(i * (n - 1) / (tick_count - 1)) for i in range(tick_count)]
            for idx in sorted(set(indices)):
                tm_txt = str(self._metrics[idx].get("recorded_at", ""))[11:16]
                x = pts[idx].x()
                painter.drawText(int(x) - 22, int(top + ph + 6), 44, 18, Qt.AlignCenter, tm_txt)


class RecordCardWidget(QFrame):
    """Clickable card representing one live session or recording entry."""

    clicked = Signal(str)

    def __init__(self, key: str, nickname: str, title: str, subtitle: str, badges: list[tuple[str, str]], uid: str = "", base_dir: str = "", selected: bool = False, parent=None):
        super().__init__(parent)
        self.key = key
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("RecordCard")

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 9, 10, 9)
        row.setSpacing(10)

        lbl_av = QLabel((nickname or uid or "?")[:1])
        lbl_av.setFixedSize(40, 40)
        lbl_av.setAlignment(Qt.AlignCenter)
        pm = _load_cover_pixmap(base_dir, uid, 40)
        if pm:
            lbl_av.setPixmap(pm)
            lbl_av.setText("")
            lbl_av.setStyleSheet("border-radius: 20px; border: 1px solid #94A3B8;")
        else:
            lbl_av.setStyleSheet(
                "background-color: #1C1C1A; color: #F4F4F0; border-radius: 20px; font-weight: 700; font-size: 14px;"
            )
        row.addWidget(lbl_av)

        col = QVBoxLayout()
        col.setSpacing(3)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        lbl_nick = QLabel(nickname or uid)
        lbl_nick.setStyleSheet("font-weight: 700; font-size: 13px;")
        top_row.addWidget(lbl_nick)

        lbl_title = QLabel(title or "-")
        lbl_title.setStyleSheet("color: #64748B; font-size: 12px;")
        lbl_title.setMaximumWidth(240)
        top_row.addWidget(lbl_title)

        for text, kind in badges:
            b = QLabel(text)
            if kind == "ok":
                b.setStyleSheet("background:#DCFCE7;color:#15803D;border-radius:3px;padding:1px 6px;font-weight:700;font-size:10px;")
            elif kind == "warn":
                b.setStyleSheet("background:#FFEDD5;color:#EA580C;border-radius:3px;padding:1px 6px;font-weight:700;font-size:10px;")
            elif kind == "info":
                b.setStyleSheet("background:#E0F2FE;color:#0369A1;border-radius:3px;padding:1px 6px;font-weight:700;font-size:10px;")
            elif kind == "live":
                b.setStyleSheet("background:#FEE2E2;color:#DC2626;border-radius:3px;padding:1px 6px;font-weight:700;font-size:10px;")
            else:
                b.setStyleSheet("background:#E2E8F0;color:#334155;border-radius:3px;padding:1px 6px;font-weight:700;font-size:10px;")
            top_row.addWidget(b)

        top_row.addStretch(1)
        col.addLayout(top_row)

        lbl_sub = QLabel(subtitle)
        lbl_sub.setStyleSheet("color: #64748B; font-size: 11px; font-family: Consolas;")
        col.addWidget(lbl_sub)
        row.addLayout(col, 1)

        self.set_selected(selected)

    def set_selected(self, selected: bool):
        if selected:
            self.setStyleSheet(
                "QFrame#RecordCard { border: 2px solid #EA580C; border-radius: 7px; background-color: rgba(234, 88, 12, 0.08); }"
                "QFrame#RecordCard QLabel { background: transparent; }"
            )
        else:
            self.setStyleSheet(
                "QFrame#RecordCard { border: 1px solid #94A3B8; border-radius: 7px; }"
                "QFrame#RecordCard:hover { border: 1px solid #EA580C; }"
                "QFrame#RecordCard QLabel { background: transparent; }"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.key)
        super().mousePressEvent(event)


class SessionDetailPanel(QFrame):
    """Right-hand live detail panel for C2 split layout."""

    open_folder_requested = Signal(str)
    send_to_sanitizer_requested = Signal(str)

    def __init__(self, base_dir: str = "", parent=None):
        super().__init__(parent)
        self.base_dir = base_dir
        self._current_file = ""
        self.setObjectName("DetailPanel")
        self.setStyleSheet("QFrame#DetailPanel { border: 1px solid #94A3B8; border-radius: 8px; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.lbl_cover = QLabel("無封面")
        self.lbl_cover.setFixedSize(84, 84)
        self.lbl_cover.setAlignment(Qt.AlignCenter)
        self.lbl_cover.setStyleSheet("background: #E2E8F0; color: #64748B; border-radius: 6px; font-size: 11px;")
        top.addWidget(self.lbl_cover)

        form = QFormLayout()
        form.setSpacing(4)
        self.lbl_member = QLabel("-")
        self.lbl_member.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.lbl_title = QLabel("-")
        self.lbl_title.setWordWrap(True)
        self.lbl_time = QLabel("-")
        self.lbl_time.setStyleSheet("font-family: Consolas;")
        self.lbl_peak = QLabel("-")
        self.lbl_peak.setStyleSheet("font-weight: 700; color: #EA580C; font-family: Consolas;")
        self.lbl_extra = QLabel("-")
        self.lbl_extra.setStyleSheet("font-family: Consolas; font-size: 11px; color: #64748B;")
        self.lbl_file = QLabel("-")
        self.lbl_file.setWordWrap(True)
        self.lbl_file.setStyleSheet("font-family: Consolas; font-size: 11px;")

        form.addRow("成員：", self.lbl_member)
        form.addRow("標題：", self.lbl_title)
        form.addRow("時間：", self.lbl_time)
        form.addRow("最高人氣：", self.lbl_peak)
        form.addRow("狀態：", self.lbl_extra)
        form.addRow("檔案：", self.lbl_file)
        top.addLayout(form, 1)
        root.addLayout(top)

        self.lbl_chart_hdr = QLabel("人氣指數曲線")
        self.lbl_chart_hdr.setStyleSheet("font-weight: 700; font-size: 12px;")
        root.addWidget(self.lbl_chart_hdr)

        self.chart = HotvalueChartWidget([])
        root.addWidget(self.chart, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_open_dir = QPushButton("開啟所在資料夾")
        self.btn_open_dir.clicked.connect(lambda: self.open_folder_requested.emit(self._current_file))
        self.btn_sanitize = QPushButton("送入封包修復")
        self.btn_sanitize.clicked.connect(lambda: self.send_to_sanitizer_requested.emit(self._current_file))
        btn_row.addWidget(self.btn_open_dir)
        btn_row.addWidget(self.btn_sanitize)
        btn_row.addStretch(1)
        root.addLayout(btn_row)
        self.clear()

    def clear(self):
        self._current_file = ""
        self.lbl_cover.setPixmap(QPixmap())
        self.lbl_cover.setText("無選擇")
        self.lbl_member.setText("-")
        self.lbl_title.setText("請點選左側紀錄卡片查看詳情")
        self.lbl_time.setText("-")
        self.lbl_peak.setText("-")
        self.lbl_extra.setText("-")
        self.lbl_file.setText("-")
        self.lbl_chart_hdr.setText("人氣指數曲線")
        self.chart.set_metrics([])
        self.btn_open_dir.setEnabled(False)
        self.btn_sanitize.setEnabled(False)

    def _set_cover(self, uid: str, nick: str):
        pm = _load_cover_pixmap(self.base_dir, uid, 84)
        if pm:
            self.lbl_cover.setPixmap(pm)
            self.lbl_cover.setText("")
        else:
            self.lbl_cover.setPixmap(QPixmap())
            self.lbl_cover.setText((nick or uid or "?")[:1])
            self.lbl_cover.setStyleSheet("background: #1C1C1A; color: #F4F4F0; border-radius: 6px; font-size: 24px; font-weight: 700;")

    def show_session_detail(self, detail: dict | None):
        if not detail:
            self.clear()
            return
        sess = detail.get("session") or {}
        metrics = detail.get("metrics") or []
        recs = detail.get("recordings") or []
        uid = str(sess.get("uid") or "")
        nick = str(sess.get("nickname") or uid)
        self._set_cover(uid, nick)

        started_s = str(sess.get("started_at") or "").replace("T", " ")[:16] or "-"
        ended_s = str(sess.get("ended_at") or "").replace("T", " ")[:16] or ("進行中" if sess.get("is_active") else "-")
        dur_s = format_duration_hm(sess.get("started_at", ""), sess.get("ended_at", ""))
        peak_hv = int(sess.get("peak_hotvalue") or 0)

        self.lbl_member.setText(f"{nick} ({uid})")
        self.lbl_title.setText(sess.get("title") or "-")
        self.lbl_time.setText(f"{started_s} ~ {ended_s[-5:] if len(ended_s) >= 16 else ended_s}（{dur_s}）")
        self.lbl_peak.setText(f"{peak_hv:,}" if peak_hv > 0 else "-")
        self.lbl_extra.setText(f"Session: {sess.get('session_id') or '-'}")

        out_file = next((r.get("output_file") for r in recs if r.get("output_file")), "")
        self._set_file_actions(out_file)
        self.lbl_chart_hdr.setText(f"人氣指數曲線（取樣點：{len(metrics)} 筆）")
        self.chart.set_metrics(metrics)

    def show_recording_detail(self, rec: dict, detail: dict | None = None):
        uid = str(rec.get("uid") or "")
        nick = str(rec.get("nickname") or uid)
        self._set_cover(uid, nick)

        sess = (detail or {}).get("session") or {}
        metrics = (detail or {}).get("metrics") or []
        ended_s = str(rec.get("ended_at") or "").replace("T", " ")[:16] or "-"
        elapsed = int(rec.get("elapsed_seconds") or 0)
        hh, rem = divmod(elapsed, 3600)
        mm = rem // 60
        gap = rec.get("av_gap_seconds")
        gap_txt = f"{gap:.2f}s" if gap is not None else "-"
        peak_hv = int(sess.get("peak_hotvalue") or 0)

        self.lbl_member.setText(f"{nick} ({uid})")
        self.lbl_title.setText(rec.get("title") or sess.get("title") or "-")
        self.lbl_time.setText(f"結束 {ended_s}（時長 {hh:02d}:{mm:02d}）")
        self.lbl_peak.setText(f"{peak_hv:,}" if peak_hv > 0 else "-")
        self.lbl_extra.setText(
            f"AV差 {gap_txt} ｜ 重啟 {int(rec.get('restart_count') or 0)} 次 ｜ {rec.get('reason') or '-'}"
        )
        self._set_file_actions(rec.get("output_file") or "")
        self.lbl_chart_hdr.setText(f"人氣指數曲線（取樣點：{len(metrics)} 筆）")
        self.chart.set_metrics(metrics)

    def _set_file_actions(self, out_file: str):
        self._current_file = out_file or ""
        exists = bool(out_file and os.path.isfile(out_file))
        if out_file:
            status = "" if exists else "（本機檔案已移動或刪除）"
            self.lbl_file.setText(f"{os.path.basename(out_file)} {status}".strip())
        else:
            self.lbl_file.setText("-")
        self.btn_open_dir.setEnabled(exists)
        self.btn_sanitize.setEnabled(exists)


class SessionDetailDialog(QDialog):
    """Standalone popup dialog wrapping SessionDetailPanel."""

    def __init__(self, detail: dict, base_dir: str = "", parent=None):
        super().__init__(parent)
        sess = detail.get("session") or {}
        nick = sess.get("nickname") or sess.get("uid") or ""
        self.setWindowTitle(f"{nick}｜場次詳情")
        self.resize(680, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        panel = SessionDetailPanel(base_dir=base_dir, parent=self)
        panel.show_session_detail(detail)
        root.addWidget(panel, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("關閉")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)
