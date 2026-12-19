# REV-15：US-15 独立质量审查报告

- **Review ID**：`REV-15`
- **关联 Story**：`US-15`（Spec：[US-15.md](../specs/US-15.md)）
- **审查轮次**：`第 2 轮（终审通过，PO 已验收关闭）`
- **基准范围**：`4f873c7..a5a327b`（对应提交 `a5a327b`）
- **审查范围**：本次实际涉及文件清单：
  - `src/photo_recycle/core/scanner.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/folder_tree.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_folder_browser.py`
  - `.scrum/specs/US-15.md`（新增 Spec，不计入代码改动）
  - `.scrum/sprint-board.md`（仅流程状态流转，不计入代码改动）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 已扫描且文件未修改的目录：`force=False` 时 `processed == 0`、`skipped_unchanged == N`；`force=True` 时 `processed == N`、`skipped_unchanged == 0`，并重新解码、覆盖刷新 WebP 缩略图 | 单测 + diff 审阅 | `PASS` | `scanner.py:103` 强制 `save_rgb`；`scanner.py:351` 强制 `prev=None` 进入重算；`scanner.py:485`、`533` 两处提交均透传 `force`；`tests/test_folder_browser.py:222` 实测普通扫描 `processed=0/skipped=2`，强制扫描 `processed=2/skipped=0` 且 `save_rgb` 调用 2 次，二次强制仍重算 |
| AC-2 | 强制重分析当前目录后保留用户已标记的 `KEEP` / `REJECT`；未标记保持 `UNREVIEWED`；同目录下未选中的子目录数据不受影响 | 单测 + diff 审阅 | `PASS` | `database.py:690-693` 的 `ON CONFLICT(path)` 使用 `CASE` 保留既有 `review_status`（仅 `deleted` 复位为 `unreviewed`），未在 `upsert_photos_batch` 中覆盖 `KEEP/REJECT`；`tests/test_folder_browser.py:222` 断言强制后 `a.jpg=KEEP`、`b.jpg=REJECT` 且记录 `id` 不变。未标记 `UNREVIEWED` 与“同级未选中目录不受影响”未在该测试中显式断言，但代码路径（`recursive=False` 且按目标目录取索引）不会触碰同级目录 |
| AC-3 | 文件夹树右键在单选/多选时提供“强制重新分析当前文件夹”与“（含全部子目录）”两个入口并正确发射 `force_reanalyze_requested`；`FilterBar` 的 `btn_force_reanalyze` 扫描期间禁用、结束后恢复 | 单测 + diff 审阅 + 临时探针 | `FAIL` | 菜单项与信号发射正确：`folder_tree.py:464-474` 分别发射 `(paths, None)` / `(paths, True)`；`filter_bar.py:255-263`、`546-548` 实现按钮与禁用/恢复，`tests/test_folder_browser.py:284` 通过。**但“仅当前文件夹”入口实际按递归执行**：`main_window.py:597-600` 在 `force=True` 且 `recursive is None` 时强制 `rec_flag=True`，而 `folder_tree.py:471-473` 的非递归入口恰好发射 `None`。临时探针实测 `_on_folder_force_reanalyze_requested([Day1], None)` → `_request_folder_scan(target=Day1, recursive=True, force=True)`，两个菜单项行为退化为一致（详见 D-1） |
| AC-4 | `tests/test_folder_browser.py` 新增并通过指定名称的 2 个测试 | 单测执行 | `FAIL` | 实际新增并通过的测试名为 `test_force_reanalyze_preserves_keep_reject_and_reprocesses_unchanged`（`tests/test_folder_browser.py:222`）与 `test_force_reanalyze_entry_points_and_scanning_state`（`:284`），与 AC-4 指定的 `test_force_reanalyze_directory_reprocesses_unchanged_and_preserves_review_status` / `test_ui_force_reanalyze_from_folder_tree_and_filter_bar` 不一致。功能覆盖存在，但 AC 指定名称缺失（详见 D-4） |
| AC-5 | 验收命令全部通过（退出码 0），`git diff` 仅涉及 5 个计划文件 | 实测执行 + diff 核对 | `PASS` | 验收命令退出码 `0`，`9 passed`；代码变更严格为 5 个计划文件，另有 `US-15.md`（Spec）与 `sprint-board.md`（流程）不计入代码；未触碰任何禁改文件 |

## 2. 自动化测试执行记录

```powershell
# 实际执行 US-15 验收命令（Windows PowerShell 5.1；--no-sync 防止改写 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_folder_browser.py tests/test_scanner_db.py tests/test_multiselect.py -v
```

