# 剩余工具模型协议综合方案

日期：2026-12-15。状态：**三批10工具已完成实施/维持现状核对（预算、提交成功结构及三个偏好工具按建议保留）**。实施及定向验证见 [分批实施记录](remaining-tools-protocols.md)。以下现状为方案形成时快照。方案agent仅静态核对与编写本文，未修改业务代码、测试、夹具或其他文档，未运行测试、评测、真实请求或访问业务库。本文不新增会话状态、摘要、阅读台账、候选池、自动修复或强制查询能力。

## 一、全部实际注册工具及覆盖

按 `travelagent/tools.py` 的 DATA_TOOL_SPECS、APPLICATION_TOOL_SPECS、PREFERENCE_TOOL_SPECS 核对：10个数据工具、7个业务工具、3个条件可用偏好工具，共20个。read_note_image仅在image_reader可用时进入SDK；偏好工具仅在相应账号能力开放时注册，混合任务续跑可暂不开放。Python内部publish_waiting/submit_itinerary便利方法、旧Workflow工具及供应商MCP方法不额外计入统一旅行Agent的20项。

| 工具 | 本文形成时的状态 | 覆盖位置 |
| --- | --- | --- |
| search_notes | 已实施 | [搜索协议](search-notes-protocol.md) |
| read_note | 已实施 | [正文协议](read-note-protocol.md) |
| read_note_image | 已实施核心 | [读图协议](read-note-image-protocol.md)，截断元信息扩展仍独立可选 |
| resolve_place | 剩余方案 | 本文二 |
| query_weather | 剩余方案 | 本文三 |
| query_route | 已实施核心 | [四工具实施](structured-tool-protocols.md)及原方案 |
| query_rail | 已有待实施方案 | [铁路方案](query-rail-protocol-plan.md)，不重复设计 |
| query_flights | 已实施核心 | [四工具实施](structured-tool-protocols.md)及原方案 |
| search_hotels | 已实施核心 | [四工具实施](structured-tool-protocols.md)及原方案 |
| query_hotel_quote | 已实施核心 | [四工具实施](structured-tool-protocols.md)及原方案 |
| calculate_budget | 剩余方案，推荐保持业务结构 | 本文四 |
| read_evidence | 已有各工具回读兼容，缺统一包装方案 | 本文五，承接已有投影，不重做供应商协议 |
| read_itinerary_version | 剩余方案 | 本文六 |
| submit_itinerary | 已有成功短回执及可信来源补全，缺完整协议判定 | 本文七，推荐保留现有成功/错误行为 |
| update_trip_request | 剩余方案 | 本文八 |
| ask_user | 已有待实施方案；修改agent本轮负责实施 | [提问方案](ask-user-protocol-plan.md)，本文不改其实现或状态文档 |
| present_candidates | 已有待实施方案；修改agent本轮负责实施 | [候选方案](present-candidates-protocol-plan.md)，本文不改其实现或状态文档 |
| remember_preference | 剩余方案，推荐维持确认载荷 | 本文九 |
| update_preference | 剩余方案，推荐维持确认载荷 | 本文九 |
| forget_preference | 剩余方案，推荐维持确认载荷 | 本文九 |

这份表是方案编写时的状态快照。交互工具并行实施完成后以其实施记录为准，不将本文视为验收报告。铁路方案已核对其单来源、报价/参考日期、coverage、计价单位与独立新鲜度设计；不把其30分钟应用复核策略迁到下述工具。

## 二、resolve_place：保留歧义，业务卡片只一份

### 现状

`InsightSources.resolve_place()` 以目标城市与名称检索，按POI ID去重，优先采用规范化同名匹配，否则保留搜索匹配。仅单个匹配时补详情；多个匹配顶层ambiguous，缺详情或坐标时保留partial/unknown。证据状态按每个地点有无location决定，顶层ambiguous仍可包含verified坐标证据。places[]与evidence[].data重复id/name/address/location/adname，candidate_id目前只在证据data且可为null。

### 建议目标（合成完整外壳）

