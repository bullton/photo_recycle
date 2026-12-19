# REV-09：US-09 独立质量审查报告

- **Review ID**：`REV-09`
- **关联 Story**：`US-09`（Spec：[US-09.md](../specs/US-09.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/ui/photo_delegate.py`
  - `src/photo_recycle/ui/compare_dialog.py`
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/ui/folder_tree.py`
  - `src/photo_recycle/core/deleter.py`
  - `src/photo_recycle/ui/delete_dialog.py`
  - `tests/test_win_ui.py`
  - *(另 `.scrum/sprint-board.md` 为 Coordinator 更新看板状态，非本次业务/测试改动)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `photo_delegate.py` 无 `setPointSize(`，分别使用 `setPixelSize(11/10/12)`；`compare_dialog.py` 与 `main_window.py` 无 `📌` 或 `⚔️` | diff 审阅 + UTF-8 全文扫描 + 单测 | `PASS` | `photo_delegate.py:L63-64,L76,L97,L105,L171` 全部分别使用 `setPixelSize(11/10/12)`，`CARD_WIDTH = 224`、`CARD_HEIGHT = 256`、`sizeHint()` 未改动；`compare_dialog.py:L522,L535,L556,L558,L737-738` 与 `main_window.py:L821` 已完全清理 `📌`/`⚔️` 且按 Spec 替换为 `★ 基线` / `▸ 对比` / 纯中文文案 |
| AC-2 | `folder_tree.py`、`deleter.py`、`delete_dialog.py`、`main_window.py` 随平台正确显示 `Ctrl`/`Cmd` 与 `回收站`/`废纸篓` | diff 审阅 + 独立进程导入校验 + 单测 | `PASS` | `folder_tree.py:L157,L161,L178` 与 `main_window.py:L217` 均调用 `primary_modifier_name()`；`deleter.py:L199-201` 与 `delete_dialog.py:L276-280,L425-433` 均调用 `system_trash_name()`；独立进程实测 `import photo_recycle.core.deleter` 后 `sys.modules` 中 `PySide6` 模块数为 `0` |
| AC-3 | `tests/test_win_ui.py` 新增 2 个指定测试函数且全部通过 | diff 审阅 + 单测执行 | `PASS` | `tests/test_win_ui.py:L218-303` 新增 `test_photo_delegate_uses_pixel_size_fonts_and_paints_cleanly`（覆盖源码校验、`sizeHint`、真实 `QPixmap(CARD_WIDTH, CARD_HEIGHT)` 上 `QPainter` 绘制含缺陷/星级/选中态卡片及 `"加载中…"` 占位分支）；`L306-342` 新增 `test_folder_tree_and_delete_dialog_use_windows_terminology`（覆盖 Windows & macOS 下 `FolderTreePanel` 与 `DeleteConfirmDialog` 文案校验） |
| AC-4 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | `10 passed in 5.81s`，退出码 `0`（详见第 2 节） |

## 2. 自动化测试执行记录

```powershell
# Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_ui_model.py tests/test_compare_dialog.py tests/test_win_ui.py -v
```

- **退出码**：`0`
- **测试统计**：`10 passed, 0 failed, 0 skipped`（耗时 `5.81s`）

补充回归验证：

```powershell
# 关联删除管线与目录树回归测试
uv run --python 3.12 pytest tests/test_formats_and_delete.py tests/test_folder_browser.py -v
```

- **退出码**：`0`
- **测试统计**：`9 passed, 0 failed, 0 skipped`（耗时 `21.53s`）

```powershell
# 核心层零 Qt 运行时依赖校验
uv run --python 3.12 python -c "import sys; import photo_recycle.core.deleter; qt_mods = [m for m in sys.modules if m.startswith('PySide6')]; print('PySide6 modules loaded:', qt_mods); assert not qt_mods"
```

- **退出码**：`0`（`PySide6 modules loaded: []`）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际 `git diff` 代码/测试改动严格包含在 `US-09`「计划改动文件清单」的 7 个文件内（`.scrum/sprint-board.md` 为 Coordinator 状态跟踪更新）。
- [x] **禁止触碰**：未触碰 `CARD_WIDTH`/`CARD_HEIGHT`/`sizeHint()`、未改动 `PhotoCompareDialog` 对比业务状态机与同步缩放逻辑、未改动 `deleter.py` 删除管线 / `DeletePlan` / `DeleteResult` / `win_fs` / COM 逻辑、未提前引入 `US-10` 特性。
- [x] **无顺手重构**：所有 diff 均为 Spec 要求的最小精确改动，无无关重构或格式化噪音。
- [x] **跨平台隔离**：
  - `core/deleter.py` 导入 `win_native.system_trash_name` 保持零 `PySide6` 运行时依赖；
  - 针对 `tests/test_win_ui.py:L316,L332` 中 `monkeypatch.setattr(win_native.sys, "platform", "win32" / "darwin")` 进行了全路径跨平台追踪：`DeleteConfirmDialog(db, [])` 传入空 `photo_ids`，`build_delete_plan` 在 `db.get_photos_by_ids([])` 返回空列表后跳过循环，不会调用 `detect_volume_info` / `to_fs_path` / `normalize_display_path` / `os.scandir`；弹窗未调用 `show()` 不会触发 `apply_dark_title_bar`（且其内部亦有 `except Exception: return False` 兜底）；`pytestqt` 与 `db.close()` 均不依赖 `sys.platform`。因此在 macOS/Linux 上也可安全通过，符合 Spec 第 5 节约定。
- [x] **Gate 2 合规**：未改动 SQLite Schema、公共 API 契约或新增第三方依赖。
- [x] **错误处理**：符合 `rules.md` 第四节要求，未改变任何故障隔离或删除异常处理路径。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `tests/test_win_ui.py:L316,L332` | `monkeypatch.setattr(win_native.sys, "platform", ...)` 会修改进程全局 `sys.platform`。当前用例传入空 `photo_ids=[]` 且不调用 `.show()`，在 macOS/Linux 下可安全通过；但若后续有人扩展该测试传入真实照片路径，将影响 `win_fs`/`formats` 等模块的真实平台判定。 | 非阻塞；建议后续维护时优先 patch `win_native._effective_platform` 或目标模块导入的 `primary_modifier_name`/`system_trash_name` 辅助函数，避免改写全局 `sys.platform`。 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:L5` | 移除 L217 处的 `sys.platform == "darwin"` 判断后，文件顶部的 `import sys` 变为未使用导入。 | 非阻塞；后续改动 `main_window.py`（如 `US-10`）时顺手清理即可。 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-09: Review → PO Acceptance`（全部 AC 通过，零 Blocker/Major 缺陷；按 `/teamwork` 策略可本地 commit 后推进下一串行 Story，统一停在里程碑 **Gate 4** 待 PO 验收）
- **给 PO 的人工验证建议（若 PASS）**：
  - 在 Windows 10/11（96 DPI 及 125%/150% 缩放）下打开包含多张照片的目录：确认缩略图卡片左上角评分、右上角格式徽章、底部缺陷标签及文件名行均无纵向裁切溢出。
  - 打开 PK 对比弹窗与删除确认弹窗，并查看左侧目录树底部提示及主窗口状态栏：确认 `★ 基线` / `▸ 对比` 符号显示清晰无方框错位，快捷键显示 `Ctrl+Backspace` / `Ctrl`，删除弹窗显示 `回收站`。
