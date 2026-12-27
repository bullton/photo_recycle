# PhotoRecycle Windows 适配开发详细规划（低级模型可执行版）

> **目标读者**：负责执行单个原子任务的 AI 编程模型（如 Gemini Helium 等轻量/低级模型）及项目负责人。  
> **设计原则**：每个任务 **粒度小（1–3 个文件、≤200 行核心改动）**、**上下文边界清晰**、**接口签名固定**、**自带防踩坑清单与精确验收命令**，可按顺序逐个派单、逐个验证、逐个提交。

---

## 一、给低级模型（如 Helium）的执行总则

> **⚠️ 每次派发任务给低级模型时，请确保模型严格遵守以下 8 条规则：**

1. **一次只做一个 Task**：严格按用户指定的 `Task ID`（如 `W0-1`）开发，**不要顺手修改其他任务或重构无关代码**。
2. **只读指定上下文**：先只阅读本任务卡片中「必读上下文文件」列出的文件，避免无关文件挤占上下文窗口。
3. **严守接口签名**：卡片中给出的函数名、参数名、返回类型、常量名必须一字不差实现，保证后续任务可无缝对接。
4. **绝不破坏 macOS 兼容**：所有 Windows 专用 API（`ctypes.windll`、`dwmapi`、`winreg`、COM）必须放在 `if sys.platform == "win32":` 保护下，且在 macOS/Linux 上可正常导入并运行测试。
5. **不碰禁止区域**：严禁修改卡片中「禁止触碰」列出的模块或 SQLite 表结构（除非该任务明确要求）。
6. **PowerShell 5.1 命令规范**：在 Windows 终端执行命令时使用 `;` 而不是 `&&`，所有 Python 命令统一使用 `uv run --python 3.12 ...`。
7. **先写/跑测试再汇报**：必须新增卡片要求的单元测试，并运行「验收命令」全部通过（Exit Code 0）后才算完成。
8. **完成汇报格式**：汇报仅需包含：① 修改/新增文件列表；② 验收命令及通过数量；③ 遇到的任何阻塞或偏差（如有）。

### 标准派单 Prompt 模板（可直接复制发给 Helium）

```text
请严格按照 `docs/WINDOWS_ADAPTATION_PLAN.md` 中的「一、执行总则」和任务 **<替换为 Task ID，如 W1-1>** 进行开发。
要求：
1. 先阅读该任务卡片中列出的「必读上下文文件」；
2. 严格按照任务卡片中的「详细实现规范」和接口签名编写代码，不要改动「禁止触碰」的内容；
3. 补齐任务卡片要求的全部单元测试；
4. 运行任务卡片中的「验收命令」，确认全部通过后向我汇报结果。
```

---

## 二、现状深度审计（代码逐行核查结论）

通过对全部源码与文档（`README.md`、`docs/PRODUCT_ROADMAP.md`、`src/`、`tests/`）的逐行审计，当前项目在 Windows 上的现状如下：

| 维度 | 已有基础 | Windows 实测/代码级缺口与隐患 | 对应里程碑 |
| :--- | :--- | :--- | :--- |
| **运行与测试基线** | `pyproject.toml` 隔离了 `pyobjc`；有 3 个 `test_windows_compat.py` 用例 | `formats.py:214` 的 `platform_override` 在 Windows 测 macOS 时必挂（`Path("/Volumes/...").resolve()` 变 `D:\Volumes\...`）；本机缺少 Python 3.12 环境一键脚本 | **M0** |
| **路径 / 文件系统 / SMB** | 有基础 UNC / `DRIVE_REMOTE` 判断、只读文件删前 `chmod`、POSIX 相对路径索引 | ① 缺 Windows 260 字符 `MAX_PATH` 长路径支持（`\\?\`）；② 缺 Windows 文件占用锁 `WinError 32/5` 退避重试；③ 未过滤 `$RECYCLE.BIN` / `System Volume Information` / `@eaDir`；④ 未区分可移动磁盘 `DRIVE_REMOVABLE`（SD 卡/U 盘不支持回收站）；⑤ `send2trash` 子线程 COM 安全与路径格式未加固；⑥ `config.py` 在只读 `Program Files` 下 `mkdir` 直接崩溃；⑦ Windows 盘符大小写 / 映射盘 `resolve()` 边界未统一 | **M1** |
| **Qt UI / 高 DPI / 视觉** | `main.py` 已设 `AppUserModelID`；深色 QSS 基本完整 | ① Windows 10/11 原生标题栏为刺眼纯白色（未启 DWM 暗色标题栏）；② 默认 `windowsvista` 风格下 `QComboBox` 下拉弹窗、`QToolTip`、`QHeaderView`、`QCheckBox` 深色对比度坏掉（需显式 `Fusion` 风格）；③ **严重 Bug**：`photo_delegate.py:93,101` 用 `setPointSize(11/10)`，Windows 96 DPI 下比 macOS 大 33%，徽章文字溢出裁切；④ `compare_dialog.py` / `main_window.py` 彩色 Emoji（`⚔️`/`📌`）在 Win Qt 下易错位或变方框；⑤ 缺少应用图标 `.ico`、右键「在资源管理器中显示」、拖放文件夹打开；⑥ `Cmd/Ctrl` 与「废纸篓/回收站」文案不统一 | **M2** |
| **ONNX / GPU 加速** | 已集成 `onnxruntime` 与 `YOLOv8n` 焦点识别 | ① `yolo_detector.py:237` 硬编码 `CPUExecutionProvider`，浪费 Windows NVIDIA/AMD/Intel GPU；② 中文安装路径下 `InferenceSession(str(path))` 有编码风险；③ HuggingFace 下载无超时、无镜像回退、无 GUI 进度 | **M3** |
| **Windows AI 能力补齐** | DB Schema 与 `evaluate_defects` 已预留全部人脸/闭眼/美学字段 | Windows 上 `is_vision_available()` 恒为 `False`，导致**人眼对焦、闭眼检测、人脸失焦检测**完全不可用，且「Apple AI 增强」复选框一直灰显 | **M4** |
| **打包与交付** | 仅支持 `uv run` 源码启动 | 缺少 `.ico` 图标、PyInstaller `--onedir` 规范、DLL 完整性校验脚本与 Windows 安装/排错文档 | **M5** |

---

## 三、里程碑与任务依赖总览

```text
M0 (环境与基线)
  W0-1 ──▶ W0-2
   │
   ▼
M1 (文件系统与稳定性 — P0 必做)
  W1-1 ──▶ W1-2
   │   ├──▶ W1-3
   │   └──▶ W1-4
   │
   ▼
M2 (Windows UI/UX 体验 — P0/P1 必做)
  W2-1 ──▶ W2-2 ──▶ W2-3 ──▶ W2-4
   │
   ▼
M3 (ONNX GPU 加速与下载 — P1 推荐)
  W3-1 ──▶ W3-2
   │
   ▼
M4 (跨平台人像/眼部 AI 补齐 — P1/P2)
  W4-1 ──▶ W4-2
   │
   ▼
M5 (打包发布与文档 — P2)
  W5-1 ──▶ W5-2