```json
{
  "status":"ambiguous", "result_reference":"r_place", "source":"amap",
  "queried_at":"2026-12-15T02:00:00+00:00", "expires_at":1797904800,
  "scope":{"city":"上海", "name":"合成公园", "candidate_id":"c1"},
  "data":{
    "places":[
      {"id":"p1","name":"合成公园东门","address":"合成路1号","location":"121.49,31.22","adname":"合成区","candidate_id":"c1","evidence_id":"e1"},
      {"id":"p2","name":"合成公园西门","address":"合成路2号","location":"121.48,31.22","adname":"合成区","candidate_id":"c1","evidence_id":"e2"}
    ],
    "evidence":[{"id":"e1","reference":"p1","status":"verified"},{"id":"e2","reference":"p2","status":"verified"}]
  },
  "evidence_ids":["e1","e2"]
}
```

从卡片删除的是证据目录的完整data副本，卡片坐标/完整地址/行政区均保留；candidate_id仅从实际保存证据转入，未知保持null或省略，不从当前候选名称猜配。目录保留原reference，不把POI ID当候选ID；来源和批次查询时间在顶层。顶层status不被每项verified覆盖，不因多个相近坐标自动消歧、自动换地点。

不改供应商查询、同名匹配、详情失败保留部分结果的行为。卡片新增evidence_id关联原证据，旧reference/ID和完整快照保留本机。地点坐标是供应商实际结果，不能继承scope名称或用户描述后省略；query_route仍使用选定地点的经纬度原值。来源ID/候选归属和行程可信快照补全使用现有宿主路径，不能让轻量目录遮住完整来源。

工具描述补ID关联和ambiguous不代表坐标无效；system prompt已有同名地点澄清规则，原则上不改。未知坐标不置0、不自动调用备用供应商，不加地图15分钟复核或分页。

## 三、query_weather：保留逐日事实与未知，不把批次状态当每日预报

当前按输入日期去重，取可用天气字段的同日casts，逐日提供原cast和来源状态/原引用/查询时间，同时在evidence.data复制cast。无预报日期保留pending_update及missing；有部分日期成功顶层partial，全无可用时unknown。返回cast可能有date/week等附加字段，投影不白名单误删实际条件。

建议（合成）：

```json
{
  "status":"partial", "source":"amap", "result_reference":"r_weather",
  "queried_at":"2026-12-15T02:00:00+00:00", "expires_at":1797904800,
  "scope":{"city":"上海","dates":["2026-12-20","2026-12-21"]},
  "data":{
    "weather":{
      "2026-12-20":{"date":"2026-12-20","dayweather":"晴","nightweather":"多云","daytemp":"12","nighttemp":"6","status":"verified","evidence_id":"e3"},
      "2026-12-21":{"status":"pending_update"}
    },
    "evidence":[{"id":"e3","reference":"weather:上海:2026-12-20","status":"verified"}]
  },
  "evidence_ids":["e3"],
  "missing":[{"category":"weather","date":"2026-12-21","status":"pending_update"}]
}
```

逐日条目保留天气、原温度类型/单位和日期、每日status；去掉其重复source/reference/queried_at，改evidence_id。批次source和queried_at只作来源批次元信息，原证据的准确时间仍保留本机。date即使与字典键相同，首版不额外删；不将温度字符串强转、补天气或推断查询时尚不可得的未来预报。

行程weather已有source/reference/queried_at或evidence_ids展示契约，**工具新形状不直接覆盖行程Schema**。模型按采用日期带既有evidence_ids，宿主在提交/展示按可信来源补回原引用和时间；保留旧逐日来源结构。system prompt当前要求保存逐日来源和时间，只需最小补明这些字段可从证据ID解析，或优先在工具/提交描述说明，不能让模型凭空生成时间。这项应与实际提交显示适配一起验证。

## 四、calculate_budget：推荐保留汇总，不按同值强行删字段

当前读取已确认人数/预算，校验费用条目并计算全团/人均、已列/完整必要费用、可选/预算外小计、未知必要项及超支。模型回执已去掉items，scope为空。total_*与listed_*在没有未知必要项时相等，但添加未知必要费用后其上界含义不同；全团与人均、上下界也不能按相等删。

建议目标保持当前语义（以下数值为合成示意，展示全部需要保留的字段类别）：

