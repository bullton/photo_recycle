# REV-28：US-28 独立质量审查报告

- **Review ID**：`REV-28`
- **关联 Story**：`US-28`（Spec：[US-28.md](../specs/US-28.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 与新增文件实际涉及的代码/数据/测试清单（严格 5 个计划文件；`.scrum/specs/US-28.md`、`.scrum/sprint-board.md` 为 Coordinator 看板跟踪，`.gitignore` 的 `xiaohongshu/` 为既有本地改动）：
  - `src/photo_recycle/config.py`（修改，+27 行）
  - `scripts/generate_aircraft_prompt_embeddings.py`（新增，332 行）
  - `src/photo_recycle/core/ai/aircraft_prompts_clip_vitb32.npz`（新增，6,297 bytes）
  - `src/photo_recycle/core/aircraft_focus.py`（修改，+508 / -4 行）
  - `tests/test_aircraft_focus.py`（修改，+271 / -2 行）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `aircraft_prompts_clip_vitb32.npz` 存在且 `< 20KB`；`load_aircraft_prompt_embeddings()` 返回 `float32` `(1, 6, 512)`，每行 L2 范数 ∈ `[0.98, 1.02]`，`dot(0,1) > 0.70` 且 `dot(0,4) < dot(0,1)`，脚本零 `torch/transformers` 真实 CLIP BPE+ONNX 生成 | 独立只读 Python 探针 + 代码审阅 + 单测 | `PASS` | 实测文件体积 `6,297 bytes`；键 `['prompts', 'embeddings']`（raw `float16 (6, 512)`，raw 范数 `[1.0, 1.00007, 1.00022, 0.99996, 1.00015, 0.99985]`）；加载后 `float32 (1, 6, 512)`，范数全 `1.0`；`dot(0,1) = 0.92696 > 0.70`，`dot(0,4) = 0.72685 < 0.92696`；6×6 余弦矩阵具备真实语义区分度；`scripts/generate_aircraft_prompt_embeddings.py` 仅用 stdlib + `numpy` + `onnxruntime`，在 `tempfile.TemporaryDirectory` 内下载清理 CLIP ONNX |
| AC-2 | `decode_aircraft_world_output` 对 logit 施加数值稳定 sigmoid、执行 xywh→xyxy 反 letterbox 与 NMS，解析准确标签与归一化框 | diff 审阅 + 单测执行 | `PASS` | `aircraft_focus.py:L870-L962` 实现维度自适配、NaN/Inf 防护、仅对 `<0` 或 `>1` logit 做 `clip(-40,40)` sigmoid（不对已归一化概率二次 sigmoid）、反 letterbox 与 `cv2.dnn.NMSBoxes`；由 `test_decode_aircraft_world_output_applies_sigmoid_and_nms` 验证 |
| AC-3 | `select_primary_aircraft_part` 综合置信度×权重×清晰度×面积择优；侧拍优先清晰座舱，尾部视角正确择优尾喷口或垂尾 | diff 审阅 + 单测执行 | `PASS` | `aircraft_focus.py:L965-L999` 严格按 `conf * priority_weight * (0.55 + 0.45 * sharpness_norm) * area_factor` 计算；由 `test_select_primary_aircraft_part_prefers_sharp_cockpit_and_handles_rear` 覆盖侧拍座舱、清晰尾喷口、清晰垂尾 3 种分支 |
| AC-4 | `download_aircraft_part_model` 支持主源失败回退镜像、体积校验 `>= 25MB`、取消/异常清理 `.tmp` 与 `resolve()` 单例重置；`detect_aircraft_focus` 实现 Plan B (`aircraft_part_onnx`) → Plan A (`aircraft_heuristic`) 无缝降级 | diff 审阅 + 单测执行 | `PASS` | `aircraft_focus.py:L1002-L1314` 实现 64KB 分块下载、镜像回退、`try/finally` 清理 `.onnx.tmp`、`atomic_replace_safe` 与 `resolve()` 单例重置；`AircraftPartDetector` 具备 `"images"`/`"txt_feats"` 动态+位置兜底绑定、DirectML `_infer_lock`、外扩 8% ROI 与 `refine_focus_in_box` 映射；`detect_aircraft_focus` 优先 Plan B，失败/缺失无缝回退 Plan A；由 `test_aircraft_part_download_reset_and_cascade_fallback_to_heuristic` 验证 |
| AC-5 | `tests/test_aircraft_focus.py` 新增并通过 4 个指定测试函数 | 单测执行 | `PASS` | 4 个指定函数名完全匹配且全部 `PASSED`：`test_aircraft_prompt_embeddings_file_valid_and_semantically_coherent`、`test_decode_aircraft_world_output_applies_sigmoid_and_nms`、`test_select_primary_aircraft_part_prefers_sharp_cockpit_and_handles_rear`、`test_aircraft_part_download_reset_and_cascade_fallback_to_heuristic`（原 US-27 的 5 个测试亦全部通过） |
| AC-6 | 验收命令全部通过（退出码 0），且 `git diff` 仅包含 5 个计划文件，无 `.onnx` 文件进仓 | 实测执行 + `git status` / `git ls-files *.onnx` | `PASS` | 34 passed, 0 failed, 0 skipped，退出码 `0`；`git ls-files *.onnx` 为空，仓库内无新增或被跟踪的 `.onnx` 文件 |

### 附：AC-1 独立向量实测摘要

```text
File:         src/photo_recycle/core/ai/aircraft_prompts_clip_vitb32.npz
Size:         6,297 bytes (< 20,000 bytes)
Keys:         ['prompts', 'embeddings']
Raw array:    dtype=float16, shape=(6, 512), L2 norms=[1.0, 1.00007, 1.00022, 0.99996, 1.00015, 0.99985]
Loaded array: dtype=float32, shape=(1, 6, 512), L2 norms=[1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
dot(0, 1):    0.92696  ("airplane cockpit" vs "airplane cockpit windows")  [> 0.70 PASS]
dot(0, 4):    0.72685  ("airplane cockpit" vs "jet engine exhaust nozzle") [< dot(0, 1) PASS]

Pairwise cosine similarity matrix:
  [0]  1.000  0.927  0.789  0.756  0.727  0.730  airplane cockpit
  [1]  0.927  1.000  0.755  0.752  0.706  0.720  airplane cockpit windows
  [2]  0.789  0.755  1.000  0.773  0.816  0.828  airplane nose
  [3]  0.756  0.752  0.773  1.000  0.741  0.797  airline logo text on airplane fuselage
  [4]  0.727  0.706  0.816  0.741  1.000  0.826  jet engine exhaust nozzle
  [5]  0.730  0.720  0.828  0.797  0.826  1.000  airplane vertical tail fin
```

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1，使用 --no-sync 保护 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_aircraft_focus.py tests/test_focus_detector.py tests/test_ort_provider.py -v
```

- **退出码**：`0`
- **测试统计**：`34 passed, 0 failed, 0 skipped`（耗时 `4.07s`）
  - 注：`tests/test_focus_detector.py::test_inspector_full_res_refines_coarse_focus_only_on_tier_upgrade` 在 Windows `pytest-qt` 事件循环等待期间输出了一条既有非致命诊断 `Windows fatal exception: code 0x8001010d`，该用例仍正常 `PASSED`，与 US-28 无关。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际代码/数据/测试改动严格限定于 US-28 计划的 5 个文件（`config.py`、`scripts/generate_aircraft_prompt_embeddings.py`、`src/photo_recycle/core/ai/aircraft_prompts_clip_vitb32.npz`、`core/aircraft_focus.py`、`tests/test_aircraft_focus.py`）。
- [x] **禁止触碰**：未触碰 `pyproject.toml`、`uv.lock`、`storage/database.py`、`core/vision_ai.py` 及 `ui/` 下任何文件；无任何 `.onnx` 权重文件被跟踪或遗留至仓库。
- [x] **无顺手重构**：`core/aircraft_focus.py` 原有 US-27 方案 A 代码及 `tests/test_aircraft_focus.py` 原有 5 个用例均未被重构改写。
- [x] **跨平台隔离**：属于第 1 层 100% 跨平台共享核心，未引入任何 `sys.platform` 分支，复用 `create_ort_session` 与 `win_fs`（`to_fs_path`、`atomic_replace_safe`、`unlink_safe`），不破坏 macOS 兼容；所有改动文件顶部均声明 `from __future__ import annotations`。
- [x] **Gate 2 合规**：零新增第三方依赖，未改动 SQLite Schema，所有接口契约严格匹配 US-28 Spec 第 3 节。
- [x] **错误处理**：ONNX 加载/推理失败均安全降级至方案 A；模型下载采用 `.onnx.tmp` 临时文件 + `try/finally` 清理 + `atomic_replace_safe` 原子落盘，符合 `rules.md` 第四节。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/core/aircraft_focus.py:L1119-L1140` | `AircraftPartDetector.detect_focus` 在 `_ensure_loaded()` 后直接读取 `self._session`/`self._txt_feats`/`self._active_provider` 而未抓取局部变量快照；若极端并发下另一线程恰好调用 `reset_load_state()`，会触发 `AttributeError` 被 `except` 捕获降级（不影响安全但略逊于局部引用）。 | 非阻塞建议：可在后续迭代中于 `_ensure_loaded()` 后抓取 `sess = self._session`、`txt_feats = self._txt_feats` 局部引用再执行推理。 |
| D-2 | `Minor` | `src/photo_recycle/core/aircraft_focus.py:L1196-L1210` | `_download_aircraft_to_tmp` 在进入 `urlopen` 后的分块循环才检查 `cancel_event.is_set()`，若调用前已置位取消事件会先发起一次网络请求再中止。 | 非阻塞建议：可在 `urlopen` 前置一次 `if cancel_event is not None and cancel_event.is_set(): raise ...` 提前短路。 |
| D-3 | `Minor` | `tests/test_aircraft_focus.py:L30` | 新增导入了未使用的 `FocusResult`。 | 非阻塞建议：后续顺手清理冗余导入即可。 |

*(无 `Blocker` / `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-28: Review → PO Acceptance`（全部 6 项 AC 通过、34/34 测试退出码 0、0 Blocker / 0 Major，满足放行条件）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯核心推理器与固化提示词向量改动，自动化测试与独立向量校验已全覆盖；待 `US-29` 接入 UI 下载入口与设置页后，可在桌面端一键下载 `yolov8s-worldv2.onnx` 并使用真实航空实拍图抽检 `飞机座舱` / `飞机尾喷口` 焦点表现。
