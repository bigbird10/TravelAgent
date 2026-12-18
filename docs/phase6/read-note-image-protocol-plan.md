# read_note_image 返回协议调整方案

记录日期：2026-12-14。编写者：方案agent。

状态：**核心已于 2026-12-15 实施**，见[实际实施、夹具边界与定向验证](read-note-image-protocol.md)。本文保留原设计依据及原验证计划；独立可选的 1600 字符裁剪元信息扩展未实施，未执行回归评测、真实读图或供应商请求。参考[read_note 原方案](read-note-protocol-plan.md)、[read_note 已实施行为](read-note-protocol.md)与[搜索模型投影](search-notes-protocol.md)。本次设计不调整最新会话状态，不增加阅读台账、候选池或摘要，不实施铁路方案。

## 1. 实施前现状

正式链路为 `read_note` 发现配图 → 服务端保存图片 URL 私有句柄 → `read_note_image(reference=image_reference, image_number=N)` → `NoteImageReader` 识别 → `NoteSearch` 标准化 → `DataToolHost` 保存完整标准化结果 → 返回模型。

- `NoteSearch.read_note_image()` 校验整数正图号、会话句柄和可读 URL。成功结果在 `image` 与 `evidence[].data` 同时放入 `note_id/title/image_number/description/content_basis`。工具宿主再分配证据 ID，保存后原样展开两份识别描述。[实现](../../travelagent/providers/insights.py)
- `NoteImageReader` 调用现有视觉模型，限制 `max_tokens=1200`，拼接文本块并移除原请求 URL，空文本视为不可用；最后返回前 1600 字符。这个上限与 `read_note` 的 1500 字符正文分页没有关系，当前未提供识别描述续页，也没有保存截断前的完整识别文本。[实现](../../travelagent/providers/note_images.py)
- 图片识别结果是历史资料，成功状态为 `historical`，`content_basis=image_model_extraction`。当前没有结构化“部分识别”或置信度判定；图片中看不清的内容由识别文本说明，不能由协议改造自行改成 `verified` 或保证 OCR 全量准确。
- `DataToolHost._data_result()` 当前仅对搜索和正文详情做专门投影，图片结果未去重，也未在正常回执公开 Store 中已有的 `expires_at`。[宿主](../../travelagent/tools.py)
- `read_evidence(result_reference)` 整份读图回读会继承双份描述；单证据 ID 回读返回该条完整来源。旧检查点图片结果没有去重投影。候选、行程或等待回执内嵌的图片证据也不满足当前正文详情的 `text/comments` 判断。[历史模型输入](../../travelagent/agent_context.py) · [正文投影判断](../../travelagent/note_context.py)
- 当前 L2 只卸载正文详情与其回读，不对图片描述做候选相关性卸载。来源匹配已支持 `entity_ref`、旧 `reference`、`data.note_id`，但图片的实体身份应保留具体图号，不能无条件回退成整篇笔记。[L2](../../travelagent/context_offload.py)

## 2. 建议模型协议

每次调用仍只读一张图。识别内容在 `data.image` 保留一份；轻量目录沿用 `read_note` 的 `{id, source, entity_ref, status}`。增加 `image.evidence_id` 明确这张图与目录的对应关系，顶层 `evidence_ids` 沿用现有契约。

### 改动前：完整合成回执

下列示例的 `scope`、`queried_at`、`result_reference` 是当前已有字段，不是本方案新增。ID、时间和内容全部为合成数据。

```json
{
  "status": "historical",
  "result_reference": "r_image_1",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "scope": {"reference":"image_handle_abc", "image_number":2},
  "data": {
    "image": {
      "note_id":"n1", "title":"上海一日游", "image_number":2,
      "description":"路线图标注：豫园到外滩，连线旁写着步行约30分钟。营业时间看不清。",
      "content_basis":"image_model_extraction"
    },
    "evidence": [{
      "id":"e2", "source":"xiaohongshu", "reference":"n1:image:2", "status":"historical",
      "queried_at":"2026-12-14T02:00:00+00:00",
      "data": {
        "note_id":"n1", "title":"上海一日游", "image_number":2,
        "description":"路线图标注：豫园到外滩，连线旁写着步行约30分钟。营业时间看不清。",
        "content_basis":"image_model_extraction"
      }
    }]
  },
  "evidence_ids":["e2"],
  "missing":[]
}
```

