# query_hotel_quote 返回协议调整方案

日期：2026-12-15。状态：**2026-12-15 已实施核心投影与必要兼容**，见[实施与实际定向验证](structured-tool-protocols.md)。以下保留原设计依据及原验证计划，不代表全部计划均已执行。原方案阶段仅设计，不修改代码、测试、夹具或评分，不运行测试/评测/真实调用，不访问业务库。参考[正文投影](read-note-protocol.md)、[搜索投影](search-notes-protocol.md)、[读图方案](read-note-image-protocol-plan.md)和[铁路方案](query-rail-protocol-plan.md)。不新增摘要、阅读/报价账本、候选池、会话状态或强制查价流程。

## 当前事实与目标

[InsightSources.query_hotel_quote](../../travelagent/providers/insights.py) 明确只接受1～2成人；[RollingGo.quote_hotel](../../travelagent/providers/rollinggo.py) 校验住期、仅一间房，查询getHotelDetail并核对返回hotelId/入住/离店。noMatchingRates返回no_inventory。只保留容量足够、currency=CNY、isOnRequest明确false、均价为有效正数的房型；按均价升序形成报价，选择第一项生成一笔costs。

每个报价是完整证据对象，重复出现在evidence与lodging_quotes，最低价项还进入costs.evidence。**lodging_quotes是可选房型报价，costs是基于最低报价生成的预算费用条目，两者不应合并删除**。顶层verified表示匹配到有效供应商结果；证据和costs仍estimated，整住期金额由均夜价乘房晚估算，不能升级成已核实订单总价。

当前筛选没有因工具描述“标间”就保证所有返回项都是双床房；roomName可能是大床房。模型需按返回房型和用户要求选用，不能因去重默认最低价已满足双床条件。方案不改房型筛选、排序、默认最低项或供应商策略。

## 合成前后例子

同一酒店、2成人、1间、2晚，一条合成双床房报价；前后列出相同原scope/queried_at/result_reference。

改动前：
```json
{
  "status": "verified",
  "result_reference": "r1",
  "queried_at": "2026-12-15T02:00:00+00:00",
  "scope": {
    "hotel_id": 1001,
    "hotel_name": "合成酒店",
    "candidate_id": "hotel_candidate_1",
    "check_in": "2026-12-20",
    "check_out": "2026-12-22",
    "adults": 2,
    "rooms": 1
  },
  "data": {
    "evidence": [
      {
        "id": "e1",
        "source": "rollinggo",
        "reference": "1001:rate:1",
        "status": "estimated",
        "queried_at": "2026-12-15T02:00:00+00:00",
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
        "id": "e1",
        "source": "rollinggo",
        "reference": "1001:rate:1",
        "status": "estimated",
        "queried_at": "2026-12-15T02:00:00+00:00",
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
          "id": "e1",
          "source": "rollinggo",
          "reference": "1001:rate:1",
          "status": "estimated",
          "queried_at": "2026-12-15T02:00:00+00:00",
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
    "hotel_id": 1001,
    "hotel_name": "合成酒店",
    "candidate_id": "hotel_candidate_1",
    "check_in": "2026-12-20",
    "check_out": "2026-12-22",
    "adults": 2,
    "rooms": 1
  },
  "evidence_ids": [
    "e1"
  ],
  "source": "rollinggo",
  "expires_at": 1797904800,
  "meta": {
    "currency": "CNY"
  },
  "data": {
    "lodging_quotes": [
      {
        "hotel_id": 1001,
        "hotel_name": "合成酒店",
        "candidate_id": "hotel_candidate_1",
        "check_in": "2026-12-20",
        "check_out": "2026-12-22",
        "nights": 2,
        "adults": 2,
        "rooms": 1,
        "room_type": "双床房",
        "average_nightly_price": "350",
        "estimated_total_fen": 70000,
        "cancellation": "以供应商展示条件为准",
        "evidence_id": "e1"
      }
    ],
    "evidence": [
      {
        "id": "e1",
        "reference": "1001:rate:1",
        "status": "estimated"
      }
    ],
    "costs": [
      {
        "category": "lodging",
        "unit": "order",
        "status": "estimated",
        "low_fen": 70000,
        "high_fen": 70000,
        "evidence_ids": [
          "e1"
        ]
      }
    ]
  }
}
```

## 字段与金额含义

