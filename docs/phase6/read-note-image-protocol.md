# read_note_image 核心协议实施

2026-12-15 已实施。依据[原方案](read-note-image-protocol-plan.md)，仅实施模型返回去重及必要兼容；独立可选的 1600 字符裁剪元信息扩展未实施。由“修改agent”实施。

识别模型、视觉 system/user 指令、`max_tokens=1200`、现有 1600 字符返回上限、URL 校验及 reader 字符串协议均未改变；没有新增原始模型全文保存、图片分页或图片 L2 卸载策略。未新增会话状态、阅读台账、候选池或摘要，未实施铁路及其他工具方案。

## 返回结构与范围

改动前，下面的 `image` 业务对象同时出现在 `data.image` 和 `data.evidence[].data`：

```json
{
  "status":"historical",
  "result_reference":"r2",
  "queried_at":"2026-12-14T02:00:00+00:00",
  "scope":{"reference":"image_handle_abc","image_number":2},
  "data":{
    "image":{"note_id":"n1","title":"上海路线","image_number":2,"description":"图中路线经过豫园和外滩，营业时间看不清。","content_basis":"image_model_extraction"},
    "evidence":[{"id":"e2","source":"xiaohongshu","reference":"n1:image:2","status":"historical","queried_at":"2026-12-14T02:00:00+00:00","data":{"note_id":"n1","title":"上海路线","image_number":2,"description":"图中路线经过豫园和外滩，营业时间看不清。","content_basis":"image_model_extraction"}}]
  },
  "evidence_ids":["e2"],
  "missing":[]
}
```

改动后，描述只在显式图片结果中保留一份，通过原证据 ID 关联目录：

```json
{
  "status":"historical",
  "result_reference":"r2",
  "queried_at":"2026-12-14T02:00:00+00:00",
  "expires_at":1797818400,
  "scope":{"reference":"image_handle_abc","image_number":2},
  "data":{
    "image":{"note_id":"n1","title":"上海路线","image_number":2,"description":"图中路线经过豫园和外滩，营业时间看不清。","content_basis":"image_model_extraction","evidence_id":"e2"},
    "evidence":[{"id":"e2","source":"xiaohongshu","entity_ref":"n1:image:2","status":"historical"}]
  },
  "evidence_ids":["e2"]
}
```

示例均为合成内容。`scope`、`queried_at`、`result_reference` 是原有外壳；本次新增模型可见的原保存期限 `expires_at`、`image.evidence_id`，将证据原 `reference` 映射为 `entity_ref`。空 `missing/warnings` 在成功图片投影省略，非空提示保留，失败仍保留真实缺失状态。

`entity_ref` 优先保留具体原图引用，不解析或改写原引用；缺少原引用时，仅在明确存在合法 `note_id` 和正整数 `image_number` 时构造同等图片身份。图 1、图 2 和正文不会归并成 `n1`。`image_reference` 私有句柄用于发起识别；`result_reference` 回读已识别文字；`evidence_id` 关联来源，三者不互换。

描述本身没有被投影再次裁剪或摘要，不将“看不清”的历史识别资料改成 `verified` 或无依据的 `partial`。本机完整快照仍是 reader 按既有策略返回后的标准化结果，不代表保存了 1600 字符裁剪前全文。

## 首次、回读、历史与来源归档

- 完整标准化结果仍先写 SQLite，再投影给模型；`image` 和完整证据、原时间、具体原图引用仍留在本机。宿主 `source_snapshots()` 不改成轻量模型目录，HTTP `/sessions/{id}/context/{reference}` 的完整来源读取路径未修改。
- 首次、同工具 ID 重放、整份 `read_evidence`、旧图片结果及旧嵌套回读共用投影。整份及别名回读不重新识别、不嵌套增长，并继承原图片结果期限。
- 图片拒绝正文/评论 `section` 和 `offset`；没有图片描述分页。
- 单证据 ID 回读仍提供一份完整图片来源及描述。活动图片的单证据回读和其别名同样继承原结果 expiry；模型历史中的过期活动单证据读取显示 unavailable，历史版本 snapshot 例外保留。
- 单证据优先读取对应完整图片记录或归档版本，避免 `selected` 里的同 ID 轻量目录遮住完整描述；无活跃完整结果或完整历史快照时，图片索引不作为可读内容返回 available/snapshot。候选视图仍由本机来源补全原笔记 ID、标题和具体图片引用。
- 模型若将轻量目录作为行程来源提交，`adapt_agent_itinerary` 在同 ID 的可信本机完整图片来源可得时补回完整快照，主行程和备选均适用；其余工具来源合并行为未改变。短期工具资料到期后，历史行程仍有识别内容可追溯。
- 旧检查点的 `read_note_image` 和图片整份回读在当前边界前后均投影。候选、提交参数、版本回读、业务状态和等待 metadata 内嵌的完整图片证据转换为轻量索引；显式图片结果与单证据定向回读分别保留所请求的一份描述。旧记录不回写。
- 图片识别句柄与结果是不同对象。句柄按会话、凭证环境和原期限校验；句柄先到期时，仍在结果期限内的识别文字可以回读。图像 URL 和供应商 token 不进入新增模型返回。

