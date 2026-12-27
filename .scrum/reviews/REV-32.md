# REV-32：US-32 独立质量审查报告

- **Review ID**：`REV-32`
- **关联 Story**：`US-32`（Spec：[US-32.md](../specs/US-32.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及业务/文档/脚本文件清单（另 `.scrum/specs/US-32.md` 与 `.scrum/sprint-board.md` 为 Coordinator 流程追踪更新）：
  - `README.md`
  - `scripts/setup_windows.ps1`
  - `docs/WINDOWS_ADAPTATION_PLAN.md`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `README.md` 完整包含 Windows 便携包构建说明（`scripts/build_windows.ps1` 默认 CPU 与 `-OrtBackend dml`、`dist\PhotoRecycle-v0.3.1-win64-portable.zip`、零 `.onnx` 内置、便携 `data/` 与只读降级 `%LOCALAPPDATA%\PhotoRecycle\data`、SMB/可移动介质安全策略），环境变量与脚本名一字不差，AI 引擎表同步至 `v0.3.1`（YOLO 三档、`U²-Net-P`、`YOLO-World` 航空部位），且不删既有内容 | diff 与全文审阅 + 源码对照 | `PASS` | `README.md:L97-L124` 完整覆盖构建命令、CPU/DML 产物名、便携 `data\` 与 `%LOCALAPPDATA%\PhotoRecycle\data` 只读回退、零 `.onnx` 内置与 SMB/SD 卡隔离区策略；`PHOTO_RECYCLE_CACHE_DIR` / `PHOTO_RECYCLE_MODEL_DIR` / `PHOTO_RECYCLE_ORT_PROVIDER` / `PHOTO_RECYCLE_HF_ENDPOINT` 与 `config.py` / `ort_provider.py` 完全一致；`L149-L157` 准确同步 YOLO 三档、`U²-Net-P`、`YOLO-World-s` 与 2048px 精修说明；macOS 章节、双截图、快捷键速查表与历史更新日志均完整保留 |
| AC-2 | `scripts/setup_windows.ps1` 移除 `"will be enabled in M3"` 过时文案，保持参数签名不变，按 `-Gpu cpu\|dml\|cuda` 执行真实 `uv sync`（含 `--extra win-dml` / `--extra win-cuda` 与互斥说明），PowerShell 5.1 AST 解析 0 错误 | diff 审阅 + AST 实测 | `PASS` | `scripts/setup_windows.ps1:L1-L6` 参数签名与 Spec 第 3 节完全一致；`L23-L39` 按 `dml` / `cuda` / `cpu` 分别执行 `uv sync --python 3.12 --extra win-dml`、`--extra win-cuda`、`uv sync --python 3.12` 并输出三者互斥提示，已彻底清除 `"will be enabled in M3"` 占位文案；AST 解析 0 错误 |
| AC-3 | `docs/WINDOWS_ADAPTATION_PLAN.md` 总进度追踪表中 `W0-1`~`W5-2` 全部更新为 `[x]` 并标注对应 Story ID 与 M5 备注 | diff 审阅 + 看板对照 | `PASS` | `docs/WINDOWS_ADAPTATION_PLAN.md:L79-L96` 全部 16 项（`W0-1`~`W5-2`）已勾选 `[x]`，对应 `US-01`~`US-14`、`US-31`、`US-32` 与 `.scrum/sprint-board.md` 完全一致，且补充了 M5 实际打包参数与收尾备注 |
| AC-4 | 校验 `setup_windows.ps1` 与 `build_windows.ps1` PowerShell 5.1 AST 语法通过，执行全量回归 `uv run --no-sync --python 3.12 pytest -v` 且不污染 `uv.lock` | 实测执行 | `PASS` | AST 校验退出码 `0`（两脚本均 `0 errors`）；全量回归 `157 passed, 2 failed`（`0` 与 `US-32` 相关回归；2 项失败均为未触碰的 `tests/test_win_ui.py` 既有基线/宿主剪贴板占用问题，详见证第 2 节基线核验）；执行后 `git diff uv.lock` 为空 |

## 2. 自动化测试执行记录

```powershell
# 1. PowerShell 5.1 AST 语法校验（setup_windows.ps1 & build_windows.ps1）
$e1 = $null; [System.Management.Automation.Language.Parser]::ParseFile('scripts/setup_windows.ps1', [ref]$null, [ref]$e1) | Out-Null; Write-Output "setup_windows.ps1 AST errors: $($e1.Count)"; if ($e1.Count -gt 0) { $e1; exit 1 }; $e2 = $null; [System.Management.Automation.Language.Parser]::ParseFile('scripts/build_windows.ps1', [ref]$null, [ref]$e2) | Out-Null; Write-Output "build_windows.ps1 AST errors: $($e2.Count)"; if ($e2.Count -gt 0) { $e2; exit 1 }; Write-Output "AST_OK"

# 2. 全量单元测试回归（不污染 uv.lock）
uv run --no-sync --python 3.12 pytest -v

# 3. 剪贴板用例单跑复核 + uv.lock 校验
uv run --no-sync --python 3.12 pytest tests/test_win_ui.py -k test_folder_tree_and_grid_copy_path_to_clipboard -v
git diff uv.lock
```

- **AST 校验结果**：退出码 `0`（`setup_windows.ps1 AST errors: 0`，`build_windows.ps1 AST errors: 0`，`AST_OK`）
- **全量回归统计**：退出码 `1`，`157 passed, 2 failed, 0 skipped, 4 warnings`（耗时 `71.95s`）
- **`git diff uv.lock`**：空输出（零污染）
- **2 项非阻塞既有基线/环境失败核验（均与 `US-32` 零关联，`US-32` 禁止修改 `src/` 与 `tests/`）**：
  1. `tests/test_win_ui.py::test_dark_palette_and_fusion_style_applied`（`tests/test_win_ui.py:195`）：`ValueError: substring not found`（断言查找字面量 `"QApplication(sys.argv)"`）。经核查 `src/photo_recycle/main.py:35`，入口自 `v0.2.0` 支持 `--version` CLI 参数起已改为 `app = QApplication([sys.argv[0], *args])`；本 Story 未触碰 `main.py` 或 `tests/test_win_ui.py`，属既有 `HEAD` 基线漂移（`.scrum/sprint-board.md` 已有记录，建议后续另立维护 Story 更新断言）。
  2. `tests/test_win_ui.py::test_folder_tree_and_grid_copy_path_to_clipboard`（`tests/test_win_ui.py:624`）：第 1 步文件夹树复制成功，第 2 步网格复制触发 Windows 宿主桌面剪贴板占用报错 `QtWarningMsg: OleSetClipboard: Failed to set mime data (text/plain) on clipboard: COM error 0x800401d0: OpenClipboard`；单跑复现同一宿主 COM 剪贴板锁（退出码 `1`）。本 Story 未触碰任何 UI 或测试代码，属既有 Windows 环境剪贴板竞争问题。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际业务/脚本/文档 `git diff` 仅包含 `US-32`「计划改动文件清单」内的 3 个文件（`README.md`、`scripts/setup_windows.ps1`、`docs/WINDOWS_ADAPTATION_PLAN.md`），无任何无关文件改动。
- [x] **禁止触碰**：`src/`、`tests/`、`pyproject.toml`、`uv.lock`、`packaging/windows/photo_recycle.spec`、`scripts/build_windows.ps1` 均零修改；`README.md` 既有 macOS 章节、截图链接、快捷键速查表、历史更新日志及 `v0.3.1` 版本号均完整保留。
- [x] **无顺手重构**：无未经 Spec 授权的重命名、格式化或逻辑重写。
- [x] **跨平台隔离**：未引入跨平台红线风险；`scripts/setup_windows.ps1` 位于 Windows 专属脚本层且使用纯 ASCII + PowerShell 5.1 语法，不影响 macOS。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心 API 契约或新增第三方依赖；`uv.lock` 零变更。
- [x] **错误处理**：`scripts/setup_windows.ps1` 在每步 `uv sync` 后均检查 `$LASTEXITCODE` 并在失败时透传退出码，`try / finally` 保证 `Pop-Location` 清理。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `README.md:L102` | HTML `<summary><strong>Windows 便携包构建与运行说明（PyInstaller `--onedir`）</strong></summary>` 内嵌了 Markdown 反引号，GitHub 渲染器在 HTML 标签内通常将 `` `--onedir` `` 按纯文本显示而非行内代码。 | 非阻塞；后续顺手整理文档时可改为 `<code>--onedir</code>` 或去掉反引号。 |

*(0 Blocker，0 Major，1 条非阻塞 Minor。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-32: Review → PO Acceptance`（与 `US-31` 一并停在 **Gate 4（Sprint 6 / M5 里程碑）** 等待 PO 验收关闭）
- **给 PO 的人工验证建议**：
  1. 在 GitHub / 本地 Markdown 预览中抽查 `README.md` 的 Windows 便携包折叠块与 `v0.3.1` AI 对焦引擎表格排版。
  2. （可选）实机用 PowerShell 5.1 试跑 `powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -SkipTests`（或结合 `US-31` 产出的 `dist\PhotoRecycle\PhotoRecycle.exe` 做离线无 Python 环境双击冒烟，核验便携 `data\` 创建与只读目录回退 `%LOCALAPPDATA%\PhotoRecycle\data`）。
  3. 后续如计划清理全量回归的 2 项既有 `tests/test_win_ui.py` 基线问题，可另立小 Story 修复 `test_dark_palette_and_fusion_style_applied` 对 `QApplication(...)` 的源码断言并给剪贴板测试增加 mock/重试容错。