```

### 总进度追踪表

| Task ID | 里程碑 | 优先级 | 任务标题 | 依赖 | 状态 | Story ID / 验收说明 |
| :--- | :---: | :---: | :--- | :---: | :---: | :--- |
| `W0-1` | M0 | P0 | 修复跨平台卷检测 Bug 并打通 Windows 全量 pytest 基线 | 无 | `[x]` | `US-01`（`pytest -v`） |
| `W0-2` | M0 | P1 | 新增 Windows 开发环境初始化与启动脚本 | `W0-1` | `[x]` | `US-02`（`setup_windows.ps1`） |
| `W1-1` | M1 | P0 | 新增 Windows 路径规范化、长路径与安全文件操作工具 `win_fs.py` | `W0-1` | `[x]` | `US-03`（`pytest tests/test_win_fs.py -v`） |
| `W1-2` | M1 | P0 | 增强 Windows 卷检测（可移动盘/真实FS）与系统目录忽略规则 | `W1-1` | `[x]` | `US-04`（`pytest tests/test_windows_compat.py tests/test_formats_and_delete.py -v`） |
| `W1-3` | M1 | P0 | 接入长路径与 WinError 32/5 重试到删除/缓存/解码/便携索引 | `W1-1` | `[x]` | `US-05`（`pytest tests/test_formats_and_delete.py tests/test_portable_storage.py tests/test_windows_compat.py -v`） |
| `W1-4` | M1 | P0 | 修复 `config.py` 只读目录降级与数据库/便携索引路径大小写边界 | `W1-1` | `[x]` | `US-06`（`pytest tests/test_portable_storage.py tests/test_folder_browser.py tests/test_windows_compat.py -v`） |
| `W2-1` | M2 | P0 | 新增 Windows 原生适配层 `win_native.py`（深色标题栏/资源管理器定位/平台文案） | `W0-1` | `[x]` | `US-07`（`pytest tests/test_win_ui.py -v`） |
| `W2-2` | M2 | P0 | 切换 `Fusion` 深色风格、补全 Windows QSS 与按平台优化字体栈 | `W2-1` | `[x]` | `US-08`（`pytest tests/test_ui_model.py tests/test_win_ui.py -v`） |
| `W2-3` | M2 | P0 | 修复 Windows 96 DPI 卡片字体溢出、Emoji 兼容与平台快捷键/术语统一 | `W2-1` | `[x]` | `US-09`（`pytest tests/test_ui_model.py tests/test_compare_dialog.py tests/test_win_ui.py -v`） |
| `W2-4` | M2 | P1 | Windows 桌面集成（右键定位资源管理器/复制路径/拖放文件夹/清理前释放预览句柄） | `W2-1`, `W1-3` | `[x]` | `US-10`（`pytest tests/test_folder_browser.py tests/test_multiselect.py tests/test_win_ui.py -v`） |
| `W3-1` | M3 | P1 | ONNX Runtime Windows GPU（CUDA/DirectML）自动路由与中文路径安全加载 | `W1-1` | `[x]` | `US-11`（`pytest tests/test_focus_detector.py tests/test_ort_provider.py -v`） |
| `W3-2` | M3 | P1 | YOLO 模型下载加固（超时/镜像回退）与 UI 模型状态/一键下载入口 | `W3-1` | `[x]` | `US-12`（`pytest tests/test_focus_detector.py tests/test_ort_provider.py -v`） |
| `W4-1` | M4 | P1 | 抽象 `core/ai/base.py` 统一 `AIBackend` 接口并无损迁移 Apple Vision | `W3-1` | `[x]` | `US-13`（`pytest tests/test_vision_and_cv.py tests/test_focus_detector.py -v`） |
| `W4-2` | M4 | P1 | 实现 Windows 跨平台人脸/闭眼/人眼焦点后端 `onnx_face.py` 与 UI 切换 | `W4-1` | `[x]` | `US-14`（`pytest tests/test_onnx_face.py tests/test_vision_and_cv.py tests/test_focus_detector.py -v`） |
| `W5-1` | M5 | P2 | 应用图标资源、PyInstaller `--onedir` 打包规范与一键构建脚本 | `W2-2`, `W3-1` | `[x]` | `US-31`（PyInstaller 6.x `--onedir`，`_internal`/`_MEIPASS` 资源寻址，`-OrtBackend cpu\|dml`，零 `.onnx` 内置；`scripts/build_windows.ps1`） |
| `W5-2` | M5 | P2 | Windows 端到端回归测试补齐与 `README.md` Windows 完整文档 | 全部 | `[x]` | `US-32`（`README.md`、`setup_windows.ps1`、`WINDOWS_ADAPTATION_PLAN.md` 收尾 + `uv run --no-sync --python 3.12 pytest -v`） |

---

## 四、各任务详细开发规格（Atomized Specs）

---

### Milestone 0：Windows 运行环境与测试基线

#### Task `W0-1`：修复跨平台卷检测 Bug 并打通 Windows 全量 pytest 基线

- **优先级**：P0（所有后续任务的前置基线）
- **预估改动量**：~25 行
- **前置依赖**：无
- **必读上下文文件**：
  - `src/photo_recycle/core/formats.py`（重点看 L205–L276）
  - `tests/test_formats_and_delete.py`（重点看 L50–L65）
  - `tests/test_windows_compat.py`
- **修改文件清单**：
  - `src/photo_recycle/core/formats.py`
  - `tests/test_formats_and_delete.py`
- **详细实现规范**：
  1. 在 `src/photo_recycle/core/formats.py` 的 `detect_volume_info()`（L213–L256）中修复两处跨平台测试 Bug：
     - **Bug 1（L214）**：当前为
       ```python
       raw_str = str(path) if platform_override == "win32" else str(path.expanduser().resolve())
       ```
       改为：
       ```python
       raw_str = str(path) if platform_override is not None else str(path.expanduser().resolve())
       ```
       原因：当在 Windows 上通过 `platform_override="darwin"` 测试 POSIX 路径 `/Volumes/Photos/...` 时，若调用 `.resolve()`，Windows 会把它错误拼接为 `D:\Volumes\Photos\...`。
     - **Bug 2（L255）**：当前为
       ```python
       best_fs = "apfs" if sys.platform == "darwin" else "ext4"
       ```
       改为使用 `platform_name`：
       ```python
       best_fs = "apfs" if platform_name == "darwin" else "ext4"
       ```
     - **Bug 3（L258–L263）**：当在 Windows 上用 `platform_override="darwin"` 传入 `Path("/Volumes/Photos/2025/Japan")` 时，`str(path)` 在 Windows 上是 `"\Volumes\Photos\2025\Japan"`（反斜杠）！因此在非 `win32` 分支中，将 `resolved` 规范为 POSIX 斜杠：
       ```python
       resolved = raw_str.replace("\\", "/") if platform_override is not None else raw_str
       ```
  2. 在 `tests/test_formats_and_delete.py` 的 `test_smb_volume_detection()`（L50–L65）中，给两次 `detect_volume_info(...)` 调用都显式加上 `platform_override="darwin"`。
  3. 在 PowerShell 中先同步依赖环境（若 `.venv` 尚未创建，运行 `uv sync --python 3.12`），再运行全量 `pytest -v`。若全量测试中发现其他在 Windows 上失败的用例，记录失败信息；若为纯路径断言（例如 `/` vs `\`），一并按跨平台 `Path` 语义修复。
- **禁止触碰**：不要改动数据库 Schema、UI 逻辑或核心算法。
- **单元测试要求**：
  - 确认现有全部 13 个测试文件在 Windows 上 100% PASS。
- **验收命令（PowerShell）**：
  ```powershell
  uv sync --python 3.12
  uv run --python 3.12 pytest -v
  ```

---

#### Task `W0-2`：新增 Windows 开发环境初始化与启动脚本

- **优先级**：P1
- **预估改动量**：~80 行（2 个新脚本）
- **前置依赖**：`W0-1`
- **必读上下文文件**：
  - `README.md`
  - `pyproject.toml`
- **新增文件清单**：
  - `scripts/setup_windows.ps1`
  - `scripts/run_windows.ps1`
- **详细实现规范**：
  1. `scripts/setup_windows.ps1`：
     - 支持参数：`param([switch]$WithYolo, [switch]$SkipTests, [ValidateSet("cpu","dml","cuda")][string]$Gpu = "cpu")`
     - 检查 `uv` 是否在 PATH 中，不在则打印清晰安装命令并 `exit 1`。
     - 执行 `uv sync --python 3.12`（若 `$Gpu` 非 `cpu`，预留提示或传 `--extra` 参数，待 `W3-1` 添加 extra 后生效；当前阶段先仅在 `cpu` 正常执行，非 `cpu` 打印待 W3-1 启用或检查 `pyproject.toml`）。
     - 若传入 `-WithYolo`，执行 `uv run --python 3.12 python -m photo_recycle.core.yolo_detector`。
     - 若未传入 `-SkipTests`，执行 `uv run --python 3.12 pytest -q`。
     - 全程检查 `$LASTEXITCODE`，失败即中止并返回非零退出码。
  2. `scripts/run_windows.ps1`：
     - 设置 `$ErrorActionPreference = "Stop"`，切换到仓库根目录后执行 `uv run --python 3.12 photo-recycle @args`。
  3. 两个脚本文件均使用 **UTF-8 with BOM** 或纯 ASCII 提示+UTF-8 编码，避免 Windows PowerShell 5.1 解析中文字符乱码（建议优先使用清晰英文或 UTF-8 with BOM）。
- **禁止触碰**：不要修改 `src/` 下任何代码。
- **验收命令（PowerShell）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
  ```

---

### Milestone 1：Windows 文件系统、长路径、文件锁与卷检测加固

#### Task `W1-1`：新增跨平台路径与安全文件操作工具模块 `core/win_fs.py`

- **优先级**：P0
- **预估改动量**：~160 行代码 + ~120 行测试
- **前置依赖**：`W0-1`
- **必读上下文文件**：
  - `src/photo_recycle/core/deleter.py`（L235–L265）
  - `src/photo_recycle/storage/portable_index.py`（L26–L57）
- **新增文件清单**：
  - `src/photo_recycle/core/win_fs.py`
  - `tests/test_win_fs.py`
- **详细实现规范**：
  实现以下**精确签名**的工具函数（全部自带 `platform_override: str | None = None` 或纯跨平台逻辑，确保在任意 OS 都可单测）：
  ```python
  """Windows-safe path normalization, extended long paths, and retryable atomic file operations."""

  from __future__ import annotations

  import errno
  import os
  import shutil
  import stat
  import sys
  import time
  from pathlib import Path

  _RETRYABLE_WINERRORS: frozenset[int] = frozenset({
      5,   # ERROR_ACCESS_DENIED (AV/indexer temporary lock)
      32,  # ERROR_SHARING_VIOLATION (file in use)
      33,  # ERROR_LOCK_VIOLATION
  })


  def normalize_display_path(
      path: Path | str,
      *,
      platform_override: str | None = None,
  ) -> str:
      """
      Normalize path string for UI display and SQLite storage WITHOUT stripping mapped drive letters
      or adding \\?\ prefixes.
      - On Windows: converts `/` to `\`, strips `\\?\` or `\\?\UNC\` prefix if present,
        uppercases drive letter (`d:\foo` -> `D:\foo`), normalizes redundant separators while
        preserving UNC leading `\\server\share`.
      - On POSIX: uses `os.path.normpath(str(path))`.
      """


  def normalize_path_key(
      path: Path | str,
      *,
      platform_override: str | None = None,
  ) -> str:
      """
      Return canonical lookup key for dict/set comparisons.
      - On Windows: `normalize_display_path(...).lower()` (case-insensitive NTFS/SMB).
      - On POSIX: `normalize_display_path(...)`.
      """


  def to_fs_path(
      path: Path | str,
      *,
      platform_override: str | None = None,
      long_path_threshold: int = 240,
  ) -> str:
      """
      Convert path to an OS filesystem call path.
      - On Windows: if normalized path length >= long_path_threshold and not already prefixed with `\\?\`:
        - UNC `\\server\share\...` -> `\\?\UNC\server\share\...`
        - Drive `C:\...` -> `\\?\C:\...`
      - Relative paths or paths below threshold return normalized string unchanged.
      - On POSIX: return `str(path)` unchanged.
      """


  def to_shell_path(
      path: Path | str,
      *,
      platform_override: str | None = None,
  ) -> str:
      """
      Return path safe for Windows Shell APIs (send2trash / explorer.exe):
      always strips `\\?\` / `\\?\UNC\` and uses backslashes on Windows.
      """


  def is_retryable_fs_error(exc: OSError) -> bool:
      """Return True when exc is a transient Windows sharing/AV lock error (WinError 5/32/33)."""


  def atomic_replace_safe(
      src: Path | str,
      dst: Path | str,
      *,
      retries: int = 4,
      base_delay_sec: float = 0.06,
  ) -> None:
      """
      Move/replace `src` -> `dst` using `to_fs_path()` and exponential backoff retries on
      transient Windows sharing/access errors (WinError 5/32/33).
      Falls back to `shutil.move` on cross-device error (errno.EXDEV / winerror 17).
      """


  def unlink_safe(
      path: Path | str,
      *,
      retries: int = 4,
      base_delay_sec: float = 0.06,
  ) -> None:
      """
      Delete file using `to_fs_path()`:
      - Clears read-only bit (`stat.S_IWRITE | stat.S_IREAD`) on PermissionError.
      - Retries with backoff on transient Windows sharing/AV lock errors.
      """
  ```
