# search_notes 模型返回协议与实施记录

2026-12-14 已实施。仅调整 `search_notes` 模型投影和必要兼容链路；`read_note` 后续已实施，见[详情协议与夹具评估](read-note-protocol.md)；[query_rail 方案](query-rail-protocol-plan.md)仍待实施。未调整最新会话状态、阅读台账、摘要或候选池。

## 返回前后

以下为合成单篇笔记，ID 已缩短。前后均展示工具封装后的顶层字段；`scope`、`queried_at`、`result_reference` 为原有字段。

改动前：

```json
{
  "result_reference": "r1",
  "status": "historical",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "scope": {"city":"上海"},
  "missing": [],
  "data": {
    "notes": [{"note_id":"n1","reference":"note_handle_abc","title":"上海一日游","published_at":null,"sort_ranks":{"综合":1,"最多点赞":2}}],
    "evidence": [{"id":"e1","source":"xiaohongshu","reference":"n1","status":"historical","queried_at":"2026-12-14T02:00:00+00:00","data":{"note_id":"n1","reference":"note_handle_abc","title":"上海一日游","published_at":null}}]
  },
  "evidence_ids": ["e1"]
}
```

改动后：

```json
{
  "result_reference": "r1",
  "status": "historical",
  "source": "xiaohongshu",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "expires_at": 1797818400,
  "scope": {"city":"上海"},
  "data": {
    "notes": [{"note_id":"n1","reference":"note_handle_abc","title":"上海一日游","published_at":null,"sort_ranks":{"综合":1,"最多点赞":2},"evidence_id":"e1"}],
    "evidence": [{"id":"e1","entity_ref":"n1","status":"historical"}]
  },
  "evidence_ids": ["e1"]
}
```

- 卡片是标题、发布时间、读取句柄和各路排名的唯一模型载荷位置；`evidence_id` 关联目录，`entity_ref` 保留原证据 `reference` 的笔记 ID，不能传给 `read_note`。没有改写标题、截断卡片、重排或重新去重。
- `source`、`queried_at`、`expires_at` 作为批次元信息提供。目录状态仍为单条证据的性质，顶层状态仍为批次状态；`partial` 不能被当成来源整体失效。每条证据原时间在本机完整记录中保留。
- 无缺失时省略顶层 `missing`，无顶层提示时省略 `warnings`；存在缺失时完整保留，包括失败搜索路的 `sort_by`、状态。调用方使用可选读取。
- 沿用 Store 的原 7 天保存期；回读、重放不续期。不添加报价新鲜度、计价单位或铁路覆盖字段。
- `result_reference` 读取整批结果；`notes[].reference` 读取单篇详情；`evidence_id` 关联候选或定向读取来源，三者不互换。

## 实施与兼容边界

| 模块 | 已实施内容 |
| --- | --- |
| `search_context.py` | 统一无副作用投影，兼容旧搜索结构和嵌套回读回执；保留旧字段未知值，不凭当前时钟补造有效期 |
| `tools.py` | 首次结果、搜索幂等重放、整份搜索回读及旧回读回执重放共用投影；搜索回读别名定位原记录，继承其有效期；来源校验识别 `entity_ref` |
| `agent_context.py` | 模型请求前精简旧检查点搜索及嵌套搜索回读，包括当前边界后的工具块；关联记录可补原结果引用与到期时间；不回写旧记录 |
| `context_offload.py` | 将搜索轻量目录的 `entity_ref` 与详情原 `reference` 关联；保留 ID 匹配和本轮主动回读保护规则 |
| `session.py` | 候选展示来源补全支持搜索证据 ID，继续返回原笔记 ID 和标题；存储结构、业务状态未新增字段 |
| 工具说明、`contracts/execution.py` | 说明引用分工和批次来源，声明可选的缺失、来源和有效期字段 |

供应商适配器不改动：仍并发搜索综合与最多点赞，按笔记 ID 去重，保留原搜索顺序和 `sort_ranks`、部分超时/失败语义。服务端私有句柄仍经原会话、凭证环境和到期限制访问，token 不进入卡片、工具记录或 HTTP 来源响应。