```json
{
  "status":"calculated",
  "data":{
    "total_low_fen":60000,"total_high_fen":60000,"per_person_low_fen":30000,"per_person_high_fen":30000,
    "listed_total_fen":60000,"listed_total_high_fen":60000,"listed_per_person_fen":30000,"listed_per_person_high_fen":30000,
    "status":"estimated_within","budget_fen":100000,"budget_kind":"target","minimum_excess_fen":0,
    "unknown_required_items":[],
    "optional_costs":{"total_low_fen":null,"total_high_fen":null,"per_person_low_fen":null,"per_person_high_fen":null},
    "excluded_costs":{"total_low_fen":null,"total_high_fen":null,"per_person_low_fen":null,"per_person_high_fen":null}
  },
  "scope":{},"evidence_ids":[],"queried_at":"2026-12-15T02:00:00+00:00"
}
```

保留实际assumptions等已有非items字段（若有），空missing仅可按通用可选规则省略。所有金额是整数人民币分或null，不把null改0，不按人数遗漏自动补预算。total_*字段实际为完整必要费用的可计算区间，不误称完整所有消费。unknown_required_items是原费用位置标记，不改成新费用账本或证据ID。

invalid_arguments保留field/expected/detail，尤其预算误填per_person_fen时必须继续提示per_person_low_fen。试算不保存行程，预算硬上限拒绝/警告逻辑不因返回精简改变。工具描述/system prompt无需为此新增字段表。**结论：无需业务Schema改造**，最多统一省略空回执字段，不宣称有显著压缩收益。

## 五、read_evidence：只精简包装，沿用被读工具的投影

已实施的笔记、图片、路线、航班及酒店结果已有各自投影；铁路待其方案实施。当前整份回读有外层status和data.status、scope.reference和data.reference重复。内层result.queried_at是原查询，外层queried_at是本次本机回读，不能合并时间。单证据、历史snapshot与分页是不同范围。

建议模型回执包装（整份结果合成示意，内层使用对应工具完整轻量协议，省略号不用作实际字段）：

```json
{
  "status":"available", "queried_at":"2026-12-15T03:00:00+00:00",
  "scope":{"reference":"r_place"}, "evidence_ids":[],
  "data":{
    "expires_at":1797904800,
    "result":{
      "status":"verified","source":"amap","result_reference":"r_place",
      "queried_at":"2026-12-15T02:00:00+00:00","expires_at":1797904800,
      "scope":{"city":"上海","name":"合成园林"},
      "data":{"places":[{"id":"p1","name":"合成园林","evidence_id":"e1"}],"evidence":[{"id":"e1","reference":"p1","status":"verified"}]},
      "evidence_ids":["e1"]
    }
  }
}
```

只在模型序列化副本删除与外层一致的data.status，以及与scope.reference严格一致的data.reference；保留不一致的旧字段，不能隐去原别名定位。data.expires_at是回读控制继承原有效期所需，宿主完整对象不得删除。内层result_reference对笔记分页有用途，虽与scope.reference可相等仍保留。没有已知原expiry不补算；历史snapshot不虚构新7天期限。

单证据目标保持 `{"status":"available","data":{"evidence":完整单条来源},"scope":{"reference":"e1"},...}`；它没有业务列表副本，**完整data不能被递归轻量化删空**。历史行程证据使用snapshot并保留version；无效section/offset、不可读/到期状态保留。非笔记结果不能套用body/comments分页。

实施建议仅在build_toolkit内容序列化、历史输出投影做包装精简，ApplicationToolHost.read_evidence返回的完整控制对象、commit_run继承expiry、别名定位不改变。首次/旧幂等回执/嵌套read_evidence都应用对应工具投影，避免把完整旧payload重新展开。不新增任意URL读取、自动供应商刷新或回读目录能力。工具描述说明包装状态在顶层；system prompt无须因删除同值包装改写。

## 六、read_itinerary_version：保留内容，避免版本来源重复展开

现有无version时返回number/parent/name索引；有version可整版或指定overview/transport/lodging/days/budget/weather/missing。旧结构通过展示适配兼容。顶层与data.status同为snapshot/unavailable等；scope.version与data.number是请求与结果，通常同值但number还用于实际定位，不宜删实际number。

