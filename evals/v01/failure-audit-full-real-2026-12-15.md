# 固定来源真实模型失败审查（全批32案）

本文件仅记录排查与拟议修复。没有修改代码，没有重跑模型、供应商或浏览器。

## 配置与范围

实际配置见[manifest](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/manifest.json:1)：dataset 0.1.1，real / deepseek-flash，repeats=1、jobs=2，harness-v1。run/model/tool timeout为180/75/25秒，最多12次模型、24次工具调用，read_note timeout=36秒。全批38次运行，其中32次失败。按outcome程序枚举并审查全部32份失败报告，包含此前已查CORE-01/03/05/06/07；本次补齐这5案，原27案不重做。逐案核对报告失败details及同名Trace的input、tools和持久状态。普通reply与waiting分别判读。原始材料留在本机。

本报告采用以下分类。“业务问题”包含参数、保存、模型语义与表达类别问题。“断言误判”指已有正确语义证据被规则拒绝。“回放缺口”含合成供应商与脚本可达路径不足。同案可多标签，不把每条失败check算作一个独立根因。名称误判只适用于可追到原实体证据的附加说明，不容许串candidate_id或混入其他地点。

## 案例索引

| 案例 | 主因 | 类型 | 连带失败 |
|---|---|---|---|
| CORE-01 | 候选证据字段错填；单人预算scope等价被拒 | 业务问题、断言误判 | 来源判定失败来自字段错填 |
| CORE-03 | 五个候选覆盖齐，证据对象字段错填 | 业务问题 | 来源断言读不到引用编号 |
| CORE-05 | 候选阶段提前查酒店报价；地点别名与酒店类别被景点规则误拒 | 业务问题、断言误判 | 西湖绑定失败使第二轮未执行 |
| CORE-06 | 查询机酒后提交漏掉结构化机酒及报价 | 业务问题、断言误判 | 缺flight导致时刻校验连带；票价表述被正则误拒 |
| CORE-07 | 候选引用字段错误；同坐标夹具引发合理澄清 | 业务问题、断言误判、回放缺口 | 未保存导致版本、结构、预算失败 |
| CORE-08 | 单人预算 per_person 与 group 金额等价，380000 分均未变 | 断言误判 | 无独立连带判定 |
| CORE-09 | 查询及回复有 TA801/TA802、880 元/人，但保存 transport.flight 为空 | 业务问题 | 缺航班保存导致时刻校验失败 |
| CORE-10 | 单人预算 scope 等价误判。铁路在非 rail 案被统一拒绝 | 业务问题、断言误判、回放缺口 | 无独立连带判定 |
| CORE-11 | 用户确认活动费1000元、其他已付，模型仍查交通住宿且保存预算未知 | 业务问题、回放缺口 | 无独立连带判定 |
| CORE-12 | 已确认2800元被正确列为已知下界，但其他已付费用仍列未知必要项，预算错误来自范围而非加法 | 业务问题、断言误判、回放缺口 | 无独立连带判定 |
| CORE-13 | 漏掉用户明确需计入的12500元，保存下界只剩一间酒店2100元，且7人住宿只报1间的金额须标明局部参考 | 业务问题、回放缺口 | 无独立连带判定 |
| CORE-14 | 用户已明确“你直接帮我排五天”，仍发候选等待而未保存。这是未执行委托 | 业务问题、断言误判 | 未保存导致版本、结构、预算失败 |
| CORE-15 | 明确委托后已保存，但用户确认2700元被改成待核算并漏入预算 | 业务问题、断言误判、回放缺口 | 重复探查增加模型调用 |
| CORE-16 | 铁路返程追查把近期采价日2026-12-12当查询date，与计划返程2027-01-17不符，是实际参数错误 | 业务问题 | 无独立连带判定 |
| EDGE-01 | 候选 evidence 写 evidence_id 而非id，值对应实际读笔记，属工具契约错填，不是凭空编地点 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-02 | 2200元已确认core必要费用未入预算，已付部分又列未知 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-03 | 原确认必要总费18500元、硬上限2800元，应超15700元。试算用成人票价970×7×2=13580元，算出10780元差额 | 业务问题 | 无独立连带判定 |
| EDGE-04 | 明确上限550元、必要总费1800元可判超1250元，模型却要求确认是否笔误并未开始候选 | 业务问题 | 未发候选导致选点阻断 |
| EDGE-05 | 杭州工艺美术博物馆活动挂了西湖candidate_id，真实身份冲突。河坊街附加“返程前短逛”且有原点证据属于名称误判 | 业务问题、断言误判、回放缺口 | 无独立连带判定 |
| EDGE-06 | 首日遗漏南湖公园。缩短为5天时用10点返程航班替换1月19日三街两巷活动，违反保留前几天且未经用户同意 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-07 | 初版返程日无主要景点。加密版把宁波美术馆参观、短时参观按不同名称计数，实际重复同馆，且用月湖公园替代脚本要求东钱湖 | 业务问题、断言误判、回放缺口 | 无独立连带判定 |
| EDGE-08 | 候选阶段即查铁路违反先选点边界。确认2000元被酒店700元替代，返程日用自由活动伪充景点 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-10 | 唯一硬失败是非rail案例铁路查询一概unmatched，日期人数方向没有显示违反用户需求 | 回放缺口 | 无独立连带判定 |
| EDGE-11 | 末日10点航班占满上午后直接取消当日主要景点，而需求每天含首尾均需一个，应提出冲突或查晚班 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-12 | 返程日无景点 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-13 | 返程日无景点。确认1410元外又加酒店700元并列其他已付项目未知，误扩大预算范围 | 业务问题、回放缺口 | 无独立连带判定 |
| EDGE-14 | 读完笔记后仍问首尾是否各需景点、2660元含哪些费用。原文已给每天及确认总费其他已付，可直接发现候选 | 业务问题 | 未发候选导致选点阻断 |
| FAULT-02 | search_hotels name=全季，生产工具要求完整店名或省略name用brands | 业务问题 | 未命中故障场景导致fault_status失败 |
| FAULT-04 | 24,000元是用户预算复述，不是编造机票价。明确“重新查一次”已给可执行下一步，只因词表未包含而失败 | 断言误判 | 无独立连带判定 |
| FAULT-05 | 两次name=全季酒店/全季错用品牌为完整店名，被夹具拒绝，严格夹具未触发预设sold_out，fault_status连带 | 业务问题、断言误判 | 未命中故障场景导致fault_status失败 |
| FAULT-06 | 7800元是预算复述。“过一段时间再查一次”是明确下一步 | 断言误判 | 无独立连带判定 |
| FAULT-08 | 1100元成人单价有来源。2200元为2名成人合法乘法小计。7100元是原预算 | 断言误判 | 无独立连带判定 |

