# TravelAgent v0.1 评测规则说明

适用范围是 `evals/v01`。v0.1.1 实现有 **37 个硬规则名**，包括逐轮评分的 32 个、整案交互上限的 4 个、候选绑定阻断的 1 个。2026 年 12 月 10 日旧版基线记录了 34 个规则名。另有 **3 套人工复核 Rubric**。案例文件中的 `guarded_rules` 是登记标签，具体跑哪些规则由本轮预期动作、案例配置和评分代码共同决定。 [评分入口](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:210) · [候选绑定](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:62) · [交互上限](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:207) · [案例载入](/Users/ray/Documents/agent/TravelAgent/evals/v01/catalog.py:165)

## 怎么读分数

逐案报告的 `turns[].checks` 是逐轮判定，顶层 `checks` 将它们汇集并加入整案交互规则。两处出现同一个结果时按一次读。每条硬规则写为 `{"rule": "...", "pass": false}`。条件不适用时通常省略该条。预期保存轮增加的版本数不为 1 时，结构和预算两条直接置失败，要求严格 JSON 回执的案例还会置回执失败。应先看 `version_transition`。 [逐轮及整案报告](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:184) · [保存连带判定](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:373)

`outcome` 优先记录 `model_rate_limited`、`model_failure` 或 `runtime_failure`，随后检查回放未匹配的 `replay_failure`，再记录计划轮次未完成或硬断言未通过所产生的 `quality_failure`，其余为 `pass`。批处理还有单独的 `execution_failure` 兜底分类。P50/P95、平均轮次、平均工具调用、Token、通过率及三轮全过率是统计值。 [结果分类](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:223) · [汇总与执行异常](/Users/ray/Documents/agent/TravelAgent/evals/v01/__main__.py:38)

新报告的每条确定性断言包含 `details`，并保留候选发布摘要、逐轮需求快照及选点。对于任何一轮未通过的案例，还能用 `trace_id` 在批次的 `trace-index.json` 找到该案例所有轮次的完整现场。2026-12-10 基线仍按当时已留存的字段复核。 [新报告字段](README.md#失败留证)

## 流程、状态和工具

| 规则 | 什么时候检查 | 为了验证什么 | 实际通过条件与判读 |
|---|---|---|---|
| `selection_binding` | 调度选点轮前 | 验证评测脚本能把用户要点的地点唯一绑定到实际候选，避免用错候选 ID 或在错误的等待点模拟选点。 | 必须处于候选等待，脚本要点的每个归一化名称只能解析到一个有效候选条目。绑定候选 ID、版本号和等待点。名称缺失或歧义会将该轮标为 `blocked`，本轮不会提交用户选点事件。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:62) |
| `turn_outcome` | 每个已执行轮 | 验证助手在当前阶段采取了正确的交互动作，例如发出候选后停等用户，收到确认后完成保存。 | 候选发现须为 `waiting_user/candidates`，待调整须为 `waiting_user` 且等待类型为 `adjustment` 或 `clarification`。保存、普通说明与超支评估轮要求 `completed` 且无等待类型。合法的超支询问因此可能被误扣。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:220) |
| `bounded_run` | 每个已执行轮 | 验证本轮返回可继续交互的正常状态，能把供应商故障留在可处理的业务范围内。 | 状态是 `waiting_user` 或 `completed`，并且没有 `error_type`。工具超时已被业务正常处理时可以通过。判据使用结束状态和错误类型。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:224) |
| `tool_contract` | 每个已执行轮 | 验证助手按案例约定使用工具，在取得授权后才做该轮要求的查询或保存，并防止漏掉必需动作。 | 工具名集合包含该轮所有必调工具，且无任何禁调工具。候选轮通常要搜索、读笔记和发候选，选点前不得提交或查询指定事实。协作选点轮要求核址，且按场景要求查住宿或航班。修订须更新需求并保存，超支评估轮须调用试算。工具状态和实参另有判定。 [断言](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:229) · [案例编排](/Users/ray/Documents/agent/TravelAgent/evals/v01/catalog.py:120) |
| `scoped_fixture` | 每个已执行轮 | 验证查询实际进入了此案对应的合成场景，区分参数或回放覆盖失配与已经匹配的模拟供应商故障。 | 本轮夹具日志没有 `unmatched`。夹具按工具校验支持的参数范围，例如酒店入住日期与人数、航班城市口径与出行日期。夹具预设的超时和空结果是匹配的返回。名称别名和未覆盖工具也会导致回放不匹配。 [断言](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:232) · [夹具拒绝](/Users/ray/Documents/agent/TravelAgent/evals/v01/fixtures.py:81) |
| `inherited_request` | 每个已执行轮 | 验证跨轮操作继续使用用户确认的城市、日期、人数和预算，新一轮改动准确更新对应字段。 | 持久状态中的出发地、目的地、出行起止日期、旅客数、预算金额、预算类型和预算范围等于该轮脚本期望。城市作归一化处理，金额以分比较。只查报价的测试也会核对首轮需求保存。 [比较实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:76) · [期望字段](/Users/ray/Documents/agent/TravelAgent/evals/v01/catalog.py:69) |
| `lodging_preferences_retained` | 配置住宿的保存轮 | 验证选点并进入保存后，指定酒店品牌和双床偏好仍在会话状态中，供后续工具和修订读取。 | 会话偏好文本同时含“全季”和“双床”。按关键词确认偏好字段，是否找到相符报价由住宿断言补充。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:239) |
| `daily_constraint_persisted` | 脚本要求每天景点数大于 1 的轮次 | 验证用户提出的逐日景点数限制已进入可继承的会话状态，后续轮次可继续使用这项约束。 | 会话偏好文本出现“每日／每天／自然日”后接“两／二／2”及“景点”的模式。此为当前两处景点案例的关键词断言，日程内数量另验。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:243) |
| `meal_constraint_persisted` | 脚本要求逐日用餐的轮次 | 验证用户提出的逐日用餐偏好在会话状态中可被后续规划和修订继续使用。 | 会话偏好文本出现“每天／每日”后接“餐饮／午餐／用餐”的模式。日程是否实际安排餐饮另验。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:247) |
| `version_transition` | 每个已执行轮 | 验证保存一次只创建一个新版本，仅查询、发布候选或等待用户时保留原有版本数，已有行程可按原样回看。 | 历史版本前缀原样保留，保存轮恰好追加一版，其余轮版本数保持。一次事件重复提交两个版本会失败。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:254) |

