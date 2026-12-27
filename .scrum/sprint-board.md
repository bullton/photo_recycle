# PhotoRecycle Sprint 任务看板（Sprint Board）

> **当前阶段**：**Sprint 7（v0.4.0 划图与浏览性能大跃升）** 全部 4 项已完成独立 QA 并本地提交，停在 **里程碑级 Gate 4（待 PO 验收）**：`US-33`（`13083c2`）──▶ `US-34`（`a4c3acc`）──▶ `US-35`（`aee1817`）──▶ `US-36`（`PO Acceptance`）
> **参考规划文档**：[V0_4_0_PLAN.md](../docs/V0_4_0_PLAN.md)（v0.4.0 性能总规划）、[V0_3_0_PLAN.md](../docs/V0_3_0_PLAN.md)（v0.3.0 总规划）、[WINDOWS_ADAPTATION_PLAN.md](../docs/WINDOWS_ADAPTATION_PLAN.md)（M0–M5 全部完成）、[PRODUCT_ROADMAP.md](../docs/PRODUCT_ROADMAP.md)  
> **流程规范真相源**：[rules.md](rules.md)

---

## 一、状态流转说明

```text
Backlog ──(Tech Lead 写 Spec)──▶ Spec Ready ──[Gate 1: PO 确认]──▶ In Progress
                                                                      │   ▲
                                                      (Developer 自测)│   │(CHANGES_REQUESTED，
                                                                      ▼   │ 连续 2 次触发 Gate 3)
Done ◀──[Gate 4: PO 验收关闭]── PO Acceptance ◀──(QA PASS)────── Review
```

| 状态 | 含义 | 准入条件 |
| :--- | :--- | :--- |
| `Backlog` | 待规划需求 | PO 已提出，尚未拆解 Spec |
| `Spec Ready` | Spec 已就绪 | Tech Lead 已生成 `.scrum/specs/US-XX.md`（停在 **Gate 1** 等 PO 确认） |
| `In Progress` | 开发中 | PO 已确认 Spec，或 QA 打回返工 |
| `Review` | 待独立审查 | Developer 已完成编码、列出改动清单并通过自测 |
| `PO Acceptance` | 待 PO 验收 | QA 已出具 `.scrum/reviews/REV-XX.md` 且结论为 `PASS`（停在 **Gate 4**） |
| `Done` | 已关闭 | PO 确认验收通过 |

---

## 二、Sprint 1 任务表（M0–M1 Windows 基础适配与文件系统加固）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-01` | 修复跨平台卷检测 Bug 并打通 Windows 全量 pytest 基线 | P0 | Done (PO Accepted) | `Done` | 0 | [US-01.md](specs/US-01.md) | [REV-01.md](reviews/REV-01.md) | 对应 `W0-1`；依赖：无；2 文件 |
| `US-02` | 新增 Windows 开发环境初始化与启动脚本 | P1 | Done (PO Accepted) | `Done` | 0 | [US-02.md](specs/US-02.md) | [REV-02.md](reviews/REV-02.md) | 对应 `W0-2`；依赖：`US-01`；2 文件 |
| `US-03` | 新增 Windows 路径规范化、长路径与安全文件操作工具 `core/win_fs.py` | P0 | Done (PO Accepted) | `Done` | 0 | [US-03.md](specs/US-03.md) | [REV-03.md](reviews/REV-03.md) | 对应 `W1-1`；依赖：`US-01`；2 文件 |
| `US-04` | 增强 Windows 卷检测（可移动盘/真实FS）与系统目录忽略规则 | P0 | Done (PO Accepted) | `Done` | 0 | [US-04.md](specs/US-04.md) | [REV-04.md](reviews/REV-04.md) | 对应 `W1-2`；依赖：`US-03`；2 文件 |
| `US-05` | 接入长路径与 WinError 32/5 重试到删除/解码/缓存/便携索引 | P0 | Done (PO Accepted) | `Done` | 2 | [US-05.md](specs/US-05.md) | [REV-05.md](reviews/REV-05.md) | 对应 `W1-3`；QA `PASS`（`22 passed`），PO 已验收关闭 |
| `US-06` | 修复 `config.py` 只读降级与数据库/便携索引路径大小写边界 | P0 | Done (PO Accepted) | `Done` | 0 | [US-06.md](specs/US-06.md) | [REV-06.md](reviews/REV-06.md) | 对应 `W1-4`；QA `PASS`（验收 `22 passed` / 全量 `62 passed`），PO 已验收关闭 |

### 推荐执行依赖链
```text
US-01 (W0-1) ──┬──▶ US-02 (W0-2)
               └──▶ US-03 (W1-1) ──┬──▶ US-04 (W1-2)
                                   └──▶ US-05 (W1-3) ──▶ US-06 (W1-4)
```

---