### 改动后：建议回执

```json
{
  "status": "historical",
  "result_reference": "r_image_1",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "expires_at": 1797818400,
  "scope": {"reference":"image_handle_abc", "image_number":2},
  "data": {
    "image": {
      "note_id":"n1", "title":"上海一日游", "image_number":2,
      "description":"路线图标注：豫园到外滩，连线旁写着步行约30分钟。营业时间看不清。",
      "content_basis":"image_model_extraction",
      "evidence_id":"e2"
    },
    "evidence":[{"id":"e2", "source":"xiaohongshu", "entity_ref":"n1:image:2", "status":"historical"}]
  },
  "evidence_ids":["e2"]
}
```

### 字段与引用分工

| 字段 | 建议与理由 |
| --- | --- |
| `image.note_id/title/image_number` | 保留在内容对象中，允许独立回读时识别所属笔记和原图号；图号为原配图序号，不重编号 |
| `image.description` | 保留现有识别文字一次，不摘要改写，不为了协议去重再次裁剪 |
| `image.content_basis` | 保留，说明文字来自模型读图；它不是外部事实核验结果，不改成“已核实” |
| `image.evidence_id` | 新增单条来源关联；由已保存证据映射，不生成第二个 ID |
| 轻量目录 `id/source/status` | 证据身份、来源和性质；与已经实施的正文详情目录一致，不再另加顶层 `source` 重复表达 |
| 轻量目录 `entity_ref` | 使用原证据外层 `reference` 的完整值，例如 `n1:image:2`，不能替换为单独 `n1`，否则同笔记不同图及正文混成一个实体 |
| 目录 `data/reference/queried_at` | 模型目录删除完整 `data`、旧字段名 `reference` 和逐条时间；原引用转为 `entity_ref`，时间在顶层提供；本机快照保留原值 |
| 顶层 `queried_at/expires_at` | 识别批次的原查询时间和原工具结果保存期限；不代表笔记发表时间、价格有效期或图片内容当前适用 |
| 顶层 `scope` | 原有调用条件，保留私有图片句柄及请求图号；与内容对象中的实际图号含义不同，不把返回约定伪装成输入 |
| 顶层 `result_reference` | 整份已保存识别结果的回读引用；不触发再次读图，也不是 URL 或图片句柄 |
| `evidence_ids` | 保留，用于候选、活动和费用的来源关联；证据 ID 可定向回读来源 |
| `missing/warnings` | 空数组在模型回执省略，有内容则保留，调用方按可选字段读取 |

`image_handle_abc` 是 `read_note.data.note.image_reference` 提供的服务端私有句柄，供 `read_note_image` 请求使用；`n1:image:2` 是来源实体原引用，供追溯使用；`r_image_1` 回读已经获得的识别文本；`e2` 将文本关联到候选和行程。这四者不可互换。

一张图可以包含多个地点或价格，但本次不把识别文字拆成事实条目、候选池或多个证据，不推断文字中每个数字都可直接进入已核实预算。

## 3. 失败、不完整内容与长度边界

### 保留现有状态，避免额外识别承诺

| 当前情形 | 建议处理 |
| --- | --- |
| 图号不是正整数，或该句柄没有指定图号的可读 URL | 保留 `invalid_arguments` 及现有 `missing`，不生成图片或证据 |
| 图片读取能力未配置，句柄不存在/到期/跨会话/凭证环境不符 | 沿用 `unavailable`，不向模型暴露真实 URL、凭证环境细节或供应商原始错误 |
| 视觉模型超时、鉴权失败、限流、连接失败 | 保持现有 `ProviderError.status` 与宿主超时、取消传播，不改成成功或自动切换来源 |
| 模型无可用文本 | 保持现有 `unavailable`，不生成虚假的空成功证据 |
| 有文本，但描述中指出字迹/连线看不清 | 保留该描述和 `historical`。当前字符串协议没有结构化完备性判断，不自行生成置信度或 `partial` |

失败例子（保持原状态，只提供实际缺失）：

```json
{
  "status":"timeout",
  "result_reference":"r_image_failed",
  "queried_at":"2026-12-14T02:00:00+00:00",
  "expires_at":1797818400,
  "scope":{"reference":"image_handle_abc", "image_number":2},
  "data":{},
  "evidence_ids":[],
  "missing":[{"category":"read_note_image", "status":"timeout"}]
}
```

