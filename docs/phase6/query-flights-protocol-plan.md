# query_flights 返回协议调整方案

日期：2026-12-15。状态：**2026-12-15 已实施核心投影与必要兼容**，见[实施与实际定向验证](structured-tool-protocols.md)。以下保留原设计依据及原验证计划，不代表全部计划均已执行。原方案阶段仅设计，未改业务代码/测试/夹具，未运行测试、评测或真实调用，未访问业务库。参考[read_note](read-note-protocol.md)、[search_notes](search-notes-protocol.md)、[读图方案](read-note-image-protocol-plan.md)和[铁路方案](query-rail-protocol-plan.md)，本方案不引入铁路新鲜度、笔记分页、摘要或新的会话状态。

## 实际现状

[VariFlight.search](../../travelagent/providers/variflight.py) 按已确认城市/机场范围、日期、成人儿童人数和舱等查价。带 return_date 时分别查两段单程，返程反转两端；原请求scope不是每条报价的实际quote_scope。主来源可能返回同航班多个所选舱等的fare记录，价格/税费单位由元转换为整数分，座位未知保留null。

经济舱且主来源无已核实报价或指定起飞时段时，已启用的 [FlightPriceCompare](../../travelagent/providers/flight_price_compare.py) 补查单程直飞。它返回平台参考价、平台列表、起价标记，不能确认舱位、座位或含税团队总价。主/补来源均可能出现在同一结果。

每个方向先排列主来源verified、再平台参考价、再主来源缺价项，最多输出10条；显式时段比较时可能替换第10条以保留补充报价。`option_count`及directions.option_count在截取前计数，**不保证等于模型options长度**。每项完整业务内容同时出现于options、内嵌evidence.data与顶层evidence.data。本方案去掉这些大对象副本，不改取价、筛选、排序、数量或价格含义。

## 合成前后示例

以下是一成人单程的主来源成功例，ID缩短；已有scope/queried_at/result_reference前后均列出。

改动前：
```json
{
  "status": "verified",
  "result_reference": "r1",
  "queried_at": "2026-12-15T02:00:00+00:00",
  "scope": {
    "origin": "BJS",
    "destination": "SHA",
    "departure_date": "2026-12-20",
    "adults": 1,
    "children": 0,
    "origin_kind": "city",
    "destination_kind": "city",
    "cabin": "ECONOMY"
  },
  "data": {
    "options": [
      {
        "direction": "outbound",
        "segment": {
          "flightNumber": "CA0001",
          "depTime": "2026-12-20T09:00:00+08:00",
          "arrTime": "2026-12-20T11:00:00+08:00",
          "depAirport": "PEK",
          "arrAirport": "SHA"
        },
        "currency": "CNY",
        "price_basis": "published_cabin_fare",
        "airport_construction_fee_fen": 5000,
        "fuel_surcharge_fen": 8000,
        "fares": [
          {
            "cabin_name": "经济舱",
            "cabin_code": "Y",
            "price_fen": 60000,
            "reported_seats": 5
          }
        ],
        "quote_scope": {
          "direction": "outbound",
          "date": "2026-12-20",
          "origin_city_code": "BJS",
          "destination_city_code": "SHA",
          "origin_airport": null,
          "destination_airport": null,
          "cabin": "ECONOMY"
        },
        "status": "verified",
        "evidence": {
          "id": "e1",
          "source": "variflight",
          "reference": "flight:2026-12-20:outbound:CA0001:0",
          "status": "verified",
          "queried_at": "2026-12-15T02:00:00+00:00",
          "data": {
            "direction": "outbound",
            "segment": {
              "flightNumber": "CA0001",
              "depTime": "2026-12-20T09:00:00+08:00",
              "arrTime": "2026-12-20T11:00:00+08:00",
              "depAirport": "PEK",
              "arrAirport": "SHA"
            },
            "currency": "CNY",
            "price_basis": "published_cabin_fare",
            "airport_construction_fee_fen": 5000,
            "fuel_surcharge_fen": 8000,
            "fares": [
              {
                "cabin_name": "经济舱",
                "cabin_code": "Y",
                "price_fen": 60000,
                "reported_seats": 5
              }
            ],
            "quote_scope": {
              "direction": "outbound",
              "date": "2026-12-20",
              "origin_city_code": "BJS",
              "destination_city_code": "SHA",
              "origin_airport": null,
              "destination_airport": null,
              "cabin": "ECONOMY"
            },
            "status": "verified"
          }
        }
      }
    ],
    "option_count": 1,
    "directions": {
      "outbound": {
        "status": "verified",
        "option_count": 1
      }
    },
    "evidence": [
      {
        "id": "e1",
        "source": "variflight",
        "reference": "flight:2026-12-20:outbound:CA0001:0",
        "status": "verified",
        "queried_at": "2026-12-15T02:00:00+00:00",
        "data": {
          "direction": "outbound",
          "segment": {
            "flightNumber": "CA0001",
            "depTime": "2026-12-20T09:00:00+08:00",
            "arrTime": "2026-12-20T11:00:00+08:00",
            "depAirport": "PEK",
            "arrAirport": "SHA"
          },
          "currency": "CNY",
          "price_basis": "published_cabin_fare",
          "airport_construction_fee_fen": 5000,
          "fuel_surcharge_fen": 8000,
          "fares": [
            {
              "cabin_name": "经济舱",
              "cabin_code": "Y",
              "price_fen": 60000,
              "reported_seats": 5
            }
          ],
          "quote_scope": {
            "direction": "outbound",
            "date": "2026-12-20",
            "origin_city_code": "BJS",
            "destination_city_code": "SHA",
            "origin_airport": null,
            "destination_airport": null,
            "cabin": "ECONOMY"
          },
          "status": "verified"
        }
      }
    ]
  },
  "evidence_ids": [
    "e1"
  ],
  "missing": []
}
```

