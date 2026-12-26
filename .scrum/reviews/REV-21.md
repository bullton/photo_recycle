# REV-21：US-21 独立质量审查报告

- **Review ID**：`REV-21`
- **关联 Story**：`US-21`（Spec：[US-21.md](../specs/US-21.md)）
- **审查轮次**：`第 2 轮`（第 1 轮因 D-1 / D-2 返工，本轮验证修复完成）
- **审查范围**：本次 `git status` / `git diff` 实际涉及文件清单：
  - `src/photo_recycle/core/rating_writer.py`（新增）
  - `src/photo_recycle/storage/database.py`（修改）
  - `tests/test_rating_writer.py`（新增）
  - `.scrum/sprint-board.md`（看板状态更新，Coordinator 维护）
  - `uv.lock`（工作区 `uv run` 自动重锁产物，非 US-21 业务改动，见 D-4 提示）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | RAW 旁车新建与既有 Lightroom XMP 保留，不改 RAW 字节，无重复 `Rating` 属性 | 单测 + diff 审阅 + `ET.fromstring` 全边界实测 | `PASS` | `test_raw_sidecar_creation_and_roundtrip_without_touching_raw`、`test_existing_lightroom_xmp_preserved_and_no_duplicate_attrs`、`test_xmp_edge_cases_valid_xml` 全部通过；多 `<rdf:Description>`、大小写敏感命名空间作用域、引号内 `>`、XML 注释/PI/CDATA、空值/空白/自闭合 `Rating` 均通过 `ET.fromstring` 严格校验 |