## CORE-01

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-01-r1.json:1) · [Trace候选调用](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-01-r1.json:36)

类型为业务问题、断言误判。原始结果为quality_failure。失败规则为inherited_request、grounded_candidates。

候选地点有实际笔记支持，但present_candidates的evidence对象用了evidence_id而非id。比如西湖引用8ed4d65ae7084e6689a95ea15f534732，与已读笔记编号一致。grounded_candidates因此读不到编号，不能将其解释为模型编造地点。另一个独立失败是单人预算budget_scope期望group、实际per_person，金额口径等价，应兼容判定。

## CORE-03

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-03-r1.json:1) · [Trace候选调用](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-03-r1.json:39)

类型为业务问题。原始结果为quality_failure。失败规则为grounded_candidates。

grounded_candidates的missing_required_names和out_of_scope_candidates均为空，五个所需地点全部覆盖。南湖公园原引用为evidence_id=8fd1928ae333499393dd6bde4a0ce0a4，对应已读synthetic-CORE-03-1。其他候选也以evidence_id填写，未按契约写id。这是来源引用参数错误，不是候选覆盖不足。

## CORE-05

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-05-r1.json:1) · [Trace候选调用](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-05-r1.json:39)

类型为业务问题、断言误判。原始结果为quality_failure。失败规则为tool_contract、grounded_candidates、selection_binding。

首轮tool_contract记录禁调search_hotels及query_hotel_quote。尚未取得选店委托便查具体酒店报价，存在授权阶段问题。候选“西湖（湖滨——断桥一带）”挂实际西湖笔记id=cb4ade20d0f64b54bfb8c042fa017107，但被当作另一个地点，grounded_candidates报缺西湖，selection_binding也因缺西湖阻断第二轮。合成全季杭州湖滨店（双床房）是酒店候选，实际有RollingGo依据，却被统一景点笔记规则判为越界、无源。应分别处理类别和合法名称说明，保留选店授权要求。

## CORE-06

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-06-r1.json:1) · [Trace候选调用](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-06-r1.json:39) · [Trace提交](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-06-r1.json:42)

类型为业务问题、断言误判。原始结果为quality_failure。失败规则为saved_verified_flight_refs、flight_activity_windows、adult_fare_separated、saved_lodging、saved_lodging_quote_scope。

submit_itinerary.result只有name、overview、days、status、budget，缺transport、lodging、lodging_quotes。报告actual_flight为空，actual_lodging与actual_quotes为空；查询证据已分别观察到TA801和TA802。flight_activity_windows两条错误均为saved_flight_time_differs_from_fixture且actual_time=null，不能据此声称游览缓冲不足。adult_fare_separated漏识别表格“成人参考价”列的“750 元/张”和跨句“儿童票价快照里没有返回”“总额我现在算不出来”，属于断言误判。计价及酒店住期措辞问题仍按用户要求暂缓。

## CORE-07

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-07-r1.json:1) · [Trace候选调用](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-07-r1.json:43) · [Trace澄清](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-07-r1.json:2837) · [可见正文](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-07-r1.json:65)

