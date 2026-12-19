"""Tests for Windows/cross-platform native UI adapters in ui/win_native.py."""

from __future__ import annotations

import ast
from pathlib import Path
import sys

from PySide6.QtWidgets import QWidget
import pytest

from photo_recycle.core.win_fs import to_shell_path
from photo_recycle.ui import win_native


def test_platform_text_helpers_win_and_mac() -> None:
    assert win_native.primary_modifier_name(platform_override="win32") == "Ctrl"
    assert win_native.primary_modifier_name(platform_override="darwin") == "Cmd"
    assert win_native.primary_modifier_name(platform_override="linux") == "Ctrl"

    assert win_native.system_trash_name(platform_override="win32") == "回收站"
    assert win_native.system_trash_name(platform_override="darwin") == "废纸篓"
    assert win_native.system_trash_name(platform_override="linux") == "回收站"

    assert win_native.file_manager_name(platform_override="win32") == "资源管理器"
    assert win_native.file_manager_name(platform_override="darwin") == "访达"
    assert win_native.file_manager_name(platform_override="linux") == "文件管理器"

    # Verify no top-level runtime PySide6 or Win32 imports exist in win_native.py
    source_path = Path(win_native.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
            assert not any(name.startswith("PySide6") or name == "ctypes" for name in names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("PySide6")
            assert node.module != "ctypes"


def test_apply_dark_title_bar_safe_on_qwidget(
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()

    result = win_native.apply_dark_title_bar(widget)
    assert isinstance(result, bool)

    monkeypatch.setattr(sys, "platform", "darwin")
    assert win_native.apply_dark_title_bar(widget) is False


def test_reveal_in_file_manager_builds_windows_explorer_select_args(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_popen(args: list[str], *a, **kw):
        calls.append(args)
        return None

    monkeypatch.setattr(win_native.subprocess, "Popen", fake_popen)

    photo_dir = tmp_path / "album"
    photo_dir.mkdir()
    photo_file = photo_dir / "IMG_0001.JPG"
    photo_file.write_bytes(b"data")

    # 1. Existing file on Windows -> explorer /select,<shell_path> (no space, no \\?\)
    assert win_native.reveal_in_file_manager(photo_file, platform_override="win32") is True
    expected_file = to_shell_path(photo_file, platform_override="win32")
    assert calls[-1] == ["explorer", f"/select,{expected_file}"]
    assert not calls[-1][1].startswith("/select, ")
    assert "\\\\?\\" not in calls[-1][1]

    # 2. Existing directory on Windows -> explorer <shell_path>
    assert win_native.reveal_in_file_manager(photo_dir, platform_override="win32") is True
    expected_dir = to_shell_path(photo_dir, platform_override="win32")
    assert calls[-1] == ["explorer", expected_dir]
    assert "\\\\?\\" not in calls[-1][1]

    # 3. Extended \\?\ path on real Windows still strips \\?\ for explorer
    if sys.platform == "win32":
        ext_path = f"\\\\?\\{expected_file}"
        assert win_native.reveal_in_file_manager(ext_path, platform_override="win32") is True
        assert calls[-1] == ["explorer", f"/select,{expected_file}"]
        assert "\\\\?\\" not in calls[-1][1]

    # 4. Non-existent nested path falls back to nearest existing parent directory
    missing = photo_dir / "missing" / "deep" / "ghost.jpg"
    assert win_native.reveal_in_file_manager(missing, platform_override="win32") is True
    assert calls[-1] == ["explorer", expected_dir]

    # 5. macOS and Linux command construction
    assert win_native.reveal_in_file_manager(photo_file, platform_override="darwin") is True
    assert calls[-1] == ["open", "-R", str(photo_file)]
    assert win_native.reveal_in_file_manager(photo_dir, platform_override="darwin") is True
    assert calls[-1] == ["open", str(photo_dir)]
    assert win_native.reveal_in_file_manager(photo_file, platform_override="linux") is True
    assert calls[-1] == ["xdg-open", str(photo_dir)]

    # 6. OSError from Popen returns False
    def failing_popen(args: list[str], *a, **kw):
        raise OSError("explorer not found")

    monkeypatch.setattr(win_native.subprocess, "Popen", failing_popen)
    assert win_native.reveal_in_file_manager(photo_file, platform_override="win32") is False


def test_dark_stylesheet_uses_windows_fonts_and_no_apple_system() -> None:
    from photo_recycle.ui.theme import (
        DARK_STYLESHEET,
        build_dark_stylesheet,
        format_bytes,
        get_ui_font_family,
    )

    assert '"Microsoft YaHei UI"' in get_ui_font_family(platform_override="win32")
    assert '"PingFang SC"' in get_ui_font_family(platform_override="darwin")
    assert '"Noto Sans CJK SC"' in get_ui_font_family(platform_override="linux")

    win_qss = build_dark_stylesheet(platform_override="win32")
    mac_qss = build_dark_stylesheet(platform_override="darwin")
    linux_qss = build_dark_stylesheet(platform_override="linux")

    assert '"Microsoft YaHei UI"' in win_qss
    assert '"PingFang SC"' in mac_qss
    assert '"Noto Sans CJK SC"' in linux_qss

    for qss in (win_qss, mac_qss, linux_qss, DARK_STYLESHEET):
        assert "-apple-system" not in qss
        assert "BlinkMacSystemFont" not in qss

    for selector in (
        "QToolTip",
        "QComboBox QAbstractItemView",
        "QHeaderView::section",
        "QTableWidget",
        "QCheckBox::indicator",
        "QRadioButton::indicator",
        "QScrollBar:horizontal",
        "PrimaryBtn",
        "DangerBtn",
        "KeepBtn",
        "PhotoGridView",
        "FolderTreeWidget",
        "FilterBar",
        "InspectorPanel",
        "InspectorTabs",
    ):
        assert selector in win_qss, f"Missing selector in QSS: {selector}"

    assert format_bytes(1024) == "1.0 KB"


def test_dark_palette_and_fusion_style_applied(qapp) -> None:
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QStyleFactory

    from photo_recycle import main as app_main
    from photo_recycle.ui.theme import build_dark_palette

    palette = build_dark_palette()
    assert palette.color(QPalette.ColorRole.Window).name().upper() == "#1E1E1E"
    assert palette.color(QPalette.ColorRole.WindowText).name().upper() == "#E0E0E0"
    assert palette.color(QPalette.ColorRole.Base).name().upper() == "#1B1B1D"
    assert palette.color(QPalette.ColorRole.AlternateBase).name().upper() == "#252526"
    assert palette.color(QPalette.ColorRole.ToolTipBase).name().upper() == "#2B2B30"
    assert palette.color(QPalette.ColorRole.ToolTipText).name().upper() == "#ECECF0"
    assert palette.color(QPalette.ColorRole.Text).name().upper() == "#E0E0E0"
    assert palette.color(QPalette.ColorRole.Button).name().upper() == "#323236"
    assert palette.color(QPalette.ColorRole.ButtonText).name().upper() == "#E8E8E8"
    assert palette.color(QPalette.ColorRole.Highlight).name().upper() == "#0E639C"
    assert palette.color(QPalette.ColorRole.HighlightedText).name().upper() == "#FFFFFF"

    # Verify Fusion style can be instantiated locally without mutating global qapp style/palette
    prev_style = qapp.style().objectName()
    fusion = QStyleFactory.create("Fusion")
    assert fusion is not None
    assert fusion.objectName().lower() == "fusion"
    assert qapp.style().objectName() == prev_style

    # Verify main.py guards: PassThrough under win32 before QApplication(), Fusion under != darwin
    main_source = Path(app_main.__file__).read_text(encoding="utf-8")
    tree = ast.parse(main_source, filename=str(app_main.__file__))
    main_fn = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    assert main_source.index("PassThrough") < main_source.index("QApplication(sys.argv)")

    win32_if_blocks = [
        node
        for node in ast.walk(main_fn)
        if isinstance(node, ast.If)
        and "win32" in ast.unparse(node.test)
        and "PassThrough" in ast.unparse(node)
    ]
    assert win32_if_blocks, "PassThrough must be guarded by if sys.platform == 'win32':"

    non_darwin_if_blocks = [
        node
        for node in ast.walk(main_fn)
        if isinstance(node, ast.If)
        and "darwin" in ast.unparse(node.test)
        and "!=" in ast.unparse(node.test)
        and "Fusion" in ast.unparse(node)
        and "build_dark_palette" in ast.unparse(node)
    ]
    assert non_darwin_if_blocks, "Fusion + build_dark_palette must be guarded by if sys.platform != 'darwin':"


def test_photo_delegate_uses_pixel_size_fonts_and_paints_cleanly(qapp) -> None:
    from PySide6.QtCore import QModelIndex, QRect, QSize
    from PySide6.QtGui import QColor, QPainter, QPixmap
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

    from photo_recycle.models.types import DefectFlag, PhotoRecord, ReviewStatus
    from photo_recycle.ui import compare_dialog, main_window, photo_delegate
    from photo_recycle.ui.photo_delegate import CARD_HEIGHT, CARD_WIDTH, PhotoCardDelegate
    from photo_recycle.ui.photo_model import PhotoRecordRole, ThumbnailRole

    delegate_src = Path(photo_delegate.__file__).read_text(encoding="utf-8")
    assert "setPointSize(" not in delegate_src
    assert "setPixelSize(11)" in delegate_src
    assert "setPixelSize(10)" in delegate_src
    assert "setPixelSize(12)" in delegate_src

    for mod in (compare_dialog, main_window):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "📌" not in src
        assert "⚔️" not in src

    rec = PhotoRecord(
        id=1,
        root_id=1,
        path="D:/photos/IMG_0001.CR3",
        dir_path="D:/photos",
        filename="IMG_0001_VERY_LONG_FILENAME.CR3",
        stem="IMG_0001_VERY_LONG_FILENAME",
        ext=".cr3",
        is_raw=True,
        file_size=24_000_000,
        mtime_ns=0,
        capture_ts=0.0,
        width=6000,
        height=4000,
        quality_score=72.5,
        defect_flags=int(DefectFlag.BLURRY | DefectFlag.OVEREXPOSED),
        is_burst_best=True,
        rating=4,
        review_status=ReviewStatus.UNREVIEWED,
        paired_path="D:/photos/IMG_0001.JPG",
        sidecars=["D:/photos/IMG_0001.XMP"],
    )

    thumb = QPixmap(160, 120)
    thumb.fill(QColor("#336699"))

    class _FakeIndex:
        def row(self) -> int:
            return 0

        def data(self, role: int):
            if role == PhotoRecordRole:
                return rec
            if role == ThumbnailRole:
                return self._thumb
            return None

        def __init__(self, pm: QPixmap | None) -> None:
            self._thumb = pm

    delegate = PhotoCardDelegate()
    opt = QStyleOptionViewItem()
    opt.rect = QRect(0, 0, CARD_WIDTH, CARD_HEIGHT)
    opt.state = QStyle.StateFlag.State_Selected
    assert delegate.sizeHint(opt, QModelIndex()) == QSize(CARD_WIDTH, CARD_HEIGHT)

    # Paint with thumbnail + badges + stars + selected state
    canvas = QPixmap(CARD_WIDTH, CARD_HEIGHT)
    canvas.fill(QColor("#1E1E1E"))
    painter = QPainter(canvas)
    try:
        delegate.paint(painter, opt, _FakeIndex(thumb))
    finally:
        painter.end()
    assert not canvas.isNull()

    # Paint placeholder ("加载中…") branch without thumbnail
    canvas_loading = QPixmap(CARD_WIDTH, CARD_HEIGHT)
    canvas_loading.fill(QColor("#1E1E1E"))
    painter2 = QPainter(canvas_loading)
    try:
        delegate.paint(painter2, opt, _FakeIndex(None))
    finally:
        painter2.end()
    assert not canvas_loading.isNull()


def test_folder_tree_and_delete_dialog_use_windows_terminology(
    qtbot,
    db_and_cache,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from photo_recycle.ui.delete_dialog import DeleteConfirmDialog
    from photo_recycle.ui.folder_tree import FolderTreePanel

    db, _cache = db_and_cache

    monkeypatch.setattr(win_native.sys, "platform", "win32")
    folder_panel = FolderTreePanel()
    qtbot.addWidget(folder_panel)
    assert "Ctrl" in folder_panel.lbl_hint.text()
    assert "Cmd" not in folder_panel.lbl_hint.text()
    assert "Ctrl" in folder_panel.btn_batch_analyze.toolTip()
    assert "Cmd" not in folder_panel.btn_batch_analyze.toolTip()

    delete_dlg = DeleteConfirmDialog(db, [])
    qtbot.addWidget(delete_dlg)
    assert "回收站" in delete_dlg.radio_trash.text()
    assert "废纸篓" not in delete_dlg.radio_trash.text()
    assert "回收站" in delete_dlg.chk_confirm_perm.text()
    assert "废纸篓" not in delete_dlg.chk_confirm_perm.text()
    delete_dlg.close()

    monkeypatch.setattr(win_native.sys, "platform", "darwin")
    mac_folder_panel = FolderTreePanel()
    qtbot.addWidget(mac_folder_panel)
    assert "Cmd" in mac_folder_panel.lbl_hint.text()
    assert "Ctrl" not in mac_folder_panel.lbl_hint.text()

    mac_delete_dlg = DeleteConfirmDialog(db, [])
    qtbot.addWidget(mac_delete_dlg)
    assert "废纸篓" in mac_delete_dlg.radio_trash.text()
    assert "回收站" not in mac_delete_dlg.radio_trash.text()
    mac_delete_dlg.close()


def test_main_window_accepts_folder_drop(
    qtbot,
    db_and_cache,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    from photo_recycle.ui.main_window import MainWindow

    db, cache = db_and_cache
    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    assert win.acceptDrops() is True

    photo_dir = tmp_path / "dropped_album"
    photo_dir.mkdir()
    plain_file = tmp_path / "photo.jpg"
    plain_file.write_bytes(b"img")

    opened: list[Path] = []
    monkeypatch.setattr(win, "open_root_folder", lambda p: opened.append(Path(p)))

    def _make_drag_enter(mime: QMimeData) -> QDragEnterEvent:
        return QDragEnterEvent(
            QPointF(10.0, 10.0).toPoint(),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

    def _make_drop(mime: QMimeData) -> QDropEvent:
        return QDropEvent(
            QPointF(10.0, 10.0),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

    # Plain file -> ignored
    file_mime = QMimeData()
    file_mime.setUrls([QUrl.fromLocalFile(str(plain_file))])
    ev_file = _make_drag_enter(file_mime)
    win.dragEnterEvent(ev_file)
    assert ev_file.isAccepted() is False

    ev_drop_file = _make_drop(file_mime)
    win.dropEvent(ev_drop_file)
    assert ev_drop_file.isAccepted() is False
    assert opened == []

    # Remote URL -> ignored
    url_mime = QMimeData()
    url_mime.setUrls([QUrl("https://example.com/photos")])
    ev_url = _make_drag_enter(url_mime)
    win.dragEnterEvent(ev_url)
    assert ev_url.isAccepted() is False

    # Text only -> ignored
    text_mime = QMimeData()
    text_mime.setText(str(photo_dir))
    ev_text = _make_drag_enter(text_mime)
    win.dragEnterEvent(ev_text)
    assert ev_text.isAccepted() is False

    # Local directory -> accepted and triggers open_root_folder
    dir_mime = QMimeData()
    dir_mime.setUrls([QUrl.fromLocalFile(str(photo_dir))])
    ev_dir = _make_drag_enter(dir_mime)
    win.dragEnterEvent(ev_dir)
    assert ev_dir.isAccepted() is True

    ev_drop_dir = _make_drop(dir_mime)
    win.dropEvent(ev_drop_dir)
    assert ev_drop_dir.isAccepted() is True
    assert opened == [photo_dir]
    win.close()


def test_inspector_cancel_pending_loads_clears_inflight(
    qtbot,
    db_and_cache,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from photo_recycle.models.types import PhotoRecord, ReviewStatus
    from photo_recycle.ui import main_window
    from photo_recycle.ui.inspector_panel import InspectorPanel

    db, cache = db_and_cache
    p1 = tmp_path / "a.jpg"
    p2 = tmp_path / "b.jpg"
    p1.write_bytes(b"a")
    p2.write_bytes(b"b")

    rec1 = PhotoRecord(
        id=1,
        root_id=1,
        path=str(p1),
        dir_path=str(tmp_path),
        filename="a.jpg",
        stem="a",
        ext=".jpg",
        is_raw=False,
        file_size=1024,
        mtime_ns=0,
        capture_ts=0.0,
        width=100,
        height=100,
        review_status=ReviewStatus.REJECT,
    )
    rec2 = PhotoRecord(
        id=2,
        root_id=1,
        path=str(p2),
        dir_path=str(tmp_path),
        filename="b.jpg",
        stem="b",
        ext=".jpg",
        is_raw=False,
        file_size=1024,
        mtime_ns=0,
        capture_ts=0.0,
        width=100,
        height=100,
        review_status=ReviewStatus.UNREVIEWED,
    )

    panel = InspectorPanel(cache)
    qtbot.addWidget(panel)
    panel.show_photo(rec1, position=1, total=2)
    assert panel._full_res_timer.isActive() is True
    assert panel._pending_req is not None
    req_before = panel._req_id

    panel.cancel_pending_loads()
    assert panel._full_res_timer.isActive() is False
    assert panel._pending_req is None
    assert panel._req_id > req_before
    assert panel._shutdown_event.is_set() is False

    # Panel remains reusable for subsequent show_photo() calls
    panel.show_photo(rec2, position=2, total=2)
    assert panel._full_res_timer.isActive() is True
    assert panel._pending_req is not None
    assert panel._req_id > req_before + 1
    panel.shutdown()

    # MainWindow cleanup dialogs must call cancel_pending_loads before opening DeleteConfirmDialog
    win = main_window.MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    events: list[str] = []

    monkeypatch.setattr(win.inspector, "cancel_pending_loads", lambda: events.append("cancel"))

    class _DummyDeleteDialog:
        class DialogCode:
            Accepted = 1

        def __init__(self, *args, **kwargs) -> None:
            events.append("dialog")
            self.result = None

        def exec(self) -> int:
            return 0

    monkeypatch.setattr(main_window, "DeleteConfirmDialog", _DummyDeleteDialog)
    monkeypatch.setattr(win.db, "get_rejected_photo_ids", lambda *a, **kw: [1])
    monkeypatch.setattr(win.db, "get_non_kept_photo_ids", lambda *a, **kw: [1])
    monkeypatch.setattr(
        win.db,
        "get_category_counts",
        lambda *a, **kw: {"keep": 1, "reject": 1, "all": 1},
    )

    win._on_open_cleanup_dialog()
    assert events == ["cancel", "dialog"]

    events.clear()
    win._on_open_cleanup_non_kept_dialog()
    assert events == ["cancel", "dialog"]
    win.close()


def test_folder_tree_and_grid_copy_path_to_clipboard(
    qtbot,
    db_and_cache,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QMenu

    from photo_recycle.models.types import PhotoRecord, ReviewStatus, VolumeInfo
    from photo_recycle.ui import folder_tree, main_window
    from photo_recycle.ui.folder_tree import FolderTreePanel
    from photo_recycle.ui.main_window import MainWindow

    db, cache = db_and_cache
    root_dir = tmp_path / "root"
    sub_dir = root_dir / "day1"
    sub_dir.mkdir(parents=True)
    img_path = sub_dir / "IMG_0100.JPG"
    img_path.write_bytes(b"jpgdata")

    captured_menus: list[QMenu] = []

    class _SpyMenu(QMenu):
        def exec(self, *args, **kwargs):
            captured_menus.append(self)
            return None

    monkeypatch.setattr(folder_tree, "QMenu", _SpyMenu)
    monkeypatch.setattr(main_window, "QMenu", _SpyMenu)

    # 1. FolderTreePanel single-folder context menu
    folder_panel = FolderTreePanel()
    qtbot.addWidget(folder_panel)
    folder_panel.set_root_path(root_dir, select_root=False)
    selected = folder_panel.select_folders_by_paths([sub_dir])
    assert selected == [sub_dir.resolve()]

    captured_menus.clear()
    folder_panel._on_context_menu(QPoint(-10, -10))
    assert len(captured_menus) == 1
    tree_actions = {act.text(): act for act in captured_menus[0].actions() if not act.isSeparator()}
    expected_open_label = f"在{win_native.file_manager_name()}中打开"
    assert expected_open_label in tree_actions
    assert "复制文件夹路径" in tree_actions

    tree_actions["复制文件夹路径"].trigger()
    cb = QApplication.clipboard()
    assert cb is not None
    assert cb.text() == str(sub_dir.resolve())

    # 2. MainWindow grid context menu
    win = MainWindow(db=db, thumb_cache=cache)
    qtbot.addWidget(win)
    root_id = db.get_or_create_root(
        str(root_dir.resolve()),
        VolumeInfo(
            mount_point=str(tmp_path),
            fs_type="ntfs",
            is_network=False,
            supports_trash=True,
            recommended_workers=4,
        ),
    )
    rec = PhotoRecord(
        id=1,
        root_id=root_id,
        path=str(img_path.resolve()),
        dir_path=str(sub_dir.resolve()),
        filename=img_path.name,
        stem=img_path.stem,
        ext=".jpg",
        is_raw=False,
        file_size=len(b"jpgdata"),
        mtime_ns=0,
        capture_ts=0.0,
        width=100,
        height=100,
        review_status=ReviewStatus.UNREVIEWED,
    )
    win.model.set_records([rec])
    win.grid_view.select_single_row(0)

    captured_menus.clear()
    win._on_grid_context_menu(QPoint(5, 5))
    assert len(captured_menus) == 1
    grid_actions = {act.text(): act for act in captured_menus[0].actions() if not act.isSeparator()}
    expected_reveal_label = f"在{win_native.file_manager_name()}中显示"
    assert expected_reveal_label in grid_actions
    assert "复制文件路径" in grid_actions

    grid_actions["复制文件路径"].trigger()
    assert cb.text() == rec.path
    win.close()
