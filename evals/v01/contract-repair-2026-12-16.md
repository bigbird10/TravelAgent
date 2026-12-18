# 回放与断言契约修复集成（2026-12-16）

本轮完成明确误判修复、参数口径核定、离线分类修复及失败证据审计。没有改生产Prompt、业务工具、自然用户话术或场景硬约束，没有新增真实模型/真实供应商调用。使用合成来源、内存沙箱与既有本机Trace。儿童机票计价、酒店住期措辞仍暂缓。

## 最终结论

独立审计覆盖44份报告、104条失败断言；父复核确认其中14条是评测误判，修复后14条全部通过。另22条可确认的业务或指令错误全部仍失败，无一因本轮校准转绿。这些是断言数，存在同案重复与级联，不能当作独立缺陷数量。其余争议项没有升级为通过。

审计提出的两条“只查状态不必保存需求”意见未采纳。[现行生产Prompt](/Users/ray/Documents/agent/TravelAgent/travelagent/runtime.py:163)明确首轮先用update_trip_request保存已知条件；“不保存行程”并未禁止保存需求。这两条维持失败，父复核结论与子Agent原判断同时留档。[逐项复核及新旧断言定位](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-repair-20261216/reviewed-assertions.json)保留每条原JSON、Trace、JSON Pointer和复判输出。

本轮已修完这批可确认的14条误判，但不能据此宣布所有规则全面准确。独立审计的39条证据不足仍需要按业务意图、已付费用范围、必要澄清和结构适用性继续判定；不放宽预算和保存规则来消除这些待核项。

## 实现与边界

- 名称拆成候选绑定、实体主体、实际来源、描述关系四个门槛，支持前置“主打景点”、同实体内的角色/时段/步行/餐饮休息说明及重访。必须完整解析描述，错ID不回退，另一实体、无源活动、未知地址或扩大区域不自动通过。泛指午餐的实体身份通过不代表餐饮事实已核实。[语义契约](semantic-contract-2026-12-16.md)
- 降级建议按子句判断未来动作、动作对象和否定/已完成语境，支持明确重查与条件调整。历史“查过了”、否定“不要再查”、泛泛“继续规划”不算下一步，正确下一步不能豁免假报价。
- 缩短行程核对原活动的实体、类别、顺序及时间。允许新末日增加无候选绑定的明确退房/返程接驳，删景点、改时、替换、其他日期变化仍受约束。其他时段/来源/费用规则继续独立检查。[比较实现](preservation.py)
- 初始推荐不必穷举fixture名单。明确用户点名与排除独立核对，无法识别的点名语义标证据不足。`missing_required_names`保留为脚本覆盖诊断；脚本下一轮无法选择预设点时，只有没有其他实际规则失败才归`scenario_blocked`，不算业务通过，也不自动算模型业务错误。没有虚构选择或修改用户输入。
- 离线复判保留历史资源耗尽、模型失败和unmatched；缺回合不静默通过。每份新报告记录原报告、Trace、repeat及trace_id。
- 精确参数探针不再按“这是酒店工具”猜测期望拒绝。独立expectations必须有布尔期望和契约依据；没有依据时`pass=null`。命中timeout故障注入属于回放匹配，和供应商成功返回分别记录。

## 回放参数核定

最终5个回放失败案例逐项核对了生产工具与供应商适配器。[回放契约](replay-contract-2026-12-16.md)列出严格字段、等价字段、默认和无关展示字段。

| 案例 | 判断 | 本轮处理 |
|---|---|---|
| CORE-14 | 用户明确单人，adults=2错误 | 保留拒绝，标间默认不能覆盖单人条件 |
| FAULT-02 | 首次宁波已命中超时，第二次“宁波海曙”被过严拒绝 | 有界接受本案城市+已知区县，保留search_area/district，继续注入timeout |
| FAULT-03/05 | 品牌放进具体店名name | 保留拒绝；合法brands查询仍可执行 |
| FAULT-06 | PEK标为城市查询，但北京城市码为BJS | 保留拒绝；不偷偷改变城市/机场查询范围 |

[10次历史失配参数复验](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-repair-20261216/historical-replay-probes.json)全部符合独立审核期望：1次合法区县范围命中timeout，9次错误调用仍拒绝。它们是参数探针，不是模型自然重走路径。旧Trace中的5个回放失败仍原样保留。

## 同Trace复判结果

| 批次 | 原结果 | 新规则结果 |
|---|---|---|
| 最终真实38 | 8 pass /24 quality /5 replay /1 runtime | 11 pass /20 quality /5 replay /1 runtime /1 scenario_blocked |
| 同版本补跑6 | 2 pass /4 quality | 3 pass /3 quality |
| 较早完整38 | 8 pass /27 quality /3 replay | 9 pass /26 quality /3 replay |

最终38中的CORE-16、FAULT-04、FAULT-08整案转绿；EDGE-12转为脚本前置阻断。其他多条误判虽被修复，但同案另有实际失败，因此整案仍失败。这里的pass是自动规则通过，原来的人工Rubric待评不变，不代表全部人工评审完成，也不能按离线结果宣称模型Pass^3提高。

复判汇总：[最终38](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-rescore-final38-20261216/summary.json)、[补跑6](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-rescore-extra6-20261216/summary.json)、[较早38](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-rescore-original38-20261216/summary.json)。所有原工具结果、执行异常和缺失现场保留，不拿新fixture返回覆盖旧结果。

## 验证与证据

专项核心60项通过：[日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-repair-20261216/target-tests-final.log)；新增独立探针2项通过：[日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-repair-20261216/probe-tests-final.log)。包含正常Harness、未知语义、错ID、错误来源、假报价、反向参数、保留活动和执行分类正反例。

全库467项，2 failures/18 errors：[日志](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-repair-20261216/full-tests-final.log)。该轮全库已覆盖本轮核心规则，独立探针新增2项随后单独验证。具体失败集合与原有一致，不按总数减法推算通过数。固定全集38/38：[summary](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-fixed-locked-20261216/summary.json)、[完整Trace索引](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-fixed-locked-20261216/trace-index.json)。

生产及案例文件哈希、44份原始Trace未变校验、失败集合比较和本轮评测代码快照保存在[证据目录](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-repair-20261216)。历史原报告与原Trace不改写。[独立审计报告](failure-contract-audit-2026-12-16.md)与[原始104项审计](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/contract-audit-20261216/audit.json)仍保留，父复核层明确记录未采纳意见。

## 后续处理边界

下一步优先逐项确定39条待核项的适用条件，特别是CORE-07澄清/保存授权、每日“一个”是节奏还是最低数量、已付费用范围与铁路保存字段。原审计为每项记录下一步应读的证据。已找到明确规范的两条需求保存问题已按Prompt复核，不能再视为确定误判。

本轮没有扩大业务修复，也没有再跑全量真实模型。后续只有需要新执行现场验证、且先前Trace无法提供时才定向运行；新的真实批次必须冻结规则并分开记录。预算确认金额漏存、错预算范围、真实时间冲突等继续保留失败，用于后续业务修复。