建议合成目标：

```json
{
  "status":"snapshot","scope":{"version":2,"section":"days"},"evidence_ids":[],
  "queried_at":"2026-12-15T03:00:00+00:00",
  "data":{"number":2,"parent":1,"section":"days","result":[{"date":"2026-12-20","activities":[{"name":"合成园林","evidence_ids":["e1"]}]}]}
}
```

只删除同值data.status，不删scope/number/parent/实际section。不传version时保持data.versions索引；未知version或section继续unavailable/invalid_arguments，不凭最新版本猜测。保留完整活动、约束、已保存预算/日期和版本链，不在此工具生成摘要或自动修订。

整版模型输入的来源目录可以按已实施工具协议轻量化；但lodging_quotes、weather等业务字段仍需一份能用的内容。以可信来源ID关联，不能仅保留目录又同时删掉报价业务载荷，导致基准修订没有必要信息。无法辨认的旧自定义来源保守保留；定向回读某版本的完整来源需求仍通过原来源读取路径提供，不新增section=evidence参数。

持久版本及HTTP/页面完整展示不改，不因当前来源7天过期删除版本快照；读取旧版不能续期工具短期事实或把历史价格视为当前已核实。模型副本精简涵盖旧检查点/本轮回读，保留本轮主动读取内容的业务用途，不自动加入新的行程L2算法。

工具描述仅补来源目录可用ID映射、内容仍是历史快照；system prompt当前已有base_itinerary.version及按需回读规则，保持。

## 七、submit_itinerary：保持已交付成功回执，不重新展开行程

当前已去掉成功scope.result，历史与重放有compact_submit_receipt兼容；预算回执排除items和assumptions。因此不应把旧scope中整份行程回显当成尚未修复。实际提交仍保存完整版本、父版本、可信完整来源，并重算预算，错误保持field/expected/detail。

建议目标延续当前（合成预算只展示一组示意，实际返回完整现有汇总）：

```json
{
  "status":"submitted","data":{"number":2,"parent":1,"budget":{"status":"unknown","total_low_fen":60000,"total_high_fen":null,"unknown_required_items":[1]}},
  "scope":{"parent":1},"evidence_ids":[],"queried_at":"2026-12-15T03:00:00+00:00"
}
```

首版继续保留parent在scope和data的少量重复，不为几个标量再改契约；金额各口径按calculate_budget理由保留。错误不应投影成submitted；只有真正保存后才返回版本号。已有note_source_issue等待优先时，返回的是来源选择问题，须沿交互方案保留完整metadata控制及短正文，不能假装保存了版本。偏好确认互斥同样不绕过。

模型输入的ToolCall.result仍可能很长，它是模型实际提交内容及审计证据；本方案不裁剪或删除调用，不破坏调用/result配对，也不新增“按diff提交”能力。历史版本内容需要时走read_itinerary_version，成功回执不带result或新增摘要。

**结论：无需新的成功业务Schema**。仅在后续统一序列化清理中可省略空missing，继续现有旧回执和非成功分支兼容。工具说明/system prompt已按submitted及data.budget确认保存，保持。可信来源补全的事实工具实施与本轮交互实现各自维护，本文不再重构。

## 八、update_trip_request：只去掉模型patch回显，保留实际合并结果

当前scope.patch与data.request有重合，但data.request是完整合并后的已确认状态，含旧日期/人数/偏好与格式换算；不是原patch复制。`merge_request()`还输出issues，可能清理无效字段或换算预算。不能根据输入直接伪造“更新成功字段”，也不能只返回用户patch让模型漏掉合并后的限制。

建议目标（合成）：

```json
{
  "status":"updated","data":{"request":{"destination":"上海","start_date":"2026-12-20","end_date":"2026-12-21","travelers":3,"preferences":["慢节奏"]},"issues":[]},
  "scope":{},"evidence_ids":[],"queried_at":"2026-12-15T03:00:00+00:00"
}
```

