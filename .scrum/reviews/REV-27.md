# REV-27：US-27 独立质量审查报告

- **Review ID**：`REV-27`
- **关联 Story**：`US-27`（Spec：[US-27.md](../specs/US-27.md)）
- **审查轮次**：`第 1 轮`
- **审查范围**：本次 `git diff` 实际涉及的业务与测试文件清单（已排除 Coordinator 看板状态跟踪 `.scrum/sprint-board.md` 与仓库既有的 `.gitignore` 变更）：
  - `src/photo_recycle/core/aircraft_focus.py`（新增）
  - `src/photo_recycle/core/focus_detector.py`（修改，+5 行）
  - `src/photo_recycle/ui/inspector_panel.py`（修改，+3/-2 行）
  - `tests/test_aircraft_focus.py`（新增）

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | 合成侧拍飞机图（左机头、右高耸垂尾、座舱/机身文字）由 `estimate_aircraft_view` 判为 `"side_left"`，`detect_aircraft_focus` 聚焦机头/座舱/前中段机身文字区，返回 `source == "aircraft_heuristic"` 与 `label in AIRCRAFT_PART_LABELS` | 单测 + diff 审阅 + 边界探测 | `PASS` | `tests/test_aircraft_focus.py::test_side_aircraft_identifies_nose_side_and_focuses_cockpit_or_livery` 通过；`aircraft_focus.py:L368-L410, L691-L812` 实现 PCA 垂尾/机头判向与前中段部位打分；同步通过 `focus_detector.py:L419-L422` 验证 `class_id == 4` 路由及小框回退；额外探测验证了镜像 `"side_right"` 及机头脱焦 >2.2× 切换 `"飞机垂尾"` 分支均准确生效 |
| AC-2 | 合成正面迎头飞机图（左右对称薄机翼 + 中央圆机身 + 暗色风挡窗）由 `estimate_aircraft_view` 判为 `"front"`，`detect_aircraft_focus` 精准聚焦中央风挡/座舱 | 单测 + diff 审阅 | `PASS` | `tests/test_aircraft_focus.py::test_front_aircraft_focuses_center_cockpit_window` 通过；`aircraft_focus.py:L330-L366` 校验 `|angle| <= 22°`、左右面积比 `0.72..1.38`、中段厚度比 `>= 1.45`；`L634-L654` 锁定中央风挡/座舱（`飞机座舱`/`机头舷窗`） |
| AC-3 | 合成尾部追尾战斗机图（高亮橙红加力尾焰紧邻高对比金属喷口），`detect_aircraft_focus` 识别尾部视角并锁定尾喷口（`label == "飞机尾喷口"`） | 单测 + diff 审阅 | `PASS` | `tests/test_aircraft_focus.py::test_rear_fighter_with_afterburner_focuses_exhaust_nozzle` 通过；`aircraft_focus.py:L212-L246, L324-L328, L656-L689` 检出加力尾焰 + 邻近暗色金属喷口并精确锚定喷口环 |
| AC-4 | 飞机框四角存在高锐度树枝/网格干扰时，`extract_aircraft_mask` 与 `detect_aircraft_focus` 屏蔽干扰并聚焦机身部位；`inspector_panel._focus_label_tier` 对全部 `AIRCRAFT_PART_LABELS` 返回 `3` | 单测 + diff 审阅 | `PASS` | `tests/test_aircraft_focus.py::test_aircraft_mask_rejects_sharp_background_clutter` 与 `test_inspector_focus_tier_treats_aircraft_parts_as_tier3_upgrade` 均通过；`aircraft_focus.py:L113-L209` 优先使用有效 `saliency_mask_roi`（占比 `0.03..0.95`、峰值 `>= 0.35`），否则基于边框中位 Lab 色差 + 中心加权/边框惩罚连通域屏蔽角落高锐度杂物并拒绝 `<3%`/`>96%` 掩码；`inspector_panel.py:L56` 将全部 6 个 `AIRCRAFT_PART_LABELS` 纳入 Tier 3 |
| AC-5 | `tests/test_aircraft_focus.py` 新增并通过 5 个指定测试函数 | 单测执行 + 源码核对 | `PASS` | 5 个指定函数名与 Spec 完全一致且全部 `PASSED`（见第 2 节） |
| AC-6 | 验收命令全部通过（退出码 0），且代码/测试 `git diff` 仅包含 4 个计划文件 | 实测执行 + `git status`/`git diff` 审阅 | `PASS` | 验收命令退出码 `0`（`24 passed`）；代码/测试改动严格限定于 4 个计划文件，无 `.onnx` 追踪/暂存文件，无循环导入 |

