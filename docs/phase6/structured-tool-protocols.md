# 路线、航班与住宿工具模型协议实施

2026-12-15 已实施 `query_route`、`query_flights`、`search_hotels`、`query_hotel_quote` 的模型投影及必要兼容，由修改agent实施。依据四份原方案：[路线](query-route-protocol-plan.md)、[航班](query-flights-protocol-plan.md)、[酒店搜索](search-hotels-protocol-plan.md)、[酒店报价](query-hotel-quote-protocol-plan.md)。

保留已交付的搜索笔记、正文和图片投影；未实施 `query_rail`、`present_candidates`、`ask_user` 方案。供应商筛选/排序/数量/取整/调用策略不变，未新增账本、候选池、摘要、最新会话状态字段、强制查询、分页或新鲜度策略。

## 公共接口与完整保存边界

`structured_context.project_structured_result(result, tool_name=None, reference=None, expires_at=None, record_index=None)` 生成模型副本。完整标准化结果仍由 DataToolHost 先分配目录证据 ID、写 SQLite，再投影；不覆盖 `source_snapshots()`、历史完整证据或认证 HTTP `/sessions/{id}/context/{reference}` 读取。原工具外壳的 `scope/queried_at/result_reference` 沿用，新增模型可见的原 `expires_at`、条目 `evidence_id` 和按下述条件提升的 `meta`。

关联优先使用原 ID、来源/原引用和完整业务内容的一致性，不按列表位置、航班号或 Python 共享对象猜配；独立等值的模拟来源副本也可关联。缺 ID、同内容多来源歧义或字段冲突时保留无法可靠映射的原项与完整证据，输出一条有界的 `evidence_mapping_unavailable` 提示，不生成新 ID。两个完全相同路线载荷而原路径引用不同的情形也不合并、不按数组位置猜配。

成功投影无缺失/提示时省略空 `missing/warnings`，真实未知值和非空缺失保留。原失败 `data={}` 或旧简化 `data={duration_minutes:15}` 不凭空增加 `routes=[]`、证据或推导值。旧检查点与回读用对应工具记录的 name/expiry 兼容失败、空航班等没有可识别业务形状的结果。

## 四工具返回摘要

以下均为合成片段，省略不变外壳；每条 ID 沿用已保存目录。改造前业务载荷分别重复在列表、目录 data，航班/住宿报价还带内嵌来源副本。

### query_route

```json
{
  "source":"amap",
  "meta":{"mode":"walking","time_basis":"query_snapshot"},
  "scope":{"origin":"121,31","destination":"122,32","at":"2026-12-20"},
  "data":{
    "routes":[{"duration_minutes":2,"distance_meters":null,"evidence_id":"e1"}],
    "evidence":[{"id":"e1","reference":"route:121,31:122,32:walking:0","status":"verified"}]
  }
}
```

实际有效 mode/time_basis 仅在各项存在且一致时提升；默认 walking 从原保存路线确认，不从当前可变默认值倒推。与 scope 中明确存在且严格相等的端点、地点 ID、requested_at 副本可删除，其含义从原 scope 继承；不同的逐项端点保持为覆盖，缺 scope 则保留条目字段。无 scope 的默认空 ID/时点不擅自补成有值。

分钟向上取整、0 秒、未知距离及原方向顺序保持；`at` 仍不发送为未来路况预测条件，`query_snapshot` 不保证未来准点、已含缓冲或交通金额。没有有效 duration 仍为 unknown，不变成 0 分钟。

### query_flights

```json
{
  "data":{
    "options":[{"direction":"return","segment":{"flightNumber":"XX1","depTime":"2026-12-22T22:30:00+08:00","arrTime":"2026-12-23T01:00:00+08:00"},"quote_scope":{"direction":"return","cabin":null},"price_basis":"platform_reference","reference_price_fen":12345,"starting_price":true,"fares":[],"fuel_surcharge_fen":null,"status":"estimated","evidence_id":"e1"}],
    "option_count":12,
    "directions":{"return":{"status":"estimated","option_count":12}},
    "evidence":[{"id":"e1","source":"flight_price_compare","reference":"原报价引用","status":"estimated"}]
  }
}
```

