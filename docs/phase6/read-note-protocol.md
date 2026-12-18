# read_note 协议实施与夹具边界

2026-12-14 已实施，依据[原方案](read-note-protocol-plan.md)。本次只处理 `read_note` 及其分页、回读、重放、模型历史投影和来源关联的必要调用链；保留已交付的搜索投影。`query_rail` 仍待实施。未新增或调整最新会话状态、阅读台账、候选池、摘要或偏好。

## 先行评估：tool_fixtures 是否需要升级

结论：现行 `evals/v01` 的供应商输入夹具无需改成模型返回 Schema。

1. 现行 v0.1 无名为 `tool_fixtures` 的字段或目录。仓库内该字段仅见于旧备份 `evals/cases_bak/BC-001-A.yaml`，其中是酒店/航班的旧手工响应示意，不由 v0.1 入口加载，本次不修改。
2. v0.1 数据从 `evals/v01/cases/*.json` 经 `catalog.py` 加载，由 `fixtures.py` 的 `Fixtures.notes_query()` 生成 `search_feeds`、`get_feed_detail` 供应商响应。例如详情为 `{"data":{"note":{"noteId":"…","title":"…","desc":"…"}}}`，不是模型工具回执。
3. `runner.py` 在固定和真实模型模式均将上述供应商响应接入正式 `NoteSearch`、`DataToolHost`、Harness。完整标准化资料先写入本机，再由 `project_note_result` 生成模型返回。因此模型返回 Schema 变更应由正式投影实现，不能让供应商夹具提前冒充投影输出。
4. `FixedPlanner.results()`、评分和运行报告继续读取完整本机结果，以确定性地验证夹具、来源归属及保存行为。其读取的旧 `reference/data` 仍是本机标准化协议，不能按模型轻量目录机械改为 `entity_ref`。未放宽评分。
5. 新模型协议另用定向测试覆盖，新增 Harness 固定模型从实际 `ToolResultBlock` 读取搜索卡片、详情及分页字段再决定下一次调用，避免依赖 SQLite 的完整副本来证明模型侧协议可用。真实模型对照仍待后续授权执行。

若未来新增直接注入模型工具回执的夹具，应使那一层符合新 Schema；不应连带改写供应商响应或历史完整快照。

## 模型返回

旧结果同时在 `data.note` 和 `data.evidence[].data` 提供标题、时间及读取句柄；正文首段上限为 3000 字符。现在标题、发布时间、读取句柄和片段只在 `data.note` 中，目录仅关联证据和实体：

```json
{
  "status": "historical",
  "result_reference": "r1",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "expires_at": 1797818400,
  "scope": {"reference":"note_handle_abc"},
  "data": {
    "note": {
      "note_id":"n1", "reference":"note_handle_abc", "title":"上海一日游", "published_at":null,
      "text":"上午游豫园。", "comments":[{"text":"提前核对开放时间。"}], "comments_sampled":true
    },
    "pages": {
      "body":{"offset":0,"next_offset":null,"total":6},
      "comments":{"offset":0,"next_offset":null,"total":1}
    },
    "evidence":[{"id":"e1","source":"xiaohongshu","entity_ref":"n1","status":"historical"}]
  },
  "evidence_ids":["e1"]
}
```

`scope`、`queried_at`、`result_reference` 是原工具外壳字段，沿用原协议。`entity_ref` 是原笔记 ID；卡片/详情中的 `reference` 是服务端私有读取句柄；`result_reference` 是整份本机详情的分页引用。引用来源使用证据 `id`，不能将笔记 ID 当作读取句柄或分页引用。

顶层时间和有效期归属于原查询，证据状态表示来源性质，工具状态表示批次结果。无缺失时省略 `missing`，无提示时省略 `warnings`。单证据回读和历史 HTTP 来源读取继续沿用既有快照契约，不将本机完整证据替换成轻量目录。

## 正文、评论与配图

