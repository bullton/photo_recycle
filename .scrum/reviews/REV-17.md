# REV-17：US-17 独立质量审查报告

- **Review ID**：`REV-17`
- **关联 Story**：`US-17`（Spec：[US-17.md](../specs/US-17.md)）
- **审查轮次**：`第 1 轮`
- **审查基线**：`6f0fa2a..1730877`（US-17 提交 `1730877 feat(focus): complete US-17 bird and animal eye ONNX`）
- **审查范围**：本次 `git diff` 实际涉及文件清单（代码 6 个，另含 2 个 Scrum 过程文档）：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/core/ai/animal_eye.py`（新增）
  - `src/photo_recycle/core/focus_detector.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_animal_eye.py`（新增）
  - `.scrum/specs/US-17.md`、`.scrum/sprint-board.md`（仅流程状态，不计代码）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `decode_bird_keypoints` 解析 `(1,3,2)` 坐标与 `(1,3)` 可见性，双眼均可见时择锐并映射回全图；双眼不可见返回 `None` | 单测 + diff 审阅 | `PASS` | `test_decode_bird_keypoints_picks_sharpest_visible_eye_and_maps_box` 通过；实现 `animal_eye.py:70-101`，`_clamp_norm` 钳位 `[0.05,0.95]`，`vis_thresh=0.30` 生效 |
| AC-2 | `decode_simcc_animal_eyes` 解析 `(1,17,512)`（`split_ratio=2.0`），取 0/1 眼，双眼达阈值择锐并经仿射 center/scale 映射回全图；低分返回 `None` | 单测 + diff 审阅 | `PASS` | `test_decode_simcc_animal_eyes_picks_sharpest_eye_and_maps_affine` 通过；实现 `animal_eye.py:104-159`，`px = x_loc/input_w*scale_w + center_x - scale_w/2` 与 Spec 公式一致，全零 SimCC 返回 `None` |
| AC-3 | `download_animal_eye_model` 主源失败回退镜像、从测试 `.zip` 安全提取 `end2end.onnx` 原子落盘并重置单例；`download_bird_eye_model` 支持镜像回退/进度/重置；缺模型时优雅返回 `False`/`None` | 单测执行 | `PASS` | `test_download_bird_and_animal_eye_models_fallback_zip_extract_and_reset` 通过；`animal_eye.py:474-607`。ZIP 仅按 `PurePosixPath(...).name.endswith("end2end.onnx")` 流式复制，**未用 `extractall`**，`../evil.onnx` 恶意条目被忽略；`*_DEFAULT_*` 单例按默认路径 `resolve()` 比对后重置 |
| AC-4 | `detect_smart_focus` 对 YOLO `bird` 走 `BirdEyeDetector`（`source="bird_eye_onnx"`,`label="鸟眼"`），对猫/狗/马等走 `AnimalEyeDetector`（`source="animal_eye_onnx"`,`label=f"{det.label}眼"`），未装模型无缝回退 `source="yolo"`；Tier 3a Vision 动物框亦尝试动物眼 | 单测执行 | `PASS` | `test_detect_smart_focus_routes_bird_and_mammal_to_eye_onnx_with_fallback` 通过；实现 `focus_detector.py:368-387`（Tier2 路由+回退）与 `:400-415`（Tier3a） |
| AC-5 | `tests/test_animal_eye.py` 新增并通过至少 5 个指定测试函数 | 单测执行 | `PASS` | 5 个指定函数全部存在并通过：`test_decode_bird_keypoints_picks_sharpest_visible_eye_and_maps_box`、`test_decode_simcc_animal_eyes_picks_sharpest_eye_and_maps_affine`、`test_download_bird_and_animal_eye_models_fallback_zip_extract_and_reset`、`test_detect_smart_focus_routes_bird_and_mammal_to_eye_onnx_with_fallback`、`test_filter_bar_bird_and_animal_eye_model_buttons_and_signals` |
| AC-6 | 验收命令全部通过（退出码 0），且 `git diff` 仅含计划文件 | 实测执行 | `PASS` | 见第 2 节；代码 diff 恰为计划的 6 个文件（另含 2 个 `.scrum` 过程文档），`pyproject.toml` / `uv.lock` 零改动 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1，加 --no-sync 防改写 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_animal_eye.py tests/test_focus_detector.py tests/test_ort_provider.py tests/test_onnx_face.py tests/test_vision_and_cv.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`36 passed`（US-17 验收命令要求的 `test_animal_eye.py` / `test_focus_detector.py` / `test_ort_provider.py` / `test_onnx_face.py` / `test_vision_and_cv.py` 全部用例均通过；额外纳入 `test_ui_model.py` 亦通过）
- **补充**：US-17 独立子集（含 `test_animal_eye.py`）为 `34 passed`；无跳过项。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：代码 `git diff` 完全落在 US-17「计划改动文件清单」的 6 个文件内（另仅 `.scrum/specs/US-17.md`、`.scrum/sprint-board.md`），无无关改动。
- [x] **禁止触碰**：未触碰 `storage/database.py`、`core/vision_ai.py`、`ui/inspector_panel.py`；未提交任何 `.onnx` / `.zip` 权重（`git ls-files "*.onnx" "*.zip"` 为空）。
- [x] **无顺手重构**：仅按契约接入、扩展 `_ModelDownloadWorker` 模式与 UI 状态方法。
- [x] **跨平台隔离**：新增代码零 `sys.platform` 分支，复用 `create_ort_session` / `win_fs`（`atomic_replace_safe`/`to_fs_path`/`unlink_safe`）。
- [x] **依赖与 Gate 2**：零新增 Python 依赖（未引入 `rtmlib/mmpose/torch/timm`）；SQLite Schema、`pyproject.toml`、`uv.lock` 零改动。
- [x] **错误处理**：模型缺失/加载异常/眼不可见均返回 `None` 并无缝回退 `refine_focus_in_box`；DirectML 下 `with self._infer_lock:` 串行 `session.run`；ZIP 解压防目录穿越；动物下载以 `finally` 清理 `.zip.tmp`/`.onnx.tmp`。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor`（非阻塞） | `src/photo_recycle/core/ai/animal_eye.py:513` | `download_bird_eye_model` 的 `atomic_replace_safe(tmp, target)` 位于 `try` 之外且函数无顶层 `finally`；若该步因跨盘/句柄占用抛 `OSError`，`.onnx.tmp` 残留（对照组 `download_animal_eye_model` 已有 `finally` 清理） | 建议参照动物下载补 `try/finally` 清理 `.onnx.tmp`；不影响本次 PASS |

> 除上述 1 条非阻塞优化建议外，未发现 `Blocker` / `Major` 缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-17: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  1. 初次进入界面确认「下载鸟眼模型 (~47MB)」「下载动物眼模型 (~51MB)」按钮可见；逐一下载，确认进度百分比刷新、完成后按钮变为「已就绪」且不可点击、`data/models/` 出现 `cub200_keypoint_resnet50_slim_fp16w.onnx` 与 `rtmpose_ap10k.onnx`。
  2. 用一张鸟类照片与一张猫/狗照片执行「强制重新分析」，在 100% 视图中确认焦点分别落在鸟眼 / 动物眼；删除模型文件后重扫应静默回退主体合焦且不报错。
  3. （可选）用真实权重对 `BirdEyeDetector._extract_bird_outputs` / `AnimalEyeDetector._extract_simcc_outputs` 做一次冒烟，确认上游 ONNX 输出张量形状与解析假设一致（失配时会优雅回退，不影响稳定性）。