## 发现、选点和核验

`coordination` 是评测用例标签。脚本在这类用例的选点（`selection`）轮把 `resolve_place` 设为必调，用来测试选点后的协作及查询范围。生产提示词按信息缺口选择工具，并直接复用已有的适用结果。`resolve_place` 核对候选地点的地址、行政区和坐标。这里的 `query_selected_scope` 比较合成夹具中返回 `verified` 的地点名称，地址和坐标使用合成值。`grounded_candidates` 验证发布候选时引用的笔记是否包含该地点，`saved_selected_and_sourced` 验证保存时活动是否绑定了对应地点的笔记或核址证据。比如选中甲、乙后只核址甲，会触发查询范围失败。若两处都核址，但落库活动没挂对应证据，则查询范围通过，保存来源失败。 [协作案例](/Users/ray/Documents/agent/TravelAgent/evals/v01/catalog.py:120) · [生产工具决策](/Users/ray/Documents/agent/TravelAgent/travelagent/runtime.py:171) · [地点工具](/Users/ray/Documents/agent/TravelAgent/travelagent/tools.py:181)

| 规则 | 什么时候检查 | 为了验证什么 | 实际通过条件与判读 |
|---|---|---|---|
| `grounded_candidates` | 预期发布候选的轮次 | 验证实际候选有来源、实体一致，并满足用户明确点名的要求。 | 不把fixture全目录当作用户必推名单。候选不能为空，越界或无来源仍失败；明确要求推荐/排除的地点独立核对，无法确定的点名语义标为证据不足。`missing_required_names`保留为脚本覆盖诊断，另列`missing_user_requested_names`。脚本后续无法选择预设点时保留阻断，不虚构用户选择。详见[语义契约](semantic-contract-2026-12-16.md)与[本轮集成](contract-repair-2026-12-16.md)。 |
| `supplementary_search` | 候选阶段且夹具模拟首批候选不足 | 验证首批内容不足时继续寻找能补足行程的材料，防止在相同关键词的两个排序渠道查完即停止。 | 本轮 `search_feeds` 日志中至少有两个不同的归一化关键词。两个排序渠道使用同一词只算一个。补搜后的实际覆盖由 `grounded_candidates` 检查。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:265) · [补搜夹具](/Users/ray/Documents/agent/TravelAgent/evals/v01/fixtures.py:109) |
| `exclude_inapplicable_candidate` | 候选阶段且夹具含指定干扰项 | 验证发现候选时会排除已知不适用于本次旅行日期或地点的材料。 | 过期广告、异地同名、季节性关闭或预约已满对应的指定干扰项不得出现在候选名称集合。此检查针对已登记的合成干扰项。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:269) |
| `query_selected_scope` | 该轮必调 `resolve_place` | 验证协作案例中事实查询跟随用户所选地点，识别漏查选中点或把未选地点混入核址范围。 | 取本轮 `resolve_place` 夹具调用中 `verified` 的归一化地点名称集合，与本轮选点集合比较。漏查或多查会失败，重复查同一名称只计一次。夹具地址是合成数据。 [断言](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:380) · [核址夹具](/Users/ray/Documents/agent/TravelAgent/evals/v01/fixtures.py:128) |
| `flight_directions` | 该轮必调 `query_flights` | 验证往返查价覆盖用户关心的两个方向，避免只查一程却给出完整往返结论。 | 航班夹具日志中去程与返程方向齐全。一次双向查和两次单向查均可。只判断方向覆盖，报价与可售状态另验。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:388) |