建议改动后：
```json
{
  "status": "verified",
  "result_reference": "r1",
  "queried_at": "2026-12-15T02:00:00+00:00",
  "scope": {
    "origin": "BJS",
    "destination": "SHA",
    "departure_date": "2026-12-20",
    "adults": 1,
    "children": 0,
    "origin_kind": "city",
    "destination_kind": "city",
    "cabin": "ECONOMY"
  },
  "evidence_ids": [
    "e1"
  ],
  "expires_at": 1797904800,
  "data": {
    "options": [
      {
        "direction": "outbound",
        "segment": {
          "flightNumber": "CA0001",
          "depTime": "2026-12-20T09:00:00+08:00",
          "arrTime": "2026-12-20T11:00:00+08:00",
          "depAirport": "PEK",
          "arrAirport": "SHA"
        },
        "currency": "CNY",
        "price_basis": "published_cabin_fare",
        "airport_construction_fee_fen": 5000,
        "fuel_surcharge_fen": 8000,
        "fares": [
          {
            "cabin_name": "经济舱",
            "cabin_code": "Y",
            "price_fen": 60000,
            "reported_seats": 5
          }
        ],
        "quote_scope": {
          "direction": "outbound",
          "date": "2026-12-20",
          "origin_city_code": "BJS",
          "destination_city_code": "SHA",
          "origin_airport": null,
          "destination_airport": null,
          "cabin": "ECONOMY"
        },
        "status": "verified",
        "evidence_id": "e1"
      }
    ],
    "option_count": 1,
    "directions": {
      "outbound": {
        "status": "verified",
        "option_count": 1
      }
    },
    "evidence": [
      {
        "id": "e1",
        "source": "variflight",
        "reference": "flight:2026-12-20:outbound:CA0001:0",
        "status": "verified"
      }
    ]
  }
}
```

### 多来源与跨日的补充选项

以下是同协议中的一条返程平台选项示意；对应目录需另外有 `{id:e2, source:flight_price_compare, reference:原引用, status:estimated}`。不能把批次来源统一写成variflight，也不能把它合并进主来源fares。

```json
{
  "evidence_id": "e2",
  "direction": "return",
  "segment": {
    "flightNumber": "MU0002",
    "depTime": "2026-12-22T22:30:00+08:00",
    "arrTime": "2026-12-23T00:30:00+08:00",
    "depAirport": "SHA",
    "arrAirport": "PEK"
  },
  "currency": "CNY",
  "price_basis": "platform_reference",
  "reference_price_fen": 45000,
  "platform": "同程",
  "starting_price": true,
  "platform_quotes": [
    {
      "platform": "同程",
      "price_fen": 45000,
      "starting_price": true
    },
    {
      "platform": "美团",
      "price_fen": 47000,
      "starting_price": false
    }
  ],
  "airport_construction_fee_fen": null,
  "fuel_surcharge_fen": null,
  "fares": [],
  "quote_scope": {
    "direction": "return",
    "date": "2026-12-22",
    "origin_city_code": "SHA",
    "destination_city_code": "BJS",
    "origin_airport": null,
    "destination_airport": null,
    "cabin": null,
    "time_pref": "红眼"
  },
  "status": "estimated"
}
```

