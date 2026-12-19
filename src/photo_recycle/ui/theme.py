"""Neutral dark photography theme stylesheet & formatting helpers."""

from __future__ import annotations

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #1E1E1E;
    color: #E0E0E0;
}
QWidget {
    color: #E0E0E0;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", "Helvetica Neue", sans-serif;
    font-size: 13px;
}
QFrame#PanelSurface, QWidget#FilterBar, QWidget#InspectorPanel {
    background-color: #252526;
    border: 1px solid #333337;
    border-radius: 6px;
}
QPushButton {
    background-color: #323236;
    border: 1px solid #45454A;
    border-radius: 5px;
    padding: 5px 12px;
    color: #E8E8E8;
}
QPushButton:hover {
    background-color: #3E3E44;
    border-color: #5A5A62;
}
QPushButton:pressed {
    background-color: #2A2A2E;
}
QPushButton:disabled {
    color: #707075;
    background-color: #2A2A2C;
    border-color: #353538;
}
QPushButton:checked, QToolButton:checked {
    background-color: #0E639C;
    border-color: #1177BB;
    color: #FFFFFF;
}
QToolButton {
    background-color: #323236;
    border: 1px solid #45454A;
    border-radius: 5px;
    padding: 5px 10px;
    color: #E8E8E8;
}
QToolButton:hover {
    background-color: #3E3E44;
    border-color: #5A5A62;
}
QToolButton:pressed {
    background-color: #2A2A2E;
}
QToolButton:disabled {
    color: #707075;
    background-color: #2A2A2C;
    border-color: #353538;
}
QToolButton::menu-indicator {
    image: none;
    width: 0px;
}
QMenu {
    background-color: #252526;
    border: 1px solid #3E3E44;
    border-radius: 6px;
    padding: 4px;
    color: #E8E8E8;
}
QMenu::item {
    padding: 6px 20px 6px 12px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #0E639C;
    color: #FFFFFF;
}
QMenu::item:disabled {
    color: #707075;
}
QMenu::separator {
    height: 1px;
    background-color: #35353A;
    margin: 4px 6px;
}
QTabWidget#InspectorTabs::pane {
    border: 1px solid #303036;
    border-radius: 5px;
    background-color: #202023;
    top: -1px;
}
QTabWidget#InspectorTabs QTabBar::tab {
    background-color: #2A2A2E;
    border: 1px solid #38383E;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 3px 10px;
    margin-right: 3px;
    font-size: 12px;
    color: #B4B4BC;
}
QTabWidget#InspectorTabs QTabBar::tab:selected {
    background-color: #202023;
    color: #FFFFFF;
    border-top: 2px solid #1177BB;
}
QPushButton#DangerBtn {
    background-color: #8F2424;
    border-color: #B83232;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#DangerBtn:hover {
    background-color: #A82B2B;
}
QPushButton#DangerBtn:disabled {
    background-color: #3D2828;
    border-color: #4A3232;
    color: #887070;
}
QPushButton#PrimaryBtn {
    background-color: #0E639C;
    border-color: #1177BB;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1177BB;
}
QPushButton#KeepBtn {
    background-color: #1E6B3A;
    border-color: #278A4B;
    color: #FFFFFF;
}
QPushButton#KeepBtn:hover {
    background-color: #258046;
}
QLineEdit, QComboBox, QListView, QTableWidget {
    background-color: #1B1B1D;
    border: 1px solid #3C3C42;
    border-radius: 5px;
    padding: 4px 8px;
    selection-background-color: #0E639C;
}
QListView#PhotoGridView, QTreeWidget#FolderTreeWidget {
    background-color: #18181A;
    border: 1px solid #2D2D32;
    border-radius: 6px;
    outline: none;
}
QTreeWidget#FolderTreeWidget::item {
    padding: 4px 2px;
    border-radius: 3px;
}
QTreeWidget#FolderTreeWidget::item:selected {
    background-color: #0E639C;
    color: #FFFFFF;
}
QTreeWidget#FolderTreeWidget::item:hover:!selected {
    background-color: #2A2A30;
}
QProgressBar {
    background-color: #1B1B1D;
    border: 1px solid #3A3A40;
    border-radius: 4px;
    text-align: center;
    min-height: 20px;
    color: #FFFFFF;
    font-weight: 600;
}
QProgressBar::chunk {
    background-color: #1177BB;
    border-radius: 3px;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #3C3C42;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #1177BB;
    border: 1px solid #4CA6E0;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QSplitter::handle {
    background-color: #2E2E32;
    width: 3px;
}
QSplitter::handle:vertical {
    background-color: #2E2E32;
    height: 4px;
}
QStatusBar {
    background-color: #1B1B1D;
    border-top: 1px solid #333337;
    color: #BBBBBF;
}
QScrollBar:vertical {
    background: #1B1B1D;
    width: 10px;
}
QScrollBar::handle:vertical {
    background: #424248;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


def format_bytes(num_bytes: int) -> str:
    """Format byte count to human-readable B / KB / MB / GB / TB."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"