## 2. 自动化测试执行记录

```powershell
# 实际执行的 Spec 验收命令（PowerShell 5.1）
uv run --no-sync --python 3.12 pytest tests/test_aircraft_focus.py tests/test_focus_detector.py tests/test_saliency.py -v
```

- **退出码**：`0`
- **测试统计**：`24 passed, 0 failed, 0 skipped`（耗时 `4.06s`）
  - `tests/test_aircraft_focus.py`：`5 passed`
  - `tests/test_focus_detector.py`：`14 passed`（既有焦点级联与 Inspector 精修逻辑零回归）
  - `tests/test_saliency.py`：`5 passed`
- **补充回归验证**：
  - 执行 `uv run --no-sync --python 3.12 pytest tests/test_animal_eye.py tests/test_vision_and_cv.py -v`，退出码 `0`（`12 passed`），确认非飞机类别（人眼、鸟眼、哺乳动物眼、显著性）零回归。
  - 执行只读 Python 边界探测脚本，验证 `side_right`、机头脱焦 >2.2× 自动切向 `飞机垂尾`、纯色平坦图/非法框/灰度/RGBA/越界 `saliency_mask_roi` 兜底均表现正常且无异常抛出。

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [x] **文件边界**：业务/测试变更严格限定于 `US-27`「计划改动文件清单」的 4 个文件（`src/photo_recycle/core/aircraft_focus.py`、`src/photo_recycle/core/focus_detector.py`、`src/photo_recycle/ui/inspector_panel.py`、`tests/test_aircraft_focus.py`）；`.scrum/sprint-board.md` 为 Coordinator 状态跟踪，`.gitignore` 为既有无关条目。
- [x] **禁止触碰**：`config.py`、`storage/database.py`、`core/yolo_detector.py`、`core/vision_ai.py`、`core/ai/saliency.py`、`ui/filter_bar.py`、`ui/main_window.py`、`ui/inspect_dialog.py`、`pyproject.toml`、`uv.lock` 均 100% 未修改；无 `.onnx` 文件被追踪或暂存。
- [x] **无顺手重构**：`focus_detector.py` 仅在 Tier 2 `primary.class_id == AIRPLANE_CLASS_ID` 处新增 4 行路由与 1 行导入；`inspector_panel.py` 仅新增导入与 Tier 3 条件及 docstring 说明，无无关重构。
- [x] **跨平台隔离**：4 个文件均无任何 `sys.platform` 分支，100% 属于第 1 层跨平台共享代码；所有新/改文件顶部包含 `from __future__ import annotations` 与完整 PEP 604 类型注解，模块间无循环导入。
- [x] **Gate 2 合规**：零新增第三方依赖、零新增模型下载、未改 SQLite Schema 与便携索引语义。
- [x] **错误处理**：`aircraft_focus.py` 对空图/小框（`<48px`）/非法框/平坦图/越界掩码均安全返回 `None` 并由 `focus_detector.py` 无缝回退至 `refine_focus_in_box`（`source="yolo", label="飞机"`）；`_try_loaded_saliency_mask` 仅检查已加载 `_session` 且完整捕获异常，绝不阻塞或触发意外加载。

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Minor` | `tests/test_aircraft_focus.py` | 5 个指定单测已完整覆盖 AC-1~AC-5，但未显式覆盖 `"side_right"` 镜像朝向及「侧拍机头脱焦 >2.2× 切换垂尾/尾喷口」两个内部启发式分支（本次 QA 已通过独立探测脚本验证两分支工作正常） | 非阻塞；可在后续 Story（如 `US-28` 联调回退）或空闲时顺带补充断言以进一步锁死回归 |

*(无 `Blocker` 或 `Major` 缺陷。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS`
- **看板流转**：
  - `US-27: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭；或按 `/teamwork` 策略本地提交后推进后续 `US-28`）
- **给 PO 的人工验证建议（若 PASS）**：
  - 找 2–3 张真实航空摄影样片（侧拍客机、正面迎头客机/战机、带加力尾焰追尾战机），在图库中选中后打开右侧 `Inspector` 100% 焦点检视框，确认焦点标签由粗粒度 `飞机` 精准升级为 `飞机座舱` / `机身文字` / `机头舷窗` / `飞机尾喷口` 等 Tier 3 部位标签且未漂移至天空或地面干扰物。