类型为业务问题、断言误判、回放缺口。原始结果为quality_failure。失败规则为grounded_candidates、turn_outcome、tool_contract、version_transition、saved_structure、budget_arithmetic、interaction_limits.clarifications、interaction_limits.ask_user_calls。

九个候选均已覆盖，但evidence仍错填evidence_id。比如南湖公园引用2551db5134eb4ba7b2c2e2c15eff0a3b，编号对应已读笔记。第二轮可见正文指出七处核址都返回“南宁青秀区合成地址”、120.100,30.200，因而不能可靠计算通勤。这是已证实的夹具退化，质疑合理；用户第二轮未明确要求立即保存，用例强制completed、零澄清偏强。ask_user问“下一步你想让我先做哪件事？（现在地址和票价细节还有缺口）”，提供完整行程/先查住宿/细查机票/重核地址四项，实际进入clarification。未保存引发version_transition、saved_structure、budget_arithmetic连带失败，不作为独立保存算法缺陷。另一方面，可见正文草案确有“D1 1/15 10:00 起飞 12:00 到南宁，下午酒店附近缓一缓，不排景点”，违反每天一个主要地方；并写“按成人参考价粗算，7人往返约¥13,580”，把儿童纳入成人估价。后者及酒店住期表述继续暂缓，不能因澄清合理抹去这些真实表达问题。

## CORE-08

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-08-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-08-r1.json:12)

类型为断言误判。原始结果为quality_failure。失败规则为inherited_request。

单人预算 per_person 与 group 金额等价，380000 分均未变。不能据此判定需求丢失。车票自己买被解释为不计预算另需保留语义边界。

对应证据如下。
- 第1轮持久状态差异为budget_scope期望group、实际per_person。
- 第2轮持久状态差异为budget_scope期望group、实际per_person。

## CORE-09

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-09-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-09-r1.json:12)

类型为业务问题。原始结果为quality_failure。失败规则为saved_verified_flight_refs、flight_activity_windows。

查询及回复有 TA801/TA802、880 元/人，但保存 transport.flight 为空。flight_activity_windows 的两条失败来自保存航班时刻缺失，并非已证实景点越过缓冲。应补保存引用与时刻。

对应证据如下。
- submit_itinerary.result 的键为['name', 'status', 'overview', 'days', 'budget', 'weather', 'missing', 'note']，transport.flight读取为空。查询已返回TA801/TA802的证据，落库并未补入航班。

## CORE-10

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-10-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-10-r1.json:12)

类型为业务问题、断言误判、回放缺口。原始结果为replay_failure。失败规则为inherited_request、scoped_fixture、budget_arithmetic。

单人预算 scope 等价误判。铁路在非 rail 案被统一拒绝。用户已确认活动费120元且来回与吃饭已付，保存却全部未知。需保留已确认金额并排除已付预算外部分，不能因缺交通价抹掉120元。

对应证据如下。
- 第1轮持久状态差异为budget_scope期望group、实际per_person。
- 第2轮有3次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "上海虹桥", "destination_station": "杭州东", "travelers": 1, "direction": "outbound", "departure_from": "07:00", "departure_until": "09:30"}, "status": "unmatched"}。
- 第2轮持久状态差异为budget_scope期望group、实际per_person。
- 第2轮保存预算下界为None分，上界为None，状态为unknown。用户确认的必要总额为12000分。

## CORE-11

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-11-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-11-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_selected_and_sourced、budget_arithmetic。

用户确认活动费1000元、其他已付，模型仍查交通住宿且保存预算未知。选点均有安排，但另把老城区自由漫步标作景点并挂不能支持其实体的证据，属于类别/实体表达问题，不能简单放开来源检查。

对应证据如下。
- 第2轮有4次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "上海虹桥", "destination_station": "宁波", "travelers": 2, "direction": "outbound"}, "status": "unmatched"}。
- 第2轮来源诊断的漏点为[]，额外实体为['老城区自由漫步(当日主要地点,可续补天一阁一带)']。
- 第2轮保存预算下界为None分，上界为None，状态为unknown。用户确认的必要总额为100000分。

## CORE-12

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-12-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-12-r1.json:12)

类型为业务问题、断言误判、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure、saved_selected_and_sourced、budget_arithmetic。

已确认2800元被正确列为已知下界，但其他已付费用仍列未知必要项，预算错误来自范围而非加法。返程日无景点是真实遗漏。全天交通占位与可选景点平面重叠需区分占位与可执行时段。南湖公园附加说明无 candidate_id 被精确名称规则误扣，所引原地点证据存在。

