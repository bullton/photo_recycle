# REV-11：US-11 独立质量审查报告

- **Review ID**：`REV-11`
- **关联 Story**：`US-11`（Spec：[US-11.md](../specs/US-11.md)）
- **审查轮次**：`第 1 轮`
- **基线提交**：`50e0075`（`docs(scrum): plan and approve Sprint 3 M3+M4 specs US-11 to US-14`）
- **审查范围**：本次 `git status` / `git diff` 实际涉及文件清单：
  - `src/photo_recycle/core/ai/__init__.py`（新增）
  - `src/photo_recycle/core/ai/ort_provider.py`（新增）
  - `src/photo_recycle/core/yolo_detector.py`（修改）
  - `pyproject.toml`（修改）
  - `tests/test_ort_provider.py`（新增）
  - `.scrum/sprint-board.md`（修改，仅 `US-11` 状态 `Spec Ready → Review`，属流程看板流转，不计入代码改动）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `select_ort_providers` 严格按 `CUDA > DirectML > CoreML > CPU` 排序，忽略 `AzureExecutionProvider`，并正确响应 `PHOTO_RECYCLE_ORT_PROVIDER` 与 `force_cpu=True` | 单测 + diff 审阅 | `PASS` | `ort_provider.py:32-69` 按 `PREFERRED_ORDER` 过滤并补 CPU 兜底；`test_select_ort_providers_priority_and_env_override` 覆盖排序、忽略 Azure、`force_cpu`、`DML`/`cuda`/`cpu` 覆盖，实测通过 |
