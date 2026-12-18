# TravelAgent 文档目录

更新于 2026-12-18。文档按产品期次独立维护。

## 当前开发入口

| 要核对的内容 | 优先查阅 |
|---|---|
| 开发约束、启动与运行预算 | [开发规范](../AGENTS.md) · [配置与命令](../README.md) |
| Agent 优化顺序、任务授权与停止条件 | [实施清单](agent-rules/tasks.md) · [规则归属](agent-rules/ownership.md) |
| 预算试算、提交保护与长期偏好 | [预算一致性](budget-consistency.md) · [账号偏好](account-preferences.md) |
| 上下文、工具协议与回读 | [六期交接](phase6/handoff.md) |
| 运行排查与后台评估 | [只读诊断](run-diagnostics.md) · [异步评估架构](phase7/architecture.md) |
| 坏例登记与回归 | [处理流程](badcases/README.md) · [离线评测](../evals/README.md) |

各期交接中的“下一步”、运行参数和成绩只对应当时的任务与环境。判断当前行为时核对实现和测试，判断预期时查最新确认的专项决策。任务清单中的设计需另查实施证据。

## 一期

`phase1/` 保存一期实现的产品规格、架构、任务、交接和历史验证记录。该目录中的 Phase 1–5 指一期内部的研发阶段。

- [产品需求](phase1/requirements.md)
- [架构设计](phase1/architecture.md)
- [任务清单](phase1/tasks.md)与[历史任务](phase1/tasks-history.md)
- [会话交接](phase1/handoff.md)
- [验收标准](phase1/acceptance-criteria.md)与[评测记录](phase1/phase5-evaluation.md)

## 二期

`phase2/` 保存统一旅行 Agent Loop 与 harness 的设计文档。

- [架构设计 v0.4](phase2/architecture.md)
- [任务清单：6 轮实施](phase2/tasks.md)
- [实施记录](phase2/implementation.md)

二期任务和后续实施记录独立维护在二期目录。

## 三期

`phase3/` 保存三期需求、架构、五轮任务清单及实施记录。

- [需求：本机多用户会话管理](phase3/requirements.md)
- [三期架构设计](phase3/architecture.md)
- [五轮任务清单](phase3/tasks.md)
- [三期实施记录](phase3/implementation.md)
- [三期启动交接](phase3/handoff.md)

## 四期

四期建立运行观测、可重复的评测集和压缩关闭时的基线。

- [四期观测与评测建设交接](observability-evaluation-handoff.md)
- [四期补充需求](phase4/requirements.md)
- [架构设计](phase4/architecture.md)
- [任务清单](phase4/tasks.md)
- [验收方案](phase4/acceptance.md)
- [实施记录](phase4/implementation.md)
- [压缩关闭基线报告](phase4/baseline.md)

## 五期 · 系统提示词优化

五期调整统一 Agent Loop 的系统提示词，复用四期案例和观测对照质量及运行成本。

- [五期需求](phase5/requirements.md)
- [系统提示词设计](phase5/architecture.md)
- [五期任务清单](phase5/tasks.md)
- [五期实施记录](phase5/implementation.md)
- [五期接手交接](phase5/handoff.md)

## 六期 · 多层上下文压缩

- [六期设计](phase6/architecture.md)
- [六期任务清单](phase6/tasks.md)
- [六期接手交接](phase6/handoff.md)
- [六期 L0 实施前基线](phase6/baseline.md)
- [六期 L0 实施与对照](phase6/l0.md)
- [六期 L2 实施与验证](phase6/l2.md)
- [六期对照与验证](phase6/comparison.md)
- [六期模型请求上下文](phase6/request-context.md)
- [行程提交回执与缓存对照](phase6/submit-receipts.md)
- [read_note 协议实施与验证](phase6/read-note-protocol.md) · [原方案](phase6/read-note-protocol-plan.md)
- [query_rail 协议实施与验证](phase6/query-rail-protocol.md) · [原方案](phase6/query-rail-protocol-plan.md)
- [其余工具返回结果中的重复数据盘点（含示例）](phase6/remaining-tool-return-duplication.md)

## 七期 · Agent 自进化

从实际运行发现疑似坏例，衔接人工复核和合成离线回归。首阶段已通过新发起合成需求的端到端验收。影子验证不再单列为任务。按当前规模跳过真实流量验证，出现实际问题后再排查。真实流量采集、外部评审或导出仍须单独确认。

- [七期需求](phase7/requirements.md)
- [七期架构](phase7/architecture.md)
- [分阶段任务及验收](phase7/tasks.md)
- [实施与验收记录](phase7/implementation.md)

## Agent 指令与工具优化

当前顺序与放行决定见[实施清单](agent-rules/tasks.md)。下列实验包含已回退的候选方案，复用前核对运行基线和适用条件。

- [实施清单与验收安排](agent-rules/tasks.md)
- [System Prompt 与 Tool Spec 规则归属清单](agent-rules/ownership.md)
- [逐句与字段底表](agent-rules/inventory.md)
- [T02 规则归属逐项评审](agent-rules/t02-review.md)
- [T03 改造前运行基线 A · v0.1.1 结果与分项成本](agent-rules/baseline-a/README.md)
- [T04 · R01–R06 回归、首调统计与已知失败](agent-rules/t04/README.md)
- [T05 · System Prompt 实验 B 与基线 A 对照及回退](agent-rules/experiment-b/README.md)
- [T06 · Tool Spec 实验 C、三组成本与保存完整性](agent-rules/experiment-c/README.md)
- [C1 · 预算明细收敛实验与 A、B、C 对照](agent-rules/experiment-c1/README.md)
- [P03 · 四组冻结轨迹按用户轮、任务、授权和成本复算](agent-rules/p03/README.md)
- [P04 · 基线 A 的七类任务、授权与交付专项回归](agent-rules/p04/README.md)
- [B1 · System Prompt 单变量实验、五组对照与回退记录](agent-rules/experiment-b1/README.md)
- [C2 · Tool Spec 文案实验、六组对照与专项复核](agent-rules/experiment-c2/README.md)
- [C2R · Tool Spec 收敛、原报价单位与提交序列核对](agent-rules/experiment-c2r/README.md)
- [T08 · Memory / Context 状态机制、继承偏差与实施清单](agent-rules/t08/README.md)

## 后续任务

- [后续任务清单](follow-up-tasks.md)
- [账号级旅行偏好](account-preferences.md)
- [Supervisor–Workers 试点](supervisor-workers.md)

## Harness 循环检测

- [循环检测评测案例](loop-detector-evaluation.md)

## 坏例登记与评测

- [离线评测代码与运行入口](../evals/README.md)
- [处理流程、坏例索引及评测集](badcases/README.md)

## 归档 · 上下文压缩早期草案

- [上下文压缩需求](context-compression/requirements.md)
- [上下文压缩架构草案](context-compression/architecture.md)
