# T04 · R01–R06 回归与首调统计

2026-12-17 · [实施清单](../tasks.md) · [规则归属 §7](../ownership.md) · [T03 基线及分项成本](../baseline-a/README.md) · [测试记录](tests.json)

**最值得先处理的是提交。** 真实模型 71 个尝试提交的用户轮里，31 轮第一次就保存成功，只有 30 轮还通过了引用检查。另有 6 轮按要求应该提交却没有调用。只看所有工具合计的 97.3% 首调有效率，会低估提交问题。

## 数据和范围

- v0.1.1 原 38 案，固定模型通过正式 Harness、隔离的内存 SQLite 和固定来源重新执行三轮。114 次均通过，逐案结果与 T03 相同，逐目标 CSV 与 T03 固定模型重算结果逐字节相同。
- 真实模型沿用 T03 的 114 份完整 Trace，按索引逐一核对报告、案例、轮次、模式与官方结果。新增规则只做离线诊断。本次没有重新请求真实模型，也没有重新计费或测量输入成本。T03 记录的 994 次模型 HTTP 响应均为 200。未联调真实供应商、浏览器或外部观测。
- T03 冻结的 70 个源文件和两组 466 个评测文件校验一致。未修改业务代码、系统指令、工具定义、v0.1.1 案例、官方评分或 T03 产物。新测试独立执行，保留空的 badcase_regression 子集。
- [固定模型汇总与逐案差异](fixed.json) · [真实模型逐案基准](real.json) · [固定模型逐目标](fixed-goals.csv) · [真实模型逐目标](real-goals.csv)。JSON 的 cases 键为案例和尝试编号，可关联 [T03 逐次成本](../baseline-a/attempts.csv)。原始轨迹仅在本机 [T04 目录](../../../.local/agent-rules/t04-20261217/) 和 [T03 目录](../../../.local/agent-rules/t03-A-20261217/)。

## 正式集结果

| 指标 | 固定模型复跑 | 真实模型原轨迹复算 |
|---|---:|---:|
| 官方通过 / 尝试 | 114/114 | 28/114 |
| 执行用户轮 / 阻断轮 | 198 / 0 | 194 / 4 |
| 工具调用 / 目标 / 同目标后续调用 | 729 / 729 / 0 | 1617 / 1536 / 81 |
| 首调参数与可核对引用均有效 | 729/729 | 1494/1536 |
| 首调无效后重试 / 首调无效 | 不适用 | 40/42 |
| 同轮有效修复 / 已重试的无效首调 | 不适用 | 38/40 |
| 必调缺失 / 有效必调项 | 0/453 | 7/437 |
| 发卡工具首调有效 | 84/84 | 83/84 |
| 提交首调有效 / 首次实际保存 | 81 / 81 | 30 / 31 |
| 首次实际保存率 | 81/81 | 31/71（43.7%） |
| 首次提交被拒后同轮保存 | 不适用 | 38/40（95%） |
| 保存成功轮 / 新版数 / 额外版本 | 81 / 81 / 0 | 69 / 71 / 2 |
| 工具超时 / 夹具未匹配调用 / 运行错误 | 12 / 0 / 0 | 15 / 25 / 3 |

真实模型原有 86 次未通过，含质量 64、回放 16、运行 3、场景阻断 2、工具协议 1。三次运行错误均为 CallLimitExceeded。超时包含故障注入，未匹配按回放调用计，场景阻断按整次结果计。固定模型新增失败为零。真实模型复用同一批样本，无独立的新旧模型差异结论。

### 逐案定位

| 现象 | 原始案例与定位 |
|---|---|
| 必调遗漏 | CORE-07 r3、CORE-13 r1/r3 第 2 轮，CORE-14 r1/r2、CORE-15 r2 第 1 轮漏提交。EDGE-03 r3 第 2 轮漏试算 |
| 同轮重复成功 | EDGE-07 r1 第 3 轮新增 v2、v3，EDGE-13 r2 第 2 轮新增 v1、v2。相同版本重放不重复计数 |
| 首调引用告警 | EDGE-05 r1 首次发卡。CORE-06 r2、CORE-07 r2、EDGE-11 r1/r3 首次提交。均为原有未通过样本 |
| 保存成功仍有引用告警 | CORE-06 r2 首次提交，EDGE-11 r1 修正后提交。提交参数中的部分 ID 未在此前结果中出现，需继续核实保存内容 |
| 原有质量问题 | 按尝试去重，已选与来源 37 次、结构 33 次、预算算术 14 次。同一次可命中多项，不能相加 |

