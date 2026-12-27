# REV-35：US-35 独立质量审查报告

- **Review ID**：`REV-35`
- **关联 Story**：`US-35`（Spec：[US-35.md](../specs/US-35.md)）
- **审查轮次**：`第 2 轮`（第 1 轮发现 `D-1` `Major` 与 `D-2` `Minor` 后返工复审，本轮已全部闭环）
- **审查范围**：本次 `git diff` 实际涉及业务/测试文件清单（另 `.scrum/specs/US-35.md` 与 `.scrum/sprint-board.md` 为 Coordinator 状态追踪更新）：
  - `src/photo_recycle/ui/photo_model.py`
  - `src/photo_recycle/ui/photo_delegate.py`
  - `src/photo_recycle/ui/photo_grid.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_thumb_scrolling.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | **主线程零磁盘 IO**：`PhotoListModel.data(idx, ThumbnailRole)` 未命中内存缓存时，主线程 0 次调用 `thumb_cache.get_thumb_path` / `Path.is_file` | diff 审阅 + 单测执行 | `PASS` | `photo_model.py:L470-L488`（`_get_or_request_pixmap`）与 `L449-L468`（`_maybe_queue_record`）仅查内存状态集合并入队 `_fast_pool`，零磁盘 IO；`test_photo_model_main_thread_performs_zero_disk_io` 通过 |
| AC-2 | **零每帧缩放**：后台按卡片尺寸 + DPR 预缩放 `QImage`、主线程转 `QPixmap` 并 `setDevicePixelRatio(dpr)`；`PhotoCardDelegate.paint()` 跳过 `scaled()` 且 `set_target_thumb_size()` 仅在尺寸/DPR 真变化时清缓存 | diff 审阅 + 单测执行 | `PASS` | `photo_model.py:L36-L48, L284-L300, L546-L565` 与 `photo_delegate.py:L14-L15, L62-L84` 完全符合契约，96 DPI 徽章布局（`setPixelSize`）未受损；`test_thumbnail_prescaled_in_background_and_delegate_skips_scaling` 与 `test_photo_delegate_uses_pixel_size_fonts_and_paints_cleanly` 均通过 |
| AC-3 | **快慢池隔离**：2 个缺失 WebP 的慢任务阻塞在 `_slow_pool`（2 线程）时，`_fast_pool`（`min(8, max(4, cpu_count))` 线程）1 秒内完成本地 WebP 加载并刷新 `ThumbnailRole` | diff 审阅 + 单测执行 | `PASS` | `_FastThumbTask` 绝不解码原图/RAW，缺失时经 `needs_slow` 转交 `_slow_pool`；两池均具备外层 `try/except/finally` 异常释放 `_pending_keys` 兜底；`test_fast_pool_not_blocked_by_slow_thumb_generation` 与 `test_pending_keys_released_on_fast_and_slow_io_errors` 通过 |
| AC-4 | **视口预取**：`PhotoGridView` 显示/滚动/缩放/重置/筛选刷新后自动预取可见区及上下 2 屏缓冲区缩略图至内存 LRU，且既有禁用框选/多选/双击交互完好 | diff 审阅 + 单测执行 | `PASS` | `photo_grid.py:L30-L103` 与 `main_window.py:L578` 正确触发 `trigger_viewport_prefetch()`（两处 `QTimer.singleShot` 已绑定 `self` 上下文，空模型与零视口尺寸无除零，且 `buffer_items = max(24, visible_count * 2)`）；`test_grid_viewport_prefetch_warms_adjacent_thumbnails`、`test_multiselect.py`（3/3）均通过 |
| AC-5 | `tests/test_thumb_scrolling.py` 包含并全部通过 Spec 规定的 5 个用例（及第 2 轮新增回归用例） | 单测执行 | `PASS` | 6/6 全部通过：Spec 要求 5 项 + 新增 `test_pending_keys_released_on_fast_and_slow_io_errors`（验证快/慢池 `PermissionError` 释放 `_pending_keys` 且不永久拉黑 `_missing_keys`、故障恢复后重试成功） |
| AC-6 | 执行 Spec 验收命令全部通过且不污染 `uv.lock` | 实测执行 | `PASS`（注：2 项既有非关联基线失败详见第 2 节） | 与 `US-35` 相关的 `test_thumb_scrolling.py`（6/6）、`test_ui_model.py`（2/2）、`test_multiselect.py`（3/3）共 `11 passed`（退出码 `0`），`test_win_ui.py` 其余 8/8 全部通过；`git diff uv.lock` 为空 |

## 2. 自动化测试执行记录（第 2 轮复审）

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_thumb_scrolling.py tests/test_ui_model.py tests/test_multiselect.py -v; Write-Output "CORE_EXIT=$LASTEXITCODE"
uv run --no-sync --python 3.12 pytest tests/test_thumb_scrolling.py tests/test_ui_model.py tests/test_multiselect.py tests/test_win_ui.py -v; Write-Output "FULL_EXIT=$LASTEXITCODE"
git diff uv.lock
```

- **核心回归（`test_thumb_scrolling.py` + `test_ui_model.py` + `test_multiselect.py`）**：
  - **退出码**：`0`（`CORE_EXIT=0`）
  - **测试统计**：`11 passed in 11.85s`（0 failed, 0 skipped）