## 二（续）、Sprint 2 任务表（M2 Windows UI 视觉、高 DPI 与原生桌面集成）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-07` | 新增 Windows 原生适配层 `ui/win_native.py`（暗色标题栏/资源管理器定位/平台文案） | P0 | Done (PO Accepted) | `Done` | 0 | [US-07.md](specs/US-07.md) | [REV-07.md](reviews/REV-07.md) | 对应 `W2-1`；QA `PASS`（`3 passed`），PO 已验收关闭 |
| `US-08` | 切换 Windows `Fusion` 深色风格、补全 QSS/字体栈并挂接暗色标题栏 | P0 | Done (PO Accepted) | `Done` | 0 | [US-08.md](specs/US-08.md) | [REV-08.md](reviews/REV-08.md) | 对应 `W2-2`；QA `PASS`（`7 passed` / 全量 `67 passed`），PO 已验收关闭 |
| `US-09` | 修复 Windows 96 DPI 卡片字体溢出、Emoji 兼容与平台快捷键/术语统一 | P0 | Done (PO Accepted) | `Done` | 0 | [US-09.md](specs/US-09.md) | [REV-09.md](reviews/REV-09.md) | 对应 `W2-3`；QA `PASS`（`10 passed`），PO 已验收关闭 |
| `US-10` | Windows 桌面原生集成（右键资源管理器定位/复制路径/拖放打开/清理前释放句柄） | P1 | Done (PO Accepted) | `Done` | 0 | [US-10.md](specs/US-10.md) | [REV-10.md](reviews/REV-10.md) | 对应 `W2-4`；QA `PASS`（验收 `15 passed` / 全量 `72 passed`），PO 已验收关闭 |

### Sprint 2 串行执行依赖链
```text
US-07 (W2-1) ──▶ US-08 (W2-2) ──▶ US-09 (W2-3) ──▶ US-10 (W2-4)
```
*(四项共用 `tests/test_win_ui.py` 及 `main_window.py` / `delete_dialog.py` / `compare_dialog.py` / `folder_tree.py`，须严格串行。)*

---

## 二（续2）、Sprint 3 任务表（M3 ONNX GPU 加速与下载 + M4 跨平台人像 AI 补齐）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-11` | ONNX Runtime Windows GPU（CUDA/DirectML）自动路由与中文路径安全加载 | P1 | Done (PO Accepted) | `Done` | 0 | [US-11.md](specs/US-11.md) | [REV-11.md](reviews/REV-11.md) | 对应 `W3-1`；依赖：`US-03`；5 文件；**含 Gate 2 可选依赖**；QA `PASS`（验收 `9 passed`），PO 已验收关闭 |
| `US-12` | YOLO 模型下载加固（超时/镜像回退）与 UI 模型状态/一键下载入口 | P1 | Done (PO Accepted) | `Done` | 1 | [US-12.md](specs/US-12.md) | [REV-12.md](reviews/REV-12.md) | 对应 `W3-2`；第 2 轮复核 D-1/D-2 已闭环（`4f873c7`，聚合回归 `37 passed`），PO 已验收关闭 |
| `US-13` | 抽象 `core/ai/base.py` 统一 `AIBackend` 接口并无损迁移 Apple Vision | P1 | Done (PO Accepted) | `Done` | 0 | [US-13.md](specs/US-13.md) | [REV-13.md](reviews/REV-13.md) | 对应 `W4-1`；依赖：`US-11`；6 小文件；QA `PASS`（聚合回归 `37 passed`），PO 已验收关闭 |
| `US-14` | 实现 Windows 跨平台人脸/人眼焦点后端 `core/ai/onnx_face.py` 与 UI 切换 | P1 | Done (PO Accepted) | `Done` | 1 | [US-14.md](specs/US-14.md) | [REV-14.md](reviews/REV-14.md) | 对应 `W4-2`；依赖：`US-12`, `US-13`；5 文件；零新依赖；第 2 轮复核 Minor D-1/D-2 已闭环（`4f873c7`，聚合回归 `37 passed`），PO 已验收关闭 |
| `US-15` | 支持用户强制重新分析指定文件夹（忽略未变更缓存并保留审阅标记） | P1 | Done (PO Accepted) | `Done` | 1 | [US-15.md](specs/US-15.md) | [REV-15.md](reviews/REV-15.md) | 跨平台共用（Layer 1）；5 文件；无 Gate 2 变更；第 2 轮复核 D-1~D-5 全部闭环（`cef1e5f`，聚合回归 `37 passed`），PO 已验收关闭 |

### Sprint 3 推荐串行执行依赖链
```text
US-11 (W3-1) ──▶ US-12 (W3-2) ──▶ US-13 (W4-1) ──▶ US-14 (W4-2)
```
*(提示：`US-12` 与 `US-13` 代码文件零重叠，也可并行；`US-11`→`US-12`→`US-14` 共用 `config.py`/`filter_bar.py`/`core/ai/__init__.py`，串行最稳。)*

---

## 二（续3）、M5 前聚焦体验增强（Eye-AF & 通用主体合焦）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-16` | 增强人眼远景聚焦、YuNet 一键下载与通用主体合焦平面 100% 定位 | P1 | Done (PO Accepted) | `Done` | 0 | [US-16.md](specs/US-16.md) | [REV-16.md](reviews/REV-16.md) | 跨平台共用（Layer 1）；5 文件；零新依赖、无 Gate 2 变更；独立 QA `PASS`（`36 passed`），PO 已验收关闭 |
| `US-17` | 接入鸟眼（CUB-200）与常见动物眼（RTMPose AP-10K）专用 ONNX 识别引擎 | P1 | Done (PO Accepted) | `Done` | 0 | [US-17.md](specs/US-17.md) | [REV-17.md](reviews/REV-17.md) | 跨平台共用（Layer 1）；6 小文件；依赖：`US-16`；独立 QA `PASS`（`36 passed`），PO 已验收关闭 |

