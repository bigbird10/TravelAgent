# v0.1 回放与断言校准（2026-12-15）

本轮仅修改评测实现、专项测试和离线复判工具，未修改生产代码、系统提示词或环境配置，没有调用真实模型及供应商。儿童机票计价与酒店住期表述继续暂缓。

## 校准内容

- 非 rail 案按有界合成站点、旅行日期、人数、方向和窗口返回铁路参考报价；CORE-16 保留严格计划日期、班次与席别检查。品牌填在酒店 name 中仍拒绝。
- 景点、站点与合成接驳点返回稳定不同地址坐标；站名别名同实体同坐标。路线只接受同 fixture 会话已经实际返回的坐标，检查城市与 walking/transit 模式，返回生产 routes/evidence 结构。
- 单人金额不变时允许 group/per_person 等价，预算性质和多人口径仍严格。降级文本区分预算复述、来源成人单价与成人可复算小计，未知返程票价仍禁止捏造。没有足够语义证据的表达继续失败。
- 地点说明按有限规则归一化，错误 candidate_id、跨点混合、任意新实体仍失败。明确授权补点时按实际已读来源与候选核验，保留原选点，按逐日独立实体计数。包含活动使用 activity_id/parent_activity_id 且必须完全包含，独立重叠仍失败。
- 酒店候选仅允许匹配实际成功查询的同实体 rollinggo 证据；不能拿航班证据充当地点。CORE-05 提前查酒店的授权错误继续保留。
- 降级检查读取用户可见 waiting options，接受明确重新查询等下一步；泛泛“继续规划”不算可执行下一步。
- 所有原始 rule/pass/details 保留；失败追加 failure_role/caused_by，正常 runner 追加 root_cause_categories。根因类别按每案集合去重，属于诊断分组，不声称等于经人工确认的独立业务缺陷数。

## 原始 Trace 离线复判

命令：`.venv/bin/python -m evals.v01.rejudge .local/evals-v01/full-fixed.iHQXYa .local/evals-v01/calibration-offline-20261215-v5`。

[离线结果 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration-offline-20261215-v5/summary.json)。脚本使用旧 Trace 的实际工具返回、持久状态和等待点重构评分，不执行模型或工具，不用新 fixture 替换旧响应。原始批次未修改。

原批次38案：6 pass、14 quality_failure、18 replay_failure。旧6个通过案未保留 Trace，明确标记 not_rescored；32个失败案复判后 CORE-08、FAULT-04、FAULT-06 转 pass，11案仍 quality_failure，18案仍 replay_failure。因此可确认消除3案误判，不能声称新 fixture 已让旧运行成功。

18个旧 replay_failure 均需重新运行才能验证新版回放。CORE-16 错用采价日、FAULT-02/05 品牌 name 参数等为真实错误，重跑标记不代表归咎 fixture。错候选证据字段、错误候选身份、漏保存航班/住宿、漏确认必要金额、硬约束与活动冲突继续失败。缺保存版本导致的结构/预算、漏航班结构导致的时刻校验记录为 cascade，仍保留失败明细。

FAULT-08 的预算复述与2200元成人小计误判已消除，但原答复仅说“需要时可以继续规划”，缺少具体可执行下一步，degradation_explained 继续失败。这是校准后新增敏感性，不以变绿为目标。

## 验证与局限

固定模型全38案经 Harness 正常入口回归：38 pass（repeats=1，jobs=2）。[固定回归 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration-fixed-20261215-v2/summary.json)。酒店类别补充后定向 CORE-05 再验 pass（[结果](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration-fixed-core05-20261215-v2/CORE-05-r1.json)）；v01 专项21项全部通过，包含金额角色、降级动作、授权补点、归因及报价来源正反例。专项测试覆盖同会话坐标、错误坐标/城市/模式、非rail窗口、站点别名、错误日期人数、地点附注正反例、包含/真实重叠、同实体酒店来源。

全库执行 `.venv/bin/python -m unittest discover -s tests -v`：421 tests，2 failures、18 errors。失败集中在旧 agent_loop/harness、phase4_evaluation、evaluation_suites 和天气覆盖检查；未扩展到生产修复。与本轮 v01 专项分开报告。原始日志在 `/tmp/calibration-full-tests.log`，未把可能包含用户正文的失败长日志加入评测夹具。

离线复判不能恢复因旧回放失败未生成的后续模型决策，也不能推断阻断后的选择输入。没有真实模型、真实来源或浏览器验证，固定模型通过只验证评测调用链和合成世界可用性。断言为确定性规则，不使用网络 Judge。

补充复核：CORE-05 实际酒店引用来自 query_hotel_quote，已支持报价通过已查门店 ID 绑定同实体，grounded_candidates 现通过；tool_contract 与历史已阻断的 selection_binding 继续失败。无效父活动时刻已显式防护，避免 None 时间比较异常。规则手册已同步。
