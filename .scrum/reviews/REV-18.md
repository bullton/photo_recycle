# REV-18：US-18 独立质量审查报告

- **Review ID**：`REV-18`
- **关联 Story**：`US-18`（Spec：[US-18.md](../specs/US-18.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次实际涉及文件清单：
  - `src/photo_recycle/ui/photo_grid.py`
  - `tests/test_multiselect.py`
  - `.scrum/specs/US-18.md`
  - `.scrum/reviews/REV-18.md`
  - `.scrum/sprint-board.md`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 点卡片单选，Shift/Cmd 多选语义不变 | 单测 | `PASS` | `test_photo_grid_shift_range_and_cmd_ctrl_toggle_selection` 通过；选区断言与修改前一致 |
| AC-2 | 空点清除选择（Ctrl 保留），从空点拖动不框选 | 单测 | `PASS` | `test_empty_gutter_click_does_not_start_rubber_band_selection`：空点后 `{1} → set()`，拖过第 0 张仍为 `set()`，Ctrl+空点保持 `{4}` |
| AC-3 | 新回归测试对旧实现有区分度 | 单测 + 过程复现 | `PASS` | 修复前同场景下 `mouseMoveEvent` 会产生 `{0}` 选区（开发期实测失败），修复后为空 |
| AC-4 | 验收命令全部通过 | 实测执行 | `PASS` | 见第 2 节，`3 passed`，退出码 `0` |

## 2. 自动化测试执行记录

```powershell
uv run --python 3.12 pytest tests/test_multiselect.py -v
```

- **退出码**：`0`
- **测试统计**：`3 passed in 6.63s`

补充：全量 `uv run --python 3.12 pytest` 结果为 `97 passed, 2 failed`。两项失败为 `tests/test_rating.py::test_scanner_rating_sync_burst_priority_and_keep_protection` 与 `tests/test_scanner_db.py::test_scanner_incremental_and_live_threshold_recompute`。已用 `git stash` 暂存本次改动后复跑，两项仍稳定失败（`2 failed in 1.35s`），确认与 `US-18` 无关，属于当前 `HEAD` 的既有问题，建议另立 Story 跟踪。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：实际改动完全落在 `US-18`「计划改动文件清单」内（`uv run` 意外改写的 `uv.lock` 已还原，未纳入改动）。
- [x] **禁止触碰**：未改动 `PhotoGridView` 的 `objectName`，未触碰 `Out of Scope`。
- [x] **无顺手重构**：仅调整 `mousePressEvent` 分支并新增 `mouseMoveEvent`，无无关重命名或格式化。
- [x] **跨平台隔离**：未新增平台专用 API；沿用 `ControlModifier` 兼容 macOS `Cmd` 与 Windows `Ctrl`。
- [x] **Gate 2 合规**：未修改 Schema、公共 API 契约，未新增依赖。
- [x] **错误处理**：模型/选择模型为空时安全返回，不吞异常、不崩溃。

## 4. 缺陷清单（Defects）

无缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-18: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
- **给 PO 的人工验证建议（若 PASS）**：
  - 在照片网格中点击卡片之间的缝隙并轻微拖动，确认不再出现蓝色框选，且单击空白区会清空选区。
  - 按住 `Cmd`(macOS)/`Ctrl`(Windows) 点击缝隙，确认已选照片不被清空；再验证 `Shift` 连选与 `Cmd/Ctrl` 点选一切正常。
