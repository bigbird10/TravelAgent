# present_candidates 模型回执调整方案

日期：2026-12-15。状态：**2026-12-15 已实施**，见[实际实施与定向验证](interaction-receipts.md)。以下保留原设计依据及原验证计划，不代表全部计划均执行。原方案阶段：原方案由方案agent编写，本次由修改agent按用户确认的正常回执修订文档；未改代码、测试、夹具、公共状态文档，未运行测试、评测、真实调用或访问业务库。

参考[重复盘点](remaining-tool-return-duplication.md)、[搜索投影](search-notes-protocol.md)、[正文投影](read-note-protocol.md)、[图片投影](read-note-image-protocol.md)及四份事实工具方案。交互工具与只读事实工具的区别在于：完整waiting同时承担运行停止、持久恢复和用户展示职责，不能仅为减小模型JSON删除控制面。

## 已确认现状

[ApplicationToolHost._invoke](../../travelagent/tools.py) 将输入候选复制、category规范化，必要时生成id，增长candidate_version，清空selected并写phase=selection；在同一次commit_run中保存candidates及版本、完整工具回执和waiting。正常回执的候选同时出现在data.candidates、scope.candidates、waiting.payload.candidates；版本在data和waiting.payload重复。

输入未给ID时，scope仍是原参数而data/waiting含服务端生成ID；三处并非永远相同。用户授权“先看未核实建议”分支还可能清空无来源候选evidence并加source_unverified。不能简单取scope当最终发布结果，也不能把返回裁剪提前作用于业务state。

来源故障且未得到替代来源选择、或需要来源的候选仍不满足原规则时，工具可能发布的是type=adjustment的来源选择问题，**没有发布新候选版本**。存在既有note_source_issue等待点时，present_candidates/ask_user/submit_itinerary共享的优先分支沿用该等待。偏好确认等待时，invoke会直接拒绝其他动作，返回preference_confirmation_pending。

## 已核对的 SDK 与控制面

当前本机 AgentScope 2.0.11 的真实调用路径可从安装源码静态确认：

- `travelagent.tools.build_toolkit()` 取得 host 完整 result，把它序列化到 ToolChunk.content，同时把 result.waiting 放入 ToolChunk.metadata.waiting。
- SDK `tool/_toolkit.py` 将 ToolChunk 合并为 ToolResponse，`agent/_agent.py` 形成 ToolResultBlock，分别保存 output 与 metadata，并通过 ToolResultEndEvent 传播 metadata。
- `travelagent.runtime.TravelAgentRuntime.execute()` 检测 **ToolResultEndEvent.metadata.waiting**，保存完整 waiting 并将 agent.user_waiting=true；`_next_action()` 在没有未结束调用时直接生成“等待用户回复。”，通常不会再发起一次模型请求来理解发布回执。
- 当前 Anthropic 模型默认使用 `formatter/_anthropic_formatter.py` 的 AnthropicChatFormatter：ToolResultBlock 分支只把 **block.output** 的文字/数据块放入 tool_result.content，另传 tool_use_id；**不序列化 block.metadata 到模型 API**。`model/_base.py` 默认 count_tokens 也只统计调用 input 和返回 output 等文本，不统计 metadata。
- 因此当前 JSON 正文的重复可以逐字段计算，但 metadata.waiting 是 SDK/运行时持久对象的副本，不能直接宣称为“第四份模型可见正文”。测试或调试代码的 str(messages)、本机 checkpoint 和 trace 可能展示 metadata，不能据此推断它被发送给模型。更换 SDK/formatter 后需重新核对。

以上仅为当前源码核对，本次没有运行 formatter 测试或模型请求。

## 合成前后回执

下列为正常候选发布，ID已缩短；旧例包含当前完整外壳。这里讨论输出正文，不把工具调用参数或metadata混进复制份数。