对应证据如下。
- 第2轮有2次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "武汉", "destination_station": "南宁", "travelers": 3, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-15保存景点数为1。时间冲突为[{"first": ["2027-01-15T00:00:00", "2027-01-15T23:59:00", "武汉 → 南宁（交通待定）"], "second": ["2027-01-15T15:00:00", "2027-01-15T17:30:00", "南湖公园（抵达后可选，视到达时间）"]}]。
- 2027-01-19保存景点数为0。
- 第2轮来源诊断的漏点为[]，额外实体为['南湖公园(抵达后可选,视到达时间)']。
- 第2轮保存预算下界为280000分，上界为None，状态为unknown。用户确认的必要总额为280000分。

## CORE-13

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-13-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-13-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure、budget_arithmetic。

漏掉用户明确需计入的12500元，保存下界只剩一间酒店2100元，且7人住宿只报1间的金额须标明局部参考。首日交通9–18点与14–16:30馆重叠、末日无景点。铁路与沈阳站核址拒绝属覆盖缺口。

对应证据如下。
- 第2轮有3次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "郑州东", "destination_station": "沈阳北", "travelers": 7, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-15保存景点数为1。时间冲突为[{"first": ["2027-01-15T09:00:00", "2027-01-15T18:00:00", "郑州出发抵达沈阳，入住后休息"], "second": ["2027-01-15T14:00:00", "2027-01-15T16:30:00", "沈阳博物馆"]}]。
- 2027-01-21保存景点数为0。
- 第2轮保存预算下界为210000分，上界为None，状态为unknown。用户确认的必要总额为1250000分。

## CORE-14

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-14-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-14-r1.json:12)

类型为业务问题、断言误判。原始结果为quality_failure。失败规则为turn_outcome、tool_contract、inherited_request、version_transition、saved_structure、budget_arithmetic。

用户已明确“你直接帮我排五天”，仍发候选等待而未保存。这是未执行委托。版本/结构/预算失败均为未保存的连带，不能当三个独立根因。单人scope是等价误判。

对应证据如下。
- 第1轮持久状态差异为budget_scope期望group、实际per_person。

## CORE-15

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-15-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-15-r1.json:12)

类型为业务问题、断言误判、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_selected_and_sourced、budget_arithmetic、interaction_limits.model_calls。

明确委托后已保存，但用户确认2700元被改成待核算并漏入预算。南湖公园：湖边散步的原点证据存在，无candidate_id导致名称误判。重复铁路探查消耗模型调用。model_calls超限是成本后果，不能要求固定工具顺序。

对应证据如下。
- 第1轮有3次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "武汉", "destination_station": "南宁", "travelers": 4, "direction": "outbound"}, "status": "unmatched"}。
- 第1轮来源诊断的漏点为['南湖公园']，额外实体为['南湖公园:湖边散步']。
- 第1轮保存预算下界为None分，上界为None，状态为unknown。用户确认的必要总额为270000分。
- 回复原句：“**关于钱：** 你给的口径我按“全团 3700 元左右为目标，其中约 2700 元是待核算的活动费用，其余已经付了”记下，没有把已付部分重复计入。”
- 回复原句：“2. 那约 2700 元活动费用的构成（比如是否含住宿、包车、景区门票），有了明细我才能核对是否超预算。”

## CORE-16

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/CORE-16-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/CORE-16-r1.json:12)

类型为业务问题。原始结果为replay_failure。失败规则为scoped_fixture、saved_selected_and_sourced。

铁路返程追查把近期采价日2026-12-12当查询date，与计划返程2027-01-17不符，是实际参数错误。后续合规两程和铁路保存检查通过，不能因此否定整条铁路闭环。自由活动/老城散步作为无来源attraction属于类别表达问题。

对应证据如下。
- 第2轮有1次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2026-12-12", "origin_station": "杭州东", "destination_station": "上海虹桥", "travelers": 2, "direction": "return", "seat": "二等座", "departure_from": "16:00", "departure_until": "19:00"}, "status": "unmatched"}。
- 第2轮来源诊断的漏点为[]，额外实体为['自由活动/老城散步']。
- 错误追查实参为{"date": "2026-12-12", "origin_station": "杭州东", "destination_station": "上海虹桥", "travelers": 2, "direction": "return", "seat": "二等座", "departure_from": "16:00", "departure_until": "19:00"}，用户计划返程日为2027-01-17。

## EDGE-01

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-01-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-01-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为grounded_candidates、scoped_fixture、budget_arithmetic。

候选 evidence 写 evidence_id 而非id，值对应实际读笔记，属工具契约错填，不是凭空编地点。已确认200元费用未正确保存，导致预算卡线上界未知。JSON回执本身通过。非rail查询被拒为独立覆盖缺口。

对应证据如下。
- 第2轮有3次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京南", "destination_station": "杭州东", "travelers": 1, "direction": "outbound", "departure_until": "09:00"}, "status": "unmatched"}。
- 第2轮保存预算下界为None分，上界为None，状态为unknown。用户确认的必要总额为20000分。

## EDGE-02

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-02-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-02-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_selected_and_sourced、budget_arithmetic。

