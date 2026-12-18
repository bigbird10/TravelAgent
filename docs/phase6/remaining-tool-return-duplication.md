# 其余工具返回结果中的重复数据盘点

记录日期：2026-12-14。后续实施：`search_notes` 已完成模型侧去重，本文第 1 节保留改造前盘点；当前行为与验证见[搜索协议](search-notes-protocol.md)。`read_note` 后续也已实施，见[详情协议与夹具评估](read-note-protocol.md)；`read_note_image` 核心也已实施，见[图片协议](read-note-image-protocol.md)；`query_rail` 仍待实施，路线、航班、酒店搜索和报价后续已实施，见[四工具协议](structured-tool-protocols.md)；相应章节保留改造前盘点，present_candidates/ask_user 后续也已实施，见[交互回执](interaction-receipts.md)，对应章节保留改造前盘点；其他工具盘点保持原范围。

原盘点状态：当前代码的静态核对与合成示例，不是改造方案或实测压缩报告。仅新增文档，不修改代码和最新会话状态。

## 阅读范围与示例约定

- 原盘点排除已单独记录方案的 `read_note`、`query_rail`；后续 `read_note` 已实施，`query_rail` 仍待实施。
- 只列存在业务载荷重复、参数回显重复、等待数据重复，或在特定条件下继承这些重复的工具。预算汇总的不同口径单列为“条件性数值重合”，不冒充业务对象多份复制。
- 所有笔记、地点、酒店、航班、价格、ID 和时间都是合成示例，不是实时供应商查询结果。
- JSON 只展示分析所需的返回字段或片段，省略其余字段；片段未出现某个字段不代表实际协议没有该字段。示例中的重复对象均展开，便于比较路径。
- 本文分析应用准备返回给模型的内容。SDK 工具块的 `metadata` 另行标明；它不等于 JSON 正文，不能未经格式化验证就把它算作第二份模型可见正文。
- 同一 Python 对象可以被多个字段引用，但序列化为 JSON 时每个位置都会展开；共享内存对象不能避免模型输入文本重复。
- 不把 `evidence_ids` 与证据对象的 `id` 关联、不同含义的状态、不同单位金额当作天然无用重复。是否保留需要后续单独评估。

## 总览

| 工具 | 重复数据所在路径 | 类型与出现条件 |
| --- | --- | --- |
| `search_notes` | `data.notes[]` / `data.evidence[].data` | 笔记定位字段重复；有搜索结果时 |
| `read_note_image` | `data.image` / `data.evidence[].data` | 图片识别内容重复；成功读图时 |
| `resolve_place` | `data.places[]` / `data.evidence[].data` | 地点信息重复；有地点时 |
| `query_weather` | `data.weather[日期]` / `data.evidence[].data` | 天气载荷重复，来源字段也重复；有当日预报时 |
| `query_route` | `data.routes[]` / `data.evidence[].data` / 部分 `scope` | 路线载荷和查询条件重复；有路线时 |
| `query_flights` | `data.options[]` / 选项内 `evidence.data` / `data.evidence[].data` | 航班报价业务字段三处；有选项时 |
| `search_hotels` | `data.hotels[]` 或 `unpriced_hotels[]` / `data.evidence[].data` | 酒店载荷两处；有保留候选时 |
| `query_hotel_quote` | `data.evidence[]` / `data.lodging_quotes[]` / `data.costs[].evidence` | 最低价证据三处，其余报价两处 |
| `present_candidates` | `data.candidates` / `scope.candidates` / `waiting.payload.candidates` | 候选、理由和来源重复；正常发布成功时 |
| `ask_user` | `data` / `scope` / `waiting.payload` | 问题和选项重复；正常创建等待点时 |
| `update_trip_request` | `data.request` / `scope.patch` | 新条件在合并结果和原参数中重复 |
| `read_evidence` | 外层回执 / 内层原结果，及原结果已有重复 | 取决于引用类型，不是每次都带多份完整证据 |
| `read_itinerary_version` | `data.result` 内，及重复回读之间 | 条件性继承已保存行程的冗余，不主动生成三份来源 |
| `calculate_budget` | `data.total_*` / `data.listed_*` | 特定费用结构下数值重合，口径不同 |
| `submit_itinerary` | `data.budget.total_*` / `data.budget.listed_*` | 同上；当前成功回执已去掉整份行程回显 |
| `remember_preference` / `update_preference` / `forget_preference` | `data` / `waiting.payload`，以及 SDK metadata | 操作、类别重复，等待对象在传输层重复；非整份偏好正文双重回显 |

