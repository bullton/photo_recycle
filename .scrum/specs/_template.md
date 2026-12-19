# US-XX：<简短动词开头的 Story 标题>

- **Story ID**：`US-XX`
- **优先级**：`P0 / P1 / P2`
- **依赖 Story**：`无` 或 `US-XX`
- **推荐执行模型**：`轻量编码模型（如 Helium）` / `标准模型`
- **当前状态**：`Spec Ready`
- **涉及 Gate 2 高风险变更？**：`否`（若是，勾选并写明：☐ 数据库 Schema / ☐ 核心 API 契约 / ☐ 鉴权或安全逻辑 / ☐ 新增第三方依赖）

---

## 1. 背景与目标（Background & Goal）

说明要解决的具体问题、业务/用户价值，以及完成后系统应达到的状态。

## 2. 非目标与禁止触碰（Out of Scope / Do Not Touch）

明确列出本次 Story **绝对不要做**的事情与禁止改动的文件/模块，防止 Developer 顺手重构或越界：
- 禁止修改：<模块/文件/行为>
- 禁止破坏：<例如 macOS 兼容性、既有数据库 Schema、公共函数签名>
- 不包含：<留待后续 Story 处理的事项>

## 3. 接口契约与数据结构（Contracts & Data Structures）

给出精确的函数签名、参数类型、返回值、配置常量、Qt Signal 或数据结构变更（若无变更请注明「无新增/变更公共接口」）：

```python
# 精确签名示例
def example_func(arg: str, *, platform_override: str | None = None) -> bool:
    ...
```

## 4. 计划改动文件清单（Planned Files — 建议 ≤5 个文件）

| 操作 | 文件路径 | 行号锚点（参考） | 改动说明 |
| :---: | :--- | :---: | :--- |
| 修改 | `src/photo_recycle/...` | L10–L40 | 说明具体改动要点 |
| 新增 | `src/photo_recycle/...` | - | 说明新增模块职责 |
| 新增/修改 | `tests/test_....py` | - | 说明新增测试覆盖范围 |

## 5. 边界条件与跨平台约束（Edge Cases & Platform Rules）

- **Windows 兼容**：<长路径 / 大小写 / 文件锁 / 96 DPI / PowerShell 5.1 等注意点>
- **macOS 兼容**：<平台守卫 / 路径分隔符 / 向后兼容等注意点>
- **错误处理与降级**：<异常类型、重试/回退策略、绝不静默吞错要求>

## 6. 可验证的验收标准（Acceptance Criteria）

每条 AC 必须客观、可验证（能通过命令或测试断言判定）：
- **AC-1**：<具体行为断言>
- **AC-2**：<边界条件/降级断言>
- **AC-3**：<必写单元测试用例名：`test_xxx_yyy`>
- **AC-4**：执行以下验收命令全部通过（退出码为 0）：

```powershell
# PowerShell 5.1 验收命令（禁止使用 &&）
uv run --python 3.12 pytest tests/test_xxx.py -v
```