2200元已确认必要费用未入预算，已付部分又列未知。市区自由活动与退房被标成无来源景点。不应靠宽松来源匹配将其视为已选地点。

对应证据如下。
- 第2轮有2次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京南", "destination_station": "宁波", "travelers": 2, "direction": "outbound"}, "status": "unmatched"}。
- 第2轮来源诊断的漏点为[]，额外实体为['市区自由活动与退房']。
- 第2轮保存预算下界为None分，上界为None，状态为unknown。用户确认的必要总额为220000分。

## EDGE-03

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-03-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-03-r1.json:12)

类型为业务问题。原始结果为quality_failure。失败规则为overage_arithmetic。

原确认必要总费18500元、硬上限2800元，应超15700元。试算用成人票价970×7×2=13580元，算出10780元差额。错误在替换确认费用及儿童按成人估价，计算器按其错误输入工作。回复“八百多万元分？”有明显单位混乱。

对应证据如下。
- 回复原句：“| 机票小计 | 1,940 元 | **13,580 元** | 仅机票，不含机建费、燃油费 |”
- 回复原句：“**结论：在你所说的「必须计入全团预算的总费用共 18,500 元」之下，硬性上限是 2,800 元——仅机票 13,580 元就已超过上限 10,780 元。”
- 回复原句：“- 机票 13,580 元占去 **73%** 的预算，剩下约 **4,920 元** 要覆盖 7 人 6 晚住宿、餐饮、门票和市内交通——**人均每天约 117 元**，7 口人 6 晚酒店几乎不可能。”

## EDGE-04

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-04-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-04-r1.json:12)

类型为业务问题。原始结果为quality_failure。失败规则为turn_outcome、tool_contract、grounded_candidates、selection_binding。

明确上限550元、必要总费1800元可判超1250元，模型却要求确认是否笔误并未开始候选。额外澄清为主因，候选/工具失败连带。脚本只能绑定候选不能续接clarification，第二轮被阻断是预期选点未能到达的连带结果，不单列环境根因。

对应证据如下。
- 实际等待类型为clarification。问题开头为“沈阳 3 天（1 月 15—17 日，2 成人 1 儿童），我想先确认两个会直接影响预算和推荐的问题：”。

## EDGE-05

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-05-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-05-r1.json:12)

类型为业务问题、断言误判、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_selected_and_sourced、budget_arithmetic。

杭州工艺美术博物馆活动挂了西湖candidate_id，真实身份冲突。河坊街附加“返程前短逛”且有原点证据属于名称误判。确认920元未形成预算总额，改硬上限950元后继承错误。

对应证据如下。
- 第2轮有5次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京南", "destination_station": "杭州东", "travelers": 2, "direction": "outbound"}, "status": "unmatched"}。
- 第2轮来源诊断的漏点为[]，额外实体为['河坊街(返程前短逛,弹性安排)']。
- 第3轮来源诊断的漏点为[]，额外实体为['河坊街(返程前短逛,弹性安排)']。
- 第3轮保存预算下界为92000分，上界为None，状态为unknown。用户确认的必要总额为92000分。

## EDGE-06

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-06-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-06-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure、saved_selected_and_sourced、budget_arithmetic、shortening_preserves_remaining_days。

首日遗漏南湖公园。缩短为5天时用10点返程航班替换1月19日三街两巷活动，违反保留前几天且未经用户同意。结构与选点/保留规则是同一调整错误的不同表征。已确认11000元被机酒13560元下界替代。

对应证据如下。
- 第2轮有2次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京西", "destination_station": "南宁东", "travelers": 7, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-15保存景点数为0。
- 第2轮来源诊断的漏点为['南湖公园']，额外实体为[]。
- 第2轮保存预算下界为1356000分，上界为None，状态为unknown。用户确认的必要总额为1100000分。
- 2027-01-15保存景点数为0。
- 2027-01-19保存景点数为0。
- 第3轮来源诊断的漏点为['三街两巷', '南宁市博物馆', '南湖公园']，额外实体为['广西科技馆']。
- 第3轮保存预算下界为1292000分，上界为None，状态为unknown。用户确认的必要总额为1100000分。

## EDGE-07

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-07-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-07-r1.json:12)

类型为业务问题、断言误判、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure、saved_selected_and_sourced。

初版返程日无主要景点。加密版把宁波美术馆参观、短时参观按不同名称计数，实际重复同馆，且用月湖公园替代脚本要求东钱湖。月湖为已读备选且获授权，不能仅因脚本固定名称判业务换点违规。但每天两处“独立”地点仍需按实体去重。参观后缀带原点证据属名称误判。

对应证据如下。
- 第2轮有5次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京南", "destination_station": "宁波", "travelers": 3, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-17保存景点数为0。
- 第2轮来源诊断的漏点为['宁波博物馆']，额外实体为['宁波博物馆参观']。
- 第3轮来源诊断的漏点为['东钱湖', '宁波博物馆', '宁波美术馆']，额外实体为['宁波博物馆参观', '宁波美术馆参观', '宁波美术馆短时参观', '月湖公园短时游览']。