## 字段、状态与计价语义

| 字段 | 建议 |
| --- | --- |
| options[].evidence | 删除完整对象，改成evidence_id；按原已保存ID/原引用配对，不按航班号简单去重 |
| 目录 id/source/reference/status | 保留逐条来源，因为批次可混合两个来源；原reference是含日期方向航班及序号的报价引用，不等同航班号；删除data和逐条queried_at |
| segment | 原样保留真实起降机场及本地ISO时刻，包括跨日到达，不从scope的城市码/日期简写回填 |
| direction和quote_scope | 初版均保留。direction用于方向索引；quote_scope是规范化实际报价条件，含返回程反向城市码、机场筛选、采价日和舱等，不能机械继承顶层原请求 |
| currency、price_basis | 在选项保留，不强推成批次公共字段。主报价与平台报价的价基不同；缺失的旧/夹具currency不能凭空补造 |
| fares | 保留同航班多个舱位代码/名称、price_fen和reported_seats；一项证据支持整个选项，不新增每个fare的证据ID。零座位与null不同，未知价格不能置0 |
| 税费 | 基建费和燃油费继续分列，null为未知；不能把它们静默包含进票面价或根据平台价格推断已含税 |
| 平台字段 | reference_price_fen/platform/starting_price/platform_quotes全部保留；最小展示价与其他平台记录是汇总和比较关系，不是完整证据重复。起价true仍为起价 |
| options[].status及目录status | 均保留：选项状态便于直接筛选，目录状态是证据性质；当前常相同不代表可用批次status替代每项。不得把estimated改为verified |
| directions/option_count | 保留原方向状态、primary_status/supplement_status及截取前计数；不为去重把计数改成返回数组长度，不宣称全量航班覆盖 |

顶层status按方向状态聚合，可与某个方向失败、fare_unavailable或已有estimated选项并存。missing中的flight、flight_group_quote、原方向及主来源错误不得丢弃。默认返回成人参考价，不是人数足够的可订报价；成人/儿童数在请求中保留，但供应商主接口并未按人数生成可订订单。reported_seats是快照而非预留，不据此自动给全团含税价设已知上界。

同航班不同来源、不同时段或不同舱位的选项不能按flightNumber合并成“一个已核实价格”。双向查询也不是往返联程/往返优惠打包价。补充选项quote_scope.cabin=null不能继承请求ECONOMY冒充已核实经济舱。

## 保存、回读和模型历史兼容

- `DataToolHost` 仍先分配证据 ID、保存完整标准化结果，再生成模型投影。投影不得覆盖 SQLite、`source_snapshots()`、历史行程来源或认证 HTTP `/sessions/{id}/context/{reference}` 的完整结果。只读供应商行为、事务和会话归属保持原样，不新增外部缓存、账本或会话摘要。
- 首次、同调用 ID 幂等重放、`read_evidence(result_reference)` 整份回读共用投影；证据 ID 与原引用保持不变。读取回执别名应回到原结果，避免包装增长，并让回读记录继承原 expiry。外层本机回读时间与内层原查询时间各有含义，不能互相替换。
- 单证据 `read_evidence(e1)` 保留一份完整标准化来源，供定向核对；它没有业务列表副本，不应把数据全部删掉。历史版本来源快照继续按现有读取规则提供。
- 旧检查点、嵌套整份回读及候选/行程/等待内嵌证据需要模型侧兼容精简。识别工具结果的语义和所在容器，不能全局删除每个名为 `data` 的字段。显式单证据回读保留本次请求的资料，宿主来源快照继续完整。
- `expires_at` 来自原 Store 记录，沿用现有 7 天保存期；重放、别名回读和恢复不续期。旧记录无可得到期时间时保留未知，不按当前时间补造。不引入铁路 30 分钟新鲜度或自动强制刷新；保存期限不保证当前库存、价格或路况仍有效。
- `scope`、`queried_at`、`result_reference` 是原有外壳。本方案只新增模型可见 expiry、关联字段及明确列出的批次元信息；无缺失/提示时可省略空 `missing/warnings`，真实缺失、未知和 `null` 不因精简消失。
- 旧数据缺 ID、关联冲突或证据与业务项不一致时保守保留无法可靠映射的条目并提示，不能按位置猜配、重造 ID 或删除未匹配证据。新旧字段兼容仅在模型投影，不回写历史事实。
- 取消和有界超时传播、`ProviderError.status` 及原缺失状态保持。凭证、供应商原始错误、任意预订链接及私有句柄内容不进入新 Schema、日志或评测；不扩大外部观测导出。