仅模型序列化副本令scope={}，完整patch仍在本机tool.arguments、原ToolCall.input和用户事件；data.request/issues完全沿用真实合并结果，不引入变更摘要、diff列表或最新状态裁剪。issues即使为空首版保留，非空继续指导澄清。人数、日期、锁定/已选条件不因去重回退；账号长期偏好不能写进本轮patch冒充用户指定。

直接host.invoke与Store业务状态不变；重放用原回执不再次合并或增长revision。历史旧回执同步模型侧去scope.patch，但不改原用户表达或最新application_context。即使下一次模型请求最新状态还有request，也是不同用途；本方案不为消除跨消息重复改变状态装载。来源等待/偏好互斥沿实际工具现状，不把updated当作偏好已保存。

工具描述补“回执是实际合并结果，不回显patch”；现有system prompt要求先保存新条件，保持。此项收益取决patch长度，不能预设大幅成本下降。

## 九、三个偏好工具：推荐保留确认载荷，不为小字段重复改控制协议

三工具仅按用户明确意图提议remember/update/forget；验证category、expected_revision和精确旧原文，写waiting=preference_change等待本人approve/reject，不直接更新账号偏好。已有等待点拒绝重复提议；update新旧相同可返回ok/already_current，旧revision/原文不匹配返回invalid_arguments及当前值/版本。

成功目标首版保持当前完整协议，示例为update：

```json
{
  "status":"waiting_user","data":{"operation":"update","category":"lodging"},"scope":{},"evidence_ids":[],
  "queried_at":"2026-12-15T03:00:00+00:00",
  "waiting":{"waiting_id":"w_pref","type":"preference_change","payload":{"operation":"update","category":"lodging","expected_revision":2,"old_value":"优先双床房","new_value":"仅在带孩子时优先双床房","resume_trip":true}}
}
```

- remember使用operation=remember、空类别的old_value=null及实际new_value；forget使用operation=forget、实际old_value和new_value=null。resume_trip只在用户混合任务且实际提议携带时出现，不默认补true。三者共享同类完整确认载荷，不同语义不能合为自动写偏好工具。
- 当前只有operation/category两个短字段在data与waiting.payload重复，旧/新偏好正文各仅一份。完整metadata.waiting是运行时控制副本，不是额外模型正文。默认无需为了这两个标量迁移payload位置、增加摘要或变更客户端。
- 工具正文若将来必须再精简，可独立选择删除data中两个重复标量并保留waiting.payload唯一完整提议；**不默认实施**，也不顺便套ask_user的短waiting导致偏好提议从模型可见正文消失。与交互工具的序列化helper要显式按工具名区分。
- build_toolkit完整metadata、Runtime等待信号、Harness本人决定校验、账号revision/冲突、HTTP页面old/new展示、混合任务续跑和receipt均保留。无论正文怎样投影都不能将waiting_user误报记忆已生效，不能由历史文字授权。
- 偏好工具特殊幂等：当前已处理proposal返回proposal_already_processed，而非普通业务工具重放重新创建等待；沿用现状，不用通用重放helper恢复一个已确认/拒绝的偏好。取消、过期账号revision和跨账号确认保持原校验；等待点不套来源7天新鲜度。

工具描述/system prompt已经强调精确定位、人工确认及resume_trip，首版不改。v0.1 runner保存账号偏好快照，但当前catalog/FixedPlanner未定义完整的三工具人工确认案例，不能据其通过宣称偏好变更已覆盖。账号/混合任务确认需要沿现有多用户专项测试另行验证，不新增tool_fixtures模拟最终回执，也不改普通业务评分。

## 十、共同实施边界与下游保真

