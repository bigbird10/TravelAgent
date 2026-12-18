# query_rail 返回协议调整方案

记录日期：2026-12-14。

状态：2026-12-15 已实施，详见[实施范围与实际定向验证](query-rail-protocol.md)。以下保留原设计；不新增会话账本、外部缓存或Trace导出。

## 1. 当前行为与改动目标

当前铁路查询将同一报价业务字段放在 `options[]`、`options[].evidence.data`、`data.evidence[].data` 三处；完整证据还在选项和来源目录中重复出现。参考报价 `reference_options[]` 存在同样问题。

目标：给模型的每条报价只保留一份业务内容，选项通过 `evidence_id` 关联单一轻量证据目录；本机标准化结果和完整证据继续保存，支持历史追溯和回读。

“三处包含相同业务字段”不等于整个返回体或 token 必然为三倍。当前最多查价 3 个候选班次，同车次不同席别可产生多个选项，不能用 15 个已报价班次作为当前默认行为。65%～75% 压缩作为待测预期，不作为已验证结论。

## 2. 建议返回结构

以下为预售期内、一个合成班次的目标结构，ID 已简化。时间戳沿用项目工具协议的 Unix 秒表示到期时间；`queried_at` 保持 ISO 8601。

```json
{
  "result_reference": "r1",
  "status": "verified",
  "source": "12306",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "expires_at": 1797818400,
  "freshness_expires_at": 1797215400,
  "freshness_status": "within_window",
  "scope": {
    "date": "2026-12-20",
    "origin_station": "杭州东",
    "destination_station": "上海虹桥",
    "travelers": 2,
    "direction": "outbound",
    "departure_from": "08:00",
    "departure_until": "12:00",
    "seat": "二等座"
  },
  "meta": {
    "currency": "CNY",
    "unit": "person"
  },
  "data": {
    "options": [
      {
        "evidence_id": "e1",
        "train": "G1",
        "date": "2026-12-20",
        "from_station": "杭州东",
        "to_station": "上海虹桥",
        "departure": "2026-12-20T09:00:00+08:00",
        "arrival": "2026-12-20T10:00:00+08:00",
        "seat": "二等座",
        "per_person_fen": 7300,
        "availability": "5"
      }
    ],
    "evidence": [
      {
        "id": "e1",
        "reference": "2026-12-20:G1:outbound:1",
        "status": "verified"
      }
    ],
    "coverage": {
      "partial": false,
      "matching_trains": 1,
      "eligible_trains": 1,
      "priced_trains": 1,
      "fare_queries": 1
    }
  },
  "evidence_ids": ["e1"]
}
```

### 字段分工

- 顶层 `status` 是原查询结果状态，`source` 为整个铁路批次的来源。证据条目继承顶层来源。
- `scope` 继续表达实际调用条件，不将 `currency`、`unit` 等返回约定伪装成用户输入；它们放在 `meta`。
- 选项删除内嵌 `evidence`，使用单一 `evidence_id`；仅模型铁路选项采用单证据引用，行程活动和预算继续使用已有的 `evidence_ids` 数组。
- 轻量来源目录只保留 `id`、原 `reference` 和证据 `status`，不再包含 `data`、重复来源和查询时间。证据状态与整次工具状态含义不同，不能无条件合并。
- 人数、方向和计价单位分别从 `scope`、`meta` 继承，不逐项重复。若后续存在不同值，须明确逐项覆盖，不能静默继承。
- `date` 暂留在每条报价中，表示采价适用日。跨午夜可能包含两个日期；参考报价日期也不同于计划日期，不能无条件提升为公共字段。
- `from_station`、`to_station` 保留为规范化后的实际报价区间；`scope` 可能包含带“站”后缀的原输入，不能不经约定直接视为完全相同。
- 选项状态通过其 `evidence_id` 查轻量目录；不因批次状态为 `verified` 就推断所有未来类型选项都已核实。
- `evidence_ids` 保留兼容下游。无缺失时省略 `missing`，无提示时省略 `warnings`，调用方兼容可选读取。