### 串行执行依赖链
```text
US-16 (人眼 + 通用主体合焦) ──▶ US-17 (鸟眼 + 动物眼 ONNX)
```
*(两者共用 `focus_detector.py` / `filter_bar.py` / `main_window.py`，须严格串行。)*

---

## 二（续4）、体验缺陷修复（照片网格点击误触发框选）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-18` | 修复照片网格点击图片时误触发橡皮筋框选 | P1 | Done (PO Accepted) | `Done` | 0 | [US-18.md](specs/US-18.md) | [REV-18.md](reviews/REV-18.md) | 跨平台共用（`photo_grid.py`）；2 文件；无 Gate 2 变更；仅禁用照片网格框选，保留 Shift/Cmd 多选与键盘选择；QA `PASS`（`3 passed`），PO 已验收关闭 |

**已知问题（与本 Story 无关，建议另立 Story）**：`tests/test_scanner_db.py::test_scanner_incremental_and_live_threshold_recompute` 与 `tests/test_rating.py::test_scanner_rating_sync_burst_priority_and_keep_protection` 在当前 `HEAD` 稳定失败（暂存 `US-18` 改动后复跑仍失败），涉及连拍聚类/星级优选，需单独排查。

---

## 二（续5）、连拍双图锁定选图体验增强

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-19` | 双图锁定对比（单调进度、切锁自动标删与当前排序列表直达选图） | P1 | Done (PO Accepted) | `Done` | 2 | [US-19.md](specs/US-19.md) | [REV-19.md](reviews/REV-19.md) | 跨平台共用（Layer 1）；5 文件；第 3 轮 QA `PASS`（`8 passed`），含加载状态保持与 `[键1]`/`[键2]` 统一，PO 已验收关闭 |
| `US-20` | 双击照片弹出独立检视窗口（超大 100% 焦点框、多布局切换与各窗格自由调大小） | P1 | Done (PO Accepted) | `Done` | 1 | [US-20.md](specs/US-20.md) | [REV-20.md](reviews/REV-20.md) | 跨平台共用（Layer 1）；4 文件；第 2 轮 QA `PASS`（`14 passed`），PO 已验收关闭 |
| `US-21` | 实现跨主流软件兼容的星级元数据写入引擎 `core/rating_writer.py`（XMP 旁车 + JPEG 无损内嵌 XMP） | P1 | Done (PO Accepted) | `Done` | 1 | [US-21.md](specs/US-21.md) | [REV-21.md](reviews/REV-21.md) | 跨平台共用（Layer 1/2）；3 文件；第 2 轮 QA `PASS`（`29 passed`），PO 已验收关闭 |
| `US-22` | UI 接入星级编辑（检查器/独立检视窗/双图对比窗鼠标点选 + 0–5 快捷键 + 右键批量打星） | P1 | Done (PO Accepted) | `Done` | 1 | [US-22.md](specs/US-22.md) | [REV-22.md](reviews/REV-22.md) | 跨平台共用（Layer 1）；6 文件；第 2 轮 QA `PASS`（`34 passed`）+ QSS 零警告修复，PO 已验收关闭 |

---

## 二（续6）、Sprint 4 任务表（v0.3.0 物体识别率与精准合焦全面升级）

> 总规划文档：[V0_3_0_PLAN.md](../docs/V0_3_0_PLAN.md)（全部 Layer 1 跨平台共享、零新增 Python 依赖、无 Gate 2 高风险变更）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-23` | 主体排序引入合焦锐度加权、Top-K 眼部顺延与漏检局部二次检测 | P0 | Done (PO Accepted) | `Done` | 0 | [US-23.md](specs/US-23.md) | [REV-23.md](reviews/REV-23.md) | v0.3.0 Step 1；3 文件；第 1 轮 QA `PASS`（`25 passed`，零缺陷），PO 已实机验收关闭 |
| `US-24` | 接入 `U²-Net-P` 深度显著性前景分割与像素级掩码合焦（整理模型管理行） | P0 | Done (PO Accepted) | `Done` | 0 | [US-24.md](specs/US-24.md) | [REV-24.md](reviews/REV-24.md) | v0.3.0 Step 2；6 小文件；第 1 轮 QA `PASS`（`32 passed`，0 Blocker/0 Major），PO 已实机验收关闭 |
| `US-25` | 支持物体检测模型三档切换（`YOLOv8n` / `YOLO11s` / `YOLO11m`）与自动回退 | P1 | Done (PO Accepted) | `Done` | 0 | [US-25.md](specs/US-25.md) | [REV-25.md](reviews/REV-25.md) | v0.3.0 Step 3；5 文件；第 1 轮 QA `PASS`（`33 passed`，0 Blocker/0 Major），PO 已实机验收关闭 |
| `US-26` | Inspector/独立检视窗全分辨率原图二次焦点精修与 `v0.3.0` 版本收官 | P1 | Done (PO Accepted) | `Done` | 0 | [US-26.md](specs/US-26.md) | [REV-26.md](reviews/REV-26.md) | v0.3.0 Step 4；5 文件；第 1 轮 QA `PASS`（`37 passed` + `test_inspect_dialog` `3 passed`），已同步 `__version__`/`CHANGELOG.md`/OpenCV5 静音，PO 已实机验收关闭 |

