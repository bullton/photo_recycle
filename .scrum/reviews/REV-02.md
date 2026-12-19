# REV-02：US-02 独立质量审查报告

- **Review ID**：`REV-02`
- **关联 Story**：`US-02`（Spec：[US-02.md](../specs/US-02.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git status` 中属于 `US-02` 的实际涉及文件清单：
  - `scripts/setup_windows.ps1`（新增，未跟踪）
  - `scripts/run_windows.ps1`（新增，未跟踪）
  - *注：工作区同时存在并行 `US-03` 的未跟踪文件 `src/photo_recycle/core/win_fs.py`、`tests/test_win_fs.py`、`.scrum/reviews/REV-03.md`，以及 `.scrum/sprint-board.md`（看板状态更新，3+/3-）。经 `git diff -- src tests pyproject.toml` 核验，`src/`、`tests/`、`pyproject.toml` 下无任何已跟踪文件被修改。*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `scripts/setup_windows.ps1` 与 `scripts/run_windows.ps1` 均通过 PowerShell 5.1 语法解析（零语法错误） | `[System.Management.Automation.Language.Parser]::ParseFile(...)`（PS `5.1.26100.10248`） | `PASS` | `scripts/setup_windows.ps1`: `PARSE_ERRORS=0`；`scripts/run_windows.ps1`: `PARSE_ERRORS=0` |
| AC-2 | `powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -SkipTests` 返回退出码 `0` 且不运行 pytest | 实测执行（沙箱内） | `PASS` | 退出码 `0`；输出仅含 `Syncing environment with uv (Python 3.12)...`、`Resolved 30 packages`、`Checked 25 packages`、`Setup complete.`，未执行 pytest |
| AC-3 | `powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1` 完成同步并通过 `pytest -q`（退出码 `0`） | 实测执行（沙箱内） | `PASS` | 退出码 `0`；`50 passed in 36.93s`（`tests/test_win_fs.py` 含 6 条测试已全部纳入通过） |
| AC-4 | Spec 第 6 节组合验收命令全部通过（退出码为 0） | 原文实测执行（沙箱内） | `PASS` | 见第 2 节；`AC4_EXIT=0`，`50 passed in 36.16s` |

### 附加 Spec / `rules.md` 契约核查

| 检查项 | 证据 / 备注 | 结果 |
| :--- | :--- | :---: |
| 编码与 BOM 安全 | 两文件均为纯 7-bit ASCII（`setup_windows.ps1`: `LEN=1473, BOM=False, NON_ASCII=0`；`run_windows.ps1`: `LEN=225, BOM=False, NON_ASCII=0`），PS 5.1 在 GBK/ANSI 默认代码页下无乱码风险 | `PASS` |
| 禁用 `&&` / `||` | 文本检查两文件均 `AND=False, OR=False`，无 PS 7+/bash 语法 | `PASS` |
| `param(...)` 契约 | `Get-Command` 与 AST 校验：`WithYolo` (`SwitchParameter`)、`SkipTests` (`SwitchParameter`)、`Gpu` (`String`, `ValidateSet("cpu","dml","cuda")`, 默认 `"cpu"`) | `PASS` |
| `-Gpu` 参数行为 | 实测 `-Gpu dml`（`RC_DML=0`）、`-Gpu cuda`（`RC_CUDA=0`）均打印 `M3 (W3-1)` 提示且仅执行基础 CPU 同步；`-Gpu invalid` 被 `ValidateSet` 拒绝（`RC_INVALID=-1`） | `PASS` |
| `$PSScriptRoot` 与 `try/finally` | 两脚本均使用 `(Resolve-Path (Join-Path $PSScriptRoot "..")).Path` + `Push-Location`/`finally { Pop-Location }`；实测从 `scripts/` 子目录调用 `setup_windows.ps1` 后 `CWD` 正确恢复为 `D:\Code\photo_recycle\scripts`，且子进程验证 `try { ... exit 7 } finally { Pop-Location }` 仍执行 `Pop-Location` 并返回退出码 `7` | `PASS` |
| `$LASTEXITCODE` 检查 | `setup_windows.ps1:L25,L34,L40` 每次 `uv` 调用后均检查 `if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }`；`run_windows.ps1:L7` 唯一 `uv run` 后直接 `exit $LASTEXITCODE` | `PASS` |
| 入口引用一致性 | `setup_windows.ps1:L33` 调用的 `python -m photo_recycle.core.yolo_detector` 对应 `yolo_detector.py:L295-L298` 的 `__main__` 入口；`run_windows.ps1:L6` 调用的 `photo-recycle` 对应 `pyproject.toml:L27` `[project.scripts]` | `PASS` |
| `setup_windows.ps1` `uv` 检查 | `setup_windows.ps1:L13-L21` 使用 `Get-Command uv -ErrorAction SilentlyContinue`，缺失时打印纯 ASCII 安装指引并 `exit 1` | `PASS` |

*(注：为避免联网下载模型与写入运行期 `data/` 目录，本次未实测执行 `-WithYolo`，仅做静态核对与 `yolo_detector.py` 入口验证；`run_windows.ps1` 为 GUI 启动入口，本次未启动桌面窗口，仅做 AST 解析、契约检查及 `finally/exit` 行为验证。)*

## 2. 自动化测试执行记录

```powershell
# 1. 语法解析、编码、参数契约与 git 边界校验（PS 5.1.26100.10248）
[System.Management.Automation.Language.Parser]::ParseFile(...)
git status --untracked-files=all; git diff -- src tests pyproject.toml

