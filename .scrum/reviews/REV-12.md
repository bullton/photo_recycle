# REV-12：US-12 独立质量审查报告

- **Review ID**：`REV-12`
- **关联 Story**：`US-12`（Spec：[US-12.md](../specs/US-12.md)）
- **审查轮次**：`第 2 轮（终审通过，PO 已验收关闭）`
- **基准范围**：`c419c91..HEAD`（对应提交 `fcf145d`）
- **审查范围**：本次实际涉及文件清单：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/core/yolo_detector.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_ort_provider.py`
  - `.scrum/sprint-board.md`（仅流程状态流转，不计入代码改动）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `get_yolo_model_urls()` 正确读取 `PHOTO_RECYCLE_HF_ENDPOINT` 并去重，未设置时按 `[YOLO_MODEL_URL, YOLO_MODEL_MIRROR_URL]` 顺序返回 | 单测 + diff 审阅 | `PASS` | `config.py:61-78` 实现端点前置、去重与默认顺序；`tests/test_ort_provider.py:121` 覆盖无环境变量、带尾斜杠端点、端点与主源重复三种情况，实测通过 |
| AC-2 | `download_yolo_model()` 主源超时/失败时回退镜像、64KB 分块进度、原子落盘并重置 `_DEFAULT_DETECTOR` 加载状态 | 单测 + diff 审阅 + 临时探针复现 | `FAIL` | 镜像回退、64KB 分块、原子落盘均正确（`yolo_detector.py:200-286`，测试 `tests/test_ort_provider.py:158` 通过）；但**重置逻辑仅在 `dest_path is None` 时生效**（`yolo_detector.py:244-249`、`279-280`），而 UI 下载始终传入显式默认路径（`main_window.py:713`、`720`），因此下载完成后不会重置 `_DEFAULT_DETECTOR`。临时探针实测：显式默认路径 `reset_calls = 0`，无参调用 `reset_calls = 1`。若用户先扫描（已触发一次加载失败）再下载，模型需重启应用才能生效，违背本 Story 目标与 AC-2；现有单测以 `tmp_path` 作为显式 dest，未覆盖重置分支 |
| AC-3 | `tests/test_ort_provider.py` 新增 3 个指定测试函数且全部通过 | 单测执行 | `PASS` | `test_get_yolo_model_urls_honors_hf_endpoint_env`、`test_download_yolo_model_falls_back_to_mirror_and_reports_progress`、`test_filter_bar_yolo_model_button_states_and_signal` 均存在并通过 |
| AC-4 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | 见第 2 节；聚合验收命令退出码 `0`，`25 passed`（US-12 子集 14 项全部通过） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的聚合验收命令（Windows PowerShell 5.1，使用 ; 分隔；--no-sync 防止改写 uv.lock）
uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py tests/test_vision_and_cv.py tests/test_onnx_face.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`25 passed, 0 failed, 0 skipped`（`25 passed in 5.89s`）
- **US-12 子集**：`test_focus_detector.py` 5 项 + `test_ort_provider.py` 7 项 + `test_ui_model.py` 2 项 = **14 passed**
- **补充全量回归**：`uv run --no-sync --python 3.12 pytest -q` → `83 passed, 1 failed`，退出码 `1`
  - 唯一失败为 `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`，报错 `OleSetClipboard: ... COM error 0x800401d0: OpenClipboard 失败`。单独复跑该测试 **2 次均复现** 同一错误，属于本机剪贴板被其他进程占用的**环境性问题**（不是随机抖动），且该测试与 US-12 改动文件无交集；不作为 US-12 缺陷。
  - 全量命令已加 `--no-sync`，审查结束 `uv.lock` 无改动。

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：代码改动严格落在 US-12「计划改动文件清单」5 个文件内，无多余业务文件；`sprint-board.md` 仅为流程状态流转。
- [x] **禁止触碰**：未改 `uv.lock`、`[project.dependencies]` 默认依赖、`vision_ai.py`、`database.py`、`scanner.py`、任何 UI 以外模块；未引入新网络库（仅标准库 `urllib.request`）。
- [x] **无顺手重构**：`FilterBar`/`MainWindow` 仅新增模型下载相关信号、按钮、状态与线程；既有控件 `objectName` 与阈值滑块逻辑未动。
- [x] **跨平台隔离**：新增逻辑 100% 双端共用；`atomic_replace_safe` / `unlink_safe` 来自既有 `win_fs` 适配层，无模块顶层 Win32 调用。
- [x] **Gate 2 合规**：本 Story 未改 SQLite Schema、核心 API 契约或新增第三方依赖，符合 Spec「涉及 Gate 2：否」。
- [x] **错误处理**：下载异常/取消/大小不足均清理临时文件（`yolo_detector.py:206-208`、`267-276`），原子落盘；取消语义正确，不继续尝试镜像（`269-270`）。D-1 的重置缺陷已单独记录。

### US-12 专项核查

- `FilterBar.__init__` 仅做 `.is_file()` 轻量检查，未初始化 ORT、未自动联网（`filter_bar.py:84-85`、`303-306`）：**符合**。
- `download_yolo_model` 兼容旧 0/1/2 位置参数，具备超时、镜像回退、64KB 分块、取消清理与原子落盘（`yolo_detector.py:236-286`）：**符合**；重置 `_DEFAULT_DETECTOR` 在 UI 默认路径场景失效，见 D-1。
- `MainWindow.closeEvent` 先设取消标志、断开信号再 `wait(3000)`（`main_window.py:756-772`、`1251-1253`）：**基本符合**；`wait` 超时后仅 `setParent(None)` 仍可能留下运行中的 QThread，见 D-2。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Major` | `src/photo_recycle/core/yolo_detector.py:244-249`、`279-280`；`src/photo_recycle/ui/main_window.py:713`、`720` | 当 `dest_path` 显式传入时 `default_target` 恒为 `None`，下载成功后不调用 `_DEFAULT_DETECTOR.reset_load_state()`；而 UI 下载恰好传入显式默认路径。结果是：用户先扫描（`_ensure_loaded()` 已把 `_load_attempted` 置 True）后再下载，模型仍不可用，必须重启应用，直接违背 AC-2 与「下载完无需重启」目标。临时探针已复现：显式默认路径 `reset_calls=0`，无参 `reset_calls=1`。 | 重置条件应与「目标是否为默认模型路径」解耦于 `dest_path` 是否为 `None`：例如比较 `target.resolve()` 与 `(get_models_dir() / YOLO_MODEL_FILENAME).resolve()`，相等即调用 `_DEFAULT_DETECTOR.reset_load_state()`（`_DEFAULT_DETECTOR` 非空时）；并新增测试覆盖「显式传入默认路径也会重置」（现有测试传入 `tmp_path`，未覆盖该分支）。 |
| D-2 | `Minor` | `src/photo_recycle/ui/main_window.py:769-772` | `closeEvent` 中 `wait(3000)` 超时后仅 `setParent(None)`，并未停止 QThread；若关闭时下载 socket 正阻塞（`urlopen` 超时 20s），线程仍可能运行，存在 Qt 退出崩溃风险，与 Spec「严禁悬挂 QThread」的意图不完全一致。 | 建议在 `wait(3000)` 失败时记录告警，并确保 worker 能更快响应取消（如缩短分块/设置可中断读取），或延长等待至覆盖一次网络超时后再退出；不要仅靠 `setParent(None)` 规避析构。 |