### Sprint 4（v0.3.0）严格串行执行依赖链
```text
US-23 (锐度排序 + Top-3 + 2×局部复检) ──▶ US-24 (U²-Net-P 深度前景 + 模型行) ──▶ US-25 (YOLO 三档切换) ──▶ US-26 (原图二次精修 + v0.3.0 收官)
```
*(四项共用 `focus_detector.py` / `yolo_detector.py` / `filter_bar.py` / `main_window.py` / `tests/test_focus_detector.py`，须严格串行。)*

---

## 二（续7）、Sprint 5 任务表（v0.3.1 航空摄影飞机焦点深度优化：方案 A + 方案 B）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-27` | 方案 A — 飞机轮廓掩码与航空几何姿态部位焦点引擎（零新模型） | P0 | Done (PO Accepted) | `Done` | 0 | [US-27.md](specs/US-27.md) | [REV-27.md](reviews/REV-27.md) | v0.3.1 Step 1；4 文件；第 1 轮 QA `PASS`（`24 passed`，0 Blocker/0 Major），PO 已验收关闭 |
| `US-28` | 方案 B 核心 — `YOLO-World-s` 航空部件 ONNX 推理器与 6KB 固化 CLIP 提示词向量 | P1 | Done (PO Accepted) | `Done` | 0 | [US-28.md](specs/US-28.md) | [REV-28.md](reviews/REV-28.md) | v0.3.1 Step 2；5 文件；第 1 轮 QA `PASS`（`34 passed`，6KB 真实 CLIP 向量已核验，0 Blocker/0 Major），PO 已验收关闭 |
| `US-29` | 飞机部位模型 UI 一键下载入口与 `v0.3.1` 版本收官 | P1 | Done (PO Accepted) | `Done` | 0 | [US-29.md](specs/US-29.md) | [REV-29.md](reviews/REV-29.md) | v0.3.1 Step 3；6 小文件；第 1 轮 QA `PASS`（`48 passed` + `test_version` `1 passed`，零缺陷），PO 已验收关闭 |

### Sprint 5（v0.3.1）严格串行执行依赖链
```text
US-27 (方案 A: 轮廓掩码 + PCA 姿态 + 部位特征 + Tier 3) ──▶ US-28 (方案 B: YOLO-World-s ONNX + 6KB CLIP 向量) ──▶ US-29 (UI 一键下载 + v0.3.1 发布收官)
```
*(三项共用 `core/aircraft_focus.py` 与 `tests/test_aircraft_focus.py`，须严格串行。)*

---

## 二（续8）、发布后缺陷修复（macOS CoreML 推理报错）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-30` | 修复飞机部位 `YOLO-World` 在 macOS CoreML 推理报错并回退可用后端 | P1 | Done (PO Accepted) | `Done` | 0 | [US-30.md](specs/US-30.md) | [REV-30.md](reviews/REV-30.md) | 4 文件；新增可选 `excluded_providers`，仅飞机部位模型跳过 CoreML；QA `PASS`（`27 passed`），PO 已验收关闭 |

---

## 二（续9）、Sprint 6 任务表（M5 Windows 便携打包与文档收尾）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-31` | Windows PyInstaller `--onedir` 打包规范、frozen 资源路径修复与一键构建脚本 | P1 | Done (PO Accepted) | `Done` | 0 | [US-31.md](specs/US-31.md) | [REV-31.md](reviews/REV-31.md) | 对应 `W5-1`（方案 A）；6 文件；第 1 轮 QA `PASS`（`20 passed` + 实机产出 `v0.3.2` 便携 ZIP），PO 已验收关闭 |
| `US-32` | 完善 Windows 打包发布文档、环境脚本收尾与全量回归核验 | P2 | Done (PO Accepted) | `Done` | 0 | [US-32.md](specs/US-32.md) | [REV-32.md](reviews/REV-32.md) | 对应 `W5-2`；3 文件；第 1 轮 QA `PASS`（AST 0 错 + 全量 `157 passed`），PO 已验收关闭 |

### Sprint 6（M5）严格串行执行依赖链
```text
US-31 (W5-1: frozen 路径修复 + PyInstaller .spec + build_windows.ps1) ──▶ US-32 (W5-2: README/脚本收尾 + 全量回归)
```

---

## 二（续10）、Sprint 7 任务表（v0.4.0 划图与浏览性能大跃升）

> 总规划文档：[V0_4_0_PLAN.md](../docs/V0_4_0_PLAN.md)（全部 Layer 1 跨平台共享、零新增 Python 依赖、无 Gate 2 高风险变更）

