"""색상 토큰과 전역 스타일시트. '크고 읽기 쉬운 글자'가 최우선 기준이다."""
from __future__ import annotations

from ..core.enums import Color

BASE_FONT_PT = 11
TITLE_FONT_PT = 14

COLORS: dict[str, dict[str, str]] = {
    Color.RED:     {"bar": "#d32f2f", "bg": "#fdecea", "fg": "#8e1a1a", "chip": "#f5c2c0"},
    Color.ORANGE:  {"bar": "#ef6c00", "bg": "#fff3e0", "fg": "#9a4a00", "chip": "#ffd8a8"},
    Color.YELLOW:  {"bar": "#f9a825", "bg": "#fffbe6", "fg": "#8a6100", "chip": "#ffe9a3"},
    Color.BLUE:    {"bar": "#1565c0", "bg": "#e8f1fb", "fg": "#0d3f7a", "chip": "#bcd6f5"},
    Color.GRAY:    {"bar": "#9e9e9e", "bg": "#f4f4f4", "fg": "#5f5f5f", "chip": "#dcdcdc"},
    Color.NEUTRAL: {"bar": "#546e7a", "bg": "#ffffff", "fg": "#37474f", "chip": "#dfe6e9"},
}

APP_QSS = f"""
* {{ font-family: "Malgun Gothic", "맑은 고딕", "Noto Sans KR", sans-serif; }}
QWidget {{ font-size: {BASE_FONT_PT}pt; color: #212121; }}
QMainWindow, QDialog {{ background: #fafafa; }}

QLabel#h1 {{ font-size: {TITLE_FONT_PT}pt; font-weight: 700; }}
QLabel#hint {{ color: #6d6d6d; }}
QLabel#warn {{ color: #c62828; font-weight: 700; }}

QPushButton {{
    background: #ffffff; border: 1px solid #c6c6c6; border-radius: 6px;
    padding: 6px 12px; min-height: 22px;
}}
QPushButton:hover {{ background: #eef4fb; border-color: #1565c0; }}
QPushButton:pressed {{ background: #dce9f8; }}
QPushButton:disabled {{ color: #9e9e9e; background: #f3f3f3; }}
QPushButton#primary {{
    background: #1565c0; color: #ffffff; border: 1px solid #10509c; font-weight: 700;
}}
QPushButton#primary:hover {{ background: #1e74d4; }}
QPushButton#danger {{ color: #c62828; }}

QPushButton#filter {{ border-radius: 14px; padding: 5px 14px; background: #f0f0f0; }}
QPushButton#filter:checked {{
    background: #1565c0; color: #ffffff; border-color: #10509c; font-weight: 700;
}}

QLineEdit, QComboBox, QDateTimeEdit, QDateEdit, QTextEdit, QSpinBox, QTimeEdit {{
    background: #ffffff; border: 1px solid #c0c0c0; border-radius: 5px; padding: 5px 7px;
    selection-background-color: #1565c0;
}}
QLineEdit:focus, QComboBox:focus, QDateTimeEdit:focus, QTextEdit:focus,
QSpinBox:focus, QTimeEdit:focus, QDateEdit:focus {{
    border: 2px solid #1565c0; padding: 4px 6px;
}}

QListWidget {{ background: #ffffff; border: 1px solid #dcdcdc; border-radius: 8px; }}
QListWidget::item {{ border-bottom: 1px solid #eeeeee; }}
QListWidget::item:selected {{ background: #e3f0fd; }}

QTableWidget {{ background: #ffffff; gridline-color: #eeeeee; }}
QHeaderView::section {{ background: #f1f1f1; padding: 6px; border: none;
                        border-bottom: 1px solid #d5d5d5; font-weight: 700; }}
QTabWidget::pane {{ border: 1px solid #d5d5d5; border-radius: 6px; background: #ffffff; }}
QTabBar::tab {{ padding: 8px 16px; }}
QTabBar::tab:selected {{ background: #ffffff; font-weight: 700; border-bottom: 3px solid #1565c0; }}

QCheckBox::indicator {{ width: 20px; height: 20px; }}
QScrollBar:vertical {{ width: 12px; background: transparent; }}
QScrollBar::handle:vertical {{ background: #c4c4c4; border-radius: 6px; min-height: 30px; }}
QToolTip {{ background: #333; color: #fff; border: none; padding: 6px; }}
"""

STAT_QSS_TEMPLATE = """
#statCard {{ background: {bg}; border: 2px solid {bar}; border-radius: 10px; }}
#statCard:hover {{ background: {chip}; }}
#statValue {{ font-size: 30pt; font-weight: 800; color: {fg}; }}
#statLabel {{ font-size: 10pt; font-weight: 700; color: {fg}; }}
"""

MINI_QSS = """
QWidget#miniRoot { background: #fffdf3; border: 2px solid #c9a227; border-radius: 8px; }
QLabel#miniTitle { font-size: 11pt; font-weight: 800; color: #6b4e00; }
QLabel#miniMore { color: #6d6d6d; font-size: 9pt; }
"""


def palette(color_key: str) -> dict[str, str]:
    return COLORS.get(color_key, COLORS[Color.NEUTRAL])
