# REV-05：US-05 独立质量审查报告

- **Review ID**：`REV-05`
- **关联 Story**：`US-05`（Spec：[US-05.md](../specs/US-05.md)）
- **审查轮次**：`第 3 轮（Gate 3 PO 批准定向修复 D-5 后复审）`
- **审查范围**：本次 `git diff` 实际涉及文件清单（代码/测试变更严格落在 Spec 计划的 5 个文件内）：
  - `src/photo_recycle/core/deleter.py`（修改）
  - `src/photo_recycle/core/decoder.py`（修改）
  - `src/photo_recycle/storage/thumb_cache.py`（修改）
  - `src/photo_recycle/storage/portable_index.py`（修改）
  - `tests/test_windows_compat.py`（修改）
  - `.scrum/sprint-board.md`（Coordinator 看板状态流转）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | `deleter.py` 全部 `send2trash` 调用均通过 `_send2trash_safe`，并正确剥离 `\\?\` 与 `\\?\UNC\` 前缀 | 源码审阅 + 单测执行 | `PASS` | `deleter.py:L248-L270` 实现 `_send2trash_safe`，通过 `to_shell_path()` 清洗单路径与批量路径，并在 `sys.platform == "win32"` 下以固定 32 位 `ctypes.c_int32(hr).value` 严格按 `hr_signed >= 0` 配对调用 `CoInitializeEx(None, 0x2)` / `CoUninitialize()`；两处调用点（`L373` 与 `L436`）均已切换为 `_send2trash_safe`；`test_send2trash_safe_strips_extended_prefix_before_calling_send2trash` 与 `test_send2trash_safe_com_pairing_on_windows` 全部通过 |
| AC-2 | `decoder.py` 的 `_decode_raw` 在 Windows 上遇到中文路径或 `len(path_str) >= 240` 长路径时直接传文件对象给 `rawpy.imread` | 源码审阅 + 单测执行 | `PASS` | `decoder.py:L348-L364` 先计算 `fs_path = to_fs_path(path)`，在 `sys.platform == "win32" and (not path_str.isascii() or len(path_str) >= 240)` 时以 `open(fs_path, "rb")` 文件对象传入 `rawpy.imread(fp)`；`extract_star_rating`（`L88`、`L109-L111`）、`extract_exif_metadata`（`L198`）、`decode_for_analysis`（`L380`）、`decode_full_resolution`（`L412`）均统一使用 `to_fs_path`；非 `win32` 分支行为不变 |
| AC-3 | `tests/test_windows_compat.py` 新增 3 个指定测试函数且全部通过 | 单测审阅 + 实测执行 | `PASS` | `test_send2trash_safe_strips_extended_prefix_before_calling_send2trash`、`test_decode_raw_long_or_unicode_path_uses_file_object_on_windows`、`test_thumb_cache_save_uses_atomic_replace_safe`（及额外新增的 `test_send2trash_safe_com_pairing_on_windows`）均在且全部通过，且在 Windows 与 64 位 macOS/Linux 双端均可安全运行 |
| AC-4 | 执行 Spec 验收命令全部通过（退出码为 0） | 实测执行 | `PASS` | 见第 2 节：`22 passed, 0 failed, 0 skipped`（退出码 `0`） |

### 历史缺陷复核（第 1 轮 & 第 2 轮）
- **D-1（`test_decode_raw_long_or_unicode_path_uses_file_object_on_windows` macOS 跨平台故障）**：✅ 已修复。`tests/test_windows_compat.py:L302, L316-L322, L346, L349, L357` 捕获 `real_platform = sys.platform`，在非 Windows 平台上隔离 `decoder_mod.to_fs_path` 并对测试自身文件操作传入 `platform_override=real_platform`。
- **D-2（`deleter.py:_get_dir_entries` `\\?\` 前缀泄漏）**：✅ 已修复。`deleter.py:L20, L99` 已导入 `normalize_display_path` 并将 `entries[entry.name.lower()]` 规范化为 `normalize_display_path(entry.path)`。
- **D-3（`_safe_file_size` / `_unique_quarantine_dest` / `restore_quarantine_entries` 长路径加固）**：✅ 已修复。`deleter.py:L41, L217, L225, L506, L508` 均已改用 `os.stat(to_fs_path(...))` / `os.path.exists(to_fs_path(...))`。
- **D-4（COM 配对单测覆盖）**：✅ 已修复。新增 `test_send2trash_safe_com_pairing_on_windows` 覆盖 `S_OK (0)` / `S_FALSE (1)` / `RPC_E_CHANGED_MODE (-2147417850, 0x80010106)`。
- **D-5（64 位 LP64 平台 `ctypes.c_long` 位宽缺陷）**：✅ **已修复**。`src/photo_recycle/core/deleter.py:L263` 已改为 `ctypes.c_int32(hr).value`，`tests/test_windows_compat.py:L388` 已改为 `c_int32=ctypes.c_int32`，无任何额外无关改动。

---

## 2. 自动化测试执行记录

```powershell
# 1) Spec 验收命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_formats_and_delete.py tests/test_portable_storage.py tests/test_windows_compat.py -v
```

- **退出码**：`0`
- **测试统计**：`22 passed, 0 failed, 0 skipped`（耗时 `5.34s`，Python `3.12.13` / pytest `9.2.0`）

```powershell
# 2) Git 改动范围核查
git status; git diff --stat
```

- `git diff --stat`：`6 files changed, 256 insertions(+), 61 deletions(-)`（仅 Spec 计划的 5 个代码/测试文件 + `.scrum/sprint-board.md`，无越界文件）。

---

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际代码与测试 `git diff` 严格限定在 `US-05` 计划的 5 个文件内（`deleter.py`、`decoder.py`、`thumb_cache.py`、`portable_index.py`、`tests/test_windows_compat.py`），无无关文件改动
- [x] **禁止触碰**：未改动 `DeletePlan` / `DeleteResult` / `ExifInfo` 数据结构；未改动 `execute_delete_plan()` 进度回调参数顺序；未改动 `portable_index.py` 中的 `_to_rel_posix()`；未改动 `config.py`、`database.py` 或任何 UI 文件
- [x] **无顺手重构**：`_unlink_safe(path: Path) -> None` 保留并委托 `win_fs.unlink_safe`；`_move_same_volume_first` 委托 `atomic_replace_safe`（内部保留 `EXDEV` / `winerror == 17` 回退 `shutil.move`）；无未授权重构
- [x] **跨平台隔离**：Win32 COM API 置于 `if sys.platform == "win32":` 守卫内且采用固定 32 位 `ctypes.c_int32` 判定 HRESULT；`decoder.py` 非 `win32` 路径行为不变；`tests/test_windows_compat.py` 全部测试在 Windows 与 64 位 macOS/Linux 双端安全兼容
- [x] **Gate 2 合规**：未修改 SQLite Schema、核心 API 契约或新增第三方依赖
- [x] **错误处理**：符合 `rules.md` 第四节（删除重试耗尽异常仍记入 `errors` 不误标 DB `deleted`；缩略图缓存与便携索引均保持临时文件写入 + `atomic_replace_safe` 原子替换 + 失败时 `unlink_safe` 清理）

---

## 4. 缺陷清单（Defects）

无缺陷。

---

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-05: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭；`/teamwork` 模式下可按流程进入本地 commit 并继续下一 Story）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯底层 I/O 适配与自动化单测改动，22 项验收测试（覆盖长路径、中文 RAW 文件对象解码、回收站前缀清洗与 COM STA 配对、WebP 原子写入与便携索引读写）全部通过；建议在里程碑收口时于 Windows 桌面实测一次中文深层目录（>260 字符）下的 RAW 扫描 + 移入回收站 / 同卷隔离区操作即可。
