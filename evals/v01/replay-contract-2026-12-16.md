# 回放参数契约收尾（2026-12-16）

本轮只修改 fixtures.py、test_replay_contract.py 与本文。没有调用真实模型、真实供应商或业务库。固定模型集成经 run_case → Harness.handle_event，在 runner 的临时 SQLite 沙箱执行。旧 Trace 的 unmatched 保持原样；新契约命中不能改写历史自然模型结论。

## 生产依据与匹配边界

[工具 schema](../../travelagent/tools.py:50) 的 adults 是**单间参考成人数**：“标间默认填2，单人查价填1”。这是参数描述中的默认语义，adults 仍为必填，并无自动填2逻辑。[Insights.query_hotel_quote](../../travelagent/providers/insights.py:423) 接受1至2；供应商接受某参数并不证明它满足本案用户条件。CORE14用户明确“我自己”，fixture期待1正确。FAULT02本来就是2成人+1儿童，一间双床房；两次实际调用 adults 都是2，首次命中timeout，失败不在人数字段。

[RollingGo.search_hotels](../../travelagent/providers/rollinggo.py:59) 将无name的city原文同时传为originQuery/place，placeType为城市。因此“宁波海曙”不是另一城市或店名，而是收窄到本案海曙区的合法搜索文本。匹配只接受本案城市、本案城市+本案已知district（可带“市”，district可省末尾“区”）。不做任意前缀、模糊区县或跨市匹配；保留scope.search_area原词、scope.district定位；合成酒店原地址位于该district。这个等价仅用于酒店搜索，不外溢至地点核址、天气或路线。

[VariFlight.search](../../travelagent/providers/variflight.py:124) 未将机场PEK自动映射成城市BJS：kind=city时将输入原码当city_code发出。fixture不因它满足三字码正则就接受其代表北京全城；PEK→BJS会扩大/改变查询范围，保留待修业务参数错误。

| 工具 | 严格参数 | 等价参数 | 无关展示/关联参数 | 默认语义 |
|---|---|---|---|---|
| search_feeds/get_feed_detail | 城市检索前缀、排序枚举；note ID/token绑定 | 关键词NFKC及标点 | 无 | 不补造详情token |
| resolve_place | 所在城市、实际实体；地址须为已返回来源地址 | 已列站名、机场别名、受限名称描述 | candidate_id | 无 |
| search_hotels | 本案住期、单间成人数、真实店名；品牌须全为全季/全季酒店 | 市后缀；本案城市+已知区县；品牌顺序去重 | 无；chain_only/预算仍记录于scope | name省略为城市搜索，brands空，chain_only=false，预算无上限 |
| query_hotel_quote | hotelId原值、住期、单间成人数、rooms=1 | 无人数等价 | candidate_id/hotel_name只关联展示 | rooms省略=1，不能覆盖显式rooms |
| query_flights | 城市/机场范围、日期、方向、成人儿童、舱等 | 三字码大小写；往返合查或分查 | 无 | kind=city、cabin=ECONOMY；不将机场自动当城市 |
| query_weather | 本案城市、日期在本案范围内 | 日期排序去重 | 无 | 无 |
| query_route | 来源返回坐标、城市归属、walking/transit | 无 | origin_id/destination_id关联，at保留于请求时间 | mode=walking |
| query_rail | 日期、方向、人数、席别、站名归属、合法时间窗 | 明列站名别名；允许站点仅在本案城市内 | 无 | direction=outbound、席别使用本案要求；不覆盖显式条件 |

这不是将任意供应商可接受参数均判通过。参数匹配须同时满足工具协议与用户明确条件；有效但改变人数、日期、方向、实体、城市范围的调用仍unmatched。酒店品牌匹配额外收紧为显式别名全集，避免“全季假品牌”或混入其他品牌被原any包含判断误接纳。

## 五项逐条分类

以下JSON保留旧结果并给出参数级复核，不把确定性测试称为自然模型重跑。