## 5. 最终结论与看板流转建议

- **结论**：`CHANGES_REQUESTED`
- **看板流转**：
  - `US-12: PO Acceptance → In Progress`（返工次数 `0 → 1`；未达连续 2 次，不触发 Gate 3 熔断）
  - Review 列登记：[REV-12.md](REV-12.md)
  - 返工重点：D-1（必须修复）；D-2 建议一并加固。
- **给 PO 的人工验证建议**：
  1. 先在没有 YOLO 模型的情况下执行一次扫描/焦点检测，使 `_DEFAULT_DETECTOR` 进入已尝试加载状态，再点击「下载物体识别模型」；下载完成后不重启应用直接再次检测，确认模型已生效（用于验证 D-1 修复）。
  2. 下载过程中直接关闭窗口，观察是否出现 Qt `QThread: Destroyed while thread is still running` 或卡死（用于验证 D-2）。

---

## 6. 第 2 轮复核记录（PO 验收前核验）

- **复核提交**：`4f873c7`（`fix(windows): address US-12 and US-14 QA review defects`）
- **缺陷闭环核验**：
  - **D-1（`Major`）已修复**：`src/photo_recycle/core/yolo_detector.py` 改为比较 `target.resolve() == default_path.resolve()`，显式传入默认模型路径时同样调用 `_DEFAULT_DETECTOR.reset_load_state()`；已新增回归测试 `test_download_yolo_model_resets_detector_for_explicit_default_path` 并通过。
  - **D-2（`Minor`）已修复**：`src/photo_recycle/ui/main_window.py` 将 `_ModelDownloadWorker` 的 `timeout` 设为 `10.0s`，并在 `wait(3000)` 未退出时记录告警、延长等待 `10000ms` 后再兜底记录告警并分离父对象。
- **聚合回归结果**：`uv run --no-sync --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py tests/test_vision_and_cv.py tests/test_onnx_face.py tests/test_ui_model.py tests/test_folder_browser.py tests/test_scanner_db.py tests/test_multiselect.py -v` → **`37 passed in 34.87s`**（退出码 `0`）。
- **第 2 轮最终结论**：**`PASS`**（PO 已确认验收关闭，`US-12` → `Done`）。
