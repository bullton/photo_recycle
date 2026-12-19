# REV-16：US-16 独立质量审查报告

- **Review ID**：`REV-16`
- **关联 Story**：`US-16`（Spec：[US-16.md](../specs/US-16.md)）
- **审查轮次**：`第 1 轮`
- **审查基线**：`df9df8e..6f0fa2a`（US-16 提交 `6f0fa2a feat(focus): complete US-16 eye ROI and salient subject refinement`）
- **审查范围**：本次 `git diff` 实际涉及文件清单（代码 5 个，另含 2 个 Scrum 过程文档）：
  - `src/photo_recycle/core/ai/onnx_face.py`
  - `src/photo_recycle/core/focus_detector.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_focus_detector.py`
  - `.scrum/specs/US-16.md`、`.scrum/sprint-board.md`（仅流程状态，不计代码）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 全图 Tier 1 未检出但 YOLO 检出 `class_id == 0 ("人物")` 时，`_detect_eye_in_person_box` 裁剪人物上半部并映射回全图，返回 `source="roi_eye"`、`label="人眼"` | 单测 + diff 审阅 | `PASS` | `test_yolo_person_crop_refines_to_human_eye_focus` 通过；实现见 `focus_detector.py:30-76`、`:362-367`。断言 `(0.352, 0.256)` 与手工推导一致的 ROI→全图映射成立，返回框经 `_clamp_norm` 钳位 `[0.05,0.95]` |
| AC-2 | 无 YOLO/无 Vision 显著性的合成前景图，`detect_salient_subject_box` 定位主体框，`refine_focus_in_box` 抑制四角背景并落在真实合焦区（`source="cv_saliency"`、`label="主体"`）；纯色图回退 `center` | 单测 + diff 审阅 | `PASS` | `test_salient_subject_and_in_focus_plane_refinement`、`test_refine_focus_in_box_ignores_sharp_background_corners` 通过；实现 `focus_detector.py:104-199`（Lab 色差+梯度+中心先验连通域）与 `:202-312`（480px、Tenengrad+Laplacian、10×10/12×12、椭圆角衰减、峰值邻域精修） |
| AC-3 | 非 Vision 环境 YuNet 缺失时显示 `btn_face_model`，下载完成自动刷新 `chk_apple_vision` 并隐藏；`InspectorPanel` 100% 视图居中合焦点；`btn_yolo_model` 既有测试零破坏 | 单测执行 | `PASS` | `test_face_model_button_and_inspector_100_percent_focus_centering` 通过；`test_filter_bar_yolo_model_button_states_and_signal`、`test_download_yunet_model_resets_registered_singleton`、`test_detect_smart_focus_uses_onnx_face_eye_af_on_windows` 全部通过 |
| AC-4 | `tests/test_focus_detector.py` 新增并通过至少 4 个指定测试函数 | 单测执行 | `PASS` | 4 个指定函数均已存在并通过：`test_yolo_person_crop_refines_to_human_eye_focus`、`test_salient_subject_and_in_focus_plane_refinement`、`test_refine_focus_in_box_ignores_sharp_background_corners`、`test_face_model_button_and_inspector_100_percent_focus_centering` |
| AC-5 | 验收命令全部通过（退出码 0），且 `git diff` 仅含计划文件 | 实测执行 | `PASS` | 见第 2 节；代码 diff 恰为计划的 5 个文件（另含 2 个 `.scrum` 过程文档），`pyproject.toml` / `uv.lock` 零改动 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1，加 --no-sync 防改写 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_animal_eye.py tests/test_focus_detector.py tests/test_ort_provider.py tests/test_onnx_face.py tests/test_vision_and_cv.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`36 passed`（含 US-16 验收命令要求的 `test_focus_detector.py` / `test_ort_provider.py` / `test_onnx_face.py` / `test_vision_and_cv.py` / `test_ui_model.py` 全部用例）
- **补充**：US-16 独立子集（不含 `test_animal_eye.py`）为 `31 passed`；无跳过项。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：代码 `git diff` 完全落在 US-16「计划改动文件清单」的 5 个文件内（另仅 `.scrum/specs/US-16.md`、`.scrum/sprint-board.md` 两个过程文档），无无关改动。
- [x] **禁止触碰**：未触碰 `storage/database.py`、`core/vision_ai.py`、`ui/inspector_panel.py`、`ui/compare_dialog.py`；未新增第三方依赖（无 `torch/tensorflow/mediapipe/ultralytics`）。
- [x] **无顺手重构**：`focus_detector.py` 为 AC 授权的算法升级，未重命名或改写无关符号；`download_yunet_model` 仅按契约扩展参数。
- [x] **跨平台隔离**：新增代码零 `sys.platform` 分支；macOS `is_vision_available()` 为真时 `btn_face_model` 自动隐藏，符合第 1 层共享要求。
- [x] **Gate 2 合规**：SQLite Schema、核心 API 契约未变，`pyproject.toml` / `uv.lock` 零改动。
- [x] **错误处理**：`_detect_eye_in_person_box` 失败返回 `None` 由级联继续；`download_yunet_model` 取消/异常清理 `.onnx.tmp` 后回退镜像，符合 AI 降级与原子落盘底线。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor`（非阻塞） | `src/photo_recycle/core/ai/onnx_face.py:163` | `atomic_replace_safe(tmp, target)` 位于 `try` 之外，若该步因跨盘/句柄占用抛出 `OSError`，`.onnx.tmp` 不会被清理（取消与下载异常路径均已正确清理） | 建议后续用 `try/finally` 包裹 `atomic_replace_safe`，在 `finally` 中 `_remove_tmp(tmp)`；不影响本次 PASS |

> 除上述 1 条非阻塞优化建议外，未发现 `Blocker` / `Major` 缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-16: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  1. 在无 Apple Vision 的 Windows 机器上，打开设置抽屉确认出现「下载人像眼部模型 (~0.2MB)」，点击后状态切换为「已就绪」且按钮隐藏、AI 复选框显示「ONNX 人像」。
  2. 对一张远景人像（人物占比小）与一张花卉/美食特写照片各执行一次「强制重新分析」，在检视器 100% 视图中确认焦点分别落在人眼 / 主体合焦区。
