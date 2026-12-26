# REV-20：US-20 独立质量审查报告

- **Review ID**：`REV-20`
- **关联 Story**：`US-20`（Spec：[US-20.md](../specs/US-20.md)）
- **审查轮次**：`第 2 轮（复审）`
- **审查范围**：本次 `git diff` / 未跟踪实际涉及文件清单（全部位于 `US-20.md` 计划改动 4 个文件内）：
  - `src/photo_recycle/ui/inspect_dialog.py`（新增）
  - `src/photo_recycle/ui/photo_grid.py`（修改）
  - `src/photo_recycle/ui/main_window.py`（修改）
  - `tests/test_inspect_dialog.py`（新增）
  - *（注：`.scrum/specs/US-20.md` 与 `.scrum/sprint-board.md` 为 Coordinator 协同文件；`uv.lock` 因 Windows 环境下 `uv run` 自动改写，提交 US-20 时需 `git checkout -- uv.lock` 还原、勿随 Story 提交）*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 双击 `MainWindow.grid_view` 中的照片（或调用 `open_photo_inspect(row)`）弹出非模态 `PhotoInspectDialog` 并支持复用 | 单测 + diff 审阅 | `PASS` | 第 1 轮阻断缺陷 `D-1` 已修复：`PhotoGridView.mouseDoubleClickEvent()`（`photo_grid.py:L110-122`）在左键双击有效卡片时选中并显式发射 `self.doubleClicked.emit(idx)`，双击空白缝隙安全 `accept()` 不触发弹窗或框选；`test_double_click_opens_and_reuses_photo_inspect_dialog` 已改为使用真实 `qtbot.mouseDClick(...)` 完整验证空区双击、卡片 0 打开与卡片 2 复用。 |
| AC-2 | 默认 `focus_dominant` 焦点最大化、4 种布局无损切换、全窗格可拖拽 `QSplitter`、自定义比例记忆与重置 | 单测 + 布局几何实测 + diff 审阅 | `PASS` | 4 种布局均使用嵌套 `QSplitter`（`handleWidth=6`、`childrenCollapsible=False`），初始比例符合 Spec（`focus_dominant` 76:24 & 34:33:33、`equal_split` 76:24 & 50:50 & 50:50、`top_bottom` 76:24 & 32:68 & 50:50、`focus_only` 82:18 且隐藏信息栏）；`HistogramWidget` 在 `QScrollArea` 内可自由缩放；切换布局零额外全分辨率解码并完整保留缩放与焦点；关闭重开保留上次布局与自定义尺寸；`reset_layout_sizes()` 恢复默认。 |
| AC-3 | 保持 DB 既有状态与徽章、导航/标记实时同步、`cancel_pending_loads()` 与关闭时干净回收线程 | 单测 + `Esc`/`reject()` 实测 + diff 审阅 | `PASS` | 第 1 轮严重缺陷 `D-2` 已修复：`PhotoInspectDialog.done()`（`inspect_dialog.py:L1014-1017`）与 `closeEvent()` 统一执行 `_snapshot_active_splitters()` + `shutdown()`，`MainWindow._on_inspect_dialog_closed()`（`main_window.py:L1469`）防御性调用 `shutdown()`；实测未激活态 `Esc` 与显式 `reject()` 均触发 `shutdown=True` 且保留自定义尺寸；DB 状态保持、边界导航、双向同步与清理前 `cancel_pending_loads()` 全部通过。 |
| AC-4 | `tests/test_inspect_dialog.py` 包含并全部通过 3 个指定测试函数 | 单测执行 + 代码审阅 | `PASS` | `test_double_click_opens_and_reuses_photo_inspect_dialog`、`test_inspect_dialog_layout_modes_and_state_preservation`、`test_inspect_dialog_navigation_triage_sync_and_cancel_loads` 全部存在、真实覆盖鼠标双击与 `reject()`/`Esc` 清理并全部通过。 |
| AC-5 | 执行 PowerShell 5.1 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | Spec 验收命令 `11 passed, 0 failed`（退出码 0）；含 `tests/test_multiselect.py` 回归合集 `14 passed, 0 failed`（退出码 0），详见第 2 节。 |

