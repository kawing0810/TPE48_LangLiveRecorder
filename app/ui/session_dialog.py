#!/usr/bin/python
# coding=utf-8
"""Session detail dialog with QPainter hotvalue time-series chart."""

from datetime import datetime
import os

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def format_duration_hm(started_at, ended_at, is_active=False):
    if not started_at:
        return "-"
    try:
        t0 = datetime.fromisoformat(str(started_at)[:19])
        t1 = datetime.now() if is_active or not ended_at else datetime.fromisoformat(str(ended_at)[:19])
        secs = max(0, int((t1 - t0).total_seconds()))
        h, rem = divmod(secs, 3600)
        m, _ = divmod(rem, 60)
        return f"{h:02d}:{m:02d}"
    except Exception:
        return "-"


class HotvalueChartWidget(QWidget):
    """Lightweight QPainter line chart for per-minute hotvalue."""

    def __init__(self, metrics=None, parent=None):
        super().__init__(parent)
        self._metrics = list(metrics or [])
        self.setMinimumHeight(240)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        painter.fillRect(self.rect(), QColor("#FFFFFF"))
        border_pen = QPen(QColor("#E5E7EB"), 1)
        painter.setPen(border_pen)
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 6, 6)

        if not self._metrics:
            painter.setPen(QColor("#6B7280"))
            painter.setFont(QFont("Microsoft JhengHei UI", 10))
            painter.drawText(self.rect(), Qt.AlignCenter, "尚無人氣指數紀錄（需開播期間輪詢累積）")
            return

        pad_l, pad_r, pad_t, pad_b = 64, 20, 24, 34
        plot_w = max(10, w - pad_l - pad_r)
        plot_h = max(10, h - pad_t - pad_b)

        vals = [max(0, int(m.get("hotvalue") or 0)) for m in self._metrics]
        max_v = max(vals) if vals else 1
        if max_v <= 0:
            max_v = 100
        # Round up nicely for top gridline
        y_max = int(max_v * 1.1) or 1

        # Gridlines & Y labels
        grid_pen = QPen(QColor("#F3F4F6"), 1)
        lbl_pen = QPen(QColor("#6B7280"))
        painter.setFont(QFont("Consolas", 8))
        steps = 4
        for i in range(steps + 1):
            frac = i / steps
            y = pad_t + plot_h * (1.0 - frac)
            painter.setPen(grid_pen)
            painter.drawLine(int(pad_l), int(y), int(pad_l + plot_w), int(y))
            painter.setPen(lbl_pen)
            val_lbl = f"{int(y_max * frac):,}"
            painter.drawText(4, int(y - 8), pad_l - 10, 16, Qt.AlignRight | Qt.AlignVCenter, val_lbl)

        # Compute points
        n = len(self._metrics)
        pts = []
        for idx, m in enumerate(self._metrics):
            x = pad_l + (plot_w * 0.5 if n == 1 else plot_w * (idx / (n - 1)))
            v = max(0, int(m.get("hotvalue") or 0))
            y = pad_t + plot_h * (1.0 - (v / y_max))
            pts.append(QPointF(x, y))

        # Fill area under line
        if len(pts) >= 2:
            fill_path = QPainterPath()
            fill_path.moveTo(pts[0].x(), pad_t + plot_h)
            for p in pts:
                fill_path.lineTo(p)
            fill_path.lineTo(pts[-1].x(), pad_t + plot_h)
            fill_path.closeSubpath()
            grad = QLinearGradient(0, pad_t, 0, pad_t + plot_h)
            grad.setColorAt(0.0, QColor(234, 88, 12, 60))
            grad.setColorAt(1.0, QColor(234, 88, 12, 5))
            painter.fillPath(fill_path, grad)

            line_path = QPainterPath(pts[0])
            for p in pts[1:]:
                line_path.lineTo(p)
            painter.setPen(QPen(QColor("#EA580C"), 2.2))
            painter.drawPath(line_path)

        # Peak dot & X-axis labels
        peak_idx = vals.index(max(vals))
        painter.setBrush(QColor("#EA580C"))
        painter.setPen(QPen(QColor("#FFFFFF"), 1.5))
        for idx, p in enumerate(pts):
            r = 4.5 if idx == peak_idx else 2.2
            if n <= 40 or idx == peak_idx:
                painter.drawEllipse(p, r, r)

        painter.setPen(lbl_pen)
        label_count = min(n, 6)
        if label_count >= 1:
            idxs = [0] if label_count == 1 else [int(round(i * (n - 1) / (label_count - 1))) for i in range(label_count)]
            for idx in dict.fromkeys(idxs):
                tm = str(self._metrics[idx].get("recorded_at") or "")[11:16]
                x = pts[idx].x()
                painter.drawText(int(x - 24), int(pad_t + plot_h + 6), 48, 20, Qt.AlignCenter, tm)


