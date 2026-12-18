# ask_user 模型回执调整方案

日期：2026-12-15。状态：**2026-12-15 已实施**，见[实际实施与定向验证](interaction-receipts.md)。以下保留原设计依据及原验证计划，不代表全部计划均执行。原方案阶段：方案agent仅做代码核对与方案文档；未修改业务代码、测试、夹具、公共文档，未运行测试/评测、真实模型或供应商，也未访问业务数据库。

参考[重复盘点](remaining-tool-return-duplication.md)、[已实施正文](read-note-protocol.md)、[搜索](search-notes-protocol.md)、[图片投影](read-note-image-protocol.md)及四事实工具方案。本工具发布问题并产生运行等待，与供应商只读返回不同；目标是减少模型正文的参数/等待载荷重复，不改变用户交互状态和授权。

## 当前行为与调用方

[ApplicationToolHost](../../travelagent/tools.py) 对正常ask_user构造data={question,options}，options缺省为空列表；waiting={waiting_id,type,payload:data}，type缺省clarification，也允许adjustment；scope完整保留原参数。question/options因而在data、scope和waiting.payload三处出现。默认值可能仅写入data/waiting而不在scope中，不能按字节相等删除任意对象。

这两个type在当前业务patch中都写phase=clarification、question=data；type表示等待类别，不意味着已经存在独立phase=adjustment状态。问题正文、选项、完整分店地址和用户待决取舍不在工具中重写，不由协议去重改成自动决定。

如果已有note_source_issue等待，ask_user实际沿用来源选择问题而不是新参数中的问题。偏好确认等待时，invoke会返回preference_confirmation_pending，不创建新问题。成功发布后Runtime暂停，Harness保存完整waiting用于HTTP页面、用户reply和恢复。

## 已核对的 SDK 与控制面

当前本机 AgentScope 2.0.11 的真实调用路径可从安装源码静态确认：

- `travelagent.tools.build_toolkit()` 取得 host 完整 result，把它序列化到 ToolChunk.content，同时把 result.waiting 放入 ToolChunk.metadata.waiting。
- SDK `tool/_toolkit.py` 将 ToolChunk 合并为 ToolResponse，`agent/_agent.py` 形成 ToolResultBlock，分别保存 output 与 metadata，并通过 ToolResultEndEvent 传播 metadata。
- `travelagent.runtime.TravelAgentRuntime.execute()` 检测 **ToolResultEndEvent.metadata.waiting**，保存完整 waiting 并将 agent.user_waiting=true；`_next_action()` 在没有未结束调用时直接生成“等待用户回复。”，通常不会再发起一次模型请求来理解发布回执。
- 当前 Anthropic 模型默认使用 `formatter/_anthropic_formatter.py` 的 AnthropicChatFormatter：ToolResultBlock 分支只把 **block.output** 的文字/数据块放入 tool_result.content，另传 tool_use_id；**不序列化 block.metadata 到模型 API**。`model/_base.py` 默认 count_tokens 也只统计调用 input 和返回 output 等文本，不统计 metadata。
- 因此当前 JSON 正文的重复可以逐字段计算，但 metadata.waiting 是 SDK/运行时持久对象的副本，不能直接宣称为“第四份模型可见正文”。测试或调试代码的 str(messages)、本机 checkpoint 和 trace 可能展示 metadata，不能据此推断它被发送给模型。更换 SDK/formatter 后需重新核对。

以上仅为当前源码核对，本次没有运行 formatter 测试或模型请求。

## 建议模型正文：问题与选项保留一份

正常合成例子，前后均展示当前已有的scope/queried_at等外壳；ID已缩短。这里只对返回正文去重，原ToolCall参数另行保留。

