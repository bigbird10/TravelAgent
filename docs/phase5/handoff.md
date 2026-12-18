# TravelAgent 五期交接 · 系统提示词优化

> 本文保留五期提示词实验条件。压缩暂缓限于当期，后续 L0 有界返回与分段回读、L2 候选相关性卸载见[六期交接](../phase6/handoff.md)。继续优化前先查[实施清单](../agent-rules/tasks.md)和[规则归属](../agent-rules/ownership.md)。

## 项目状态

2026-11-25 确认五期改为系统提示词优化。原先的上下文压缩暂缓，需求、架构及压力测试数据保留供后续使用。三期本机多用户入口仍为 `python -m travelagent.serve`。现有服务通过 Harness 驱动统一 Agent Loop，SQLite 保存业务状态及版本，Langfuse Cloud 可按本机配置导出脱敏运行观测。 [五期需求](requirements.md) · [四期实施记录](../phase4/implementation.md) · [上下文压缩草案](../context-compression/architecture.md)

五期提示词改写与对照评测已完成。当前提示词及结果见五期实施记录，下文保留接手时的原始基线。 [五期实施记录](implementation.md)

## 接手从哪里看

| 位置 | 当前职责 |
|---|---|
| [开发规范](../../AGENTS.md) | 项目边界、会话兼容和验证要求 |
| [`runtime.py`](../../travelagent/runtime.py) | `TRAVEL_SYSTEM_PROMPT` 用于统一 Agent Loop。首轮初始化的工具选择、调用预算和等待切换也在此处 |
| [`tools.py`](../../travelagent/tools.py) | 13 个 Agent 工具的描述及 Schema。已分批改写并完成四期回归 |
| [`harness.py`](../../travelagent/harness.py) 与 [`agent_context.py`](../../travelagent/agent_context.py) | 当前用户事件、业务状态、等待、恢复和版本语义 |
| [`suggestion.py`](../../travelagent/suggestion.py) | 提交前对概览字段、冲突及人均预算字段的处理 |
| [评测入口](../../scripts/evaluate_phase4.py) 与 [四期验收](../phase4/acceptance.md) | 目前 14 个案例，通过认证 HTTP、临时 SQLite、固定时钟和供应商夹具复跑 |

交接时系统提示词仍为原实现。其 UTF-8 长度为 5,352 字节，SHA-256 为 `7018f2e2dd7ef888d792ef7a7291f42677f58b281c07b454a23f21bc5ab00ee7`。当前工具定义 SHA-256 为 `0f8a087f9a9ef14221083cbbbb977b69af1361bd48e212fd64d58fb57a5ba0c3`。以本地评测运行清单为正式对照依据，提示词摘要和工具定义摘要分别记录。

## 已有评测与缺陷

| 记录 | 结果与范围 |
|---|---|
| [四期最终工具契约回归](../phase4/implementation.md#工具契约汇总回归) | 固定模型 14/14，真实模型 12/14。这批全量报告产生于人均预算提交校验之前，作为历史对照 |
| [人均预算字段修复](../phase4/implementation.md#行程人均预算字段校验) | 最新代码记录为 234 项测试通过。两条定向真实模型案例均为 23/23，首次错误提交被拦截并在本轮修正。当前实现尚无一轮对应的全量真实模型归档 |
| [锁定活动后换酒店](../../.local/phase4/tool-contract-final-real-iKSH2v/locked-activity-lodging.json) | 搜索「运河旅店」缺少固定回放条目。运行保留了住宿待核实状态、锁定活动和父版本，评测归类为回放失败 |
| [第三批直接委托](../phase4/implementation.md#第三批笔记搜索与详情) | 一次真实运行在同一轮提交了两个版本，同配置补跑仅保存首版 |
| [四期缺陷记录](../phase4/itinerary-defects.md) | `readable_evidence` 提交校验按用户决定暂缓，原评分保留。逐日天气来源与未知报价仍纳入质量回归 |

## 新会话起始提示

> 在 `/Users/ray/Documents/agent/TravelAgent` 接手五期系统提示词优化。请阅读 `AGENTS.md` 和 `docs/phase5/handoff.md`，了解当前实现、已有评测与遗留缺陷。上下文压缩暂缓。具体优化方案由我在本会话中提出。
