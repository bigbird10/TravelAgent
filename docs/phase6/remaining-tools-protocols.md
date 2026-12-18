# 剩余工具模型协议分批实施


## 第1批：地点、天气和证据回读（2026-12-15）

已实施 resolve_place、query_weather、read_evidence。第2批 read_itinerary_version/update_trip_request/submit_itinerary 已实施（见下）；第3批 calculate_budget/remember_preference/update_preference/forget_preference 尚未实施；query_rail 独立方案不在本次10工具中。

- `structured_context.py` 复用现有投影入口，地点按完整业务内容唯一关联保存证据，转入实际 candidate_id 和 evidence_id；完整坐标、地址、行政区及 ambiguous/partial/unknown 保留。天气按原始 cast 及逐日来源字段唯一匹配，保留所有实际天气附加字段、温度类型和 pending_update，逐日重复来源改为 evidence_id。缺ID或歧义保留原内容并提示，不按数组位置猜配。
- 数据工具仍先保存完整结果，再投影；历史消息、幂等重放、整份/别名回读共用现有入口。单证据回读不删完整 data，原有效期和版本 snapshot 不续期。`read_evidence` 的 data.status/data.reference 仅在模型副本与外层严格同值时删除，host 控制对象及 SQLite 原记录保留，回读时间与原查询时间分别保存。
- `suggestion.py` 将地点/天气纳入已有可信来源补全；采用天气 evidence_ids 时仅从同日可信证据补回 source/reference/queried_at，保留既有行程展示契约，不猜测来源时间、单位或预报。工具说明同步ID与包装语义。SDK metadata 仍从完整回执提取。

实际验证（本机模拟来源、正式适配器、临时 SQLite，未访问业务库）：

1. `.venv/bin/python -m unittest discover -s tests -p test_remaining_tools_protocol.py -v`：4项通过，日志 `/tmp/travelagent-batch1-tests.log`。覆盖首次/重放/历史、整份/单证据/别名/跨会话、地点歧义与详情失败、实际坐标进入路线供应商、天气日期去重/部分与全缺/附加字段/类型保留、冲突保守保留、可信提交及过期后snapshot。Harness固定模型读取实际SDK正文，确认天气投影和回读包装可消费。
2. `.venv/bin/python -m unittest discover -s tests -p test_structured_tool_protocol.py -v`：14项通过，日志 `/tmp/travelagent-structured-regression.log`。原固定模型测试的证据收集只遍历本案例已调用的结构工具，避免工具集合扩展后误要求本案例调用全部工具。

首轮专项测试中测试构造参数/历史当前消息ID错误已修正；导入既有测试类导致额外发现8项，其中既有固定模型对工具集合的假设暴露失败，已改为按本案例已调用集合取证并完成上述14项回归。没有修改评测夹具、运行全量回归或v01批次，没有真实模型、真实供应商、浏览器验证；不据此宣称真实规划质量或token成本收益。HTTP展示通过既有完整版本契约保持，未单独跑HTTP/浏览器专项。公共交接留待最后一批统一收尾。


## 第2批：历史版本、需求合并及提交（2026-12-15）

已实施 read_itinerary_version、update_trip_request、submit_itinerary 的模型边界投影。新增 `application_context.py`，由 Toolkit 内容序列化与历史消息投影共用；host 返回、SQLite、用户事件、ToolCall.input、SDK metadata 保留原对象。

- 历史版本仅删除与外层同值的 data.status；scope、number、parent、section、版本索引、完整活动/预算/天气等业务内容保留。整版来源目录沿用既有笔记/图片/结构工具投影，lodging_quotes 仍保留业务报价；未知自定义来源不强制精简，原版本不改写。工具说明补充来源ID与历史快照语义。
- 需求合并仅在模型副本令 scope={}，实际 data.request/issues 全保留。合并、预算换算、事务、原 patch 审计和幂等不变；工具说明明确回执是实际合并结果。
- 提交成功结构无需改造，沿用 number/parent/budget 及旧成功 scope.result 清理，未增加行程回显。非法参数仍返回 field/expected/detail。已存在来源问题等待优先时，以真实 payload 为正文并缩短 waiting，metadata.waiting 仍完整，不产生版本；其他等待或偏好冲突仍按原分支返回，未绕过业务确认。

实际验证（固定本机输入、临时 SQLite，无业务库访问）：

