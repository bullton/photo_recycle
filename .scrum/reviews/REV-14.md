# REV-14：US-14 独立质量审查报告

- **Review ID**：`REV-14`
- **关联 Story**：`US-14`（Spec：[US-14.md](../specs/US-14.md)）
- **审查轮次**：`第 2 轮（终审通过，PO 已验收关闭）`
- **基准范围**：`c419c91..HEAD`（对应提交 `401f1e0`）
- **审查范围**：本次实际涉及文件清单：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/core/ai/onnx_face.py`（新增）
  - `src/photo_recycle/core/ai/__init__.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `tests/test_onnx_face.py`（新增）
  - `.scrum/sprint-board.md`（仅流程状态流转，不计入代码改动）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `parse_yunet_faces()` 正确解析 `(N, 15)` 输出，填充 `face_count`、`face_quality`、`face_sharpness` 与 Tier 1 `eye_focus`（`label == "人眼"`），且 `min_eye_openness is None` | 单测 + diff 审阅 | `PASS` | `onnx_face.py:28-108` 解析置信度/框/关键点，调用 `compute_roi_sharpness` 与 `_pick_best_eye_focus`，`min_eye_openness=None`（L106）；`tests/test_onnx_face.py:19` 断言全部字段并通过 |
| AC-2 | `OnnxFaceBackend` 模型缺失时优雅降级返回 `False` / `None`；`FilterBar` 动态展示当前可用 AI 后端名称且保留 `chk_apple_vision` 属性 | 单测 + diff 审阅 | `PASS` | `onnx_face.py:221-222` 的 `is_available()` 文件检查、`231-232`/`251-253` 的 `None` 返回；`tests/test_onnx_face.py:43` 覆盖缺失模型；`filter_bar.py:292-294` 保留属性，`394-416` 动态文案；`tests/test_onnx_face.py:69` 断言 `hasattr` 与三种文案 |
| AC-3 | `tests/test_onnx_face.py` 必含 4 个指定测试函数且全部通过 | 单测执行 | `PASS` | 4 个函数名完全一致：`test_yunet_raw_faces_to_vision_metrics_and_eye_focus`、`test_onnx_face_graceful_degradation_when_model_missing`、`test_detect_smart_focus_uses_onnx_face_eye_af_on_windows`、`test_filter_bar_shows_cross_platform_ai_label`，均 `PASSED` |
| AC-4 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | 见第 2 节；聚合验收命令退出码 `0`，`25 passed`（US-14 子集 18 项全部通过） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的聚合验收命令（Windows PowerShell 5.1，使用 ; 分隔；--no-sync 防止改写 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py tests/test_vision_and_cv.py tests/test_onnx_face.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`25 passed, 0 failed, 0 skipped`（`25 passed in 5.89s`）
- **US-14 子集**：`test_onnx_face.py` 4 项 + `test_vision_and_cv.py` 7 项 + `test_focus_detector.py` 5 项 + `test_ui_model.py` 2 项 = **18 passed**
- **补充全量回归**：`uv run --no-sync --python 3.12 pytest -q` → `83 passed, 1 failed`，退出码 `1`
  - 唯一失败为 `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`（`OpenClipboard` COM `0x800401d0`），单独复跑 2 次均复现，属本机剪贴板占用导致的环境性问题，与本 Story 改动无交集；不作为 US-14 缺陷。
  - 全量命令已加 `--no-sync`，审查结束 `uv.lock` 无改动。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：代码改动严格落在 US-14「计划改动文件清单」5 个文件内，无多余业务文件；`sprint-board.md` 仅为流程状态流转。
- [x] **禁止触碰**：未改 `main_window.py`、`vision_ai.py`、`database.py`、`uv.lock`、`pyproject.toml`；未引入 `torch` / `tensorflow` / `mediapipe`（`git grep` 全仓为空）。
- [x] **无顺手重构**：仅新增 YuNet 后端、配置常量、注册与 `FilterBar` 动态标签；未改动既有焦点级联数学与 UI 布局。
- [x] **跨平台隔离**：`onnx_face.py` 顶层无 Win32 调用；`to_fs_path` / `atomic_replace_safe` / `unlink_safe` 为既有适配层；`AppleVisionBackend` 仍注册在 `OnnxFaceBackend` 之前（`core/ai/__init__.py:88-89`），macOS 路径零破坏。
- [x] **Gate 2 合规**：复用既有 `opencv-python-headless` 的 `cv2.FaceDetectorYN`，零新增第三方依赖，符合 Spec「涉及 Gate 2：否」。
- [x] **错误处理**：模型缺失/损坏时 `analyze()` 返回 `None`（`onnx_face.py:207-213`、`251-253`），不阻塞扫描；`detect()` 异常返回 `None`（`254-259`）；下载失败清理临时文件（`146-149`）。

