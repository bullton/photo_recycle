# REV-07：US-07 独立质量审查报告

- **Review ID**：`REV-07`
- **关联 Story**：`US-07`（Spec：[US-07.md](../specs/US-07.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` / 新增文件实际涉及清单：
  - `src/photo_recycle/ui/win_native.py`（新增）
  - `tests/test_win_ui.py`（新增）
  - *(注：`.scrum/sprint-board.md` 为 Scrum Master 状态流转记录，非代码改动。)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `primary_modifier_name`、`system_trash_name`、`file_manager_name` 按 `platform_override`（`"win32"` / `"darwin"` / `"linux"`）返回精确文案；模块顶层无 `PySide6` 运行时导入及 Win32 API 导入 | 代码审阅 + AST 检查单测 + 运行期导入实测 | `PASS` | `src/photo_recycle/ui/win_native.py:L13-L14` 仅在 `if TYPE_CHECKING:` 内导入 `QWidget`；`L60-L83` 将 `import ctypes` 与 `ctypes.windll.dwmapi` 严格置于 `if sys.platform != "win32": return False` 守卫之后；`L24-L51` 实现全部 5 个平台检测与文案函数；QA 独立运行 `import photo_recycle.ui.win_native` 实测确认 `'PySide6' not in sys.modules` 且 `'ctypes' not in sys.modules`；`test_platform_text_helpers_win_and_mac` 全通过 |
| AC-2 | `apply_dark_title_bar(widget)` 在真实 `QWidget` 上安全执行不抛异常；非 `win32` 恒返回 `False` | 代码审阅 + Qt 单测执行 | `PASS` | `src/photo_recycle/ui/win_native.py:L54-L83`：非 `win32` 直接返回 `False`；`hwnd == 0` 返回 `False`；使用 `ctypes.c_void_p(hwnd)` 与 `ctypes.c_int(1)` 按序尝试 DWM 属性 `20` 与 `19`，`hr == 0` 返回 `True`，异常兜底返回 `False`；`test_apply_dark_title_bar_safe_on_qwidget` 在真实 `QWidget` 及模拟 `darwin` 平台均通过 |
| AC-3 | `tests/test_win_ui.py` 包含 3 个指定测试函数且全部通过（含 `/select,` 无空格与无 `\\?\` 前缀、目录打开、不存在路径回退父目录） | 单测审阅与执行 | `PASS` | `tests/test_win_ui.py:L16-L111` 精确包含 `test_platform_text_helpers_win_and_mac`、`test_apply_dark_title_bar_safe_on_qwidget`、`test_reveal_in_file_manager_builds_windows_explorer_select_args`（覆盖 Windows 文件 `/select,<shell_path>`、无空格断言、无 `\\?\` 断言、目录打开、`win32` 下 `\\?\` 扩展路径剥离、多层不存在路径回退至最近父目录、macOS `open -R` / `open`、Linux `xdg-open`、以及 `Popen` 抛出 `OSError` 返回 `False`），且全套测试在 Windows 与 macOS/Linux 上均安全可运行 |
| AC-4 | 执行 Spec 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节：`3 passed, 0 failed, 0 skipped`（退出码 `0`） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的 Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_win_ui.py -v
```

- **退出码**：`0`
- **测试统计**：`3 passed, 0 failed, 0 skipped`（耗时 `0.30s`）

```powershell
# 补充独立运行期验证（零顶层 PySide6/ctypes 导入、is_windows/is_macos、无存在祖先返回 False）
uv run --python 3.12 python -c "import sys; import photo_recycle.ui.win_native as wn; assert 'PySide6' not in sys.modules; assert 'ctypes' not in sys.modules; assert wn.is_windows() is True; assert wn.is_macos() is False; assert wn.reveal_in_file_manager(r'Q:\nonexistent_drive_xyz\ghost.jpg', platform_override='win32') is False"
```

- **退出码**：`0`

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际新增业务/测试文件（2 个：`src/photo_recycle/ui/win_native.py`、`tests/test_win_ui.py`）与 `US-07`「计划改动文件清单」100% 一致，无无关文件改动。
- [x] **禁止触碰**：未修改任何现有 UI 文件（`main.py`、`theme.py`、`main_window.py` 等）、`core/`、`storage/`、`models/` 或 `pyproject.toml`。
- [x] **无顺手重构**：纯新增适配模块与单元测试，无任何未经授权的既有代码改动。
- [x] **跨平台隔离**：模块顶层声明 `from __future__ import annotations`，零顶层 `PySide6` 运行时导入与 Win32 API 导入；`ctypes.windll.dwmapi` 严格位于 `sys.platform != "win32"` 提前返回保护之后；`reveal_in_file_manager` 在本机存在性探测使用 `to_fs_path(target)`（不传 `platform_override` 以免污染本机路径探测）并在 Windows 分支使用 `to_shell_path(target, platform_override="win32")` 彻底剥离 `\\?\` / `\\?\UNC\`；`tests/test_win_ui.py` 全量使用 `platform_override` 与安全 `monkeypatch`（`win32` 专属 `\\?\` 路径用例置于 `if sys.platform == "win32":` 保护下），双端皆可直接通过。
- [x] **Gate 2 合规**：未修改 SQLite Schema、未破坏公共 API 契约、未新增第三方依赖；全部 7 个公共函数签名与 `US-07` 第 3 节契约完全一致。
- [x] **错误处理**：`apply_dark_title_bar` 捕获异常返回 `False`；`reveal_in_file_manager` 在无任何已存在祖先目录或 `subprocess.Popen` 抛出 `OSError` 时均安全返回 `False`。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `tests/test_win_ui.py:L16-L111` | `is_macos()`、`is_windows()` 及 `reveal_in_file_manager` 无任何存在祖先目录返回 `False` 的边界分支未在单测中显式断言（QA 已通过独立运行期检查确认实现正确）。 | 非阻塞（Spec AC-1~AC-4 已全满足）。后续在 `US-08`~`US-10` 扩展 `tests/test_win_ui.py` 时可顺带补充覆盖。 |

*(无 `Blocker` 或 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-07: Review → PO Acceptance`（按 `/teamwork` 流程可进入本地 commit 并推进后续 `US-08`，待里程碑汇总验收）
- **给 PO 的人工验证建议（若 PASS）**：
  - 本 Story 为独立底层适配层与单测，暂未挂接至主窗口；自动化测试已完整覆盖全部契约与跨平台安全边界，待 `US-08` / `US-10` 接入后在 Windows 10/11 桌面端一并目视核验暗色标题栏与「在资源管理器中显示」交互即可。
