"""绿白主题：色板 + 全局样式表。"""
from __future__ import annotations

BG = "#F4F9F6"
CARD = "#FFFFFF"
PRIMARY = "#2E9E6B"
PRIMARY_DARK = "#1F7A52"
PRIMARY_SOFT = "#E8F5EE"
TEXT = "#1F2D26"
MUTED = "#7A8C82"
BORDER = "#E2EEE7"
DANGER = "#D9534F"
WARN = "#E8912D"
INFO = "#5B8DB8"

FONT = "Microsoft YaHei UI"

QSS = f"""
* {{
    font-family: "{FONT}", "Microsoft YaHei", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QWidget#Root {{ background: {BG}; }}

QFrame#Sidebar {{
    background: {CARD};
    border-right: 1px solid {BORDER};
}}
QLabel#Brand {{
    font-size: 16px; font-weight: 700; color: {PRIMARY_DARK};
}}
QLabel#BrandSub {{ font-size: 11px; color: {MUTED}; }}

QPushButton#Nav {{
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: #3D5449;
    font-size: 13px;
}}
QPushButton#Nav:hover {{ background: {PRIMARY_SOFT}; }}
QPushButton#Nav:checked {{
    background: {PRIMARY_SOFT};
    color: {PRIMARY_DARK};
    font-weight: 700;
}}

QLabel#PageTitle {{ font-size: 20px; font-weight: 700; color: {TEXT}; }}
QLabel#PageSub {{ font-size: 12px; color: {MUTED}; }}

QPushButton#Primary {{
    background: {PRIMARY};
    color: white;
    border: none;
    border-radius: 8px;
    padding: 9px 18px;
    font-weight: 700;
}}
QPushButton#Primary:hover {{ background: {PRIMARY_DARK}; }}
QPushButton#Primary:disabled {{ background: #A9CDBB; }}

QPushButton#Ghost {{
    background: {CARD};
    color: {PRIMARY_DARK};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 9px 16px;
}}
QPushButton#Ghost:hover {{ background: {PRIMARY_SOFT}; border-color: {PRIMARY}; }}
QPushButton#Ghost:disabled {{ color: {MUTED}; }}

QFrame#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}

QLineEdit, QComboBox {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {PRIMARY};
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {PRIMARY}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    border: 1px solid {BORDER};
    background: {CARD};
    selection-background-color: {PRIMARY_SOFT};
    selection-color: {PRIMARY_DARK};
    outline: none;
}}

QTableWidget, QTreeWidget {{
    background: {CARD};
    alternate-background-color: #FAFDFB;
    border: 1px solid {BORDER};
    border-radius: 12px;
    gridline-color: transparent;
    outline: none;
}}
QTableWidget::item, QTreeWidget::item {{ padding: 6px 4px; }}
QTableWidget::item:selected, QTreeWidget::item:selected {{
    background: {PRIMARY_SOFT};
    color: {TEXT};
}}
QHeaderView::section {{
    background: #F7FBF9;
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 9px 6px;
    font-weight: 700;
    font-size: 12px;
}}
QTableCornerButton::section {{ background: #F7FBF9; border: none; }}

QProgressBar {{
    border: none; border-radius: 4px; background: {PRIMARY_SOFT};
    height: 6px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 4px; }}

QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 4px 2px;
}}
QScrollBar::handle:vertical {{
    background: #CFE3D8; border-radius: 4px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: #A9CDBB; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #CFE3D8; border-radius: 4px; min-width: 30px; }}

QStatusBar {{ background: {CARD}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QToolTip {{
    background: {CARD}; color: {TEXT}; border: 1px solid {BORDER};
    padding: 6px 8px; border-radius: 6px;
}}
"""
