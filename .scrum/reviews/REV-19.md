# REV-19：US-19 独立质量审查报告

- **Review ID**：`REV-19`
- **关联 Story**：`US-19`（v2，Spec：[US-19.md](../specs/US-19.md)）
- **审查轮次**：`第 2 轮（验证 US-19 v2 PO Gate 4 实机反馈的 6 项核心交互规范与第 1 轮 Minor 项修复）`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/ui/photo_model.py`（计划内）
  - `src/photo_recycle/ui/inspector_panel.py`（计划内）
  - `src/photo_recycle/ui/compare_dialog.py`（计划内）
  - `src/photo_recycle/ui/main_window.py`（计划内）
  - `tests/test_compare_dialog.py`（计划内）
  - `.scrum/specs/US-19.md` / `.scrum/sprint-board.md`（Coordinator 流程追踪文档）
  - `uv.lock`（非代码改动：`uv run` 运行时自动重写，提交前请执行 `git checkout -- uv.lock` 还原，勿随 US-19 提交）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 统一锁定 UI：移除 `设为基线` 按钮与 `S` 快捷键；左右两侧完全对称含锁定、`保留`、`待删`、`重置`、`◀`/`▶`；重复点击已锁定侧 `★ 已锁定` 保持 `isChecked() == True`（REV-19 D-1） | 单测 + diff 逐行审阅 | `PASS` | `compare_dialog.py:L362-L372, L433-L520, L544-L558`；`btn_promote_baseline` 与 `S` 快捷键已移除，左右底栏完全对称；`test_compare_dialog_monotonic_progress_no_loop_and_auto_reject_on_lock_switch` 通过真实 `qtbot.mouseClick(dlg.btn_left_lock)` 验证保持 checked |
| AC-2 | 单调前进不回退 + 不循环 + 切锁自动标待删：`[P0..P5]` 锁 `P0`→`P1`→`P2`→`P3`→切锁 `P3` 时 `P0` 未标保留自动标 `REJECT`（若已标 `KEEP` 则保留不动）；再按 `▶` 或 `X` 直跳 `P4`→`P5` 后停止不循环且 `▶` 禁用；`◀` 跳过锁定图回退至 `P0` 后停止不循环，不回退 `_progress_idx`；胶片条点选不回退 `_progress_idx` 且不跳越未看图 | 单测 + 边界逻辑逐行追踪 | `PASS` | `compare_dialog.py:L256-L260, L332-L386, L787-L858`；覆盖 `next_candidate()`、`prev_candidate()`、`lock_side()`、`set_candidate()`、`set_baseline()`、`swap_sides()`、`reject_candidate_and_next()` 及 2 张/末尾边界；`test_compare_dialog_monotonic_progress_no_loop_and_auto_reject_on_lock_switch` 全断言通过 |
| AC-3 | 0 选 / 单选按当前排序打开连拍对比：`PhotoListModel.all_records()` 返回当前排序列表；`refresh_grid()` 全分支同步 `set_grid_photo_count()`；0 选（含空白处清选）与 `>= 2` 张时 `btn_burst_compare` 可用并锁第 1 张比第 2 张；单选第 `k` 张锁第 `k` 张比 `k+1` 张；单选最后一张安全锁末张比倒数第 2 张；多选 `>= 2` 张保持既有 `open_photo_compare()` | 单测 + diff 逐行审阅 | `PASS` | `photo_model.py:L156-L158`、`inspector_panel.py:L384, L393, L616-L660, L838-L865`、`main_window.py:L304, L491, L508, L1280-L1319`；`_selected_records_in_order()` 严格基于 `selectedIndexes()` 准确区分 0 选与 1 选；`test_list_compare_zero_and_single_selection_respects_active_sort_order` 全断言通过 |
| AC-4 | 测试覆盖：`tests/test_compare_dialog.py` 全部通过，且包含 Spec 指定的全部 3 个核心测试用例 | 实测执行 + 源码核对 | `PASS` | 全部 5 个用例通过：`test_multi_select_pk_compare_dialog_baseline_pin_and_triage_sync`、`test_compare_dialog_monotonic_progress_no_loop_and_auto_reject_on_lock_switch`、`test_compare_dialog_lock_either_side_and_switch_other_in_place`、`test_list_compare_zero_and_single_selection_respects_active_sort_order`、`test_burst_compare_entry_opens_dual_lock_dialog_with_all_burst_photos` |
| AC-5 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | 见第 2 节：Spec 验收命令 `7 passed`（退出码 `0`）；回归命令 `test_multiselect.py` `3 passed`、`test_win_ui.py` 非剪贴板 `9 passed`（退出码均为 `0`） |

## 2. 自动化测试执行记录

### 2.1 Spec 验收命令

```powershell
# PowerShell 5.1 验收命令（禁止使用 &&）
uv run --python 3.12 pytest tests/test_compare_dialog.py tests/test_ui_model.py -v; Write-Host "EXIT1=$LASTEXITCODE"
```

- **退出码**：`0`
- **测试统计**：`7 passed, 0 failed, 0 skipped`（7.43s；含 `BurstCompareDialog` 既有回归测试）

### 2.2 额外回归验证（多选与 Windows UI）

```powershell
uv run --python 3.12 pytest tests/test_multiselect.py -v; Write-Host "EXIT2=$LASTEXITCODE"
uv run --python 3.12 pytest tests/test_win_ui.py -k "not copy_path_to_clipboard" -v; Write-Host "EXIT3=$LASTEXITCODE"
```

- **退出码**：`EXIT2=0`，`EXIT3=0`
- **测试统计**：
  - `tests/test_multiselect.py`：`3 passed, 0 failed, 0 skipped`（6.13s）
  - `tests/test_win_ui.py -k "not copy_path_to_clipboard"`：`9 passed, 1 deselected, 4 warnings`（1.00s；4 warnings 为 `test_win_ui.py:L370` 既有 `QDragEnterEvent` 弃用提示）

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `platform-boundary.md`）

- [x] **文件边界**：所有业务与测试代码改动严格限定在 `US-19` v2 计划的 5 个文件内（`photo_model.py`、`inspector_panel.py`、`compare_dialog.py`、`main_window.py`、`tests/test_compare_dialog.py`）。*注：`uv.lock` 为 `uv run` 自动重写，提交前请执行 `git checkout -- uv.lock` 还原。*
- [x] **禁止触碰**：`src/photo_recycle/ui/burst_compare.py` 零改动；`main_window.py` 已清理未使用的 `BurstCompareDialog` 导入（REV-19 D-2 已修复）；`promote_candidate_to_baseline()` 公共方法保留向后兼容；未引入任何彩色 Emoji（仅使用 `★`、`▸`、`◀`、`▶`、`⇄`）；未改动 SQLite Schema 或扫描/聚类算法。
- [x] **无顺手重构**：所有变更均精准对应 6 项 PO 规范与 2 项第 1 轮 Minor 修复，无无关重构。
- [x] **跨平台隔离**：纯 Layer 1 共用 UI，未新增任何 `if sys.platform` 判断；`apply_dark_title_bar(self)` 保持完好；所有修改文件均声明 `from __future__ import annotations` 及完整 PEP 604 类型注解。
- [x] **Gate 2 合规**：无 Schema 变更、无核心 API 破坏、无新增第三方依赖。
- [x] **边界条件专项审计**：
  - `next_candidate()` 仅从 `_progress_idx + 1` 向后找首个未在 `_seen_ids` 且非 `locked_photo_id` 的照片，到末尾返回 `False` 不循环；回看或点选胶片条后按 `▶` / `X` 仍直接跳转至下一张未浏览图，绝不回访旧图。
  - `lock_side()` 仅在切换锁定侧且原锁定图 `review_status != KEEP`（且非已是 `REJECT`）时写入 DB、更新内存并 `emit(statuses_changed)`，连续按 `L` 双向切锁与保持 `KEEP` 均正确无冗余写库。
  - `set_candidate()` / `set_baseline()` 将目标加入 `_seen_ids` 且不误推/不回退 `_progress_idx`；`swap_sides()` 保持 `_seen_ids` 与 `_progress_idx` 一致。
  - `reject_candidate_and_next()` 在已浏览旧图上执行时标删当前图并直跳 `_progress_idx + 1` 处未浏览图；在最后一张上执行时标删当前图后安全停留在末张。
  - 0 选（含空白处单击触发 `sel_model.clear()` 或 `clearSelection()`）时 `_selected_records_in_order()` 返回空列表，进入 `open_list_compare(start_photo_id=None)` 锁定排序第 1 张对比第 2 张；单选第 `k` 张（含最后一张）与多选 `>= 2` 张路由均准确。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-3 | `Minor` | `src/photo_recycle/ui/inspector_panel.py:L853-L865` | 当当前筛选网格仅显示 1 张照片（`_grid_photo_count == 1`）且该照片带有 `burst_group_id` 时，`btn_burst_compare` 会因 `can_burst` 保持可点击，但点击后发射 `compare_list_requested` → `open_list_compare()` 因 `len(records) < 2` 静默无动作（不崩溃，且保留了独立实例化 `InspectorPanel` 时的兼容表现）。 | 可选后续优化：若希望 1 张筛选结果也能打开该连拍组，或在仅有 1 张时不启用，可在后续迭代微调；不影响本次验收。 |

*(第 1 轮遗留的 D-1、D-2 均已验证修复；本轮零 `Blocker` / 零 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-19: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭；提交前请执行 `git checkout -- uv.lock` 避免带入 `uv run` 自动变更）
- **给 PO 的人工验证建议**：
  1. 在主窗口切换不同排序（如按文件名/质量），先点击网格空白处取消选择（0 选）点击「连拍对比 (C)」，再单选中间某张与最后一张点击「连拍对比 (C)」，确认按钮始终可用且载入顺序与初始锁定/对比张完全一致；
  2. 在对比窗内依次 `▶` 到第 4 张后按 `L` 切锁到右侧：确认原左侧未标保留照片自动变为「待删」并实时同步主网格，且再按 `▶` 或 `X` 直接跳到第 5 张而非回退到第 2 张；到达最后一张后确认 `▶` 置灰不再循环，且可通过 `◀` 或底部胶片条回看已浏览照片。