## 实际下游与说明同步

- `submit_itinerary` 的transport.flight仍用flight_number/from_airport/to_airport/departure/arrival/price_basis/platform/starting_price和evidence_ids等既有字段；从segment转换实际机场/时刻，不把新工具选项直接当行程提交对象。成人参考价、儿童价和税费未知继续在预算/回复区分，未知必要费用不消失。
- 预算仍填写total_low_fen/per_person_low_fen及quote_scope，不把fares.price_fen或reference_price_fen直接当整团总额。主来源存在多个fare时由Agent按采用条件选择，宿主不因去重自动选最便宜舱位或补票。
- `adapt_agent_itinerary()`当前对result.evidence已有ID跳过同ID宿主来源，**如果模型复制轻量目录，可能阻止完整快照附加**。实施必须核对提交边界，按可信证据ID补全完整本机来源；不能只因为SQLite里仍有完整结果就声称历史行程已完整。行程内已有可信快照的旧版本不反向改写，也不相信模型伪造同ID内容覆盖本机来源。
- 新工具投影不能全局改变source_snapshots。历史transport/报价回读的业务对象保留，来源目录在模型侧精简；显式单证据回读例外。L2仍仅笔记卸载，不新增航班卸载算法。
- query_flights描述补evidence_id、混合来源、目录与原quote_scope，保留现有成人参考/平台起价/税费/双单程说明。read_evidence补整批投影。系统提示已强调成人参考与实际条件，通常无需重复Schema；若实施需要新增“不能用scope覆盖每项quote_scope”的指导，只作最小语义修正，不能改变授权或固定查询流程。

## v0.1夹具边界与实施范围

[runner](../../evals/v01/runner.py) 将 `insights=Fixtures` 注入Harness，固定和真实模式都在适配器方法边界接收 `Fixtures.query_flights()` 的标准化结果，**并非重新调用VariFlight来解释MCP原包**。它仍经过DataToolHost分配ID、入库和模型投影。

当前v01简化结果使用segment.departureAirport/departureTime等别名、顶层reference_price_fen、无生产fares/税费/完整quote_scope，source.reference常直接是航班号。它们应作为旧/简化标准化输入兼容保留，不能机械改为新轻量Schema，也不能在投影里凭空推导税费、成人价或精确舱位。FixedPlanner/评分读取完整入库字段，保持其确定性对照职责；不放宽评分。

实施优先增加正式VariFlight + MCP主来源替身 + 本机FlightPriceCompare替身的专项协议测试，覆盖真实完整形状及两来源。若未来扩展v01的报价保真度，单独在标准化输入层补fares、quote_scope、双来源和失败断言，不提前注入最终模型回执。实际模型可见测试要读取ToolResultBlock，不靠SQLite完整副本证明新协议可用。

建议改动只涉及航班模型投影、DataToolHost首次/重放、整批回读/别名expiry、历史/嵌入证据、必要提交快照补全、工具说明和专项测试。供应商适配器、补查触发/超时/排序、v01案例及评分原则上保持。

## 验证计划与待决策项

未执行下列验证：单/双向、跨日、城市多机场/指定机场、默认和指定时段、不同舱等、多fare、已知/未知价格及税费/座位；主失败补成功、补失败主部分、两向状态不同；计数大于截取数、同航班双来源、起价；幂等/整批与单证据/别名/旧检查点/来源补全与HTTP、原expiry和会话隔离、取消和错误脱敏。正常Harness固定模型消费实际新工具块完成选航班、预算和提交；不自动补齐团队上界。

初版明确保留quote_scope、选项currency/status、平台报价列表和原计数；进一步的方向级公共报价条件提取属于后续优化，必须先证明主/补舱位差异可表达。本次不拟定航班统一新鲜度时限。实际质量、token、输入峰值和真实模型兼容性待实施后按授权验证，不能由三处对象减少推断成本必然减少三倍。
