# REV-30：US-30 独立质量审查报告

- **Review ID**：`REV-30`
- **关联 Story**：`US-30`（Spec：[US-30.md](../specs/US-30.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次实际涉及文件清单：
  - `src/photo_recycle/core/ai/ort_provider.py`
  - `src/photo_recycle/core/aircraft_focus.py`
  - `tests/test_ort_provider.py`
  - `tests/test_aircraft_focus.py`
  - `.scrum/specs/US-30.md`、`.scrum/reviews/REV-30.md`、`.scrum/sprint-board.md`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 默认仍选 CoreML；排除后不选 CoreML | 单测 | `PASS` | `test_select_ort_providers_priority_and_env_override`（默认含 CoreML）与 `test_select_ort_providers_skips_excluded_runtime_incompatible_provider` |
| AC-2 | env 显式请求被排除的 CoreML → CPU | 单测 | `PASS` | 同上用例，`coreml` + 排除 → `["CPUExecutionProvider"]` |
| AC-3 | 飞机部位模型真实运行 provider=CPU 且无 CoreML 报错 | 真机实测 | `PASS` | 直接加载 `data/models/yolov8s-worldv2.onnx`：`provider CPUExecutionProvider`，空图推理返回 `0 parts`，控制台无 ORT 报错；修复前同输入稳定触发 `error code: -1` |
| AC-4 | 验收命令通过 | 实测执行 | `PASS` | 见第 2 节，`27 passed`，退出码 `0` |

## 2. 自动化测试执行记录

```powershell
uv run --python 3.12 pytest tests/test_ort_provider.py tests/test_aircraft_focus.py -v
```

- **退出码**：`0`
- **测试统计**：`27 passed in 6.12s`

补充：全量 `uv run --python 3.12 pytest` 为 `151 passed, 3 failed`。三项失败（`test_rating`、`test_scanner_db` 与 Windows 主题 `test_win_ui::test_dark_palette_and_fusion_style_applied`）已用 `git stash` 暂存本次改动后复跑，均稳定复现，确认与 `US-30` 无关（既有环境/基线问题）。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：代码与测试改动完全落在计划清单内。
- [x] **禁止触碰**：未改动其它模型的 provider、未改 Schema、未新增依赖。
- [x] **无顺手重构**：仅新增可选参数与一处调用参数，无无关重写。
- [x] **跨平台隔离**：未新增平台专用 API；排除项仅在 macOS 生效，Windows/Linux 选择结果不变。
- [x] **Gate 2 合规**：新增参数向后兼容，公共 API 无破坏性变更。
- [x] **错误处理**：环境变量请求被排除时降级 CPU，不抛异常；模型缺失仍走既有降级路径。

## 4. 缺陷清单（Defects）

无缺陷。

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：`US-30: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 实机验收）
- **给 PO 的人工验证建议（若 PASS）**：
  - 重新扫描含飞机的照片，确认控制台不再出现 `CoreML ... error code: -1` 刷屏，且飞机部位（座舱/机头/尾喷口等）标签正常出现。
  - 如仍希望强制 CPU 复测，可设置 `PHOTO_RECYCLE_ORT_PROVIDER=cpu` 对比结果。