提交共 141 次调用，70 次参数错误。首次被拒的 40 轮中有 38 轮后来保存，37 轮同时通过引用检查。加上一次修正发卡，合计 38 个目标有效修复。全目标修复覆盖为 38/42。首调有效与实际保存分别衡量参数质量和事务结果。整次案例的首次提交另见 T03，不能混用用户轮分母。

## 新增回归与已复用断言

[16 项 Harness 回归](../../../tests/test_agent_rule_regressions.py)沿用 CORE-02 的固定时钟、来源、账号及模型脚本。每项测试使用独立会话。[8 项诊断测试](../../../tests/test_agent_rule_metrics.py)使用合成的正反例。[补充判据](../../../evals/agent_rules/controls.py)只解释人工标注的适用条件。反例被识别即测试通过，不代表当前模型会主动规避该错误。

| 规则 | 新增测试入口与判断 | 复用及保留风险 |
|---|---|---|
| R01 · BC-005 | r01_approve、reject 在缺人数时先等偏好，决定后只问一次人数。pure_preference_then_travel_override 验证纯偏好不追问旅行、当前大床与账号双床并存。same_and_stale_after_recreate 核对同值无等待及旧修订冲突 | [账号测试](../../../tests/test_multi_user_sessions.py)覆盖确认期间并发更新、删除重建、跨账号与续跑重放。固定脚本验证上下文与写入，偏好选择仍由模型决定 |
| R02 · BC-001 | r02_merge 从两项偏好开始，新增、删除、清空，换城清站，人均改人数后总额从 300000 变为 450000 分，改金额得 30000 分并提示预算性质，非人民币清金额。r02_r03 验证候选等待恢复后追加要求保留人数 | 列表为整表替换。用每次工具返回的 request、issues 及末态核对，不凭最终答复推断 |
| R03 · BC-006 | r02_r03_reissue_and_stale、r03_delegation、r03_r04_source_wait 验证 A、B 的选择事件、补搜不重发、委托继续、来源失败等待，重发保留 ID 并新增 C，版本 1→2、selected 清空 | 旧版事件仍可进入 Harness，脚本发现版本不符后要求重确认，未提交。没有新增版本硬拦截。自然语言是否说明重选影响仍需评审 |
| R04 · BC-004、009 | r04_wrong_evidence_key_and_adjustment、empty_evidence_requires_opt_in_after_failure 及指标反例验证错误键、普通调整、来源等待、空证据显式授权和未核实标记。等待、无号或无新增版本都不计成功 | [来源失败、部分未授权](../../../tests/test_harness.py)及[提交转等待的精简回执](../../../tests/test_application_tool_protocol.py)、[停止推理](../../../tests/test_interaction_receipts.py)复用。替代来源旧断言仍失败，见下文 |
| R05 · BC-002、007 | r05_budget_boundaries 每组单独试算，再在另一用户轮直接提交，对照明细、已列下界、完整上界、回执与数据库。省略上界取确价，显式 null 保持未知。unknown 填下界仍被计入，全团 100 与人均 70 冲突时按全团折算为 50。已付未排除，另算独立，必要接驳未知。hard_cap 超限 1 分未保存 | 反例单列无依据却填金额、口径冲突、擅自另算、移除必要接驳。[既有试算测试](../../../tests/test_agent_itinerary.py)补足可选项、区间与硬上限 |
| R06 · BC-003 | r06_explicit、omitted、null_falls_back_to_latest 从 v1、v2 指定 v1 修订，实际父号依次为 1、1、2。目标调用显式传 1。read_only_compare 只读两版且版本列表不变 | [既有事务测试](../../../tests/test_agent_itinerary.py)覆盖非法父号回滚、同调用重放、修订继承锁定。诊断反例区分重放与同轮再次成功 |
| 历史证据和 Skill | history_is_not_current 标记旧笔记闭馆说法、缺发布日期挪用查询日、过期及已出发车次。skill_decision_boundaries 逐次模拟首次铁路漏载、切换航班后迟到和重复、历史查看误载、等待恢复和回退 | 统计器合成结果为命中 2、漏载 2、无关 2、重复 1、额外调用 1、回退 1。运行基线无加载器，skill 为 null。实际模型语义、注入时点、缓存及成本留待 T08/T09 |