`expires_at` 表示本机该回执可用的保存期限，不说明失败图片可识别。失败后重新发起请求是否实际调用供应商继续按现有幂等规则处理。

### 长度边界与独立可选的截断提示

本方案不引入图片描述分页，不套用正文 1500 字符自然切段、outline、评论采样、铁路新鲜度。现有视觉模型生成预算与识别文本 1600 字符上限保持不变，去重本身不改变识别模型、提示词或输出预算。

核心去重方案不修改 `NoteImageReader`。以下是**独立可选项，需在后续实施范围中明确选择**，不是本次核心方案默认改动：若需要截断提示，只增加可证明的本机截断元信息。`NoteImageReader` 在现有 1600 字符裁剪前，判断规范化文本是否确实超过上限；通过内部结构化结果或等价元信息传给 `NoteSearch`，在完整标准化结果保存已知标记，模型以顶层 warning 提示：

```json
{"category":"note_image", "code":"description_truncated_by_collector", "detail":"本机只保留了本次图片识别文字的前1600字符；当前结果不包含被截去的尾部。"}
```

- 不因结果恰好达到 1600 字符就判定截断。旧结果只有字符串时，截断状态未知，不能补写“完整”或“已截断”。内部结构调整需兼容现有字符串返回的模拟 reader；没有元信息时不猜测。
- 当前已丢弃的识别尾部不可能由 `read_evidence` 找回；不得提供虚假的 next_offset 或声称本机保存了截断前全文。本机“完整快照”指适配器标准化后的现有结果及其元信息，不是供应商原始整包或被截去文字。
- 本次不根据文本长度推断视觉模型因 token 预算停止。若未来单独使用响应的明确停止原因，应核实目标 SDK/模型实际语义后设计；本次不新增模型终止原因策略。
- 该 warning 不改变图片内容的 `historical` 性质，不自动触发重复读图。是否重新识别或改看别图由 Agent 根据缺口决定，不加固定工作流。

## 4. 本机保存、回读与有效期

1. 在现有 `finish_tool()` 保存完整标准化结果后，再生成轻量模型投影。不得把 SQLite 中的 `data.evidence[].data` 替换成索引，也不新增模型响应原始整包或外部缓存。
2. 首次成功、失败和同工具调用 ID 幂等重放共用图片投影；投影不得重新识别、重分配证据 ID、改写原时间或延长期限。无 `image` 的失败结果仍能保留原外壳。
3. `read_evidence(reference=r_image_1)` 回读整份结果时使用同一投影，描述只保留一次，内层 `queried_at/expires_at/result_reference` 仍指原读图结果。外层回读时间是本次本机读取时间，不能覆盖内层原识别时间。
4. 图片回读拒绝正文/评论 `section` 和 `offset`。重新读取既有回读别名时，应像正文/搜索一样定位原图片结果，避免嵌套不断增长，并让回读记录继承原到期时间；不得按回读时刻获得新的 7 天窗口。
5. 现有单证据 `read_evidence(reference=e2)` 可返回一份完整标准化图片来源，包含原 `reference=n1:image:2`、原时间和唯一一份 description。这条路径本就没有 `data.image` 副本，不应为了形式一致把可用内容删空；历史版本来源快照仍可读。它和整份结果的轻量目录是不同读取范围。
6. 原识别结果有效期沿用 Store 当前“完成时起 7 天”的口径，不无意改成私有图像句柄到期时间。句柄与结果是不同对象：图像句柄到期后可能不能再识别，但已经保存且未到期的识别文字仍可回读。回读别名不能延长原结果期限。
7. 认证 HTTP `/sessions/{session_id}/context/{reference}` 保持本机完整结果契约。候选页面通过 `candidate_note_sources` 按证据 ID 补原笔记 ID和标题，不能让模型轻量目录覆盖来源快照。现有查询已包含 `data.image`，原则上无需新表或迁移。
8. 单服务、多用户会话归属和凭证环境校验保持原样。URL 只在服务端私有句柄中保存并经现有公开 CDN 验证后送到已配置视觉模型；图像 URL、供应商 token、原始异常不进入模型工具回执或新评测报告。