- 正文每段最多 1500 字符。优先使用本段第 1200～1500 字符内最后一个空行段落边界，再找句末标点；均没有则在 1500 字符截断。原文不清洗重写，`next_offset` 为实际截断后的原文偏移，按该值续读无遗漏或重叠。
- 显式 Markdown 标题及独立的章节/编号标题可产生 `pages.body.outline`，最多 8 项，每项标题最多 60 字符，offset 指向原文标题起点。没有明确标题就不生成，不调用模型补摘要。可直接将章节 offset 用作正文回读起点。
- 评论仍每页 6 个位置，父评论和子回复分别计数，续页附带父评论不重复计数。返回评论时 `comments_sampled=true`；total 是本机采集的位置数，不代表全量评论区。正文单独回读不添加评论字段。
- 采集器只在确认存在未保留的合格父评论、回复或超过原有文本长度限制时保存 `comments_truncated_by_collector=true`，模型收到结构化 warning。达到 10 条父评论或 20 条回复本身不构成截断证据。评论还有分页不构成采集警告。
- 仅 `image_count > 0` 时输出配图字段。有实际配图但没有读图能力时仍保留数量及空可读图号；只有确定可读图号不足总数时提示缺少可用引用，不声称图片识别失败。`read_note_image` 的识别协议未修改。

## 实现与兼容

| 位置 | 实施 |
| --- | --- |
| `note_context.py` | 新投影、自然边界、原文标题、采样/警告、旧模型页面兼容；完整本机结果不变 |
| `providers/insights.py` | 保持原评论筛选、排序和保留上限，记录可证实采集截断；按实际配图计数 |
| `tools.py` | 首次和工具 ID 重放从完整记录投影；旧分页回执重放也精简；来源匹配兼容 `entity_ref`、旧 `reference`、`data.note_id` |
| `agent_context.py` | 旧检查点详情和嵌套回读使用新投影；旧切片保留原 offset/total，缩小片段时把 next_offset 指向实际截断位置 |
| `context_offload.py` | 识别新旧来源映射，索引目录同样轻量，保留原回读引用、分页及 warning；本轮主动回读保护规则不变 |
| 工具描述与契约 | `read_note`、`read_evidence` 描述同步分页、outline、采样和来源 ID；`ToolResult.warnings` 声明为可选 |

系统提示词没有依赖旧 `evidence[].data` 或固定 3000 字符语义，原有按需续读与来源引用规则仍适用，本次保持不改，具体字段由工具说明负责。

旧检查点只有切片时不假设切片是整篇正文，保留已知总量和原偏移；没有可得原有效期时不按当前时间伪造或延长。完整本机 SQLite、私有句柄、认证 HTTP 来源读取和历史行程快照路径不改写。新生成分页及重放继续继承原 7 天期限和会话归属。

## 实际验证范围

按用户指示不运行全库回归或评测批次；未运行 `evals/v01 --model fixed/real`，也未运行旧评测。仅做协议定向验证：

- `tests/test_read_note_protocol.py` 新增 8 项全部通过（最后一次 3.119 秒）。覆盖自然/硬边界连续性、章节回读、轻量目录、采样、真实截断与恰好达上限、配图按条件输出、旧切片和旧回读重放、旧检查点、来源 fallback、L2 索引提示、正式工具隔离与有效期、本机完整保存。
- 其中 Harness 测试使用固定日期、模拟小红书和临时 SQLite。固定模型直接消费实际模型工具块完成需求保存、搜索、详情读取、多段续读、带轻量来源的候选发布；候选页面视图仍补全原笔记 ID 与标题。
- 定向执行 `test_agent_tools.AgentToolTests` 中 `test_note_detail_has_a_separate_timeout`、`test_note_image_is_selected_after_detail_and_saved_as_evidence`、`test_notes_search_and_detail_are_separate_and_handles_survive_reopen`、`test_note_can_expand_and_bound_comment_threads`、`test_note_readback_is_bounded_and_inherits_result_expiry`，5 项通过（3.766 秒）。同步了旧详情断言，未修改其他工具预期。
- 修改模块通过 `py_compile`。未连接运行中的业务数据库、真实模型、真实供应商、浏览器或外部观测。

1500 字符可能增加续读次数，不能由此认定总输入量或成本下降。本次没有质量/成本对照，也不声明整套评测已通过。供应商是否提供全量评论仍未知，警告仅限本机能证明的采集截断。章节提取是保守规则，不覆盖所有非结构化标题。
