# REV-19：US-19 独立质量审查报告

- **Review ID**：`REV-19`
- **关联 Story**：`US-19`（Spec：[US-19.md](../specs/US-19.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/ui/compare_dialog.py`（计划内）
  - `src/photo_recycle/ui/main_window.py`（计划内）
  - `tests/test_compare_dialog.py`（计划内）
  - `.scrum/sprint-board.md` / `.scrum/specs/US-19.md`（Scrum 流程追踪文档）
  - `uv.lock`（非代码改动：`uv run` 运行时因 `pyproject.toml` 既有 extras 自动重写，提交前应还原，勿随 US-19 提交）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 默认锁定左侧；`lock_side("right")` / `toggle_lock_side()` 原地切换锁定侧且不交换 `left_id`/`right_id`，`baseline_id == right_id`、`candidate_id == left_id`；后续 `next_candidate()` / `prev_candidate()` / 单击胶片条仅改 `left_id`、`right_id` 不动；切回 `lock_side("left")` 后仅改 `right_id` | 单测 + diff 逐行审阅 | `PASS` | `compare_dialog.py:L241-L246, L283-L328, L754-L819`；单测 `test_compare_dialog_lock_either_side_and_switch_other_in_place` 全断言通过 |
| AC-2 | `locked_side == "right"` 时，`keep_baseline_reject_rest()` 保留 `right_id` 并将其余全部标为 `REJECT`；`reject_candidate_and_next()` 将 `left_id` 标为 `REJECT` 并自动推进左侧，右侧锁定图不受影响 | 单测 + diff 逐行审阅 | `PASS` | `compare_dialog.py:L821-L852`；单测 `test_compare_dialog_lock_either_side_and_switch_other_in_place` 验证 DB 状态与槽位切换均正确 |
| AC-3 | `MainWindow` 打开连拍组对比（`open_burst_compare` / 单选连拍按 `C`）时打开 `PhotoCompareDialog` 载入该连拍组全部照片（>4 张）并默认锁定 `is_burst_best`；状态变更实时同步至 `MainWindow.model` 与数据库 | 单测 + diff 逐行审阅 | `PASS` | `main_window.py:L1278-L1285, L1327-L1352`；单测 `test_burst_compare_entry_opens_dual_lock_dialog_with_all_burst_photos` 验证 5 张连拍、空组返回 `None`、`is_burst_best` 默认锁定及 model/DB 实时同步 |
| AC-4 | `tests/test_compare_dialog.py` 保留原有用例不变且通过，新增 `test_compare_dialog_lock_either_side_and_switch_other_in_place` 与 `test_burst_compare_entry_opens_dual_lock_dialog_with_all_burst_photos` 全部通过 | 单测执行 + diff 审阅 | `PASS` | 原有用例零改动且通过；2 个新增用例全绿（`3 passed`） |
| AC-5 | 验收命令执行通过 | 实测执行 | `PASS`（附环境说明） | `test_compare_dialog.py`（3/3）、`test_ui_model.py`（2/2）及 `test_win_ui.py` 非剪贴板用例（9/9）共 **14/14 全部通过（退出码 0）**；仅 `test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard` 因 Windows 宿主机 `OpenClipboard` COM 锁冲突（`0x800401d0`）失败，与 US-19 完全无关（见第 2 节详情） |

## 2. 自动化测试执行记录

### 2.1 Spec 完整验收命令

```powershell
uv run --python 3.12 pytest tests/test_compare_dialog.py tests/test_ui_model.py tests/test_win_ui.py -v
```

- **退出码**：`1`（受宿主机剪贴板竞争影响）
- **测试统计**：`14 passed, 1 failed, 0 skipped`（4 warnings，均为 `test_win_ui.py` 既有 `QDragEnterEvent` 弃用提示）
- **失败归因核实**：
  - 唯一失败项：`tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`（`L581: assert cb.text() == str(sub_dir.resolve())`）
  - 捕获的 Qt 系统日志：`QtWarningMsg: OleSetClipboard: Failed to set mime data (text/plain) on clipboard: COM error 0x800401d0: OpenClipboard 失败` / `Unable to obtain clipboard.`
  - 单独复跑该用例仍复现相同 Windows 宿主机剪贴板占用错误；该用例测试的是 `FolderTreePanel` 右键复制路径功能，US-19 未触碰 `folder_tree.py` 或任何剪贴板代码，**确认非 US-19 回归**。

### 2.2 US-19 核心与非剪贴板回归验证

```powershell
uv run --python 3.12 pytest tests/test_compare_dialog.py tests/test_ui_model.py -v; Write-Host "EXIT1=$LASTEXITCODE"
uv run --python 3.12 pytest tests/test_win_ui.py -k "not copy_path_to_clipboard" -v; Write-Host "EXIT2=$LASTEXITCODE"
```

- **退出码**：`EXIT1=0`，`EXIT2=0`
- **测试统计**：
  - `tests/test_compare_dialog.py` + `tests/test_ui_model.py`：`5 passed`（含 `BurstCompareDialog` 既有回归测试）
  - `tests/test_win_ui.py -k "not copy_path_to_clipboard"`：`9 passed, 1 deselected`

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `platform-boundary.md`）

- [x] **文件边界**：代码/测试改动严格限定在 `US-19` 计划的 3 个文件内（`compare_dialog.py`、`main_window.py`、`tests/test_compare_dialog.py`）。*注：`uv.lock` 被 `uv run` 自动改写（revision 5→3），建议提交前执行 `git checkout -- uv.lock` 还原，不纳入 US-19 提交。*
- [x] **禁止触碰**：`src/photo_recycle/ui/burst_compare.py` 零改动；`PhotoCompareDialog` 既有全部公开属性/方法/信号向后兼容；未引入任何彩色 Emoji（仅使用规范允许的 `★`、`▸`、`◀`、`▶`、`⇄`）；未改动 SQLite Schema 或扫描/聚类逻辑。
- [x] **无顺手重构**：所有改动均直接服务于双侧原地锁定与连拍组入口切换；原有用例体零修改。
- [x] **跨平台隔离**：属 Layer 1 共用 UI，未新增任何 `if sys.platform` 分支；`showEvent` 中的 `apply_dark_title_bar(self)` 保持完好；全部修改文件顶部保留 `from __future__ import annotations` 及完整 PEP 604 类型注解。
- [x] **Gate 2 合规**：无 Schema 变更、无核心 API 破坏、无新增第三方依赖。
- [x] **按钮与边界条件审计**：
  - 左右面板按钮绑定经逐行核对：`btn_left_keep`/`btn_left_reset` 绑定 `self._left_id`，`btn_right_keep` 绑定 `self._right_id`，`btn_left_reject`/`btn_right_reject` 经 `_reject_side("left"|"right")` 区分锁定侧（仅标待删）与未锁定侧（待删并切换下一张），无硬编码 `_baseline_id`/`_candidate_id` 串槽问题。
  - `_on_full_res_loaded` 按 `_left_id` / `_right_id` 独立回填并保留缩放视图；`align_focus_100` 按 `_left_id` / `_right_id` 居中；`set_baseline`、`set_candidate`、`swap_sides`、`promote_candidate_to_baseline`（左锁与右锁双向）、2 张照片边界及 `<2` 张连拍组边界均处理正确。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/ui/compare_dialog.py:L318-L324, L407-L411, L449-L453` | `btn_left_lock` 与 `btn_right_lock` 启用了 `setCheckable(True)` 且各自连接 `lock_side("left")` / `lock_side("right")`。当用户点击**当前已锁定侧**的 `★ 已锁定` 按钮时，Qt 会先将按钮 `checked` 状态切为 `False`，随后 `lock_side()` 因 `self._locked_side == side` 直接早退未重设 `setChecked(True)`，导致视觉上丢失 `:checked` 样式高亮（虽然功能锁定状态、金框与文案均正常）。 | 可选后续打磨：在 `lock_side()` 早退前重同步 `self.btn_left_lock.setChecked(self._locked_side == "left")` 与 `self.btn_right_lock.setChecked(self._locked_side == "right")`，或使用互斥 `QButtonGroup` 管理两枚锁定按钮。 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:L48` | `_on_open_burst_compare` 改用 `PhotoCompareDialog` 后，顶部 `from photo_recycle.ui.burst_compare import BurstCompareDialog` 成为未使用的导入（无功能影响）。 | 可选后续清理（注意保留 `burst_compare.py` 模块本身不动）。 |

*(零 `Blocker` / 零 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-19: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收；提交前请先执行 `git checkout -- uv.lock` 避免带入 `uv run` 自动变更）
- **给 PO 的人工验证建议**：
  1. 在主窗口选中任意包含 ≥5 张照片的连拍组其中一张，按 `C` 键或点击「连拍对比 (C)」，确认直接弹出双图锁定对比窗口、载入全部连拍照片且左侧默认锁定 `is_burst_best` 最佳图；
  2. 按 `L` 键或点击右侧「锁定此图 (L)」，确认左右画面原地不动且金框切至右侧，再按 `→` / `←` / `X` 或点击底部胶片条，确认仅左侧切换、右侧始终锚定不动。