1. `test_application_tool_protocol.py`：3项通过，日志 `/tmp/travelagent-batch2-tests.log`。通过正式 Toolkit 验证合并旧条件/原patch/重放不增长revision/历史原调用保留，版本索引/整版及days-budget-weather分段/报价及完整来源持久保留/错误版本和section/非法提交不生成版本，以及提交来源等待的短正文、完整metadata与历史投影。
2. `test_interaction_receipts.py`：6项通过，日志 `/tmp/travelagent-batch2-interaction.log`；`test_agent_itinerary.py`：14项通过，日志 `/tmp/travelagent-batch2-itinerary.log`。
3. 第1批 `test_remaining_tools_protocol.py`：4项通过，日志 `/tmp/travelagent-batch2-base.log`，包括既有Harness固定模型消费实际SDK天气/回读正文。

以上均以 `.venv/bin/python -m unittest discover -s tests -p <文件名> -v` 运行，共27项通过。未运行全量回归、v01批次、真实模型/供应商或浏览器验证；未改评测夹具、版本存储、HTTP展示结构或公共交接。第3批及公共交接待后续指派。


## 第3批：预算及账号偏好（2026-12-15）

本批4工具已完成核对，按综合方案维持原结构：`calculate_budget` 的完整必要费用/已列费用、全团/人均、上下界、null、未知必要费用和可选/预算外小计不能按同值删除；三个偏好工具的完整 old_value/new_value/expected_revision/resume_trip 确认载荷保留，不按问题短waiting投影，不自动写账号。没有为统一外形或凑数量改业务Schema，也未专门删除空 missing。

本批唯一生产代码修正是 `application_context.py` 将需求scope精简限制到 `status=updated`，错误回执原参数保留；新增对应断言。新增三偏好工具通过真实 MultiUserStore、账号和 Toolkit 的专项，确认正文waiting与SDK metadata均为完整实际提议，原文/revision冲突、已处理proposal不重建、提议期间账号值不变；同时覆盖remember/forget不凭空添加resume_trip，update显式续跑标志保留。

实际验证：

- `.venv/bin/python -m unittest discover -s tests -p test_application_tool_protocol.py -v`：5项通过；日志 `/tmp/travelagent-batch3-protocol.log`。
- `PYTHONPATH=tests .venv/bin/python -m unittest -v` 定向执行 `test_agent_itinerary.ItineraryTests` 的 `test_harbin_budget_preview_and_submission_share_final_item_arithmetic`、`test_budget_errors_and_hard_limit_are_visible_without_saving_a_version`、`test_sdk_budget_preview_and_final_reply_use_tool_results`：3项通过；日志 `/tmp/travelagent-batch3-budget.log`。覆盖未知必要项、完整/已列与可选/预算外、区间、人均取整、硬上限、非法字段及实际SDK预算回执。
- 同命令定向执行 `test_multi_user_sessions.MultiUserSessionTests` 的 `test_chat_preference_tools_confirm_update_and_forget`、`test_approved_preference_conflicts_with_newer_settings_edit`、`test_mixed_preference_decisions_resume_the_trip_and_replay_once`、`test_failed_trip_continuation_reuses_preference_receipt_without_writing_again`、`test_preference_revisions_reject_stale_edits_even_after_delete_and_recreate`：5项通过；日志 `/tmp/travelagent-batch3-preference.log`。通过本机认证HTTP与Harness验证本人approve/reject、跨账号拒绝、revision变化、混合任务续跑及失败恢复不重复写入。

本批13项通过。均使用临时SQLite和模拟来源/固定模型；未访问业务库，未运行全量回归、v01批次、真实模型/供应商或浏览器。没有改变评测夹具，亦不宣称实际输入成本或真实规划质量改善。

## 三批完成范围

| 批次 | 工具 | 最终处理 |
| --- | --- | --- |
| 1 | resolve_place | 地点卡片/证据去重，完整地址坐标与候选关联保留 |
| 1 | query_weather | 逐日事实/证据去重，可信ID补回行程来源 |
| 1 | read_evidence | 模型侧同值包装精简，整份沿用各工具投影，单证据完整 |
| 2 | read_itinerary_version | 同值status精简和来源目录轻量化，业务内容/版本链保留 |
| 2 | update_trip_request | 成功模型回执去patch回显，完整实际request/issues保留 |
| 2 | submit_itinerary | 成功结构维持；兼容来源等待正文与完整metadata |
| 3 | calculate_budget | 维持现有汇总结构，定向确认预算语义和错误 |
| 3 | remember_preference | 维持完整人工确认提议 |
| 3 | update_preference | 维持完整人工确认提议及精确原文/revision |
| 3 | forget_preference | 维持完整人工确认提议及精确目标 |

三批按3、3、4完成10工具核对，实施范围与无需改动项分别记录。`query_rail` 后续独立实施已完成，见[铁路实施](query-rail-protocol.md)；可选读图裁剪提示、L1显式缓存及更深业务内容压缩不在本次范围。公共交接、任务和架构已同步本最终范围。