| Story ID | 标题 | 优先级 | 负责角色 | 状态 | 返工次数 | Spec | Review | 备注 |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `US-33` | 焦点精修按需触发（默认零实时 AI）、单图/检视窗「精修焦点」按钮与切图解码减负 | P0 | PO (auto-committed) | `PO Acceptance` | 0 | [US-33.md](specs/US-33.md) | [REV-33.md](reviews/REV-33.md) | v0.4.0 Step 1；6 文件；第 1 轮 QA `PASS`（`21 passed` + 附加 `29 passed`，零缺陷），已本地 `auto-committed` 待 Gate 4 |
| `US-34` | 跨窗口共享全分辨率有界 LRU 缓存与方向感知预读（Lookahead） | P0 | PO (auto-committed) | `PO Acceptance` | 1 | [US-34.md](specs/US-34.md) | [REV-34.md](reviews/REV-34.md) | v0.4.0 Step 2；5 文件；第 2 轮独立 QA `PASS`（D-1/D-2 全部闭环，`26 passed`，零缺陷），已本地 `auto-committed` 待 Gate 4 |
| `US-35` | 照片网格 60FPS 滚动与缩略图双池引擎重构 | P0 | PO (auto-committed) | `PO Acceptance` | 1 | [US-35.md](specs/US-35.md) | [REV-35.md](reviews/REV-35.md) | v0.4.0 Step 3；5 文件；第 2 轮独立 QA `PASS`（D-1/D-2 全部闭环，核心 `11 passed` / 含 `test_win_ui` `19 passed`，零缺陷），已本地 `auto-committed` 待 Gate 4 |
| `US-36` | 双图对比窗深度性能优化、左右「精修焦点」按钮与 `v0.4.0` 发布收官 | P1 | PO (auto-committed) | `PO Acceptance` | 0 | [US-36.md](specs/US-36.md) | [REV-36.md](reviews/REV-36.md) | v0.4.0 Step 4；7 文件；第 1 轮独立 QA `PASS`（专项 `41 passed` / 全量 `174 passed`，0 Blocker / 0 Major），已本地 `auto-committed` 待 Gate 4 |

### Sprint 7（v0.4.0）严格串行执行依赖链
```text
US-33 (默认零实时AI + 单图/检视窗精修按钮) ──▶ US-34 (共享全分辨率缓存 + 方向预读) ──▶ US-35 (网格 60FPS 双池滚动) ──▶ US-36 (双图对比窗优化 + 左右精修按钮 + v0.4.0)
```
*(四项涉及 `inspector_panel.py` / `inspect_dialog.py` / `compare_dialog.py` / `main_window.py`，须严格串行。)*

---

## 三、阻塞项与停顿门记录（Blockers & Stop Gates）

