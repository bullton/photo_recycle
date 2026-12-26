# REV-29：US-29 独立质量审查报告

- **Review ID**：`REV-29`
- **关联 Story**：`US-29`（Spec：[US-29.md](../specs/US-29.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及业务/文档/测试文件清单（不含协调员状态追踪文件 `.scrum/sprint-board.md`、`.scrum/specs/US-29.md` 及既有 `.gitignore`）：
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `pyproject.toml`
  - `src/photo_recycle/__init__.py`
  - `CHANGELOG.md`
  - `tests/test_aircraft_focus.py`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `FilterBar` 缺失模型显示 `"下载飞机部位模型 (~49MB)"`（启用）并点击发射 `download_aircraft_part_model_requested`；下载中显示进度百分比并禁用；就绪后显示 `"飞机部位: 已就绪"` 并禁用 | 单测 + diff 审阅 | `PASS` | `filter_bar.py:L66,L112-L114,L399-L404,L598-L620`；`__init__` 仅做 `.is_file()` 轻量检查；Tooltip 完整匹配 Spec；拆分为 `AI 模型:` + `专项模型:` 紧凑两行（spacing=6）防 1366px 溢出；既有 6 组模型控件属性与文案无回归；`test_filter_bar_aircraft_part_model_button_states_and_signal` 通过 |
| AC-2 | `MainWindow` 的 `_ModelDownloadWorker` 支持 `mode="aircraft_part"`，下载完成后即时刷新 `btn_aircraft_part_model` 为就绪态且状态栏给出提示，无需重启应用；窗口关闭复用 `_stop_model_download()` 安全回收 | diff 审阅 + 集成测试 | `PASS` | `main_window.py:L38,L186-L192,L308-L310,L921-L928,L964-L965,L989-L992,L1017-L1020,L1046-L1048`；调用 `download_aircraft_part_model(...)`（内置原子替换与 `_DEFAULT_AIRCRAFT_DETECTOR.reset_load_state()` 实现免重启生效）；取消异常后缀 `"download cancelled"` 与失败弹窗抑制逻辑匹配；`test_ui_model.py` 验证 `MainWindow` 信号装配与关闭回收 |
| AC-3 | `photo_recycle.__version__ == "0.3.1"` 且与 `pyproject.toml` 的 `version = "0.3.1"` 一致，`CHANGELOG.md` 包含 `## [0.3.1]` 条目 | 单测 + diff 审阅 | `PASS` | `pyproject.toml:L3`、`src/photo_recycle/__init__.py:L3`、`CHANGELOG.md:L5-L15`；`test_version_0_3_1_consistency` 与 `tests/test_version.py` 全部通过 |
| AC-4 | `tests/test_aircraft_focus.py` 新增并通过至少 2 个指定测试函数：`test_filter_bar_aircraft_part_model_button_states_and_signal`、`test_version_0_3_1_consistency` | 单测执行 | `PASS` | `tests/test_aircraft_focus.py:L525-L571`，两项新增测试均实际运行并 `PASSED` |
| AC-5 | 聚合验收命令全部通过（退出码 0），且 `git diff` 仅包含上述 6 个计划文件 | 实测执行 + `git status` / `git diff` | `PASS` | 聚合验收 `48 passed`（退出码 `0`）；`tests/test_version.py` `1 passed`（退出码 `0`）；代码/配置/文档变更严格限定在 6 个计划文件，`uv.lock` 未改动，无 `.onnx` 文件被追踪或暂存 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令 1（Spec 聚合验收命令，PowerShell 5.1，含 --no-sync）
uv run --no-sync --python 3.12 pytest tests/test_aircraft_focus.py tests/test_focus_detector.py tests/test_saliency.py tests/test_animal_eye.py tests/test_ort_provider.py tests/test_ui_model.py -v
```

- **退出码**：`0`
- **测试统计**：`48 passed, 0 failed, 0 skipped`（耗时 `8.17s`）

```powershell
# 实际执行的命令 2（版本与 CLI --version 一致性校验）
uv run --no-sync --python 3.12 pytest tests/test_version.py -v
```

- **退出码**：`0`
- **测试统计**：`1 passed, 0 failed, 0 skipped`（耗时 `0.29s`）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际 `git diff` 代码/配置/文档文件完全包含在 `US-29` 的 6 个计划改动文件内（`.scrum/sprint-board.md`、`.scrum/specs/US-29.md` 为 Coordinator 状态追踪，`.gitignore` 为既有无关变动；无其他无关文件改动）。
- [x] **禁止触碰**：`storage/database.py`、`core/focus_detector.py`、`core/aircraft_focus.py`、`core/yolo_detector.py`、`core/vision_ai.py`、`ui/inspector_panel.py`、`ui/inspect_dialog.py`、`uv.lock` 均 100% 未修改；`pyproject.toml` 仅修改 `version = "0.3.1"`，零依赖变更；零 `.onnx` 文件被 Git 追踪或暂存。
- [x] **无顺手重构**：所有改动紧扣 US-29 Spec 契约与紧凑两行布局防溢出要求，未改动既有按钮属性名、信号或逻辑。
- [x] **跨平台隔离**：100% 属于第 1 层跨平台共享 UI，未引入任何 `sys.platform` 分支或平台专属 API，macOS 与 Windows 完全兼容。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心 API 契约或新增任何第三方依赖。
- [x] **错误处理**：模型下载失败时恢复按钮启用态、状态栏提示并弹窗（取消时抑制弹窗），窗口关闭复用 `_stop_model_download()` 触发 `cancel_event` 并回收 `QThread`。

## 4. 缺陷清单（Defects）

无缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-29: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭并完成 `v0.3.1` 里程碑收官）
- **给 PO 的人工验证建议（若 PASS）**：
  - 在 1366×768 窗口下展开「设置与阈值」抽屉，确认「AI 模型」与「专项模型」两行按钮排版紧凑无截断，且悬浮 `下载飞机部位模型 (~49MB)` 显示预期 Tooltip；
  - 点击 `下载飞机部位模型 (~49MB)` 验证进度百分比刷新、下载完成后状态栏提示与按钮切换为 `飞机部位: 已就绪`（无需重启即可生效）。
