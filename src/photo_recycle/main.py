"""Application entry point for PhotoRecycle."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from photo_recycle import __app_name__, __version__
from photo_recycle.config import resolve_bundled_resource
from photo_recycle.ui.main_window import MainWindow
from photo_recycle.ui.theme import DARK_STYLESHEET, build_dark_palette


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args or "-V" in args:
        if sys.stdout is not None:
            try:
                print(f"{__app_name__} {__version__}", flush=True)
            except (OSError, ValueError):
                pass
        return 0
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PhotoRecycle.App")
        except Exception:
            pass
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    app = QApplication([sys.argv[0], *args])
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    if sys.platform != "darwin":
        app.setStyle("Fusion")
        app.setPalette(build_dark_palette())
    app.setStyleSheet(DARK_STYLESHEET)

    for icon_name in ("icon.ico", "icon.png"):
        icon_path = resolve_bundled_resource("assets", icon_name)
        if icon_path.is_file():
            app.setWindowIcon(QIcon(str(icon_path)))
            break

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
