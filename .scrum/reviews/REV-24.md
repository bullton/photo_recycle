# REV-24：US-24 独立质量审查报告

- **Review ID**：`REV-24`
- **关联 Story**：`US-24`（Spec：[US-24.md](../specs/US-24.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及业务与测试文件清单（严格限定在计划的 6 个文件内）：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/core/ai/saliency.py`（新增）
  - `src/photo_recycle/core/focus_detector.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_saliency.py`（新增）
  - *(注：`.gitignore` 为既有预存修改，`.scrum/sprint-board.md` 与 `.scrum/specs/US-24.md` 为 Coordinator 状态同步；`pyproject.toml`、`uv.lock`、`storage/database.py`、`core/vision_ai.py`、`ui/inspector_panel.py` 均未触碰，仓库内无任何 `.onnx` 模型文件被追踪或暂存。)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `extract_subject_from_saliency_mask` 对带明确前景块的软掩码返回准确归一化框与前景掩码；对全 0 / 均匀低对比掩码返回 `None` | 单测 + 代码逐行审阅 | `PASS` | `src/photo_recycle/core/ai/saliency.py:L36-L100` 完整实现 `max < 0.25`/`std < 0.05` 拒绝、`max(0.35, Otsu)` 二值化、椭圆闭/开运算、面积区间 `[min_area_ratio, max_area_ratio]` 中心加权连通域筛选与 float32 软掩码清理；`tests/test_saliency.py::test_extract_subject_from_saliency_mask_and_flat_rejection` 通过 |
| AC-2 | `refine_focus_in_box(..., foreground_mask=mask)` 在主体框内存在高锐度背景区域但被 `foreground_mask=0` 遮蔽时，焦点精准落在 `foreground_mask=1` 的主体合焦区域；`foreground_mask=None` 时保持既有行为 | 单测 + diff 审阅 | `PASS` | `src/photo_recycle/core/focus_detector.py:L204-L310` 当 `foreground_mask is None` 时与 US-16 完全等价；非空时按 box 裁剪并线性缩放至 `(ww, wh)`，按 `(0.08 + 0.92 * tile_mask_mean)` 加权；`tests/test_saliency.py::test_refine_focus_in_box_honors_foreground_mask_over_sharp_background` 与 `tests/test_focus_detector.py` 全量通过 |
| AC-3 | `download_saliency_model` 主源失败回退镜像、支持进度回调与取消清理、原子落盘并按默认路径 `resolve()` 重置 `_DEFAULT_DETECTOR`；模型缺失时 `U2NetPSaliencyDetector.is_available()` 为 `False`、`detect_subject()` 返回 `None` | 单测 + 代码逐行审阅 | `PASS` | `src/photo_recycle/config.py:L171-L196` 实现 `SALIENCY_MODEL_*` 与 `get_saliency_model_urls()`（支持 `PHOTO_RECYCLE_HF_ENDPOINT` 前置去重）；`saliency.py:L103-L316` 实现轻量 `is_available()`、rembg 一致的 320×320 预处理与 min-max 后处理、`DmlExecutionProvider` 推理互斥锁、64KB 分块下载、>=3MB 体积校验、`try/finally` 清理 `.onnx.tmp`、`atomic_replace_safe` 及默认路径 `resolve()` 重置单例；`tests/test_saliency.py::test_download_saliency_model_fallback_cleanup_and_singleton_reset` 通过 |
| AC-4 | `detect_smart_focus` 在无 YOLO/无 Apple Vision 显著性时，若 `U2NetPSaliencyDetector` 命中则返回 `source="u2netp_saliency"`、`label="主体"`；未装模型或返回 `None` 时无缝回退 `source="cv_saliency"`（或纯色图 `source="center"`） | 单测 + diff 审阅 | `PASS` | `src/photo_recycle/core/focus_detector.py:L468-L492` 在 Tier 3c 优先调用 `get_saliency_detector().detect_subject(rgb)`（异常保护），命中时透传 `foreground_mask=sal_mask` 并返回 `source="u2netp_saliency"`、`label="主体"`、`confidence=0.80`，未命中或异常回退 `detect_salient_subject_box`（`source="cv_saliency"`）；`tests/test_saliency.py::test_detect_smart_focus_uses_u2netp_saliency_with_cv_fallback` 通过 |
| AC-5 | `tests/test_saliency.py` 新增并通过 5 个指定测试函数（含 `FilterBar` 模型按钮状态/信号与独立 `model_row`） | 单测 + diff 审阅 | `PASS` | 5 个指定函数命名与覆盖均与 Spec 完全一致且全部通过；`src/photo_recycle/ui/filter_bar.py:L104-L106, L340-L376, L525-L547` 将模型按钮独立拆分至 `cfg_row` 与 `th_layout` 之间的 `model_row`，保留全部既有按钮属性名，初始化仅做 `.is_file()` 轻量检查；`src/photo_recycle/ui/main_window.py` 完整接入 `mode="saliency"` 下载、进度、完成与失败/取消回调 |
| AC-6 | 执行 Spec 验收命令全部通过（退出码 0），且业务/测试改动仅包含 6 个计划文件 | 实测执行 + `git status` / `git diff` | `PASS` | 退出码 `0`，`32 passed`；见第 2 节 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_saliency.py tests/test_focus_detector.py tests/test_animal_eye.py tests/test_ort_provider.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`32 passed, 0 failed, 0 skipped`（耗时 `6.10s`）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际业务/测试 `git diff` 文件严格包含在 `US-24` 计划的 6 个文件内（无无关代码文件改动；`uv.lock` 未变动，无 `.onnx` 模型文件进入仓库）。
- [x] **禁止触碰**：未新增第三方依赖，未触碰 `pyproject.toml`、`uv.lock`、`storage/database.py`、`core/vision_ai.py`、`ui/inspector_panel.py`，未破坏既有 `FilterBar` 模型按钮属性名及既有测试。
- [x] **无顺手重构**：所有改动均围绕 US-24 Spec 契约展开，无未经授权的重构。
- [x] **跨平台隔离**：100% 第 1 层跨平台共享实现，零新增 `sys.platform` 分支、零 Win32/macOS 专用 API；`U2NetPSaliencyDetector` 在 `DmlExecutionProvider` 下正确持有 `self._infer_lock`；`FilterBar` 独立 `model_row` 避免窄屏溢出。
- [x] **Gate 2 合规**：未修改 SQLite Schema，未破坏既有公共 API 契约，未新增第三方依赖。
- [x] **错误处理**：`detect_smart_focus` 捕获显著性模型异常优雅回退 `cv_saliency`；`download_saliency_model` 全程 `try/finally` 经 `unlink_safe` 清理 `.onnx.tmp` 并经 `atomic_replace_safe` 原子落盘，且取消消息匹配 `endswith("download cancelled")` 不会误弹失败警告框。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `tests/test_saliency.py:L46` | `test_refine_focus_in_box_honors_foreground_mask_over_sharp_background` 中声明了未使用的局部变量 `rng = np.random.default_rng(7)`。 | 非阻塞；后续整理测试时可顺手删除该冗余行。 |
| D-2 | `Minor` | `tests/test_saliency.py:L93-L148` | `U2NetPSaliencyDetector.predict_mask` 的 320×320 归一化预处理、平坦输出（`ma - mi <= 1e-6`）拒判及 `DmlExecutionProvider` 推理锁分支目前主要通过代码审阅确认，未单独使用 Fake ORT Session 进行单测覆盖。 | 非阻塞；当前代码实现与 Spec 契约一致，后续可在扩展推理测试时补充 Fake Session 单测。 |

*(零 Blocker / 零 Major 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-24: Review → PO Acceptance`（停在 **Gate 4** 或按 `/teamwork` 节奏执行本地 commit 并推进）
- **给 PO 的人工验证建议（若 PASS）**：
  - 打开桌面端展开「设置与阈值」抽屉，在 1366/1440px 窗口宽度下确认独立的 `AI 模型:` 行排布整洁无挤压截断；
  - 点击「下载通用主体模型 (~4.4MB)」观察进度更新与就绪状态切换，对一张花卉/静物/手办等非 COCO 常见类别照片查看 100% 焦点是否精准落在主体前景轮廓上而非杂乱背景。