- **边界条件 Checklist**：
  1. `normalize_display_path(r"\\?\UNC\nas\Photos\2025\a.jpg", platform_override="win32")` → `r"\\nas\Photos\2025\a.jpg"`
  2. `normalize_display_path(r"\\?\d:\Photos\a.jpg", platform_override="win32")` → `r"D:\Photos\a.jpg"`
  3. `normalize_display_path(r"d:/Photos//Sub/", platform_override="win32")` → `r"D:\Photos\Sub"`
  4. `normalize_display_path(r"d:\", platform_override="win32")` → `r"D:\"`（不能把根目录的反斜杠裁成 `"D:"`！）
  5. `to_fs_path` 对超过 240 字符的 `D:\...` 返回 `\\?\D:\...`，对超过 240 字符的 `\\NAS\Share\...` 返回 `\\?\UNC\NAS\Share\...`。
  6. `to_shell_path` 必须把 `\\?\UNC\NAS\Share\a.jpg` 还原为 `\\NAS\Share\a.jpg`。
  7. `atomic_replace_safe` 与 `unlink_safe` 对 `FileNotFoundError` 必须**立刻抛出不重试**。
- **禁止触碰**：本任务只新增 `win_fs.py` 和 `tests/test_win_fs.py`，不要修改其他现有文件（接入在 W1-3 / W1-4 完成）。
- **单元测试要求（`tests/test_win_fs.py`）**：
  - `test_normalize_display_path_drive_root_unc_and_extended_prefix`
  - `test_normalize_path_key_case_insensitivity`
  - `test_to_fs_path_long_local_and_unc_paths`
  - `test_to_shell_path_strips_extended_prefixes`
  - `test_unlink_safe_readonly_and_transient_retry`（使用 `monkeypatch` 模拟前 2 次抛出带 `winerror=32` 的 `PermissionError`，第 3 次成功）
  - `test_atomic_replace_safe_retries_and_succeeds`（模拟前 2 次 `winerror=5`，第 3 次成功）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_win_fs.py -v
  ```

---

#### Task `W1-2`：增强 Windows 卷检测（可移动盘 / 真实文件系统）与系统目录忽略规则

- **优先级**：P0
- **预估改动量**：~70 行代码 + ~60 行测试
- **前置依赖**：`W1-1`
- **必读上下文文件**：
  - `src/photo_recycle/core/formats.py`（全文，276 行）
  - `src/photo_recycle/core/win_fs.py`
  - `tests/test_windows_compat.py`
- **修改文件清单**：
  - `src/photo_recycle/core/formats.py`
  - `tests/test_windows_compat.py`
- **详细实现规范**：
  1. 扩充 `formats.py` L26 的忽略集合与 `is_ignored_entry(name: str)`：
     - 新增 Windows & NAS 隐藏/系统目录与文件集合（全部小写比对）：
       ```python
       _IGNORED_FILENAMES: frozenset[str] = frozenset({
           ".ds_store",
           "thumbs.db",
           "desktop.ini",
           "$recycle.bin",
           "system volume information",
           "$winreagent",
           "$sysreset",
           "config.msi",
           "recovery",
           "recycler",
           "@eadir",
           "#recycle",
           "#snapshot",
       })
       ```
     - 将 `QUARANTINE_DIR_NAME` 与 `PORTABLE_DATA_DIR_NAME` 的判断改为大小写不敏感：`low = name.lower(); if low == QUARANTINE_DIR_NAME.lower() or low == PORTABLE_DATA_DIR_NAME.lower(): return True`。
  2. 在 `formats.py` 中新增 Win32 真实文件系统名称探测函数：
     ```python
     def _default_win_fs_name(drive_root: str) -> str:
         """Query Win32 GetVolumeInformationW to return lowercase fs name ('ntfs', 'exfat', 'fat32', etc.)."""
     ```
     - 使用 `ctypes.windll.kernel32.GetVolumeInformationW`，缓冲区 `ctypes.create_unicode_buffer(64)`，失败时安全回退 `"ntfs"`。
  3. 增强 `detect_volume_info()` 的 `platform_name == "win32"` 分支：
     - 新增可选测试注入参数：`win_fs_name_fn: Callable[[str], str] | None = None`（保持向后兼容，默认值 `None`）。
     - 处理扩展长路径：先用 `normalize_display_path(raw_str, platform_override="win32")` 去掉 `\\?\` 再判断 UNC / 盘符。
     - 根据 `drive_type = dt_fn(drive_root)` 分类：
       - `drive_type == 4` (`DRIVE_REMOTE`)：`is_net = True`, `supports_trash = False`, `fs_type = "smb"`, `recommended_workers = 3`。
       - `drive_type == 2` (`DRIVE_REMOVABLE`，SD 卡/U 盘)：`is_net = False`, `supports_trash = False`（Windows 可移动存储不支持回收站，避免误删！）, `fs_type = (win_fs_name_fn or _default_win_fs_name)(drive_root) or "exfat"`, `recommended_workers = min(4, cpu_workers)`。
       - `drive_type == 5` (`DRIVE_CDROM`)：`is_net = False`, `supports_trash = False`, `fs_type = "cdfs"`, `recommended_workers = 2`。
       - 其他（`DRIVE_FIXED == 3` 等本地硬盘）：`is_net = False`, `supports_trash = True`, `fs_type = (win_fs_name_fn or _default_win_fs_name)(drive_root) or "ntfs"`, `recommended_workers = cpu_workers`。
  4. 保留 `discover_directory_assets()` 使用 `to_fs_path(dir_path)` 调用 `os.scandir`，但 `asset.path` 和 `asset.dir_path` 均通过 `normalize_display_path()` 存为干净的显示路径（不泄漏 `\\?\` 到 SQLite 或 UI）。
- **禁止触碰**：不要改动 `VolumeInfo` dataclass 字段定义，不要破坏 POSIX `mount` 解析逻辑。
- **单元测试要求（追加到 `tests/test_windows_compat.py`）**：
  - `test_windows_removable_drive_disables_trash_and_detects_exfat`（`drive_type=2`, `win_fs_name_fn=lambda _: "exfat"` → `is_network=False`, `supports_trash=False`, `fs_type="exfat"`）
  - `test_windows_system_and_nas_dirs_are_ignored`（验证 `$RECYCLE.BIN`, `System Volume Information`, `@eaDir`, `#recycle`, `_photorecycle_trash` 大小写均被忽略）
  - `test_windows_volume_detection_handles_extended_unc_prefix`（`\\?\UNC\NAS\Photos` 正确识别为 `is_network=True`, `mount_point=r"\\NAS\Photos"`）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_windows_compat.py tests/test_formats_and_delete.py -v
  ```

---

#### Task `W1-3`：接入 `win_fs.py` 到删除引擎、缩略图缓存、便携索引与解码器

- **优先级**：P0
- **预估改动量**：~90 行代码 + ~70 行测试
- **前置依赖**：`W1-1`
- **必读上下文文件**：
  - `src/photo_recycle/core/win_fs.py`
  - `src/photo_recycle/core/deleter.py`（重点看 L222–L266, L347–L450, L483–L500, L549–L607）
  - `src/photo_recycle/core/decoder.py`（重点看 L75–L125, L177–L205, L346–L411）
  - `src/photo_recycle/storage/thumb_cache.py`
  - `src/photo_recycle/storage/portable_index.py`（重点看 L164–L206）
- **修改文件清单**：
  - `src/photo_recycle/core/deleter.py`
  - `src/photo_recycle/core/decoder.py`
  - `src/photo_recycle/storage/thumb_cache.py`
  - `src/photo_recycle/storage/portable_index.py`
  - `tests/test_windows_compat.py`
- **详细实现规范**：
  1. **`src/photo_recycle/core/deleter.py`**：
     - 保留函数名 `_unlink_safe(path: Path)`（`tests/test_windows_compat.py` 已导入），内部直接委托给 `win_fs.unlink_safe(path)`。
     - `_move_same_volume_first()`：创建目录使用 `os.makedirs(to_fs_path(dest.parent), exist_ok=True)`，移动文件委托给 `win_fs.atomic_replace_safe(src, dest)`。
     - 新增 `_send2trash_safe(paths: str | list[str]) -> None` 辅助函数：
       - 将路径统一经 `to_shell_path()` 标准化（禁止传入 `\\?\` 给 Windows Shell！）。
       - 在 `sys.platform == "win32"` 时，调用前尝试 `ctypes.windll.ole32.CoInitializeEx(None, 0x2)`（`COINIT_APARTMENTTHREADED`，仅当返回值 `>= 0` 即 `S_OK`/`S_FALSE` 时在 `finally` 中配对 `CoUninitialize()`；若已以其他模式初始化返回 `RPC_E_CHANGED_MODE` 则不调用 `CoUninitialize`），防止在 `QThread` 子线程中调用 `IFileOperation` 失败。
     - 将 `execute_delete_plan()` 中的 `send2trash(str(src))` 和 `send2trash(paths)` 替换为 `_send2trash_safe(...)`。
     - `empty_quarantine()` 中的 `os.walk` 与 `os.rmdir` 传入 `to_fs_path(...)`。
     - `build_delete_plan()` 中的 `os.scandir` 传入 `to_fs_path(dir_str)`，并用 `normalize_path_key` 做 `seen_paths` 去重，防止 Windows 大小写差异导致重复计入。
  2. **`src/photo_recycle/core/decoder.py`**：
     - `open(to_fs_path(path), "rb")` 用于 `extract_star_rating`、`extract_exif_metadata`、`_decode_raw`。
     - `_decode_raw()`（L346–L361）：在 Windows 上若 `not path_str.isascii() or len(path_str) >= 240`，直接走 `with open(to_fs_path(path), "rb") as fp: with rawpy.imread(fp) as raw:`，彻底同时解决中文路径与 >260 长路径读取 RAW 的问题！
     - `Image.open(to_fs_path(path))` 用于 `decode_for_analysis` 与 `decode_full_resolution`。
  3. **`src/photo_recycle/storage/thumb_cache.py`**：
     - L65 `os.replace(tmp_name, dest)` 替换为 `atomic_replace_safe(tmp_name, dest)`；异常清理 `os.unlink(tmp_name)` 替换为 `unlink_safe(tmp_name)`（忽略 `FileNotFoundError`）。
  4. **`src/photo_recycle/storage/portable_index.py`**：
     - L173 `os.replace(tmp_name, str(dest))` 替换为 `atomic_replace_safe(tmp_name, dest)`；读/写目录使用 `to_fs_path`。
- **禁止触碰**：不要改动 `DeletePlan` / `DeleteResult` / `ExifInfo` 数据结构，不要改动 `execute_delete_plan` 的信号回调参数顺序。
- **单元测试要求（追加到 `tests/test_windows_compat.py`）**：
  - `test_send2trash_safe_strips_extended_prefix_before_calling_send2trash`（monkeypatch `send2trash` 验证收到的是反斜杠且无 `\\?\` 的路径）
  - `test_decode_raw_long_or_unicode_path_uses_file_object_on_windows`（monkeypatch `rawpy.imread` 与 `sys.platform="win32"` 验证传入的是文件对象而非字符串）
  - `test_thumb_cache_save_uses_atomic_replace_safe`
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_formats_and_delete.py tests/test_portable_storage.py tests/test_windows_compat.py -v
  ```