## 3. 保存期限与报价新鲜度

当前 Store 已保存每份工具结果的 `expires_at`，使用现有 7 天口径；铁路工具目前没有将该时间放入正常模型回执。因此不是“系统完全没有过期判断”，而是缺少对模型可见的保存期限和独立的报价新鲜度约定。

- `expires_at`：本机工具结果可回读的保存期限，沿用现有约定，不改成 30 分钟、不缩短历史追溯期限。
- `freshness_expires_at`：报价快照的应用侧复核时间。建议首版以原查询时刻后 30 分钟作为保守的复核策略；这是应用策略，不是 12306 保证报价或余票有效 30 分钟。
- `freshness_status`：按原时间与当前时间计算，取 `within_window`、`stale`、`unknown`。`within_window` 只表示未超过本应用复核窗口，仍然是查询快照，不保证可订。无法确定原查询时间的旧记录标 `unknown`，不以本次回读时间补算新窗口。
- 幂等重放、历史回读、重启恢复不得重置这两个时间。新鲜度截止时间不晚于结果保存期限；具体班次已过出发时间时，不再将其视为当前可选班次。
- 快照过新鲜度窗口仍可作为历史依据回读；不把原事实状态 `verified` 擅改成供应商查询失败。通过独立新鲜度字段和结构化提示说明需要复查。
- 核实当前余票或票价时由 Agent 发起新的 `query_rail`，不能把 `read_evidence` 作为刷新，也不在回读内部自动请求供应商。
- 对历史消息中的铁路结果及嵌套回读结果，在请求模型前按当前时钟更新新鲜度投影，避免历史 `within_window` 字样一直有效。原业务记录和时间不改写。

## 4. coverage 精简但保留覆盖含义

- `coverage` 原本不存在时不凭空生成“完整覆盖”。当前未指定时间边界且非参考查询的路径不返回 coverage。
- 已有 coverage 时保留 `partial`、`matching_trains`、`eligible_trains`、`priced_trains`、`fare_queries`，使模型能区分无匹配、无余票、已匹配但未查全价格。
- `inventory_unknown_trains > 0`、`unavailable_dates` 非空、`fare_errors` 非空时才输出相应字段；正常结果省略这些空值。
- `queried_dates` 仅在跨日、缺日或其他需要说明实际覆盖日期的情况下提供。
- 正常边界可由 scope 还原时省略；跨午夜、默认补齐或日期边界不同且可能引起歧义时，以规范化 `effective_window` 提供实际起止 ISO 日期时间，不丢失原覆盖语义。
- 顶层 `verified` 可与 `coverage.partial=true` 并存，必须保留 `partial_coverage` 缺失说明，不能将成功取到报价误写成全部覆盖。
- 详细诊断计数与原 coverage 保留在本机原结果；精简不改变 3 个候选班次查价上限、筛选、排序、时间窗口和供应商调用策略。

## 5. 超预售期参考报价

- 保持顶层 `status=outside_presale_window`、`options=[]`，不将参考报价混入实际出行日选项。
- 保持 `reference_status` 和 `reference_options`。参考选项同样删除内嵌 evidence，采用 `evidence_id`，对应目录证据状态为 `estimated`。
- `scope.date` 为计划日期；每项 `date`、`departure`、`arrival` 为实际采价日及其时刻。原 `planned_date` 在模型投影可省略并继承 `scope.date`，但必须在工具说明中明确，并在转换为预算 `quote_scope` 时恢复该适用关系。
- 参考选项不新增 `availability`、实际出行日人数可满足等字段。保留超预售期和参考报价失败原因；新鲜度未超窗也不能意味着未来出行日报价或余票已核实。
- 仍仅按原逻辑采样未来 1～3 天，不改变参考高铁车次筛选、指定车次/席别匹配。