| 字段 | 建议 |
| --- | --- |
| lodging_quotes[] | 从证据对象展平为业务报价，内容只保留一份；evidence_id映射原完整来源，不生成新的rate ID |
| hotel_id/hotel_name/candidate_id | 保留每项实际归属与原hotelId类型。candidate_id可能null，不能冒充已选候选；hotel_name来自宿主输入，不升级为供应商核验门店名 |
| check_in/check_out/nights/adults/rooms | 初版保留每项实际报价适用条件；scope是原请求，默认rooms可能省略，不能未经说明只靠请求推断全部历史报价条件 |
| meta.currency | 对当前确认全部CNY报价提升公共币种，报价不再各重复一次；旧/特殊来源缺币种时不盲目补，显式不同则留逐项覆盖或保守原值 |
| average_nightly_price | 保留现有十进制字符串，单位人民币元/房/晚；不得按字段中“price”直接当分或人均，也不在去重时改舍入 |
| estimated_total_fen | 保留整段住宿的一间房人民币整数分估算，生产口径amount×nights×rooms×100；不是全团总住宿或已锁定库存价 |
| room_type/cancellation | 保留返回房型和取消条件，null继续未知；两个房型均价相同也不能合并，因为入住与取消条件可能不同 |
| 目录id/reference/status | 保留证据ID、原hotel_id:rate:index和estimated性质；source继承批次rollinggo，去掉data/逐项时间。rate序号只在本次结果内标识排序，不是供应商永久房价计划ID |
| costs | 保留category/unit/status/low_fen/high_fen，只有内嵌完整evidence改为evidence_ids数组；仍对应当前原逻辑的最低价条目 |

costs.low_fen/high_fen与最低报价estimated_total_fen相等，是预算上下界和报价业务值的不同角色；不能为消除同值而删掉上下界或整份costs。unit=order沿用当前工具费用口径，表示本次单房住期费用，不改为person或night。预算提交仍用total_low_fen/total_high_fen等既有字段，不把工具costs.low_fen直接冒充提交Schema，也不能把平均每晚“350”当350分。

多房需求保留在用户请求，query_hotel_quote的单间限制不因此放宽；只在房数及入住分配明确且用户授权时由Agent按单间适用条件估算团队费用，明确多间库存/儿童/其他费用待核实。本方案不新增自动乘团体人数、自动房间分配或儿童价。

选择的实际房型若不是当前costs的最低价项，Agent应采用所选报价evidence_id及其估算金额重新形成预算条目，不能继续沿用最低价costs并声称匹配。宿主不因投影替用户选择高价双床房或修改候选。

## 状态与失败保持

unsupported_dates、unsupported_occupancy、unavailable、quote_mismatch、no_inventory、unknown等原状态及宿主missing保留。getHotelDetail返回成功但均价/容量/币种/按需申请条件均不合格时，unknown不能改成“无房”；no_inventory也不能改成零费用。

成功数据中证据estimated和顶层verified各自保留，不机械统一。当前生产没有部分房型失败的结构化coverage；未来若输入含部分报价/缺失信息，投影保留实际数据与missing，不自行推断全量库存覆盖。

## 保存、回读和模型历史兼容

- `DataToolHost` 仍先分配证据 ID、保存完整标准化结果，再生成模型投影。投影不得覆盖 SQLite、`source_snapshots()`、历史行程来源或认证 HTTP `/sessions/{id}/context/{reference}` 的完整结果。只读供应商行为、事务和会话归属保持原样，不新增外部缓存、账本或会话摘要。
- 首次、同调用 ID 幂等重放、`read_evidence(result_reference)` 整份回读共用投影；证据 ID 与原引用保持不变。读取回执别名应回到原结果，避免包装增长，并让回读记录继承原 expiry。外层本机回读时间与内层原查询时间各有含义，不能互相替换。
- 单证据 `read_evidence(e1)` 保留一份完整标准化来源，供定向核对；它没有业务列表副本，不应把数据全部删掉。历史版本来源快照继续按现有读取规则提供。
- 旧检查点、嵌套整份回读及候选/行程/等待内嵌证据需要模型侧兼容精简。识别工具结果的语义和所在容器，不能全局删除每个名为 `data` 的字段。显式单证据回读保留本次请求的资料，宿主来源快照继续完整。
- `expires_at` 来自原 Store 记录，沿用现有 7 天保存期；重放、别名回读和恢复不续期。旧记录无可得到期时间时保留未知，不按当前时间补造。不引入铁路 30 分钟新鲜度或自动强制刷新；保存期限不保证当前库存、价格或路况仍有效。
- `scope`、`queried_at`、`result_reference` 是原有外壳。本方案只新增模型可见 expiry、关联字段及明确列出的批次元信息；无缺失/提示时可省略空 `missing/warnings`，真实缺失、未知和 `null` 不因精简消失。
- 旧数据缺 ID、关联冲突或证据与业务项不一致时保守保留无法可靠映射的条目并提示，不能按位置猜配、重造 ID 或删除未匹配证据。新旧字段兼容仅在模型投影，不回写历史事实。
- 取消和有界超时传播、`ProviderError.status` 及原缺失状态保持。凭证、供应商原始错误、任意预订链接及私有句柄内容不进入新 Schema、日志或评测；不扩大外部观测导出。

## 下游契约：提交、预算和页面

