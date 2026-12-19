# PhotoRecycle Sprint 任务看板（Sprint Board）

> **当前阶段**：Sprint 2（M2）— **里程碑级 Gate 4 待验收**（`US-07`~`US-10` 均已第 1 轮通过独立 QA 并本地 `auto-committed`，等待 PO 终验与 `git push`）  
> **参考规划文档**：[WINDOWS_ADAPTATION_PLAN.md](../docs/WINDOWS_ADAPTATION_PLAN.md)（M0–M1 已导入本 Sprint）、[PRODUCT_ROADMAP.md](../docs/PRODUCT_ROADMAP.md)  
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
| `US-07` | 新增 Windows 原生适配层 `ui/win_native.py`（暗色标题栏/资源管理器定位/平台文案） | P0 | PO (auto-committed) | `PO Acceptance` | 0 | [US-07.md](specs/US-07.md) | [REV-07.md](reviews/REV-07.md) | 对应 `W2-1`；QA `PASS`（`3 passed`），已本地 `auto-committed` 待 Gate 4 |
| `US-08` | 切换 Windows `Fusion` 深色风格、补全 QSS/字体栈并挂接暗色标题栏 | P0 | PO (auto-committed) | `PO Acceptance` | 0 | [US-08.md](specs/US-08.md) | [REV-08.md](reviews/REV-08.md) | 对应 `W2-2`；QA `PASS`（`7 passed` / 全量 `67 passed`），已本地 `auto-committed` 待 Gate 4 |
| `US-09` | 修复 Windows 96 DPI 卡片字体溢出、Emoji 兼容与平台快捷键/术语统一 | P0 | PO (auto-committed) | `PO Acceptance` | 0 | [US-09.md](specs/US-09.md) | [REV-09.md](reviews/REV-09.md) | 对应 `W2-3`；QA `PASS`（`10 passed`），已本地 `auto-committed` 待 Gate 4 |
| `US-10` | Windows 桌面原生集成（右键资源管理器定位/复制路径/拖放打开/清理前释放句柄） | P1 | PO (auto-committed) | `PO Acceptance` | 0 | [US-10.md](specs/US-10.md) | [REV-10.md](reviews/REV-10.md) | 对应 `W2-4`；QA `PASS`（验收 `15 passed` / 全量 `72 passed`），已本地 `auto-committed` 待 Gate 4 |

### Sprint 2 串行执行依赖链
```text
US-07 (W2-1) ──▶ US-08 (W2-2) ──▶ US-09 (W2-3) ──▶ US-10 (W2-4)
```
*(四项共用 `tests/test_win_ui.py` 及 `main_window.py` / `delete_dialog.py` / `compare_dialog.py` / `folder_tree.py`，须严格串行。)*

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
| 2026-12-19 | **Gate 4（Sprint 2 里程碑）** | `US-07`~`US-10` | Sprint 2（M2）全部 4 项 Story 均一次通过独立 QA 审查（[REV-07.md](reviews/REV-07.md)~[REV-10.md](reviews/REV-10.md) 全部 `PASS`，全量回归 `72 passed`）并已分别创建本地 commit（未 push），停在里程碑 Gate 4 等待 PO 终验与推送。 | ⏸️ 等待 PO 验收 |

---

## 四、后续候选需求池（Backlog）

- **M0–M1**：✅ 已完成（Sprint 1：`US-01` ~ `US-06` 全部 `Done`）
- **M2（UI/DPI/原生体验，P0/P1）**：🔄 已导入 Sprint 2（`US-07` ~ `US-10`，`Spec Ready` 待 Gate 1 确认）
- **M3（ONNX GPU 加速与下载，P1）**：`W3-1`~`W3-2`
- **M4（跨平台人像 AI 补齐，P1）**：`W4-1`~`W4-2`
- **M5（打包与文档，P2）**：`W5-1`~`W5-2`