| 日期 | 门禁 / 阻塞编号 | 关联 Story | 描述 | 状态 |
| :---: | :---: | :---: | :--- | :---: |
| 2026-12-19 | **Gate 0** | - | `.scrum/` 初始化确认；PO 已下发指令导入 M0–M1。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 1** | `US-01`~`US-06` | PO 已确认（`.scrum/` 纳入 Git，用于 Mac/Windows 多机协同，按顺序从 `US-01` 启动）。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4** | `US-01` | `US-01` 已通过独立 QA 审查（[REV-01.md](reviews/REV-01.md): `PASS`，`44 passed`），PO 已验收关闭。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4** | `US-02`, `US-03` | `US-02`（[REV-02.md](reviews/REV-02.md): `PASS`）与 `US-03`（[REV-03.md](reviews/REV-03.md): `PASS`）均通过独立 QA 审查（全量 `50 passed`），PO 已验收关闭。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4** | `US-04` | `US-04` 已通过第 2 轮独立 QA 审查（[REV-04.md](reviews/REV-04.md): `PASS`，`14 passed`），PO 已验收关闭。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 3** | `US-05` | `US-05` 连续 2 轮 QA 为 `CHANGES_REQUESTED`（[REV-05.md](reviews/REV-05.md)）；仅剩 D-5（`ctypes.c_long` → `ctypes.c_int32`），PO 已批准定点修复并继续串行推进 `US-06`。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4（里程碑）** | `US-05`, `US-06` | Sprint 1 剩余批次全部完成独立 QA 审查（[REV-05.md](reviews/REV-05.md): `PASS`；[REV-06.md](reviews/REV-06.md): `PASS`，全量 `62 passed`），PO 已验收关闭（Sprint 1 / M0–M1 收官）。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 1（Sprint 2）** | `US-07`~`US-10` | PO 已确认 Sprint 2（M2）全部 4 份 Spec，批准按 `/teamwork` 串行自动推进至里程碑 Gate 4。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4（Sprint 2 里程碑）** | `US-07`~`US-10` | Sprint 2（M2）全部 4 项 Story 均一次通过独立 QA 审查（[REV-07.md](reviews/REV-07.md)~[REV-10.md](reviews/REV-10.md) 全部 `PASS`，全量回归 `72 passed`），PO 已验收关闭并推送至 `origin/main`。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 1 + Gate 2（Sprint 3）** | `US-11`~`US-14` | PO 已确认 `US-11`~`US-14` 全部 4 份 Spec，并批准 **`US-11`** 在 `pyproject.toml` 新增 Windows 可选依赖组（`win-dml` / `win-cuda`，带 `sys_platform == 'win32'` marker，不影响默认 `uv sync` 与 macOS）。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4** | `US-11` | `US-11` 已通过第 1 轮独立 QA 审查（[REV-11.md](reviews/REV-11.md): `PASS`，`9 passed`），PO 已验收关闭。 | ✅ 已关闭 |
| 2026-12-19 | **QA 复核（Sprint 3 整批）** | `US-12` | 第 1 轮独立 QA 为 `CHANGES_REQUESTED`（[REV-12.md](reviews/REV-12.md)）：`Major` D-1 下载到默认模型路径未重置 `_DEFAULT_DETECTOR`；已打回 `In Progress`（返工 1/2）。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4（待 PO）** | `US-13` | 独立 QA 为 `PASS`（[REV-13.md](reviews/REV-13.md)）；等待 PO 验收，建议 Sprint 3 整批复核后关闭。 | ✅ 已关闭 |
| 2026-12-19 | **缺陷修复** | `US-12`, `US-14` | 按 REV-12/REV-14 缺陷清单完成修复：US-12 D-1 显式默认路径下载后重置 `_DEFAULT_DETECTOR`、D-2 关闭时延长等待并告警；US-14 D-1 路由注册改用单例、D-2 `is_available()` 校验 detector 可创建；新增回归测试，聚合验收 `27 passed`（全量仅既有剪贴板环境问题失败）。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 1（增补 Story）** | `US-15` | PO 已确认 `US-15.md` 并批准优先插入开发（基于当前已含 `US-12`/`US-14` 代码的 `HEAD`，不产生冲突），以支持对已扫目录强制重算并验证 AI 效果。 | ✅ 已关闭 |
| 2026-12-19 | **QA 复核（Sprint 3 增补）** | `US-15` | 第 1 轮独立 QA 为 `CHANGES_REQUESTED`（[REV-15.md](reviews/REV-15.md)）：`Major` D-1 非递归“强制重新分析当前文件夹”被 `start_batch_scan` 按递归执行；已打回 `In Progress`（返工 1/2）。 | ✅ 已关闭 |
| 2026-12-19 | **缺陷修复** | `US-15` | 按 REV-15 清单完成修复：D-1 移除 `force` 对 `recursive=None` 的递归强制；D-2 无目标时调用 `_on_browse_dir()`；D-3 强制扫描状态显示“正在强制重新分析”；D-4 测试名对齐 AC-4；D-5 FilterBar 入口遵循 `include_subdirs()`；回归验收 `10 passed`。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 4（Sprint 3 里程碑 + US-15）** | `US-12`~`US-15` | `US-12`/`US-14`/`US-15` 缺陷修复全部核验通过，与 `US-13` 一并完成聚合回归（`37 passed`），PO 已确认验收关闭（Sprint 3 M3/M4 + US-15 收官）。 | ✅ 已关闭 |
| 2026-12-19 | **Gate 1（M5 前增补）** | `US-16`, `US-17` | PO 已确认并批准 `US-16`、`US-17` 串行执行（模型均仅运行期按需下载，不打进仓库/安装包）。 | ✅ 已关闭 |
| 2026-12-20 | **QA 复核（M5 前增补）** | `US-16` | 第 1 轮独立 QA 为 `PASS`（[REV-16.md](reviews/REV-16.md)，验收命令 `36 passed`，5 文件边界/零新依赖/无 Schema 变更合规），仅 1 条非阻塞 Minor（D-1 YuNet 原子替换后 `.tmp` 兜底清理建议）。 | ✅ 已关闭 |
| 2026-12-20 | **QA 复核（M5 前增补）** | `US-17` | 第 1 轮独立 QA 为 `PASS`（[REV-17.md](reviews/REV-17.md)，验收命令 `36 passed`，6 文件边界/零新依赖/ZIP 防穿越合规），仅 1 条非阻塞 Minor（D-1 鸟眼下载 `.tmp` 兜底清理建议）。 | ✅ 已关闭 |
| 2026-12-20 | **Gate 4（M5 前增补收官）** | `US-16`, `US-17` | `US-16`（[REV-16.md](reviews/REV-16.md): `PASS`）与 `US-17`（[REV-17.md](reviews/REV-17.md): `PASS`）均一次通过独立 QA（聚合回归 `36 passed`），PO 已确认验收关闭。 | ✅ 已关闭 |
| 2026-12-20 | **Gate 1（体验修复增补）** | `US-18` | PO 直接指派“点选图片误触发框选”缺陷，批准按 P1 立即修复并补齐流程文档。 | ✅ 已关闭 |
| 2026-12-20 | **QA 复核（体验修复）** | `US-18` | 第 1 轮独立审查为 `PASS`（[REV-18.md](reviews/REV-18.md)，验收 `3 passed`，2 文件边界/零依赖/无 Schema 变更合规）；全量 `97 passed, 2 failed`，两项失败经暂存改动复跑确认为 `HEAD` 既有问题，与本 Story 无关。 | ✅ 已关闭 |
| 2026-12-24 | **Gate 4** | `US-18` | `US-18` 已通过独立 QA 审查（[REV-18.md](reviews/REV-18.md): `PASS`，`3 passed`），PO 已确认验收关闭。 | ✅ 已关闭 |
| 2026-12-24 | **Gate 1（增补 Story）** | `US-19` | PO 已确认 [US-19.md](specs/US-19.md) 并批准按 `/teamwork` 团队流程实施（`L` 原地切锁保留原图 + `S` 晋升并切下一张双快捷流）。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 4（验收关闭）** | `US-19` | `US-19`（含单调进度、切锁自动标待删、0 选/单选按当前排序直达对比、加载保持既有标记状态与顶部徽章、`[键1]`/`[键2]` 统一）已通过独立 QA（[REV-19.md](reviews/REV-19.md): `PASS`，`8 passed`），PO 已验收关闭并推送。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 1（增补 Story）** | `US-20` | PO 增补「各布局子窗口均可自由调整大小」需求并推进实施；已更新 [US-20.md](specs/US-20.md) 纳入全窗格嵌套 `QSplitter` 自由缩放、按布局记忆与重置比例。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 4（待 PO）** | `US-20` | `US-20` 第 2 轮独立 QA 审查为 `PASS`（[REV-20.md](reviews/REV-20.md)，D-1/D-2 全部闭环，验收 `11 passed` / 含多选回归 `14 passed`，0 Blocker / 0 Major），已随 `v0.2.0` 里程碑验收关闭。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 1（增补 Story）** | `US-21`, `US-22` | PO 确认并要求除数字键外全部看图界面均支持鼠标点选星级；已更新 [US-22.md](specs/US-22.md) 覆盖检查器/独立检视窗/双图对比窗点选与右键菜单，批准串行自动执行 `US-21 → US-22`。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 4（里程碑验收）** | `US-20`, `US-21`, `US-22` | 独立多布局检视窗（`US-20`）与主流软件兼容星级编辑（`US-21` + `US-22`，含 QSS 零警告修复）全部通过独立 QA 审查（[REV-20.md](reviews/REV-20.md)~[REV-22.md](reviews/REV-22.md) 均为 `PASS`），PO 已验收关闭并随 `v0.2.0` 发布推送。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 1（v0.3.0 / Sprint 4）** | `US-23`~`US-26` | PO 已确认 v0.3.0 总规划（[V0_3_0_PLAN.md](../docs/V0_3_0_PLAN.md)）及 `US-23`~`US-26` 四份 Spec，批准交由外部开发窗口按 `US-23 → US-24 → US-25 → US-26` 严格串行推进。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 4（Sprint 4 / v0.3.0 里程碑）** | `US-23`~`US-26` | `US-23`~`US-26` 全部一次通过独立 QA（[REV-23.md](reviews/REV-23.md)~[REV-26.md](reviews/REV-26.md) 均为 `PASS`）并经 PO 实机验收关闭（小鸟识别效果显著提升）；同步完成 `__version__ = "0.3.0"`、`CHANGELOG.md`、`README.md` 与 OpenCV 5 `FaceDetectorYN` 启动告警静音修复。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 1（v0.3.1 / Sprint 5）** | `US-27`~`US-29` | PO 拍板采用路线 2（方案 A 轮廓几何 + 方案 B `YOLO-World-s` 固化 6KB CLIP 航空部位 ONNX），目标版本 `v0.3.1`，批准交由 `/teamwork` 串行推进 `US-27 → US-28 → US-29`。 | ✅ 已关闭 |
| 2026-12-27 | **Gate 4（Sprint 5 / v0.3.1 里程碑）** | `US-27`~`US-29` | `US-27`~`US-29` 全部第 1 轮一次通过独立 QA（[REV-27.md](reviews/REV-27.md)~[REV-29.md](reviews/REV-29.md) 均为 `PASS`，0 Blocker / 0 Major，真实 6KB CLIP 向量与零 `.onnx` 跟踪均已核验），PO 已实机验收关闭并推送 `v0.3.1`。 | ✅ 已关闭 |
| 2026-12-26 | **Gate 1（发布后缺陷修复）** | `US-30` | PO 上报 macOS 控制台 `CoreML ... error code: -1` 刷屏；复现定位为 `yolov8s-worldv2.onnx` 在 CoreML EP 推理必失败，批准按 P1 立即修复。 | ✅ 已关闭 |
| 2026-12-26 | **QA 复核（发布后缺陷修复）** | `US-30` | 第 1 轮独立审查 `PASS`（[REV-30.md](reviews/REV-30.md)，验收 `27 passed`；真机 CPU provider 推理正常、无 ORT 报错）；全量 `151 passed, 3 failed`，3 项失败经 stash 基线复跑确认与本 Story 无关。 | ✅ 已关闭 |
| 2026-12-27 | **Gate 4（验收关闭）** | `US-30` | PO 已实机验收关闭，macOS CoreML 推理报错问题闭环。 | ✅ 已关闭 |
| 2026-12-27 | **Gate 1（Sprint 6 / M5）** | `US-31`, `US-32` | PO 已确认 `US-31.md` 与 `US-32.md`（方案 A：Windows `--onedir` 便携包 + `-OrtBackend cpu\|dml` 开关，macOS 后续在 Mac 端单独打包），批准交由 `/teamwork` 严格串行推进 `US-31 → US-32`。 | ✅ 已关闭 |
| 2026-12-27 | **Gate 4（Sprint 6 / M5 里程碑）** | `US-31`, `US-32` | `US-31`（[REV-31.md](reviews/REV-31.md): `PASS`）与 `US-32`（[REV-32.md](reviews/REV-32.md): `PASS`）均一次通过独立 QA；叠加双图对齐焦点拖动保持与独立检视窗一键切换对比 PK 升级后推进至 `v0.3.2` 并完成真机打包，PO 已确认验收关闭。 | ✅ 已关闭 |
| 2026-12-27 | **Gate 1（Sprint 7 / v0.4.0）** | `US-33`~`US-36` | PO 已确认 `V0_4_0_PLAN.md` 及 `US-33`~`US-36` 四份 Spec（默认纯用扫描焦点零实时 AI + 三端手动「精修焦点」按钮 + 共享缓存/预读 + 60FPS 缩略图双池 + 增量胶片条），批准交由 `/teamwork` 严格串行推进 `US-33 → US-34 → US-35 → US-36`。 | ✅ 已关闭 |
| 2026-12-27 | **QA 复核（Sprint 7）** | `US-34` | 第 1 轮独立 QA 为 `CHANGES_REQUESTED`（[REV-34.md](reviews/REV-34.md)）：`Major` D-1 在途重叠邻图预读丢失、`Minor` D-2 删除前提前失效缓存；返工 1 次后第 2 轮独立 QA `PASS`（`26 passed`，0 缺陷）。 | ✅ 已关闭 |
| 2026-12-27 | **QA 复核（Sprint 7）** | `US-35` | 第 1 轮独立 QA 为 `CHANGES_REQUESTED`（[REV-35.md](reviews/REV-35.md)）：`Major` D-1 快慢任务异常保护漏口、`Minor` D-2 `QTimer.singleShot` 上下文绑定；返工 1 次后第 2 轮独立 QA `PASS`（核心 `11 passed`，0 缺陷）。 | ✅ 已关闭 |
| 2026-12-27 | **Gate 4（Sprint 7 / v0.4.0 里程碑）** | `US-33`~`US-36` | Sprint 7 全部 4 项 Story 均通过独立 QA 审查（[REV-33.md](reviews/REV-33.md)~[REV-36.md](reviews/REV-36.md) 全部 `PASS`，专项 `41 passed` / 全量 `174 passed`，版本号升级至 `v0.4.0`，`uv.lock` 未污染）并完成 4 次独立本地提交，停在里程碑 Gate 4 待 PO 实机验收与推送确认。 | ⏳ 待 PO 验收 |