1. `calculate_budget`及提交预算使用既有费用Schema：将所采用报价的估算整段金额映射为适用的total_low_fen/total_high_fen，状态estimated，evidence_ids指向所选报价，quote_scope保留住期/房晚/房数及单位。不得把单间金额当全团报价，缺失必要费用保留unknown。
2. 行程`lodging_quotes`不是这次工具返回列表的直接Schema副本。当前 [tools.py](../../travelagent/tools.py) 的提交说明主要描述完整证据形状；[suggestion._project_itinerary_fields](../../travelagent/suggestion.py) 已支持以evidence_id从顶层source.data还原报价，且识别total_fen别名。新工具使用estimated_total_fen，因此必须明确转换/补全路径，不能只改返回后假设行程显示自动理解所有展平字段。
3. 推荐提交端只引用已知evidence_id，宿主从可信完整来源补全lodging_quotes，并保留现有完整data/旧total_fen兼容；工具说明给出引用方式。必要时扩展提交工具类型契约以显式说明evidence_id和实际支持字段，而不是让模型复制任意新对象。完整旧报价继续可读。
4. `adapt_agent_itinerary`当前按result.evidence中已有ID跳过同ID宿主来源；复制新轻量目录会使完整source.data缺失。实施应在合并前按可信ID补全完整来源和必要报价字段，再作已有版本展示适配。不能信任模型提供同ID的金额覆盖本机来源，也不能因为模型已有id就阻止正确补全；unknown/过期引用按原可得性说明，不伪造金额。
5. 单证据回读仍保留完整报价（含原均价单位），整批回读仅业务列表一次。历史HTTP与页面仍可展示原房型、日期、成人/房晚、取消条件及估算金额，不把宿主source_snapshots变成模型轻量目录。
6. L2只卸载笔记，无需新增酒店报价卸载算法；新ID关联不能让酒店来源被当作小红书实体。

## 工具描述与系统提示词

query_hotel_quote说明应同步：lodging_quotes是展平报价、evidence_id关联目录，costs.evidence_ids是原最低报价预算示意；元字符串/分整数的单位、单间住期适用条件、最低价与用户所选房型可能不同。read_evidence说明整批与单证据的读取范围，submit_itinerary的lodging_quotes参数明确可信来源ID补全方式。

现有system prompt已有单间估算、人数/房间/儿童待核实与报价条件要求，无依赖旧costs.evidence.data，原则上不改。若需补“采用非最低房型时不用默认costs”的业务提醒，只作最小一处说明，不重复Schema或新增固定排程。

## v0.1实际边界与夹具结论

[Fixtures.query_hotel_quote](../../evals/v01/fixtures.py) 在insights适配器方法边界直接返回标准化证据和lodging_quotes，当前顶层status=estimated、没有costs、平均价格字段为average_nightly_fen而非生产的average_nightly_price，并且原reference可能直接是hotel_id。固定/真实规划均经DataToolHost入库与模型投影，却不执行RollingGo.getHotelDetail适配。

因此**不把现有夹具改成最终轻量Schema**，也不能由新投影凭空补生产costs、currency/nights或把平均分整数冒充元字符串。应兼容其实际字段和状态：有哪个均价字段就保留哪个及其单位，缺少costs则继续缺少，原reference不改造为虚构rate:index。FixedPlanner与评分仍读取完整本机结果，不按投影修改其字段依赖或放宽断言。

建议实施时专项测试使用真实RollingGo+模拟getHotelDetail，覆盖多房型、最低价、单位和costs，再用消费实际工具块的固定规划模型完成查价→选择非最低房型→预算/提交→HTTP回读。若独立扩展v01标准化夹具覆盖，补真实生产形状及业务断言，而不是提前生成模型投影。

## 预期改动、验证计划与待决策项

范围限酒店报价投影、工具首次/重放/整批回读及别名有效期、旧检查点与嵌入证据、可信ID快照补全/报价显示的必要调用链、工具说明和专项测试。RollingGo查询、房型条件、排序和最低价默认costs不变；不动会话状态和供应商行为。

待实施验证：1/2成人和单房限制、多人/多房拒绝、日期1～28晚/过期/不支持、酒店/日期不匹配、无房与不合格房型区别；多房型同价/不同价、容量/币种/按需条件、均价小数及分舍入、取消未知；选非最低房型预算正确、未知必要费与全团上界；v01别名与缺costs不造值；首次/重放/旧检查点/整批及单证据/别名/跨会话/expiry；完整本机、候选/行程来源补全及HTTP页面兼容。测量大小、输入估算和调用次数，不能把两处/三处对象重复等同全返回体固定倍数。

初版决策：保留costs及其low/high语义；只去掉其中完整证据，采用evidence_ids；保留每项实际住期条件与元字符串，不在本次迁移均价字段或定价单位。进一步把公共住期提升至批次要证明所有旧/夹具形状能表达覆盖，暂不机械归一。原方案阶段无测试、评测或性能/质量结果；实际实施与定向验证见实施记录。