- **完整 Spec 命令（含 `test_win_ui.py`）**：
  - **退出码**：`1`（`FULL_EXIT=1`）
  - **测试统计**：`19 passed, 2 failed, 0 skipped, 4 warnings in 13.42s`
  - **`git diff uv.lock`**：空输出（零污染）
- **2 项非 `US-35` 既有基线/环境失败独立核验**（已确认 `git diff tests/test_win_ui.py src/photo_recycle/main.py` 为空，与 [REV-32.md](REV-32.md) 记录完全一致）：
  1. `tests/test_win_ui.py::test_dark_palette_and_fusion_style_applied`（`tests/test_win_ui.py:195`）：`ValueError: substring not found`（查找字面量 `"QApplication(sys.argv)"`，而 `src/photo_recycle/main.py` 自 `v0.2.0` 起改为 `QApplication([sys.argv[0], *args])`），属既有 `HEAD` 基线漂移。
  2. `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`（`tests/test_win_ui.py:624`）：触发 Windows 宿主剪贴板占用 `QtWarningMsg: OleSetClipboard: Failed to set mime data (text/plain) on clipboard: COM error 0x800401d0: OpenClipboard`，属宿主环境 COM 锁竞争，与 `US-35` 无关。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际业务/测试 `git diff` 严格限定在 `US-35`「计划改动文件清单」的 5 个文件内，无无关改动。
- [x] **禁止触碰**：`ThumbCache` 磁盘格式与 `THUMB_MAX_DIM = 400`、`PhotoGridView` 既有禁用框选/Shift/Ctrl/双击交互、`PhotoRecordRole` / `ThumbnailRole` 及 `PhotoListModel` 公开签名均 100% 保留。
- [x] **无顺手重构**：无未经 Spec 授权的重命名、格式化或无关逻辑重写。
- [x] **跨平台隔离**：零新增 `sys.platform` 分支；`QImage` 后台缩放 + 主线程 `setDevicePixelRatio(dpr)` 兼容 macOS Retina 与 Windows 高 DPI；未破坏 macOS 兼容。
- [x] **Gate 2 合规**：无 SQLite Schema 变更、无核心数据契约破坏、无新依赖（`pyproject.toml` 与 `uv.lock` 零改动）。
- [x] **错误处理**：`_FastThumbTask.run()` 与 `_SlowThumbTask.run()` 均通过 `dispatched`/`mark_missing` + 外层 `try ... except Exception: ... finally:` 保证任意非 shutdown 异常/早退/缺失路径 100% 清理 `_pending_keys`，并正确区分瞬态 IO（`PermissionError`/`OSError` -> `mark_missing=False` 可重试）与真缺失/损坏解码（`FileNotFoundError`/非 IO 异常/`isNull()` -> `mark_missing=True`）。

## 4. 缺陷清单（Defects）

### 第 2 轮现存缺陷

无缺陷（0 Blocker，0 Major，0 Minor）。

### 第 1 轮缺陷闭环验证记录

| 编号 | 原严重程度 | 文件与行号 | 原问题描述 | 第 2 轮复核结果 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Major` | `src/photo_recycle/ui/photo_model.py:L84-L132, L162-L214` | 快/慢池 `run()` 中 `get_thumb_path()`、`src.is_file()`、`QImage()` 等位于 `try/except` 之外，`PermissionError`/SMB `OSError` 会逃逸导致 `_pending_keys` 永久泄漏。 | **已闭环（Verified Fixed）**：两类任务均改用外层 `try/except/finally` + `dispatched`/`mark_missing` 守卫，所有非 shutdown 退出路径严格发射 `loaded`/`needs_slow`/`failed` 三选一；`_SlowThumbTask` 精确区分 `FileNotFoundError`（`mark_missing=True`）、`(PermissionError, OSError)`（`mark_missing=False`）及其他解码异常（`mark_missing=True`）；新增 `test_pending_keys_released_on_fast_and_slow_io_errors` 通过。 |
| D-2 | `Minor` | `src/photo_recycle/ui/photo_grid.py:L42, L46` | `QTimer.singleShot(0, self.trigger_viewport_prefetch)` 未绑定 `self` 上下文，控件先销毁时会触发 `RuntimeError`。 | **已闭环（Verified Fixed）**：两处均已改为 `QTimer.singleShot(0, self, self.trigger_viewport_prefetch)`，生命周期自动绑定至 `PhotoGridView`。 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-35: Review → PO Acceptance`（遵循 Sprint 7 `/teamwork` 策略可先本地 `auto-commit`，最终随 Sprint 7 里程碑停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议**：
  1. 在 Windows / macOS 打开含数百至数千张照片的本地或 SMB/NAS 目录，快速拖动照片网格滚动条，核验 60FPS 顺滑滚动、上下屏提前预热、无卡片永久卡在「加载中…」。
  2. 在高 DPI（Windows 125%/150% 或 macOS Retina 2.0x）下核验卡片缩略图清晰锐利、徽章文字无裁切，且 Shift 线性多选、Ctrl/Cmd 切换、空隙点击不触发框选与双击检视窗均正常。
