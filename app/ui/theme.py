#!/usr/bin/python
# coding=utf-8
"""V9 Braun / Dieter Rams Industrial Design QSS theme & icon builder."""

from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap


def create_braun_app_icon(size=32):
    """Build the Braun Signal Orange dot geometric app icon."""
    pix = QPixmap(size, size)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    pad = max(2, size // 16)
    painter.setBrush(QColor("#1C1C1A"))
    painter.setPen(QColor("#B5B5AD"))
    painter.drawRoundedRect(pad, pad, size - pad * 2, size - pad * 2, max(4, size // 5), max(4, size // 5))
    dot_r = max(4, int(size * 0.38))
    off = (size - dot_r) // 2
    painter.setBrush(QColor("#EA580C"))
    painter.setPen(QColor("#EA580C"))
    painter.drawEllipse(off, off, dot_r, dot_r)
    painter.end()
    return QIcon(pix)


def build_qss(dark=False, font_size=13):
    """Return light or dark Braun Industrial QSS with custom checkboxes, menus, and LogWell scrollbars."""
    fs = int(font_size)
    if dark:
        p = {
            "bg": "#1E1E1C",
            "fg": "#F4F4F0",
            "hd": "#272724",
            "man": "#232320",
            "tile": "#191917",
            "bd": "#3A3A35",
            "btn_bg": "#F4F4F0",
            "btn_fg": "#1C1C1A",
            "btn_hv": "#E5E5E0",
            "sec_bg": "#2A2A26",
            "sec_fg": "#F4F4F0",
            "sec_hv": "#353530",
            "tab_fg": "#D6D3CD",
            "tab_act_bg": "#EA580C",
            "tab_act_fg": "#FFFFFF",
            "input_bg": "#141412",
            "grid": "#2D2D29",
            "sel_bg": "#3A2A20",
            "sel_fg": "#FFFFFF",
            "grp_bg": "#232320",
            "menu_bg": "#232320",
            "menu_sel": "#EA580C",
            "chk_bg": "#141412",
        }
    else:
        p = {
            "bg": "#E5E5E0",
            "fg": "#1C1C1A",
            "hd": "#D8D8D1",
            "man": "#ECECE7",
            "tile": "#F4F4F0",
            "bd": "#B5B5AD",
            "btn_bg": "#1C1C1A",
            "btn_fg": "#F4F4F0",
            "btn_hv": "#333330",
            "sec_bg": "#F4F4F0",
            "sec_fg": "#1C1C1A",
            "sec_hv": "#FFFFFF",
            "tab_fg": "#444440",
            "tab_act_bg": "#1C1C1A",
            "tab_act_fg": "#F4F4F0",
            "input_bg": "#F7F7F4",
            "grid": "#DFDFD8",
            "sel_bg": "#D8D8D1",
            "sel_fg": "#1C1C1A",
            "grp_bg": "#ECECE7",
            "menu_bg": "#F4F4F0",
            "menu_sel": "#EA580C",
            "chk_bg": "#F7F7F4",
        }

    return f"""
QMainWindow, QWidget {{
    background-color: {p['bg']};
    color: {p['fg']};
    font-family: "Microsoft JhengHei UI", "Segoe UI", sans-serif;
    font-size: {fs}px;
}}
QMenuBar {{
    background-color: {p['menu_bg']};
    color: {p['fg']};
    border-bottom: 1px solid {p['bd']};
    padding: 2px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
    border-radius: 3px;
}}
QMenuBar::item:selected {{
    background-color: {p['menu_sel']};
    color: #FFFFFF;
}}
QMenu {{
    background-color: {p['menu_bg']};
    color: {p['fg']};
    border: 1px solid {p['bd']};
    padding: 4px 0;
}}
QMenu::item {{
    padding: 5px 22px 5px 14px;
}}
QMenu::item:selected {{
    background-color: {p['menu_sel']};
    color: #FFFFFF;
}}
QFrame#HeaderBar, QFrame#FooterBar {{
    background-color: {p['hd']};
    border-bottom: 1px solid {p['bd']};
}}
QFrame#FooterBar {{
    border-top: 1px solid {p['bd']};
    border-bottom: none;
}}
QFrame#ManualBar {{
    background-color: {p['man']};
    border-bottom: 1px solid {p['bd']};
}}
QFrame#TelemetryTile {{
    background-color: {p['tile']};
    border: 1px solid {p['bd']};
    border-radius: 4px;
}}
QPushButton {{
    background-color: {p['btn_bg']};
    color: {p['btn_fg']};
    border: none;
    border-radius: 4px;
    padding: 5px 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {p['btn_hv']};
}}
QPushButton:disabled {{
    background-color: #C8C8C0;
    color: #78716C;
}}
QPushButton#BraunOrangeBtn {{
    background-color: #EA580C;
    color: #FFFFFF;
    font-weight: 700;
}}
QPushButton#BraunOrangeBtn:hover {{
    background-color: #F97316;
}}
QPushButton#BraunRoundStopBtn {{
    background-color: #EA580C;
    color: #FFFFFF;
    border-radius: 14px;
    padding: 6px 16px;
    font-weight: 700;
}}
QPushButton#BraunRoundStopBtn:hover {{
    background-color: #DC2626;
}}
QPushButton#SecondaryBtn {{
    background-color: {p['sec_bg']};
    color: {p['sec_fg']};
    border: 1px solid {p['bd']};
}}
QPushButton#SecondaryBtn:hover {{
    background-color: {p['sec_hv']};
}}
QPushButton#TabBtn {{
    background-color: {p['hd']};
    color: {p['tab_fg']};
    border: 1px solid {p['bd']};
    padding: 5px 14px;
}}
QPushButton#TabBtn[active="true"] {{
    background-color: {p['tab_act_bg']};
    color: {p['tab_act_fg']};
    border: 1px solid {p['tab_act_bg']};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {{
    background-color: {p['input_bg']};
    border: 1px solid {p['bd']};
    border-radius: 4px;
    padding: 4px 8px;
    color: {p['fg']};
}}
QCheckBox {{
    spacing: 6px;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1.5px solid #8A8A82;
    background-color: {p['chk_bg']};
}}
QCheckBox::indicator:hover {{
    border-color: #EA580C;
}}
QCheckBox::indicator:checked {{
    background-color: #EA580C;
    border-color: #EA580C;
}}
QTextEdit#LogWell {{
    background-color: #1C1C1A;
    color: #D6D3CD;
    border: 1px solid {p['bd']};
    border-radius: 4px;
    font-family: "Consolas", "Courier New", monospace;
    font-size: 11px;
    padding: 6px;
}}
QTextEdit#LogWell QScrollBar:vertical {{
    background: #1C1C1A;
    width: 9px;
    margin: 2px;
    border: none;
}}
QTextEdit#LogWell QScrollBar::handle:vertical {{
    background: #4A4A45;
    min-height: 24px;
    border-radius: 4px;
}}
QTextEdit#LogWell QScrollBar::handle:vertical:hover {{
    background: #6B6B63;
}}
QTextEdit#LogWell QScrollBar::add-line:vertical,
QTextEdit#LogWell QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QTableWidget {{
    background-color: {p['tile']};
    border: 1px solid {p['bd']};
    border-radius: 4px;
    gridline-color: {p['grid']};
    selection-background-color: {p['sel_bg']};
    selection-color: {p['sel_fg']};
}}
QHeaderView::section {{
    background-color: {p['hd']};
    color: {p['tab_fg']};
    padding: 5px;
    border: none;
    border-bottom: 1px solid {p['bd']};
    font-weight: 700;
}}
QGroupBox {{
    border: 1px solid {p['bd']};
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 700;
    color: {p['fg']};
    background-color: {p['grp_bg']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}}
QProgressBar {{
    border: 1px solid {p['bd']};
    border-radius: 4px;
    text-align: center;
    background-color: {p['tile']};
    height: 18px;
}}
QProgressBar::chunk {{
    background-color: #EA580C;
}}
QProgressBar#MiniDiskBar {{
    border: 1px solid {p['bd']};
    border-radius: 3px;
    background-color: {p['bg']};
    height: 8px;
    max-width: 72px;
    min-width: 72px;
}}
QProgressBar#MiniDiskBar::chunk {{
    background-color: #EA580C;
    border-radius: 2px;
}}
"""


BRAUN_QSS = build_qss(dark=False, font_size=13)
