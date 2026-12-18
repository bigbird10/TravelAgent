# search_hotels 返回协议调整方案

日期：2026-12-15。状态：**2026-12-15 已实施核心投影与必要兼容**，见[实施与实际定向验证](structured-tool-protocols.md)。以下保留原设计依据及原验证计划，不代表全部计划均已执行。原方案阶段仅设计，未修改代码、测试或夹具，未执行测试、评测或真实来源，也未接触业务库。参考[搜索笔记投影](search-notes-protocol.md)、[正文投影](read-note-protocol.md)、[读图方案](read-note-image-protocol-plan.md)和[铁路方案](query-rail-protocol-plan.md)，不引入阅读台账、摘要、新会话状态或铁路新鲜度。

实施差异：目录保留逐条 `source=rollinggo`，顶层不重复 source。酒店原 reference 无类型标记，不能为批次省字段而令独立索引失去可靠来源，详见实施记录。下方建议示例保留原方案历史，不代表这一差异后的当前输出。

## 已核对的当前行为

[RollingGo.search_hotels](../../travelagent/providers/rollinggo.py) 按城市/完整店名、日期、成人数和可选品牌/预算查询。连锁筛选依次查三个requiredTags，按str(hotelId)合并，保留第一次出现的酒店及matched_chain_tags，不是按价格重新排名。每次供应商请求size=10，不代表所有匹配酒店。

[InsightSources.search_hotels](../../travelagent/providers/insights.py) 提取hotelId/name/address/city/坐标/brand/tags/matched_chain_tags和列表参考均夜价。价格按CNY元转整数分；hasPrice=false、未知或非CNY价格视为未知；有上限时排除已知超限项，未知价格进入unpriced_hotels。**未传上限时，价格未知的条目仍可在hotels中**，不能把hotels等同“全部已报价”。每个保留酒店的数据在业务列表和evidence.data重复。

酒店列表不是房型报价，不能证明一间双床/标间可订、可住某儿童组合、有足够团队房间或整个住期有对应房型。搜索adults是查询条件，当前搜索不接收rooms；后续按用户选择的hotelId进入query_hotel_quote，不能用列表价代替最终适用查价。

## 合成前后示例

下面同时包含列表参考价、未知价候选和被预算排除的计数。scope/queried_at/result_reference都是原有字段，条目字段为合成值，hotelId故意保留整数/字符串两种原类型。

改动前：
```json
{
  "status": "available",
  "result_reference": "r1",
  "queried_at": "2026-12-15T02:00:00+00:00",
  "scope": {
    "city": "上海",
    "check_in": "2026-12-20",
    "check_out": "2026-12-22",
    "adults": 2,
    "chain_only": true,
    "max_nightly_price_fen": 50000
  },
  "data": {
    "hotels": [
      {
        "hotelId": 1001,
        "name": "合成酒店甲",
        "address": "合成路1号",
        "city": "上海",
        "latitude": 31.22,
        "longitude": 121.49,
        "brand": "合成连锁",
        "tags": [
          "双床可选"
        ],
        "matched_chain_tags": [
          "当地连锁"
        ],
        "reference_nightly_price_fen": 35000
      }
    ],
    "unpriced_hotels": [
      {
        "hotelId": "1002",
        "name": "合成酒店乙",
        "address": "合成路2号",
        "city": "上海",
        "latitude": null,
        "longitude": null,
        "brand": "合成连锁",
        "tags": [],
        "matched_chain_tags": [
          "集团连锁"
        ],
        "reference_nightly_price_fen": null
      }
    ],
    "excluded_over_budget": 1,
    "evidence": [
      {
        "id": "e1",
        "source": "rollinggo",
        "reference": "1001",
        "status": "estimated",
        "queried_at": "2026-12-15T02:00:00+00:00",
        "data": {
          "hotelId": 1001,
          "name": "合成酒店甲",
          "address": "合成路1号",
          "city": "上海",
          "latitude": 31.22,
          "longitude": 121.49,
          "brand": "合成连锁",
          "tags": [
            "双床可选"
          ],
          "matched_chain_tags": [
            "当地连锁"
          ],
          "reference_nightly_price_fen": 35000
        }
      },
      {
        "id": "e2",
        "source": "rollinggo",
        "reference": "1002",
        "status": "unknown",
        "queried_at": "2026-12-15T02:00:00+00:00",
        "data": {
          "hotelId": "1002",
          "name": "合成酒店乙",
          "address": "合成路2号",
          "city": "上海",
          "latitude": null,
          "longitude": null,
          "brand": "合成连锁",
          "tags": [],
          "matched_chain_tags": [
            "集团连锁"
          ],
          "reference_nightly_price_fen": null
        }
      }
    ]
  },
  "evidence_ids": [
    "e1",
    "e2"
  ],
  "missing": [
    {
      "category": "lodging",
      "status": "price_unknown",
      "count": 1
    }
  ]
}
```