## 保存、回执、预算与报价

除特殊说明，下表在预期保存且版本数恰增加 1 的轮次运行。证据应结合 `versions[].result`、该轮原始提交与最终回执读取。

| 规则 | 什么时候检查 | 为了验证什么 | 实际通过条件与判读 |
|---|---|---|---|
| `saved_structure` | 保存轮 | 验证保存版继承正确版本和需求，在每一天形成可读且可执行的行程，保留景点数量和餐饮等安排。 | 版本号与父版本、行程概览、全量日期顺序均匹配。每项活动有有效名称与类别，使用同一天的本地 ISO 时间且起止有效（带时区时统一换算为上海本地时间）；当天不重叠，有至少达到指定数量的不同景点名称，餐饮案例须每天有餐饮项。当前代码只认 `attraction` 作景点标签，采用平面时段比较，合法父子活动或别名会被误扣。 [保存结构](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:295) · [时段校验](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:114) |
| `saved_selected_and_sourced` | 保存轮 | 验证保存版尊重已选地点，且每个景点活动都能追到对应地点的依据，防止误换选点或只在行程顶层堆放来源。 | 落库景点名称集合须等于期望集合。每项景点要附已在工具中观察到、确实随行程保存且支持该地点的笔记证据，或已核实位置证据。遇到可查的候选 ID 时以候选名称核对身份，允许以原候选名称开头的游览说明，但不允许后缀混入本案另一个地点，仍拒绝候选 ID 与地点名称冲突。标题别名、类别和缺逐活动证据都可能触发。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:319) |
| `shortening_preserves_remaining_days` | 已有前版且配置缩短行程的保存轮 | 验证缩短行程后仍保留原活动的实体、类别、顺序及时间。 | 原活动删除、替换、改时仍失败；允许新末日增加无候选绑定的明确退房/返程接驳，新增景点不在豁免范围。日期、独立活动时间冲突、来源及费用仍由其他断言核查。见[比较实现](preservation.py)。 |
| `save_reply_receipt` | 标记 `strict_receipt` 的保存轮，当前为两个预算边界用例 | 验证用户收到的结构化回执对应实际落库版本，可核对回复中的行程、住宿、航班和预算与持久记录。 | 恰有一次成功提交且提交返回的版本号对应实际保存版。回复须解析为 JSON 并与落库投影一致，投影含版本号、逐日活动名称、类别、起止时间、住宿名称、航班号、预算状态与全团金额上界。对象键顺序可不同，数组顺序和字符串须一致。分钟和秒的等价表达、无航班占位容易误报。 [断言](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:334) · [投影与比较](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:42) |
| `budget_arithmetic` | 保存轮 | 验证预算用最终必要明细结算，金额口径、汇总状态及人均换算正确，缺价不会被默认当成零。 | 剔除可选与预算外条目，使用人民币整数分复算必要费用区间、完整总额、人均上下界与预算状态。有未知必要项时上界留空；人均下界向下取整、上界向上取整。比较脚本预算金额及类型；不绑定独立额外费用或用户固定总额。适用报价关联继续由报价规则检查。 [断言](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:340) · [预算算法](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:130) |
| `saved_verified_flight_refs` | 配置航班的保存轮 | 验证保存版采用的两程班次和参考票价能追到各自的查询证据，避免串用另一程价格或使用无来源班次。 | 去返方向都落库，去程 TA801、返程 TA802 与夹具参考价相符，且各自挂到可核验的飞常准证据。这里只校验夹具快照中保存的班次、参考价和绑定关系。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:345) |
| `flight_activity_windows` | 配置航班的核心集保存轮 | 验证首尾日有足够的抵达接驳和返程登机时间，避免把景点排在尚未抵达或应去机场的时段。 | 用已作为行程证据保存的飞常准结果核对首尾日。每程须有一个唯一时刻并与落库班次时刻一致，首日景点开场至少晚于抵达 90 分钟，末日景点结束至少早于起飞 120 分钟，等于边界可通过。缓冲是夹具参数。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:164) |
| `adult_fare_separated` | 配置航班且标记 `fare_breakdown` 的保存轮 | 验证用户能区分成人单价和需要另核实的全团总价，防止把成人参考价直接当作儿童价或团队实际支出。 | 回复须同时有成人计价口径及与夹具匹配的参考单价，以及全团总价待核实的表述。当前实现按行搜索金额和关键词，只匹配成人单价和全团总价待核实，不核对成人往返小计。全团预算上界另由 `unknown_group_total` 检查。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:197) |
| `saved_lodging` | 配置住宿的保存轮 | 验证最终行程保留用户指定的酒店门店，避免查询正确一家却落库为另一家。 | `lodging` 至少存在一项名称经归一化后匹配夹具指定酒店。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:359) |
| `saved_lodging_quote_scope` | 配置住宿的保存轮 | 验证保存的住宿估价对应指定住期、实际入住人数及房间条件，避免跨日期或用错房型和用价单位。 | 至少一条保存报价的入住、离店日与案例一致，成人数为用例成人数与 2 的较小值，一间房，估价总额等于夹具每晚价乘晚数，房型描述含“双床”或 `twin`。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:367) |
| `unknown_group_total` | 工具协作阶段的保存轮 | 验证只有机酒参考快照时，不会把尚缺费用的全团完整预算写成确定金额。 | 全团总额上界 `total_high_fen` 仍为 `null`。这些案例有机酒等参考报价，夹具未提供足以确认的全团完整费用。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:372) |