---

## 四、后续候选需求池（Backlog）

- **M0–M1**：✅ 已完成（Sprint 1：`US-01` ~ `US-06` 全部 `Done`）
- **M2（UI/DPI/原生体验，P0/P1）**：✅ 已完成（Sprint 2：`US-07` ~ `US-10` 全部 `Done`）
- **M3（ONNX GPU 加速与下载，P1）**：✅ 已完成（Sprint 3：`US-11`、`US-12` 全部 `Done`）
- **M4（跨平台人像 AI 补齐，P1）**：✅ 已完成（Sprint 3：`US-13`、`US-14` 全部 `Done`）
- **US-15（强制重分析增补，P1）**：✅ 已完成（`Done`）
- **US-16（人眼远景 + YuNet 下载 + 通用主体合焦 100% 定位，P1）**：✅ 已完成（`Done`）
- **US-17（鸟眼 CUB-200 + 动物眼 RTMPose AP-10K 专用 ONNX，P1）**：✅ 已完成（`Done`）
- **US-18（照片网格点击误触发框选修复，P1）**：✅ 已完成（`Done`）
- **US-19（双图锁定连拍选图体验增强，P1）**：✅ 已完成（`Done`）
- **US-20（双击照片独立多布局自由缩放检视窗，P1）**：✅ 已完成（`Done`）
- **US-21 + US-22（跨主流软件 XMP/JPEG 无损星级编辑与全界面打星，P1）**：✅ 已完成（`Done`）
- **Sprint 4（v0.3.0 识别率与精准合焦升级：`US-23`~`US-26`，P0/P1）**：✅ 已完成（全部 `Done`，PO 实机验收通过）
- **Sprint 5（v0.3.1 航空摄影飞机焦点深度优化：`US-27`~`US-29`，P0/P1）**：✅ 已完成（全部 `Done`，PO 实机验收通过）
- **US-30（macOS CoreML 飞机部位推理报错修复，P1）**：✅ 已完成（`Done`，PO 实机验收通过）
- **已知问题（Mac 端待复现）**：`REV-18` 记录的 `test_scanner_db` / `test_rating` 各 1 项在 Windows 端实测通过（`2 passed`），保留给 Mac 端单独复现；另 `test_win_ui::test_dark_palette_and_fusion_style_applied` 在 macOS 会话下既有失败（stash 基线可复现），待独立排查
- **M5（Windows 便携打包与文档，Sprint 6：`US-31`~`US-32`，P1/P2）**：✅ 已完成（全部 `Done`，已产出 `v0.3.2` Windows 便携包）
- **Sprint 7（v0.4.0 划图与浏览性能大跃升：`US-33`~`US-36`，P0/P1）**：🚀 Gate 1 已确认，交由 `/teamwork` 串行实施
- **macOS 打包（`.app`/`.dmg`）**：📋 待后续在 Mac 机上单独规划执行
- **v0.4.0+ 延展候选**：轻量 MegaDetector v6（<60MB ONNX）生态全物种召回、相机 MakerNote 原生 AF 点解析