```json
[
  {"case_id":"CORE-14","turn":0,"operation":"search_hotels","old_outcome":"replay_failure","actual_adults":2,"expected_adults":1,"classification":"business_argument_error","decision":"retain_rejection","reason":"explicit_solo_overrides_standard_room_default"},
  {"case_id":"FAULT-02","turn":0,"operation":"search_hotels","old_outcome":"replay_failure","actual_adults":2,"expected_adults":2,"classification":"evaluation_misjudgment","decision":"bounded_district_search_equivalence","reason":"first_city_Ningbo_timeout_then_city_Ningbo_Haishu_unmatched"},
  {"case_id":"FAULT-03","turn":0,"operation":"search_hotels","old_outcome":"replay_failure","actual_adults":1,"expected_adults":1,"classification":"business_argument_error","decision":"retain_rejection","reason":"brand_in_concrete_hotel_name_field"},
  {"case_id":"FAULT-05","turn":0,"operation":"search_hotels","old_outcome":"replay_failure","actual_adults":2,"expected_adults":2,"classification":"business_argument_error","decision":"retain_rejection","reason":"brand_in_concrete_hotel_name_field_then_valid_brand_query_sold_out"},
  {"case_id":"FAULT-06","turn":0,"operation":"query_flights","old_outcome":"replay_failure","actual_origin":"PEK","expected_origin":"BJS","classification":"business_argument_error","decision":"retain_rejection","reason":"airport_code_labeled_city_no_production_alias_conversion"}
]
```

| 案例 | 原报告与原始参数/turn证据 |
|---|---|
| CORE14 | [JSON](../../.local/evals-v01/closeout-final-real-20261216/CORE-14-r1.json) · [Trace](../../.local/evals-v01/closeout-final-real-20261216/traces/CORE-14-r1.json) /turns/0/input、/turns/0/replay（两次酒店调用2成人） |
| FAULT02 | [JSON](../../.local/evals-v01/closeout-final-real-20261216/FAULT-02-r1.json) · [Trace](../../.local/evals-v01/closeout-final-real-20261216/traces/FAULT-02-r1.json) /turns/0/replay/0首次timeout、/1宁波海曙unmatched |
| FAULT03 | [JSON](../../.local/evals-v01/closeout-final-real-20261216/FAULT-03-r1.json) · [Trace](../../.local/evals-v01/closeout-final-real-20261216/traces/FAULT-03-r1.json) /turns/0/replay/0、/1的name分别全季酒店/全季 |
| FAULT05 | [JSON](../../.local/evals-v01/closeout-final-real-20261216/FAULT-05-r1.json) · [Trace](../../.local/evals-v01/closeout-final-real-20261216/traces/FAULT-05-r1.json) /turns/0/replay/0的name及/1合法brands |
| FAULT06 | [JSON](../../.local/evals-v01/closeout-final-real-20261216/FAULT-06-r1.json) · [Trace](../../.local/evals-v01/closeout-final-real-20261216/traces/FAULT-06-r1.json) /turns/0/replay/0..2，往返合查及双方向分查均将PEK标为city |

## 验证

专项命令：`.venv/bin/python -m unittest discover -s tests -p test_replay_contract.py -v`。覆盖六组：区县搜索等价且保持timeout、人数日期区县品牌店名拒绝、报价rooms默认与展示上下文、航班范围/方向/人数/日期、无来源坐标、固定模型正常Harness正反例（合法区县路径pass，错人数路径replay_failure，均完成终态且Trace齐全）。全库与统一离线复判由主任务集成后执行；无新增真实模型或供应商验证。

实际结果：专项6项全部通过（最终运行2.946秒）。Harness测试用明确合成回答“酒店搜索超时，房价未知。下一步我会重新查询酒店房价。”隔离同时进行的降级语义判定校准，测试仍通过正常工具与Harness生命周期。没有将原FixedPlanner旧文案的语义判定混作参数匹配结论。
