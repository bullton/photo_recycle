# PhotoRecycle `/teamwork` 多 Agent 自动协同手册（方案 B）

> **适用场景**：PO 只需下发一条 `/teamwork` 指令，即可拉起 **Coordinator（Scrum Master）+ Developer + Independent QA** 自主团队，基于 `.scrum/` 文档自动完成 **开发 → 独立审查 → 返工修复 → 本地提交** 全流程，不再需要手动在多个聊天窗口间复制粘贴。

---

## 一、团队角色编制与模型建议

| 角色名称 | 推荐模型 | 职责 | 严禁越界 |
| :--- | :--- | :--- | :--- |
| **Coordinator**（Scrum Master） | 当前默认 / 强推理模型 | 读取 `.scrum/sprint-board.md`、`rules.md`、`platform-boundary.md`，按依赖顺序派发任务；每个 Story 获 QA `PASS` 后更新看板并执行本地 `git commit`；整个批次完成后停在**里程碑级 Gate 4** 汇总汇报 | 严禁亲自写大段业务代码；严禁自动 `git push`；严禁跳过 Gate 2 / Gate 3 |
| **`dev`**（Developer） | `Gemini Helium (Medium)` | 严格按 `.scrum/specs/US-XX.md`、`rules.md`、`platform-boundary.md` 实现代码与单测，在 PowerShell 5.1（用 `;` 不用 `&&`）跑通验收命令后，移交 `qa` 审查 | 严禁修改 Spec 清单外文件；严禁顺手重构；严禁破坏 macOS 兼容；严禁未通过验收就移交 |
| **`qa`**（Independent QA） | `pro` / `Gemini Neon` | 在独立干净上下文中，仅基于 `git status` / `git diff`、`specs/US-XX.md`、`rules.md`、`platform-boundary.md` 重跑验收命令，按 `_template.md` 输出 `.scrum/reviews/REV-XX.md` | **严禁修改任何业务代码、测试文件或脚本**（只提缺陷不代改）；严禁跳过任一 AC 或跨平台检查 |

---

## 二、自动流转协议（两头卡紧、中间全自动）

```text
[Gate 1: PO 确认本批 Spec]
          │
          ▼
  ┌─ Coordinator 派发 US-XX 给 dev (Helium)
  │       │
  │       ▼
  │  dev 编码 + 单测 + 验收通过 ──▶ Coordinator 更新看板为 Review 并通知 qa
  │                                       │
  │                                       ▼
  │                              qa 独立审查并写入 REV-XX.md
  │                                 │                 │
  │                     CHANGES_REQUESTED           PASS
  │                                 │                 │
  │         ┌── 返工次数 < 2 ◀──────┘                 ▼
  │         ▼                              Coordinator 更新看板为 PO Acceptance
  │  打回 dev 修复（返工 +1）                并创建本地 git commit（不 push）
  │         │                                         │
  │         └── 返工次数 == 2 ──▶ [Gate 3 熔断停下]    ▼
  │                                          继续下一个 Story（直到本批结束）
  │                                                   │
  └───────────────────────────────────────────────────▼
                                          [里程碑级 Gate 4: 汇总向 PO 汇报]
```

### 硬约束
1. **串行依赖铁律**：Sprint 1 剩余任务必须按 **`US-05` → `US-06` 串行**执行（两者都会修改 `src/photo_recycle/storage/portable_index.py` 和 `tests/test_windows_compat.py`）。仅当多个 Story 文件完全零重叠时，Coordinator 才可并行派发。
2. **Gate 2（高风险变更立刻停）**：任何成员发现需修改 SQLite Schema、核心 API 契约、鉴权/安全逻辑或新增未审批第三方依赖，必须立刻暂停并向 PO 汇报。
3. **Gate 3（死循环熔断立刻停）**：同一 Story 在 QA 阶段连续被打回 **2 次**仍未 `PASS`，立刻暂停并附缺陷汇总向 PO 汇报。
4. **里程碑级 Gate 4（批量汇报）**：每个 Story 经 QA `PASS` 后由 Coordinator 标记 `PO Acceptance`（注明 `auto-committed`）、创建独立的本地 `git commit`（**禁止自动 `git push`**），然后自动推进下一个 Story；整批全部完成后再统一停在 Gate 4 等待 PO 最终验收与 `git push`。
5. **跨平台红线**：严格遵守 [platform-boundary.md](platform-boundary.md)，Windows 改动不得影响 macOS 原生外观、`vision_ai.py` 默认路径及 `index.json.gz` 便携索引格式。

---

## 三、一键复制 `/teamwork` 启动模板

> **说明**：`/teamwork` 是用户专属快捷指令（Agent 无法代你触发），建议**新开一个干净对话**直接粘贴以下指令发送。

### 模板 1：立即自动跑完 Sprint 1 剩余 `US-05` → `US-06`

```text
/teamwork 请严格按照 `.scrum/teamwork-playbook.md`、`.scrum/rules.md` 和 `.scrum/platform-boundary.md` 组建团队（Coordinator + `dev` 绑定 Helium + 独立 `qa` 绑定强模型），自动按串行顺序执行 Sprint 1 剩余的 **US-05 → US-06**。

执行要求：
1. 开始前先读 `.scrum/sprint-board.md`、`specs/US-05.md` 和 `specs/US-06.md`（均已通过 Gate 1）。
2. 每个 Story 走完：`In Progress (dev)` → `Review (qa 独立审查并写 REV-XX.md)` → 若 `CHANGES_REQUESTED` 自动打回 `dev` 修复（连续 2 次触发 Gate 3 立即停下汇报）；若 `PASS` 由 Coordinator 更新看板并做一次本地 `git commit`（严禁自动 `git push`）。
3. `US-05` 与 `US-06` 必须串行（共用 `portable_index.py` 和 `tests/test_windows_compat.py`）。
4. 遇 Gate 2（改 Schema / 核心 API / 新增依赖）立即暂停汇报。
5. 两个 Story 全部完成后，停在里程碑级 Gate 4，向我一次性汇总：改动文件清单、REV 结论与测试统计、本地 commit 列表及待确认项。
```

### 模板 2：后续里程碑通用 `/teamwork` 指令（如 Sprint 2 / M2）

```text
/teamwork 请严格按照 `.scrum/teamwork-playbook.md`、`.scrum/rules.md` 和 `.scrum/platform-boundary.md` 组建团队（Coordinator + `dev` 绑定 Helium + 独立 `qa` 绑定强模型），自动完成本批次已通过 Gate 1 的 Story：<填写 US-XX 列表与串/并行顺序>。

要求：
1. 严格遵守 Spec 文件边界与 macOS/Windows 三层界限；
2. 每个 Story 经独立 `qa` 给出 `PASS`（生成 `REV-XX.md`）后由 Coordinator 创建独立本地 `git commit`（不自动 `git push`）；
3. 遇 Gate 2 或连续 2 次返工（Gate 3）立即停下汇报；
4. 整批完成后停在里程碑级 Gate 4 汇总汇报。
```