内嵌 `evidence` 改为 `evidence_id`，目录保留逐条 source，批次不假装只有飞常准。方向、segment（含跨日）、实际 quote_scope、currency、price_basis、选项状态、多舱 fares、税费、平台列表及 starting_price 都保留。顶层原请求 scope 不覆盖返程反向或平台 cabin=null。

`option_count` 与方向计数仍是原截取前数量，不改成返回数组长度；当前每方向最多 10 项，主/补来源排序及补价保留策略未改。同航班不同来源或舱位不合并；未知税费/余票、0 座位、成人参考与团队不可订报价含义不变。

### search_hotels

```json
{
  "meta":{"currency":"CNY","reference_price_unit":"room_night"},
  "data":{
    "hotels":[{"hotelId":101,"name":"合成酒店","address":"合成路1号","reference_nightly_price_fen":12345,"evidence_id":"e1"}],
    "unpriced_hotels":[{"hotelId":"102","name":"合成酒店乙","reference_nightly_price_fen":null,"evidence_id":"e2"}],
    "excluded_over_budget":1,
    "evidence":[{"id":"e1","source":"rollinggo","reference":"101","status":"estimated"},{"id":"e2","source":"rollinggo","reference":"102","status":"unknown"}]
  }
}
```

经复核采用必要差异：**目录保留逐条 source=rollinggo，顶层不重复 source**。酒店原 reference 无可靠类型标记，独立携带或保存到 selected 后仍需识别来源；不能为节省一个小字段就猜测所有无 source 的旧引用。其余来源有明确原引用/逐项来源时按方案处理。

保留两个原分组、组内顺序、hotelId 原类型、完整地址及品牌/坐标/标签/命中连锁分支。无上限时未知价仍可在 hotels；列表参考价不是房型、整住期或团队库存报价。只有存在明确 `reference_nightly_price_fen` 标准化字段且没有显式不同币种/单位时提供 CNY/room_night 元信息，不对简化输入捏造价格、币种或单位。

### query_hotel_quote

```json
{
  "source":"rollinggo",
  "meta":{"currency":"CNY"},
  "data":{
    "lodging_quotes":[{"hotel_id":101,"room_type":"大床房","average_nightly_price":"123.45","estimated_total_fen":24690,"nights":2,"rooms":1,"adults":2,"evidence_id":"e1"},{"hotel_id":101,"room_type":"双床房","average_nightly_price":"234.56","estimated_total_fen":46912,"nights":2,"rooms":1,"adults":2,"evidence_id":"e2"}],
    "evidence":[{"id":"e1","reference":"101:rate:1","status":"estimated"},{"id":"e2","reference":"101:rate:2","status":"estimated"}],
    "costs":[{"category":"lodging","unit":"order","status":"estimated","low_fen":24690,"high_fen":24690,"evidence_ids":["e1"]}]
  }
}
```

例子中选用的双床房 e2 比原默认最低大床房 e1 贵，costs 仍关联原最低项，不替用户换房型或改预算。展平报价保留实际住期、成人/单房/房晚、房型、取消条件及均夜元字符串和整段整数分；只对确认共同的 CNY 提升币种。costs 的 low/high/unit/status 保留，只把内嵌来源改为 evidence_ids。顶层 verified 与证据 estimated 不强行统一。

原无 costs 的简化输入继续无 costs，`average_nightly_fen` 不改名或转换为元字符串；原 reference 不重造为 rate 序号。多人/多房、日期、酒店/住期不匹配、无库存和不合格房型状态仍由原适配器决定。

## 回读、历史与可信提交

