# REV-34：US-34 独立质量审查报告

- **Review ID**：`REV-34`
- **关联 Story**：`US-34`（Spec：[US-34.md](../specs/US-34.md)）
- **审查轮次**：`第 2 轮`（第 1 轮因 D-1/D-2 退回返工，本轮独立复审验证全部闭环）
- **审查范围**：本次 `git diff` 与新增文件实际涉及的代码/测试清单（忽略 Coordinator 维护的 `.scrum/sprint-board.md` 与 `.scrum/specs/US-34.md`）：
  - `src/photo_recycle/ui/image_cache.py`（新增）
  - `src/photo_recycle/ui/inspector_panel.py`（修改）
  - `src/photo_recycle/ui/inspect_dialog.py`（修改）
  - `src/photo_recycle/ui/main_window.py`（修改）
  - `tests/test_full_res_cache.py`（新增）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `FullResImageCache` 严格遵守 `max_bytes` 与 `max_items` LRU 淘汰，`(path, mtime_ns, file_size)` 任一变化即未命中；`invalidate_paths()` 精确清理指定路径缓存 | 单测 + 代码审阅 | `PASS` | `src/photo_recycle/ui/image_cache.py:L73-122, L193-214`；`test_full_res_cache_lru_eviction_by_bytes_and_items` 与 `test_full_res_cache_key_invalidation_and_path_purge` 全通过；单张超 `max_bytes` 安全保留且不崩溃；使用 `normalize_path_key` 兼容 Windows 大小写不敏感路径 |
| AC-2 | `InspectorPanel` 与 `PhotoInspectDialog` 共用同一 `FullResImageCache` 时，检查器加载 A 后打开独立检视窗查看 A，`decode_full_resolution` 总调用次数为 1（0ms 同步命中） | 单测 + diff 审阅 | `PASS` | `inspector_panel.py:L1117-1133`、`inspect_dialog.py:L839-854`；命中缓存同步展示并跳过 `_full_res_timer` 与后台线程；`InspectorPanel.shutdown()` 与 `PhotoInspectDialog.shutdown()/done()/closeEvent()` 均不关闭共享 `image_cache`；`test_shared_cache_zero_redecode_between_inspector_and_inspect_dialog` 通过 |
| AC-3 | 连续向前/向后切图按 `[i+d, i+2d, i-d]` 预读，且切到已预读照片时无需再次触发异步解码 | 单测 + 并发代码审阅 | `PASS` | 第 1 轮 D-1 已修复：`image_cache.py:L68, L124-187, L208-241` 引入 `_desired_keys` 并在 `prefetch()`/`_begin_prefetch_task()`/`_is_prefetch_active()`/`_store_prefetched()`/`invalidate_paths()`/`cancel_prefetch()`/`shutdown()` 全生命周期加锁维护；在途重叠邻图既不重复入队又能在完成后落入缓存，非重叠过时任务仍被丢弃；`test_direction_aware_prefetch_populates_neighbors_and_cancels_stale` 与新增 `test_overlapping_in_flight_prefetch_is_retained_without_redecode` 均通过 |
| AC-4 | `tests/test_full_res_cache.py` 覆盖并全部通过 4 个指定用例 | 实测执行 | `PASS` | 4 个指定用例 + 第 2 轮补充的在途重叠并发用例共 5 个用例全部 `PASSED` |
| AC-5 | 执行指定验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 实测 `26 passed in 11.50s`，退出码 `0`；`git diff uv.lock` 为空（见第 2 节） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1，第 2 轮复审）
uv run --no-sync --python 3.12 pytest tests/test_full_res_cache.py tests/test_inspect_dialog.py tests/test_ui_model.py tests/test_focus_detector.py -v; $ec = $LASTEXITCODE; Write-Output "EXIT_CODE=$ec"; git diff uv.lock; exit $ec
```

- **退出码**：`0`
- **测试统计**：`26 passed, 0 failed, 0 skipped`（耗时 `11.50s`）
- **`uv.lock` 校验**：`git diff uv.lock` 输出为空（未被改动）

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际代码/测试改动严格限定在 `US-34` 计划的 5 个文件内（无无关文件改动）
- [x] **禁止触碰**：`ui/compare_dialog.py`、`ui/photo_model.py`、`ui/photo_delegate.py`、`ui/photo_grid.py`、`pyproject.toml`、`uv.lock`、`storage/database.py` 均 100% 未触碰；`InspectorPanel` 与 `PhotoInspectDialog` 构造签名完全向后兼容（`image_cache=None` 默认值）
- [x] **无顺手重构**：无未经 Spec 授权的重命名、格式化或无关重写
- [x] **跨平台隔离**：`src/` 下新增/改动代码零新增 `sys.platform` 分支；`invalidate_paths()` 通过 Layer 2 `normalize_path_key` 实现双端一致语义；后台预读线程仅构造 `QImage.copy()` 绝不触碰 `QPixmap`；`shutdown()` 与 `cancel_prefetch()` 均在无锁状态下执行 `waitForDone()` 无死锁风险
- [x] **Gate 2 合规**：无新增依赖、无 SQLite Schema 变更、无破坏性公共契约变更
- [x] **错误处理**：`_PrefetchTask.run()` 对单图解码异常做了隔离且在 `finally` 中可靠递减 `_running_counts`；`MainWindow` 清理对话框在 `dlg.exec()` 前已同步执行 `_cancel_preview_loads()` 与 `invalidate_paths(target_paths)`

## 4. 缺陷清单（Defects）

### 本轮新增缺陷
无缺陷。

### 历史缺陷闭环验证（第 1 轮 → 第 2 轮）

| 编号 | 严重程度 | 文件与行号 | 第 1 轮问题描述 | 第 2 轮复核状态与证据 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Major` | `src/photo_recycle/ui/image_cache.py:L68, L124-187, L193-241` | 在途重叠邻图预读丢失：旧代在途任务被新代 `prefetch()` 跳过重排，但又因 `gen != _prefetch_gen` 被丢弃 | **已闭环（Verified Fixed）**：维护 `self._desired_keys`，`_is_prefetch_active()` 与 `_store_prefetched()` 允许 `gen == self._prefetch_gen or key in self._desired_keys` 且校验 `inv_gen == self._invalidation_gen` 与未关闭；`cancel_prefetch()`/`shutdown()` 清空 `_desired_keys`，`invalidate_paths()` 精确剔除并递增 `_invalidation_gen`；新增确定性并发单测 `test_overlapping_in_flight_prefetch_is_retained_without_redecode` 与既有 Part C 过时取消用例全部通过 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:L1835-1841, L1881-1892` | `invalidate_paths(target_paths)` 仅在 `dlg.exec() == Accepted` 后调用，未覆盖删除中途关闭窗口中止场景 | **已闭环（Verified Fixed）**：`_on_open_cleanup_dialog()` 与 `_on_open_cleanup_non_kept_dialog()` 两处均在 `_cancel_preview_loads()` 后、`dlg.exec()` 前先调用 `self.full_res_cache.invalidate_paths(target_paths)`，且 `Accepted` 后再次清理 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-34: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭；当前处于自主团队里程碑流转策略时，可由 Coordinator 按规则推进本地 commit 并继续下一 Story）
- **给 PO 的人工验证建议**：
  - 打开包含 RAW/大尺寸 JPG 的照片目录，先在主窗口检查器按 `→` 连续浏览 3~5 张后按 `←` 回看，观察原图是否瞬时直出无闪烁；双击当前照片打开独立检视窗，确认立即显示锐利原图无重新加载提示；最后执行一次标记清理并关闭窗口确认无报错或卡死。
