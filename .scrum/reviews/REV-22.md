# REV-22：US-22 独立质量审查报告

- **Review ID**：`REV-22`
- **关联 Story**：`US-22`（Spec：[US-22.md](../specs/US-22.md)）
- **审查轮次**：`第 2 轮（复审通过）`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/ui/photo_model.py`
  - `src/photo_recycle/ui/inspector_panel.py`
  - `src/photo_recycle/ui/inspect_dialog.py`
  - `src/photo_recycle/ui/compare_dialog.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_rating.py`
  - *(注：`.scrum/sprint-board.md` 为 Coordinator 状态跟踪更新；`uv.lock` 为本机 `uv run` 自动触碰，`pyproject.toml` 无任何改动，提交时切勿纳入无关的 `uv.lock` 漂移。)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 在 `MainWindow`（`StarRatingWidget`/右键菜单/`set_photos_rating`）、`PhotoInspectDialog` 及 `PhotoCompareDialog` 中改星/清零，实时写回 `.xmp` 或无损内嵌 XMP，SQLite/网格/检查器/独立检视窗/对比窗同步刷新 | 单测 + diff 审阅 | `PASS` | 第 1 轮 D-2 已修复：`main_window.py:L1331-L1359` 在 `write_star_rating()` 实际改写配对 JPG（位于 `res.modified_files`）时，通过 `db.get_paired_photos()` + `os.stat(to_fs_path(...))` 同步配对 JPG 的 DB `rating`/`file_size`/`mtime_ns` 及 `PhotoListModel`，且返回值 `succeeded_count` 仍严格按调用方 `unique_ids` 统计；`test_ui_star_rating_edit_persists_to_disk_and_syncs_inspect_dialog` 与 `test_ui_paired_raw_jpg_rating_syncs_both_db_and_model` 均验证通过 |
| AC-2 | 多选批量打星生效；单图写盘抛 `PermissionError` 时该图 DB 星级不被篡改且返回错误消息 | 单测 + diff 审阅 | `PASS` | 第 1 轮 D-1 已修复：`main_window.py:L1367-L1376` 在 `model_update_ids or errors` 时同步回滚/刷新 `inspector.star_rating` 及已打开的 `PhotoInspectDialog` / `PhotoCompareDialog`，确保点击 `StarRatingWidget` 遭遇 `PermissionError` 时三处 UI 控件均准确回滚回权威 DB 星级；`test_ui_batch_star_rating_and_write_error_isolation` 全量覆盖并验证通过 |
| AC-3 | `tests/test_rating.py` 新增 2 个端到端 UI 回归测试且全部通过 | 单测执行 | `PASS` | `test_ui_star_rating_edit_persists_to_disk_and_syncs_inspect_dialog`、`test_ui_batch_star_rating_and_write_error_isolation`（含 D-1 三界面失败回滚断言）及新增的 `test_ui_paired_raw_jpg_rating_syncs_both_db_and_model`（覆盖 D-2）全部通过 |
| AC-4 | 执行 Spec 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节（29 passed, 1 deselected, exit code 0；附加回归 `test_ui_model.py` + `test_multiselect.py` 5 passed） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的 Spec 验收命令（PowerShell 5.1，第 2 轮）
uv run --python 3.12 pytest tests/test_rating_writer.py tests/test_inspect_dialog.py tests/test_compare_dialog.py tests/test_rating.py -k "not test_scanner_rating_sync_burst_priority_and_keep_protection" -v
```

- **退出码**：`0`
- **测试统计**：`29 passed, 0 failed, 1 deselected`（`test_scanner_rating_sync_burst_priority_and_keep_protection` 按 Spec 说明排除，为 `HEAD` 既有连拍聚类问题）

```powershell
# 附加回归检查（UI 模型与多选交互，第 2 轮）
uv run --python 3.12 pytest tests/test_ui_model.py tests/test_multiselect.py -v
```

- **退出码**：`0`
- **测试统计**：`5 passed, 0 failed, 0 skipped`

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：所有业务与测试改动严格落在 `US-22` 计划改动清单的 6 个文件内（`.scrum/sprint-board.md` 为看板更新，`uv.lock` 为 `uv run` 自动变更且 `pyproject.toml` 未改动）
- [x] **禁止触碰**：`compare_dialog.py` 中 `1`/`2` 保留快捷键原封不动；`core/rating_writer.py` 与 SQLite Schema 未触碰；既有 `objectName` 未破坏
- [x] **无顺手重构**：无未经授权的重命名、格式化或无关逻辑重写
- [x] **跨平台隔离**：未引入任何 `sys.platform` 分支，路径比较与 stat 统一经 `normalize_path_key` / `to_fs_path` 适配层（兼容 Windows 长路径/大小写不敏感与 macOS POSIX）；仅使用单码点 `★`/`☆`/`×`（无彩色 Emoji）；`0`–`5` 快捷键绑定在 `self.splitter`（`WidgetWithChildrenShortcut`）避免在 `FilterBar` 搜索框误触；右键菜单 lambda 均正确按值绑定循环变量
- [x] **Gate 2 合规**：无 SQLite Schema 变更、无新增第三方依赖、公共类/方法/信号契约与 `US-22.md` 第 3 节完全一致
- [x] **错误处理**：单图写盘失败严格隔离（不污染 DB 与同批其他照片），且三处 UI 星级控件在写盘失败时自动回滚至权威 DB 状态；配对 RAW+JPG 同步写盘后双端 DB 与内存模型保持完全一致

## 4. 缺陷清单（Defects）

### 第 1 轮缺陷复核关闭记录
- ~~D-1（Major）~~：**已修复并验证关闭**（`src/photo_recycle/ui/main_window.py:L1367-L1376`、`tests/test_rating.py:L358-L384`）
- ~~D-2（Major）~~：**已修复并验证关闭**（`src/photo_recycle/ui/main_window.py:L1331-L1359`、`tests/test_rating.py:L388-L493`）

### 当前残留缺陷

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-3 | `Minor` | `uv.lock` | 本机执行 `uv run` 触发了 `uv.lock` 的自动改写（`revision = 5` → `3` 及平台依赖展开），`pyproject.toml` 无改动。 | 仅作提交提醒：本地 commit 本 Story 时仅暂存 US-22 计划文件与 `.scrum/` 文档，切勿提交无关的 `uv.lock` 漂移。 |

*(无 Blocker / Major 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-22: Review → PO Acceptance`（全部 AC 通过、零 Blocker/Major 缺陷，可按 `/teamwork` 流程本地 commit 后停在里程碑级 Gate 4 或直接进入下一 Story）
- **给 PO 的人工验证建议（若 PASS）**：
  1. 在主窗口选中照片后分别测试点击右侧检查器 `StarRatingWidget`（含悬浮高亮、再点当前星清零与 `×` 清除）、选中多张按 `0`–`5` 快捷键及右键「设置星级」子菜单，并确认在顶部搜索框输入数字 `0`–`5` 时不会误触打星；
  2. 打开独立检视窗（`PhotoInspectDialog`）测试 `0`–`5` 与点星同步，以及打开双图锁定对比窗（`PhotoCompareDialog`）测试左右两侧点星同步，同时确认键盘 `1`/`2` 仍保持「保留左图 / 保留右图」。