## 5. 旧检查点、嵌入证据与 L2

- 增加图片专用的模型投影辅助函数（可在 `note_context.py` 或独立小模块中实现），识别 `data.image` 及嵌套 `data.result.data.image`。优先使用同条完整证据与 image 内容映射，不按列表位置猜图，不从原引用字符串中随意拆笔记 ID。
- 旧图片完整结果有 `reference` 和 `data.note_id/image_number`：目录 `entity_ref` 优先取原证据 `reference`；原引用缺失时，仅在图片身份字段明确存在时构造等价的图片实体引用，不能只用 `note_id`。未知字段不造假，历史存储不回写。
- 旧检查点模型工具块应在发送模型前投影，覆盖当前边界后及跨轮历史中的 `read_note_image`、整份图片 `read_evidence`；来自本机记录的原 result_reference/expiry 可补入，缺失时保留未知，不用当前时间补算。
- 还需核对候选、提交参数/回执、基准行程、版本回读和等待 metadata 中内嵌的图片证据。它们目前可能重新携带长 description。模型侧递归精简图片来源为轻量索引，保留证据 ID 和图片实体；`description` 只在显式图片结果或单证据定向回读时保留。现有仅检查 `"comments"` 的快捷判断必须兼容图片，不能让嵌入图片因没有 comments 而漏处理。注意显式单证据回读例外，避免误删这次主动请求的内容。
- `source_snapshots()`、行程来源补全、SQLite 与 HTTP 展示仍使用完整本机图片证据；应将“给模型的轻量目录”和“给宿主的完整来源”分开，不能全局改写当前公共 snapshot helper。
- `_unsourced_candidates` 与 L2 `_evidence_links` 应使图片新 `entity_ref` 匹配旧 `reference=n1:image:2`；证据 ID 仍为首选。`data.note_id` 是父笔记信息，不能把图 1、图 2 和正文视为同一条证据。对于只有旧数据字段的图片，必要时用 `note_id + image_number` 构造图片身份。
- 本次**不新增图片 L2 卸载策略**。现有 L2 只处理正文详情，继续保留这个范围；核对新图片来源索引不会让现有正文依赖保护失效，不因读过图就声称读过整篇正文，不自动把图片候选变为对正文的依赖。是否按父笔记保护正文属于另行业务/成本设计。
- `agent_context._project_tool_result` 已处理过期图片历史结果，接入新投影后应继续保留到期失效和调用配对，不使过期消息因精简而绕过判断。

## 6. 工具描述与系统提示词

`read_note_image` 的描述应增加：内容只在 `data.image`；用 `image.evidence_id` 或目录 `id` 引用来源；`entity_ref` 是具体图片原引用；整份识别文字用 result_reference 回读，不是再调用读图；有文字不表示完整或经过事实核实。保留按需单张读取和信息已够即停止的现有规则。

`read_evidence` 描述补明图片整份回读沿用轻量结构、图片不支持正文/评论分页；单证据回读仍可提供单条完整来源。参数不新增 URL、笔记 token 或任意外链。

当前 `TRAVEL_SYSTEM_PROMPT` 已要求按需读图、引用图片证据 ID，未依赖图片 `evidence[].data` 或 1600 字符具体值，建议保持不改。协议字段由工具描述维护；只有实施时发现明确冲突才作最小修正，不把整套 Schema 重复塞入系统提示词。视觉模型的图片读取 system/user 指令也不因去重而改变。

## 7. 评测夹具边界

现行 `evals/v01` 无 `tool_fixtures` 字段，旧备份 YAML 不参与其加载。[现行 fixtures](../../evals/v01/fixtures.py) 的 `notes_query()` 模拟笔记 MCP 的搜索/详情响应，供正式适配器消费；不能把这些供应商响应升级成模型投影 Schema。

另外，当前 v0.1 runner 构造的是 `NoteSearch(store, fixture.notes_query)`，没有注入 `image_reader`；详情夹具也不提供 `imageList`，没有图像识别的本机回放路径。因此现有 v0.1 通过不能证明读图协议已被覆盖。

建议分两步：

