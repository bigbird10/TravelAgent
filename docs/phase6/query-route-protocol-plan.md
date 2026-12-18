# query_route 返回协议调整方案

日期：2026-12-15。状态：**2026-12-15 已实施核心投影与必要兼容**，见[实施与实际定向验证](structured-tool-protocols.md)。以下保留原设计依据及原验证计划，不代表全部计划均已执行。原方案阶段只设计，未修改代码、测试或夹具，未运行测试/评测、真实调用或访问业务库。参考[正文投影](read-note-protocol.md)、[搜索投影](search-notes-protocol.md)、[读图方案](read-note-image-protocol-plan.md)及[铁路方案](query-rail-protocol-plan.md)，仅借鉴模型投影与完整本机保存分离，不套用其业务策略。

## 当前行为与目标

[InsightSources.query_route](../../travelagent/providers/insights.py) 校验经纬度和 walking/transit，调用高德步行或同城公交接口。仅接受有非负 duration 的返回路径，用 ceil(秒/60) 得到分钟；距离无法解析时为 null；保留供应商路径顺序。每条 routes 与 evidence.data 重复一份完整路线，路线端点/方式/地点 ID 又与输入 scope 重合。

`at` 只保存为 requested_at，不传给高德预测未来路况。工具顶层 verified 代表取得有效路径快照，不代表未来某时刻保证18分钟到达、包含等候/进站缓冲或已核实票价。没有有效 duration 的路径跳过；没有可用路线时是 unknown，不是零分钟。改造只去重返回，不改候选路线、取整、排序或调用次数。

## 合成前后示例

下例两端坐标和 ID 均明确来自实际调用条件；全部为合成数据。前后均展示相同原外壳，避免把已有 scope 误当新增。

改动前：
```json
{
  "status": "verified",
  "result_reference": "r1",
  "queried_at": "2026-12-15T02:00:00+00:00",
  "scope": {
    "city": "上海",
    "origin": "121.49,31.22",
    "destination": "121.50,31.23",
    "mode": "walking",
    "at": "2026-12-20T12:00:00+08:00",
    "origin_id": "poi_1",
    "destination_id": "poi_2"
  },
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
        "id": "e1",
        "source": "amap",
        "reference": "route:121.49,31.22:121.50,31.23:walking:0",
        "status": "verified",
        "queried_at": "2026-12-15T02:00:00+00:00",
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
    "city": "上海",
    "origin": "121.49,31.22",
    "destination": "121.50,31.23",
    "mode": "walking",
    "at": "2026-12-20T12:00:00+08:00",
    "origin_id": "poi_1",
    "destination_id": "poi_2"
  },
  "evidence_ids": [
    "e1"
  ],
  "source": "amap",
  "expires_at": 1797904800,
  "meta": {
    "mode": "walking",
    "time_basis": "query_snapshot"
  },
  "data": {
    "routes": [
      {
        "evidence_id": "e1",
        "duration_minutes": 18,
        "distance_meters": 1200
      }
    ],
    "evidence": [
      {
        "id": "e1",
        "reference": "route:121.49,31.22:121.50,31.23:walking:0",
        "status": "verified"
      }
    ]
  }
}
```

## 字段与批次继承

| 字段 | 建议 |
| --- | --- |
| routes[].duration_minutes/distance_meters | 每条路线的唯一业务值；保留分钟/米单位和未知距离 null，不重新估算 |
| routes[].evidence_id | 新增，关联该路径原证据；相同端点不同供应商路径也不能合并 |
| 目录 id/reference/status | 保留证据 ID、原 route 引用及证据性质；不含完整 data 或逐条 queried_at；source 继承批次 amap |
| meta.mode | 实际有效方式，解决省略输入 mode 时 scope 没有 walking 的情况；优先从已保存路线确认，不在回读时采用当前可变默认值 |
| meta.time_basis | 提升共同的 query_snapshot，持续说明 at 未用于预测；它是返回语义，不能写成用户输入 |
| scope.origin/destination、origin_id/destination_id | 方向有序，起点与终点不可对调。当前适配器原样拷贝输入，不是高德纠偏后的实际上下车位置；可按明确继承关系从每条路线去除相等副本 |
| requested_at 与 scope.at | 当前 requested_at 原样等于 at，可从每条删除并说明继承 scope.at；省略 at 表示未提供计划时点，不代表 queried_at |

仅当保存结果中的每条公共值和 scope/meta 一致时提升；不一致的旧/未来条目保留原字段作逐条覆盖。例如未来公交结果改为实际上下车端点，不能把原请求坐标冒充实际端点。旧记录无 scope 时先保留每条字段；不能丢失路线方向。meta 中不重复存全部 scope。

不新增路线排程、接驳缓冲、费用或票价；规划者仍根据活动/车站/住宿之间独立接驳预留时间。路线只给 duration，不给交通金额，不能据此自动把必要接驳费用记为0；预算按现有 unknown 规则保留。

## 保存、回读和模型历史兼容