## 统计口径和限制

[独立统计入口](../../../evals/agent_rules/metrics.py)不修改官方分数。每个案例尝试重新建立引用集合，每个用户轮重新划分目标。CSV 中 goal 为轮内序号，0 行只计必调与遗漏。空格表示该项不适用。

1. 提交、发卡、试算、需求更新各按每轮一个目标。铁路按方向、日期和站点，航班按路线与日期，酒店报价按门店与日期，地点按城市和名称，其他键见 KEYS，未特列的工具按全部参数。重复查同一目标计后续调用，不自动算纠错。此划分近似操作意图，改写目标键会拆组，同轮多个方案可能合组。
2. 首次有效要求 JSON Schema 通过、有返回且未报 invalid_arguments，并核对笔记句柄、酒店 ID、卡片来源及明示证据 ID。按 Trace 顺序查先前结果，无法证明同批模型可见性、引用内容适用性或所有私有句柄有效。原集没有无来源授权案例，空证据的授权分支单测。有效修复要求同目标后续有效且操作成功，提交须出现 submitted 和本轮新增版本号，发卡须进入 candidates 等待。工具超时或回放未匹配单列。
3. 必调以官方 required_tools 扣除复用与必要等待豁免，逐轮校对 tool_contract。阻断轮没有实际调用机会，单独保留。首调引用错误与参数拒绝可能重叠。提交后再次新增不同版本计为重复，回执无法对应新版本另计 unmatched_receipts。
4. 后续实验以相同模式的 JSON 作为 --baseline，逐案、逐尝试记录 pass、existing、new、resolved 及新增和消失的失败规则。真实模型同轮次配对仅供定位，需同时对照三轮分布。新增告警和原有失败分开看。

## 全库与专项验证

[新增专项](../../../.local/agent-rules/t04-20261217/target.log) 24/24 通过，[v0.1.1 专项](../../../.local/agent-rules/t04-20261217/v01.log) 35/35 通过。[全库](../../../.local/agent-rules/t04-20261217/final-tests.log)运行 514 项，无跳过，2 项失败、18 项错误。按名称和子测试参数逐条与 T03 的 490 项核对，新增 0，消失 0。错误包括旧案例缺失 15 条、天气字段 2 条、调用上限 1 条。失败为长文本保留及 BC-004 替代来源等待。后者对应 test_bc004_alternate_source_requires_a_saved_reference，仍需单列跟踪。本次未恢复旧集或更改原断言。

## 复跑

在项目根目录使用现有虚拟环境，统计脚本依赖 jsonschema。输出到新目录。将 A 指向留存的 T03 完整数据，只有汇总文件时无法还原调用顺序。

```sh
A=.local/agent-rules/t03-A-20261217
D=$(mktemp -d)
.venv/bin/python -m unittest discover -s tests -p 'test_agent_rule*.py' -v
.venv/bin/python -m unittest discover -s tests -p 'test_evaluation_v01*.py' -v
.venv/bin/python -B -m evals.v01 --model fixed --jobs 4 --repeats 3 --trace-retention all --output "$D/fixed"
.venv/bin/python -m evals.agent_rules.metrics "$A/fixed" "$D/archive"
.venv/bin/python -m evals.agent_rules.metrics "$A/real" "$D/archive"
.venv/bin/python -m evals.agent_rules.metrics "$D/fixed" "$D/results" --baseline "$D/archive/fixed.json"
.venv/bin/python -m unittest discover -s tests -v
```