# 2. AC-2
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -SkipTests

# 3. AC-3
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1

# 4. AC-4（原文执行）
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -SkipTests; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1

# 5. 边界测试（CWD 恢复、-Gpu 参数校验、test_win_fs 收集核验）
Set-Location scripts; & .\setup_windows.ps1 -SkipTests -Gpu dml; Set-Location ..
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -SkipTests -Gpu cuda
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -SkipTests -Gpu invalid
uv run --python 3.12 pytest --collect-only -q tests/test_win_fs.py
```

- **退出码**：`0`（AC-1 / AC-2 / AC-3 / AC-4 / `-Gpu dml` / `-Gpu cuda` / `test_win_fs` 收集均返回 `0`；负例 `-Gpu invalid` 按预期被拒绝并返回 `-1`）
- **测试统计**：
  - AC-3 单独执行：`50 passed in 36.93s`（`0 failed, 0 skipped`）
  - AC-4 原文执行：`50 passed in 36.16s`（`0 failed, 0 skipped`）
  - `tests/test_win_fs.py` 收集统计：`6 tests collected in 0.03s`（已包含在上述 50 条通过用例内）
- **执行环境**：均在沙箱内直接通过，无需 `BypassSandbox`。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：`US-02` 产物仅为 `scripts/setup_windows.ps1` 与 `scripts/run_windows.ps1`，完全在计划改动文件清单内（工作区其余未跟踪文件 `win_fs.py`、`test_win_fs.py`、`REV-03.md` 属并行 `US-03`，`.scrum/sprint-board.md` 为看板更新）。
- [x] **禁止触碰**：`git diff -- src tests pyproject.toml` 为空，未修改 `src/`、`tests/`、`pyproject.toml` 下任何已跟踪文件；未引入 `onnxruntime-directml` / `onnxruntime-gpu`；未使用 `&&` / `||` 或 PowerShell 7+ 专属语法。
- [x] **无顺手重构**：仅新增 2 个脚本文件，无无关改动。
- [x] **跨平台隔离**：仅新增 Windows PowerShell 5.1 辅助脚本，未影响 macOS 代码与环境。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心 API 契约或新增第三方依赖。
- [x] **错误处理**：`setup_windows.ps1` 缺失 `uv` 时给出清晰安装提示并 `exit 1`，所有 `uv` 命令后均校验 `$LASTEXITCODE` 失败即停；`run_windows.ps1` 开启 `$ErrorActionPreference = "Stop"` 并透传 `$LASTEXITCODE`。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `scripts/run_windows.ps1:L6-L7` | 未像 `setup_windows.ps1:L13-L21` 那样预检查 `Get-Command uv`（`uv` 缺失时会抛出原生 `CommandNotFoundException`），且直接执行无条件 `exit $LASTEXITCODE`（若被点源调用 `. .\scripts\run_windows.ps1`，即使成功也会退出宿主会话；经 `-File` 或 `&` 调用正常）。*注：US-02 第 4 节仅要求在 `setup_windows.ps1` 中检查 `uv`，本项不构成 Spec 偏差，不阻塞放行。* | 可选优化：后续维护时可补充 `Get-Command uv` 友好提示，并将第 7 行改为 `if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }`。 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-02: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  1. 在普通 Windows PowerShell 5.1 终端（非仓库根目录）执行 `powershell -ExecutionPolicy Bypass -File d:\Code\photo_recycle\scripts\run_windows.ps1`，确认 PhotoRecycle GUI 正常启动且关闭后当前目录未改变。
  2. 如需本地 YOLO 检测模型，可按需运行 `powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1 -WithYolo -SkipTests`，确认模型下载路径与退出码为 `0`。
