# REV-04：US-04 独立质量审查报告

- **Review ID**：`REV-04`
- **关联 Story**：`US-04`（Spec：[US-04.md](../specs/US-04.md)）
- **审查轮次**：`第 2 轮（复审；第 1 轮已为 PASS，本轮核验 D-1 / D-2 修复）`
- **审查范围**：本次 `git diff` 实际涉及文件清单（`git status` 工作区干净，无额外无关代码/文档改动）：
  - `src/photo_recycle/core/formats.py`（修改）
  - `tests/test_windows_compat.py`（修改）
  - `.scrum/sprint-board.md`（看板状态流转）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `is_ignored_entry` 对 `$RECYCLE.BIN`、`System Volume Information`、`@eaDir`、`#recycle`、`#snapshot`、`_photorecycle_trash`、`_PhotoRecycle_Data`（任意大小写）均返回 `True` | 源码审阅 + 单测执行 | `PASS` | `_IGNORED_FILENAMES`（`formats.py:L27-L43`）含 Spec 第 5 节全部 13 项小写条目；`is_ignored_entry()`（`formats.py:L64-L75`）对 `QUARANTINE_DIR_NAME`、`PORTABLE_DATA_DIR_NAME` 及 `_IGNORED_FILENAMES` 均大小写不敏感匹配；`test_windows_system_and_nas_dirs_are_ignored` 通过 |
| AC-2 | `detect_volume_info` 对 `\\?\UNC\NAS\Photos\2025` 识别为 `is_network=True` 且 `mount_point == r"\\NAS\Photos"`；对 `DRIVE_REMOVABLE (2)` 禁用回收站并正确返回真实文件系统名 | 源码审阅 + 单测执行 | `PASS` | `detect_volume_info()`（`formats.py:L248-L312`）先经 `normalize_display_path(..., platform_override="win32")` 剥离 `\\?\` / `\\?\UNC\`；`_default_win_fs_name()`（`L225-L245`）失败返回 `""` 后，`DRIVE_REMOVABLE (2)` 回退 `"exfat"`（`L289`），其余固定盘回退 `"ntfs"`（`L305`）；`test_windows_removable_drive_disables_trash_and_detects_exfat`、`test_windows_volume_detection_handles_extended_unc_prefix` 与 `test_windows_fixed_drive_custom_fs_and_default_failure_fallback` 全部通过 |
| AC-3 | `tests/test_windows_compat.py` 必含 3 个指定测试函数且全部通过 | 单测审阅 + 实测执行 | `PASS` | 原 3 个必含函数均在且通过；本轮额外新增 `test_discover_directory_assets_strips_extended_prefix_and_long_paths` 与 `test_windows_fixed_drive_custom_fs_and_default_failure_fallback` 并全部通过 |
| AC-4 | 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节：`14 passed in 1.75s`，退出码 `0` |

### 第 1 轮缺陷复核
- **D-1（`_default_win_fs_name` 失败返回值）**：✅ 已修复。`formats.py:L245` 改为 `return ""`，`DRIVE_REMOVABLE (2)` 在默认回调失败时正确回退 `"exfat"`，固定盘回退 `"ntfs"`，并有单测覆盖。
- **D-2（补充长路径与自定义 FS 单测）**：✅ 已修复。`tests/test_windows_compat.py` 新增 `test_discover_directory_assets_strips_extended_prefix_and_long_paths`（覆盖 `\\?\` 扩展前缀及真实 ≥240 字符长路径，校验 5 类输出路径无 `\\?\` 泄漏且 `finally` 清理临时目录）和 `test_windows_fixed_drive_custom_fs_and_default_failure_fallback`（覆盖 `DRIVE_FIXED (3)` `"ReFS"` → `"refs"` 与默认回调失败兜底）。

## 2. 自动化测试执行记录

```powershell
# 1) Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_windows_compat.py tests/test_formats_and_delete.py -v
```

- **退出码**：`0`
- **测试统计**：`14 passed, 0 failed, 0 skipped`（耗时 `1.75s`，Python `3.12.13` / pytest `9.2.0`）

```powershell
# 2) Git 范围与禁止触碰文件检查
git status
git diff --stat
git diff src/photo_recycle/models/types.py src/photo_recycle/core/deleter.py src/photo_recycle/core/decoder.py src/photo_recycle/storage/database.py src/photo_recycle/storage/portable_index.py
```

- `git diff --stat`：`3 files changed, 293 insertions(+), 26 deletions(-)`（仅 `.scrum/sprint-board.md`、`src/photo_recycle/core/formats.py`、`tests/test_windows_compat.py`）。
- 禁止触碰文件 diff 均为空。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：`US-04` 实际代码与测试改动完全包含在「计划改动文件清单」内（仅 `src/photo_recycle/core/formats.py`、`tests/test_windows_compat.py` 2 个文件）
- [x] **禁止触碰**：`VolumeInfo` 定义（`models/types.py`）、`deleter.py`、`decoder.py`、`database.py`、`portable_index.py` 均未改动；POSIX `mount` 表格解析与 `US-01` `platform_override="darwin"` 逻辑保持完整
- [x] **无顺手重构**：未修改 `find_sidecars_for_file()`、`parse_mount_table()`、`_default_win_drive_type()` 或其他无关函数
- [x] **跨平台隔离**：`GetVolumeInformationW` 仅在 `_default_win_fs_name()` 函数内 `import ctypes` 并用 `try/except Exception` 兜底返回 `""`，无模块顶层 Win32 API 导入或调用；新增测试对 Windows 专属长路径分支使用 `if sys.platform == "win32":` 保护，并使用 `monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)` 自动还原
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心数据契约或新增第三方依赖
- [x] **错误处理**：`os.scandir`、`entry.is_dir/is_file`、`entry.stat` 均保留 `OSError` 隔离保护；无吞掉删除异常改动

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-3 | `Minor` | `.scrum/specs/US-04.md:L66` | 文档一致性提示：第 1 轮已按 D-1 建议将 `_default_win_fs_name()` 失败兜底从 `"ntfs"` 改为 `""`（由调用方按卷类型兜底 `"exfat"` / `"ntfs"`），但 Spec 第 5 节 `macOS 兼容` 一行仍写有 `兜底返回 "ntfs"` | 无需改代码；建议 PO/Tech Lead 在 Gate 4 验收关闭时顺带将 `US-04.md:L66` 同步为 `兜底返回 ""` |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-04: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯核心逻辑与单元测试改动，14 项测试（含真实 Windows ≥240 字符长路径与 `ctypes` 失败兜底模拟）全部通过；可直接验收关闭并提交 `US-04`（可选顺带同步 `US-04.md:L66` 文档措辞）。