---

#### Task `W1-4`：修复 `config.py` 只读安装目录降级与数据库/便携索引路径大小写边界

- **优先级**：P0
- **预估改动量**：~80 行代码 + ~70 行测试
- **前置依赖**：`W1-1`
- **必读上下文文件**：
  - `src/photo_recycle/config.py`（全文，166 行）
  - `src/photo_recycle/storage/portable_index.py`（L21–L58）
  - `src/photo_recycle/storage/database.py`（L32–L70, L301–L320）
  - `src/photo_recycle/core/win_fs.py`
- **修改文件清单**：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/storage/portable_index.py`
  - `src/photo_recycle/storage/database.py`
  - `tests/test_windows_compat.py`
- **详细实现规范**：
  1. **`src/photo_recycle/config.py`**：
     - 新增辅助函数 `_is_dir_writable(dir_path: Path) -> bool`：尝试 `dir_path.mkdir(parents=True, exist_ok=True)` 并在其中创建并删除一个临时探测文件（如 `.write_test_<pid>`），捕获 `OSError` 返回 `False`。
     - 修改 `get_cache_dir()`：
       1. 若环境变量 `PHOTO_RECYCLE_CACHE_DIR` 非空，按原逻辑返回（保持现有测试与用户覆盖优先级）。
       2. 优先尝试 `app_data = get_app_dir() / "data"`；调用 `_is_dir_writable(app_data)`。
       3. 若不可写（例如 Windows 打包安装到 `C:\Program Files\PhotoRecycle\` 且无管理员权限），自动降级到 `_legacy_user_cache_dir() / "data"`（Windows 上为 `%LOCALAPPDATA%\PhotoRecycle\data`）并创建目录返回。
       4. 只有当成功使用 `app_data` 时才执行 `_migrate_legacy_cache_once(app_data)`。
  2. **`src/photo_recycle/storage/portable_index.py`**：
     - 升级 `_to_rel_posix(path_str: str, resolved_root_str: str) -> str | None`：
       - 在 Windows 上，使用 `normalize_display_path` 规范化两边路径，并用 `normalize_path_key` 做前缀比较，但保留原始文件名大小写切片：
         ```python
         norm_p = normalize_display_path(path_str)
         norm_root = normalize_display_path(resolved_root_str)
         key_p = normalize_path_key(norm_p)
         key_root = normalize_path_key(norm_root)
         if key_p == key_root:
             return ""
         prefix_key = key_root.rstrip(os.sep) + os.sep
         if key_p.startswith(prefix_key):
             rel = norm_p[len(prefix_key):]
             return rel.replace("\\", "/").replace(os.sep, "/")
         ```
       - 确保在 Windows 下 `d:\Photos\Sub\IMG_01.CR3` 相对 `D:\Photos` 也能准确产出 `"Sub/IMG_01.CR3"`，绝不返回 `None` 或混入 `\`！
  3. **`src/photo_recycle/storage/database.py`**：
     - 在 `_dir_scope_clause()`（L46）与 `get_or_create_root()`（L303）中：使用 `normalize_display_path(Path(p).expanduser().resolve())` 统一驱动器盘符为大写，确保 `d:\Photos` 和 `D:\Photos` 不会在 `scan_roots` 里生成两条重复记录，且 `_dir_scope_clause` 对驱动器根目录 `D:\` 的 `base` 计算为 `D:\`（不产生 `D:\\` 双反斜杠）。
     - 检查 `_dir_scope_clause()` L63：
       ```python
       base = norm if norm.endswith(os.sep) else (norm + os.sep)
       ```
       验证当 `norm == "D:\\"` 时 `base == "D:\\"`，`escaped == "D:\\\\%"`，与 `D:\Sub` 精确匹配！
- **禁止触碰**：不要改动 SQLite 表结构，不要破坏 `tests/test_portable_storage.py` 中 `test_default_cache_dir_lives_inside_app_directory` 的断言。
- **单元测试要求（追加到 `tests/test_windows_compat.py`）**：
  - `test_config_cache_dir_falls_back_when_app_dir_readonly`（monkeypatch `_is_dir_writable` 对 `app_dir/data` 返回 `False`，验证降级到 `_legacy_user_cache_dir() / "data"`）
  - `test_portable_index_rel_posix_handles_windows_drive_case_mismatch`（验证 `d:\Photos\Sub\a.jpg` 相对 `D:\Photos` 输出 `"Sub/a.jpg"`）
  - `test_database_dir_scope_clause_windows_drive_root`（验证 `D:\` 作为 `dir_path` 生成正确 `LIKE` 前缀且无双反斜杠）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_portable_storage.py tests/test_folder_browser.py tests/test_windows_compat.py -v
  ```

---

### Milestone 2：Windows UI 视觉、高 DPI、字体、暗色标题栏与交互适配

#### Task `W2-1`：新增 Windows 原生适配层 `ui/win_native.py`

- **优先级**：P0
- **预估改动量**：~110 行代码 + ~60 行测试
- **前置依赖**：`W0-1`
- **必读上下文文件**：
  - `src/photo_recycle/main.py`（全文，31 行）
- **新增文件清单**：
  - `src/photo_recycle/ui/win_native.py`
  - `tests/test_win_ui.py`
- **详细实现规范**：
  创建 `src/photo_recycle/ui/win_native.py`，提供统一的平台原生能力封装（非 Windows 上自动安全降级/无操作）：
  ```python
  """Windows native DWM dark title bar, Explorer reveal, and platform UI text helpers."""

  from __future__ import annotations

  import subprocess
  import sys
  from pathlib import Path
  from typing import TYPE_CHECKING

  from photo_recycle.core.win_fs import to_shell_path

  if TYPE_CHECKING:
      from PySide6.QtWidgets import QWidget


  def is_macos() -> bool:
      return sys.platform == "darwin"


  def is_windows() -> bool:
      return sys.platform == "win32"


  def primary_modifier_name(*, platform_override: str | None = None) -> str:
      """Return 'Cmd' on macOS and 'Ctrl' on Windows/Linux."""
      plat = platform_override or sys.platform
      return "Cmd" if plat == "darwin" else "Ctrl"


  def system_trash_name(*, platform_override: str | None = None) -> str:
      """Return '废纸篓' on macOS and '回收站' on Windows/Linux."""
      plat = platform_override or sys.platform
      return "废纸篓" if plat == "darwin" else "回收站"


  def file_manager_name(*, platform_override: str | None = None) -> str:
      """Return '访达' on macOS, '资源管理器' on Windows, '文件管理器' on Linux."""
      plat = platform_override or sys.platform
      if plat == "darwin":
          return "访达"
      if plat == "win32":
          return "资源管理器"
      return "文件管理器"


  def apply_dark_title_bar(widget: QWidget) -> bool:
      """
      Enable Windows 10 (1809+) / Windows 11 DWM Immersive Dark Mode on a top-level QWidget.
      Safe no-op returning False on non-Windows or if DWM call fails.
      """
      if sys.platform != "win32":
          return False
      try:
          import ctypes

          hwnd = int(widget.winId())
          if hwnd == 0:
              return False
          dwmapi = ctypes.windll.dwmapi
          value = ctypes.c_int(1)
          # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 20H1+), fallback 19 (Win10 1903/1909)
          for attr in (20, 19):
              hr = dwmapi.DwmSetWindowAttribute(
                  ctypes.c_void_p(hwnd),
                  ctypes.c_int(attr),
                  ctypes.byref(value),
                  ctypes.sizeof(value),
              )
              if hr == 0:
                  return True
      except Exception:
          return False
      return False


  def reveal_in_file_manager(path: Path | str) -> bool:
      """
      Open OS file manager and highlight `path` (or open folder if `path` is a directory).
      - Windows: `explorer /select,<path>` for files, `explorer <path>` for directories.
      - macOS: `open -R <path>` for files, `open <path>` for directories.
      - Linux: `xdg-open <parent_or_dir>`.
      Returns True if launch command succeeded without OSError.
      """
  ```
  - **注意 Windows `explorer /select,` 坑**：
    - 当文件存在时，必须使用 `subprocess.Popen(["explorer", f"/select,{shell_path}"])`（注意 `/select,` 与路径之间**不能有空格**，且 `shell_path` 必须经过 `to_shell_path()` 去除 `\\?\` 并使用反斜杠！）。
    - 当 `path` 是目录时，使用 `subprocess.Popen(["explorer", shell_path])`。
    - 若目标不存在，则打开其存在的最近父目录。
- **禁止触碰**：本任务不修改其他 UI 文件（接入在 W2-2 ~ W2-4 完成）。
- **单元测试要求（`tests/test_win_ui.py`）**：
  - `test_platform_text_helpers_win_and_mac`
  - `test_apply_dark_title_bar_safe_on_qwidget`（用 `qtbot` 创建一个 `QWidget`，调用 `apply_dark_title_bar(w)` 不抛异常）
  - `test_reveal_in_file_manager_builds_windows_explorer_select_args`（monkeypatch `subprocess.Popen` 和 `sys.platform="win32"`，断言调用参数为 `["explorer", r"/select,D:\Photos\IMG_0001.CR3"]`）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_win_ui.py -v
  ```

