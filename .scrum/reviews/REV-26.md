# REV-26：US-26 独立质量审查报告

- **Review ID**：`REV-26`
- **关联 Story**：`US-26`（Spec：[US-26.md](../specs/US-26.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及业务/测试/配置/文档文件清单（严格匹配 Spec 计划 5 文件；已忽略 Coordinator 维护的 `.scrum/sprint-board.md`、`.scrum/specs/US-26.md` 及既有 `.gitignore`）：
  - `src/photo_recycle/ui/inspector_panel.py`
  - `src/photo_recycle/ui/main_window.py`
  - `pyproject.toml`
  - `docs/PRODUCT_ROADMAP.md`
  - `tests/test_focus_detector.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `_focus_label_tier` 正确分级：`"人眼"` / `"鸟眼"` / `"猫眼"` 为 Tier 3，`"鸟"` / `"人物"` / `"汽车"` 为 Tier 2，`"主体"` 为 Tier 1，`"中心"` / `"锐度焦点"` / `""` 为 Tier 0 | diff 审阅 + 单测执行 | `PASS` | `inspector_panel.py:L37-L57` 实现完整，`_COARSE_FOCUS_LABELS` 覆盖 `""`/`"自动焦点"`/`"中心"`/`"锐度焦点"`；`test_inspector_full_res_refines_coarse_focus_only_on_tier_upgrade` 全量断言通过 |
| AC-2 | 缓存 `(0.30, 0.30, "鸟")`（Tier 2）加载全分辨率原图时：精修返回 `(0.42, 0.25, "鸟眼")`（Tier 3）须更新焦点、100% 视图居中至 `(0.42, 0.25)` 并发射 `focus_detected`；返回 Tier ≤ 2（如 `"中心"` 或 `"鸟"`）须保留旧焦点且不发射 `focus_detected` | diff 审阅 + 单测执行 | `PASS` | `inspector_panel.py:L110-L135` 严格采用 `_focus_label_tier(new_label) > _focus_label_tier(label)` 判定，`InspectorPanel._on_full_res_loaded`（`L919-L945`）同步居中 100% 视图并发射 `focus_detected`；`main_window.py:L1459-L1475` 写库+更新模型/Inspector 内存记录+调度便携索引且不重置网格；单测全部通过 |
| AC-3 | 缓存焦点已是 `"人眼"` 或 `"鸟眼"`（Tier 3）时，加载全分辨率原图**不得**调用 `detect_smart_focus` | diff 审阅 + 单测执行 | `PASS` | `_should_refine_cached_focus`（`inspector_panel.py:L60-L64`）对 Tier 3 返回 `False`，直接跳过缩放与 `detect_smart_focus`；`test_inspector_skips_full_res_refine_when_eye_focus_already_cached` 使用 `fail_if_called` 守卫实测验证 `"人眼"` 与 `"鸟眼"` 均 0 次调用 |
| AC-4 | `pyproject.toml` 中 `version == "0.3.0"`，且 `tests/test_focus_detector.py` 新增并通过至少 2 个指定测试函数 | diff 审阅 + 单测执行 | `PASS` | `pyproject.toml:L3` 为 `version = "0.3.0"`（无任何依赖变动）；2 个指定测试函数已新增于 `tests/test_focus_detector.py:L477-L616` 并全部通过 |
| AC-5 | 指定 PowerShell 5.1 验收命令（含 `--no-sync`）全部通过（退出码 0），且 `git diff` 仅包含计划 5 个文件 | 实测执行 + `git status/diff` | `PASS` | 验收命令退出码 `0`（37 passed）；附加回归 `tests/test_inspect_dialog.py` 退出码 `0`（3 passed）；`uv.lock` 未变动，文件边界完全合规 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的 Spec 验收命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_saliency.py tests/test_animal_eye.py tests/test_ort_provider.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`37 passed, 0 failed, 0 skipped`（耗时 `7.39s`）

附加回归验证（验证 `PhotoInspectDialog` 共享 `_FullResTask` 零回归与 `uv.lock` 未被改写）：

```powershell
uv run --no-sync --python 3.12 pytest tests/test_inspect_dialog.py -v; git status -s uv.lock
```

- **退出码**：`0`
- **测试统计**：`3 passed, 0 failed, 0 skipped`（耗时 `2.87s`），`uv.lock` 无任何变更。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：业务/测试/配置/文档 `git diff` 严格限定在 `US-26` 计划的 5 个文件内；`uv.lock` 100% 未触碰；零 `.onnx` 文件被追踪或暂存。
- [x] **禁止触碰**：`storage/database.py`、`core/scanner.py`、`core/focus_detector.py`、`core/yolo_detector.py`、`core/ai/`、`ui/inspect_dialog.py`、`src/photo_recycle/__init__.py` 均 100% 未触碰。
- [x] **无顺手重构**：所有改动紧扣 US-26 契约；`_FullResTask.__init__` 新增关键字参数 `enable_full_res_refine: bool = True` 完全向后兼容，`PhotoInspectDialog` 无须修改即可自动继承全分辨率精修与 `focus_detected` 回写闭环。
- [x] **切图取消与性能护栏**：`_resize_for_focus_refine` 对长边超过 `2048px` 的原图使用 `cv2.INTER_AREA` 降采样且不破坏用于展示的原图 `rgb`；`_FullResTask.run()` 在解码前、解码后、精修前、精修后、构造 `QImage` 前及发射信号前均检查 `shutdown_event.is_set() or is_stale(req_id)`，连按方向键零卡顿。
- [x] **跨平台隔离**：本次 diff 未引入任何 `sys.platform` 分支，100% 属第 1 层双端共享代码；未影响便携索引 POSIX 语义与 macOS 兼容性。
- [x] **Gate 2 合规**：未修改 SQLite Schema，未新增/修改任何第三方依赖（`pyproject.toml` 仅修改 `version` 一行）。
- [x] **错误处理**：`_FullResTask.run()` 保持异常隔离，单图解码/精修异常不会导致线程或 UI 崩溃。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor`（非阻塞 / Gate 4 信息提示） | `src/photo_recycle/__init__.py:L3` | `pyproject.toml` 已按 Spec 升级为 `0.3.0`，但 `__init__.py` 中 `__version__` 仍为 `"0.2.0"`。由于 `US-26.md` 严格限定仅改 5 个文件且未列入 `__init__.py`，Developer 遵守边界未改动完全合规。 | 无需返工 US-26；建议 PO 在 Gate 4 收官或后续维护提交中同步更新 `__init__.py` 的 `__version__` 为 `"0.3.0"`，以保持运行时版本号与包元数据一致。 |

*(无 Blocker / Major 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-26: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭并完成 `v0.3.0` 版本收官）
- **给 PO 的人工验证建议**：
  1. 在桌面端打开含远景飞鸟/人物（扫描阶段焦点标签为 `"鸟"` / `"人物"` / `"主体"` / `"中心"`）的图库，点选照片或在独立检视窗（双击）打开，确认 100% 细节加载完成后若检测到眼部会自动升级标签并居中到眼部，且主网格不闪烁、不重置滚动位置；切走再切回该图时不再重复精修。
  2. 决定是否在最终打 `v0.3.0` tag 前一并把 `src/photo_recycle/__init__.py` 的 `__version__` 同步为 `"0.3.0"`（见 D-1）。