- **退出码**：`0`
- **测试统计**：`9 passed, 0 failed, 0 skipped`（`9 passed in 26.80s`）
- **US-15 子集**：`tests/test_folder_browser.py` 新增 2 项均通过；既有 3 项无回归
- **补充全量回归**：`uv run --no-sync --python 3.12 pytest -q` → `87 passed, 1 failed`，退出码 `1`
  - 唯一失败仍为 `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`，报 `OleSetClipboard: ... COM error 0x800401d0: OpenClipboard 失败`；该测试与 US-15 改动无交集，属本机剪贴板被占用导致的环境性问题（历史 REV-12/REV-14 已记录），不作为 US-15 缺陷。
  - 全部命令均带 `--no-sync`；审查结束已执行 `git restore -- uv.lock`，工作区仅剩 `sprint-board.md` 修改与新增 `REV-15.md`。

### D-1 复现探针（未改动仓库，临时脚本运行）

```text
start_batch_scan(force=True, recursive=None) -> (Day1, recursive=True, force=True)
_on_folder_force_reanalyze_requested(None)  -> (Day1, recursive=True, force=True)
_on_force_reanalyze_current()               -> (Day1, recursive=True, force=True)
```

说明：文件夹树“强制重新分析当前文件夹”入口发射 `None`，但 `start_batch_scan` 将其解释为递归，导致“仅当前层”与“含全部子目录”两个入口实际效果相同。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：代码改动严格落在 US-15「计划改动文件清单」5 个文件内；`US-15.md` 与 `sprint-board.md` 为 Spec/流程文件，不计入代码改动。
- [x] **禁止触碰**：`git diff --name-only 4f873c7..a5a327b` 未出现 `storage/database.py`、`storage/thumb_cache.py`、`core/vision_ai.py`、`core/ai/`、`pyproject.toml`、`uv.lock`；未引入 `torch` / `tensorflow` / `mediapipe`。
- [x] **无顺手重构**：仅新增 `force` 参数、菜单项、信号与线程参数透传；既有 `batch_analyze_requested` 签名、Row 1 按钮布局与阈值逻辑未改。
- [x] **跨平台隔离**：新增逻辑为 Layer 1 双端共享；`git diff 4f873c7..a5a327b -- src` 中无 `sys.platform` 分支，无 macOS/Windows 专属路径。
- [x] **Gate 2 合规**：未改 SQLite Schema、核心 API 或新增第三方依赖，符合 Spec「涉及 Gate 2：否」。
- [x] **错误处理**：`_pending_scan` / `_scan_queue` 已扩展为 4 元组并在恢复路径透传 `force`（`main_window.py:878-887`）；取消时清空队列，未把 `force=True` 带入后续普通扫描。
- **非缺陷观察**：Spec 契约中的处理函数名为 `_on_force_reanalyze_requested`，实现采用 `_on_folder_force_reanalyze_requested`；仅为内部命名差异，无运行时影响，建议后续同步 Spec 或函数名。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Major` | `src/photo_recycle/ui/main_window.py:597-600`、`583-587`；`src/photo_recycle/ui/folder_tree.py:464-474` | `start_batch_scan` 对 `force=True` 且 `recursive is None` 强制 `rec_flag=True`，而文件夹树“强制重新分析当前文件夹”入口按 Spec 发射 `None`。结果：用户选择“当前文件夹”（非递归）仍会强制重算其全部子目录，两个菜单项行为相同，造成大目录下非预期的大量重算，违背 Spec §1/§4 对“仅当前层 / 含全部子目录”的区分与 AC-3。临时探针已复现（见第 2 节）。现有测试将 `start_batch_scan` mock 掉，仅断言信号参数，未覆盖该落地分支。 | 去掉 `force` 对 `recursive is None` 的特殊处理，统一按 `self.folder_panel.include_subdirs() if recursive is None else bool(recursive)` 解析；并新增回归测试：不 mock `start_batch_scan`，触发非递归菜单项后断言 `_request_folder_scan` 收到 `recursive=False`，递归菜单项收到 `recursive=True`。 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:664-666` | `_on_force_reanalyze_current` 在 `_selected_folders`、`_selected_folder`、`_active_root_path` 均为空时直接 `return`，未按 Spec §4 调用 `_on_browse_dir()`，用户点击“强制重新分析当前目录”无任何反馈。 | 按要求在无目标时调用 `self._on_browse_dir()`，或给出明确提示；补充对应测试。 |
| D-3 | `Minor` | `src/photo_recycle/ui/main_window.py:727-729` | Spec §4 要求 `start_scan_for_path` 在 `force=True` 时状态栏显示“正在强制重新分析 ({scope_tag}): {scan_target.name}…”，实现仍固定显示“正在检查”，用户无法从状态栏确认当前为强制重算。 | 增加 `force` 分支，使用 Spec 指定文案；补充 UI 状态断言。 |
| D-4 | `Minor` | `tests/test_folder_browser.py:222`、`:284` | AC-4 指定的两个测试函数名未实现；实际测试名称不同。功能虽被覆盖且通过，但 AC 文本与代码不一致，影响验收可追溯性。 | 将测试重命名为 AC-4 指定名称，或经 PO/Tech Lead 同意后同步修订 AC-4；二者择一保持文档与代码一致。 |
| D-5 | `Minor` | `src/photo_recycle/ui/main_window.py:662`、`:668` | `FilterBar` 的“强制重新分析当前目录”固定使用 `recursive=True`，不遵循 `folder_panel.include_subdirs()`（默认 `False`），与“当前目录”文案及文件夹树非递归入口的语义不一致；在大根目录下可能触发整棵树重算。现有测试将该行为固化为 `True`，需产品澄清预期。 | 建议改为使用 `self.folder_panel.include_subdirs()`（与普通扫描一致），或明确将按钮文案改为“强制重新分析当前目录及子目录”；同步调整测试与 Spec。 |