1. 数据工具resolve_place/query_weather继续先通过DataToolHost保存完整标准化结果，再生成模型投影；首次、幂等重放、整份read_evidence、旧检查点及嵌入证据共用同一语义helper。证据ID/原引用不重造，不按位置猜配；冲突或缺ID时保守保留原项并给有界提示。
2. 外部source/reference/准确时间、本机完整快照、HTTP展示和历史版本不因模型目录精简丢失。只读事实和报价仍是查询快照；新增原expiry可见性不等于供应商保证有效。7天短期记录有效期、会话/凭证环境隔离及取消/超时沿用，不接触运行库或扩大外部导出。
3. 业务工具包装精简放在build_toolkit序列化和历史模型副本边界，内部host返回/事务/checkpoint完整对象保留。先提取真实waiting到metadata再投影正文。SDK Anthropic formatter只发送ToolResultBlock.output，metadata不计第四份正文；现有笔记/图片的送模副本来源投影继续，但不从送模副本重建控制等待。
4. 内嵌来源目录可以轻量，显式单证据回读和必要业务报价/行程内容必须可用。宿主提交按可信来源ID补全完整快照，不能让模型提供的同ID轻量目录挡住完整来源，也不能相信其同ID伪造价格。原调用/result ID配对、用户原表达与接受事件保留，不做新增ToolCall.input裁剪。
5. 状态不是可任意统一字段：ambiguous/partial/unknown/pending_update、waiting_user、snapshot、updated、calculated/submitted含义各异。空missing可以省略但未知值/必要费用/日期缺口不可删；不设通用“全部verified”归一或一次性全工具Schema。

## 十一、现行评测边界、建议验证与限制

`evals/v01/runner.py` 使用真实Harness；notes_query是供应商MCP形状，但insights=Fixtures的地点/天气等是**适配器方法边界的标准化替身**，并不经真实高德适配器重新解析。FixedPlanner和checks从完整SQLite/业务视图读取，真实规划模型才消费投影后的SDK工具正文。不要笼统说所有夹具都是MCP原始响应。

- Fixtures.resolve_place当前返回place单对象（不是生产places数组），Fixtures.query_weather默认只回pending_update字典，无成功证据；现有v0.1通过不足以证明上述新成功投影正确。不能在投影中凭空构造地点/天气证据来填平差异。
- 不把供应商或完整标准化夹具升级为最终轻量Schema。建议为生产成功/歧义/部分缺失形状增加专用本机替身，调用正式适配器并观察实际ToolResultBlock；若之后独立提升v0.1保真度，改标准化输入及对应业务断言，不提前灌入最终回执，不放宽评分。
- 所有内部完整结果/HTTP视图保持后，业务工具的v01状态/版本/预算/问题/偏好断言原则上继续使用。trace本机tools与visible_model_steps有意不同，本方案只说明边界，不新增trace架构改造或外部导出。

实施后按用户授权范围进行专项验证：

| 类别 | 必须覆盖 |
| --- | --- |
| 地点 | 多匹配/单点补详情失败、有/无坐标、完整地址、candidate_id/POI ID区分；来源映射和正式路线调用 |
| 天气 | 日期去重、部分/全缺、原天气/温度类型、逐日来源/时间还原、行程提交展示；未知不造预报 |
| 预算/提交 | 完整vs已列、全团vs人均、上下界、unknown、可选/预算外、硬上限与非法字段；非成功等待分支不生成假版本 |
| 本机读取 | 整份/单证据/snapshot/分页/别名，原expiry及跨会话；重复包装精简不删业务载荷、旧版本不改写 |
| 需求 | 合并/换算/无效字段issues、旧条件保留、重放不再合并；用户patch及原表达审计完整 |
| 偏好 | remember/update/forget、revision/原文冲突、已处理提议、人工approve/reject、账号归属/取消/混合任务续跑 |
| 历史与集成 | 首次/同工具ID/事件幂等、同轮跨轮旧checkpoint、当前元数据与SDK事件、HTTP页面；固定模型消费实际投影而非只读SQLite |

本次没有运行这些验证，不声明真实模型质量、兼容性或输入成本结论。无需改动的预算/提交/偏好部分也不应为凑统一改造强行生成代码。

## 十二、需用户决定的实质问题

核心方案不依赖额外业务授权即可评审。建议首版：实施地点/天气成功投影、读取工具的同值包装精简和需求patch回显删除；预算/提交成功结构与三个偏好工具保持现状。

仅以下扩展需要另外选择范围：是否把偏好两个短字段也精简（收益有限，建议暂不做）；是否独立提升v0.1地点/天气生产形状覆盖（有助验证，不能冒充模型Schema升级）；是否进一步压缩行程版本内部业务内容（可能影响修订信息，建议本轮不做，只轻量来源目录）。这些都不构成自动重写业务状态、扩大评测或真实调用的授权。