## 代码位置

| 文件 | 本次职责 |
| --- | --- |
| `travelagent/image_context.py` | 图片结果、嵌套回读、嵌入图片来源投影；具体图片身份兼容；明确单证据例外 |
| `travelagent/tools.py` | 图片首次/失败/重放投影、整份与单证据回读、别名及原 expiry、完整来源优先级；同步工具说明 |
| `travelagent/agent_context.py` | 旧检查点、候选/版本/metadata 的图片投影；过期活动单图片证据隐藏，snapshot 保留 |
| `travelagent/context_offload.py` | 仅新旧图片身份匹配，不新增图片卸载 |
| `travelagent/suggestion.py` | 仅图片同可信证据 ID 的完整历史快照补全 |
| `tests/test_read_note_image_protocol.py` | 专用协议与本机 fake reader/Harness 定向测试 |
| `tests/test_agent_tools.py` | 原图片断言改为模型 `entity_ref/evidence_id`；本机原证据断言沿用 |

`NoteImageReader`、`NoteSearch.read_note_image()`、模型配置和 `TRAVEL_SYSTEM_PROMPT` 均未修改；系统提示现有按需读图、引用图片 ID 的规则没有旧字段冲突。`read_note_image/read_evidence` 工具描述同步了内容唯一位置、图片身份、整份回读和单证据读取范围。

## 夹具边界

现行 v0.1 无 `tool_fixtures` 字段。`Fixtures.notes_query()` 是供应商输入，不能改成模型 Schema。v0.1 当前既没有 `imageList` 读图夹具，也没有注入 fake image reader，所以它本身不覆盖此次图片协议。

本次没有修改 v0.1 夹具、runner、FixedPlanner 或评分，没有搭建新评测体系。专用测试通过模拟 MCP 详情和本机 fake reader 走正式适配器生成工具结果；Harness 固定模型直接读取实际模型可见工具块决定读图、整份回读、单证据回读和候选发布。

## 实际定向验证

按用户要求未运行全库、回归评测或 v0.1 fixed/real 批次。实际执行：

1. `.venv/bin/python -m unittest discover -s tests -p 'test_read_note_image_protocol.py' -v`：10 项通过，最终 3.656 秒。覆盖单份描述与非位置映射、保留原图引用、未知身份不猜测、首次/幂等/整份/单证据/别名、旧检查点/metadata、过期活动证据与 snapshot、具体图片来源匹配、无图片 L2 卸载、活动图片直接证据 ID 到期后不会仅凭选中索引返回 available、会话/凭证环境拒绝、图号/供应商错误/超时/取消、句柄和结果分别到期、已选轻量来源不遮住完整来源、图片归档及短期到期后的版本快照读取。
2. `PYTHONPATH=tests .venv/bin/python -m unittest -v test_agent_tools.AgentToolTests.test_note_image_is_selected_after_detail_and_saved_as_evidence test_read_note_protocol.ReadNoteProjectionTests.test_legacy_slices_keep_total_original_offset_and_continuation`：2 项通过，2.650 秒。
3. 修改模块和专用测试通过 `py_compile`。

Harness 集成使用固定日期、模拟笔记 MCP、本机字符串 fake reader 与临时 SQLite：搜索 → 正文发现图 → 读图 → 整份回读 → 单证据回读 → 带图片证据发布候选。只调用 fake reader 一次；模型实际输入无图像 URL/token。另通过正式提交工具验证主方案和备选的完整图片来源归档。

同一合成夹具按 `json.dumps(ensure_ascii=False, separators=(',', ':'))` 的 UTF-8 字节计数：短描述回执由 709 变为 500 字节；1600 字符合成描述由 10167 变为 5229 字节，新回执均含 expiry 和关联 ID。它们不是实际 token、输入峰值、质量或端到端成本结果。

未请求真实识别模型或真实供应商，未运行浏览器或外部观测，未访问运行中业务数据库。未验证完整业务回归；未实施裁剪元信息扩展，不声称能恢复 reader 已丢弃的识别尾部。认证 HTTP 的路由与存储读取契约只作代码兼容核对，本次集成走 Harness。