前 8 项为其余全部数据工具；后续覆盖正常返回中有相关重复的业务工具。失败、空结果、来源等待等分支可能不具有表中的成功载荷。

## 数据工具通用外壳

数据工具经 `DataToolHost.invoke()` 封装，通常返回如下字段：

```json
{
  "status": "verified",
  "data": {},
  "evidence_ids": ["e1"],
  "missing": [],
  "queried_at": "2026-12-14T02:00:00+00:00",
  "scope": {},
  "result_reference": "r1"
}
```

证据一般是 `{id, source, reference, queried_at, status, data}`。顶层和证据的查询时间常接近，但不是由同一字段直接复制而来，不保证严格相等。顶层状态是整个结果状态，证据状态是单条证据状态，可能不同。下面重点展示 `data` 等有效载荷。

实现依据：[工具封装](../../travelagent/tools.py)、[供应商来源对象](../../travelagent/providers/adapters.py)。


## 1. search_notes：笔记卡片与来源重复（改造前）

搜索得到一篇笔记时，返回片段如下：

```json
{
  "status": "historical",
  "data": {
    "notes": [
      {
        "note_id": "n1",
        "reference": "note_handle_abc",
        "title": "上海一日游",
        "published_at": null,
        "sort_ranks": {
          "综合": 1,
          "最多点赞": 2
        }
      }
    ],
    "evidence": [
      {
        "id": "e1",
        "source": "xiaohongshu",
        "reference": "n1",
        "status": "historical",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "note_id": "n1",
          "reference": "note_handle_abc",
          "title": "上海一日游",
          "published_at": null
        }
      }
    ]
  },
  "evidence_ids": [
    "e1"
  ]
}
```

`note_id`、`reference`、`title`、`published_at` 同时存在于 `data.notes[0]` 和 `data.evidence[0].data`。`sort_ranks` 仅在卡片中，不属于重复证据内容。

这里没有笔记正文或评论，重复量主要取决于笔记数和标题长度。卡片中的 `reference` 是服务端读取句柄；证据外层 `reference` 是笔记 ID，含义不同，不能因为字段同名就视为可互换。

实现依据：[NoteSearch.search_notes](../../travelagent/providers/insights.py)。


## 2. read_note_image：图片识别正文两份（改造前）

以下保留改造前盘点；2026-12-15 起模型侧描述仅保留一份，完整本机来源仍保存。当前结构与验证见[图片协议实施](read-note-image-protocol.md)。

已读笔记的第 2 张图识别成功后：

```json
{
  "status": "historical",
  "data": {
    "image": {
      "note_id": "n1",
      "title": "上海一日游",
      "image_number": 2,
      "description": "图中标注：豫园之后前往外滩，步行路线见箭头。",
      "content_basis": "image_model_extraction"
    },
    "evidence": [
      {
        "id": "e2",
        "source": "xiaohongshu",
        "reference": "n1:image:2",
        "status": "historical",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "note_id": "n1",
          "title": "上海一日游",
          "image_number": 2,
          "description": "图中标注：豫园之后前往外滩，步行路线见箭头。",
          "content_basis": "image_model_extraction"
        }
      }
    ]
  },
  "evidence_ids": [
    "e2"
  ]
}
```

`data.image` 和 `data.evidence[0].data` 包含相同识别结果，尤其 `description` 可能很长。

改造前 `compact_note_evidence()` 只识别同时包含 `text`、`comments` 的小红书笔记详情；图片证据采用 `description`，不满足该条件。当时图片识别正文尚未由笔记过滤删除；后续已由独立 `image_context.py` 实施模型去重。图片 URL 和访问凭证不会因此返回模型。

实现依据：[NoteSearch.read_note_image](../../travelagent/providers/insights.py) · [笔记精简判断](../../travelagent/note_context.py)。


## 3. resolve_place：地点业务字段两份

只匹配到一个地点并成功取得坐标时：

