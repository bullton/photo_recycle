# REV-25：US-25 独立质量审查报告

- **Review ID**：`REV-25`
- **关联 Story**：`US-25`（Spec：[US-25.md](../specs/US-25.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及代码/测试文件清单（严格匹配 5 个计划文件；忽略 Coordinator 看板/Spec 更新及既有 `.gitignore`）：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/core/yolo_detector.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_ort_provider.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `get_yolo_model_urls()` 与 `get_yolo_model_urls("yolov8n")` 一致；`yolo11s`/`yolo11m` 返回 `deepghs/yolos` 主源与 `hf-mirror.com` 并响应 `PHOTO_RECYCLE_HF_ENDPOINT`；未知 variant 回退 `yolov8n` | 单测 + diff 审阅 | `PASS` | `src/photo_recycle/config.py:L59-L119,L368` 保留 `YOLO_MODEL_FILENAME="yolov8n.onnx"`，新增 `YOLO_MODEL_VARIANTS`、`get_yolo_model_filename`、`QualityThresholds.yolo_model_variant`；`test_get_yolo_model_urls_honors_hf_endpoint_env` 与 `test_yolo_model_variants_urls_and_env_override` 均通过 |
| AC-2 | `YoloObjectDetector(variant="yolo11m")` 缺失 `yolo11m.onnx` 时自动回退已存在的 `yolov8n.onnx`（按 `yolo11m -> yolo11s -> yolov8n`）；`set_model_variant("yolo11s")` 锁内重置加载状态并指向新档位；`download_yolo_model` 支持 `variant`、`try/finally` 清理 `.tmp` 与重置 `_DEFAULT_DETECTOR` | 单测 + diff 审阅 | `PASS` | `src/photo_recycle/core/yolo_detector.py:L27-L31,L314-L433` 完整实现；显式 `model_path` 优先、未知 variant 规范化为 `yolov8n`；`test_yolo_detector_falls_back_to_available_variant_when_selected_missing`、`test_download_yolo_model_falls_back_to_mirror_and_reports_progress`、`test_download_yolo_model_resets_detector_for_explicit_default_path` 均通过 |
| AC-3 | `FilterBar` 在 `model_row` 左侧新增 `combo_yolo_variant`，切换时发射 `yolo_variant_changed` 并按对应本地模型文件是否存在刷新 `btn_yolo_model` 文案与可用态；`refresh_model_status` 向后兼容 0~4 参调用；`MainWindow` 完成信号与按档位下载串联且不破坏其他模型下载 | 单测 + diff 审阅 | `PASS` | `src/photo_recycle/ui/filter_bar.py:L61,L347-L354,L443-L478` 与 `src/photo_recycle/ui/main_window.py:L146-L202,L288,L854-L1026` 完整串联；`face`/`bird_eye`/`animal_eye`/`saliency` 下载流未受破坏；`test_filter_bar_yolo_model_button_states_and_signal` 与 `test_filter_bar_yolo_variant_selector_updates_button_and_emits_signal` 均通过 |
| AC-4 | `tests/test_ort_provider.py` 新增并通过 3 个指定单测函数 | 单测执行 | `PASS` | `tests/test_ort_provider.py:L256-L360` 已新增并通过：`test_yolo_model_variants_urls_and_env_override`、`test_yolo_detector_falls_back_to_available_variant_when_selected_missing`、`test_filter_bar_yolo_variant_selector_updates_button_and_emits_signal` |
| AC-5 | 精确验收命令全部通过（退出码 0），且 `git diff` 仅包含 5 个计划文件 | 实测执行 + `git status/diff` | `PASS` | 退出码 `0`（33 passed），见第 2 节与第 3 节 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_ort_provider.py tests/test_focus_detector.py tests/test_saliency.py tests/test_animal_eye.py -v
```

- **退出码**：`0`
- **测试统计**：`33 passed, 0 failed, 0 skipped`（耗时 `2.29s`）
  - `tests/test_ort_provider.py`：11 passed（含 3 个 US-25 新增单测 + 8 个既有单测零回归）
  - `tests/test_focus_detector.py`：12 passed
  - `tests/test_saliency.py`：5 passed
  - `tests/test_animal_eye.py`：5 passed

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：业务与测试 `git diff` 严格仅包含 `US-25` 计划改动清单中的 5 个文件（`config.py`、`yolo_detector.py`、`filter_bar.py`、`main_window.py`、`tests/test_ort_provider.py`）；零 `.onnx` 文件被追踪或暂存。
- [x] **禁止触碰**：`storage/database.py`、`core/focus_detector.py`、`core/ai/animal_eye.py`、`core/ai/saliency.py`、`pyproject.toml`、`uv.lock` 均完全未触碰；`YOLO_MODEL_FILENAME` 常量与 `get_yolo_model_urls()` 无参签名、`FilterBar.btn_yolo_model` 默认文案均保持向后兼容。
- [x] **无顺手重构**：无未经 Spec 授权的重命名、格式化或无关逻辑重写。
- [x] **跨平台隔离**：本次 diff 零新增 `sys.platform` 分支，100% 属于第 1 层跨平台共享核心与 UI，未影响 macOS 兼容与便携索引语义。
- [x] **Gate 2 合规**：零新增第三方依赖、未修改 SQLite Schema、未破坏既有公共 API 契约。
- [x] **错误处理**：`download_yolo_model` 使用 `try/finally` 确保 `.onnx.tmp` 清理、原子替换 `atomic_replace_safe` 落盘，缺失所选高精档位时自动优雅回退已下载档位，不中断扫描与识别。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/ui/main_window.py:L32` | `YOLO_MODEL_FILENAME` 导入在改为调用 `get_yolo_model_filename(variant)` 后已无引用 | 非阻塞；可在后续清理无关未使用导入时一并移除 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:L238,L921` | `self._model_yolo_variant` 字段被写入但后续未被读取（完成/失败回调直接按 `filter_bar.selected_yolo_variant()` 刷新） | 非阻塞；可在后续按需移除或用于下载完成状态栏文案 |

*(无 `Blocker` 或 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-25: Review → PO Acceptance`（全部 5 条 AC 通过，33/33 验收单测退出码 0，零 Blocker/Major 缺陷）
- **给 PO 的人工验证建议（若 PASS）**：
  - 打开应用 → 展开「设置与阈值 ▾」→ 在「AI 模型:」右侧切换 `YOLOv8n 轻量 (~12MB)` / `YOLO11s 高精 (~36MB)` / `YOLO11m 旗舰 (~77MB)`，确认右侧按钮文案在「YOLO 模型: 已就绪」与「下载 YOLO11s (~36MB)」/「下载 YOLO11m (~77MB)」间实时联动；
  - 选中未下载的 `YOLO11m` 后直接扫描照片（前提是已下载 `yolov8n.onnx`），确认扫描正常完成且不会报错，点击下载完成后按钮变为「YOLO 模型: 已就绪」。