- 首次、同 ID 重放、整份 read_evidence、别名和旧检查点共用投影，内层仍是原查询时间/原 expiry；别名定位原结果，不包装增长或重新查供应商。单证据定向读取保留一份完整来源及原 expiry，历史 snapshot 保留原读取语义。跨会话拒绝，四工具不支持正文/评论分页。
- 旧记录没有可得 expiry 时不按当前时钟补 7 天。旧失败/空结果按记录 name 解析；即使旧回读回执异常比原结果保存更久，也不以回执为由继续提供已过期原结果。
- 模型侧候选、提交参数、版本、等待 metadata、业务状态中的四工具来源目录可精简，但显式单证据回读保留内容。历史行程 lodging_quotes 是业务报价，保留其唯一业务数据；完整版本和 `section=lodging_quotes` 回读都不将报价删成空索引。L2 继续仅处理笔记。
- 提交只需在 lodging_quotes 填采用报价的 `evidence_id`，宿主从可信完整来源补全，不把新的工具业务行直接当作提交 Schema。预算继续使用既有 total_low_fen/total_high_fen 等字段，采用非最低房型时按该房型报价重新形成预算，未知必要费用保持未知。
- 可信 ID 补全来自本会话实际四工具/图片记录及不可变历史版本完整快照，活动工具记录优先。selected 或模型自报同 ID 的 source、金额/房型不能覆盖本机事实。主方案与备选均补全，再还原 lodging_quotes 展示；不回写旧版本。工具结果过期后，模型以历史轻量 ID 修订仍能归档完整四工具和图片来源。

## 代码与说明

新增 `structured_context.py`；必要调用链位于 `tools.py`、`agent_context.py`、`suggestion.py`。`ToolResult.meta` 为可选，提交 lodging_quotes 参数显式支持 evidence_id。更新四工具及 read_evidence 说明，`TRAVEL_SYSTEM_PROMPT` 没有旧证据结构依赖，本次未修改；供应商适配器、HTTP 路由、页面及 Store 表结构未修改。

## 评测夹具边界

现行 `evals/v01` 的 insights 夹具在标准化适配器方法边界注入，固定和真实模式都经 DataToolHost 入库后投影，但并不调用真实高德/RollingGo/VariFlight 解析原包。路线夹具只有 duration_minutes；航班使用部分别名和简化票价；酒店卡片缺部分生产价格字段；报价缺 costs 且使用 average_nightly_fen。这些输入保持原义，不升级成最终模型回执，不从缺失推造生产字段。

本次未修改现行案例、供应商输入夹具、FixedPlanner 或评分，未搭建新评测体系。专项使用生产适配器加模拟供应商，固定模型直接消费实际 ToolResultBlock，不靠 SQLite 完整副本证明模型能读新协议。

## 实际验证与限制

按用户要求未运行全库、回归评测、v0.1 fixed/real 批次、真实模型或供应商、浏览器、外部观测；未访问运行中业务数据库。实际仅运行必要定向验证：

- `test_structured_tool_protocol.py` 新增 14 项，覆盖生产适配器四工具、默认/公交与秒取整、两方向双来源与原计数、两酒店组与连锁部分失败、房型排序和元/分单位、独立等值来源映射与歧义、首次与同 ID 重放、整份/单证据/别名、失败空结果和旧检查点、原 expiry/会话隔离、取消/超时、可信主备方案归档及过期后修订。
- 正常 Harness + 固定日期 + 生产适配器/本机供应商替身 + 临时 SQLite：查询四工具，固定模型读取实际可见返回，采用非最低双床房，试算含未知必要接驳费的预算并提交；预算上界仍未知，版本完整来源仍保存。没有新增固定查询工作流。
- 挑选 5 项既有相关测试，涵盖公交 at 非预测、航班主失败补成功和跨日、酒店分店地址、酒店估算条件、已交付图片完整归档保护。更新旧模型返回断言，不改其他工具业务预期。
- 编译检查覆盖修改模块与专用测试。最终专项 14 项通过，5.017 秒；5 项既有定向测试通过，0.279 秒。日志为 `/tmp/travelagent-four-tools-directed.log`。

未衡量真实模型质量、完整业务回归、输入峰值或实际 token/成本变化；不能把去掉两三处对象副本说成整体成本固定降低某个倍数。关联不足时保守载荷可能仍有重复，这是有意保留的信息边界。
