# REV-10：US-10 独立质量审查报告

- **Review ID**：`REV-10`
- **关联 Story**：`US-10`（Spec：[US-10.md](../specs/US-10.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及代码/测试文件清单（注：`.scrum/sprint-board.md` 为 Scrum Master 看板状态同步）：
  - `src/photo_recycle/ui/inspector_panel.py`
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/ui/folder_tree.py`
  - `tests/test_win_ui.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 向 `MainWindow` 拖放含本地目录的 `QMimeData` 时 `dragEnterEvent` 接受、`dropEvent` 调用 `open_root_folder(dir_path)`；拖放普通文件时忽略 | diff 审阅 + 单测执行 | `PASS` | `main_window.py:L149` 开启 `setAcceptDrops(True)`，`L1124-L1148` 实现 `_extract_dropped_directory`、`dragEnterEvent`、`dropEvent`；`test_main_window_accepts_folder_drop` 覆盖普通文件、远程 URL、纯文本忽略及本地目录接收并调用 `open_root_folder` |
| AC-2 | `InspectorPanel.cancel_pending_loads()` 停止 `_full_res_timer`、递增 `_req_id`、清理 `_pending_req` 与线程池，且不破坏后续 `show_photo()`；`MainWindow` 两个清理对话框入口打开前均调用 `cancel_pending_loads()` | diff 审阅 + 单测执行 | `PASS` | `inspector_panel.py:L414-L422` 实现 `cancel_pending_loads()`（不置位 `_shutdown_event`、不阻塞信号、`shutdown()` `L424-L431` 未改动）；`main_window.py:L1053`（`_on_open_cleanup_dialog`）与 `L1096`（`_on_open_cleanup_non_kept_dialog`）均在创建 `DeleteConfirmDialog` 前先调用 `self.inspector.cancel_pending_loads()`；由 `test_inspector_cancel_pending_loads_clears_inflight` 验证 |
| AC-3 | 在 `tests/test_win_ui.py` 新增 3 个指定测试函数且全部通过，覆盖拖放、取消加载、文件夹树与网格右键菜单定位/复制路径 | diff 审阅 + 单测执行 | `PASS` | `tests/test_win_ui.py` 新增 `test_main_window_accepts_folder_drop`（`L345-L424`）、`test_inspector_cancel_pending_loads_clears_inflight`（`L427-L529`）、`test_folder_tree_and_grid_copy_path_to_clipboard`（`L532-L625`），均通过；`folder_tree.py:L462-L479` 与 `main_window.py:L837-L863` 均按 Spec 添加分隔线、`file_manager_name()` 动态定位项与空安全剪贴板复制路径 |
| AC-4 | 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 验收命令 15/15 通过（退出码 0），全量回归 72/72 通过（退出码 0），详见第 2 节 |

## 2. 自动化测试执行记录

### 2.1 Spec 验收测试命令

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_folder_browser.py tests/test_multiselect.py tests/test_win_ui.py -v
```

- **退出码**：`0`
- **测试统计**：`15 passed, 0 failed, 0 skipped`（`4 warnings`，为 PySide6 6.12 中 `QDragEnterEvent` 传入 `QPoint` 的 `DeprecationWarning`，见 D-1）

### 2.2 Sprint 2 里程碑全量回归测试

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --python 3.12 pytest -v
```

- **退出码**：`0`
- **测试统计**：`72 passed, 0 failed, 0 skipped`（`4 warnings`，同上）

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际业务/测试 `git diff` 严格限定在 `US-10` 计划改动清单的 4 个文件内（`inspector_panel.py`、`main_window.py`、`folder_tree.py`、`tests/test_win_ui.py`）；未改动任何 `core/`、`storage/`、`models/` 文件。
- [x] **禁止触碰**：未改动扫描队列调度（`_start_next_queued_scan`、`_ScanWorker`）、既有快捷键绑定、多选逻辑及 `InspectorPanel.shutdown()`。
- [x] **无顺手重构**：无未经 Spec 授权的重命名、格式化或无关逻辑重写。
- [x] **跨平台隔离**：未引入任何裸 Win32 API；右键菜单统一经由 `ui/win_native.py` 的 `file_manager_name()` 与 `reveal_in_file_manager()` 实现（Windows 显示「在资源管理器中显示/打开」、macOS 显示「在访达中显示/打开」）；3 个新单测均跨平台安全。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心数据契约或第三方依赖。
- [x] **错误处理**：剪贴板写入已做 `cb is not None` 空安全保护；拖放过滤严格校验 `mime_data` 与 `isLocalFile()` / `is_dir()`；`cancel_pending_loads()` 可重入且不吞删除异常。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `tests/test_win_ui.py:L370` | 构造测试用 `QDragEnterEvent` 时传入 `QPointF(10.0, 10.0).toPoint()`（`QPoint`），在 PySide6 6.12 下产生 4 条 `DeprecationWarning` | 非阻塞优化项：后续可改为 Qt 6 推荐参数签名以消除告警 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:L1131` | `_extract_dropped_directory` 未过滤空 `url.toLocalFile()`；若收到畸形 `QUrl("file://")`（`isLocalFile()==True` 且 `toLocalFile()==""`），`Path("").is_dir()` 会落到当前工作目录 | 非阻塞防御项：实际系统资源管理器/访达拖放均带完整路径且当前实现完全符合 Spec 第 5 节；后续可顺手加 `if not local_str: continue` 防护 |

*(无 Blocker / Major 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-10: Review → PO Acceptance`（全部 AC 通过、0 Blocker/Major 缺陷、Sprint 2 全量 72/72 测试通过）
- **给 PO 的人工验证建议（若 PASS）**：
  - 在 Windows 桌面启动应用后，直接从资源管理器拖入一个本地照片文件夹到主窗口，确认自动打开图库；拖入单张图片文件时确认鼠标显示禁止/不触发打开。
  - 在文件夹树右键单个目录点击「在资源管理器中打开」与「复制文件夹路径」，在照片网格右键照片点击「在资源管理器中显示」与「复制文件路径」，确认均正确定位/复制。
  - 选中一张高分辨率照片后立刻打开清理弹窗（`Ctrl+Backspace` 或「清理非保留」），确认无卡顿与 `WinError 32` 句柄冲突，关闭弹窗后切换其他照片原图预览仍正常加载。
