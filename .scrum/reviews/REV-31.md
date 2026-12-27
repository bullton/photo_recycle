# REV-31：US-31 独立质量审查报告

- **Review ID**：`REV-31`
- **关联 Story**：`US-31`（Spec：[US-31.md](../specs/US-31.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 及新增文件实际涉及清单（仅代码/配置/脚本/测试，忽略 Coordinator 维护的 `.scrum/sprint-board.md` 与 `.scrum/specs/US-31.md`）：
  - `src/photo_recycle/config.py`（修改）
  - `src/photo_recycle/main.py`（修改）
  - `src/photo_recycle/core/aircraft_focus.py`（修改）
  - `packaging/windows/photo_recycle.spec`（新增）
  - `scripts/build_windows.ps1`（新增）
  - `tests/test_packaging_win.py`（新增）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `config.get_resource_dir()` 与 `resolve_bundled_resource()` 在源码模式返回项目根目录资源；模拟 frozen 模式优先命中 `_MEIPASS` 并在缺失时回退 `get_app_dir()` | diff 审阅 + 单测执行 | `PASS` | `src/photo_recycle/config.py:L273-L299` 实现与 Spec 3.1 契约完全一致，`get_app_dir()` / `get_cache_dir()` / `get_models_dir()` 保持未变；`test_get_resource_dir_and_resolve_bundled_resource_source_and_frozen` PASSED |
| AC-2 | `aircraft_focus.load_aircraft_prompt_embeddings()` 在模拟 frozen 环境下回退解析 `_MEIPASS` 内 `.npz` 并加载合法 `(1, 6, 512)` 向量；`main(["--version"])` 在 `sys.stdout = None` 时返回 `0` 且不抛异常 | diff 审阅 + 单测执行 | `PASS` | `src/photo_recycle/core/aircraft_focus.py:L49-L51,L943-L962` 保留 `_DEFAULT_PROMPT_EMBEDDINGS_PATH` 并新增 `get_default_prompt_embeddings_path()`；`src/photo_recycle/main.py:L19-L48` 使用 `resolve_bundled_resource("assets", icon_name)` 且 `--version`/`-V` 完整防空；对应单测均 PASSED |
| AC-3 | `packaging/windows/photo_recycle.spec` 静态校验通过：包含 `--onedir`（`COLLECT`）、`console=False`、`icon.ico`、`icon.png`、`aircraft_prompts_clip_vitb32.npz`、`rawpy`/`pillow_heif`/`onnxruntime`/`cv2` 依赖收集、Qt/macOS `excludes`，且不包含 `.onnx` 文件、无 `--onefile`、无 `contents_directory='.'` | 全文审阅 + 单测执行 + 实机构建 | `PASS` | `packaging/windows/photo_recycle.spec:L1-L132` 全部命中要求，且在 `datas` 与 `Analysis.datas` (`TOC`) 两处均通过 `_is_onnx_entry` 过滤 `.onnx`；`test_windows_pyinstaller_spec_declares_required_assets_and_excludes` PASSED |
| AC-4 | `tests/test_packaging_win.py` 包含并全部通过全部 5 个指定跨平台单测用例 | 全文审阅 + 单测执行 | `PASS` | 5 个用例名称完全匹配 Spec AC-4，且 PowerShell 解析器断言置于 `if sys.platform == "win32" and shutil.which("powershell"):` 守卫内，macOS/Windows 均安全通过 |
| AC-5 | Windows 本机实际执行单元测试与 `scripts/build_windows.ps1` 构建命令全部成功（退出码 0），产出 `.exe` 与便携 `.zip`，无 `.onnx` 混入，`uv.lock` 无修改 | 实测执行 + 产物/Git 独立核验 | `PASS` | 见第 2 节：单测 `20 passed`（exit 0）；构建脚本 exit 0，自检与 `--version` 冒烟全部通过，`PhotoRecycle.exe` = `5.7 MB`、`PhotoRecycle-v0.3.1-win64-portable.zip` = `138.89 MB`、`*.onnx` = `0`、`git diff uv.lock` 为空 |

---

## 2. 自动化测试与构建执行记录

### 2.1 单元测试与核心回归

```powershell
uv run --no-sync --python 3.12 pytest tests/test_packaging_win.py tests/test_aircraft_focus.py tests/test_version.py -v
```

- **退出码**：`0`
- **测试统计**：`20 passed, 0 failed, 0 skipped`（耗时 `4.26s`，Python `3.12.13` / PySide6 `6.12.1`）
  - `tests/test_packaging_win.py`：5 passed
  - `tests/test_aircraft_focus.py`：14 passed
  - `tests/test_version.py`：1 passed

### 2.2 Windows CPU 便携包实机构建 + 产物自检 + `--version` 冒烟

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

- **退出码**：`0`（总耗时 `1m23s`，PyInstaller `6.22.3`）
- **关键自检与冒烟输出**：
  - `[OK] onnxruntime: D:\Code\photo_recycle\dist\PhotoRecycle\_internal\onnxruntime\capi\onnxruntime.dll`
  - `[OK] rawpy/libraw: D:\Code\photo_recycle\dist\PhotoRecycle\_internal\raw_r.dll`
  - `[OK] pillow_heif/heif: D:\Code\photo_recycle\dist\PhotoRecycle\_internal\libheif-4b43c3b67a78628d49f433321cfa382f.dll`
  - `[OK] cv2: D:\Code\photo_recycle\dist\PhotoRecycle\_internal\cv2\cv2.pyd`
  - `[OK] Zero .onnx files bundled.`
  - `[OK] Portable data directory ready: D:\Code\photo_recycle\dist\PhotoRecycle\data`
  - `[OK] Smoke test passed: PhotoRecycle 0.3.1`
- **QA 独立产物核验**：
  - `dist\PhotoRecycle\PhotoRecycle.exe`：`5,972,355 bytes`（`5.7 MB`）
  - `dist\PhotoRecycle-v0.3.1-win64-portable.zip`：`145,637,263 bytes`（`138.89 MB`）
  - `dist\PhotoRecycle\` 目录总计：`290` 个文件（`380.62 MB`）
  - `dist\PhotoRecycle\` 下 `*.onnx` 文件数：`0`
  - 内置资源核验：`_internal\assets\icon.ico` = `True`，`_internal\assets\icon.png` = `True`，`_internal\photo_recycle\core\ai\aircraft_prompts_clip_vitb32.npz` = `True`，`dist\PhotoRecycle\data` 目录 = `True`
  - 构建后 `git diff uv.lock` 与 `git diff pyproject.toml` 均为空，`dist/` 与 `build/` 已被 `.gitignore` 忽略且未进入 Git 追踪

---

## 3. 规范与越界检查（对照 `.scrum/rules.md` 与 `.scrum/platform-boundary.md`）

- [x] **文件边界**：实际代码/配置/脚本/测试改动严格限定在 `US-31` 计划改动文件清单的 6 个文件内（无无关文件改动；`pyproject.toml`、`uv.lock`、`assets/icon.ico`、`assets/icon.png`、`README.md`、`scripts/setup_windows.ps1` 均 100% 未触碰）。
- [x] **禁止触碰**：严格遵守所有 Out of Scope 约束（未使用 `--onefile`、未硬编码 `contents_directory='.'`、未打包任何 `.onnx` 权重、未修改 `pyproject.toml`/`uv.lock`、未覆盖图标、未提前改动 `README.md`）。
- [x] **无顺手重构**：所有修改均精准聚焦 US-31 契约，无未经授权的重命名、格式化或逻辑重写。
- [x] **跨平台隔离**：
  - `config.py` / `main.py` / `aircraft_focus.py` 新增逻辑均为纯标准库跨平台代码，`main.py` 原有 `sys.platform == "win32"` 与 `sys.platform != "darwin"` 守卫完好无损；
  - Windows 专属打包配置与脚本物理隔离在 `packaging/windows/photo_recycle.spec` 与 `scripts/build_windows.ps1`（Layer 3）；
  - `tests/test_packaging_win.py` 在 macOS 与 Windows 上均安全可执行。
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心 API 契约或 `pyproject.toml` 依赖；CPU 构建走 `uv run --frozen --python 3.12 --with pyinstaller`，DML 构建使用 `build\venv-dml` 隔离虚拟环境，不污染 `.venv` 与 `uv.lock`。
- [x] **错误处理与 PowerShell 5.1 规范**：
  - `main.py` `--version` 对 `sys.stdout is None` 及 `(OSError, ValueError)` 做好防护；
  - `scripts/build_windows.ps1` 开启 `$ErrorActionPreference = "Stop"`、无 `&&`/`||`、每条外部命令均检查 `$LASTEXITCODE`、临时文件在 `finally` 块清理并恢复工作目录（`Pop-Location`）。

---

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `scripts/build_windows.ps1:L131` | 原生二进制自检中 `rawpy/libraw` 的匹配正则为较宽泛的 `"raw"`（本次构建实测正确命中 `raw_r.dll`，但理论上可能被含 `raw` 子串的无关 DLL 误匹配，如 `*draw*.dll`） | 非阻塞项；可在后续维护中收紧为 `"rawpy|libraw|^raw(_r)?\\.dll$"` 以提升自检精确度 |

*(无 `Blocker` 与 `Major` 缺陷。)*

---

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-31: Review → PO Acceptance`（全部 AC 实测通过、零 Blocker/Major 缺陷、零越界修改）
- **给 PO 的人工验证建议（若 PASS）**：
  - 将 `dist\PhotoRecycle-v0.3.1-win64-portable.zip` 解压到独立目录（或无 Python 环境的干净 Windows 10/11 机器），双击 `PhotoRecycle.exe` 确认任务栏/窗口图标正常显示、主界面打开无黑框控制台，并导入测试照片验证基础预览与本地 `data/` 目录自动落盘。
