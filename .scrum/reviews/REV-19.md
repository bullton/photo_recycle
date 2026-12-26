# REV-19：US-19 独立质量审查报告

- **Review ID**：`REV-19`
- **关联 Story**：`US-19`（v2.1，Spec：[US-19.md](../specs/US-19.md)）
- **审查轮次**：`第 3 轮（验证 US-19 v2.1：加载保持既有标记状态、顶部高对比状态徽章、底部胶片条着色与主窗口双向实时同步）`
- **审查范围**：本轮 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/ui/compare_dialog.py`（计划内）
  - `src/photo_recycle/ui/main_window.py`（计划内）
  - `tests/test_compare_dialog.py`（计划内）
  - `.scrum/specs/US-19.md` / `.scrum/sprint-board.md`（Coordinator 流程追踪文档）
  - `uv.lock`（非代码改动：`uv run` 运行时自动重写，提交前请执行 `git checkout -- uv.lock` 还原，勿随 US-19 提交）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 统一锁定 UI + 顶部高对比状态徽章：无冗余 `设为基线` 按钮；左右两侧对称且重复点击已锁定侧保持 checked；`lbl_left_status` / `lbl_right_status` 移至顶部标题行右侧，按 `KEEP`（绿 `#1E6B3A`）/ `REJECT`（红 `#8F2424`）/ `DELETED`（暗红 `#3D2828`）/ `UNREVIEWED`（中性灰 `#2E2E34`）着色，不被底部 6 按钮裁切 | 单测 + diff 逐行审阅 | `PASS` | `compare_dialog.py:L464-L483, L522-L541, L618-L642, L735, L740`；底部栏改用 `addStretch(1)` 对齐按钮，顶部 `QHBoxLayout` 右上角展示圆角徽章 |
| AC-2 | 单调前进不回退 + 不循环 + 切锁自动标待删 + 加载保持既有标记状态：`refresh_statuses_from_db()` 在 `__init__` 从 `db.get_photos_by_ids(...)` 同步权威状态且绝不写库；`_refresh_filmstrip()` 对 `KEEP`/`REJECT` 同步文字色（`#7BD89A`/`#FF8A8A`）与非锁定/非活动背景色（`#1E3326`/`#361E20`）；既有单调进度、不循环与切锁自动标删零副作用 | 单测 + diff 逐行审阅 | `PASS` | `compare_dialog.py:L277-L291, L797-L808`；`db.get_photos_by_ids` 内部已按分片 `_chunks` 加锁查询；`test_compare_dialog_monotonic_progress_no_loop_and_auto_reject_on_lock_switch` 与 `test_compare_dialog_preserves_and_displays_existing_review_statuses_on_load` 全通过 |
| AC-3 | 0 选 / 单选按当前排序打开连拍对比 + 主窗口双向同步：`refresh_grid()`、`_mark_selected()`、`_on_inspector_mark()` 在 `self._compare_dialog is not None` 时调用 `refresh_statuses_from_db()`，无信号死循环、无冗余全分辨率重载 | 单测 + 调用链审计 | `PASS` | `main_window.py:L525-L526, L1181-L1182, L1212-L1213`；`refresh_statuses_from_db()` 使用 `reload_left=False, reload_right=False` 且不发射 `statuses_changed`，`_on_compare_statuses_changed()` 不反向触发 `refresh_grid()`，彻底避免循环信号与重复解码 |
| AC-4 | 测试覆盖：`tests/test_compare_dialog.py` 全部通过，包含 v2.1 新增的 `test_compare_dialog_preserves_and_displays_existing_review_statuses_on_load`，真实覆盖过期内存副本同步、DB 零篡改、顶部徽章样式、胶片条标签与着色、`open_list_compare` 与主窗口实时双向同步 | 实测执行 + 源码核对 | `PASS` | `tests/test_compare_dialog.py:L435-L534`；全部 6 个用例通过，验证了 `REJECT -> KEEP`（右窗）与 `KEEP -> REJECT`（左窗）真实状态变更实时同步 |
| AC-5 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | 见第 2 节：Spec 验收命令 `8 passed`（退出码 `0`）；回归命令 `tests/test_multiselect.py` `3 passed`（退出码 `0`） |

## 2. 自动化测试执行记录

### 2.1 Spec 验收命令

```powershell
# PowerShell 5.1 验收命令（禁止使用 &&）
uv run --python 3.12 pytest tests/test_compare_dialog.py tests/test_ui_model.py -v; Write-Host "EXIT=$LASTEXITCODE"
```

