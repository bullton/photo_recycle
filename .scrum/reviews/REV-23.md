# REV-23：US-23 独立质量审查报告

- **Review ID**：`REV-23`
- **关联 Story**：`US-23`（Spec：[US-23.md](../specs/US-23.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及代码与测试文件清单（`.gitignore` 为既有脏改动，`.scrum/sprint-board.md` 为 Coordinator 看板状态更新，均非本次实现改动）：
  - `src/photo_recycle/core/yolo_detector.py`
  - `src/photo_recycle/core/focus_detector.py`
  - `tests/test_focus_detector.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 存在“较大虚化前景框”与“较小清晰合焦主体框”时，`select_primary_detection(dets, rgb)` 与 `rank_detections(dets, rgb)` 将清晰合焦主体排首位；`rgb=None` 保持旧无锐度排序 | 单测 + diff 审阅 | `PASS` | `yolo_detector.py:L178-L266` 实现 `compute_box_sharpness`、`rank_detections`、`select_primary_detection`（1 参默认 `rgb=None` 向后兼容）；单测 `test_rank_detections_prefers_in_focus_subject_over_blurred_foreground` 通过 |
| AC-2 | YOLO 检出 2 只鸟（或人）且第 1 名眼部未命中、第 2 名命中时，`detect_smart_focus` 顺延命中第 2 名并返回对应眼部 `source` 与坐标 | 单测 + diff 审阅 | `PASS` | `focus_detector.py:L360-L405` 对 `ranked[:3]` 依次尝试人眼/鸟眼/哺乳动物眼，未命中时回退 `ranked[0]` 的 `refine_focus_in_box`（`source="yolo"`）；单测 `test_detect_smart_focus_falls_through_top_k_candidates_for_eye` 通过 |
| AC-3 | 全图 `detect(..., conf_thresh=0.28)` 返回空时，`detect_with_crop_fallback` 围绕高锐度中心裁取局部窗口（55% 且 ≥256px，钳位在图像边界内）以 `conf_thresh=0.20` 复检并将框精确映射回全图（误差 < 0.01）；全图已有检出时仅调用 `detect` 一次 | 单测 + diff 审阅 | `PASS` | `yolo_detector.py:L457-L511` 完整校验 `min(h,w)>=240`、`max(h,w)>=320`、`self._ensure_loaded()`、4 位小数 `[0.0, 1.0]` 钳位映射与 `area < 0.0005` 过滤；单测 `test_yolo_detect_with_crop_fallback_recovers_small_subject` 通过 |
| AC-4 | 在 `tests/test_focus_detector.py` 新增并通过 3 个指定单测函数 | 单测执行 + diff 审阅 | `PASS` | `tests/test_focus_detector.py:L333-L474` 精确新增并全部通过 3 个指定测试函数 |
| AC-5 | 执行 Spec 验收命令全部通过（退出码 0），且代码改动仅包含 3 个计划文件 | 实测执行 + `git status/diff` | `PASS` | 25 passed, 0 failed, 0 skipped（退出码 `0`）；代码/测试改动严格限定在 3 个计划文件，`uv.lock` 未变动 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_animal_eye.py tests/test_ort_provider.py -v
```

- **退出码**：`0`
- **测试统计**：`25 passed, 0 failed, 0 skipped`（耗时 `2.28s`）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际代码/测试 `git diff` 严格限定在 `US-23`「计划改动文件清单」的 3 个文件内（`yolo_detector.py`、`focus_detector.py`、`tests/test_focus_detector.py`）；`uv.lock` 未被修改。
- [x] **禁止触碰**：未触碰 `config.py`、`storage/database.py`、`core/vision_ai.py`、`core/ai/`、`ui/`、`pyproject.toml`、`uv.lock`；保持 `select_primary_detection(detections)` 1 参兼容、`YoloObjectDetector.detect` 签名不变以及既有 `_DummyDetector` mock 兼容（`hasattr(detector, "detect_with_crop_fallback")`）。
- [x] **无顺手重构**：diff 聚焦 Spec 契约，无无关重命名、格式化或逻辑重写。
- [x] **跨平台隔离**：属于第 1 层 100% 跨平台共享核心，无任何 `sys.platform` 分支或平台专属 API；`detect_with_crop_fallback` 延迟导入 `quality.find_focus_center`，`quality.py` 不依赖 `yolo_detector.py`，无循环导入。
- [x] **Gate 2 合规**：零新依赖、未改动 SQLite Schema、无破坏性 API 变更。
- [x] **错误处理**：`compute_box_sharpness` 防护空/异常 `rgb` 与 `< 16px` ROI 并钳位输出至 `[0.0, 1.0]`；`detect_with_crop_fallback` 校验尺寸门槛与模型加载状态并在无检出或小图时安全返回 `[]`，符合 AI 优雅降级底线。

## 4. 缺陷清单（Defects）

无缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-23: Review → PO Acceptance`（停在 **Gate 4** / 按里程碑节奏进入下一步并执行本地 commit）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯算法逻辑升级，自动化测试已全覆盖；如需端到端体感验证，可在实拍多主体浅景深样片或远景打鸟样片上运行扫描并在检视窗观察 100% 焦点锁定是否更偏向清晰主体与露眼目标。