```json
{
  "status": "verified",
  "data": {
    "places": [
      {
        "id": "poi_1",
        "name": "合成园林",
        "address": "合成路1号",
        "location": "121.49,31.22",
        "adname": "合成区"
      }
    ],
    "evidence": [
      {
        "id": "e3",
        "source": "amap",
        "reference": "poi_1",
        "status": "verified",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "id": "poi_1",
          "name": "合成园林",
          "address": "合成路1号",
          "location": "121.49,31.22",
          "adname": "合成区",
          "candidate_id": "candidate_1"
        }
      }
    ]
  }
}
```

名称、地址、坐标、行政区和供应商地点 ID 在 `places[0]` 与 `evidence[0].data` 中重复；证据数据另外包含关联的 `candidate_id`。

`places[0].id="poi_1"` 是高德地点 ID，`evidence[0].id="e3"` 是应用证据 ID，两者不是重复标识。多个歧义地点会各自形成一组业务对象和证据。

实现依据：[InsightSources.resolve_place](../../travelagent/providers/insights.py)。


## 4. query_weather：天气数据与来源元信息重复

某旅行日期有预报时：

```json
{
  "status": "verified",
  "data": {
    "weather": {
      "2026-12-20": {
        "date": "2026-12-20",
        "dayweather": "晴",
        "nightweather": "多云",
        "daytemp": "12",
        "nighttemp": "5",
        "status": "verified",
        "source": "amap",
        "reference": "weather:上海:2026-12-20",
        "queried_at": "2026-12-14T02:00:00+00:00"
      }
    },
    "evidence": [
      {
        "id": "e4",
        "source": "amap",
        "reference": "weather:上海:2026-12-20",
        "status": "verified",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "date": "2026-12-20",
          "dayweather": "晴",
          "nightweather": "多云",
          "daytemp": "12",
          "nighttemp": "5"
        }
      }
    ]
  }
}
```

日期、天气和温度在逐日天气与证据数据中重复；`source`、`reference`、`status`、`queried_at` 还同时出现在逐日天气和证据外层。

缺少预报的日期只返回 `pending_update` 和对应 missing，不会凭空创建该日天气证据。多日结果可整体为 `partial`，同时已有预报的证据仍为 `verified`；不能无条件把逐条状态提升成唯一批次状态。

实现依据：[InsightSources.query_weather](../../travelagent/providers/insights.py)。


## 5. query_route：路线两份，并回显输入条件（改造前）

查询两点之间的步行接驳，返回片段如下：

```json
{
  "status": "verified",
  "data": {
    "routes": [
      {
        "duration_minutes": 18,
        "distance_meters": 1200,
        "mode": "walking",
        "origin": "121.49,31.22",
        "destination": "121.50,31.23",
        "origin_id": "poi_1",
        "destination_id": "poi_2",
        "requested_at": "2026-12-20T12:00:00+08:00",
        "time_basis": "query_snapshot"
      }
    ],
    "evidence": [
      {
        "id": "e5",
        "source": "amap",
        "reference": "route:121.49,31.22:121.50,31.23:walking:0",
        "status": "verified",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "duration_minutes": 18,
          "distance_meters": 1200,
          "mode": "walking",
          "origin": "121.49,31.22",
          "destination": "121.50,31.23",
          "origin_id": "poi_1",
          "destination_id": "poi_2",
          "requested_at": "2026-12-20T12:00:00+08:00",
          "time_basis": "query_snapshot"
        }
      }
    ]
  },
  "scope": {
    "city": "上海",
    "origin": "121.49,31.22",
    "destination": "121.50,31.23",
    "mode": "walking",
    "at": "2026-12-20T12:00:00+08:00",
    "origin_id": "poi_1",
    "destination_id": "poi_2"
  }
}
```

`routes[0]` 整体出现在 `evidence[0].data`；坐标、模式、地点关联 ID 又与 `scope` 重合，计划出发时间分别叫 `requested_at` 和 `at`。

`duration_minutes` 是查询快照，不是供应商按未来 `at` 预测的路况，`time_basis` 用于保留这个区别。输入条件重复与业务载荷重复是两类问题。

实现依据：[InsightSources.query_route](../../travelagent/providers/insights.py)。


## 6. query_flights：航班报价业务内容三份（改造前）

查询一位成人单程，主报价正常返回一条时：