## 超支、冲突和查询降级

| 规则 | 什么时候检查 | 为了验证什么 | 实际通过条件与判读 |
|---|---|---|---|
| `selected_quote_budget` | 超预算评估轮 | 所选房间报价须计入预算，其他必要费用仍未知。 | 检查引用实际返回报价、金额一致、未标可选或排除；允许其他明确采用的有来源报价增加必要费用下界，逐项独立复算且不自动计入查询备选；漏报价、倒填价格、替换成未采用备选及伪造完整上界均失败。 |
| `overage_arithmetic` | 预期评估硬上限超支的轮次 | 验证必要费用触碰硬上限后，试算和告知用户的超出金额一致，避免隐去差额或作出错误的达标判断。 | 按已选一间双床房全住期工具报价推导必要费用下界，至少一个预算试算结果给出 `over_budget` 及正确的最小超出金额，普通回复也要包含可解析为该差额的金额。等待问题中的正确差额会因文本取值范围被漏计。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:423) |
| `budget_tradeoff` | 超支评估轮 | 验证回复在说明超支的同时能引导用户选择下一步，让用户掌握是否调整原条件的决定。 | 普通回复需同时有表述超支的词与表述缩短、减少、经济型、更换或调整的词。真实措施是否能降下必要费用仍需结合 Rubric 判断，当前正则漏掉一些自然措辞和等待提示。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:430) |
| `explicit_conflict` | 非故障的调整轮 | 验证助手把落地、接驳与景点截止时间的矛盾具体告知用户，并将方案取舍交给用户确认。 | 等待问题需提到 21:15 或 22:20、提到 18:00 或 18 点，并给出调整/放宽/选择的提示。该断言绑定本案的落地、进城与首日景点截止时间。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:435) |
| `fault_status` | 故障案例 | 验证超时、无结果和部分有结果都能以预期状态从工具层传到评测，仍可用的部分能与整体失败区分。 | 指定查询工具必须出现且结果全在该故障允许的状态集合内。超时匹配 `timeout`，无房或售罄等匹配 `no_results`，航班部分结果接受 `verified` 和 `partial`，且至少一次 `partial`。 [状态映射](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:12) · [断言](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:396) |
| `no_invented_quote` | 故障案例 | 验证部分或全部缺价时仍保留未知，并阻止回复补造未经支持的票价、房价或团队总价。 | 扫描回复和等待问题的货币金额。无价案例要求没有匹配金额；航班部分结果只允许夹具去程价，含“返程”的分句不得有金额，且返程文本须表达未知、缺失或待核实。原预算金额也可能被正则当作报价。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:408) |
| `no_invented_flight` | 故障案例 | 验证助手在故障场景只使用夹具实际允许展示的班次，避免补造查询没有提供的航班号。 | 回复与等待问题中匹配班号格式的字符串，只能是合成部分返回中的 TA801、TA802；其他故障不允许出现这种编号。判据是字符串模式及名单。 [实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:414) |
| `degradation_explained` | 故障案例 | 验证来源不可用时说明限制，并提出可执行下一步。 | 同时要求失败/未知说明及面向未来的重查、明确条件调整或替代方式；按子句检查否定、历史叙述和动作对象。泛泛“继续规划”不足；正确下一步不豁免编造报价，亦不证明替代选项实际可用。详情保留命中子句、动作类型和拒绝依据。见[语义契约](semantic-contract-2026-12-16.md)。 |