### US-14 专项核查

- OpenCV `FaceDetectorYN` 优先内存 buffer 加载并有回退：**符合**（`onnx_face.py:196-211`）。
- `setInputSize(...)` 与 `detect(...)` 成对置于同一把 `self._infer_lock` 内：**符合**（`onnx_face.py:254-257`）。
- 仅安装 YuNet 时 `min_eye_openness` 必须为 `None`：**符合**（`onnx_face.py:106`）。
- `AppleVisionBackend` 路由优先级高于 `OnnxFaceBackend`：**符合**（`core/ai/__init__.py:88-89`，先注册 Apple、后注册 Onnx）。
- `FilterBar` 保留 `chk_apple_vision` 属性名：**符合**（`filter_bar.py:292-294`；测试 `hasattr` 断言）。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/core/ai/onnx_face.py:151-153`；`src/photo_recycle/core/ai/__init__.py:89` | `download_yunet_model()` 只重置模块级 `_DEFAULT_BACKEND`，而 `core/ai` 实际注册的是另一个 `OnnxFaceBackend()` 实例；若应用曾对损坏/不完整模型尝试加载（`_load_attempted=True`），之后下载有效模型也不会热重置，需重启才能生效。本 Story 无 UI 下载入口，属边缘场景。 | 建议让 `core/ai` 注册 `get_onnx_face_backend()` 返回的单例，或在下载完成后暴露/调用已注册实例的 `reset_load_state()`；不阻塞验收。 |
| D-2 | `Minor` | `src/photo_recycle/core/ai/onnx_face.py:221-222` | `is_available()` 仅检查文件存在，不验证模型可加载；损坏/0 字节文件也会让 `FilterBar` 显示「本地 AI 增强 (ONNX 人像)」并启用复选框，而实际分析持续返回 `None`。 | 建议将 `is_available()` 与 `_ensure_detector()` 结果关联（或至少校验文件大小/可创建 detector），避免展示虚假可用状态；不阻塞验收。 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-14: PO Acceptance`（保持，停在 **Gate 4** 等待 PO 验收关闭；返工次数保持 `0`）
  - Review 列登记：[REV-14.md](REV-14.md)
  - 依赖提示：`US-14` 依赖 `US-12` 与 `US-13`；虽然本 Story 自身 AC 全部通过，但建议在 `US-12` 返工回归通过后再由 PO 做 Sprint 3 最终关闭。
- **给 PO 的人工验证建议**：
  1. 将 `face_detection_yunet_2023mar.onnx` 放入模型目录后选中一张清晰人像，确认焦点落在人眼、`min_eye_openness` 为空且不误报 `EYES_CLOSED`。
  2. 在 macOS 上确认「本地 AI 增强」仍显示 `Apple Vision` 而非 `ONNX 人像`，验证路由优先级未被破坏。

---

## 6. 第 2 轮复核记录（PO 验收前核验）

- **复核提交**：`4f873c7`（`fix(windows): address US-12 and US-14 QA review defects`）
- **缺陷闭环核验**：
  - **D-1（`Minor`）已修复**：`src/photo_recycle/core/ai/__init__.py` 改为注册 `get_onnx_face_backend()` 单例，确保 `download_yunet_model()` 下载完成后能热重置已注册后端实例；已新增回归测试 `test_download_yunet_model_resets_registered_singleton` 并通过。
  - **D-2（`Minor`）已修复**：`src/photo_recycle/core/ai/onnx_face.py` 的 `is_available()` 改为校验 `self._ensure_detector() is not None`，避免损坏或空文件显示虚假可用状态。
- **聚合回归结果**：`uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py tests/test_vision_and_cv.py tests/test_onnx_face.py tests/test_ui_model.py tests/test_folder_browser.py tests/test_scanner_db.py tests/test_multiselect.py -v` → **`37 passed in 34.87s`**（退出码 `0`）。
- **第 2 轮最终结论**：**`PASS`**（PO 已确认验收关闭，`US-14` → `Done`）。