class SessionDetailDialog(QDialog):
    """Modal dialog showing live session metadata, peak hotvalue, recordings, and chart."""

    def __init__(self, detail, base_dir="", parent=None):
        super().__init__(parent)
        self.detail = detail or {}
        self.base_dir = base_dir
        nick = self.detail.get("nickname") or self.detail.get("uid") or ""
        self.setWindowTitle(f"開播詳情 — {nick}")
        self.resize(760, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Top summary card
        card = QFrame()
        card.setStyleSheet("QFrame { background:#F9FAFB; border:1px solid #E5E7EB; border-radius:6px; }")
        card_l = QHBoxLayout(card)
        card_l.setContentsMargins(12, 12, 12, 12)
        card_l.setSpacing(14)

        lbl_img = QLabel()
        lbl_img.setFixedSize(112, 112)
        lbl_img.setAlignment(Qt.AlignCenter)
        lbl_img.setStyleSheet("background:#E5E7EB; border-radius:6px; color:#6B7280; font-size:11px;")
        pix = self._find_cached_cover()
        if pix is not None:
            lbl_img.setPixmap(pix.scaled(112, 112, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        else:
            lbl_img.setText("無封面快取")
        card_l.addWidget(lbl_img)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)

        started = str(self.detail.get("started_at") or "").replace("T", " ")[:16]
        is_active = bool(self.detail.get("is_active"))
        ended = "直播中" if is_active else str(self.detail.get("ended_at") or "").replace("T", " ")[:16]
        dur = format_duration_hm(self.detail.get("started_at"), self.detail.get("ended_at"), is_active=is_active)
        peak_hv = int(self.detail.get("peak_hotvalue") or 0)
        recs = self.detail.get("recordings") or []
        rec_summary = f"{len(recs)} 筆錄影" if recs else "無關聯錄影"

        items = [
            ("成員：", f"{nick} ({self.detail.get('uid', '')})"),
            ("標題：", self.detail.get("title") or "-"),
            ("開始時間：", started or "-"),
            ("結束時間：", ended or "-"),
            ("直播長度：", dur),
            ("最高人氣：", f"{peak_hv:,}"),
            ("Session ID：", self.detail.get("session_id") or "-"),
            ("錄影關聯：", rec_summary),
        ]
        for row_idx, (k, v) in enumerate(items):
            lk = QLabel(k)
            lk.setStyleSheet("color:#6B7280; border:none; font-weight:600;")
            lv = QLabel(str(v))
            lv.setStyleSheet("color:#111827; border:none;")
            lv.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(lk, row_idx, 0)
            grid.addWidget(lv, row_idx, 1)
        grid.setColumnStretch(1, 1)
        card_l.addLayout(grid, 1)
        root.addWidget(card)

        lbl_chart = QLabel("人氣指數變化（每分鐘取樣）")
        lbl_chart.setStyleSheet("font-weight:700; color:#111827;")
        root.addWidget(lbl_chart)

        chart = HotvalueChartWidget(self.detail.get("metrics") or [], parent=self)
        root.addWidget(chart, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("關閉")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)

    def _find_cached_cover(self):
        uid = str(self.detail.get("uid") or "").strip()
        if not uid or not self.base_dir:
            return None
        cache_dir = os.path.join(self.base_dir, "data", "liveimg_cache")
        if not os.path.isdir(cache_dir):
            return None
        for name in os.listdir(cache_dir):
            if name.startswith(uid):
                p = os.path.join(cache_dir, name)
                pix = QPixmap(p)
                if not pix.isNull():
                    return pix
        return None
