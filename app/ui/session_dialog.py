#!/usr/bin/python
# coding=utf-8
"""Session detail dialog with QPainter popularity (hotvalue) curve."""

import os
from datetime import datetime

from PySide6.QtCore import QPointF, Qt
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


class HotvalueChartWidget(QWidget):
    """Lightweight QPainter line chart for per-minute hotvalue metrics."""

    def __init__(self, metrics=None, parent=None):
        super().__init__(parent)
        self._metrics = metrics or []
        self.setMinimumHeight(230)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        h = self.height()

        painter.fillRect(0, 0, w, h, QColor("#FFFFFF"))
        painter.setPen(QPen(QColor("#E2E8F0"), 1))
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

        # Grid lines + Y labels
        painter.setFont(QFont("Consolas", 8))
        for step in range(5):
            frac = step / 4.0
            y = top + ph - frac * ph
            painter.setPen(QPen(QColor("#F1F5F9"), 1))
            painter.drawLine(int(left), int(y), int(left + pw), int(y))
            lbl_val = int(round(max_v * frac))
            painter.setPen(QColor("#64748B"))
            painter.drawText(4, int(y) - 7, left - 10, 14, Qt.AlignRight | Qt.AlignVCenter, f"{lbl_val:,}")

        # Build points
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

        # Draw sample dots & highlight peak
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

        # X-axis time ticks (up to 6 labels)
        painter.setPen(QColor("#64748B"))
        tick_count = min(6, n)
        if tick_count >= 1:
            indices = [0] if tick_count == 1 else [round(i * (n - 1) / (tick_count - 1)) for i in range(tick_count)]
            for idx in sorted(set(indices)):
                tm_txt = str(self._metrics[idx].get("recorded_at", ""))[11:16]
                x = pts[idx].x()
                painter.drawText(int(x) - 22, int(top + ph + 6), 44, 18, Qt.AlignCenter, tm_txt)


class SessionDetailDialog(QDialog):
    """Popup dialog showing live session metadata, peak hotvalue, and popularity curve."""

    def __init__(self, detail: dict, base_dir: str = "", parent=None):
        super().__init__(parent)
        sess = detail.get("session") or {}
        metrics = detail.get("metrics") or []
        recs = detail.get("recordings") or []

        nick = sess.get("nickname") or sess.get("uid") or ""
        self.setWindowTitle(f"{nick}｜場次詳情")
        self.resize(680, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Header card: thumbnail + metadata
        top_frame = QFrame()
        top_frame.setStyleSheet("QFrame { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; }")
        top_l = QHBoxLayout(top_frame)
        top_l.setContentsMargins(12, 12, 12, 12)
        top_l.setSpacing(14)

        lbl_cover = QLabel("無封面")
        lbl_cover.setFixedSize(116, 116)
        lbl_cover.setAlignment(Qt.AlignCenter)
        lbl_cover.setStyleSheet("background: #E2E8F0; color: #64748B; border-radius: 4px; font-size: 11px;")
        if base_dir and sess.get("uid"):
            cache_dir = os.path.join(base_dir, "data", "liveimg_cache")
            if os.path.isdir(cache_dir):
                for ext in (".jpg", ".jpeg", ".png", ".webp"):
                    cand = os.path.join(cache_dir, f"{sess['uid']}{ext}")
                    if os.path.isfile(cand):
                        pm = QPixmap(cand)
                        if not pm.isNull():
                            lbl_cover.setPixmap(pm.scaled(116, 116, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
                            lbl_cover.setText("")
                        break
        top_l.addWidget(lbl_cover)

        form = QFormLayout()
        form.setSpacing(6)
        started_s = str(sess.get("started_at") or "").replace("T", " ")[:16]
        ended_s = str(sess.get("ended_at") or "").replace("T", " ")[:16] or ("進行中" if sess.get("is_active") else "-")
        dur_s = format_duration_hm(sess.get("started_at", ""), sess.get("ended_at", ""))
        peak_hv = int(sess.get("peak_hotvalue") or 0)
        peak_txt = f"{peak_hv:,}" if peak_hv > 0 else "-"

        form.addRow("成員：", QLabel(f"{nick} ({sess.get('uid', '')})"))
        form.addRow("標題：", QLabel(sess.get("title") or "-"))
        form.addRow("開始時間：", QLabel(started_s or "-"))
        form.addRow("結束時間：", QLabel(ended_s))
        form.addRow("直播長度：", QLabel(dur_s))
        lbl_peak = QLabel(peak_txt)
        lbl_peak.setStyleSheet("font-weight: 700; color: #EA580C;")
        form.addRow("最高人氣：", lbl_peak)
        lbl_sid = QLabel(str(sess.get("session_id") or "-"))
        lbl_sid.setStyleSheet("font-family: Consolas; color: #475569;")
        form.addRow("Session ID：", lbl_sid)
        top_l.addLayout(form, 1)
        root.addWidget(top_frame)

        # Popularity chart
        lbl_chart = QLabel(f"人氣指數曲線（取樣點：{len(metrics)} 筆）")
        lbl_chart.setStyleSheet("font-weight: 700; font-size: 12px; color: #334155;")
        root.addWidget(lbl_chart)
        root.addWidget(HotvalueChartWidget(metrics), 1)

        if recs:
            rec_paths = ", ".join(os.path.basename(r.get("output_file") or "") for r in recs if r.get("output_file"))
            if rec_paths:
                lbl_rec = QLabel(f"關聯錄影檔：{rec_paths}")
                lbl_rec.setStyleSheet("color: #475569; font-size: 11px;")
                lbl_rec.setWordWrap(True)
                root.addWidget(lbl_rec)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("關閉")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)