---

#### Task `W2-2`：切换 Qt `Fusion` 深色风格、补全 Windows QSS 与按平台优化字体栈

- **优先级**：P0（彻底解决 Windows 默认 `windowsvista` 风格下控件白底/对比度崩坏问题）
- **预估改动量**：~130 行代码 + ~30 行测试
- **前置依赖**：`W2-1`
- **必读上下文文件**：
  - `src/photo_recycle/main.py`（全文，31 行）
  - `src/photo_recycle/ui/theme.py`（全文，228 行）
  - `src/photo_recycle/ui/main_window.py`（L138–L145）
  - `src/photo_recycle/ui/delete_dialog.py`（L212–L216, L605–L615）
  - `src/photo_recycle/ui/compare_dialog.py`（L252–L257）
  - `src/photo_recycle/ui/burst_compare.py`（L110–L115）
- **修改文件清单**：
  - `src/photo_recycle/ui/theme.py`
  - `src/photo_recycle/main.py`
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/ui/delete_dialog.py`
  - `src/photo_recycle/ui/compare_dialog.py`
  - `src/photo_recycle/ui/burst_compare.py`
  - `tests/test_win_ui.py`
- **详细实现规范**：
  1. **`src/photo_recycle/ui/theme.py`**：
     - 新增 `get_ui_font_family(platform_override: str | None = None) -> str`：
       - `win32`: `'"Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", sans-serif'`
       - `darwin`: `'"PingFang SC", "Helvetica Neue", sans-serif'`
       - 其他: `'"Noto Sans CJK SC", "DejaVu Sans", sans-serif'`
       - 彻底移除 `-apple-system, BlinkMacSystemFont`（Qt 不认识 CSS 浏览器关键字，Windows 上会产生字体解析开销与控制台警告）。
     - 新增 `build_dark_stylesheet(platform_override: str | None = None) -> str` 并保持模块级常量 `DARK_STYLESHEET = build_dark_stylesheet()` 向后兼容。
     - 在 QSS 中补齐 Windows `Fusion` 模式下关键控件样式：
       - `QToolTip`: 深灰背景 `#2B2B30`、边框 `1px solid #4A4A52`、浅色文字 `#ECECF0`、内边距 `4px 8px`。
       - `QComboBox QAbstractItemView`: 背景 `#252526`、文字 `#E8E8E8`、选中项背景 `#0E639C`、边框 `1px solid #45454A`。
       - `QHeaderView::section`: 背景 `#252526`、文字 `#D0D0D8`、边框 `1px solid #35353A`、内边距 `4px 6px`。
       - `QTableWidget`: 网格线 `#2E2E34`、交替行/选中色协调。
       - `QCheckBox::indicator` / `QRadioButton::indicator`: 明确深色边框 `#60606A`、勾选高亮 `#1177BB`，确保 Windows 深色下清晰可辨。
       - `QScrollBar:horizontal`: 与 `vertical` 一致的 10px 暗色细滚动条。
     - 新增 `build_dark_palette() -> QPalette`：配置 `Window (#1E1E1E)`、`WindowText (#E0E0E0)`、`Base (#1B1B1D)`、`AlternateBase (#252526)`、`Text (#E0E0E0)`、`Button (#323236)`、`ButtonText (#E8E8E8)`、`Highlight (#0E639C)`、`HighlightedText (#FFFFFF)`。
  2. **`src/photo_recycle/main.py`**：
     - 仅在非 macOS（`if sys.platform != "darwin":`）或 Windows（`if sys.platform == "win32":`）下启用精细缩放策略与 `Fusion` 深色调色板，**绝不改变 macOS 原生外观**（详见 `.scrum/platform-boundary.md`）：
       ```python
       if sys.platform == "win32":
           QApplication.setHighDpiScaleFactorRoundingPolicy(
               Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
           )
       ```
     - 创建 `QApplication` 后：
       - `if sys.platform != "darwin":` → `app.setStyle("Fusion")` 且 `app.setPalette(build_dark_palette())`
       - `app.setStyleSheet(DARK_STYLESHEET)`
       - 若存在 `get_app_dir() / "assets" / "icon.ico"`（或 `.png`），调用 `app.setWindowIcon(QIcon(str(icon_path)))`。
  3. **暗色标题栏挂接**：
     - 在 `MainWindow`、`DeleteConfirmDialog`、`QuarantineManagerDialog`、`PhotoCompareDialog`、`BurstCompareDialog` 的 `showEvent` 中（或 `__init__` 末尾且确保只调用一次）调用 `apply_dark_title_bar(self)`，让主窗口和所有子弹窗在 Windows 10/11 上均为原生暗色标题栏。
- **禁止触碰**：不要改动现有 widget 的 `objectName`（如 `PrimaryBtn`、`DangerBtn`、`KeepBtn`、`PhotoGridView`、`FolderTreeWidget`），不要改动布局逻辑。
- **单元测试要求（追加到 `tests/test_win_ui.py`）**：
  - `test_dark_stylesheet_uses_windows_fonts_and_no_apple_system`
  - `test_dark_palette_and_fusion_style_applied`
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_ui_model.py tests/test_win_ui.py -v
  ```

---

#### Task `W2-3`：修复 Windows 96 DPI 卡片字体溢出、Emoji 兼容与平台文案统一

- **优先级**：P0（修复 Windows 卡片文字撑破徽章的严重视觉 Bug）
- **预估改动量**：~70 行代码 + ~40 行测试
- **前置依赖**：`W2-1`
- **必读上下文文件**：
  - `src/photo_recycle/ui/photo_delegate.py`（全文，204 行）
  - `src/photo_recycle/ui/compare_dialog.py`（L507–L580, L720–L739）
  - `src/photo_recycle/ui/main_window.py`（L210–L220, L810–L829）
  - `src/photo_recycle/ui/folder_tree.py`（L155–L180）
  - `src/photo_recycle/core/deleter.py`（L188–L193）
  - `src/photo_recycle/ui/delete_dialog.py`（L270–L280, L420–L435）
  - `src/photo_recycle/ui/win_native.py`
- **修改文件清单**：
  - `src/photo_recycle/ui/photo_delegate.py`
  - `src/photo_recycle/ui/compare_dialog.py`
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/ui/folder_tree.py`
  - `src/photo_recycle/core/deleter.py`
  - `src/photo_recycle/ui/delete_dialog.py`
  - `tests/test_win_ui.py`
- **详细实现规范**：
  1. **修复 `photo_delegate.py` 96 DPI 字体溢出**：
     - 将 L93 `f_bold.setPointSize(11)` 改为 `f_bold.setPixelSize(11)`。
     - 将 L101 `f_small.setPointSize(10)` 改为 `f_small.setPixelSize(10)`。
     - 将文件名行使用的 `option.font` 拷贝一份 `f_name = QFont(option.font); f_name.setPixelSize(12)`，避免 Windows 默认点字号在 20px 高度内垂直裁切中文下边缘。
     - 同样对「加载中…」占位文字使用 `f_name`。
     - 校验 `CARD_HEIGHT = 256`、`thumb_box` 高度 `168`、`name_rect` 高度 `20`、`tag` 高度 `20`，在 `pixelSize` 10/11/12 下均留足上下余量。
  2. **清理 Windows Qt 易错位的彩色 Emoji**：
     - `compare_dialog.py` 中：
       - 将 `"📌 固定基线"` 改为 `"[基线]"`（或 Windows 上用 `"[基线]"`，macOS 保留或统一简洁专业摄影术语 `"[基线]"`、`"[PK]"`）；推荐全平台统一为专业简洁符号（无多字节变体选择符 Emoji）：
         - `lbl_left_header`: `"★ 基线  {base.filename}..."`（实心星 `★` 在 `Microsoft YaHei UI` 与 `PingFang SC` 中均为等宽原生字形，绝不缺字！）
         - `lbl_right_header`: `"▸ 对比 [{cand_pos}/{cand_total}]  {cand.filename}..."`
         - `_refresh_filmstrip`: `"★ 基线"` / `"▸ 对比"`
         - `_on_film_context_menu`: `"固定为对比基线"` / `"放到右侧对比"`
     - `main_window.py` L819：将 `"⚔️ PK 对比选中的 ..."` 改为 `"PK 对比选中的 ..."`。
     - **先检查 `tests/test_compare_dialog.py`**，确认没有测试硬编码断言 `"📌"` 或 `"⚔️"`（若有则同步更新断言）。
  3. **统一平台修饰键与回收站/废纸篓术语**：
     - `folder_tree.py` L159, L176：使用 `primary_modifier_name()` 动态显示 `"Ctrl"`（Windows）或 `"Cmd"`（macOS）。
     - `deleter.py` L191：使用 `system_trash_name()` 动态显示 `"回收站"`（Windows）或 `"废纸篓"`（macOS）。
     - `delete_dialog.py` L274, L424, L429：使用 `system_trash_name()` 统一文案。