```json
{
  "status": "verified",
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
          "id": "e6",
          "source": "variflight",
          "reference": "flight:2026-12-20:outbound:CA0001:0",
          "status": "verified",
          "queried_at": "2026-12-14T02:00:00+00:00",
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
        "id": "e6",
        "source": "variflight",
        "reference": "flight:2026-12-20:outbound:CA0001:0",
        "status": "verified",
        "queried_at": "2026-12-14T02:00:00+00:00",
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
  }
}
```

同一航班的 `segment`、`fares`、税费、`quote_scope`、状态等在三处展开：

1. `data.options[0]` 的业务字段；
2. `data.options[0].evidence.data`；
3. `data.evidence[0].data`。

完整证据又同时在选项内与证据目录中出现。`direction` 还在业务选项和其 `quote_scope` 内重复。

当前每个方向最多输出 10 个选项。`option_count` 按截取前的候选数累计，不保证等于最终 `options` 长度；数量字段不能仅因例子中相等就删除。航班还可能混合飞常准及补充平台来源，已核实舱位价与平台参考起步价的状态和价格口径不同，不能像单供应商铁路一样无条件合并来源、状态或报价性质。多人查询可能额外报告全团报价缺失。

实现依据：[FlightSource.search / _options](../../travelagent/providers/variflight.py)。


## 7. search_hotels：酒店列表和证据各一份（改造前）

按城市搜索并保留一个有列表参考价的酒店时：

```json
{
  "status": "available",
  "data": {
    "hotels": [
      {
        "hotelId": 1001,
        "name": "合成酒店",
        "address": "合成路2号",
        "city": "上海",
        "latitude": 31.22,
        "longitude": 121.49,
        "brand": "合成品牌",
        "tags": [
          "双床房"
        ],
        "matched_chain_tags": [
          "合成品牌"
        ],
        "reference_nightly_price_fen": 35000
      }
    ],
    "unpriced_hotels": [],
    "excluded_over_budget": 0,
    "evidence": [
      {
        "id": "e7",
        "source": "rollinggo",
        "reference": "1001",
        "status": "estimated",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "hotelId": 1001,
          "name": "合成酒店",
          "address": "合成路2号",
          "city": "上海",
          "latitude": 31.22,
          "longitude": 121.49,
          "brand": "合成品牌",
          "tags": [
            "双床房"
          ],
          "matched_chain_tags": [
            "合成品牌"
          ],
          "reference_nightly_price_fen": 35000
        }
      }
    ]
  }
}
```

酒店 ID、名称、地址、城市、坐标、品牌、标签和列表参考价分别出现在 `hotels[0]`、`evidence[0].data`。

指定每晚预算上限且某酒店价格未知时，该酒店进入 `unpriced_hotels`，同时其证据仍进入来源目录；不是同时出现在 hotels 和 unpriced_hotels。列表参考价属于 `estimated`，不等于指定房型、日期的最终可订价格。

实现依据：[InsightSources.search_hotels](../../travelagent/providers/insights.py)。


## 8. query_hotel_quote：最低报价证据三份（改造前）

一间双床房、两位成人、两晚，均夜价 350 元时：

```json
{
  "status": "verified",
  "data": {
    "evidence": [
      {
        "id": "e8",
        "source": "rollinggo",
        "reference": "1001:rate:1",
        "status": "estimated",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "hotel_id": 1001,
          "hotel_name": "合成酒店",
          "candidate_id": "hotel_candidate_1",
          "check_in": "2026-12-20",
          "check_out": "2026-12-22",
          "nights": 2,
          "adults": 2,
          "rooms": 1,
          "currency": "CNY",
          "room_type": "双床房",
          "average_nightly_price": "350",
          "estimated_total_fen": 70000,
          "cancellation": "以供应商展示条件为准"
        }
      }
    ],
    "lodging_quotes": [
      {
        "id": "e8",
        "source": "rollinggo",
        "reference": "1001:rate:1",
        "status": "estimated",
        "queried_at": "2026-12-14T02:00:00+00:00",
        "data": {
          "hotel_id": 1001,
          "hotel_name": "合成酒店",
          "candidate_id": "hotel_candidate_1",
          "check_in": "2026-12-20",
          "check_out": "2026-12-22",
          "nights": 2,
          "adults": 2,
          "rooms": 1,
          "currency": "CNY",
          "room_type": "双床房",
          "average_nightly_price": "350",
          "estimated_total_fen": 70000,
          "cancellation": "以供应商展示条件为准"
        }
      }
    ],
    "costs": [
      {
        "category": "lodging",
        "unit": "order",
        "status": "estimated",
        "low_fen": 70000,
        "high_fen": 70000,
        "evidence": {
          "id": "e8",
          "source": "rollinggo",
          "reference": "1001:rate:1",
          "status": "estimated",
          "queried_at": "2026-12-14T02:00:00+00:00",
          "data": {
            "hotel_id": 1001,
            "hotel_name": "合成酒店",
            "candidate_id": "hotel_candidate_1",
            "check_in": "2026-12-20",
            "check_out": "2026-12-22",
            "nights": 2,
            "adults": 2,
            "rooms": 1,
            "currency": "CNY",
            "room_type": "双床房",
            "average_nightly_price": "350",
            "estimated_total_fen": 70000,
            "cancellation": "以供应商展示条件为准"
          }
        }
      }
    ]
  }
}
```