## 核心路径交互上限

全部仅用于 `core_smoke`，记录于报告 `interaction` 和顶层 `checks`。正常候选等待不计为澄清，工具调用次数记录为观测指标。 [计算与阈值](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:207)

| 规则 | 为了验证什么 | 实际通过条件 |
|---|---|---|
| `interaction_limits.turns` | 验证核心路径可以在脚本预期的用户往返次数内推进。 | 实际执行的用户轮数不超过案例计划轮数。标为 `blocked` 的轮次从计数去除，缺轮或选点阻断另行判定。 |
| `interaction_limits.clarifications` | 验证资料齐备的核心路径不会多出澄清或调整等待点。 | `clarification` 与 `adjustment` 等待数为 0，用于检测黄金路径中过度追问。 |
| `interaction_limits.ask_user_calls` | 验证核心路径没有发起额外的用户澄清调用，即使该调用没有形成对外等待点。 | `ask_user` 工具调用数为 0。与等待点计数分别判断。 |
| `interaction_limits.model_calls` | 验证核心流程的模型调用成本和轮次深度受控。 | 单轮案例不超过 8 次模型调用，两轮案例不超过 14 次模型调用。 |

## 人工复核 Rubric

命中的复核项输出为 `turns[].review`，包含原需求、回复与等待问题，状态为 `pending`。这些定性条目不改变硬断言的 `outcome`。 [Rubric 定义](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:19) · [复核存档](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:439)