建议改动后：
```json
{
  "status": "available",
  "result_reference": "r1",
  "queried_at": "2026-12-15T02:00:00+00:00",
  "scope": {
    "city": "上海",
    "check_in": "2026-12-20",
    "check_out": "2026-12-22",
    "adults": 2,
    "chain_only": true,
    "max_nightly_price_fen": 50000
  },
  "evidence_ids": [
    "e1",
    "e2"
  ],
  "missing": [
    {
      "category": "lodging",
      "status": "price_unknown",
      "count": 1
    }
  ],
  "source": "rollinggo",
  "expires_at": 1797904800,
  "meta": {
    "currency": "CNY",
    "reference_price_unit": "room_night"
  },
  "data": {
    "hotels": [
      {
        "hotelId": 1001,
        "name": "合成酒店甲",
        "address": "合成路1号",
        "city": "上海",
        "latitude": 31.22,
        "longitude": 121.49,
        "brand": "合成连锁",
        "tags": [
          "双床可选"
        ],
        "matched_chain_tags": [
          "当地连锁"
        ],
        "reference_nightly_price_fen": 35000,
        "evidence_id": "e1"
      }
    ],
    "unpriced_hotels": [
      {
        "hotelId": "1002",
        "name": "合成酒店乙",
        "address": "合成路2号",
        "city": "上海",
        "latitude": null,
        "longitude": null,
        "brand": "合成连锁",
        "tags": [],
        "matched_chain_tags": [
          "集团连锁"
        ],
        "reference_nightly_price_fen": null,
        "evidence_id": "e2"
      }
    ],
    "excluded_over_budget": 1,
    "evidence": [
      {
        "id": "e1",
        "reference": "1001",
        "status": "estimated"
      },
      {
        "id": "e2",
        "reference": "1002",
        "status": "unknown"
      }
    ]
  }
}
```

## 字段去留与顺序

| 字段 | 建议 |
| --- | --- |
| hotels/unpriced_hotels | 保留两个原分组及组内顺序，不因投影按价格排序、合并未知价或提前选择门店 |
| 卡片业务字段 | 原hotelId、完整店名/地址、城市、坐标、品牌、标签和matched_chain_tags保留一次。地址用于同名分店澄清，不能为省字丢掉 |
| reference_nightly_price_fen | 保留整数分或null；列表参考、每房每晚。它不是房型报价、整住期总价或人均价；未知不置0 |
| 卡片evidence_id | 新增，指向同一酒店搜索证据，不重新发ID；hotelId原类型供后续供应商请求，证据reference仍用原字符串 |
| evidence目录 | 仅id/reference/status，source在批次rollinggo，查询时间在顶层；estimated和unknown仍逐条区分 |
| meta.currency/reference_price_unit | 明确搜索列表参考价的CNY/room_night语义，是返回约定，不写进scope冒充用户输入；旧条目若显式不同币种/单位不静默继承 |
| scope | 原城市/店名/入住离店/成人数/品牌/连锁/价格上限，保留输入限制。返回city/address/brand是实际供应商信息，不能与scope条件视为同义后删除 |
| excluded_over_budget | 保留当前计数，可为0。它仅是本次返回候选中的已知超限过滤，不代表全城符合预算库存总数 |

不新增rank字段或宣称价格排序。原返回数组位置就是本次可观察顺序；连锁批次的首次出现顺序与普通单次搜索排序不同。matched_chain_tags表示命中哪些查询分支，不能自动等同已核实品牌。品牌条件即使发送供应商仍要核对实际返回品牌，不能静默改名匹配。

顶层available表示得到可用列表，不代表所有条目estimated、没有unknown或有最终房型库存。partial保留chain_failures对应missing与已有酒店，不能因一条连锁分支失败丢其余卡片。price_unknown/no_results/unsupported_dates/unavailable等现有状态及ProviderError沿用。例中顶层available同时有price_unknown缺失是当前代码可产生的状态，不应强行改成partial。

## 保存、回读和模型历史兼容

