# REV-06：US-06 独立质量审查报告

- **Review ID**：`REV-06`
- **关联 Story**：`US-06`（Spec：[US-06.md](../specs/US-06.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/config.py`
  - `src/photo_recycle/storage/portable_index.py`
  - `src/photo_recycle/storage/database.py`
  - `tests/test_windows_compat.py`
  - *(注：`.scrum/sprint-board.md` 为 Scrum Master 状态流转记录，非代码改动。)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `<app_dir>/data` 只读时 `get_cache_dir()` 不抛出 `PermissionError`，自动回退至 `_legacy_user_cache_dir() / "data"`；环境变量 `PHOTO_RECYCLE_CACHE_DIR` 仍保持最高优先级 | diff 审阅 + 单测执行 | `PASS` | `src/photo_recycle/config.py:L114-L149` 实现 `_is_dir_writable()`（写入 `.write_test_<pid>` 后立即清理，捕获全部 `OSError` 并兜底清理返回 `False`）与三级优先级逻辑（仅在 `app_data` 可写时调用 `_migrate_legacy_cache_once`）；`test_config_cache_dir_falls_back_when_app_dir_readonly` 与原有 `test_default_cache_dir_lives_inside_app_directory` 均通过 |
| AC-2 | `database.py` 的 `_dir_scope_clause` 对 Windows 驱动器根目录 `D:\` 生成的 `LIKE` 前缀参数无双反斜杠重复 | diff 审阅 + 单测 + SQLite 实测验证 | `PASS` | `src/photo_recycle/storage/database.py:L47,L64,L304` 使用 `normalize_display_path(Path(...).expanduser().resolve())` 统一盘符大写去重，并以 `base = norm if norm.endswith(os.sep) else (norm + os.sep)` 避免 `D:\` 拼接双反斜杠；对 `["d:\\", "D:\\"]` 生成参数 `["D:\\", "D:\\\\%"]`（在 SQLite `ESCAPE '\'` 下精确匹配 `D:\` 及其子目录，已实测内存 SQLite 查询命中 `D:\`、`D:\Photos`、`D:\Photos\Sub` 且排除 `E:\Photos`） |
| AC-3 | 在 `tests/test_windows_compat.py` 中新增 3 个指定测试函数且全部通过 | diff 审阅 + 单测执行 | `PASS` | `tests/test_windows_compat.py:L429-L527` 已新增 `test_config_cache_dir_falls_back_when_app_dir_readonly`、`test_portable_index_rel_posix_handles_windows_drive_case_mismatch`（覆盖盘符/目录大小写不一致、保留文件名大小写、`D:\` 根目录、同级目录前缀碰撞 `D:\Photos2`、跨盘符、macOS 大小写敏感、POSIX 根目录 `/`）与 `test_database_dir_scope_clause_windows_drive_root`（双端均安全可运行），全部通过 |
| AC-4 | 执行 Spec 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节：Spec 验收命令 `22 passed`（退出码 `0`）；全量回归 `62 passed`（退出码 `0`） |

## 2. 自动化测试执行记录

```powershell
# 实际执行的 Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_portable_storage.py tests/test_folder_browser.py tests/test_windows_compat.py -v
```

- **退出码**：`0`
- **测试统计**：`22 passed, 0 failed, 0 skipped`（耗时 `23.46s`）

```powershell
# 补充执行全量回归测试（PowerShell 5.1）
uv run --python 3.12 pytest -v
```

- **退出码**：`0`
- **测试统计**：`62 passed, 0 failed, 0 skipped`（耗时 `37.87s`）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际 `git diff` 业务/测试文件（4 个）完全包含在 `US-06`「计划改动文件清单」内，无无关代码改动。
- [x] **禁止触碰**：未触碰 SQLite 表结构（Schema）或索引定义；未改动 `tests/test_portable_storage.py::test_default_cache_dir_lives_inside_app_directory`；未改动 `portable_index.py` 中 `US-05` 负责的导出/导入 I/O 与 `atomic_replace_safe` 调用。
- [x] **无顺手重构**：所有修改紧扣 Spec 契约与目标行号，无未经授权的重命名或逻辑重写。
- [x] **跨平台隔离**：未引入任何顶层 Win32/macOS 专用 API；`_to_rel_posix` 支持 `platform_override` 并在非 Windows 模拟分支显式使用 `posixpath.normpath`（避免在 Windows 上调用 `os.path.normpath` 污染 POSIX 路径分隔符），macOS/Linux 保持大小写敏感语义与原有行为；`test_database_dir_scope_clause_windows_drive_root` 双端均可安全通过。
- [x] **Gate 2 合规**：未修改 SQLite Schema、未破坏公共 API 契约、未新增第三方依赖。
- [x] **错误处理**：`_is_dir_writable` 捕获全部 `OSError` 并清理探测文件，失败安全降级而不吞掉启动关键状态。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `src/photo_recycle/storage/portable_index.py:L68` | `rel = norm_p[len(prefix_key) :]` 假设 `lower()` 前后字符串长度一致；若 Windows 根目录路径包含极少数大小写展开字符（如土耳其语 `U+0130` `İ`，`.lower()` 变为长度 2 的 `i\u0307`），按 `len(prefix_key)` 切片会导致偏移 1 个字符。 | 非阻塞（按 Spec 切片方案实现）。后续加固可在 `len(key_r) != len(norm_r)` 时改用路径分段前缀比较。 |
| D-2 | `Minor` | `src/photo_recycle/storage/portable_index.py:L64-L66` | 当 `platform_override="win32"` 时，若同一 UNC 共享根目录一侧带尾斜杠（`\\NAS\Photos\`）、一侧不带（`\\NAS\Photos`），Python `ntpath.normpath` 会保留前者尾斜杠，导致相等判断返回 `None` 而非 `""`（实机 `platform_override=None` 下已由 `os.path.relpath` 兜底返回 `""`，子文件匹配也不受影响）。 | 非阻塞。后续可选对 UNC 根或比较键统一处理尾斜杠边界。 |
| D-3 | `Minor` | `src/photo_recycle/config.py:L116` | `_is_dir_writable` 使用进程级探测文件名 `.write_test_{os.getpid()}`（与 Spec 示例一致），若未来多线程并发调用 `get_cache_dir()` 存在极低概率的同类文件 `unlink` 竞态。 | 非阻塞。后续可选附带 `threading.get_ident()` 或唯一随机后缀。 |

*(无 `Blocker` 或 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-06: Review → PO Acceptance`（按 `/teamwork` 流程可进入本地 commit 并推进后续 Story，待里程碑汇总验收）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯路径与目录降级逻辑改动，自动化测试已全覆盖（Spec 22 项 + 全量 62 项全部通过）；打包至 `C:\Program Files\PhotoRecycle\` 后可在普通用户权限下启动一次，确认运行期数据自动落盘至 `%LOCALAPPDATA%\PhotoRecycle\data`。
