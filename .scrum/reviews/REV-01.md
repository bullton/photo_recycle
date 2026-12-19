# REV-01：US-01 独立质量审查报告

- **Review ID**：`REV-01`
- **关联 Story**：`US-01`（Spec：[US-01.md](../specs/US-01.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `src/photo_recycle/core/formats.py`（`+3 / -3`）
  - `tests/test_formats_and_delete.py`（`+10 / -2`）
  - *(注：`git status` 中另有未追踪的 `.scrum/` 与 `docs/WINDOWS_ADAPTATION_PLAN.md`，均非本次开发 diff 改动；已追踪文件无任何清单外变更。)*

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | Windows 上调用 `detect_volume_info(Path("/Volumes/Photos/2025/Japan"), mount_output_override=mock_mount, platform_override="darwin")` 返回 `is_network=True`、`fs_type="smbfs"`、`supports_trash=False`、`recommended_workers=3` | 单测 + 独立 Python 实测 | `PASS` | `tests/test_formats_and_delete.py::test_smb_volume_detection` 通过；独立实测返回 `VolumeInfo(mount_point='/Volumes/Photos', fs_type='smbfs', is_network=True, supports_trash=False, recommended_workers=3)` |
| AC-2 | Windows 上调用 `detect_volume_info(Path("/Users/bullton/Pictures"), mount_output_override=mock_mount, platform_override="darwin")` 返回 `is_network=False`、`fs_type="apfs"`、`supports_trash=True`、`recommended_workers >= 2` | 单测 + 独立 Python 实测 | `PASS` | 单测通过（注：单测未显式断言 `local_vol.fs_type == "apfs"`，见 D-1）；独立实测返回 `VolumeInfo(mount_point='/', fs_type='apfs', is_network=False, supports_trash=True, recommended_workers=8)`；另实测 `mount_output_override=""` 时 `darwin -> 'apfs'`、`linux -> 'ext4'` |
| AC-3 | `tests/test_formats_and_delete.py` 与 `tests/test_windows_compat.py` 全部用例通过 | 全量单测执行 | `PASS` | `test_formats_and_delete.py` 6/6 通过；`test_windows_compat.py` 3/3 通过（含 UNC、映射盘、本地盘、只读删除、便携索引路径） |
| AC-4 | 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | `.venv` 已就绪，按审查指令直接执行 `uv run --python 3.12 pytest -v`（未重复执行 `uv sync`），退出码 `0`，`44 passed in 36.47s`（见第 2 节） |

---

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1，沙箱环境）
uv run --python 3.12 pytest -v
```

- **环境信息**：`platform win32 -- Python 3.12.13, pytest-9.2.0, pluggy-1.7.0, PySide6 6.12.1, qt-4.5.0`
- **退出码**：`0`
- **测试统计**：`44 passed, 0 failed, 0 skipped`（耗时 `36.47s`，无跳过项）
- **关键套件结果**：
  - `tests/test_formats_and_delete.py`：6 passed（含 `test_smb_volume_detection`）
  - `tests/test_windows_compat.py`：3 passed
  - 其余 10 个测试文件：35 passed（未出现任何非 `formats` 模块的失败用例）

独立补充验证（核对 AC-1 / AC-2 及 `formats.py:255` 空挂载表回退分支）：

```powershell
uv run --python 3.12 python -c "from pathlib import Path; from photo_recycle.core.formats import detect_volume_info; m = '/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\n//user@nas.local/Photos on /Volumes/Photos (smbfs, nodev, nosuid, mounted by bullton)\n'; print('AC1:', detect_volume_info(Path('/Volumes/Photos/2025/Japan'), mount_output_override=m, platform_override='darwin')); print('AC2:', detect_volume_info(Path('/Users/bullton/Pictures'), mount_output_override=m, platform_override='darwin')); print('EMPTY_MOUNT_DARWIN:', detect_volume_info(Path('/Users/bullton/Pictures'), mount_output_override='', platform_override='darwin')); print('EMPTY_MOUNT_LINUX:', detect_volume_info(Path('/home/u/Pictures'), mount_output_override='', platform_override='linux'))"
```

- **退出码**：`0`
- **输出**：
  - `AC1: VolumeInfo(mount_point='/Volumes/Photos', fs_type='smbfs', is_network=True, supports_trash=False, recommended_workers=3)`
  - `AC2: VolumeInfo(mount_point='/', fs_type='apfs', is_network=False, supports_trash=True, recommended_workers=8)`
  - `EMPTY_MOUNT_DARWIN: VolumeInfo(mount_point='/', fs_type='apfs', is_network=False, supports_trash=True, recommended_workers=8)`
  - `EMPTY_MOUNT_LINUX: VolumeInfo(mount_point='/', fs_type='ext4', is_network=False, supports_trash=True, recommended_workers=8)`

---

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际 `git diff` 仅修改 `src/photo_recycle/core/formats.py` 与 `tests/test_formats_and_delete.py`，与 `US-01`「计划改动文件清单」完全一致。
- [x] **禁止触碰**：未修改数据库 Schema、UI、质量/聚类/AI 模块及 `tests/test_windows_compat.py`；全量 pytest 无其他模块失败。
- [x] **无顺手重构**：共 `+13 / -5` 行，逐行对应 Spec 第 4 节要求的 3 处代码修复（L214、L237、L255）及 2 处测试参数补充，无额外格式化或重构。
- [x] **跨平台隔离**：未引入顶层平台专用 API 导入；`platform_override=None` 时仍走 `path.expanduser().resolve()`、保留 `raw_str` 并依据 `sys.platform` 回退默认文件系统，macOS 原有行为完整保留；`platform_override="win32"` 分支行为未受影响。
- [x] **Gate 2 合规**：未修改 SQLite Schema、公共接口签名（`detect_volume_info` 保持原样）或第三方依赖。
- [x] **错误处理**：未改变现有异常处理逻辑，符合 `rules.md` 第四节要求。

---

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor`（非阻塞） | `tests/test_formats_and_delete.py:L65-L72` | `test_smb_volume_detection()` 未显式断言 `local_vol.fs_type == "apfs"`，也未覆盖 `mount_output_override=""` 时 `formats.py:255` 的默认文件系统回退分支（`darwin -> apfs` / 非 `darwin -> ext4`）。注：Spec 计划改动清单仅要求为两次调用传入 `platform_override="darwin"`，Developer 严格遵守了范围；且 QA 已通过独立命令验证 AC-2 与回退分支均正确。 | 不阻塞本 Story 通过；后续若补充跨平台卷检测单测，可顺带增加 `assert local_vol.fs_type == "apfs"` 及空挂载表回退断言。 |

*(无 `Blocker` 或 `Major` 缺陷。)*

---

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-01: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯跨平台逻辑修复与 pytest 基线打通，自动化测试已全覆盖（`44 passed, 0 failed, 0 skipped`）；无需额外桌面 GUI 人工操作。若需复核完整 Spec 命令（含 `uv sync`），可本地执行 `uv sync --python 3.12; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; uv run --python 3.12 pytest -v`。
