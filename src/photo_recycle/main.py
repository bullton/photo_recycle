"""Application entry point for PhotoRecycle."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from photo_recycle.ui.main_window import MainWindow
from photo_recycle.ui.theme import DARK_STYLESHEET


def main() -> int:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PhotoRecycle.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("PhotoRecycle")
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