- `DataToolHost` 仍先分配证据 ID、保存完整标准化结果，再生成模型投影。投影不得覆盖 SQLite、`source_snapshots()`、历史行程来源或认证 HTTP `/sessions/{id}/context/{reference}` 的完整结果。只读供应商行为、事务和会话归属保持原样，不新增外部缓存、账本或会话摘要。
- 首次、同调用 ID 幂等重放、`read_evidence(result_reference)` 整份回读共用投影；证据 ID 与原引用保持不变。读取回执别名应回到原结果，避免包装增长，并让回读记录继承原 expiry。外层本机回读时间与内层原查询时间各有含义，不能互相替换。
- 单证据 `read_evidence(e1)` 保留一份完整标准化来源，供定向核对；它没有业务列表副本，不应把数据全部删掉。历史版本来源快照继续按现有读取规则提供。
- 旧检查点、嵌套整份回读及候选/行程/等待内嵌证据需要模型侧兼容精简。识别工具结果的语义和所在容器，不能全局删除每个名为 `data` 的字段。显式单证据回读保留本次请求的资料，宿主来源快照继续完整。
- `expires_at` 来自原 Store 记录，沿用现有 7 天保存期；重放、别名回读和恢复不续期。旧记录无可得到期时间时保留未知，不按当前时间补造。不引入铁路 30 分钟新鲜度或自动强制刷新；保存期限不保证当前库存、价格或路况仍有效。
- `scope`、`queried_at`、`result_reference` 是原有外壳。本方案只新增模型可见 expiry、关联字段及明确列出的批次元信息；无缺失/提示时可省略空 `missing/warnings`，真实缺失、未知和 `null` 不因精简消失。
- 旧数据缺 ID、关联冲突或证据与业务项不一致时保守保留无法可靠映射的条目并提示，不能按位置猜配、重造 ID 或删除未匹配证据。新旧字段兼容仅在模型投影，不回写历史事实。
- 取消和有界超时传播、`ProviderError.status` 及原缺失状态保持。凭证、供应商原始错误、任意预订链接及私有句柄内容不进入新 Schema、日志或评测；不扩大外部观测导出。

## 调用链、来源与模型说明

- 后续query_hotel_quote的hotel_id直接使用所选卡片hotelId原值，不把证据reference或evidence_id当hotelId；相同hotelId在不同搜索日期/条件下可能有不同证据ID，不能混为一个永久价格。
- 候选来源校验继续按证据ID或(source,原reference)匹配。新目录不应使用笔记entity_ref推断出xiaohongshu；按批次source继承的候选若只持ID，必须由本机会话来源解析真实rollinggo。不改小红书候选先读正文的业务边界。
- query_hotel_quote当前只支持一间、1～2成人的查价口径；搜索adults可以不同，不能把搜索人数完整可住承诺延续成房型报价。多间、儿童、取消和库存仍由实际查价/用户授权说明。
- 提交时需核对 `adapt_agent_itinerary()` 的known-ID行为：模型把轻量目录复制进result.evidence时，同ID完整来源可能被跳过。应按可信ID补全宿主快照后保存，不能只靠SQLite保留就宣称版本/HTTP来源完整；不允许模型同ID的伪造内容覆盖本机事实。
- search_hotels工具描述同步卡片evidence_id、目录继承、列表价单位及两个分组真实分类；保留分店地址澄清、用户选择和后续查价规则。read_evidence说明整批投影。system prompt现有住宿授权和单间参考规则保持，未硬编码旧evidence.data，无需重复Schema或增加强制查询顺序。
- 页面候选/历史酒店来源与地址仍按完整本机契约展示，L2只卸载笔记，不把酒店结果加入新卸载流程。

## 评测夹具判断

v0.1 [Fixtures.search_hotels](../../evals/v01/fixtures.py) 在insights适配器方法边界提供标准化hotels/evidence，并非RollingGo.searchHotels的原始MCP响应；固定和真实模式同样走DataToolHost入库后投影。因此不把它改成最终轻量返回Schema，FixedPlanner读取完整卡片的hotelId仍可使用，评分不需因投影放宽。

当前v01酒店卡片没有生产reference_nightly_price_fen和完整品牌/坐标条件，证据状态为available，生产适配器则通常estimated/unknown。投影必须保留原证据状态，不能为了统一示例改写夹具；这些简化输入也不足以覆盖超限/无价格/多连锁部分失败。建议实施时以正式InsightSources+RollingGo和模拟MCP构造专项测试。若另行扩展v01覆盖，只在标准化输入层补必要实际字段和断言，保留旧业务案例，不提前生成最终投影或重写评分。

## 建议范围、验证及待决策项

改动范围：酒店搜索投影、首次/重放/整批与别名回读、历史/嵌入来源投影、必要提交快照补全、工具说明及专项测试。供应商搜索策略、日期限制、连锁分支和价格过滤不变，公共状态/账本不扩展。

待实施验证：有/无价格上限、有价/无价/非CNY、上限相等及超限、未知价无上限仍在hotels、只有unpriced、多分店地址、品牌和连锁实际标签、三路部分/全部失败、酒店ID原类型/去重/顺序、入住离店和成人适用条件、空/异常/取消；首次/幂等/旧检查点/整批及单证据回读/原expiry/跨会话；正常Harness消费实际模型卡片→澄清或选择门店→按原hotelId查价→来源完整保存。记录大小与调用次数，不承诺总体token收益。

初版明确保留原分组、地址和全部现有卡片字段，不另设排序算法。列表币种/单位只作为已确认适配器语义的返回约定；旧形状缺价格不能构造新价格。完整v01标准化夹具保真对齐是独立扩展，本方案无测试或评测结果。