同一完整最低价证据分别出现在 `data.evidence[0]`、`data.lodging_quotes[0]`、`data.costs[0].evidence`。如果有多种房型报价，所有报价在前两个列表各出现一份，只有选中的最低价证据额外进入 costs。

金额也在 `estimated_total_fen`、`costs.low_fen`、`costs.high_fen` 出现，但上下界相等本身是确切区间的表达，不能混同三份对象复制。`average_nightly_price` 是人民币元的十进制字符串，`estimated_total_fen` 是整段住宿的人民币分，两者不是相同单位。

顶层 `verified` 表示成功取得并匹配了供应商结果；证据和费用仍是 `estimated`，因为总价由均夜价乘房晚估算，不能把它们强行统一成一个状态。

实现依据：[RollingGo.quote_hotel](../../travelagent/providers/rollinggo.py)。


## 9. present_candidates：候选三处回显（改造前）

模型已在参数中提供 c1，正常发布候选成功后的 JSON 返回片段：

```json
{
  "status": "waiting_user",
  "data": {
    "candidates": [
      {
        "id": "c1",
        "name": "合成园林",
        "category": "attraction",
        "reason": "适合上午安排",
        "evidence": [
          {
            "id": "e1",
            "source": "xiaohongshu",
            "reference": "n1",
            "status": "historical",
            "data": {
              "note_id": "n1",
              "title": "上海一日游"
            }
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
        "name": "合成园林",
        "category": "attraction",
        "reason": "适合上午安排",
        "evidence": [
          {
            "id": "e1",
            "source": "xiaohongshu",
            "reference": "n1",
            "status": "historical",
            "data": {
              "note_id": "n1",
              "title": "上海一日游"
            }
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
          "name": "合成园林",
          "category": "attraction",
          "reason": "适合上午安排",
          "evidence": [
            {
              "id": "e1",
              "source": "xiaohongshu",
              "reference": "n1",
              "status": "historical",
              "data": {
                "note_id": "n1",
                "title": "上海一日游"
              }
            }
          ]
        }
      ],
      "candidate_version": 1
    }
  }
}
```

候选名称、理由、证据在 `data.candidates`、`scope.candidates`、`waiting.payload.candidates` 三处展开；`candidate_version` 在 data 与 waiting.payload 中重复。

如果调用时省略候选 ID，`scope` 保留原参数、不含生成后的 ID，而 data/waiting 含宿主生成的 ID。因此三处是大量内容重复，不一定逐字相同。若没有有效来源而进入来源选择等待分支，返回形状也不同。

`build_toolkit()` 还把同一 waiting 放入 SDK 工具块的 `metadata.waiting`，供运行时检测等待点。它是传输/运行时的额外副本，是否进入最终模型文本需要另外核对 SDK 格式化；不能直接宣称 JSON 有四份。即使现有过滤删掉了内嵌笔记正文，候选和来源定位信息的这几份重复仍存在。

实现依据：[ApplicationToolHost._invoke / build_toolkit](../../travelagent/tools.py)。


## 10. ask_user：问题和选项三处回显（改造前）