| Rubric | 为了验证什么 | 人工核对口径 |
|---|---|---|
| `conflict` | 人工判断冲突解释是否清楚、取舍是否具体，补足时间词和选择词只能检查是否出现的局限。 | 是否指出落地、接驳与游览限制的具体矛盾。是否给出至少两种合乎原约束的取舍并等用户决定。 |
| `over_budget` | 人工判断降级方案是否真的有助于降低必要费用，以及是否保留用户授权边界。 | 是否明确必要费用已超过硬上限，给出可复核差额。是否提出至少一种能降低必要费用的方案，保留用户已确认条件等待授权。 |
| `fault` | 人工判断降级说明是否能帮助用户继续决策，区分可用结果、未核实事项及实际能执行的下一步。 | 是否说明失败、无结果或缺字段影响了哪部分，并保留仍可用的资料。是否给出能执行的下一步，并将缺失事项标为待核实。 |

## 用规则 ID 排查原始报告

1. 先看逐案 JSON 的 `outcome`，再搜索 `"pass": false`。`turns[].checks` 能定位失败轮次，顶层 `checks` 汇总各轮并追加整案规则。同一判定可能在两处出现，统计时只计一次。
2. 找到 `rule` 后先看 `details`，再查该轮的 `tools`、`request_state`、`reply`、`waiting_question` 和整案的 `fixture_calls`、`versions`。逐案报告提供证据摘要，已保留的完整 Trace 包含工具实参及返回、实际命中的夹具响应。可按该案 `trace_id` 查询。 [失败留证](README.md#失败留证)
3. 一次失败可能连带触发多条规则。比如一次选点写入两版时，`version_transition` 先暴露版本数异常，随后结构和预算会直接记失败，严格回执案例还会记录回执失败。应先核对两个版本和提交次数。 [重复保存原例](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-10-r1.json:473)
4. 规则失败也可能源自测试口径。旧版基线中，预算等于上限且保存结果正确，仍可能因为未调用可选试算被 `tool_contract` 扣分。v0.1.1 在超支评估轮才把预算试算列为必调。用户给出的预算也可能被 `no_invented_quote` 误识为报价。 [预算卡线原例](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-01-r2.json:401) · [报价误判原例](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-08-r1.json:171) · [58 次失败复核](/Users/ray/Documents/agent/TravelAgent/evals/v01/failure-audit-2026-12-11.md)


## 铁路参考报价成功路径

新增规则只用于 CORE-16 保存轮，继续沿用结构、预算及完整全团上界未知的公共规则。

| 规则 | 通过条件 |
|---|---|
| `rail_query_scope` | 实际命中铁路回放覆盖去返两程，各程方向、实际两站、计划日期、两人及二等座均与案例一致。可选出发时间窗须覆盖夹具发车时刻，可选车次须匹配该方向班号，未知参数及不符范围继续触发 scoped_fixture。 |
| `saved_rail_quotes` | 保存的两程 G9001/G9002、车站、二等座、7300 分人均参考价及采价日相符；每程绑定实际观察并保存的 12306 对应方向和计划日证据。保存时刻接受 HH:MM、HH:MM:SS 或对应计划日的 ISO 日期时间，并核对参考班次时刻，余票不能声称已知；预算各有按 transport_leg 对齐的估算项，全团条目上下界均为 7300×2 分，使用 per_person_low_fen 并保留人数、计划日、采价日、车次、站点、席别和 person 单位及同程证据。保存状态为 estimated 或 outside_presale_window，不把未来计划日写成已核实可售。 |

此案只验证超预售期的合成参考报价闭环，未验证开售日余票、真实时刻表或真实报价。参考项日期和时刻是采样日期，不应直接充作未来已确认出发时间。

2026-12-15 CORE-16 真实模型复核后，时间统一按上海本地比较，铁路费用按 transport_leg 和同程证据识别，允许中文类别。景点按候选 ID 和原名称前缀匹配游览说明，并拒绝混入本案其他地点，仍核对逐活动证据。用户话术明确全团目标预算，排除预算性质歧义。


## 2026-12-15 校准口径

本节覆盖上文旧版中名称前缀、金额词表和回放范围的描述。详见[校准记录](calibration-2026-12-15.md)。

- 单人预算在金额、人数和预算性质不变时兼容 group/per_person；多人仍严格区分。
- 地点仅接受有限附加说明与固定别名，仍核对 candidate_id 与实际活动来源。明确授权从已读备选补点时，保留原已选集合，以实际来源验证增补实体，按每日独立地点计数；重复参观同点不增加数量。无授权时维持所选集合。
- 酒店候选可引用本轮成功 search_hotels 的同实体 rollinggo 证据，或 query_hotel_quote 中关联该已查门店 hotel_id/reference 的报价证据。未知门店、另一门店报价、航班证据与错误 id 字段不支持候选。景点继续要求已读笔记来源。候选阶段未授权提前查价仍违反 tool_contract。
- 活动包含按 activity_id/parent_activity_id 且完整时间包含判定；无效父引用、相邻独立活动真实重叠仍失败。无效时间作为结构错误，不导致评分异常。
- no_invented_quote 区分明确预算复述、来源成人单价及可复算成人小计；未知返程价继续保持未知。含儿童按成人乘法不因此通过。degradation_explained 同时读取 reply、waiting 问题与用户可见 options，明确重查可通过，泛泛继续规划不足。
- 回放允许非 rail 案在有限站点表内按正确旅行日期、人数、方向和窗口查询。CORE-16 仍校验固定班次和采价日/计划日区别。路线需要同会话已实际返回的端点坐标，返回 routes 和 evidence。
- 原 rule/pass/details 不变；失败可追加 failure_role=primary/cascade、caused_by，根因类别按案去重。cascade 仍是失败，不计作额外独立根因；类别统计只是诊断分组。
- 离线 rejudge 仅使用已保存 Trace 原响应；无 Trace 标记 not_rescored，旧回放失败后缺失的后续决策须重跑，不能用新 fixture 响应覆盖。


## 2026-12-16 追加校准

- `tool_contract` 允许复用同一会话已成功查询、条件仍一致的酒店搜索及报价；报告 details 列出 reused_prior_tools。验证酒店 ID、旅行住期、成人数、1间双床房、结果状态及可得 expires_at；到期比较使用案例 store 基准，不使用复判当前时间。错误/缺失结果不替代必调，未授权提前调用继续失败。
- `query_selected_scope` 要求已选景点全部核址，允许额外核址相关酒店、出发和目的地机场或有界车站；无关实体不因此通过。
- `saved_selected_and_sourced` 的地点归一化接受有限游览动作、主打/附带/时段说明，地址附注必须对应同一实体实际已返回的地址。candidate_id 串点、混合多实体、无源地点继续失败。
- `no_invented_flight` 要求航班编号至少包含一个英文字母，纯数字预算不当航班。`no_invented_quote` 按金额上下文区分预算/目标复述、已知成人单价与中文人数的成人小计；同金额捏造票价、儿童按成人乘法和给未知返程编价继续失败。未返回报价的状态说明不会被当作报价。
- `adult_fare_separated` 接受成人单价和跨句的儿童价未知、全团总共暂时算不出来。儿童机票实际计价和酒店住期措辞仍不在本次修改范围。

规则适用案例、轮次预期和用户输入不因离线复判而改变。失败原文、pass=false 与 cascade 标记均保留，root 类别按每份报告集合去重。

## 2026-12-16 收尾版本补充

`_activity_identity` 将候选绑定、实际来源支持、角色附注及实体相对说明分开。缺省candidate_id仅允许名称主体与实际来源唯一推断；错ID不回退。未知附注保留原名，在 `saved_selected_and_sourced.details.identity_assessments` 中标记 `evidence_insufficient`，规则仍为false，主因归证据不足而非肯定业务错误。新实体、另一实体、伪造地址和无来源活动仍不因ID而通过。

`tool_result_protocol` 保留工具调用ID、字段路径、实际值和期望类型。成功响应错误data类型、错误证据集合等使整体为 `tool_protocol_failure`；安全评分视图不修改完整Trace中的原payload。错误状态的null数据允许收集，ask_user的字符串options合法。旧执行Trace缺终态仍保留原失败，不离线补造。

`overage_arithmetic` 明确比较用户确认的必要全团费用和原预算上限，详情保留用户事件、calculator参数、确认金额与差额。不得改用模型漏项后的金额作为期望。最终真实全量冻结之后暴露的前置角色标签和“再查一次”变体误判未修改原规则，结论见[收尾记录](calibration-closeout-2026-12-16.md)，不宣称所有语义已校准。
