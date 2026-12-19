"""Neutral dark photography theme stylesheet & formatting helpers."""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QPalette


def get_ui_font_family(platform_override: str | None = None) -> str:
    """
    Return platform-specific Qt font-family CSS list (without browser-only -apple-system/BlinkMacSystemFont):
    - win32: '"Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", sans-serif'
    - darwin: '"PingFang SC", "Helvetica Neue", sans-serif'
    - other: '"Noto Sans CJK SC", "DejaVu Sans", sans-serif'
    """
    plat = sys.platform if platform_override is None else platform_override
    if plat == "win32":
        return '"Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", sans-serif'
    if plat == "darwin":
        return '"PingFang SC", "Helvetica Neue", sans-serif'
    return '"Noto Sans CJK SC", "DejaVu Sans", sans-serif'


def build_dark_stylesheet(platform_override: str | None = None) -> str:
    """Build complete neutral dark QSS with platform font stack and Fusion-complete control rules."""
    font_family = get_ui_font_family(platform_override)
    return f"""
QMainWindow, QDialog {{
    background-color: #1E1E1E;
    color: #E0E0E0;
}}
QWidget {{
    color: #E0E0E0;
    font-family: {font_family};
    font-size: 13px;
}}
QToolTip {{
    background-color: #2B2B30;
    color: #ECECF0;
    border: 1px solid #45454A;
    padding: 4px 6px;
}}
QFrame#PanelSurface, QWidget#FilterBar, QWidget#InspectorPanel {{
    background-color: #252526;
    border: 1px solid #333337;
    border-radius: 6px;
}}
QPushButton {{
    background-color: #323236;
    border: 1px solid #45454A;
    border-radius: 5px;
    padding: 5px 12px;
    color: #E8E8E8;
}}
QPushButton:hover {{
    background-color: #3E3E44;
    border-color: #5A5A62;
}}
QPushButton:pressed {{
    background-color: #2A2A2E;
}}
QPushButton:disabled {{
    color: #707075;
    background-color: #2A2A2C;
    border-color: #353538;
}}
QPushButton:checked, QToolButton:checked {{
    background-color: #0E639C;
    border-color: #1177BB;
    color: #FFFFFF;
}}
QToolButton {{
    background-color: #323236;
    border: 1px solid #45454A;
    border-radius: 5px;
    padding: 5px 10px;
    color: #E8E8E8;
}}
QToolButton:hover {{
    background-color: #3E3E44;
    border-color: #5A5A62;
}}
QToolButton:pressed {{
    background-color: #2A2A2E;
}}
QToolButton:disabled {{
    color: #707075;
    background-color: #2A2A2C;
    border-color: #353538;
}}
QToolButton::menu-indicator {{
    image: none;
    width: 0px;
}}
QMenu {{
    background-color: #252526;
    border: 1px solid #3E3E44;
    border-radius: 6px;
    padding: 4px;
    color: #E8E8E8;
}}
QMenu::item {{
    padding: 6px 20px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: #0E639C;
    color: #FFFFFF;
}}
QMenu::item:disabled {{
    color: #707075;
}}
QMenu::separator {{
    height: 1px;
    background-color: #35353A;
    margin: 4px 6px;
}}
QTabWidget#InspectorTabs::pane {{
    border: 1px solid #303036;
    border-radius: 5px;
    background-color: #202023;
    top: -1px;
}}
QTabWidget#InspectorTabs QTabBar::tab {{
    background-color: #2A2A2E;
    border: 1px solid #38383E;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 3px 10px;
    margin-right: 3px;
    font-size: 12px;
    color: #B4B4BC;
}}
QTabWidget#InspectorTabs QTabBar::tab:selected {{
    background-color: #202023;
    color: #FFFFFF;
    border-top: 2px solid #1177BB;
}}
QPushButton#DangerBtn {{
    background-color: #8F2424;
    border-color: #B83232;
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton#DangerBtn:hover {{
    background-color: #A82B2B;
}}
QPushButton#DangerBtn:disabled {{
    background-color: #3D2828;
    border-color: #4A3232;
    color: #887070;
}}
QPushButton#PrimaryBtn {{
    background-color: #0E639C;
    border-color: #1177BB;
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton#PrimaryBtn:hover {{
    background-color: #1177BB;
}}
QPushButton#KeepBtn {{
    background-color: #1E6B3A;
    border-color: #278A4B;
    color: #FFFFFF;
}}
QPushButton#KeepBtn:hover {{
    background-color: #258046;
}}
QLineEdit, QComboBox, QListView, QTableWidget {{
    background-color: #1B1B1D;
    border: 1px solid #3C3C42;
    border-radius: 5px;
    padding: 4px 8px;
    selection-background-color: #0E639C;
}}
QComboBox QAbstractItemView {{
    background-color: #252526;
    color: #E0E0E0;
    border: 1px solid #3E3E44;
    selection-background-color: #0E639C;
    selection-color: #FFFFFF;
    outline: none;
}}
QTableWidget {{
    gridline-color: #2E2E32;
    alternate-background-color: #222225;
}}
QTableWidget::item {{
    padding: 4px 6px;
    color: #E0E0E0;
}}
QTableWidget::item:selected {{
    background-color: #0E639C;
    color: #FFFFFF;
}}
QHeaderView::section {{
    background-color: #2A2A2E;
    color: #D4D4D8;
    border: none;
    border-right: 1px solid #38383E;
    border-bottom: 1px solid #38383E;
    padding: 5px 8px;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px;
    height: 15px;
    background-color: #1B1B1D;
    border: 1px solid #55555E;
}}
QCheckBox::indicator {{
    border-radius: 3px;
}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: #1177BB;
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: #0E639C;
    border-color: #1177BB;
}}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    background-color: #262629;
    border-color: #3A3A40;
}}
QListView#PhotoGridView, QTreeWidget#FolderTreeWidget {{
    background-color: #18181A;
    border: 1px solid #2D2D32;
    border-radius: 6px;
    outline: none;
}}
QTreeWidget#FolderTreeWidget::item {{
    padding: 4px 2px;
    border-radius: 3px;
}}
QTreeWidget#FolderTreeWidget::item:selected {{
    background-color: #0E639C;
    color: #FFFFFF;
}}
QTreeWidget#FolderTreeWidget::item:hover:!selected {{
    background-color: #2A2A30;
}}
QProgressBar {{
    background-color: #1B1B1D;
    border: 1px solid #3A3A40;
    border-radius: 4px;
    text-align: center;
    min-height: 20px;
    color: #FFFFFF;
    font-weight: 600;
}}
QProgressBar::chunk {{
    background-color: #1177BB;
    border-radius: 3px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: #3C3C42;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: #1177BB;
    border: 1px solid #4CA6E0;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QSplitter::handle {{
    background-color: #2E2E32;
    width: 3px;
}}
QSplitter::handle:vertical {{
    background-color: #2E2E32;
    height: 4px;
}}
QStatusBar {{
    background-color: #1B1B1D;
    border-top: 1px solid #333337;
    color: #BBBBBF;
}}
QScrollBar:vertical {{
    background: #1B1B1D;
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background: #424248;
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: #1B1B1D;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: #424248;
    border-radius: 5px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
"""


DARK_STYLESHEET: str = build_dark_stylesheet()


def build_dark_palette() -> QPalette:
    """Build consistent dark QPalette for Fusion style on Windows/Linux."""
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#1E1E1E"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#E0E0E0"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#1B1B1D"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#252526"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#2B2B30"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#ECECF0"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#E0E0E0"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#323236"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#E8E8E8"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0E639C"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))

    disabled_text = QColor("#707075")
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_text)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_text)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_text)
    return palette


def format_bytes(num_bytes: int) -> str:
    """Format byte count to human-readable B / KB / MB / GB / TB."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"
