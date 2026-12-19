# REV-13：US-13 独立质量审查报告

- **Review ID**：`REV-13`
- **关联 Story**：`US-13`（Spec：[US-13.md](../specs/US-13.md)）
- **审查轮次**：`第 1 轮`
- **基准范围**：`c419c91..HEAD`（对应提交 `00bdf9e`）
- **审查范围**：本次实际涉及文件清单：
  - `src/photo_recycle/core/ai/base.py`（新增）
  - `src/photo_recycle/core/ai/apple_vision.py`（新增）
  - `src/photo_recycle/core/ai/__init__.py`
  - `src/photo_recycle/core/scanner.py`
  - `src/photo_recycle/core/focus_detector.py`
  - `tests/test_vision_and_cv.py`
  - `.scrum/sprint-board.md`（仅流程状态流转，不计入代码改动）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `AppleVisionBackend` 满足 `isinstance(AppleVisionBackend(), AIBackend)` | 单测 + diff 审阅 | `PASS` | `base.py:12-32` 定义 `@runtime_checkable AIBackend(Protocol)`；`apple_vision.py:10-39` 实现 `name` / `display_name` / `is_available` / `analyze` / `detect_focus_candidates`；`tests/test_vision_and_cv.py:284` 首行断言 `isinstance` 通过 |
| AC-2 | `vision_ai.py` 未被删除或修改；既有 `test_vision_and_cv.py` 与 `test_focus_detector.py` 全部通过 | diff 审阅 + 单测执行 | `PASS` | `git diff c419c91..HEAD -- src/photo_recycle/core/vision_ai.py` 为空；`test_vision_and_cv.py` 7 项与 `test_focus_detector.py` 5 项全部 `PASSED` |
| AC-3 | 新增 `test_ai_backend_protocol_and_router_fallback`，验证非 macOS 注册假后端时 `scanner` 经 `analyze_with_ai` 写入人脸/闭眼缺陷并落库，且 `detect_ai_focus_candidates` 正确路由 | 单测 + diff 审阅 | `PASS` | `tests/test_vision_and_cv.py:284-367` 在 `try/finally` 中注册/注销假后端，断言 `EYES_CLOSED`、`UTILITY_OR_LOW_AESTHETIC` 落库与 `detect_ai_focus_candidates` 返回；实测通过 |
| AC-4 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | 见第 2 节；聚合验收命令退出码 `0`，`25 passed`（US-13 子集 12 项全部通过） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的聚合验收命令（Windows PowerShell 5.1，使用 ; 分隔；--no-sync 防止改写 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py tests/test_vision_and_cv.py tests/test_onnx_face.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`25 passed, 0 failed, 0 skipped`（`25 passed in 5.89s`）
- **US-13 子集**：`test_vision_and_cv.py` 7 项 + `test_focus_detector.py` 5 项 = **12 passed**
- **补充全量回归**：`uv run --no-sync --python 3.12 pytest -q` → `83 passed, 1 failed`，退出码 `1`
  - 唯一失败为 `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`（`OpenClipboard` COM `0x800401d0`），单独复跑 2 次均复现，属本机剪贴板占用导致的环境性问题，与本 Story 改动无交集；不作为 US-13 缺陷。
  - 全量命令已加 `--no-sync`，审查结束 `uv.lock` 无改动。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：代码改动严格落在 US-13「计划改动文件清单」6 个文件内，无多余业务文件；`sprint-board.md` 仅为流程状态流转。
- [x] **禁止触碰**：未删除/移动/重命名 `vision_ai.py` 任何函数（该文件零改动）；未改 SQLite Schema、`models/types.py` 的 `VisionMetrics`、`onnx_face.py`（归属 US-14）或任何 UI 文件。
- [x] **无顺手重构**：仅抽取 Protocol、包装 Apple Vision、调整路由分支；未改动既有解码/画质/聚类算法。
- [x] **跨平台隔离**：`core/ai` 顶层无 Win32 调用；`AppleVisionBackend` 继续委托既有 `vision_ai`，macOS 原生路径保持；Windows/Linux 走 `is_available() == False` 顺延。
- [x] **Gate 2 合规**：未改 Schema、核心 API 契约或新增第三方依赖，符合 Spec「涉及 Gate 2：否」。
- [x] **错误处理**：`get_active_ai_backend()` 捕获后端 `is_available()` 异常并继续回退；`analyze_with_ai()` / `detect_ai_focus_candidates()` 捕获后端异常返回 `None`，符合 AI 优雅降级要求。

### US-13 专项核查

- `AppleVisionBackend` 满足 `AIBackend` Protocol：**符合**（`base.py:12-32`、`apple_vision.py:10-39`、单测断言）。
- `scanner.py` 保留模块级 `is_vision_available` / `analyze_with_apple_vision` 且优先调用：**符合**（`scanner.py:17` 导入、`121` 与 `383` 优先分支；既有 monkeypatch 测试零破坏）。
- 主分析与 `vision_backfill_ids` 两处均接通 `analyze_with_ai`：**符合**（`scanner.py:127-132`、`383-398`）。
- `focus_detector.py` 接通 `detect_ai_focus_candidates`：**符合**（`focus_detector.py:150-155`）。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |

*无缺陷。*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-13: PO Acceptance`（保持，停在 **Gate 4** 等待 PO 验收关闭；返工次数保持 `0`）
  - Review 列登记：[REV-13.md](REV-13.md)
- **给 PO 的人工验证建议**：
  1. 在 macOS 上确认「本地 AI 增强」仍默认可用且文案为 `Apple Vision`，扫描后人脸/闭眼/美学缺陷与旧版本一致。
  2. 在 Windows 上确认 Apple Vision 不可用时不会误启用该复选框；待 US-14 的 YuNet 模型就绪后再验证跨平台标签切换。