SQLite 继续保存完整标准化搜索卡片及证据快照，不新增供应商原始响应整包存储。单证据回读仍可返回完整来源快照；认证 HTTP `/sessions/{id}/context/{reference}` 仍读本机完整结果，页面候选补全使用完整本机证据。模型轻量目录不会覆盖这些契约。

## 验证结果

新增 `tests/test_search_context.py`，5 项通过，覆盖：

1. 首次搜索、同工具 ID 幂等重放、原排序与双路排名、完整本机快照、整批及别名回读、单证据回读、跨会话拒绝、原到期与句柄到期。
2. 旧检查点及嵌套搜索回读精简、旧回读回执幂等重放、投影重复执行稳定且旧记录不变。
3. 单路鉴权失败仍保留另一条路的卡片与缺失说明，新 `entity_ref` 能用于候选来源校验。
4. L2 对搜索证据和详情证据 ID 不同的情形，仍保护选中笔记、索引卸载未选笔记，并保留原回读引用。
5. 正常 Harness + 固定模型 + 模拟小红书 + 临时 SQLite：保存固定日期需求、搜索、详情读取、整批回读、发布带搜索证据的候选，终态 `waiting_user/candidates`，页面视图补全原笔记 ID 与标题；供应商调用仅一次登录、双路搜索和一次详情读取。

认证 HTTP 现有会话隔离测试增加断言：模型目录已精简，HTTP 读取仍保留完整证据、原笔记 ID 和服务端句柄，不包含供应商 token。

全库命令：`.venv/bin/python -m unittest discover -s tests -v`。最终运行 362 项，耗时 36.138 秒；15 个错误报告（含子测试）均为现有 `evals/cases/*.json` 缺失导致的 `FileNotFoundError`，没有断言失败或跳过项。缺失资料涉及 `ordinary-two-day`、`hangzhou-solo-lakeside`、`context-pressure`、`long-waiting-resume`、`missing-travelers`、`same-turn-long-notes`、`tool-timeout-continue`、`evening-return-missing-fare`、`ningbo-daily-attraction-gap`、`history-compare`。未恢复或改动这些任务范围外的夹具。日志：`/tmp/travelagent-search-notes-tests-final.log`。

随后为旧回读幂等回执补充不改写本机快照的断言，并单独复跑新增 5 项，全部通过（2.502 秒）。全库结果不代表缺失夹具对应的评测已验证。

合成单篇示例按 `json.dumps(ensure_ascii=False, separators=(',', ':'))` 的 UTF-8 字节计数，旧回执 532 字节，新回执（含新增 expiry 和关联字段）422 字节。仅表示该合成示例，非真实 token 或整体会话成本结论；未衡量真实模型质量及输入峰值。

未执行真实模型、带凭证真实供应商、外部观测导出或浏览器验证；本次无页面布局改动。全部新测试使用临时数据库，未访问运行中业务数据库。工作目录没有 Git 仓库，未创建提交。


### 补充：以现行 v0.1 评测为准

用户明确现行评测位于 `evals/v01`，旧 `evals/cases` 缺失仅影响旧入口测试，不能作为 v0.1 评测阻塞。已用 `.venv/bin/python -B -m evals.v01 --model fixed --repeats 1 --output /tmp/travelagent-v01-search-notes-20261214` 完整运行现行 37 案例：核心 15/15、边界 14/14、容错 8/8，确定性检查全部通过，11 项主观复核仍为 pending。结果见 `/tmp/travelagent-v01-search-notes-20261214/summary.json`。只运行一轮，不代表 Pass^3 验证。

v0.1 的 FixedPlanner 按设计直接读取 SQLite 完整工具结果，属于夹具和断言的确定性对照；这次结果说明现行流程和评分可继续使用，不能据此推断真实模型已理解精简协议。不需要为迎合投影而重写业务案例或放宽评分规则。模型协议验证使用新增专项测试，真实模型配固定来源的质量与成本对照仍未执行。
