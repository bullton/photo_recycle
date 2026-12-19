# REV-XX：US-XX 独立质量审查报告

- **Review ID**：`REV-XX`
- **关联 Story**：`US-XX`（Spec：[US-XX.md](../specs/US-XX.md)）
- **审查轮次**：`第 1 轮` / `第 2 轮（注意：若本轮仍不通过将触发 Gate 3 熔断）`
- **审查范围**：本次 `git diff` 实际涉及文件清单：
  - `path/to/file1`
  - `path/to/file2`

---

## 1. AC 逐条核对表

| AC 编号 | 验收标准摘要 | 验证方式 | 结果 | 证据 / 备注 |
| :---: | :--- | :--- | :---: | :--- |
| AC-1 | <摘自 Spec> | 单测 / diff 审阅 | `PASS` / `FAIL` | <具体测试名或代码行号> |
| AC-2 | <摘自 Spec> | 单测 / diff 审阅 | `PASS` / `FAIL` | <具体测试名或代码行号> |
| AC-3 | <摘自 Spec> | 单测执行 | `PASS` / `FAIL` | <具体断言覆盖说明> |
| AC-4 | 验收命令全部通过 | 实测执行 | `PASS` / `FAIL` | <见第 2 节> |

## 2. 自动化测试执行记录

```powershell
# 实际执行的命令（PowerShell 5.1）
uv run --python 3.12 pytest ...
```

- **退出码**：`0` / 非 `0`
- **测试统计**：`X passed, Y failed, Z skipped`（若有跳过项，须说明原因）

## 3. 规范与越界检查（对照 `.scrum/rules.md`）

- [ ] **文件边界**：实际 `git diff` 文件是否完全包含在 `US-XX`「计划改动文件清单」内（无无关文件改动）？
- [ ] **禁止触碰**：未触碰 `Out of Scope` / Do Not Touch 区域？
- [ ] **无顺手重构**：无未经 Spec 授权的重命名、格式化或逻辑重写？
- [ ] **跨平台隔离**：Windows/macOS 专用 API 均正确置于 `sys.platform` 守卫内，未破坏 macOS 兼容？
- [ ] **Gate 2 合规**：未擅自修改 SQLite Schema、核心 API 契约或新增未审批第三方依赖？
- [ ] **错误处理**：符合 `rules.md` 第四节（单图故障隔离、AI 降级、原子落盘、不吞删除异常）？

## 4. 缺陷清单（Defects）

| 编号 | 严重程度 | 文件与行号 | 问题描述 | 修复要求 |
| :---: | :---: | :--- | :--- | :--- |
| D-1 | `Blocker` / `Major` / `Minor` | `path/to/file.py:L12` | <描述与 Spec/rules 的具体偏差> | <给出明确修复标准> |

*(若无缺陷，填写「无缺陷」。)*

## 5. 最终结论与看板流转建议

- **结论**：`PASS` / `CHANGES_REQUESTED`
- **看板流转**：
  - 若 `PASS`：`US-XX: Review → PO Acceptance`（停在 **Gate 4** 等待 PO 验收关闭）
  - 若 `CHANGES_REQUESTED`（第 1 轮）：`US-XX: Review → In Progress`（返工次数 +1，附缺陷清单重派 Developer）
  - 若 `CHANGES_REQUESTED`（连续第 2 轮）：**触发 Gate 3 死循环熔断**，立刻暂停并等待 PO 决策
- **给 PO 的人工验证建议（若 PASS）**：
  - <列出 1–2 条必要的桌面人工核验步骤，无则写「纯逻辑改动，自动化测试已全覆盖」>
