# REV-03：US-03 独立质量审查报告

- **Review ID**：`REV-03`
- **关联 Story**：`US-03`（Spec：[US-03.md](../specs/US-03.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `US-03` 新增文件清单（`git status` 确认无 `src/`、`tests/`、`pyproject.toml` 既有跟踪文件改动；`scripts/setup_windows.ps1` 与 `scripts/run_windows.ps1` 属并发 `US-02`，`.scrum/sprint-board.md` 仅反映看板状态流转至 `Review`）：
  - `src/photo_recycle/core/win_fs.py`（新增）
  - `tests/test_win_fs.py`（新增）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `src/photo_recycle/core/win_fs.py` 包含全部 7 个指定函数及 `_RETRYABLE_WINERRORS`，签名与契约完全一致 | 源码审阅 + `inspect.signature` 实测 | `PASS` | `_RETRYABLE_WINERRORS`（`win_fs.py:L14-L18`）；`normalize_display_path`（`L26`）、`normalize_path_key`（`L55`）、`to_fs_path`（`L71`）、`to_shell_path`（`L102`）、`is_retryable_fs_error`（`L114`）、`atomic_replace_safe`（`L119`）、`unlink_safe`（`L149`）签名、默认值与注解逐字一致（`from __future__ import annotations`） |
| AC-2 | `normalize_display_path`、`normalize_path_key`、`to_fs_path`、`to_shell_path` 满足第 5 节全部边界条件 1–6（并核验 7–8 与 macOS/错误处理约束） | 单测 + 补充边界脚本实测 | `PASS` | 边界 1–6 全通过：UNC 扩展前缀还原、盘符扩展前缀还原与大写、混合斜杠归一化、盘符根目录 `d:\` → `D:\`、长度 `239` vs `240` 阈值与本地/UNC 长路径前缀及幂等性、相对路径/根相对长路径不加前缀、`to_shell_path` 剥离 `\\?\UNC\`、POSIX `to_fs_path` 原样返回 `str(path)`；边界 7–8 亦实测通过 |
| AC-3 | `tests/test_win_fs.py` 必含 6 个指定测试函数且全部通过 | 单测审阅 + 实测执行 | `PASS` | `test_normalize_display_path_drive_root_unc_and_extended_prefix`（`L23`）、`test_normalize_path_key_case_insensitivity`（`L50`）、`test_to_fs_path_long_local_and_unc_paths`（`L60`）、`test_to_shell_path_strips_extended_prefixes`（`L94`）、`test_unlink_safe_readonly_and_transient_retry`（`L105`，模拟前 2 次 `winerror=32` `PermissionError` 第 3 次成功，并验证 `FileNotFoundError` 零重试与耗尽重抛 `winerror=33`）、`test_atomic_replace_safe_retries_and_succeeds`（`L156`，模拟前 2 次 `winerror=5` 第 3 次成功，并验证 `FileNotFoundError` 零重试、`EXDEV`/`winerror=17` 回退 `shutil.move`、`is_retryable_fs_error` 与耗尽重抛 `winerror=5`） |
| AC-4 | 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节：`6 passed in 0.21s`，退出码 `0` |

## 2. 自动化测试执行记录

```powershell
# 1) Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_win_fs.py -v
```

- **退出码**：`0`
- **测试统计**：`6 passed, 0 failed, 0 skipped`（耗时 `0.21s`，Python `3.12.13` / pytest `9.2.0`）

补充独立核验（`uv run --python 3.12 python -`，退出码 `0`，输出 `ALL_EDGE_CHECKS_OK`）：
- `inspect.signature` 核对全部 7 个函数签名与 `_RETRYABLE_WINERRORS == frozenset({5, 32, 33})`：全部匹配。
- `to_fs_path` 边界长度 `239`（不加前缀）vs `240`（添加 `\\?\` / `\\?\UNC\`）、已带 `\\?\` / `\\?\UNC\` 长路径幂等性、已带 `\\?\` 短路径剥离、根相对长路径 `\...` 不加前缀、POSIX `Path`/`str` 原样返回：全部通过。
- `atomic_replace_safe` 独立分支验证：
  - `FileNotFoundError`：1 次调用、0 次 sleep，立即抛出。
  - 非重试 `OSError(winerror=183)`：1 次调用、0 次 sleep，立即抛出。
  - 仅 `errno.EXDEV`（无 `winerror`）与仅 `winerror=17`（无 `EXDEV`）：均直接回退 `shutil.move(r'D:\a.tmp', r'E:\b.jpg')`，0 次 sleep。
  - `winerror=5` 耗尽（`retries=3, base_delay_sec=0.05`）：共 `4` 次尝试、sleep 序列 `[0.05, 0.1, 0.2]`，重抛 `PermissionError(winerror=5)`。
- `unlink_safe` 独立分支验证：
  - `FileNotFoundError`：1 次调用、0 次 chmod、0 次 sleep，立即抛出。
  - 非 `PermissionError` 非重试 `OSError(winerror=123)`：1 次调用、0 次 chmod、0 次 sleep，立即抛出。
  - `PermissionError(winerror=None)`：chmod 1 次后仅重试 1 次（共 `2` 次尝试、sleep `[0.05]`），再次失败即重抛。
  - `PermissionError(winerror=33)` 耗尽（`retries=3, base_delay_sec=0.05`）：chmod 1 次、共 `4` 次尝试、sleep 序列 `[0.05, 0.1, 0.2]`，重抛 `PermissionError(winerror=33)`。
- `is_retryable_fs_error`：`5/32/33` 返回 `True`；`2/17/183/None` 及普通 `OSError` 返回 `False`。
- Windows 真实临时目录往返：`atomic_replace_safe` 原子替换与 `os.chmod(..., stat.S_IREAD)` 后 `unlink_safe` 删除只读文件均成功。

```powershell
# 2) Git 范围检查
git status; git diff --stat; git diff src/ tests/
```

- `src/` 与 `tests/` 下无任何既有跟踪文件被修改；`US-03` 仅新增 `src/photo_recycle/core/win_fs.py` 与 `tests/test_win_fs.py`。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：`US-03` 实际改动完全包含在「计划改动文件清单」内（仅新增 `src/photo_recycle/core/win_fs.py` 与 `tests/test_win_fs.py`；`scripts/` 属并发 `US-02`）
- [x] **禁止触碰**：未修改任何现有业务文件，未触碰 `Out of Scope` / Do Not Touch 区域
- [x] **无顺手重构**：纯新增文件，无无关代码重命名、格式化或重写
- [x] **跨平台隔离**：仅使用 Python 标准库（`errno`, `ntpath`, `os`, `pathlib`, `shutil`, `stat`, `sys`, `time`），无 `ctypes.windll`/`dwmapi`/`ole32`/`winreg` 等 Win32 API 导入或调用；路径函数均支持 `platform_override`
- [x] **Gate 2 合规**：未修改 SQLite Schema、既有 API 契约或引入新第三方依赖
- [x] **错误处理**：`FileNotFoundError` 零重试立即抛出；重试耗尽后重抛最后一次 `OSError`；`unlink_safe` 对 `os.chmod` 的 `except OSError: pass`（`L175-L176`）不吞掉 `os.unlink` 异常，符合 `rules.md` 第四节

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/core/win_fs.py:L40-L41` | 在 Windows 宿主机上以 `platform_override="darwin"` / `"linux"` 调用 `normalize_display_path("/a//b/../c/", platform_override="darwin")` 时，因 `os.path` 指向 `ntpath`，返回 `\\a\\c` 而非 `/a/c`。当前实现严格符合 `US-03.md` 第 3 节字面要求（`uses os.path.normpath(str(path))`），且在真实 macOS/Linux 上行为正确，故不阻塞本 Story | 非阻塞建议：后续若需在 Windows 上完整仿真 POSIX 分隔符，可考虑改用 `posixpath.normpath(raw)`（需同步更新 Spec） |
| D-2 | `Minor` | `tests/test_win_fs.py:L156-L219` | `test_atomic_replace_safe_retries_and_succeeds` 同时设置了 `errno.EXDEV` 与 `winerror=17`，未分别单测两个分支也未断言 `shutil.move` 收到的 `(fs_src, fs_dst)` 参数；两个重试测试亦未断言退避时长及耗尽时的确切尝试次数（`retries + 1`）。QA 已通过独立脚本实测上述分支全部正确 | 非阻塞建议：后续补充测试时可拆开断言 `EXDEV` 与 `winerror=17`、验证 `shutil.move` 参数及 `sleep` 指数退避序列 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-03: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯工具模块与单元测试改动，自动化测试与补充边界脚本已全覆盖；无需额外桌面 GUI 操作（后续将在 `US-04`/`US-05`/`US-06` 接入业务流程时进行端到端桌面验证）。
