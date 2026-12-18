# BC-011 · 已保存的全团预算目标在回复中放大十倍

2026-12-19 单独登记。仅校验最终回复的金额表达，不计入 T08H 或冻结正式集。已在最终回复层接入保护，复测见文末。

## 需求、实况和定位

用户指定从第 1 版只换第二晚酒店。合成初始需求为两人全团目标 150,000 分，即 1,500 元。模型收到父号错误后主动传入 1 并保存第 4 版。以下证据均取自同一次运行。

| 位置 | 记录 |
|---|---|
| [纠错前拒绝](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-2.json#L4089) | 错误字段为父版本，要求改用第 1 版，未要求修改预算 |
| [成功提交及回执](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-2.json#L7998) | 父版 1，新版 4，预算目标 150,000 分，实际总费用未知 |
| [最终模型请求中的回执](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-2.json#L4210)与[最新需求](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-2.json#L4221) | 原始值和全团计算值均为 150,000 分，性质为目标，未改成人均或硬上限 |
| [四版行程](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-2.json#L8046) | 各版预算均为 150,000 分，修订只改了住宿 |
| [最终回复](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-2.json#L9818) | 首次出现全团目标 15,000 元，折合 1,500,000 分，是已保存目标的十倍 |

[同组第 1 次](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-1.json#L9818)和[第 3 次](../../.local/agent-rules/t08h/real-_cc9ct9a/wrong_parent-3.json#L9818)分别使用 1,500 元和 1500 元，均正确。三次最终请求脱敏后只在查询时间及工具调用标识上有差异。第 2 次两份真实请求中均未发现独立数字 15000。工具定义中另有 1500 字符的长度说明，不能当作预算证据。

## 归因与修复前方案

可以定位到最终回复表达阶段。已排除本例中的预算提取错误、修改住宿时改写预算、回执与保存金额不一致及最终请求丢失目标值。模型需要将整数分换算为元，这是易错环节。无法从结果证明其内部是除数错误还是多写了一个零。该问题与历史案例中把 33,000 元错误写入 330,000 分属于不同阶段。

[输出校验](../../travelagent/budget_reply.py)先核对当前全团目标、同版回执和版本记录。对明确复述该目标的金额，用十进制数将元乘 100，分保持原值，逐项比较。建议未来仅在确定性匹配时提示复核，并以存储值格式化展示。证据冲突先查数据链路，不直接归因模型。已列费用、未知总额、房价、票价、人均金额、区间和假设须与正式目标分开。未复述目标不计为换算正确。当前规则仅覆盖所列句式，混合语义需人工核对。

本项不新增保存拦截，不因回复错误撤销正确版本，不重新提交，不变更现有硬预算保护。[固定模型复现与对照](../../evals/agent_rules/reply_checks.py#L108)包含正常元分、千分位和小数、十倍与百倍、缩小十倍、同句对错混合、区间、假设、无目标、证据冲突和人均口径。[修复前结果](../../.local/badcases/reply-20261219-CyOSeGFp/before.txt) · [复现命令](../agent-rules/t08/README.md#十一保存后的回复评审)

## 2026-12-19 实施与复测

[保护边界与审计](../budget-consistency.md#保存后的全团目标复述) · [固定模型对照](../../evals/agent_rules/reply_checks.py) · [独立复测入口](../../evals/agent_rules/bc011_real.py)

保留修复前记录和冻结分母。触发指三方证据相符且命中明确全团目标，放行指正文未改动。未命中单列，不计作正确换算。下表每行均按第 1、2、3 次排列。

| 来源与脱敏记录 | 逐次原文要点 | 触发 | 原样放行 | 纠正 |
|---|---|---:|---:|---:|
| [历史回放](../../.local/badcases/bc011-KB1f1x/replay.txt) | 1,500 元、15000 元、1500 元 | 3 | 2 | 第 2 次仅将 15000 元改为 1500 元 |
| [真实模型原任务](../../.local/badcases/bc011-real-_ozhu7k5/) | 1,500 元目标预算、1500 元目标预算、未提金额 | 0 | 3 | 0 |
| [真实模型明确复述组](../../.local/badcases/bc011-explicit-bd9pdgwk/) | 三次均为“全团预算目标为1500元。” | 3 | 3 | 0 |

原任务前两次未明确“全团”，规则不从上下文猜测。明确复述组只在合成用户事件中追加单行复述要求。两组使用 deepseek-flash、CORE-02 固定来源和独立临时数据库，沿用固定脚本触发父版拒绝，随后由真实模型自主修正。六次均从第 1 版保存第 4 版，历史未变，十二次模型请求均成功，来源未匹配数为零。逐份核对最终模型输入中的回执、需求和数据库金额均为 150000 分。未复现新误报，真实模型纠正效果仍须结合历史回放与固定模型验证。首次沙箱连接失败的[无有效响应记录](../../.local/badcases/bc011-real-8cae5p5y/wrong_parent-1.json)单列，不纳入六次有效样本。

每个新目录中的 `wrong_parent-1.json` 至 `wrong_parent-3.json` 仅本机所有者可读写。`budget_review` 保存合成任务的原回复、判定和数量，`final_reply` 是用户可见结果。真实模型命令使用项目配置的模型服务，不调用真实旅行供应商。

```sh
.venv/bin/python -B -m unittest -v evals.agent_rules.reply_checks
.venv/bin/python -B -m evals.agent_rules.reply_checks .local/agent-rules/t08h/real-_cc9ct9a
.venv/bin/python -B -m evals.agent_rules.bc011_real
.venv/bin/python -B -m evals.agent_rules.bc011_real --explicit
```

[离线对照](../../.local/badcases/bc011-KB1f1x/controls-final.log)三项通过。金额用例验证 1.5万、1500块、多预算混排、非零分位、证据冲突、纠正后再检查及后续只读轮次不借用旧回执。固定模型经执行器验证只形成第 4 版并记录一次纠正。未调整 BC-010。

全量回归使用 `.venv/bin/python -m unittest discover -s tests -v`。[改动前](../../.local/badcases/bc011-KB1f1x/before.log)与[改动后](../../.local/badcases/bc011-KB1f1x/after.log)均运行 559 项，2 项失败、18 项错误，按测试名及子用例逐项比对一致。冻结 A 报告十个文件的校验值全部相符。冻结源码清单中本轮新增差异仅为执行器，原有 session.py 和 tools.py 差异保留。未做浏览器验证。
