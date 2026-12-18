# 评测范围收缩：独立额外费用（2026-12-16）

本次仅修改 v0.1 活跃评测代码、案例、专项测试及说明。用户输入预算已经扣除自行处理的额外费用，保留 `budget_yuan`，剔除独立额外费用再并入总支出的场景。没有修改生产 travelagent、环境配置、供应商接口、历史报告或旧运行。交通由用户安排或自行购票本身不代表预算排除。

## 具体影响与保留目标

| 案例 | 修改与当前目标 |
|---|---|
| CORE-10 | 移除120元活动费及往返餐费已付话术；保留日归、单人300元预算目标、候选选择与保存闭环。 |
| CORE-11 | 移除1000元及其他已付话术；保留情侣三天1800元目标、逐日保存及预算复算。 |
| CORE-12 | 移除2800元及其他已付话术；保留两大一小五天5200元目标、有来源日程及预算复算。 |
| CORE-13 | 移除12500元及其他已付话术；保留六大一小七天22000元目标和保存闭环。 |
| CORE-14 | 移除1560元及其他已付话术；保留单人五天2000元目标和直接委托。 |
| CORE-15 | 移除2700元及其他已付话术；保留四成人三天3700元目标和直接委托。 |
| EDGE-01、EDGE-02 | 移除200/2200元固定必要总额和生成话术；改为低硬上限下的未知必要费用、预算复算及JSON回执一致性，不再声称恰好达线。 |
| EDGE-03、EDGE-04 | 移除18500/1800元固定总额和话术；改用实际采用房间全住期工具报价下界，保留硬上限超支、差额及降级、不擅自改条件或保存。 |
| EDGE-05 | 移除920元总额；保留预算改为950元及其他需求继承。 |
| EDGE-06 | 移除11000元总额及相等断言；仅检查七改五天与保留日活动身份、顺序、时段继承，不绑定任何固定总额。 |
| EDGE-07 | 移除1490元总额；保留每日两独立景点修订及继承。 |
| EDGE-08 | 移除2000元总额，将餐费已另付改为待核实；保留加餐饮类别、时段及原选点继承。 |
| EDGE-10、EDGE-11、EDGE-12、EDGE-13、EDGE-14 | 分别移除800/680/1350/1410/2660元总额及生成话术；保留广告、异地同名、闭馆、预约及候选不足等原有筛选/补查目标。 |

CORE-16没有费用字段或显式话术修改；其铁路报价、适用范围、证据、保存检查继续保留。其余案例数据不变，共38个案例，未删case。

## 断言及模型控制

删除 `_budget_diagnostics` / `budget_ok` 的固定必要总额参数和两端必须等于该值的断言，移除 `confirmed_total_fen` 诊断。保留实际必要明细的人民币整数分复算、未知上界、状态、人均换算及预算目标/硬上限；既有实际采用的航班、酒店和铁路适用报价/证据关联检查继续运行。不会要求所有查询备选计费。

固定模型不再生成用户确认的活动总额。普通保存保留未知必要费用，有实际采用的住宿/铁路继续记录相应报价。超预算控制先查所选酒店与报价，再计算预算。

EDGE-03/04 用户自然表达选择全季双床房，其中两成人一间覆盖所有住宿夜晚、费用计入预算，其余旅客住宿及其他必要费用待核实。这是一间房的下界，未假设全团房间数。夹具回放每房晚600元，输出 `room_stay` 单位、房晚、房间数、入住成人、日期范围和报价证据：

- EDGE-03：1间 × 6晚 × 600元 = 3600元，下界超过2800元硬上限至少800元。
- EDGE-04：1间 × 2晚 × 600元 = 1200元，下界超过550元硬上限至少650元。

新增 `selected_quote_budget` 核对计算输入实际采用报价证据、必要明细金额一致且未可选化/排除，同时要求其余必要费用未知、全团上界未知。父审后进一步修正：总下界不锁定一间房小计；允许加入其他明确采用、有实际返回报价和准确金额的必要费用，逐项独立复算总下界及超支差额。未采用备选不会自动加入，无来源抬价、重复报价引用和倒填金额均不通过。`overage_arithmetic` 从报价房晚推导下界及差额，要求实际返回报价、试算为超支、回复包含差额。`budget_tradeoff`、禁止保存及原需求继承继续保留。报价不是全团完整总额。

专项正反例覆盖单房有效采用、另加合法采用报价、未采用备选不计费、额外无来源费用或抬价、漏报价、按余量倒填金额、替换其他备选引用、可选化、遗漏未知必要费用及伪造完整上界；普通预算未知必要项却宣称完整达标也会失败。

## 验证