- **禁止触碰**：不要改动 `PhotoCardDelegate.sizeHint` 返回的卡片尺寸常量（`CARD_WIDTH`, `CARD_HEIGHT`），不要改动对比逻辑。
- **单元测试要求（追加到 `tests/test_win_ui.py`）**：
  - `test_photo_delegate_uses_pixel_size_fonts_and_paints_cleanly`（构造真实 `QPixmap(CARD_WIDTH, CARD_HEIGHT)` + `QPainter` 渲染一张含缺陷标签、星级、选中态的卡片，验证不抛异常）
  - `test_folder_tree_and_delete_dialog_use_windows_terminology`（验证在 Windows 平台下 `folder_panel.lbl_hint` 含 `Ctrl` 且不含 `Cmd`，`delete_dialog.radio_trash` 含 `回收站`）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_ui_model.py tests/test_compare_dialog.py tests/test_win_ui.py -v
  ```

---

#### Task `W2-4`：Windows 桌面原生集成（资源管理器定位 / 复制路径 / 拖放打开 / 清理前释放句柄）

- **优先级**：P1
- **预估改动量**：~100 行代码 + ~60 行测试
- **前置依赖**：`W2-1`, `W1-3`
- **必读上下文文件**：
  - `src/photo_recycle/ui/main_window.py`（L140–L240, L810–L835, L1012–L1080）
  - `src/photo_recycle/ui/folder_tree.py`（L440–L460）
  - `src/photo_recycle/ui/inspector_panel.py`（L414–L425, L614–L670）
  - `src/photo_recycle/ui/win_native.py`
- **修改文件清单**：
  - `src/photo_recycle/ui/main_window.py`
  - `src/photo_recycle/ui/folder_tree.py`
  - `src/photo_recycle/ui/inspector_panel.py`
  - `tests/test_win_ui.py`
- **详细实现规范**：
  1. **照片网格右键菜单增强（`main_window.py` `_on_grid_context_menu`）**：
     - 当选中单张照片（或针对当前焦点照片）时，在菜单底部增加分隔线与两项：
       - `f"在{file_manager_name()}中显示"` → 调用 `reveal_in_file_manager(Path(rec.path))`
       - `"复制文件路径"` → 将 `rec.path` 写入 `QApplication.clipboard().setText(rec.path)`
  2. **文件夹树右键菜单增强（`folder_tree.py` `_on_context_menu`）**：
     - 当选中 1 个文件夹时，增加分隔线与两项：
       - `f"在{file_manager_name()}中打开"` → 调用 `reveal_in_file_manager(paths[0])`
       - `"复制文件夹路径"` → 写入剪贴板
  3. **主窗口支持拖放文件夹直接打开（`main_window.py`）**：
     - `__init__` 中调用 `self.setAcceptDrops(True)`。
     - 实现 `dragEnterEvent(self, event)`：若 `event.mimeData().hasUrls()` 且至少有 1 个本地目录 URL（`u.isLocalFile() and Path(u.toLocalFile()).is_dir()`），调用 `event.acceptProposedAction()`。
     - 实现 `dropEvent(self, event)`：提取第一个本地目录路径，调用 `self.open_root_folder(Path(local_dir))`。
  4. **清理前主动取消正在解码的预览任务，防止 Windows 文件句柄锁（`WinError 32`）**：
     - 在 `InspectorPanel` 新增公开方法 `cancel_pending_loads(self) -> None`：停止 `_full_res_timer`、递增 `_req_id`（使进行中的 `_FullResTask` 立即判为 stale 退出）、调用 `self._pool.clear()` 并 `self._pool.waitForDone(500)`。
     - 在 `MainWindow._on_open_cleanup_dialog()` 与 `_on_open_cleanup_non_kept_dialog()` 打开 `DeleteConfirmDialog` 之前，先调用 `self.inspector.cancel_pending_loads()`。
- **禁止触碰**：不要改动现有扫描队列逻辑或多选快捷键（`X`/`P`/`U`/`Space`/`C`/`Ctrl+Backspace`）。
- **单元测试要求（追加到 `tests/test_win_ui.py`）**：
  - `test_main_window_accepts_folder_drop`（构造含本地目录的 `QMimeData`，验证 `dropEvent` 触发 `open_root_folder`）
  - `test_inspector_cancel_pending_loads_clears_inflight`
  - `test_folder_tree_and_grid_copy_path_to_clipboard`
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_folder_browser.py tests/test_multiselect.py tests/test_win_ui.py -v
  ```

---

### Milestone 3：Windows ONNX GPU 加速（DirectML / CUDA）与模型下载体验

#### Task `W3-1`：ONNX Runtime Windows GPU 自动路由与中文路径安全加载

- **优先级**：P1
- **预估改动量**：~120 行代码 + ~70 行测试
- **前置依赖**：`W1-1`
- **必读上下文文件**：
  - `src/photo_recycle/core/yolo_detector.py`（L202–L295）
  - `pyproject.toml`
  - `docs/PRODUCT_ROADMAP.md`（L47–L54）
- **新增/修改文件清单**：
  - **新增** `src/photo_recycle/core/ai/__init__.py`
  - **新增** `src/photo_recycle/core/ai/ort_provider.py`
  - **修改** `src/photo_recycle/core/yolo_detector.py`
  - **修改** `pyproject.toml`
  - **新增** `tests/test_ort_provider.py`
- **详细实现规范**：
  1. **`src/photo_recycle/core/ai/ort_provider.py`**：
     ```python
     """Cross-platform ONNX Runtime provider selection (CUDA -> DirectML -> CoreML -> CPU)."""

     from __future__ import annotations

     import os
     import sys
     from pathlib import Path
     from typing import Sequence

     from photo_recycle.core.win_fs import to_fs_path

     PREFERRED_ORDER: tuple[str, ...] = (
         "CUDAExecutionProvider",
         "DmlExecutionProvider",
         "CoreMLExecutionProvider",
         "CPUExecutionProvider",
     )


     def select_ort_providers(
         available: Sequence[str] | None = None,
         *,
         force_cpu: bool = False,
     ) -> list[str]:
         """
         Return ordered ONNX Runtime providers supported on this machine.
         Honors env `PHOTO_RECYCLE_ORT_PROVIDER` (e.g. 'cpu', 'dml', 'cuda').
         Always includes 'CPUExecutionProvider' as final fallback.
         """


     def describe_active_provider(providers: Sequence[str]) -> str:
         """Return concise UI badge like 'CUDA GPU', 'DirectML GPU', 'CoreML', or 'CPU'."""


     def create_ort_session(
         model_path: Path,
         *,
         intra_threads: int = 2,
         inter_threads: int = 1,
         force_cpu: bool = False,
     ):
         """
         Create onnxruntime.InferenceSession safely:
         1. On Windows with non-ASCII or long path, read model bytes in Python via `to_fs_path`
            and pass `bytes` to `ort.InferenceSession(model_bytes, ...)` to bypass C++ path encoding bugs.
         2. Try preferred GPU providers first; if session init raises, automatically retry with
            `["CPUExecutionProvider"]`.
         Returns `(session, active_provider_name)`.
         """
     ```
  2. **`src/photo_recycle/core/yolo_detector.py`**：
     - 将 `_ensure_loaded()` 中硬编码的 `ort.InferenceSession(..., providers=["CPUExecutionProvider"])` 替换为调用 `create_ort_session(model_path, intra_threads=2, inter_threads=1)`。
     - 新增只读属性 `active_provider(self) -> str`（返回当前 session 实际使用的 provider 名称）。
     - **注意 DirectML 并发保护**：若 `active_provider == "DmlExecutionProvider"`，在 `detect()` 调用 `self._session.run(...)` 外层用 `self._infer_lock` 加锁（DirectML 在多线程同时 `run()` 同一 Session 时偶发驱动竞争）。
  3. **`pyproject.toml`**：
     - 新增可选依赖组（不影响默认 `uv sync`）：
       ```toml
       [project.optional-dependencies]
       win-dml = [
           "onnxruntime-directml>=1.19.0; sys_platform == 'win32'",
       ]
       win-cuda = [
           "onnxruntime-gpu>=1.19.0; sys_platform == 'win32'",
       ]
       ```
       *(注意：文档中需提醒用户 `onnxruntime`、`onnxruntime-directml`、`onnxruntime-gpu` 三者互斥，不能同时装进同一 venv，需按需安装。)*
- **禁止触碰**：不要改动 `_letterbox`、`_decode_yolo_output`、`select_primary_detection` 的检测数学逻辑。
- **单元测试要求（`tests/test_ort_provider.py`）**：
  - `test_select_ort_providers_priority_and_env_override`（测试 CUDA > DML > CPU 优先级，以及 `PHOTO_RECYCLE_ORT_PROVIDER=cpu` 强制回退）
  - `test_describe_active_provider_labels`
  - `test_create_ort_session_falls_back_to_cpu_when_gpu_fails`（mock `ort.InferenceSession` 首次 GPU 抛异常，二次 CPU 成功）
  - `test_create_ort_session_loads_bytes_for_windows_unicode_path`（mock 验证中文路径传给 `InferenceSession` 的是 `bytes`）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py -v
  ```

---

#### Task `W3-2`：YOLO 模型下载加固（超时 / 镜像回退）与 UI 模型状态/下载入口

- **优先级**：P1
- **预估改动量**：~120 行代码 + ~50 行测试
- **前置依赖**：`W3-1`, `W1-1`
- **必读上下文文件**：
  - `src/photo_recycle/config.py`（L59–L61, L132–L138）
  - `src/photo_recycle/core/yolo_detector.py`（L189–L200）
  - `src/photo_recycle/ui/filter_bar.py`（L271–L315）
- **修改文件清单**：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/core/yolo_detector.py`
  - `src/photo_recycle/ui/filter_bar.py`
  - `src/photo_recycle/ui/main_window.py`
  - `tests/test_ort_provider.py`