| AC-2 | `create_ort_session` 在 GPU 初始化抛错时自动回退 CPU 并返回 `(session, "CPUExecutionProvider")`；Windows 中文路径下传给 `ort.InferenceSession` 的首参数为 `bytes` | 单测 + diff 审阅 | `PASS` | `ort_provider.py:98-129` 首试失败后以 `["CPUExecutionProvider"]` 重试；`ort_provider.py:84-95` 在 Windows 非 ASCII / `len>=240` 时经 `to_fs_path` 读 `bytes`；`test_create_ort_session_falls_back_to_cpu_when_gpu_fails`、`test_create_ort_session_loads_bytes_for_windows_unicode_path` 实测通过 |
| AC-3 | `tests/test_ort_provider.py` 必含 4 个指定测试函数且全部通过 | 单测执行 | `PASS` | 4 个函数名与 Spec 完全一致：`test_select_ort_providers_priority_and_env_override`、`test_describe_active_provider_labels`、`test_create_ort_session_falls_back_to_cpu_when_gpu_fails`、`test_create_ort_session_loads_bytes_for_windows_unicode_path`，均 `PASSED` |
| AC-4 | 执行验收命令全部通过（退出码 0） | 实测执行 | `PASS` | 见第 2 节，退出码 `0`，`9 passed` |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（Windows PowerShell 5.1，使用 ; 分隔）
uv run --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py -v
```

- **退出码**：`0`
- **测试统计**：`9 passed, 0 failed, 0 skipped`（`9 passed in 2.23s`）
- **全量回归（补充执行，非 US-11 AC 要求）**：`uv run --python 3.12 pytest -q` → `75 passed, 1 failed`，退出码 `1`。
  - 失败项为 `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`，报错为 `OleSetClipboard: ... COM error 0x800401d0: OpenClipboard 失败`（系统剪贴板被占用，属**本机环境性失败**）。该测试与 US-11 改动文件（`core/ai/`、`yolo_detector.py`、`pyproject.toml`）无交集，US-11 未触碰 UI/剪贴板，判定与本次改动无因果关系；建议在释放剪贴板占用后复跑确认。
- **附带说明**：执行 `uv run ...` 会依据新增的可选依赖自动改写 `uv.lock`；该副作用已恢复为 HEAD 状态，审查结束时 `uv.lock` 无改动。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：代码实际改动完全落在 `US-11`「计划改动文件清单」内（5 个文件），无多余代码文件；`.scrum/sprint-board.md` 仅做 `Spec Ready → Review` 流程流转，属看板维护，不计为代码越界。
- [x] **禁止触碰**：未触碰 `Out of Scope`；`_letterbox`、`_decode_yolo_output`、`select_primary_detection`、`download_yolo_model()` 逻辑未改；未改 `uv.lock`、`[project.dependencies]` 默认依赖、UI、`database.py`、`scanner.py`、`vision_ai.py`。
- [x] **无顺手重构**：仅替换 `_ensure_loaded()` 的 Session 创建路径并新增 `_infer_lock` / `active_provider` / `reset_load_state`，无未授权重命名、格式化或无关逻辑重写。
- [x] **跨平台隔离**：`core/ai` 顶层无 Win32 调用；`win_fs.to_fs_path` 仅在 `_is_windows()` 分支内延迟导入；macOS 侧保留 `CoreMLExecutionProvider` 路由，未强制 `Fusion`、未破坏 Apple Vision 路径。
- [x] **Gate 2 合规**：`pyproject.toml` 仅新增 `[project.optional-dependencies]` 的 `win-dml` / `win-cuda`，均带 `sys_platform == 'win32'` marker，已由 PO 在 Sprint 3 Gate 1+2 批准（见 `sprint-board.md` 阻塞表）；未改 Schema / 核心 API / 鉴权。
- [x] **错误处理**：GPU 初始化异常自动回退 CPU；模型缺失/加载失败由 `_ensure_loaded()` 捕获并返回 `False`，不阻塞启动；`detect()` 对 `run()` 异常返回空列表，符合故障隔离要求。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/core/ai/ort_provider.py:98-104` | `create_ort_session` 为公共函数但缺少返回类型注解，不符合 `rules.md` 第三节「公共函数与方法提供完整类型注解」；Spec 契约块本身也未写返回类型，属规范细节偏差。 | 建议补 `-> tuple["ort.InferenceSession", str]`（或 `tuple[Any, str]`）注解；不阻塞验收。 |
| D-2 | `Minor` | `src/photo_recycle/core/ai/ort_provider.py:56-64` | 注释第 62 行称「未知或不可用的显式请求均回退 CPU」，但代码对**未知**环境值（如 `PHOTO_RECYCLE_ORT_PROVIDER=rocm`）不会回退 CPU，而是继续走默认 GPU 全量选择；仅对「已知但不可用」回退 CPU。行为本身安全（仍以 CPU 兜底），但注释与实现不一致，易误导后续维护。 | 建议统一为「未知值按默认优先级选择」或对未知值显式回退 CPU，并同步修正注释/测试；不阻塞验收。 |
| D-3 | `Minor` | `src/photo_recycle/core/ai/ort_provider.py:122-124` | 成功时直接以 `providers[0]` 作为 `active_provider` 返回；若 ONNX Runtime 在 provider 已注册但实际初始化降级时未抛异常而是内部回退 CPU，返回的 provider 名称可能与真实运行 provider 不一致（影响 UI 徽标准确性）。 | 建议改用 `session.get_providers()[0]`（及 `get_providers()` 判定）回填真实激活 provider；不阻塞验收。 |

*(无 `Blocker` / `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-11: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）；返工次数保持 `0`。
  - Review 列登记：[REV-11.md](REV-11.md)。
- **给 PO 的人工验证建议（若 PASS）**：
  1. 在 Windows 机器安装可选依赖 `uv sync --extra win-dml`（或 `--extra win-cuda`）后启动应用，确认 YOLO 检测可用且 `active_provider` 显示符合预期，GPU 不可用时仍能自动落到 CPU。
  2. 将模型放在含中文/长路径的目录下启动，确认加载不因路径编码失败；macOS 侧无需额外操作（默认 `uv sync` 不受影响）。
  3. 若需全量回归验收，请在关闭占用剪贴板的程序后再执行 `uv run --python 3.12 pytest -q`，排除本次环境性剪贴板失败。