- `DataToolHost` 仍先分配证据 ID、保存完整标准化结果，再生成模型投影。投影不得覆盖 SQLite、`source_snapshots()`、历史行程来源或认证 HTTP `/sessions/{id}/context/{reference}` 的完整结果。只读供应商行为、事务和会话归属保持原样，不新增外部缓存、账本或会话摘要。
- 首次、同调用 ID 幂等重放、`read_evidence(result_reference)` 整份回读共用投影；证据 ID 与原引用保持不变。读取回执别名应回到原结果，避免包装增长，并让回读记录继承原 expiry。外层本机回读时间与内层原查询时间各有含义，不能互相替换。
- 单证据 `read_evidence(e1)` 保留一份完整标准化来源，供定向核对；它没有业务列表副本，不应把数据全部删掉。历史版本来源快照继续按现有读取规则提供。
- 旧检查点、嵌套整份回读及候选/行程/等待内嵌证据需要模型侧兼容精简。识别工具结果的语义和所在容器，不能全局删除每个名为 `data` 的字段。显式单证据回读保留本次请求的资料，宿主来源快照继续完整。
- `expires_at` 来自原 Store 记录，沿用现有 7 天保存期；重放、别名回读和恢复不续期。旧记录无可得到期时间时保留未知，不按当前时间补造。不引入铁路 30 分钟新鲜度或自动强制刷新；保存期限不保证当前库存、价格或路况仍有效。
- `scope`、`queried_at`、`result_reference` 是原有外壳。本方案只新增模型可见 expiry、关联字段及明确列出的批次元信息；无缺失/提示时可省略空 `missing/warnings`，真实缺失、未知和 `null` 不因精简消失。
- 旧数据缺 ID、关联冲突或证据与业务项不一致时保守保留无法可靠映射的条目并提示，不能按位置猜配、重造 ID 或删除未匹配证据。新旧字段兼容仅在模型投影，不回写历史事实。
- 取消和有界超时传播、`ProviderError.status` 及原缺失状态保持。凭证、供应商原始错误、任意预订链接及私有句柄内容不进入新 Schema、日志或评测；不扩大外部观测导出。

## 下游、说明与评测边界

- [tools.py](../../travelagent/tools.py) 的 query_route 描述补充公共条件继承、evidence_id、query_snapshot 和 at 非预测的区别；read_evidence 补整批回读同投影。现有系统提示强调预留接驳与引用来源，无旧 routes.evidence.data 依赖，原则上不改；不重复整套 Schema。
- 活动或接驳继续通过既有 evidence_ids 引用；[suggestion.py](../../travelagent/suggestion.py) 的行程提交/预算字段不改成工具专用 evidence_id。宿主附加完整来源，不因为模型只持 ID 就保存残缺快照。当前 `adapt_agent_itinerary()` 对 result.evidence 已有 ID 会跳过同 ID 的宿主来源，复制轻量目录可能阻止完整快照附加；实施须在提交边界按可信会话证据 ID 补全后再合并，不能允许模型同 ID 内容覆盖本机事实。L2 当前仅卸载笔记，不能把路线纳入或当成笔记实体。
- v0.1 的 [Fixtures.query_route](../../evals/v01/fixtures.py) 在 insights 适配器方法边界替代真实 InsightSources，当前返回顶层 duration_minutes=15，**没有生产 routes[] 与 evidence[]**。固定/真实模式都经过 DataToolHost，但不经过真实高德适配器。因此现有夹具无需变为轻量模型 Schema；这个简化响应也不能作为新投影已覆盖的证明。
- 实施时建议以正式 InsightSources + 模拟高德返回做专项测试，另让固定规划模型消费真实可见 ToolResultBlock。若未来对齐 v0.1 路线夹具，应独立补成完整标准化适配器输出及方向/证据断言，不能提前注入最终投影或凭空给旧简化返回生成证据。FixedPlanner 和评分读取本机完整结果的职责不改，不放宽规则。

## 建议实施范围与验证计划

只在模型投影小模块、DataToolHost首次/重放、ApplicationToolHost整批回读、agent_context历史与嵌入证据、工具描述及专项测试作必要调整；高德适配器原则上不改。HTTP/Store/页面只核对兼容，不新增表或业务状态。

待实施后验证：步行/公交、默认mode、有/无at、地点ID有/无、不同方向和多路径；秒到分钟向上取整、0秒与未知距离、无有效duration；无结果/超时/限流/取消；映射冲突；首次/重放/整批和单证据回读/旧检查点；expiry及跨会话；正常Harness经来源核对→查接驳→带来源提交，必要费用仍未知。比较同夹具返回大小和工具次数，不预先承诺token收益。

待确认边界：公共字段异常时保留逐条覆盖，不强制统一；v0.1生产形状覆盖作为独立测试扩展，核心投影不改变其案例/评分。未设计固定15分钟复核、路线分页或自动刷新；`MAP_REUSE_AGE` 等其他入口策略不因本方案迁入统一Agent。
