# REV-33：US-33 独立质量审查报告

- **Review ID**：`REV-33`
- **关联 Story**：`US-33`（Spec：[US-33.md](../specs/US-33.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及的代码/测试文件清单（不含 Coordinator 看板与 Spec 状态更新）：
  - `src/photo_recycle/ui/inspector_panel.py`
  - `src/photo_recycle/ui/inspect_dialog.py`
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/core/decoder.py`
  - `tests/test_focus_detector.py`
  - `tests/test_inspect_dialog.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `InspectorPanel.show_photo(rec)` 与 `PhotoInspectDialog._load_photo(rec)` 对任意 Tier（含 Tier 0 `"锐度焦点"`、Tier 2 `"鸟"`、缺失焦点 `None`）默认 0 次调用 `detect_smart_focus()`，原图解码完直接显示 | diff 审阅 + 单测执行 | `PASS` | `_FullResTask.__init__` 默认 `enable_full_res_refine: bool = False`（`inspector_panel.py:L123`）；`enable_full_res_refine is False` 且 `cached_focus is None` 时直接返回 `(0.5, 0.5, "自动焦点")` 且 `newly_detected=False`（`L142-L153`）。由 `test_inspector_full_res_refines_coarse_focus_only_on_tier_upgrade`、`test_inspector_skips_full_res_refine_when_eye_focus_already_cached`、`test_inspect_dialog_default_load_zero_ai_and_manual_refine_sync` 覆盖验证 |
| AC-2 | 点击 `InspectorPanel.btn_refine_focus`（或调用 `refine_current_focus()`）后后台执行 2048px `detect_smart_focus()`；Tier 2 `"鸟"` → Tier 3 `"鸟眼"` 严格升档、更新视图并触发 `focus_detected`；低/同级结果（`"中心"`、`"鸟"`）维持原焦点且不触发 `focus_detected` | diff 审阅 + 单测执行 | `PASS` | `_FocusRefineSignals` / `_FocusRefineTask`（`inspector_panel.py:L179-L268`）复用主线程拷贝的 `QImage`（通过 `_qimage_to_rgb_array` 正确处理 `bytesPerLine()` 行对齐，已独立实测 `901×503` 非 4 字节对齐宽度），缩放到 `<=2048px` 并严格按 `_focus_label_tier(new) > _focus_label_tier(old)` 判定升档；`test_inspector_full_res_refines_coarse_focus_only_on_tier_upgrade` 全量断言通过 |
| AC-3 | 点击 `PhotoInspectDialog.btn_refine_focus` 同样完成 2048px 精修、升档居中并同步主窗口与数据库；快速切图时丢弃陈旧精修结果并恢复按钮 | diff 审阅 + 单测执行 | `PASS` | `inspect_dialog.py:L309-L313, L985-L1060` 复用 `_FocusRefineTask`，升档后居中 `loupe_100` 并发射 `focus_detected` 同步至 `MainWindow.model` 与 `PhotoDatabase`，未升档追加 `" · 已精修"`；切图 / `cancel_pending_loads` / `shutdown` 递增 `_refine_req_id` 并恢复按钮。由 `test_inspect_dialog_default_load_zero_ai_and_manual_refine_sync` 验证通过 |
| AC-4 | 在 `MainWindow` 中对当前照片按 `P`/`X`/`U` 或打星（不切换当前照片）时，`InspectorPanel._dispatch_full_res_task` 调用次数为 0，状态/星级文字实时更新且 `_full_res_pixmap` 保持不变 | diff 审阅 + 单测执行 | `PASS` | `inspector_panel.py:L1028-L1041` 新增 `refresh_current_record_meta()`；`main_window.py:L1327, L1353, L1462, L1642, L1723` 全部切换为原地刷新；`test_inspect_dialog_default_load_zero_ai_and_manual_refine_sync` 中 spy 断言 `spy_dispatch.call_count == 0` 且 `orig_pixmap` 身份不变 |
| AC-5 | `decode_full_resolution()` 解码带 JPEG 内嵌预览的 RAW 时不调用 `extract_exif_metadata()`；命中 `ThumbFormat.BITMAP` 时才按需延迟读取一次 EXIF 方向 | diff 审阅 + 单测执行 | `PASS` | `decoder.py:L298-L378, L418-L426` 仅在 `ThumbFormat.BITMAP` 且 `exif is None` 时按需调用 `extract_exif_metadata(path, 0.0)`；`test_inspect_dialog_default_load_zero_ai_and_manual_refine_sync` mock 验证 JPEG 预览 `exif_calls == []`、BITMAP 预览 `len(exif_calls) == 1` |
| AC-6 | 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节，21 passed，退出码 0；额外回归 29 passed |

## 2. 自动化测试执行记录

```powershell
# 实际执行的 Spec 验收命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_inspect_dialog.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`21 passed, 0 failed, 0 skipped`（耗时 `14.36s`）

补充回归验证（检查 `decoder._decode_raw` 签名变更及焦点分层跨平台兼容性）：

```powershell
uv run --no-sync --python 3.12 pytest tests/test_windows_compat.py tests/test_aircraft_focus.py -v; git diff uv.lock
```

- **退出码**：`0`
- **测试统计**：`29 passed, 0 failed, 0 skipped`（耗时 `3.92s`），`git diff uv.lock` 为空。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际 `git diff` 代码与测试文件严格限定在 `US-33` 计划改动清单的 6 个文件内（`core/scanner.py`、`core/focus_detector.py`、`storage/database.py`、`ui/compare_dialog.py`、`ui/photo_model.py`、`ui/photo_delegate.py`、`ui/photo_grid.py`、`pyproject.toml`、`uv.lock` 均 100% 未触碰）。
- [x] **禁止触碰**：未触碰任何 `Out of Scope` / Do Not Touch 区域；保留了 `_focus_label_tier`、`_should_refine_cached_focus`、`_resize_for_focus_refine`、`_FullResTask` 等向后兼容符号。
- [x] **无顺手重构**：所有改动均直接服务于 `US-33` 的 4 项契约与测试，`_update_info_texts` 的抽取用于消除 `show_photo` 与 `refresh_current_record_meta` 的重复逻辑，范围克制。
- [x] **跨平台隔离**：零新增 `sys.platform` 分支；`QPixmap` 仅在主线程访问，后台线程只接收主线程拷贝的 `QImage` 并安全转换为连续 `np.ndarray`；纯 PySide6 / NumPy / Pillow 逻辑，完全兼容 macOS 与 Windows。
- [x] **Gate 2 合规**：零新增第三方依赖（`pyproject.toml` / `uv.lock` 无改动）、无 SQLite Schema 变更、无破坏性公共 API 变更。
- [x] **错误处理**：`_FocusRefineTask.run()` 捕获单图解码/推理异常并回传 `upgraded=False`，确保 UI 按钮恢复可点击不卡死在 `"精修中…"`；`shutdown()` / `cancel_pending_loads()` / 切图均递增 `_refine_req_id` 并阻塞/丢弃陈旧信号；同时通过 `_focus_upgraded_for_id` 防止先完成的精修结果被稍后返回的 `_FullResTask` 覆盖。

## 4. 缺陷清单（Defects）

无缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-33: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收或按里程碑节奏合入）
- **给 PO 的人工验证建议（若 PASS）**：
  1. 在主窗口或独立检视窗中使用方向键快速连划多张鸟类/人像/RAW 照片，确认切图即时出图无卡顿，按 `P`/`X`/`U` 或点击星级时右侧原图无闪烁重加载。
  2. 对一张扫描焦点为 `"鸟"` 或 `"锐度焦点"` 的照片点击「精修焦点」，观察按钮变为 `"精修中…"` 后自动恢复，并在识别到眼部时自动居中定位且刷新焦点标签；若未升档则保留原焦点并显示 `· 已精修`。