1. 实施时先新增专用协议测试：模拟 MCP 详情的合成 `imageList`，注入本机 fake image reader；fake 模拟内部 reader 的字符串或结构化识别结果，不直接注入最终工具回执。让正式 `NoteSearch → DataToolHost → 投影` 生成新结构。测试直接观察模型可见 `ToolResultBlock`。
2. 若之后决定将读图纳入 v0.1，再独立扩展合成笔记图片、按笔记/原图号匹配的识别器回放和 runner 注入点，以及实际读图/来源关联断言。固定与真实规划模式均使用本机 fake reader，不能在“固定旅行来源”评测中意外调用真实视觉服务。保持原正文案例的输入语义与评分，不为通过新 Schema 放宽业务要求。

已有 FixedPlanner 与评分读取本机完整结果的职责保持不变。若未来增加“直接注入模型回执”的测试夹具，只有该层应符合新 Schema。本方案不授权修改或运行整个评测体系。

## 8. 建议实施范围

| 文件/边界 | 建议改动 |
| --- | --- |
| `travelagent/note_context.py` 或图片投影小模块 | 图片结果、旧目录、嵌套回读与模型嵌入图片证据的专用投影；与正文分页分开 |
| `travelagent/tools.py` | 首次/重放、整份/单证据读取范围、原结果别名及 expiry；保留完整来源快照 helper |
| `travelagent/agent_context.py` | 新旧图片工具块与候选/行程/等待中的模型侧轻量目录，保留主动单证据回读例外 |
| `travelagent/providers/note_images.py`、`providers/insights.py` | 核心方案不修改；仅在独立选择截断提示扩展时，为可证实的1600字符裁剪增加内部元信息，不换模型、提示词、生成预算或识别规则 |
| `travelagent/context_offload.py` | 仅必要的图片实体来源匹配兼容，不新增图片卸载算法 |
| 工具说明、必要类型契约 | 引用分工、无图片分页；仅选择截断提示扩展时涉及可选警告与内部 reader 返回类型 |
| 定向测试与六期文档 | 证明模型投影和本机完整契约分别稳定；标明实际验证范围 |

`session.py`、HTTP、页面原则上只核对兼容；发现真实缺口再按必要调用链调整，不预先改存储或页面展示结构。不改 `search_notes/read_note/query_rail` 的既有业务行为。

## 9. 实施后的验证计划

以下为原验证计划，不代表本次全部执行；实际仅运行协议定向测试，详见[实施记录](read-note-image-protocol.md)：

1. 成功读取一张图：description 仅在模型 image 中出现一次；同笔记不同图有不同 entity_ref 和证据 ID；完整本机证据保留原引用、时间与标准化描述。
2. 单证据与整份回读分别验证；整份/别名/幂等重放不恢复重复载荷，不二次调用视觉模型，不延长原有效期；图片 section/offset 拒绝路径正确。
3. 旧检查点含完整双份描述、旧嵌套读图结果、候选/版本/等待内嵌图片时，模型投影精简且不修改存储；显式单证据回读仍有内容。
4. 关闭读图能力、不可读图号、跨会话、凭证环境变更、句柄到期、工具结果到期、空识别、超时、鉴权/限流、取消；失败不得生成成功证据或泄漏 URL/token。
5. 仅选择独立截断提示扩展时，验证已知裁剪与恰好1600字符、旧字符串 reader 的区分；含“看不清”的有效描述不被无根据改成 verified/partial；不承诺恢复未保存的尾部。
6. 来源校验、候选发布、行程保存与历史来源、HTTP/页面来源仍能从图片证据恢复笔记 ID/标题和原图号；模型使用图片 ID 不冒用正文来源。
7. L2 前后图片引用匹配兼容，原正文卸载与本轮主动回读保护不受破坏，不意外启用图片卸载。
8. 正常 Harness 或认证 HTTP + 固定日期 + 模拟 MCP 详情 + 本机 fake image reader + 临时 SQLite，固定规划模型实际消费模型可见工具块完成搜索、正文发现图、读图、回读、候选发布；检查调用次数及完整来源快照。
9. 同合成夹具记录首次/回读 JSON 大小、应用输入估算、工具调用次数；去掉重复描述不等于整体会话成本固定减半。不预先承诺 token 降幅。

按用户实施范围，本次未执行全库、v0.1固定/真实规划、回归评测、真实供应商或浏览器验证；不接触业务数据库、不作外部导出。