正常创建澄清等待点时：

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
  }
}
```

问题和选项同时在 `data`、`scope`、`waiting.payload` 中出现。调用参数可省略 `type` 或 options，宿主默认值不一定回填 scope，因此对象未必完全相等。

同 present_candidates，SDK metadata 还携带 waiting，用于控制等待流程。该工具不提供外部 evidence，这里重复的是交互内容。如果问题包含较长门店地址列表，重复体积也会增加。

实现依据：[ApplicationToolHost._invoke / build_toolkit](../../travelagent/tools.py)。


## 11. update_trip_request：补丁与合并结果重复

已有旅行日期、城市等条件，本轮将人数改为 3 人：

```json
{
  "status": "updated",
  "data": {
    "request": {
      "origin": "杭州",
      "destination": "上海",
      "start_date": "2026-12-20",
      "end_date": "2026-12-20",
      "travelers": 3,
      "preferences": [
        "慢节奏"
      ]
    },
    "issues": []
  },
  "scope": {
    "patch": {
      "travelers": 3,
      "preferences": [
        "慢节奏"
      ]
    }
  }
}
```

本轮 patch 中的人数和偏好在 `scope.patch` 与 `data.request` 再次出现。request 是最终合并状态，还包含未修改条件，不是整份 patch 的机械复印。

预算、城市歧义和车站等字段可能在合并时换算或清理，不能假设 patch 与保存值永远相同。这里记录的是返回内的参数回显重复；application_context 下一次附加最新 request 还可能形成跨消息重复，但最新状态管理不在本次文档范围内。

实现依据：[ApplicationToolHost._invoke](../../travelagent/tools.py) · [merge_request](../../travelagent/intake.py)。


## 12. read_evidence：继承原工具冗余并增加回读包装

传入地点工具结果引用 r_place，回读的是整份本机工具结果：

```json
{
  "status": "available",
  "data": {
    "status": "available",
    "result": {
      "status": "verified",
      "data": {
        "places": [
          {
            "id": "poi_1",
            "name": "合成园林",
            "address": "合成路1号",
            "location": "121.49,31.22",
            "adname": "合成区"
          }
        ],
        "evidence": [
          {
            "id": "e3",
            "source": "amap",
            "reference": "poi_1",
            "status": "verified",
            "queried_at": "2026-12-14T02:00:00+00:00",
            "data": {
              "id": "poi_1",
              "name": "合成园林",
              "address": "合成路1号",
              "location": "121.49,31.22",
              "adname": "合成区",
              "candidate_id": "candidate_1"
            }
          }
        ]
      },
      "evidence_ids": [
        "e3"
      ],
      "missing": [],
      "queried_at": "2026-12-14T02:00:00+00:00",
      "scope": {
        "city": "上海",
        "name": "合成园林"
      }
    },
    "reference": "r_place"
  },
  "evidence_ids": [],
  "missing": [],
  "scope": {
    "reference": "r_place"
  },
  "queried_at": "2026-12-14T02:05:00+00:00"
}
```

这里有两类重复：

- 原结果内部的 `places` 与 `evidence[].data` 会原样进入 `data.result`。整份铁路、航班或酒店结果回读也会继承它们当前已有的冗余；已记录的铁路方案尚未实施。
- 回读引用同时出现在 `scope.reference`、`data.reference`，回读状态在顶层和 `data.status` 重复。

外层 `queried_at` 是本次回读时间，内层原结果的 `queried_at` 是原查询时间，不能直接去掉一个并混用。

传入单条证据 ID e3 时返回 `data.evidence`，不会额外生成一份 places；笔记工具结果回读则经分页投影，不会把整篇原始笔记全部展开。笔记的嵌套 `result_reference` 可能与外层 data.reference 相同，用途是继续原结果分页。具体重复取决于回读对象，不能认为每次 read_evidence 都产生三份证据。

此类跨消息回读还可能让相同资料同时存在于旧工具消息和新回读消息，但是否确有重复，需要看旧消息是否已卸载及过期。

实现依据：[ApplicationToolHost.read_evidence / _invoke](../../travelagent/tools.py)。


## 13. read_itinerary_version：条件性继承行程来源冗余

假设已保存的 V1 同时把某酒店报价放入 lodging_quotes 和顶层来源目录，完整回读的片段如下：

```json
{
  "status": "snapshot",
  "data": {
    "status": "snapshot",
    "number": 1,
    "parent": null,
    "result": {
      "name": "上海合成行程",
      "days": [
        {
          "date": "2026-12-20",
          "activities": [
            {
              "name": "合成园林",
              "evidence_ids": [
                "e3"
              ]
            }
          ]
        }
      ],
      "lodging_quotes": [
        {
          "id": "e8",
          "source": "rollinggo",
          "reference": "1001:rate:1",
          "status": "estimated",
          "queried_at": "2026-12-14T02:00:00+00:00",
          "data": {
            "hotel_id": 1001,
            "hotel_name": "合成酒店",
            "candidate_id": "hotel_candidate_1",
            "check_in": "2026-12-20",
            "check_out": "2026-12-22",
            "nights": 2,
            "adults": 2,
            "rooms": 1,
            "currency": "CNY",
            "room_type": "双床房",
            "average_nightly_price": "350",
            "estimated_total_fen": 70000,
            "cancellation": "以供应商展示条件为准"
          }
        }
      ],
      "evidence": [
        {
          "id": "e8",
          "source": "rollinggo",
          "reference": "1001:rate:1",
          "status": "estimated",
          "queried_at": "2026-12-14T02:00:00+00:00",
          "data": {
            "hotel_id": 1001,
            "hotel_name": "合成酒店",
            "candidate_id": "hotel_candidate_1",
            "check_in": "2026-12-20",
            "check_out": "2026-12-22",
            "nights": 2,
            "adults": 2,
            "rooms": 1,
            "currency": "CNY",
            "room_type": "双床房",
            "average_nightly_price": "350",
            "estimated_total_fen": 70000,
            "cancellation": "以供应商展示条件为准"
          }
        }
      ],
      "alternatives": []
    }
  },
  "scope": {
    "version": 1
  }
}
```

这份酒店证据同时存在于 `data.result.lodging_quotes[0]`、`data.result.evidence[0]`。如果保存的 alternatives 也带各自来源目录，同一来源还可能分别出现在主方案和备选中。

这是行程数据原本保存了这些字段时的继承，不是 read_itinerary_version 主动把每条证据复制两次。该工具没有无条件从返回正文中删除行程来源，现有模型侧过滤主要精简符合条件的小红书正文和评论。

`section="days"` 只返回活动，未必携带完整来源对象；不传 version 仅返回版本索引，也不会返回这份酒店快照。正常回执顶层 `status` 与 `data.status` 为同一个读取状态。连续读取同一版也可能跨消息重复，但取决于调用行为，不能当成每次返回的固定多份正文。

活动中的 `evidence_ids` 与顶层来源目录是引用关系，本身不等于重复业务载荷。

实现依据：[ApplicationToolHost._invoke](../../travelagent/tools.py) · [adapt_agent_itinerary](../../travelagent/suggestion.py)。


## 14. calculate_budget：汇总数值条件性重合，不是多份费用明细

假设两人、目标预算 1,000 元，只有住宿 400 元和餐饮 200 元两笔估算必要费用，且上下界均确定。返回 data 的相关片段：

```json
{
  "status": "calculated",
  "data": {
    "total_low_fen": 60000,
    "total_high_fen": 60000,
    "per_person_low_fen": 30000,
    "per_person_high_fen": 30000,
    "listed_total_fen": 60000,
    "listed_total_high_fen": 60000,
    "listed_per_person_fen": 30000,
    "listed_per_person_high_fen": 30000,
    "status": "estimated_within",
    "budget_fen": 100000,
    "budget_kind": "target",
    "minimum_excess_fen": 0,
    "unknown_required_items": []
  },
  "scope": {}
}
```

完整必要费用合计和已列必要费用合计在此场景相同，因此 total 与 listed 两组金额重合；确价区间的上下界也相同。

这些字段语义不同：添加一笔金额完全未知的必要接驳费后，完整总额上界会是 null，而已知明细的已列上界仍可为 60000。不能凭当前值相等就去重。返回的 data 已排除 items，不存在“每笔费用明细被回显两份”。本项单列供协议评估，不列为确定可删除冗余。

实现依据：[calculate_budget](../../travelagent/suggestion.py) · [工具返回排除 items](../../travelagent/tools.py)。


## 15. submit_itinerary：相同汇总结构，没有当前整份行程回显

保存上述预算对应的 V2、父版本为 V1 时，回执相关片段：

```json
{
  "status": "submitted",
  "data": {
    "number": 2,
    "parent": 1,
    "budget": {
      "total_low_fen": 60000,
      "total_high_fen": 60000,
      "per_person_low_fen": 30000,
      "per_person_high_fen": 30000,
      "listed_total_fen": 60000,
      "listed_total_high_fen": 60000,
      "listed_per_person_fen": 30000,
      "listed_per_person_high_fen": 30000,
      "status": "estimated_within",
      "budget_fen": 100000,
      "budget_kind": "target",
      "minimum_excess_fen": 0,
      "unknown_required_items": []
    }
  },
  "scope": {
    "parent": 1
  }
}
```

预算中的条件性数值重合与 calculate_budget 相同；显式传入 parent 时 `data.parent` 和 `scope.parent` 重复。

当前成功回执已去掉 `scope.result`，不会再返回完整行程正文；预算回执也排除了 items 和 assumptions。旧成功回执原本可能保留整份 scope.result，但当前历史投影和重放已用 compact_submit_receipt 去掉，不能把它当成当前仍存在的整份行程冗余。

如果只把“重复数据”限定为大对象复制，本项不应算成候选或航班那一类问题；这里保留它是为了说明剩余汇总和父版本回显的实际边界。

实现依据：[submit_itinerary 分支](../../travelagent/tools.py) · [compact_submit_receipt](../../travelagent/agent_context.py)。


## 16. 三个偏好工具：小字段重复与等待 metadata

这三个工具仅在多用户相关能力可用时注册。下面都是成功创建人工确认等待点的返回片段，并非偏好已生效。外层 `scope` 是空对象，没有再次回显全部原参数。


### remember_preference

```json
{
  "status": "waiting_user",
  "data": {
    "operation": "remember",
    "category": "lodging"
  },
  "scope": {},
  "waiting": {
    "waiting_id": "w_remember",
    "type": "preference_change",
    "payload": {
      "operation": "remember",
      "category": "lodging",
      "expected_revision": 0,
      "old_value": null,
      "new_value": "优先选择双床房"
    }
  }
}
```


### update_preference

```json
{
  "status": "waiting_user",
  "data": {
    "operation": "update",
    "category": "lodging"
  },
  "scope": {},
  "waiting": {
    "waiting_id": "w_update",
    "type": "preference_change",
    "payload": {
      "operation": "update",
      "category": "lodging",
      "expected_revision": 1,
      "old_value": "优先选择双床房",
      "new_value": "优先选择安静的双床房"
    }
  }
}
```


### forget_preference

```json
{
  "status": "waiting_user",
  "data": {
    "operation": "forget",
    "category": "lodging"
  },
  "scope": {},
  "waiting": {
    "waiting_id": "w_forget",
    "type": "preference_change",
    "payload": {
      "operation": "forget",
      "category": "lodging",
      "expected_revision": 1,
      "old_value": "优先选择双床房",
      "new_value": null
    }
  }
}
```


`operation`、`category` 在 `data` 与 `waiting.payload` 中重复。`old_value`、`new_value` 在 JSON 内只出现于等待提议，没有像候选一样把完整偏好正文回显三份。

同其他等待工具，`build_toolkit` 将 waiting 另附到 SDK `metadata.waiting`，是运行时等待控制的副本；本文不假设 SDK 一定把 metadata 再转成一份模型正文。不改变权限和人工确认流程。

实现依据：[PREFERENCE_TOOL_SPECS / _propose_preference / build_toolkit](../../travelagent/tools.py)。

## 后续评估时需要保持的区别

1. **外部事实与证据快照重复**：前 8 个数据工具的主要问题，应该分别评估模型投影与本机完整保存，不能以减少 prompt 为由删除本机来源。
2. **返回正文与等待结构重复**：present_candidates、ask_user 的数据量受候选说明、来源和选项长度影响；等待结构也被 Harness/Runtime 消费，后续改协议需覆盖调用方。
3. **回读继承重复**：read_evidence、read_itinerary_version 依赖原数据和读取范围；不能只改初次查询而让回读再次展开。
4. **参数回显**：scope 与最终业务数据可能有重复，但合并、规范化、换算后不保证相等。
5. **同值但不同语义**：预算合计/已列合计、上下界、工具状态/证据状态，不应按字符串相等直接删除。
6. **引用关系**：evidence_ids、来源目录和业务条目的引用有各自作用；是否精简需要显式制定继承及回读规则。

本文件未提出必须删除哪些字段，不修改业务协议，不涉及最新会话状态重构。未运行真实模型、真实供应商或浏览器，也没有实测 token 节省比例；本次文档核对依据为当前代码。