- **详细实现规范**：
  1. **`src/photo_recycle/config.py`**：
     - 新增镜像备用地址常量：
       ```python
       YOLO_MODEL_MIRROR_URL: str = "https://hf-mirror.com/Kalray/yolov8/resolve/main/yolov8n.onnx"
       ```
     - 新增 `get_yolo_model_urls() -> list[str]`：若设置了环境变量 `PHOTO_RECYCLE_HF_ENDPOINT`（如 `https://hf-mirror.com`），优先拼该端点，否则依次返回 `[YOLO_MODEL_URL, YOLO_MODEL_MIRROR_URL]`。
  2. **`src/photo_recycle/core/yolo_detector.py`**：
     - 升级 `download_yolo_model()` 签名（保持旧调用 `download_yolo_model()` / `download_yolo_model(dest_path, url)` 完全兼容）：
       ```python
       def download_yolo_model(
           dest_path: Path | None = None,
           url: str | None = None,
           *,
           timeout: float = 20.0,
           progress_cb: Callable[[int, int], None] | None = None,
           cancel_event: threading.Event | None = None,
       ) -> Path:
       ```
       - 使用 `urllib.request.urlopen(req, timeout=timeout)` 分块读取（64KB chunk），实时回调 `progress_cb(downloaded_bytes, total_bytes)`，支持取消。
       - 当 `url is None` 时依次尝试 `get_yolo_model_urls()`，第一个失败自动尝试镜像源。
       - 校验文件大小 `>= 1_000_000` 字节后用 `atomic_replace_safe(tmp, target)` 原子落盘，并重置 `YoloObjectDetector._load_attempted = False` 以便立即生效无需重启软件！
  3. **UI 入口（`filter_bar.py` 设置抽屉 `cfg_row`）**：
     - 在「设置与阈值」抽屉的 `cfg_row` 增加轻量状态按钮 `self.btn_yolo_model`：
       - 模型已存在时显示：`f"YOLO 模型: 已就绪 ({provider_badge})"`（禁用或点击查看路径）；
       - 模型缺失时显示：`"下载物体识别模型 (~12MB)"`，点击发出信号 `download_model_requested`，由 `MainWindow` 在后台线程下载并更新状态栏/按钮进度，完成后自动刷新按钮状态。
- **禁止触碰**：不要在启动时自动联网下载（必须尊重离线环境，仅在用户点击或执行 CLI 时下载）。
- **单元测试要求（追加到 `tests/test_ort_provider.py`）**：
  - `test_get_yolo_model_urls_honors_hf_endpoint_env`
  - `test_download_yolo_model_falls_back_to_mirror_and_reports_progress`（mock `urlopen` 主源超时、镜像成功，断言 `progress_cb` 被调用且文件落盘成功）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_focus_detector.py tests/test_ort_provider.py -v
  ```

---

### Milestone 4：Windows 跨平台人像/闭眼/人眼焦点 AI 补齐（Phase 3 第一阶段）

> 本里程碑严格对齐 `docs/PRODUCT_ROADMAP.md` 第 2 节架构，将 Windows 上缺失的 **人眼焦点（Tier 1 Eye-AF）、闭眼检测（`EYES_CLOSED`）、人脸失焦检测（`FACE_BLURRY`）** 通过轻量纯 ONNX 引擎补齐，零 PyTorch 重依赖！

#### Task `W4-1`：抽象 `core/ai/base.py` 统一 `AIBackend` 接口并无损迁移 Apple Vision

- **优先级**：P1
- **预估改动量**：~130 行代码 + ~60 行测试
- **前置依赖**：`W3-1`
- **必读上下文文件**：
  - `docs/PRODUCT_ROADMAP.md`（L30–L54）
  - `src/photo_recycle/core/vision_ai.py`（L1–L50, L425–L450）
  - `src/photo_recycle/core/scanner.py`（L22, L119–L157, L331, L371–L431）
  - `src/photo_recycle/core/focus_detector.py`（L11, L149–L156）
- **新增/修改文件清单**：
  - **新增** `src/photo_recycle/core/ai/base.py`
  - **新增** `src/photo_recycle/core/ai/apple_vision.py`
  - **修改** `src/photo_recycle/core/ai/__init__.py`
  - **修改** `src/photo_recycle/core/scanner.py`
  - **修改** `src/photo_recycle/core/focus_detector.py`
  - **修改** `tests/test_vision_and_cv.py`（确保现有 mock 测试全部兼容通过）
- **详细实现规范**：
  1. **`src/photo_recycle/core/ai/base.py`**：
     ```python
     """Unified cross-platform AI backend protocol and backend router."""

     from __future__ import annotations

     from typing import Protocol, runtime_checkable

     import numpy as np

     from photo_recycle.models.types import VisionMetrics


     @runtime_checkable
     class AIBackend(Protocol):
         @property
         def name(self) -> str: ...

         @property
         def display_name(self) -> str: ...

         def is_available(self) -> bool: ...

         def analyze(
             self,
             rgb: np.ndarray,
             *,
             iso_value: int | None = None,
             high_iso_threshold: int = 3200,
         ) -> VisionMetrics | None: ...

         def detect_focus_candidates(self, rgb: np.ndarray) -> VisionMetrics | None: ...
     ```
  2. **`src/photo_recycle/core/ai/apple_vision.py`**：
     - 实现 `AppleVisionBackend`，内部直接委托给现有 `photo_recycle.core.vision_ai` 中的 `is_vision_available`、`analyze_with_apple_vision`、`detect_vision_focus_candidates`（**不删除、不移动 `vision_ai.py`**，保证所有历史 import 与测试 100% 兼容！）。
  3. **`src/photo_recycle/core/ai/__init__.py`**：
     - 导出 `get_active_ai_backend() -> AIBackend | None`、`is_ai_backend_available() -> bool`、`analyze_with_ai(...) -> VisionMetrics | None`、`detect_ai_focus_candidates(...) -> VisionMetrics | None`、`get_ai_backend_label() -> str`。
     - 路由顺序：macOS 优先 `AppleVisionBackend`；其他平台（或 Apple Vision 不可用时）路由到跨平台注册的后端列表（W4-2 将注册 `OnnxFaceBackend`）。
  4. **`scanner.py` & `focus_detector.py` 兼容策略（极其重要！）**：
     - `tests/test_vision_and_cv.py` L219–L232 直接 monkeypatch 了 `scanner_mod.is_vision_available` 和 `scanner_mod.analyze_with_apple_vision`！
     - 因此 `scanner.py` 中：优先检查 `is_vision_available()`（若为 True 则走 `analyze_with_apple_vision`），否则检查 `is_ai_backend_available()` 并调用 `analyze_with_ai(...)`。这样既完全不破坏现有 macOS 测试，又自然接通 Windows 跨平台 AI 后端！
- **禁止触碰**：不要删除或重命名 `src/photo_recycle/core/vision_ai.py` 中的任何函数。
- **单元测试要求（追加到 `tests/test_vision_and_cv.py`）**：
  - `test_ai_backend_protocol_and_router_fallback`（注册一个假 `AIBackend`，验证非 macOS 环境下 `scanner` 通过 `analyze_with_ai` 正确填充人脸/闭眼指标并落库）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_vision_and_cv.py tests/test_focus_detector.py -v
  ```

---

#### Task `W4-2`：实现 Windows 跨平台人脸/闭眼/人眼焦点后端 `core/ai/onnx_face.py` 与 UI 切换

- **优先级**：P1
- **预估改动量**：~200 行代码 + ~100 行测试
- **前置依赖**：`W4-1`, `W3-1`, `W3-2`
- **必读上下文文件**：
  - `src/photo_recycle/core/ai/base.py`
  - `src/photo_recycle/core/ai/ort_provider.py`
  - `src/photo_recycle/core/vision_ai.py`（重点看 `_eye_aspect_ratio` L40–L70 和 `_pick_best_eye_focus` L140–L206）
  - `src/photo_recycle/core/quality.py`（重点看 `compute_roi_sharpness` L118–L148）
  - `src/photo_recycle/ui/filter_bar.py`（L289–L301）
- **新增/修改文件清单**：
  - **新增** `src/photo_recycle/core/ai/onnx_face.py`
  - **修改** `src/photo_recycle/config.py`（新增 YuNet 模型文件名与 URL 常量）
  - **修改** `src/photo_recycle/core/ai/__init__.py`（注册 `OnnxFaceBackend`）
  - **修改** `src/photo_recycle/ui/filter_bar.py`（将灰显的「Apple AI 增强」改为跨平台「本地 AI 增强」，显示实际可用后端）
  - **新增** `tests/test_onnx_face.py`
