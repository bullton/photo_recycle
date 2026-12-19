# REV-08：US-08 独立质量审查报告

- **Review ID**：`REV-08`
- **关联 Story**：`US-08`（Spec：[US-08.md](../specs/US-08.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及代码/测试文件清单（共 7 个，完全匹配 Spec 计划清单；另 `.scrum/sprint-board.md` 为协调者看板状态更新）：
  - `src/photo_recycle/ui/theme.py`
  - `src/photo_recycle/main.py`
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/ui/delete_dialog.py`
  - `src/photo_recycle/ui/compare_dialog.py`
  - `src/photo_recycle/ui/burst_compare.py`
  - `tests/test_win_ui.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `build_dark_stylesheet(platform_override="win32")` 包含 `"Microsoft YaHei UI"`、`QToolTip`、`QComboBox QAbstractItemView`、`QHeaderView::section`、`QCheckBox::indicator`、`QScrollBar:horizontal`，且全平台输出均不含 `-apple-system` 或 `BlinkMacSystemFont` | diff 审阅 + 单测执行 | `PASS` | `src/photo_recycle/ui/theme.py:L10-L313`；`get_ui_font_family` 与 `build_dark_stylesheet` 均支持位置/关键字 `platform_override`，三端字体栈准确、全部既有 `objectName` 选择器与 `format_bytes()` 完整保留、QSS 58 对大括号完全配平；`test_dark_stylesheet_uses_windows_fonts_and_no_apple_system` 通过 |
| AC-2 | `build_dark_palette()` 返回深色调色板（`Window == #1E1E1E`、`Base == #1B1B1D`、`Highlight == #0E639C` 等）；`main.py` 在 `win32` 设 `PassThrough`、非 `darwin` 设 `Fusion` + 深色调色板，macOS 不切换 `Fusion` | diff 审阅 + 单测执行 | `PASS` | `theme.py:L316-L335` 覆盖全部 11 项常规色值与 Disabled 文本色值；`main.py:L17-L39` 严格在 `if sys.platform == "win32":` 内且位于 `QApplication(sys.argv)` 前设置 `PassThrough`，严格在 `if sys.platform != "darwin":` 内调用 `setStyle("Fusion")` 与 `setPalette(build_dark_palette())`，并安全检测 `icon.ico`/`icon.png` 存在性；主窗口与 4 个核心弹窗（`MainWindow`、`DeleteConfirmDialog`、`QuarantineManagerDialog`、`PhotoCompareDialog`、`BurstCompareDialog`）均通过一次性 `_dark_title_bar_applied` 标志在 `showEvent` 中调用 `super().showEvent(event)` 与 `apply_dark_title_bar(self)`；`test_dark_palette_and_fusion_style_applied` 通过 |
| AC-3 | 在 `tests/test_win_ui.py` 中新增 `test_dark_stylesheet_uses_windows_fonts_and_no_apple_system` 与 `test_dark_palette_and_fusion_style_applied` 且全部通过 | 单测执行 + 代码审阅 | `PASS` | `tests/test_win_ui.py:L114-L215`；两个测试均支持 Windows/macOS/Linux 跨平台运行，使用局部 `QStyleFactory.create("Fusion")` 验证且不污染全局 `qapp` 风格与调色板 |
| AC-4 | 执行 Spec 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节（验收命令 7/7 通过，全量回归 67/67 通过，退出码均为 `0`） |

## 2. 自动化测试执行记录

```powershell
# Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_ui_model.py tests/test_win_ui.py -v
```

- **退出码**：`0`
- **测试统计**：`7 passed, 0 failed, 0 skipped`（耗时 `5.39s`）

附加回归验证：

```powershell
# 全量测试套件回归（PowerShell 5.1）
uv run --python 3.12 pytest -v
```

- **退出码**：`0`
- **测试统计**：`67 passed, 0 failed, 0 skipped`（耗时 `36.70s`）

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际 `git diff` 代码与测试改动严格限定在 `US-08` 计划的 7 个文件内，无无关或未追踪文件。
- [x] **禁止触碰**：未强制 macOS 切换 `Fusion`；未修改任何既有控件 `objectName`；未修改窗口布局、业务逻辑、快捷键或文案；保留模块级 `DARK_STYLESHEET` 与 `format_bytes()`。
- [x] **无顺手重构**：4 个窗口/弹窗文件仅最小化增补 `QShowEvent`/`apply_dark_title_bar` 导入、`_dark_title_bar_applied` 标志与 6 行 `showEvent` 方法，无无关格式化或重写。
- [x] **跨平台隔离**：`PassThrough` 与 `SetCurrentProcessExplicitAppUserModelID` 均位于 `if sys.platform == "win32":` 内；`Fusion` + `build_dark_palette()` 严格位于 `if sys.platform != "darwin":` 内；全仓库检索确认所有导入 `theme.py` 的模块均为 Qt UI 模块，`theme.py` 顶层导入 `PySide6.QtGui` 不破坏任何非 Qt 模块。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心数据契约或 `pyproject.toml` 依赖。
- [x] **错误处理**：缺失 `assets/icon.ico` 与 `assets/icon.png` 时安全静默跳过；`apply_dark_title_bar` 内部具备非 Windows 短路与异常保护。

## 4. 缺陷清单（Defects）

无缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-08: Review → PO Acceptance`（全部 AC 与跨平台红线通过，零缺陷，可进入下一步收敛/提交或等待 PO 里程碑验收）
- **给 PO 的人工验证建议（若 PASS）**：
  - 在 Windows 10/11 上运行 `uv run --python 3.12 python -m photo_recycle`，确认主窗口及删除确认、隔离区管理、PK 对比、连拍对比 4 个弹窗均呈现暗色标题栏，且下拉框列表、ToolTip、表格表头、复选框/单选框及水平滚动条在深色主题下无白底黑字异常。