## 2. 自动化测试执行记录

```powershell
# Spec AC-5 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_inspect_dialog.py tests/test_ui_model.py tests/test_compare_dialog.py -v
```

- **退出码**：`0`
- **测试统计**：`11 passed, 0 failed, 0 skipped`（耗时 `10.00s`）

```powershell
# 联合回归验证（含多选与空白区点击防框选）
uv run --python 3.12 pytest tests/test_inspect_dialog.py tests/test_ui_model.py tests/test_compare_dialog.py tests/test_multiselect.py -v
```

- **退出码**：`0`
- **测试统计**：`14 passed, 0 failed, 0 skipped`（耗时 `15.72s`）

### 第 2 轮独立 QA 专项复测记录

- 未激活态 `Esc`（经 `QDialog.keyPressEvent` → `reject()` → `done()`）：`visible=False, shutdown=True, saved={'focus_dominant': {'main': [728, 566]}}` — **通过**。
- 显式 `dlg.reject()`：`visible=False, shutdown=True` — **通过**。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：业务与测试代码改动严格位于 `US-20.md` 更新后的 4 个计划文件内（`inspect_dialog.py`、`photo_grid.py`、`main_window.py`、`test_inspect_dialog.py`，共 4 个文件 ≤5）。
- [x] **禁止触碰**：未改动 `InspectorPanel`、`PhotoCompareDialog`、`BurstCompareDialog`、`pyproject.toml` 或 SQLite Schema；既有 UI 与对比窗测试全绿。
- [x] **无顺手重构**：所有改动紧扣 US-20 与第 1 轮缺陷修复，无无关重命名或格式化。
- [x] **跨平台隔离**：Layer 1 模块零 `if sys.platform` 分支、零彩色 Emoji；暗色标题栏通过 Layer 2 适配接口 `apply_dark_title_bar(self)` 调用；`photo_grid.py` 双击处理纯 Qt 跨平台 API，完全兼容 macOS 与 Windows。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心 API 契约或新增第三方依赖。
- [x] **错误处理与资源回收**：`close()` / 窗口 `X` / `Esc` / `reject()` / `done()` 全路径统一快照尺寸并幂等回收定时器与线程池；主窗清理前已调用 `cancel_pending_loads()`。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 / 状态 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Blocker` | `src/photo_recycle/ui/photo_grid.py:L110-122`、`tests/test_inspect_dialog.py:L48-71` | *(第 1 轮)* 真实鼠标双击卡片不触发 `doubleClicked` | **已修复并验证通过（第 2 轮）** |
| D-2 | `Major` | `src/photo_recycle/ui/inspect_dialog.py:L1014-1017`、`src/photo_recycle/ui/main_window.py:L1469` | *(第 1 轮)* `reject()` / `done()` 绕过 `closeEvent()` 未调用 `shutdown()` | **已修复并验证通过（第 2 轮）** |
| D-3 | `Minor` | `uv.lock` | Windows 下 `uv run` 自动重写 `uv.lock`（非代码缺陷） | 提交 US-20 时执行 `git checkout -- uv.lock`（不纳入本次 Story commit） |

*当前遗留 Blocker：0，Major：0，Minor：1（仅 commit 卫生提醒）。*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-20: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭；Coordinator 提交本地 commit 前注意仅暂存 US-20 计划文件与 `.scrum/` 文档，勿提交 `uv.lock`）
- **给 PO 的人工验证建议（若 PASS）**：
  1. 在照片网格中直接用鼠标左键双击任意一张照片，验证弹出非模态超大 100% 独立检视窗；保持其打开再双击网格中另一张照片，确认复用同一窗口直接切换，双击空白缝隙不弹窗也不框选。
  2. 在检视窗内拖拽横向/纵向分隔条调整各面板比例，依次切换 4 种布局并点击「重置比例」，随后按 `Esc` 关闭再双击重开，确认布局模式与自定义比例记忆准确无误，且切换布局流畅无卡顿。