改动前：
```json
{
  "status": "waiting_user",
  "data": {
    "question": "请问一共几位出行？",
    "options": [
      "1人",
      "2人",
      "其他人数"
    ]
  },
  "scope": {
    "question": "请问一共几位出行？",
    "options": [
      "1人",
      "2人",
      "其他人数"
    ],
    "type": "clarification"
  },
  "waiting": {
    "waiting_id": "w2",
    "type": "clarification",
    "payload": {
      "question": "请问一共几位出行？",
      "options": [
        "1人",
        "2人",
        "其他人数"
      ]
    }
  },
  "evidence_ids": [],
  "missing": [],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

建议改动后：
```json
{
  "status": "waiting_user",
  "data": {
    "question": "请问一共几位出行？",
    "options": [
      "1人",
      "2人",
      "其他人数"
    ]
  },
  "scope": {},
  "waiting": {
    "waiting_id": "w2",
    "type": "clarification"
  },
  "evidence_ids": [],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

ToolChunk.metadata.waiting仍保留旧例中完整的waiting对象，真正的用户界面和checkpoint从该完整控制面取payload。JSON正文中的waiting只有waiting_id/type，不能替代它。

### 字段决策

| 字段 | 建议 |
| --- | --- |
| data.question/options | 实际发布内容只保留一次，取完整waiting.payload的内容，不再次改写、截短、总结或只取原scope |
| waiting.waiting_id/type | 短等待回执：身份用于关联实际等待点，type用于区分澄清/调整，不能代替用户答复和权限 |
| scope={} | 模型不再回显原问题和全部选项；完整arguments和ToolCall.input仍在本机，原用户表达未变化 |
| evidence_ids=[] | 此工具没有新外部证据；保留兼容外壳，不把waiting_id伪装成evidence_id |
| queried_at | 沿用本机操作回执时间，不加source、报价新鲜度、分页或有效期 |
| missing | 成功空missing可省略；拒绝/错误信息保留，不凭等待类型改写结果状态 |

为什么不把data也删掉、只返回waiting_id：模型写过的原问题与实际发布内容可能不同，尤其来源等待优先分支或默认选项处理。单份实际问题使历史回执可以独立理解，也便于核对真正问了什么。首版不采用只有id的极简确认，不依赖metadata向模型展示问题。

普通问题的options为空时仍可输出[]，不生成推荐答案或选项ID；保持现有字符串选项与自由回复方式。门店澄清的每个选项仍保留完整地址和限制，不能为了压缩合并同名门店。

### adjustment 与来源等待

正常调整问题用相同结构，仅保留实际type：

```json
{
  "status": "waiting_user",
  "data": {
    "question": "末日18:00前需返程，当前两处游览无法排下。您希望减少一处，还是调整返程？",
    "options": [
      "减少一处",
      "调整返程"
    ]
  },
  "scope": {},
  "waiting": {
    "waiting_id": "w3",
    "type": "adjustment"
  },
  "evidence_ids": [],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

已有来源选择等待时，正文data应包含原等待的question/options/note_source_issue，一次保留；waiting_id复用原对象，type=adjustment，不展示ask_user参数里没有真正发布的问题。完整payload不能被过滤成只剩question而丢失note_source_issue，否则Harness.resume_note_discovery与最终question状态处理会改变。

### 偏好确认互斥和错误

偏好确认优先时的合成拒绝回执继续完整保留，不应用成功等待投影：

```json
{
  "status": "invalid_arguments",
  "data": {
    "reason": "preference_confirmation_pending"
  },
  "scope": {},
  "evidence_ids": [],
  "missing": [],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

原偏好等待点和confirm/reject流程不被这个错误替换；没有新waiting_id。不能把“偏好确认未完成”缩成waiting_user，或使普通澄清工具暗中批准/拒绝偏好。用户混合任务的resume_trip及其系统回执仍按原协议续跑，不扩展本方案。

## 推荐实现边界：完整结果与模型正文分离

采用 **build_toolkit 序列化边界投影**，不把短回执直接代替 ApplicationToolHost.invoke() 的完整内部结果：

1. ApplicationToolHost 沿现有路径校验/规范化输入并完成 commit_run，持久业务状态、完整工具回执、完整 waiting 与 checkpoint 保持当前结构。
2. build_toolkit 先从完整结果提取 waiting，继续生成 **完整 metadata.waiting**；然后只对这两个交互工具生成模型正文副本并序列化。不得先把 result.waiting 缩短，再据此构造 metadata。
3. metadata 中仍含 waiting_id/type/payload；Runtime 返回的 turn.waiting、Harness 最终 commit_run 和 HTTP view 都拿完整控制对象。短正文中的 waiting 只是 **WaitingReceipt**，不要为了它把内部 WaitingInteraction.payload 改成可选。
4. 不改变 direct host.invoke 调用方、工具状态/观察逻辑、正式事件或工具事务。仅模型 JSON 中移除 scope 的参数回显、waiting.payload 的重复展开以及该工具特定的重复字段；完整 scope/arguments 仍在本机。
5. 当前 ToolChunk.SUCCESS/ERROR 根据完整结果的 invalid_arguments 等状态确定；短回执不能把拒绝、来源待决或未发布误报成成功。短回执是模型输入协议，不是新的用户等待状态机。

`scope`、`queried_at`、`evidence_ids` 在原回执已存在。ask_user 模型回执保留 scope={} 的兼容外壳和原 queried_at，evidence_ids=[]；两个工具均未新建外部来源，present_candidates 则按已确认方案汇总已有证据 ID。空 missing 可按既有可选字段约定省略，不新增 source、报价有效期、freshness、分页或工具 result_reference。持久回执仍按原 Store 规则保存，不迁移数据库。

## 历史、重放与恢复

- 同工具调用 ID 幂等重放仍从原完整本机工具回执恢复 host.waiting，再由序列化边界生成同一个短正文。不能重新发放 waiting_id、修改业务对象、重复增长版本或延长原工具结果保存期限。工具结果已过期时沿用当前不可用/StaleState处理，不伪造“已发布”。
- `project_historical_messages/_compact_tool_block` 需要识别这两个工具的旧 ToolResultBlock.output，转换旧全量回执（包括当前用户消息边界后的块）和已精简回执。投影重复执行稳定，不修改历史本机记录。
- 不删除 ToolCallBlock，不改变调用 ID、名称、次序或 tool_call/result 配对；完整本机模型参数、用户原始表达和 accepted event 原样留存。首版不新增历史 ToolCall.input 的裁剪或重写；既有笔记/图片来源的模型侧内容精简保持，不改变本机原调用参数。相同问题/候选仍可能出现在原调用参数和当前业务上下文中，这次只去掉返回正文内部副本，不能宣称全部跨消息重复已消除。
- 真正的控制对象始终取 host、SDK事件和真实 checkpoint.waiting；本次不新增 metadata 裁剪。本方案对交互结果 metadata 完整保留，不再裁剪其等待 payload；仅短正文投影，不从模型正文重建业务等待。旧回执形状不完整或data与waiting冲突时，以实际已保存的waiting类型及payload确定已发布内容；无法确认时保守保留，不猜造ID/版本。
- SDK checkpoint兼容恢复继续沿用；不兼容/失败/取消/中断时，Harness/Runtime按原业务状态、用户事件和等待点接续。不能从旧 ToolResultBlock 里的 waiting_user 推断当前仍在等待，当前状态以服务端run/checkpoint和application_context为准。
- “继续”不能把短正文补写为新等待点或自动当作用户确认；取消保持取消语义，重新发起用户事件保持原归属、revision、运行替换和过期写入保护。
- 交互等待本身不随短期工具来源的7天TTL自动消失；短工具回执的存储到期与持久等待点是不同对象。短正文不新增 expires_at，不把它解释成用户答复截止时间。

## HTTP、页面和评测

HTTP `/sessions/{id}` 与事件响应仍展示完整 business state 和 checkpoint.waiting；页面问题/选项从 waiting.payload 读取，候选列表及版本从原状态读取。原 `/sessions/{id}/context/{reference}` 本机工具结果读取契约保持完整。run_events 的 waitingId/waitingType 和 RUN_FINISHED interrupt 事件保持；不得让模型短回执影响用户界面。

现行 `evals/v01` 不是直接注入这两个工具回执：FixedPlanner 调用正式交互工具，runner 经正式 Harness 保存和读取完整状态；真实规划模式也走同一链。`runner._payload()` 绑定当前HTTP/Harness视图中的候选ID、candidate_version和waiting_id；checks 核对 run/waiting类型、候选来源、问题内容和交互次数。采用上述边界后，这些输入/评分不应改成模型短Schema，也不需要tool_fixtures升级或放宽评分。

v01 trace 当前同时保留 tools 中本机完整结果，以及来自 SDK 模型步骤的 visible_model_steps；两者将有意不同，此处只说明本机事实与模型可见输入的边界，不扩展 trace 改造。某些调试/固定模型将 messages转为字符串，会看到SDK metadata，不是实际API正文的证据。实施后协议专项测试要检查ToolResultBlock.output和真实formatter结果，同时断言metadata控制对象保持完整，不能只靠读SQLite的FixedPlanner证明模型协议正确。

## 用户输入、恢复和等待边界

- waiting_id关联本次真实等待，revision保护业务更新，user_event记录原问题回复。普通澄清自由文本不转换成新增选项ID；来源选择继续按原三个字符串选项处理，用户可以自由输入。
- 当前HTTP/Harness对普通reply、偏好确认的检查强度和兼容口径不同。保留现有waiting_id传递、revision及多用户归属，不声称所有普通reply都已有额外强制等待ID门禁，也不因短回执新增或削弱验证。偏好确认的严格等待ID校验保持。
- 恢复旧兼容SDK历史时，旧ask_user结果投影成单份实际问题；不兼容checkpoint恢复时Runtime当前会把非候选等待的完整payload放入application_context.waiting，使模型可关联用户答复，保持这一能力。候选等待专门缩为id/type的现行恢复规则属于另一个工具，不照搬给ask_user。
- 当前business_state不总是附question，不能以“用户界面已有问题”为由把所有模型侧问题依据移除。另一方面，恢复上下文和原ToolCall可能仍包含问题，这是跨消息用途，本次不调整最新状态或新增摘要。
- HTTP页面仍按waiting.payload.question/options渲染按钮和输入框，提交message与waiting_id。问题发出后的等待时间、取消、失败恢复和运行资源释放继续按现有Runtime/Harness流程，不把短回执当新的等待状态。
- 工具与用户事件的幂等分别保留：相同调用ID恢复同问题/同waiting_id；相同事件幂等键读取现有视图，不重复发问或计数。历史waiting_user正文仅描述当时，不足以在取消后恢复一个已过时问题。

## v0.1具体影响

v0.1 `FixedPlanner._fault()/start_turn()` 调用正式ask_user，问题可能是adjustment；不是用tool_fixtures直接灌入模型返回。`checks.check_turn()` 从view.waiting.type核对等待结局，调整案例从**完整waiting.payload.question**匹配冲突时间/取舍表达，runner还统计ask_user次数、用户轮次及必要/禁用工具。

因此不能让短JSON里的waiting替代完整view，否则评分与页面会同时丢问题。按序列化边界设计，完整本机结果、view及trace仍可用，固定/真实模式都消费同样的真实控制链，不需将现有夹具或评分升级为短Schema。若新增专门的模型回执夹具，只有该层使用新格式；应保留真实问题的评分强度，不为了去重放宽冲突或澄清规则。

## 工具说明、系统提示和改动范围

ask_user工具描述应说明：回执的data是实际发布的问题，waiting仅给身份/类型；成功后系统已显示问题并结束本轮，不需复制payload再次发问；来源等待优先时以实际等待为准。参数Schema保持question/options/type，保留分店完整地址和clarification/adjustment语义。

系统提示已经要求缺条件用ask_user、发布后结束，且不依赖旧scope或waiting.payload的模型回执路径，原则上不改。若需要单处提醒“实际回执问题与计划参数不同”，放工具描述即可，不重复完整Schema。来源手填、替代来源、取舍及偏好决定权不变。

建议改动只包含与[present_candidates方案](present-candidates-protocol-plan.md)共享的模型回执helper、build_toolkit正文序列化、agent_context旧输出投影、工具描述及独立模型回执类型/专项测试。本次不新增metadata.waiting裁剪（既有笔记/图片对送模历史副本的来源投影沿用），不修改Store业务question字段、事件接口或SDK checkpoint格式；真实控制对象仍来自host/事件/真实checkpoint。

## 验证计划与限制

以下均待后续实施后验证，本次未执行：

1. options有/无、默认type/显式clarification/adjustment、完整同名分店地址、自由文本及中文标点；模型body仅一份实际问题，metadata与业务question仍完整。
2. 已有note_source_issue等待优先、三种替代来源选择与自由回复；实际question不同于scope时不误展示；偏好等待拒绝不创建问题、不替换原确认、不暗中继续旅行。
3. build_toolkit→ToolChunk/ToolResultEndEvent→Runtime waiting_user→Harness checkpoint→HTTP页面回复闭环，确保等待信号与问题内容都没丢；SDK formatter不把metadata当第二份正文，原调用/result配对不变。
4. 同工具ID及事件幂等、同轮/跨轮旧输出、缺失旧字段保守兼容、重复投影稳定；兼容/不兼容checkpoint、长等待、取消/中断再继续、原来源等待恢复、会话/账号隔离。
5. 现有v01调整问题/降级/交互计数/冲突Rubric证据仍能读取完整waiting问题，不改业务断言；模型可见专项测试直接读output与格式化正文，不能只靠FixedPlanner读本机结果验证协议。
6. 短期工具回执到期不等于用户等待到期；过期幂等重放沿原错误路径，不续期或生成假waiting。

发布后通常由Runtime直接停轮，不再次请求模型，因此回执变短主要减少后续历史/恢复请求的输入，不能直接声称当前发布轮已降低模型费用。原ToolCall参数和恢复上下文仍可能携带问题，整套跨消息压缩另行设计；本方案不做状态重构、分页、用户选择自动化或外部导出。