- **详细实现规范**：
  1. **轻量模型选型（纯 OpenCV + ONNX，无需 PyTorch / MediaPipe 编译坑）**：
     - **人脸检测（内置于 `opencv-python-headless>=4.10` 的 `cv2.FaceDetectorYN`）**：
       - 模型：`face_detection_yunet_2023mar.onnx`（仅 ~230 KB！来自 OpenCV Zoo 官方仓库，附镜像备用 URL）。
       - **重要优势**：YuNet 单次前向不仅输出人脸框 `(x, y, w, h)` 与置信度 `score`，**还直接输出 5 点关键点（右眼中心、左眼中心、鼻尖、右嘴角、左嘴角）**！
       - 这意味着仅靠这一个 **230 KB** 的模型，就能立即在 Windows 上实现：
         1. **`eye_focus`（Tier 1 人眼焦点）**：直接将 YuNet 的左右眼坐标转为归一化 `[0, 1]`，复用 `vision_ai._pick_best_eye_focus(gray, face_entries)` 选出最清晰眼睛，自动锁定 100% 细节框！
         2. **`face_count` & `face_quality`**：人脸数量 + 检测置信度（映射为 `face_quality`）。
         3. **`face_sharpness`（人脸局部失焦检测 `FACE_BLURRY`）**：直接复用 `quality.compute_roi_sharpness(gray, face_boxes, iso_value=iso_value, high_iso_threshold=high_iso_threshold)`！
     - **闭眼检测（可选二级轻量 ONNX / 眼部局部开源判定）**：
       - 在 `onnx_face.py` 中预留干净的 `_estimate_eye_openness(gray, eye_pt, face_w)` 接口：
         - 若检测到可选眼部关键点 ONNX 模型（如 `face_landmarks_68.onnx` 或 `eye_state.onnx` 存在于 `get_models_dir()`），使用 ONNX 推理并复用 `_eye_aspect_ratio()` 输出 `min_eye_openness`；
         - 若仅安装了 YuNet 230KB 模型，则 `min_eye_openness = None`（绝不误报闭眼，同时完整提供人眼焦点 + 人脸失焦检测！）。
     - **Windows 中文路径加载 YuNet**：
       - `cv2.FaceDetectorYN.create(model_path, ...)` 底层 C++ 可能受 Windows 中文路径影响；
       - 优先尝试内存加载：`buf = np.frombuffer(model_path.read_bytes(), dtype=np.uint8); cv2.FaceDetectorYN.create("onnx", buf, np.array([], dtype=np.uint8), (320, 320))`；若当前 OpenCV 版本签名不兼容，自动回退直接传 `str(model_path)`（或 ASCII 缓存路径），并用单元测试覆盖加载逻辑。
  2. **UI 改造（`filter_bar.py`）**：
     - 保留属性名 `self.chk_apple_vision`（避免破坏既有外部测试引用），但文案改为动态：
       - macOS 且 Apple Vision 可用：`"本地 AI 增强 (Apple Vision)"`
       - Windows 且 `OnnxFaceBackend` 可用：`"本地 AI 增强 (ONNX 人像)"`
       - 无可用模型时：`"本地 AI 增强 (未下载模型)"`，ToolTip 提示点击下载模型即可启用。
     - `is_available = is_vision_available() or is_ai_backend_available()`。
  3. **CLI 快捷下载**：支持 `uv run --python 3.12 python -m photo_recycle.core.ai.onnx_face` 下载 YuNet (~230 KB)，并与 `W3-2` 的下载按钮联动（一次点击可同时检查下载 YOLO + YuNet）。
- **禁止触碰**：不要引入 `torch` / `tensorflow` / `mediapipe` 作为必需依赖（保持安装包轻量！）。
- **单元测试要求（`tests/test_onnx_face.py`）**：
  - `test_yunet_raw_faces_to_vision_metrics_and_eye_focus`（构造 YuNet 标准 `(N, 15)` numpy 输出数组，验证 `face_count`、`face_quality`、`face_sharpness`、`eye_focus.label == "人眼"`、坐标归一化全部准确）
  - `test_onnx_face_graceful_degradation_when_model_missing`（模型文件不存在时 `is_available() is False`、`analyze()` 返回 `None`，绝不抛异常）
  - `test_detect_smart_focus_uses_onnx_face_eye_af_on_windows`（mock `OnnxFaceBackend` 返回 `eye_focus`，验证 `detect_smart_focus` 命中 Tier 1 `"人眼"`）
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest tests/test_onnx_face.py tests/test_vision_and_cv.py tests/test_focus_detector.py -v
  ```

> **关于 Phase 3 扩展（MobileCLIP / `pyiqa`）的说明**：  
> `docs/PRODUCT_ROADMAP.md` 中的 `openclip_backend.py`（自然语言自定义废片提示词 + 美学分 + 语义向量）与 `iqa_funnel.py`（`pyiqa` 二级精筛）依赖较重的 `torch` / `open-clip-torch` / `pyiqa` 生态，**不建议混入首期 Windows 基础适配**，可在 M0–M5 稳定交付后再作为独立二期需求由高阶模型设计并拆分开发。

---

### Milestone 5：Windows 打包发布与文档收尾

#### Task `W5-1`：应用图标、PyInstaller `--onedir` 打包规范与构建脚本

- **优先级**：P2
- **预估改动量**：~140 行配置与脚本
- **前置依赖**：`W2-2`, `W3-1`
- **必读上下文文件**：
  - `pyproject.toml`
  - `src/photo_recycle/main.py`
  - `src/photo_recycle/config.py`
- **新增文件清单**：
  - `scripts/generate_icon.py`（用 Pillow 程序化生成多分辨率 `assets/icon.ico`：`16/32/48/64/128/256`，暗灰圆角底 + 摄影对焦框 + 绿色勾选风格，无外部素材版权问题）
  - `assets/icon.ico`（由上述脚本生成）
  - `packaging/windows/photo_recycle.spec`
  - `scripts/build_windows.ps1`
- **详细实现规范**：
  1. **`packaging/windows/photo_recycle.spec`**：
     - 采用 `--onedir`（`COLLECT` 模式，**不要用 `--onefile`**，原因：`--onefile` 每次启动解压 150MB+ Qt/OpenCV/ONNX 到 Temp，启动慢 5–10 秒且极易被 Windows Defender 误报，也不利于便携 `data/` 目录）。
     - `console=False`（隐藏黑色命令行窗口）。
     - `icon='assets/icon.ico'`。
     - 使用 `PyInstaller.utils.hooks.collect_dynamic_libs` / `collect_data_files` 显式收集：
       - `rawpy`（LibRaw DLL）
       - `pillow_heif`（libheif DLL）
       - `onnxruntime`（CAPI DLL 及 provider DLL）
       - `cv2`
       - `assets/icon.ico` 到输出根目录 `assets/`。
     - `excludes` 排除无用大包：`tkinter`, `matplotlib`, `scipy`, `PySide6.QtWebEngineCore`, `PySide6.QtWebEngineWidgets`, `PySide6.Qt3DCore`, `PySide6.QtMultimedia`（可缩减包体积 100MB+）。
  2. **`scripts/build_windows.ps1`**：
     - 安装/检查 dev 工具 `pyinstaller`（`uv run --python 3.12 --with pyinstaller pyinstaller ...`，不污染主依赖）。
     - 若 `assets/icon.ico` 不存在先运行 `scripts/generate_icon.py`。
     - 执行 `pyinstaller --noconfirm --clean packaging/windows/photo_recycle.spec`。
     - 输出完成后自动做**打包产物自检**：检查 `dist/PhotoRecycle/PhotoRecycle.exe` 存在，并在输出目录创建空 `data/` 目录说明便携存储生效。
     - 打包生成 `dist/PhotoRecycle-win64-portable.zip`（使用 `Compress-Archive`）。
- **禁止触碰**：不要把 `pyinstaller` 写进 `pyproject.toml` 的 `[project.dependencies]`（只可用 `--with pyinstaller` 或放 `dev` 组）。
- **验收命令（PowerShell）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
  Test-Path dist\PhotoRecycle\PhotoRecycle.exe
  ```

---

#### Task `W5-2`：Windows 端到端回归测试补齐与 `README.md` 完善

- **优先级**：P2
- **预估改动量**：~80 行文档 + 回归验证
- **前置依赖**：M0–M5 前序任务全部完成
- **必读上下文文件**：
  - `README.md`
  - `docs/WINDOWS_ADAPTATION_PLAN.md`
- **修改文件清单**：
  - `README.md`
  - `docs/WINDOWS_ADAPTATION_PLAN.md`（更新进度追踪表）
- **详细实现规范**：
  1. 在 `README.md` 中完善 Windows 章节：
     - 快速安装与运行（含 `scripts/setup_windows.ps1` 与 `scripts/run_windows.ps1`）；
     - Windows GPU 加速说明（`onnxruntime-directml` 通用 AMD/Intel/NVIDIA vs `onnxruntime-gpu` CUDA）；
     - 便携模式（`data/`）与安装在 `Program Files` 只读目录时的自动回退路径说明；
     - SMB/NAS 建议（UNC `\\NAS\Photos` 与映射网络盘 `Z:\` 均支持、SD 卡/U 盘自动禁用回收站以防误删）；
     - Windows 打包构建命令（`scripts/build_windows.ps1`）。
  2. 运行全量单元测试，确保 0 失败、0 跳过异常。
  3. 附 **人工冒烟验证清单（供项目负责人在真机桌面点击核验）**：
     - [ ] 125% / 150% Windows 缩放下：主窗口标题栏为深色、下拉框/ToolTip 深色清晰、照片卡片质量分/标签文字无截断。
     - [ ] 打开含中文目录名 + 路径 > 250 字符的 RAW（`.CR3/.ARW/.NEF/.DNG`）目录，扫描、预览、100% 细节框正常加载。
     - [ ] 打开 SMB UNC 路径（`\\server\share`）和映射盘（`Z:\`），扫描栏显示 `[SMB限流]`，清理窗口自动禁用「系统回收站」并默认勾选「同卷隔离区」。
     - [ ] 打开 macOS 扫描生成的含 `_PhotoRecycle_Data/index.json.gz` 目录，Windows 秒开免重扫、状态星标与保留/待删标记完整继承。
     - [ ] 右键照片 →「在资源管理器中显示」精准选中文件；拖放文件夹到窗口直接切换目录。
     - [ ] 预览某张照片时立即按 `X` 并执行移入隔离区/回收站/永久删除，无 `WinError 32` 文件占用报错。
     - [ ] 打包产物 `dist/PhotoRecycle/PhotoRecycle.exe` 双击启动无黑框，无 Python 环境的干净 Windows 机器可正常运行。
- **验收命令（PowerShell）**：
  ```powershell
  uv run --python 3.12 pytest -v
  ```
