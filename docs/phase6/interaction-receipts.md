# present_candidates 与 ask_user 模型回执实施

2026-12-15 已实施。依据[候选回执方案](present-candidates-protocol-plan.md)中用户确认 JSON 及[问题回执方案](ask-user-protocol-plan.md)。仅对模型正文作投影；完整业务状态、SQLite 回执、HTTP 响应、SDK metadata.waiting、Runtime/Harness 等待控制结构保留。未改其他工具业务行为、用户事件或确认规则。

## 边界与返回

新增 `interaction_context.project_interaction_receipt(name, result)`，只处理这两个工具的可确认 waiting_user 回执。`build_toolkit` 先从完整 result 提取 waiting 构造完整 metadata，再将副本序列化为模型正文。direct `host.invoke()`、持久工具回执及 waiting 不被短对象替换。`WaitingInteraction.payload` 仍为完整必需控制字段，没有因短模型等待字段改成可选。

正常候选返回按用户确认结构：

```json
{
  "status":"waiting_user",
  "data":{"candidate_version":1,"candidates":[{"id":"c1","name":"拙政园","category":"attraction"},{"id":"c2","name":"平江路","category":"attraction"}]},
  "scope":{"candidate_count":2,"categories":["attraction"]},
  "waiting":{"waiting_id":"w1","type":"candidates","payload":{"candidate_version":1}},
  "evidence_ids":["e1","e2"],
  "queried_at":"2026-12-15T02:00:00+00:00"
}
```

以上为合成示例。完整卡片 reason/summary/tags/evidence 留在 state、完整 waiting、metadata 和本机回执中。候选条数及类别来自最终实际 waiting.payload；类别按规范化后的首次出现顺序去重，不按名称合并候选。source_unverified 仅在实际存在时保留。来源 ID 从最终 evidence[].id 按候选/来源顺序去重；没有 ID 的原引用不补造 ID。短回执再次投影没有完整 evidence 时保留已有 evidence_ids，不重算成空数组。

正常 ask_user 把实际发布的 question/options 放在 data 一份，scope={}，短 waiting 只留 waiting_id/type，evidence_ids=[]，成功空 missing 省略。默认 clarification、空 options、调整问题、同名分店完整地址都沿原业务结果。queried_at 是原操作时间，不新增期限、来源或等待截止日期。

已有来源等待优先时，正文采用实际 question/options/note_source_issue，不显示新参数里未发布的问题；present_candidates 此时不返回候选版本或数量摘要。偏好确认互斥仍返回 invalid_arguments/preference_confirmation_pending，不生成等待点或暗中处理偏好。

## 历史、幂等和防御

- 同工具调用 ID 重放仍由完整本机回执恢复 host.waiting，再在序列化边界投影；不重复生成候选版本、候选 ID、等待 ID 或延长原工具期限。
- 历史和当前用户边界之后的 ToolResultBlock.output 都识别旧完整及新短回执；数据与完整 waiting 冲突时以实际等待 payload 为准，无法确认时保守保留。原本机记录、ToolCall 配对和真实 metadata 不回写。
- present_candidates 历史结果现在保留完整 metadata，不再通过原有来源辅助函数裁剪其等待 payload；只有正文精简。未知旧正文若无法确认交互分支，仍可沿用原正文来源精简路径，不能把它当新正常回执猜造版本。
- 对 data/scope 非对象、evidence 非数组、evidence_ids 非数组、缺版本/身份等旧畸形结果保守原样返回，不抛异常或造值。
- 短 waiting 仅供模型理解，不构成用户选择或授权；运行当前状态继续以服务端 run/checkpoint/application_context 为准。正常发布后暂停、reply/selection/continue/cancel 与多用户归属保护不变。

`tools.py` 同步两个工具描述；`agent_context.py` 仅在历史模型正文入口接入。system prompt 已要求发布后结束本轮且没有旧回执字段依赖，本次未修改。未修改 Store、Harness/Runtime 状态机、HTTP/页面或现行评测数据/评分。

## 实际定向验证

按用户要求未跑全量回归、evals/v01 批次、真实模型/供应商、浏览器或外部观测；未访问业务数据库。

- 新增 `tests/test_interaction_receipts.py` 6 项全部通过，3.829 秒。覆盖用户精确 JSON、实际 waiting 优先、类别顺序去重、无来源 ID 不造值、未核实标记、完整状态/本机回执/metadata、同 ID 重放、默认及调整问题、来源等待复用、偏好拒绝、旧/新历史当前边界和重复投影、畸形防御。
- 专项直接调用正式 Toolkit/SDK ToolResponse，并使用实际 `AnthropicChatFormatter` 检查候选和问题 tool_result 正文：短 body 中无重复候选内容/metadata，问题正文一份；完整 metadata payload 仍原样留在 SDK 控制对象。ToolCall.input 另行保留，不把其内容计作回执重复。
- 正常 Harness + 固定模型 + 临时 SQLite：发布候选后仅一次模型调用即 waiting_user，最终视图、业务 state 和 checkpoint 中仍有完整候选及来源。
- 原图片模型历史兼容定向测试 1 项通过（0.008 秒），更新其候选 metadata 断言为本次确认的完整保留要求，图片结果/单来源读取及其他正文断言未放宽。
- 另挑选答复/候选选择重开、显式取消不再调用模型、重启中断后继续的 3 项入口测试；3 项全部通过，3.649 秒。
- 修改模块及专用测试作编译检查。日志 `/tmp/travelagent-interaction-directed.log`、`/tmp/travelagent-interaction-entry-directed.log`。

未衡量真实 token/质量或完整业务回归。发布后通常不再调用模型，本次短正文收益主要涉及后续请求/历史输入，不能将字节减少视为当轮模型费用已减少；完整 ToolCall 参数与当前业务状态仍可能含同一候选或问题。

尚未实施工具的整体范围与后续顺序见[剩余工具综合方案](remaining-tools-protocol-plan.md)；本次不修改该方案正文。