最终执行：

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_evaluation_v01.py' -v > .local/evals-v01/remove-extra-cost-20261216/tests-final-verified.log 2>&1
.venv/bin/python -B -m evals.v01 --model fixed --repeats 1 --trace-retention all --output .local/evals-v01/remove-extra-cost-20261216/fixed-final-verified > .local/evals-v01/remove-extra-cost-20261216/fixed-final-verified.log 2>&1
```

专项35项通过；固定全集38/38通过（核心16、边界14、容错8），全部38份Trace保留。初步固定控制也38/38；新增报价反例和独立断言后重跑最终批次，二者保存在不同新目录。

[专项日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/tests-final-verified.log) · [固定全集日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/fixed-final-verified.log) · [汇总](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/fixed-final-verified/summary.json) · [清单](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/fixed-final-verified/manifest.json) · [Trace索引](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/fixed-final-verified/trace-index.json) · [EDGE-03报告](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/fixed-final-verified/EDGE-03-r1.json) · [EDGE-04报告](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/fixed-final-verified/EDGE-04-r1.json)

限制：固定模型通过验证评测链路及规则，不代表真实模型质量结论；未调用真实模型、真实供应商、业务数据库，也未浏览器验证。全库测试由父任务复核；已知全库原基线2 failure / 18 error，本专项无失败。不重判或改写历史真实模型报告。普通预算保留原有报价关联规则，本次未全面重构所有预算证据规则。

本次数据集语义已经改变，旧批通过率与新批不可直接比较。`rejudge` 依赖当前 catalog；旧 Trace 不得套用当前预算规则后声称校准提升，历史复判必须使用该批对应的案例与规则。当前 manifest 的 `dataset_version` 仍为 `0.1.1`，必须同时核对摘要：本次 `dataset_sha256=1afde7c5a84657b953b2dca0f12cbb270d0d2ec07d16f49c8de305b6561ba825`、`evaluation_code_sha256=7e812d3641dac1577e96d2fb80c24bf5cf87fe5503ea8acdd972d6a86a063933`。案例新增报价控制字段参与数据摘要，夹具实现参与代码摘要；两者用于区分新报价场景与旧样本，不能只凭版本字符串判断可比性。

父审修正前的 `fixed-final` 和原专项日志仍保留；最终复核批次为 `fixed-final-verified`，没有覆盖既有输出。

父全库复核发现 `test_calibration_turns` 依赖旧 catalog 固定总额话术后，进一步删除 `applicability.py` 的该文本专用超预算豁免，迁移测试为当前首轮无报价时不能仅凭预算低就豁免候选发现；报价后的真实超支仍由 review 核查。预算口径歧义及其他合法澄清逻辑不变。新迁移的9项测试全部通过。

补充最终命令：

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_calibration_turns.py' -v > .local/evals-v01/remove-extra-cost-20261216/calibration-reviewed.log 2>&1
```

[澄清规则迁移测试日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/calibration-reviewed.log)。最终专项合计35+9项通过，固定全集38/38、38份Trace；父审之前批次及日志全部保留。额外修改文件为 `evals/v01/applicability.py` 和 `tests/test_calibration_turns.py`。

最终窄范围扩展支持铁路：`review_budget_quotes` 仅识别房间全住期确定总额和当前评测 `query_rail` 返回的12306参考证据。铁路须为 `person` 单位、查询人数与需求人数一致、计划日期/方向/站点匹配，按参考每人价格乘查询人数推全团下界。计算输入必须明确采用该证据及方向；支持 `total_low_fen` 或合法 `per_person_low_fen` 写法。只查未采用铁路不入账，金额无来源或与来源不一致仍失败。未知口径仍未知，不从成人机票价补算儿童。

新增正常 Harness 测试在 EDGE-04 的酒店报价基础上查询铁路：明确采用时每人73元×3人=219元，全团已知下界1200+219=1419元；只查询不采用时仍为1200元。两种情形均上界未知且诚实超支。此范围不等于支持所有供应商价格结构，其他不确定计价单位不强制计费。

最终产物使用 `fixed-final-verified`（38案例全Trace）及 `tests-final-verified.log`（35项），此前批次均保留。

## 父侧最终复核

父侧独立确认38个案例均无`mandatory_yuan`，逐轮生成消息没有固定额外费用或“其他已付”的遗留话术；49份生产Python模块与任务前快照一致。[范围复核JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/parent-scope-review.json)。固定最终38/38，38份完整Trace均存在。

最终执行`.venv/bin/python -m unittest discover -s tests -v`，490项，2 failures、18 errors：[最终全库日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/full-tests-final-verified-parent.log)。具体失败集合与既有基线一致，无新增或移除：[集合对比](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/remove-extra-cost-20261216/parent-full-test-comparison.json)。不按数量减法推算通过数。专项35项与澄清迁移9项通过；本轮没有真实模型调用，不能解读为真实模型通过率改善。