| AC-2 | JPEG 无损嵌入 APP1 XMP，像素与 EXIF 完全保留，`xmp:Rating` 与 `MicrosoftPhoto:Rating` 完整，`extract_star_rating` 读回准确 | 单测 + diff 审阅 | `PASS` | `test_jpeg_lossless_embedded_xmp_preserves_pixels_and_exif`、`test_standalone_jpeg_updates_existing_sidecar_only_when_present`、`test_corrupt_or_truncated_jpeg_raises_without_modifying_file`（5 组截断/畸形用例）全部通过 |
| AC-3 | RAW+JPG 配对同步、`database.update_photo_rating_metadata()` 正确更新、异常不吞错且无 `.tmp` 残留 | 单测 + diff 审阅 | `PASS` | `test_raw_with_paired_jpeg_sync`、`test_database_update_photo_rating_metadata`、`test_write_errors_propagate_and_leave_no_temp_files` 全部通过；`database.py` 持有 `self._lock` 且零 Schema 变更 |
| AC-4 | `tests/test_rating_writer.py` 完整覆盖 AC-1~AC-3 | 单测执行 + 用例审阅 | `PASS` | 共 14 项单元测试全部通过，包含 `ET.fromstring` 严格 XML 校验、独立 JPEG 既有旁车同步及 5 组截断/畸形 JPEG 校验 |
| AC-5 | 执行 PowerShell 5.1 验收命令全部通过（退出码 0） | 实测执行 | `PASS` | `29 passed`，退出码 `0`（详见第 2 节）；且既有用例 `tests/test_rating.py` `4 passed` 无回归 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --python 3.12 pytest tests/test_rating_writer.py tests/test_windows_compat.py -v
```

- **退出码**：`0`
- **测试统计**：`29 passed, 0 failed, 0 skipped`（耗时 `0.82s`；其中 `tests/test_rating_writer.py` 14 passed，`tests/test_windows_compat.py` 15 passed）

补充回归验证（确认未破坏既有星级读取与 UI 筛选测试）：

```powershell
uv run --python 3.12 pytest tests/test_rating.py -v
```

- **退出码**：`0`
- **测试统计**：`4 passed, 0 failed, 0 skipped`（耗时 `1.07s`）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：US-21 全部代码与测试改动严格限定在计划清单的 3 个文件（`src/photo_recycle/core/rating_writer.py`、`src/photo_recycle/storage/database.py`、`tests/test_rating_writer.py`）内；注：`uv.lock` 为 `uv run` 自动刷新历史 optional-dependencies 锁文件产生，提交 US-21 时不应纳入暂存区（见 D-4）。
- [x] **禁止触碰**：未改动 SQLite Schema、未新增第三方依赖、未触碰任何 UI 文件、未修改 `decoder.py`、RAW 原文件永不被改写。
- [x] **无顺手重构**：无未经 Spec 授权的重命名、格式化或无关逻辑重写。
- [x] **跨平台隔离**：统一经 `win_fs`（`to_fs_path`、`atomic_replace_safe`、`unlink_safe`、`normalize_display_path`、`normalize_path_key`）读写与原子替换，无顶层 Win32 API 泄漏，返回路径不泄漏 `\\?\` 前缀，双端兼容。
- [x] **Gate 2 合规**：无 SQLite Schema 变更、无核心 API 契约破坏、无新增第三方依赖。
- [x] **错误处理**：原子临时文件写入失败时正确执行 `unlink_safe` 清理并将异常向上抛出；畸形/截断 JPEG 抛出 `ValueError` 且不修改原文件。

## 4. 缺陷清单（Defects）

### 第 1 轮缺陷复核结果

| 编号 | 原严重程度 | 状态 | 复核结论 |
| :---: | :---: | :---: | :--- |
| D-1 | `Major` | **已修复** | `_XMLNS_XMP_RE` / `_XMLNS_MS_RE` 已改为大小写敏感并增加 `(?<![\w:-])` 边界；`_find_first_rdf_description()` 追踪祖先标签栈，且用 `_QUOTED_VAL_RE.sub('""', ...)` 剥离引号值后仅在目标 `<rdf:Description>` 与其祖先作用域内检查命名空间，不再跨兄弟节点误判。 |
| D-2 | `Major` | **已修复** | 新增引号感知扫描器 `_scan_xml_open_tag_end()` 与跳过 `<!-- ... -->` / `<?...?>` / `<![CDATA[...]]>` 的 `_XML_SKIP_RE` 与 `_find_first_rdf_description()`；支持空值、前后空白及自闭合 `<xmp:Rating/>` / `<MicrosoftPhoto:Rating/>` 替换；`tests/test_rating_writer.py` 已补齐 `ET.fromstring` 校验与独立 JPEG 已有旁车联动用例。 |
| D-3 | `Minor` | **已修复** | `write_jpeg_embedded_xmp_rating()` 对 `SOS`/`EOI` 前的非 `0xFF`、截断尾部 `0xFF`、`marker == 0x00` 以及缺少 `SOS`/`EOI` 均严格抛出 `ValueError` 且不改写文件，并已由 5 组参数化单测覆盖。 |

### 本轮遗留项

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-4 | `Minor` | `uv.lock` | `uv run` 执行时自动同步历史 optional-dependencies 导致工作区 `uv.lock` 存在未暂存修改（+65/-2 行），不属于 US-21 计划文件。 | 提交 US-21 时仅暂存 US-21 计划文件（不要将 `uv.lock` 纳入 US-21 commit，或执行 `git checkout -- uv.lock` 还原）。 |

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-21: Review → PO Acceptance`（全部 AC 通过，零 Blocker / 零 Major 缺陷；可本地 commit 并进入下一步或停在 **Gate 4** 汇总验收）
- **给 PO 的人工验证建议（若 PASS）**：
  - 纯核心读写引擎与 DB 元数据同步改动，自动化测试（含 `ET.fromstring` 严格 XML 校验、JPEG 像素与 EXIF 零损校验及 `extract_star_rating` 读回）已全覆盖；待 `US-22` UI 接入后，可在桌面端用真实 RAW/JPG 样本配合 Lightroom Classic 与 Windows 资源管理器联合人工核验。