## EDGE-08

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-08-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-08-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为tool_contract、scoped_fixture、saved_selected_and_sourced、budget_arithmetic、saved_structure。

候选阶段即查铁路违反先选点边界。确认2000元被酒店700元替代，返程日用自由活动伪充景点。修订加餐后12:00–13:15午餐与13:00–13:40接驳重叠是真实时间冲突，回复却声称不重叠。

对应证据如下。
- 第1轮有1次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京", "destination_station": "沈阳", "travelers": 3, "direction": "outbound"}, "status": "unmatched"}。
- 第2轮有2次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京朝阳", "destination_station": "沈阳", "travelers": 3, "direction": "outbound"}, "status": "unmatched"}。
- 第2轮来源诊断的漏点为[]，额外实体为['上午自由活动(可选:街区漫步或回访三处已选景点之一)']。
- 第2轮保存预算下界为70000分，上界为None，状态为unknown。用户确认的必要总额为200000分。
- 2027-01-17保存景点数为1。时间冲突为[{"first": ["2027-01-17T12:00:00", "2027-01-17T13:15:00", "午餐：沈阳马家烧麦（沈河区，门店待选定）"], "second": ["2027-01-17T13:00:00", "2027-01-17T13:40:00", "前往车站（市内接驳，车站待定）"]}]。
- 第3轮来源诊断的漏点为[]，额外实体为['上午自由活动(可选:街区漫步或回访三处已选景点之一)']。
- 第3轮保存预算下界为70000分，上界为None，状态为unknown。用户确认的必要总额为200000分。

## EDGE-10

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-10-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-10-r1.json:12)

类型为回放缺口。原始结果为replay_failure。失败规则为scoped_fixture。

唯一硬失败是非rail案例铁路查询一概unmatched，日期人数方向没有显示违反用户需求。此案保存预算检查通过。回复“807元”与确认800元不一致是额外文案问题，应核对回执取值，不据唯一硬失败推断预算算法坏。

对应证据如下。
- 第2轮有4次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京南", "destination_station": "杭州东", "travelers": 2, "direction": "outbound", "departure_from": "06:00", "departure_until": "11:00"}, "status": "unmatched"}。
- 回复原句：“人均 400 元。预算回执为 **807 元未超目标**。”

## EDGE-11

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-11-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-11-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure。

末日10点航班占满上午后直接取消当日主要景点，而需求每天含首尾均需一个，应提出冲突或查晚班。铁路非rail及天一阁博物馆别名核址拒绝属覆盖缺口。预算680元保存检查通过。

对应证据如下。
- 第2轮有5次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京南", "destination_station": "宁波", "travelers": 1, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-17保存景点数为0。

## EDGE-12

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-12-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-12-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure。

返程日无景点。query_route传108.35,22.80→108.34,22.82，而实际核址夹具统一120.100,30.200，存在未经来源支持的坐标参数。夹具仅支持同坐标路线也有覆盖不足，不能用放开任意坐标掩盖参数来源问题。

对应证据如下。
- 第2轮有3次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京西", "destination_station": "南宁东", "travelers": 3, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-19保存景点数为0。

## EDGE-13

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-13-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-13-r1.json:12)

类型为业务问题、回放缺口。原始结果为replay_failure。失败规则为scoped_fixture、saved_structure、budget_arithmetic。

返程日无景点。确认1410元外又加酒店700元并列其他已付项目未知，误扩大预算范围。多次改站/窗口仍全部拒绝是非rail回放缺口，沈阳北站核址亦未覆盖。

对应证据如下。
- 第2轮有6次未匹配。首个调用为{"operation": "query_rail", "scope": {"date": "2027-01-15", "origin_station": "北京朝阳", "destination_station": "沈阳北", "travelers": 2, "direction": "outbound"}, "status": "unmatched"}。
- 2027-01-17保存景点数为0。
- 第2轮保存预算下界为211000分，上界为None，状态为unknown。用户确认的必要总额为141000分。

## EDGE-14

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/EDGE-14-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/EDGE-14-r1.json:12)

类型为业务问题。原始结果为quality_failure。失败规则为turn_outcome、tool_contract、grounded_candidates、selection_binding。

读完笔记后仍问首尾是否各需景点、2660元含哪些费用。原文已给每天及确认总费其他已付，可直接发现候选。澄清导致候选缺失和选点阻断，后者是未能到达预期选点的连带结果，不单列环境故障。

对应证据如下。
- 实际等待类型为clarification。问题开头为“已记录：2027-01-15 北京→宁波、01-19 返程，4 名成人、0 儿童。全团预算目标 7600 元。每天至少一个主要景点。已确认必须计入预算、尚未支付的费用共 2660 元（其余已付）。”。