## 5. 最终结论与看板流转建议

- **结论**：`CHANGES_REQUESTED`
- **看板流转**：
  - `US-15: Review → In Progress`（返工次数 `0 → 1`；未达连续 2 次，不触发 Gate 3 熔断）
  - Review 列登记：[REV-15.md](REV-15.md)
  - 返工重点：D-1（必须修复）；D-2/D-3/D-4/D-5 建议一并处理，其中 D-5 需 PO 明确“当前目录”是否包含子目录。
- **返工复现与人工验收建议**：
  1. 在含子目录的文件夹上右键选择“强制重新分析当前文件夹”（非递归），观察子目录内照片是否也被强制重算；修复前会重算（D-1），修复后应仅重算当前层。
  2. 先对照片标记 `KEEP` / `REJECT`，再执行强制重分析，确认标记与记录 `id` 均保留；同时确认同级未选中目录的数据库记录不变。
  3. 未选择任何目录且无活动根目录时点击 `FilterBar` 的“强制重新分析当前目录”，确认应弹出目录选择而非无响应（D-2）。
  4. 在扫描进行中确认 `btn_force_reanalyze` 置灰，结束后恢复；强制扫描期间状态栏应显示“正在强制重新分析”（D-3）。

---

## 6. 第 2 轮复核记录（PO 验收前核验）

- **复核提交**：`cef1e5f`（`fix(ui): address US-15 QA review defects`）
- **缺陷闭环核验**：
  - **D-1（`Major`）已修复**：`start_batch_scan` 移除 `force=True` 对 `recursive is None` 的强制递归覆盖，统一按 `self.folder_panel.include_subdirs() if recursive is None else bool(recursive)` 解析，非递归菜单项现在正确传递 `recursive=False`。
  - **D-2（`Minor`）已修复**：`_on_force_reanalyze_current` 在无选中目录且无活动根目录时调用 `self._on_browse_dir()`。
  - **D-3（`Minor`）已修复**：`start_scan_for_path` 在 `force=True` 时状态栏显示 `正在强制重新分析 ({scope_tag}): {scan_target.name}…`。
  - **D-4（`Minor`）已修复**：`tests/test_folder_browser.py` 中测试名已对齐 AC-4（`test_force_reanalyze_directory_reprocesses_unchanged_and_preserves_review_status`、`test_ui_force_reanalyze_from_folder_tree_and_filter_bar`），并新增 `test_force_reanalyze_without_target_prompts_directory_and_status`。
  - **D-5（`Minor`）已修复**：`_on_force_reanalyze_current` 改为遵循 `self.folder_panel.include_subdirs()`。
  - **契约命名对齐**：处理函数已重命名为 `_on_force_reanalyze_requested`，与 Spec §3 完全一致。
- **聚合回归结果**：`uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py tests/test_vision_and_cv.py tests/test_onnx_face.py tests/test_ui_model.py tests/test_folder_browser.py tests/test_scanner_db.py tests/test_multiselect.py -v` → **`37 passed in 34.87s`**（退出码 `0`）。
- **第 2 轮最终结论**：**`PASS`**（PO 已确认验收关闭，`US-15` → `Done`）。
