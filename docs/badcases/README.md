# TravelAgent 坏例登记与评测

每条用户反馈对应一个坏例编号和一份记录。记录链接到可运行的评测、修复前后报告及当时的方案决定。收到反馈后先排查、登记和建立评测，用户指定解决范围后再修改相应的产品行为。

## 处理流程

1. **核对实况。** 从本机 SQLite 只读检查相应事件、工具结果和保存版本。记录用户要求、触发条件、实际表现、预期表现和已确认原因。推测、环境限制和未核实的信息写明依据。
2. **建立评测。** 用合成用户事件和供应商响应保留触发问题的条件，走认证 HTTP 或 Harness 正常入口。检查行程质量时，以保存后的行程及当轮业务状态为依据。按需参考回复和工具顺序。涉及会话私有资料时，只将脱敏后的结构和条件写入夹具。
3. **保存修复前结果。** 记录案例版本、固定模型或真实模型、报告路径和可运行命令。固定模型可用于复现坏行为并验证评分。评测夹具没匹配、模型服务错误和目标质量失败各按报告分类。暂时无法复现时记录限制及还需要的输入。
4. **按指令修复和复跑。** 在记录中保留方案和取舍。复跑目标坏例及相关对照组，保存各次原始报告。验证结果和遗留问题记入同一条坏例，再更新索引状态。

新增坏例可沿用[单例记录格式](BC-001-ningbo-daily-attraction-gap.md)。索引记录主问题、状态和评测入口。一个业务问题可关联多个正常与异常场景，历史修复前报告继续作为对照。

## 坏例索引

| 编号 | 问题 | 状态 | 评测案例 |
|---|---|---|---|
| [BC-001](BC-001-ningbo-daily-attraction-gap.md) | 宁波新增每日景点数量要求后，保存的行程首尾日景点不足 | 已调整提示词，真实模型复跑通过，仍有失败样本 | `ningbo-daily-attraction-gap` |
| [BC-002](BC-002-yanji-hotel-empty-rates.md) | 延吉酒店详情返回空报价，预算缺价 | 已复现，备源待比测 | Harness `test_bc002_rollinggo_empty_rate_response_leaves_lodging_quote_unknown` |
| [BC-003](BC-003-zigong-context-limit.md) | 自贡比较请求中重复装载基准行程并超过输入上限 | 已修复并离线复现 | Harness `test_legacy_checkpoint_projects_history_and_reads_older_itinerary_on_demand`、`history-compare` |
| [BC-004](BC-004-harbin-source-fallback.md) | 哈尔滨在笔记搜索失败后发布无来源候选，失败说明未出现在候选页 | 来源失败处理已修复，固定模型复跑 | Harness `-k bc004` |
| [BC-005](BC-005-zhoushan-preference-stops-intake.md) | 舟山混合请求确认长期偏好后，旅行规划停在系统回执 | 已修复，固定与真实模型回放通过 | `zhoushan-preference-stops-intake` |
| [BC-006](BC-006-nanning-multiday-note-discovery.md) | 南宁多日检索覆盖不足，组合线路被发布为单张景点卡 | 已调整多日检索与候选发布说明，保留两组回归 | `nanning-multiday-discovery`、`nanning-candidate-granularity`、Harness `-k bc006` |
| [BC-007](BC-007-nanning-meals-and-lodging.md) | 南宁餐饮未入逐日行程，住宿只有待核实建议 | 酒店搜索及同名核验已修复，选店、双床查价和保存回放通过；餐饮待处理 | `nanning-hotel-branch-quote` |
| [BC-008](BC-008-nanning-flight-status-omitted.md) | 南宁五组航班查询没有逐段保留状态 | 工具查询和降级通过，版内五组状态和参考价留存有固定失败基线，待修复 | `nanning-group-flight-status` |

| 新增记录 | 状态 | 现行评测映射 |
|---|---|---|
| [BC-009](BC-009-candidate-evidence-field.md) 候选来源误用 evidence_id | 已修复；固定与真实受控纠错闭环，详见记录 | `evals/v01` CORE-01 / CORE-03 / grounded_candidates |
| [BC-010](BC-010-after-save-followup.md) 保存后仍要求确认下一步 | 已复核，T08H 独立观察，未修复 | `evals.agent_rules.reply_checks` 的追问对照 |
| [BC-011](BC-011-group-budget-reply.md) 全团目标在回复中放大十倍 | 已接入同版金额校验，原错例回放纠正，新样本未复现 | `evals.agent_rules.reply_checks` 的金额对照 |

## 评测集

日常守护使用 [badcase_regression](../../evals/README.md#子集与触发条件)。修改 Prompt 时运行 `--trigger prompt`，更换底座模型时运行 `--trigger model`。新增已修复问题的案例在 [suites.py](../../evals/suites.py) 登记到 `badcase_regression`。已知失败的固定复现保留独立入口。

BC-001 有三个可运行的正向变体，[A 澄清冲突](../../evals/cases/BC-001-A.json)、[B 定向补搜](../../evals/cases/BC-001-B.json)和 [C 同义约束下的中间日缺口](../../evals/cases/BC-001-C.json)。三者检查保存后的逐日景点、补搜证据和新增活动的时段，A 还检查澄清发生在首次保存之前。

历史复跑入口继续保留。

| 集合 | 内容 | 入口 |
|---|---|---|
| 坏例评测 | 已登记的坏例，可独立运行整个集合或按案例选择 | `--badcases` 或 `--case <ID>` |
| 四期常规评测 | 24 个案例和固定来源 | `--all` |
| 四期历史基线 | 原 12 个案例阵容及长会话重复运行 | `--model real --baseline` |

从仓库根目录运行，输出目录每次取新值。固定模型的坏行为复现允许退出码 1，逐案报告会保留失败规则。真实模型配固定来源用于观察当前 Agent 的实际决策。

```bash
.venv/bin/python -B -m scripts.evaluate_phase4 --model fixed --badcases --output .local/badcases/fixed-run
.venv/bin/python -B -m scripts.evaluate_phase4 --model real --case ningbo-daily-attraction-gap --output .local/badcases/bc-001-real-run
```

[评测入口](../../scripts/evaluate_phase4.py) · [四期验收方案](../phase4/acceptance.md)
