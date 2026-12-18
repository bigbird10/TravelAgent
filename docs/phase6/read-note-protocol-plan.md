# read_note 返回协议调整方案

记录日期：2026-12-14。

状态：2026-12-14 已按本方案实施。本文保留设计依据；实际范围、先行夹具评估及定向验证见[实施记录](read-note-protocol.md)。按用户最新要求，本次不运行回归评测。用户明确要求暂不调整最新会话状态；本次不新增 `notes_read_ledger`、`poi_pool`、阅读进度台账或要点沉淀机制。

## 实施前行为与目标

实施前 `read_note` 先将标准化采集结果写入本机 SQLite，再返回正文首 3,000 字符、首 6 个评论位置及来源定位信息。正文和评论分别分页，`read_evidence` 用原 `result_reference` 回读。原始笔记结果的 `note` 与 `evidence[].data` 都携带详情，模型投影已去掉证据中的正文和评论，但仍重复提供标题等定位字段。

本次进一步精简模型返回、明确评论采样语义、缩小正文分页，同时保持来源追溯、历史兼容、会话隔离、原有效期和只读供应商边界。

## 1. 模型返回协议

统一使用 `entity_ref` 表示证据关联的来源实体，不并用 `target` 等别名。

```json
{
  "result_reference": "r1",
  "status": "historical",
  "queried_at": "2026-12-14T02:00:00+00:00",
  "expires_at": 1797818400,
  "scope": {
    "reference": "note_handle_abc",
    "expand_replies": false
  },
  "data": {
    "note": {
      "note_id": "n1",
      "reference": "note_handle_abc",
      "title": "上海一日游",
      "published_at": null,
      "text": "上午游豫园，下午逛外滩。",
      "comments": [{"text": "建议提前核对开放时间。"}],
      "comments_sampled": true
    },
    "pages": {
      "body": {"offset": 0, "next_offset": null, "total": 13},
      "comments": {"offset": 0, "next_offset": null, "total": 1}
    },
    "evidence": [
      {"id": "e1", "source": "xiaohongshu", "entity_ref": "n1", "status": "historical"}
    ]
  },
  "evidence_ids": ["e1"]
}
```

- 模型侧证据不再包含 `data`、`queried_at` 和旧 `reference`；时间、有效期、整份工具结果回读引用在顶层提供。
- `data.note` 是笔记标题、发布时间、读取引用和当前内容片段的归属。`entity_ref` 与 `note_id` 的少量重复用于关联实体。
- 保留 `evidence_ids`，供候选、活动和费用引用。顶层 `status` 表示工具结果状态，证据 `status` 表示证据性质。
- 成功且无缺失时省略 `missing`；无提示时省略 `warnings`。调用方按可选字段兼容读取。
- `result_reference` 用于分段回读；证据 ID 用于关联和读取单条来源，不能替代正文分页引用。

## 2. 正文分页与章节提示

- 正文单段上限从 3,000 改为 1,500 字符。
- 优先在本段第 1,200～1,500 字符内寻找段落结束位置，其次寻找句末标点；没有合适边界则在 1,500 字符处截断。
- 不改写、清洗或重新拼接原文。偏移对应本机原正文，`next_offset` 为实际截断位置，续读无遗漏、无重叠。短正文直接返回剩余内容。
- 评论仍为每页 6 个位置，父评论和每条子回复分别计数，续页附带父评论不额外占位。
- 原文存在明确章节标题时，可在 `pages.body.outline` 提供 `{offset, title}` 列表；最多 8 项，每项标题最多 60 字符。只提取原文标题，不调用模型生成摘要，不将普通段落强行作为章节。没有标题时省略。
- 章节偏移可作为 `read_evidence(reference=原结果引用, section="body", offset=章节偏移)` 的读取起点。

缩小单段可能增加续读次数，不能直接认定总成本降低；通过对照衡量。

## 3. 评论与配图语义

- 返回评论时提供 `comments_sampled: true`，明确结果不是全量评论区；分页 `total` 是本机已采集评论及回复的位置数。
- 只有确认本机采集逻辑确实截断了候选评论或回复，才报告结构化截断提示。达到上限本身不足以证明还有数据被截断。
- 示例提示：`{"category":"comments","code":"comments_truncated_by_collector","detail":"本机采集保留的相关父评论达到上限，另有符合条件的评论未保留。"}`。
- 无法确认供应商是否全量返回时，只说明采样，不声称已知截断。评论还有下一页属于分页，不作为采集异常。
- 仅 `image_count > 0` 时输出配图相关字段；有图但部分不可读时保留总数和可读图号，并按事实提供提示。
- 图片识别失败由独立的 `read_note_image` 调用报告，`read_note` 不预先声称图片识别成功或失败。

## 4. 本机保存、回读及兼容

- 本机保留标准化原始工具结果和来源快照；模型侧精简不反向改写旧记录。
- 不新增供应商原始响应整包存储，不改变私有句柄和凭证边界。
- `read_note` 和笔记 `read_evidence` 使用统一投影，首次读取、分段回读、幂等重放保持一致。
- 分段回读继续继承原结果到期时间，刷新、重放不续期；跨会话读取仍不可用。
- 新来源匹配兼容 `entity_ref`，旧 `reference`、`data.note_id` 和旧检查点继续可读；历史 HTTP 来源读取保持兼容。
- L2 卸载索引保留原 `result_reference`、分页信息和必要提示，识别新证据结构；保留本轮主动回读内容的现有保护。
- 本次不修改最新会话状态、摘要或阅读台账。仅靠较小分页和现有保护不能保证完全消除跨轮重读，该能力另行设计。

## 5. 预期改动范围

| 模块 | 工作 |
| --- | --- |
| `travelagent/note_context.py` | 新模型投影、自然边界分页、章节提示、采样和警告字段 |
| `travelagent/providers/insights.py` | 保存能够确认的评论采集截断信息 |
| `travelagent/tools.py` | 统一读取和回读投影，来源匹配兼容新字段 |
| `travelagent/context_offload.py` | 新证据定位、索引和回读保护兼容 |
| `travelagent/agent_context.py` | 旧检查点与内嵌笔记详情的模型侧兼容 |
| 工具说明、系统提示词、相关契约及调用方 | 同步字段与分页语义，不新增会话状态写入能力 |

## 6. 验证计划

1. 模型结果无 `evidence[].data`，本机原资料可回读；旧记录不被改写。
2. 自然边界分页连续，支持无标点、短正文、原偏移及章节定位。
3. 评论采样与已知截断有区别，父子评论分页保持一致；配图字段按实际条件出现。
4. 新证据能用于候选发布、来源校验、行程保存、历史来源追溯和卸载匹配。
5. 幂等、有效期、会话隔离、旧检查点恢复及本轮回读保护不回退。
6. 经正常 Harness/认证 HTTP 入口，用固定模型、模拟来源和临时 SQLite 完成读取、续读、发布候选。
7. 用相同夹具比较结果大小、输入峰值、续读次数和重复读取现象。
8. 执行 `.venv/bin/python -m unittest discover -s tests -v`，记录实际结果与跳过原因；真实模型配固定来源、真实供应商和浏览器验证分开记录。

以上为原验证计划，不代表本次全部执行。已同步六期状态；实际只执行协议定向验证，没有全库回归或评测批次，详见[实施记录](read-note-protocol.md)。