## 6. 下游、回读及历史兼容

1. 本机继续通过现有 SQLite 保存完整标准化工具结果和全量证据，不新增外部缓存、原始供应商响应整包存储或外部 Trace。原始敏感响应不因此进入日志和夹具。
2. 来源目录和选项由同一份已保存结果投影，不分别改价、生成不同 ID 或改变原始引用；条目之间按证据 ID 关联。
3. `read_evidence(reference=r1)` 回读铁路整份结果时也使用相同轻量投影，避免回读再次展开三份报价。单条证据 `read_evidence(reference=e1)` 可返回该条完整快照，并带原时间和新鲜度语义，便于定向核对。
4. 完整证据仍供宿主来源快照、历史 HTTP 来源读取和行程追溯使用；模型投影不反向覆盖本机原结果。
5. 幂等重放和旧检查点输入使用兼容投影，旧结果没有 expiry/freshness 元信息时从对应本机记录解析，不能按当前时间续期；没有记录则明确 unknown。
6. 工具说明和提示词说明批次继承、单选项引用、参考日期与计划日期、新鲜度与保存期限区别。Agent 写预算时仍使用 `per_person_low_fen` 等既有预算字段，不把铁路的 `per_person_fen` 直接当预算条目字段。
7. 正常公开 HTTP 会话/来源响应沿用已有协议，不将模型侧瘦身结构无意扩散到历史页面；固定模型、评测和脚本调用方同步检查。
8. 不新增 Session State 账本、自动沉淀或偏好字段。新鲜度提示只指导按需查询，不增加固定的强制供应商查询工作流。

## 7. 预期实施范围

| 模块 | 工作 |
| --- | --- |
| `travelagent/tools.py`、铁路模型投影辅助模块 | 首次返回、重放、整份/单证据回读的轻量结构和时间元信息 |
| `travelagent/providers/rail.py` | 核对原始结果、参考报价、覆盖数据；原则上不改供应商行为和原始结构 |
| `travelagent/agent_context.py` | 历史铁路结果的兼容精简与新鲜度投影 |
| `travelagent/session.py` 及相关契约 | 复用原结果保存期限和会话隔离，必要时扩展元信息读取，不改 7 天保存口径 |
| Runtime 工具指令及相关调用方 | 批次字段继承、证据引用、报价时效和参考日期语义 |
| tests、固定模型/评测脚本、六期文档 | 行为兼容、对照数据与实际验证记录 |

## 8. 验证计划

- 一条、多席别、多条报价只出现一份业务载荷，证据 ID 与目录一致，排序、价格和适用条件保持不变。
- 预售期内正常报价；未指定时间边界；仅指定车次/席别；跨午夜及窗口尾日超预售期。
- 部分覆盖、余票未知、无余票、无匹配、缺报价、供应商失败和最多 3 个候选班次查价。
- 超预售期有参考价、无参考价及采价跨日，不把采价日班次当作实际出行日已核实安排。
- 首次返回、整份结果回读、单证据回读、幂等重放、历史消息和旧检查点的一致性。
- 新鲜度跨窗、出发时间已过、保存期限到期、重启后过期判断、回读不续期、跨会话拒绝读取。
- 正常 Harness/认证 HTTP + 固定模型 + 模拟供应商 + 临时 SQLite 验证铁路查询、预算与行程提交，保留页面和历史来源读取兼容。
- 同夹具比较 JSON 大小、应用输入估算、工具调用数及质量；测量前不承诺具体 token 降幅。
- 执行 `.venv/bin/python -m unittest discover -s tests -v` 并记录实际范围和跳过原因；真实模型配固定来源、真实供应商及浏览器验证分别记录。

本文件保留原设计和验证计划，实际实施范围、39项定向验证及未执行项目以[实施记录](query-rail-protocol.md)为准。
