# REV-36：US-36 独立质量审查报告

- **Review ID**：`REV-36`
- **关联 Story**：`US-36`（Spec：[US-36.md](../specs/US-36.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及业务/测试/发布文件清单（共 7 个，与 Spec 计划清单 100% 一致）：
  - `src/photo_recycle/ui/compare_dialog.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_compare_dialog.py`
  - `pyproject.toml`
  - `src/photo_recycle/__init__.py`
  - `CHANGELOG.md`
  - `README.md`
  - *(另 `.scrum/specs/US-36.md` 与 `.scrum/sprint-board.md` 仅为 Coordinator 看板状态追踪更新，未触碰其他代码、测试或配置；`git diff uv.lock` 与 `git diff src/photo_recycle/storage/database.py` 均为空。)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 底部胶片条单次构建 + 原地增量更新（不调用 `clear()`）+ 后台异步缩略图加载，切候选/切锁/标状态时对象实例不变且文本/颜色/选中项无残色 | diff 审阅 + 单测执行 | `PASS` | `compare_dialog.py:L50-L73`, `L1107-L1240`：`_init_filmstrip()` 单次构建 `_film_items`，`_FilmThumbTask` 后台仅读 `QImage`、主线程转 `QPixmap`/`QIcon`；`_refresh_filmstrip()` 绝不调 `clear()` 并追踪 `(_prev_film_locked_id, _prev_film_active_id)`，`_update_filmstrip_item()` 使用 `setData(ForegroundRole/BackgroundRole, None)` 清除残色；单测 `test_compare_dialog_incremental_filmstrip_never_clears_or_rebuilds_items` 通过 |
| AC-2 | 接入共享 `FullResImageCache`（向后兼容可选参数），命中缓存 0 次调用 `decode_full_resolution`，未命中解码回填缓存；自动按 `[next_unseen_id, prev_id]` 预读相邻候选（2 图时不做无效预读）；关闭对比窗绝不误关共享缓存；`MainWindow` 全部入口正确注入并连 `focus_detected` | diff 审阅 + 单测执行 | `PASS` | `compare_dialog.py:L286-L295`, `L372-L395`, `L788-L850`, `L1094-L1105`；`main_window.py:L1620-L1664`, `L1799-L1818`（`open_list_compare`、`open_photo_compare`、`open_burst_compare` 及由 `_on_inspect_dialog_compare_pk` 路由的入口均已注入 `image_cache=self.full_res_cache` 并连接 `_on_inspector_focus_detected`）；单测 `test_compare_dialog_shared_image_cache_hit_prefetch_and_lifecycle` 通过 |
| AC-3 | 左右侧底栏最左侧（`addStretch(1)` 前）新增 `btn_left_refine_focus` / `btn_right_refine_focus`，后台复用 `_FocusRefineTask` 与缓存图执行 2048px 精修；精修中禁用并显示 `"精修中…"`、完成/切图/`swap_sides()` 防串位并恢复；升档写库、刷新头部标签、发射 `focus_detected`，对齐焦点模式下自动更新 `_sync_offset` 并重新居中且不破坏 `3e98e50` 拖动保持对齐语义 | diff 审阅 + 单测执行 | `PASS` | `compare_dialog.py:L584-L590`, `L655-L661`, `L864-L974`, `L1088-L1091`, `L1333-L1340`；单测 `test_compare_dialog_refine_focus_buttons_upgrade_db_signal_and_realign` 与 `test_compare_dialog_align_focus_100_preserves_offset_on_pan_and_switch` 均通过 |
| AC-4 | `pyproject.toml`、`__init__.py`、`CHANGELOG.md`、`README.md` 同步升级至 `0.4.0`，零新增依赖，`uv.lock` 无修改 | diff 审阅 + 单测执行 | `PASS` | `pyproject.toml:L3` 仅改 `version = "0.4.0"`，`src/photo_recycle/__init__.py:L3` 改为 `"0.4.0"`，`CHANGELOG.md:L5-L19` 新增 `## [0.4.0]`，`README.md:L6,L18-L23` 更新徽标与 `## v0.4.0 更新`；`git diff uv.lock` 为空；`tests/test_version.py` 通过 |
| AC-5 | 专项回归与全量回归验证 | 实测执行 | `PASS` | 专项回归 `41 passed`（退出码 `0`）；全量回归 `174 passed, 2 failed`，2 个失败均确认属于 `tests/test_win_ui.py` 的既有 `HEAD` 基线/Windows 宿主剪贴板环境问题（详见第 2 节），与 `US-36` 无关 |

## 2. 自动化测试执行记录

### 2.1 专项回归（US-36 验收命令 #1）

```powershell
uv run --no-sync --python 3.12 pytest tests/test_compare_dialog.py tests/test_inspect_dialog.py tests/test_full_res_cache.py tests/test_thumb_scrolling.py tests/test_focus_detector.py tests/test_version.py -v; Write-Output "SPEC_EXIT=$LASTEXITCODE"
```

- **退出码**：`0`（`SPEC_EXIT=0`）
- **测试统计**：`41 passed in 14.68s`（`0 failed, 0 skipped`）

### 2.2 全量回归与 `uv.lock` 校验（US-36 验收命令 #2）

```powershell
uv run --no-sync --python 3.12 pytest -v; Write-Output "ALL_EXIT=$LASTEXITCODE"; git diff uv.lock
```

- **退出码**：`1`（`ALL_EXIT=1`），`git diff uv.lock` 输出为空
- **测试统计**：`174 passed, 2 failed, 4 warnings in 81.94s`
- **2 个非本次改动引入的既有/环境失败核实**（已通过 `git diff -- tests/test_win_ui.py src/photo_recycle/main.py` 确认为空，`US-36` 未触碰相关文件）：
  1. `tests/test_win_ui.py::test_dark_palette_and_fusion_style_applied`：`ValueError: substring not found`（`tests/test_win_ui.py:195` 断言 `main_source.index("QApplication(sys.argv)")`，为既有的 `HEAD` 基线失败）。
  2. `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`：Windows 宿主剪贴板占用报错 `OleSetClipboard: Failed to set mime data (text/plain) on clipboard: COM error 0x800401d0: OpenClipboard`（环境因素，与 `US-36` 无关）。
- 除上述 2 项既有/环境问题外，全量其余 **174 项用例 100% 通过**。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际业务/测试/发布 `git diff` 严格限定在 `US-36` 计划的 7 个文件内，无无关文件改动；`pyproject.toml` 仅改版本号、`uv.lock` 无变更、`storage/database.py` 未改动。
- [x] **禁止触碰**：未破坏既有 PK 逻辑（单调进度、原地切锁自动标旧锁待删、`[键1]`/`[键2]`、星级点选、`3e98e50` 对齐焦点拖动相对偏移保持与 `test_compare_dialog.py` 全部既有 7 条测试全部通过）；保持 `PhotoCompareDialog(..., image_cache=None)` 默认构造兼容。
- [x] **无顺手重构**：无未经 Spec 授权的无关重写或重命名。
- [x] **跨平台隔离**：本次 diff 零新增 `sys.platform` 分支，所有改动均位于第一层双端共用代码，未破坏 macOS/Windows 兼容；后台线程仅操作 `QImage`，严守不在工作线程创建 `QPixmap`/`QIcon` 红线。
- [x] **Gate 2 合规**：未修改 SQLite Schema、未新增任何第三方依赖、未破坏公共 API 契约。
- [x] **错误处理与生命周期安全**：`_FilmThumbTask` / `_CompareDecodeTask` / `_FocusRefineTask` 均隔离单图异常不崩 UI；`shutdown()` 阻断三组信号、清理并等待 `_pool` 与 `_thumb_pool`，仅关闭自建缓存绝不关闭外部共享 `FullResImageCache`，所有槽函数均检查 `_shutdown_event`。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/ui/compare_dialog.py:L67-L73`, `L1166-L1174` | `_FilmThumbTask.run()` 在缩略图文件损坏（`qimg.isNull()`）或读盘抛异常时静默返回、未发出信号，导致该 `photo_id` 会留在 `self._film_icon_inflight` 中直至窗口关闭（同时 `_on_film_thumb_loaded` 中的 `or image.isNull()` 分支成为不可达代码）。客观上该行为避免了滚动时对坏图反复重排 IO，不影响正确性与退出安全，仅属状态集合维护不够对称的轻微瑕疵。 | 非阻塞项，后续迭代可选在 `_FilmThumbTask` 异常/空图时发射 `QImage()` 并在主线程标记失败集合以释放 `_film_icon_inflight`，并在 `shutdown()` 顺手清空 `_inflight_ids` / `_film_icon_inflight`。 |

*(零 Blocker，零 Major。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-36: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭并推进 `v0.4.0` 发布收官）
- **给 PO 的人工验证建议（若 PASS）**：
  - 打开包含 100+ 张照片的目录进入双图 PK 对比窗，连续快速按 `→` / `←` / `X` / `P` / `L` 并拖动底部胶片条，确认界面零卡顿、胶片条缩略图平滑异步补齐且状态徽章/背景色无残色。
  - 在对比窗点击「对齐焦点 100%」后，分别点击左右底栏最左侧的「精修焦点」按钮，确认按钮切换为 `"精修中…"` 并恢复、头部焦点标签升级、两侧自动保持焦点居中对齐，且关闭对比窗后主窗口检查器/独立检视窗仍可复用共享缓存无异常。