改动前：
```json
{
  "status": "waiting_user",
  "data": {
    "candidates": [
      {
        "id": "c1",
        "name": "拙政园",
        "category": "attraction",
        "reason": "游览苏州园林",
        "evidence": [
          {
            "id": "e1",
            "source": "xiaohongshu",
            "entity_ref": "n1",
            "status": "historical"
          }
        ]
      },
      {
        "id": "c2",
        "name": "平江路",
        "category": "attraction",
        "reason": "沿街漫步",
        "evidence": [
          {
            "id": "e2",
            "source": "xiaohongshu",
            "entity_ref": "n2",
            "status": "historical"
          }
        ]
      }
    ],
    "candidate_version": 1
  },
  "scope": {
    "candidates": [
      {
        "id": "c1",
        "name": "拙政园",
        "category": "attraction",
        "reason": "游览苏州园林",
        "evidence": [
          {
            "id": "e1",
            "source": "xiaohongshu",
            "entity_ref": "n1",
            "status": "historical"
          }
        ]
      },
      {
        "id": "c2",
        "name": "平江路",
        "category": "attraction",
        "reason": "沿街漫步",
        "evidence": [
          {
            "id": "e2",
            "source": "xiaohongshu",
            "entity_ref": "n2",
            "status": "historical"
          }
        ]
      }
    ]
  },
  "waiting": {
    "waiting_id": "w1",
    "type": "candidates",
    "payload": {
      "candidates": [
        {
          "id": "c1",
          "name": "拙政园",
          "category": "attraction",
          "reason": "游览苏州园林",
          "evidence": [
            {
              "id": "e1",
              "source": "xiaohongshu",
              "entity_ref": "n1",
              "status": "historical"
            }
          ]
        },
        {
          "id": "c2",
          "name": "平江路",
          "category": "attraction",
          "reason": "沿街漫步",
          "evidence": [
            {
              "id": "e2",
              "source": "xiaohongshu",
              "entity_ref": "n2",
              "status": "historical"
            }
          ]
        }
      ],
      "candidate_version": 1
    }
  },
  "evidence_ids": [],
  "missing": [],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

用户确认的正常模型正文（以下 JSON 按用户原值采用）：
```json
{
  "status": "waiting_user",
  "data": {
    "candidate_version": 1,
    "candidates": [
      {
        "id": "c1",
        "name": "拙政园",
        "category": "attraction"
      },
      {
        "id": "c2",
        "name": "平江路",
        "category": "attraction"
      }
    ]
  },
  "scope": {
    "candidate_count": 2,
    "categories": [
      "attraction"
    ]
  },
  "waiting": {
    "waiting_id": "w1",
    "type": "candidates",
    "payload": {
      "candidate_version": 1
    }
  },
  "evidence_ids": [
    "e1",
    "e2"
  ],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

前后两例的候选与来源一一对应：拙政园 c1 引用 e1/n1，平江路 c2 引用 e2/n2。改动前顶层 evidence_ids=[] 是当前宿主默认外壳，不代表候选没有来源；方案将正常回执的顶层 ID 汇总为 ["e1", "e2"]。示例 evidence 使用已实施正文工具的轻量目录；实际候选也可能携带其他现行来源形状，不能强制都改为小红书 entity_ref。

同时 ToolChunk.metadata.waiting **仍是上例旧waiting的完整对象**，有完整payload.candidates及candidate_version，不替换成短正文的waiting。持久业务状态和HTTP候选卡片仍有reason/evidence等全部内容。

### 推荐字段

| 字段 | 含义及处理 |
| --- | --- |
| status=waiting_user | 表示这次工具已产生实际等待点；不会因保留此字符串就替代metadata控制 |
| data.candidate_version | 实际成功发布的新候选版本，仅在type=candidates分支提供；供引用，不是waiting_id或业务revision |
| data.candidates[] | 回执只保留最终id/name/category及实际存在的source_unverified标记，沿最终发布顺序。它是ID映射，不重复reason/summary/tags/evidence长内容 |
| waiting.waiting_id/type/payload.candidate_version | 正常候选等待只重复用于绑定的 candidate_version，不展开 payload.candidates；完整 payload 保留于 metadata/存储/HTTP。data 与短 waiting.payload 的版本必须一致 |
| scope.candidate_count/categories | 正常候选分支从最终发布对象生成数量与类别摘要；不回显整份候选，原 arguments 和 ToolCall.input 仍可审计 |
| evidence_ids | 正常候选分支汇总最终候选 evidence[].id 的实际来源 ID，按首次出现顺序去重，不新建外部来源或证据 ID |
| queried_at | 沿用原本机操作回执时间，不代表候选/来源新鲜度 |

`scope.candidate_count` 是最终实际发布的候选条数，不按名称去重；`scope.categories` 从最终候选的已规范化 category 按首次出现顺序去重。例如 attraction、restaurant、attraction、hotel 得到 ["attraction", "restaurant", "hotel"]，不是字母排序或固定枚举排序。正常两张景点卡因此得到 candidate_count=2、categories=["attraction"]。缺少可靠最终候选的旧回执不能仅根据输入数量伪造此摘要。

来源汇总读取实际候选的 `evidence` 对象数组：只取非空字符串 `id`，按候选发布顺序及各 evidence 数组顺序去重；不能把 `reference`、`entity_ref`、候选 ID 或 note_id 当作证据 ID，也不新增候选级 `evidence_ids` 字段。没有 ID 的旧来源仍在完整卡片中保留，不为了填顶层数组生成 ID；用户授权的未核实建议若实际 evidence=[]，顶层可以是 []。轻量目录与完整来源都可汇总已有 id，但本投影不改变来源性质。

保留name/category是为了服务端补ID或规范化类别后可直接核对对象；同名候选仍按不同ID区分，不用name作为唯一键，不按名称去重或重排。不新增input_index等额外映射协议。未核实标记仅在实际发布对象中存在时输出；不把来源失败自动改成未核实发布。

正常候选回执中的 source_unverified 仅在实际存在时保留；它不会产生虚构证据 ID。完整的 reason/summary/tags/evidence 始终保存在 state、完整 waiting 和本机回执中。

正常情况下完整候选已在ToolCall.input出现，后续最新business_state也可能带候选；这次不删除这些输入或改状态装载策略。只返回candidate_ids数组虽更短，却降低同名候选/类别规范化时可审查性，不作为首版推荐。

### 实际发布了来源选择问题时

建议回执按**实际waiting类型**输出，一次保留问题与选项，不返回未发布的候选或虚构版本：

```json
{
  "status": "waiting_user",
  "data": {
    "question": "小红书笔记暂不可用。请选择如何继续。",
    "options": [
      "重试小红书",
      "改用其他可用来源",
      "先看未核实建议"
    ],
    "note_source_issue": "unauthorized"
  },
  "scope": {},
  "waiting": {
    "waiting_id": "w_source",
    "type": "adjustment"
  },
  "evidence_ids": [],
  "queried_at": "2026-12-15T02:00:00+00:00"
}
```

实际问题文本和options必须取原完整waiting.payload，不在投影中另造或改写。例中措辞仅合成示意，真实代码会依故障状态选择已有NOTE_SOURCE_QUESTIONS。此时候选输入保留在本机arguments/调用历史，不应在短回执暗示已发布；scope 保留 {}，不输出 candidate_count/categories，短 waiting 不附 candidate_version，顶层 evidence_ids 维持实际分支的 []。正常分支的汇总规则不能套用到该问题分支。

若返回 invalid_arguments（例如 preference_confirmation_pending），保持原拒绝状态、原因及实际外壳，不生成候选摘要、版本、等待点或来源汇总。无法确认旧回执实际分支或版本冲突时保守保留，不以 status=waiting_user 单独判断发布成功。

## 推荐实现边界：完整结果与模型正文分离

采用 **build_toolkit 序列化边界投影**，不把短回执直接代替 ApplicationToolHost.invoke() 的完整内部结果：

1. ApplicationToolHost 沿现有路径校验/规范化输入并完成 commit_run，持久业务状态、完整工具回执、完整 waiting 与 checkpoint 保持当前结构。
2. build_toolkit 先从完整结果提取 waiting，继续生成 **完整 metadata.waiting**；然后只对这两个交互工具生成模型正文副本并序列化。不得先把 result.waiting 缩短，再据此构造 metadata。
3. metadata 中仍含 waiting_id/type/payload；Runtime 返回的 turn.waiting、Harness 最终 commit_run 和 HTTP view 都拿完整控制对象。正常短正文中的 waiting 只含 waiting_id/type 及最小 payload.candidate_version，属于 **WaitingReceipt**，并非完整 WaitingInteraction，不要为了它把内部 WaitingInteraction.payload 改成可选。
4. 不改变 direct host.invoke 调用方、工具状态/观察逻辑、正式事件或工具事务。仅模型 JSON 中将正常 scope 的参数回显替换成数量/类别摘要，将正常 waiting.payload 缩为 candidate_version 并汇总已有来源 ID；异常分支按实际含义保留。完整 scope/arguments 和等待控制对象仍在本机。
5. 当前 ToolChunk.SUCCESS/ERROR 根据完整结果的 invalid_arguments 等状态确定；短回执不能把拒绝、来源待决或未发布误报成成功。短回执是模型输入协议，不是新的用户等待状态机。

`scope`、`queried_at`、`evidence_ids` 在原回执已存在。正常候选模型回执采用 scope={candidate_count,categories}、waiting.payload={candidate_version} 及已发布来源 ID 汇总；来源选择问题分支仍采用 scope={} 和该分支的短 waiting。没有新增外部来源；顶层 ID 只是对候选原有证据的引用汇总。空 missing 可按既有可选约定省略，不新增 source、报价有效期、freshness、分页或工具 result_reference。持久回执仍按原 Store 规则保存，不迁移数据库。

## 历史、重放与恢复

- 同工具调用 ID 幂等重放仍从原完整本机工具回执恢复 host.waiting，再由序列化边界生成同一个短正文；正常候选摘要、版本和来源 ID 均取实际发布对象，不从本轮输入重新计算。不能重新发放 waiting_id、修改业务对象、重复增长版本或延长原工具结果保存期限。工具结果已过期时沿用当前不可用/StaleState处理，不伪造“已发布”。
- `project_historical_messages/_compact_tool_block` 需要识别交互工具的旧 ToolResultBlock.output，转换旧全量回执（包括当前用户消息边界后的块）和已精简回执。旧正常全量结果从实际 waiting.payload.candidates 及其版本导出短卡片、scope 摘要和证据 ID；已精简结果不再含 evidence 时必须保留已有顶层 evidence_ids，不能从短卡片重算成 []。同理保留一致的 scope 摘要和最小 waiting.payload.candidate_version。无法可靠确认的旧值不猜造，冲突保守保留；重复投影稳定，不修改历史本机记录。
- 不删除 ToolCallBlock，不改变调用 ID、名称、次序或 tool_call/result 配对；完整本机模型参数、用户原始表达和 accepted event 原样留存。首版不新增历史 ToolCall.input 的裁剪或重写；既有笔记/图片来源的模型侧内容精简保持，不改变本机原调用参数。相同问题/候选仍可能出现在原调用参数和当前业务上下文中，这次只去掉返回正文内部副本，不能宣称全部跨消息重复已消除。
- 真正的控制对象始终取 host、SDK事件和真实 checkpoint.waiting；本次不新增 metadata 裁剪。本方案不增加 metadata 裁剪；运行时及持久 metadata.waiting 的完整 payload 始终保留，不反向用短正文替换。本次交互结果的历史 metadata 也完整保留，仅正文应用短回执投影，不从模型正文重建业务等待。旧回执形状不完整或data与waiting冲突时，以实际已保存的waiting类型及payload确定已发布内容；无法确认时保守保留，不猜造ID/版本。
- SDK checkpoint兼容恢复继续沿用；不兼容/失败/取消/中断时，Harness/Runtime按原业务状态、用户事件和等待点接续。不能从旧 ToolResultBlock 里的 waiting_user 推断当前仍在等待，当前状态以服务端run/checkpoint和application_context为准。
- “继续”不能把短正文补写为新等待点或自动当作用户确认；取消保持取消语义，重新发起用户事件保持原归属、revision、运行替换和过期写入保护。
- 交互等待本身不随短期工具来源的7天TTL自动消失；短工具回执的存储到期与持久等待点是不同对象。短正文不新增 expires_at，不把它解释成用户答复截止时间。

## HTTP、页面和评测

HTTP `/sessions/{id}` 与事件响应仍展示完整 business state 和 checkpoint.waiting；页面问题/选项从 waiting.payload 读取，候选列表及版本从原状态读取。原 `/sessions/{id}/context/{reference}` 本机工具结果读取契约保持完整。run_events 的 waitingId/waitingType 和 RUN_FINISHED interrupt 事件保持；不得让模型短回执影响用户界面。

现行 `evals/v01` 不是直接注入这两个工具回执：FixedPlanner 调用正式交互工具，runner 经正式 Harness 保存和读取完整状态；真实规划模式也走同一链。`runner._payload()` 绑定当前HTTP/Harness视图中的候选ID、candidate_version和waiting_id；checks 核对 run/waiting类型、候选来源、问题内容和交互次数。采用上述边界后，这些输入/评分不应改成模型短Schema，也不需要tool_fixtures升级或放宽评分。

v01 trace 当前同时保留 tools 中本机完整结果，以及来自 SDK 模型步骤的 visible_model_steps；两者将有意不同，此处只说明本机事实与模型可见输入的边界，不扩展 trace 改造。某些调试/固定模型将 messages转为字符串，会看到SDK metadata，不是实际API正文的证据。实施后协议专项测试要检查ToolResultBlock.output和真实formatter结果，同时断言metadata控制对象保持完整，不能只靠读SQLite的FixedPlanner证明模型协议正确。

## 用户事件与权限边界

- `candidate_version`绑定一组候选，candidate_ids绑定本次用户选择，waiting_id绑定交互等待，revision保护业务写入；它们不可互换。原用户表达、选择事件的版本/ID/比较标记保持完整。
- 多用户归属和HTTP字段校验沿用现有流程；当前Harness对普通候选选择保留事件并按ID查状态，部分业务语义由Agent指令处理。本方案不声称已有额外的严格版本选择门禁，也不以精简名义新增或取消门禁。
- 用户选择或明确委托后才进入事实查询/规划。短回执不构成授权；来源等待的三个选项、手填/替代来源和地点决定权仍归用户，不自动选“先看未核实建议”。
- 发布候选后结束本轮的规则不变；仅缩短模型回执不会允许继续检索、保存行程或覆盖用户未回应的等待。
- preference_change等待独立存在，返回invalid_arguments时不应用成功回执投影，不增候选版本，不替换偏好确认。此方案不修改偏好工具或其resume_trip续跑协议。

## 工具描述、系统提示和实施范围

present_candidates描述补充：正常成功回执提供最终候选ID映射、版本、数量/类别摘要及已有来源ID汇总，短 waiting.payload 只带同一 candidate_version；完整卡片已由系统保存展示，不需重新复述；实际返回adjustment说明需要用户先决定来源，不能视为候选已发布。参数Schema保持原样，候选来源要求和授权不变。

系统提示现有“成功发布问题或候选后结束本轮”与新回执相容，原则上不改；若需解释waiting.type应按实际值处理，优先放工具描述，不塞入完整字段表。ask_user配套方案见[问题回执方案](ask-user-protocol-plan.md)。

建议实现只新增交互回执投影helper、build_toolkit内容序列化调用、agent_context旧返回正文投影及工具描述/模型回执类型、专项测试。**不改变ApplicationToolHost持久结构、Store事务、checkpoint格式、Harness/Runtime waiting契约、HTTP页面或v01评分。** 若实施发现需要改变控制类型，先重新评估，不在本方案下扩展状态机。

## 待实施验证与限制

计划验证：

1. 显式/自动候选ID、类别规范化、同名不同ID、最终顺序、source_unverified和完整卡片不变；正常 body 无 reason/evidence 长内容；逐项核对用户确认 JSON、scope 的实际数量与类别首次出现顺序、两个位置版本相同、evidence_ids 的来源顺序去重，完整 metadata/业务状态保留。
2. 来源超时/未授权、已有来源等待复用、替代来源/手填/先看未核实建议等授权分支；未发布候选不返回假candidate_version。
3. 正式build_toolkit→SDK事件→Runtime waiting_user→Harness checkpoint/HTTP；格式化后的tool_result只有短body，metadata不成为第四份正文；无额外模型轮次依赖。
4. 同工具ID重放不发新候选/等待ID或版本；旧全量及已精简回执重复投影保留非空 evidence_ids，缺来源 ID 时不猜造；事件幂等、同轮/跨轮旧checkpoint、已取消/中断继续、过期工具回执与长期业务等待分离；跨用户读取/选择拒绝沿原规则。
5. HTTP卡片与候选选择的candidate_version/IDs/原表达绑定、比较/重选/替换、等待事件流及v01_payload绑定不变；测试不能只查看短JSON而忽略真正的waiting.payload。
6. 原调用/result配对和metadata持久恢复不变，老记录不回写；不兼容检查点仍靠原业务恢复路径提供候选。

原方案阶段未执行上述验证；本次实际仅执行实施记录所列定向验证，不宣称成本降低比例。短回执的收益主要体现在检查点后续模型请求及重复历史中，发布后通常不再调用模型；不能把每次发布的字节减少直接等同即时token扣费减少。若未来进一步压缩原ToolCall或最新候选状态，需要另行设计并保护审计与版本绑定，不属于本方案。