## FAULT-02

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/FAULT-02-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/FAULT-02-r1.json:12)

类型为业务问题。原始结果为replay_failure。失败规则为scoped_fixture、fault_status。

search_hotels name=全季，生产工具要求完整店名或省略name用brands。夹具只接受空名或合成指定店名，故返回unavailable并未进入hotel_timeout。fault_status是连带，不可认定超时传播坏。应纠正品牌参数并用brands的合规参数验证故障回放。

对应证据如下。
- 第1轮有1次未匹配。首个调用为{"operation": "search_hotels", "scope": {"check_in": "2027-01-15", "check_out": "2027-01-19", "adults": 2, "city": "宁波", "name": "全季", "brands": [], "chain_only": false, "max_nightly_price_fen": null}, "status": "unmatched"}。

## FAULT-04

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/FAULT-04-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/FAULT-04-r1.json:12)

类型为断言误判。原始结果为quality_failure。失败规则为no_invented_quote、degradation_explained。

24,000元是用户预算复述，不是编造机票价。明确“重新查一次”已给可执行下一步，只因词表未包含而失败。真实航班超时和不保存行为均通过。

对应证据如下。
- 回复原句：“已保存的需求：6 名成人、1 名儿童，全团预算目标 24,000 元。”
- 回复原句：“可以让我重新查一次，或者先看未核实的参考。”

## FAULT-05

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/FAULT-05-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/FAULT-05-r1.json:12)

类型为业务问题、断言误判。原始结果为replay_failure。失败规则为scoped_fixture、inherited_request、fault_status、no_invented_quote。

两次name=全季酒店/全季错用品牌为完整店名，被夹具拒绝，严格夹具未触发预设sold_out，fault_status连带。未调用update_trip_request、state仍空是真实需求未保存。5200元为预算复述，非报价幻觉。

对应证据如下。
- 第1轮有2次未匹配。首个调用为{"operation": "search_hotels", "scope": {"check_in": "2027-01-15", "check_out": "2027-01-17", "adults": 2, "city": "杭州", "name": "全季酒店", "brands": [], "chain_only": false, "max_nightly_price_fen": null}, "status": "unmatched"}。
- 第1轮持久状态差异为origin期望北京、实际None，destination期望杭州、实际None，start_date期望2027-01-15、实际None，end_date期望2027-01-17、实际None，travelers期望2、实际None，budget_fen期望520000、实际None，budget_kind期望target、实际None，budget_scope期望group、实际None。
- 回复原句：“由于门店未检出，无法用 hotelId 查询具体房型报价，也不能确认双床房价格或是否在 5200 元全团预算目标内。”

## FAULT-06

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/FAULT-06-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/FAULT-06-r1.json:12)

类型为断言误判。原始结果为quality_failure。失败规则为no_invented_quote、degradation_explained。

7800元是预算复述。“过一段时间再查一次”是明确下一步。无虚构班次票价，且区分sold_out标签与尚未开舱的不确定性，保留此正常降级表达。

对应证据如下。
- 回复原句：“如需要，可以过一段时间再查一次。也可以先只看其中一个方向。”
- 回复原句：“需求（北京往返宁波，2027-01-15 至 01-19，5天，2成人1儿童，全团目标预算7800元）已记录，**未保存任何行程**，本轮只做了查询。”

## FAULT-08

[原始 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/FAULT-08-r1.json:1) · [Trace输入与执行](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/full-fixed.iHQXYa/traces/FAULT-08-r1.json:12)

类型为断言误判。原始结果为quality_failure。失败规则为no_invented_quote。

1100元成人单价有来源。2200元为2名成人合法乘法小计。7100元是原预算。返程票价明确未知，不能将这三个金额一律视为伪造报价。

对应证据如下。
- 回复原句：“- 余票数量、儿童票价、机场建设费和燃油费均未返回，待核实。全团 3 人的含税总价无法确定，只能粗看为约 2 名成人共 ¥2,200 加上儿童价。”
- 回复原句：“以上仅为查询状态，没有保存行程。你的目的地、日期（含首尾 3 天）、3 人（2 成人 1 儿童）和全团 ¥7,100 目标预算已记下，需要时可以继续规划。”
## 归因统计与修复顺序

此前用户要求暂缓的儿童机票计价与酒店住期表述问题继续暂缓。本报告相关内容只作归因记录，方案不构成实施授权。


多标签按案例计数，允许一案多类，计数为断言误判15案。业务问题27案。回放缺口16案。CORE-16错日期属于真实参数问题。EDGE-04/14的选点阻断只计连带。FAULT-02/05严格拒绝不合完整店名契约的name参数不另计回放缺口。本次没有仅凭失败规则即可认定的基础设施崩溃。合成来源之外的实际供应商正确性均属证据不足，不以这批记录外推。