- **退出码**：`0`
- **测试统计**：`8 passed, 0 failed, 0 skipped`（7.74s）

### 2.2 额外回归验证

```powershell
uv run --python 3.12 pytest tests/test_multiselect.py -v; Write-Host "EXIT_MS=$LASTEXITCODE"
```

- **退出码**：`0`
- **测试统计**：`3 passed, 0 failed, 0 skipped`（6.01s）

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `platform-boundary.md`）

- [x] **文件边界**：本轮业务与测试改动严格限定在 `compare_dialog.py`、`main_window.py`、`tests/test_compare_dialog.py` 3 个 US-19 计划文件内。*注：`uv.lock` 为 `uv run` 自动重写，提交前请执行 `git checkout -- uv.lock` 还原。*
- [x] **禁止触碰**：`src/photo_recycle/ui/burst_compare.py` 零改动；未引入任何彩色 Emoji；未改动 SQLite Schema 或扫描/聚类算法；保留既有异步全分辨率解码、同步缩放/平移、`align_focus_100()`、`apply_dark_title_bar` 与 `statuses_changed`。
- [x] **无顺手重构**：所有变更均精准对应 US-19 v2.1 需求，无无关重构。
- [x] **跨平台隔离**：纯 Layer 1 共用 UI，零 `if sys.platform` 判断；`from __future__ import annotations` 与 PEP 604 类型注解完整。
- [x] **Gate 2 合规**：无 Schema 变更、无核心 API 破坏、无新增第三方依赖。
- [x] **同步与边界专项审计**：
  - `refresh_statuses_from_db()` 只读 `self.db.get_photos_by_ids(...)`（已按 `_chunks` 分块加锁查询，大列表不触发 SQLite 参数上限），原地更新 `self.photos` / `self._by_id` 共享记录对象的 `review_status`，绝不写库。
  - `MainWindow.refresh_grid()` 的早返回分支（L483-L496）仅在切换根目录尚未选中文件夹、网格清空时触发，不涉及状态修改；常规分支（L525-L526）覆盖所有批量标记（待删可见、连拍非最佳、星级保护、DNG 保护、清除待删、清理删除、隔离区恢复）后的对比窗同步；`_mark_selected()` 与 `_on_inspector_mark()` 覆盖单张/多选标记与检查器按钮同步。
  - 对比窗关闭时通过 `QDialog.closeEvent -> finished -> _on_compare_dialog_closed` 置空 `self._compare_dialog = None`，不会调用已关闭对话框。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-3 | `Minor` | `src/photo_recycle/ui/inspector_panel.py:L853-L865` | （第 2 轮沿用）当前筛选网格仅显示 1 张照片且带 `burst_group_id` 时，`btn_burst_compare` 可点击但因 `len(records) < 2` 静默无动作（不崩溃）。 | 可选后续优化，不影响本次验收。 |
| D-4 | `Minor` | `src/photo_recycle/ui/compare_dialog.py:L277-L278` | `__init__` 中 `self.refresh_statuses_from_db()` 位于 `self._build_ui()` 之后且紧邻 `self._refresh_all()`，因 `hasattr(self, "lbl_left_status")` 为 `True`，会导致初始化阶段 `_refresh_headers_and_views(reload_left=False, reload_right=False)` 与 `_refresh_filmstrip()` 执行两次（虽然不会触发重复解码，但在超大列表打开时会多建一次胶片条）。 | 可选后续优化：将 `self.refresh_statuses_from_db()` 移至 `self._build_ui()` 之前，或新增 `refresh_ui: bool = True` 参数并在 `__init__` 传 `False`；不影响本次验收。 |

*(本轮零 `Blocker` / 零 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-19: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭；提交前请执行 `git checkout -- uv.lock` 避免带入 `uv run` 自动变更）
- **给 PO 的人工验证建议**：
  1. 在主窗口预先将若干照片分别标为「保留 (P)」和「待删 (X)」，随后直接打开「连拍对比 (C)」：确认既有标记完整保留未被清空，左右卡片右上角高对比度显示绿色 `状态: 已保留` / 红色 `状态: 待删` / 灰色 `状态: 未审阅` 徽章且不被底部按钮裁切，底部缩略图条对应显示绿色/红色文字与底色；
  2. 保持非模态对比窗口打开，回到主窗口对当前对比中的照片按 `P` / `X` 或点击检查器标记按钮：确认对比窗口顶部状态徽章与底部缩略图条实时同步更新，且图片缩放/画面无闪烁重载。