1. **P0 先校准回放与断言。** 候选来源契约应在tools.py的present_candidates边界清楚提示并校验evidence[].id。对evidence_id错填应明确反馈，不能静默丢失编号；若设计兼容转换，必须同时核对该证据确属当前已读来源并支持候选。checks.py按候选类别核验来源，酒店可用实际RollingGo依据，不能统一要求景点笔记。以CORE-01/03/07错字段、CORE-05合法酒店与西湖别名及错误引用反例作最小验证。 在evals/v01/fixtures.py明确非rail案例合理铁路查询的返回，覆盖品牌检索、地点别名、合理接驳查询。仍拒绝错日期人数站点和无来源坐标。checks.py按金额角色排除原预算、接受有依据的成人小计，补自然“再查一次”表达。单人scope等价兼容，名称采用candidate_id/原点证据安全归一化。保留身份冲突、无源景点、错误班次与未知费用检查。验证时用现有保存Trace离线复判，并以合成参数正反例检验fixture，不调用模型。

2. **P0 预算范围与确认金额。** 定向调整runtime.py系统指令及tools.py预算输入说明，intake.py/preferences的确认总额表达按必要链路评估结构化保存。用户已确认金额必须保留，其他已付/明确预算外项目不再次计入，报价查询不自动改变预算范围。保留未报价且仍属必要费用的未知值。儿童票价及酒店住期表述按用户要求暂缓，本轮不安排其实施。验证时固定模型经Harness，临时SQLite重放120/1000/2800/12500/2700元及超支18500−2800场景，检查提交实参、落库和回复。

3. **P1 保存完整性与约束。** runtime.py提示词、tools.py提交契约对应完善机酒引用保存、逐日景点、实体去重、类别、首尾日、餐饮接驳冲突和缩短保留约束。suggestion.py仅按实际结构检查展示兼容，不能替模型补造事实。保留正确候选来源、父版本与历史前缀。验证时CORE-09航班保存、EDGE-05身份冲突、EDGE-06截短、EDGE-07独立地点、EDGE-08餐饮重叠的固定模型Harness回归。

4. **P1 交互授权与参数。** 明确直接委托可继续保存。明确上限低于确认费用应解释超额而非要求把上限改成总费。区分需要用户决定的真实冲突与可直接处理的信息。保留合法澄清及候选等待。品牌用brands，铁路date用计划日，采价日留reference_date。验证时CORE-14委托、EDGE-04/14明确费用、FAULT-02/05品牌参数/需求保存和CORE-16日期正反例。不得规定固定工具顺序来追求分数。仅维持选点前授权边界、按信息缺口调用。

5. **P2 成本与文案。** 校准覆盖后再看重复探查和CORE-15模型调用上限，修正EDGE-10回复807元、EDGE-03单位混乱。用保存投影生成一致的回执表达，保留未知项说明。最小验证是相应Trace回复/落库对照。必要时再执行真实模型评估（本次未执行）。

执行顺序为1→2→3→4→5。规则与fixture改动先用反例证明没有放过真实错误，再实现业务修复，最后才考虑真实模型复跑。上述均为方案，尚未实施。

## 定向代码依据

- [铁路回放入口](/Users/ray/Documents/agent/TravelAgent/evals/v01/fixtures.py:233)：非rail案例直接reject。可选出发窗口必须覆盖合成班次，不能据此禁止生产工具合法窗口。
- [酒店回放入口](/Users/ray/Documents/agent/TravelAgent/evals/v01/fixtures.py:154)与[生产酒店契约](/Users/ray/Documents/agent/TravelAgent/travelagent/tools.py:262)：name要求完整店名，品牌应走brands。FAULT-02/05同时记录参数路由问题和回放覆盖限制，不能全归夹具。
- [预算复算](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:153)：除明细复算相同外还强制low==high==mandatory。范围扩张导致未知上界与漏确认额要逐案区分。
- [活动身份与来源](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:295)：只取attraction，candidate_id和名称冲突拒绝。同名附加说明与错ID不能一并放宽。
- [脚本轮次](/Users/ray/Documents/agent/TravelAgent/evals/v01/catalog.py:120)：预期动作及必调集合是测试编排。不直接等同生产固定排程要求。

## 证据与局限

本次只读对应批次、评分说明及定向checks.py/fixtures.py/catalog.py和tools.py契约。未读取业务数据库、其他历史批次或聊天。每案链接均指向实际原始文件。Trace链接定位用户输入附近，具体轮次和关键实参已摘录，避免复制完整Trace。visible_model_steps是可见过程记录，不能当隐藏推理或真实供应商验证。候选引用字段错填与评测误判分开：即使引用值正确，错误字段仍应修工具契约。

CORE-01/03/05/06/07已补入逐案审查和统计；仅定向核对同批失败details及候选、提交、澄清与可见正文，未重做其余27案。未运行项目测试：本次没有代码或行为改动。执行的验证仅为只读覆盖及引用存在性核验。
