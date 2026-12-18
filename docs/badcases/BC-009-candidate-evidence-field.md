# BC-009 候选来源引用误用 evidence_id

2026-12-15 登记。已离线确认字段错误，产品修复待指令。现行评测映射为 `evals/v01` CORE-01 / grounded_candidates。

## 实况和证据

deepseek-flash 真实模型完成搜索、读取与发布，最终 waiting_user/candidates。候选 evidence 中误填 evidence_id，现行来源身份为 id；编号真实存在且对应笔记支持候选。评分器读取 id 或有效 source+entity_ref/reference，本例 note_id 不满足该路径。

[原报告](../../.local/evals-v01/full-fixed.iHQXYa/CORE-01-r1.json) · [原追踪](../../.local/evals-v01/full-fixed.iHQXYa/traces/CORE-01-r1.json) · [离线基线](../../.local/badcases/bc009-candidate-evidence-field/baseline.json)

离线调用原 `_candidate_diagnostics`，原候选两张均 unsupported；仅在内存副本把 evidence_id 改键为 id，两张均支持。名称、编号及评分器不变。另确认回执投影不修改输入及完整候选。未访问业务库、未修改产品代码/评分器/夹具、未重新调用模型。

## 归因

错误已存在于模型发出的 ToolCall.arguments，host 保存后才做模型回执投影。本次发布是第5次也是最后一次模型调用，模型未消费这次短回执，因此短回执不能直接造成此前输入错误。

evidence.items 仅约束 object，描述未显式声明输入身份字段；来源正常可用的发布路径也未逐条校验引用。这是现有输入契约和校验缺口。read_note 虽已说明使用 id，多项返回卡片却使用 evidence_id，可能增加字段混淆。没有改动前同条件对照，不能确认调整提高了错误概率。

新回执从 evidence[].id 汇总编号，故本例顶层 evidence_ids 为空，属于错误输入的下游表现。只兼容评分器不会修复其他按 id 消费来源的路径。

另一个 inherited_request 失败是此前 update_trip_request 将 budget_scope 写为 per_person，而预期 group，与本次候选回执无直接关系，单独保留。

## CORE-03 同类观测

同一批 deepseek-flash 真实模型评测的 CORE-03 仅 grounded_candidates 失败，五张候选名称全部匹配。五张卡共引用两份实际 read_note 证据，来源对象均写 evidence_id 而未写 id 或可识别原引用；note_id/quote 无法替代现行引用身份。错误已保存在业务候选中，模型短回执 evidence_ids 也为空。

用原 trace 和现行 `_candidate_diagnostics` 离线核对：原五张全部 unsupported；仅在内存副本将 evidence_id 改为 id，五张全部得到来源支持。该结果确认与 CORE-01 属于同一字段契约问题，不是五个独立检索错误。同批同模型跨案例复现增加了修复输入契约的必要性，但仍不能证明相对修改前错误概率上升。

[CORE-03 报告](../../.local/evals-v01/full-fixed.iHQXYa/CORE-03-r1.json) · [Trace](../../.local/evals-v01/full-fixed.iHQXYa/traces/CORE-03-r1.json) · [离线基线](../../.local/badcases/bc009-candidate-evidence-field/core03-baseline.json)。未重新调用模型或修改产品/评分器/夹具，后续定向回归应同时覆盖 CORE-01、CORE-03。

## 拟修方案与验证映射

明确候选 evidence 的来源引用 Schema 及示例，说明卡片 evidence_id 应填入来源对象 id。发布前校验引用可解析到本会话来源，错误提供可修正信息，不提前发布或增长版本；兼容既有 source+entity_ref/reference 与用户明确授权的未核实分支。

若接受 evidence_id 别名，应以本会话真实来源唯一匹配为依据，拒绝冲突/未知或跨会话编号，不盲目改键。别名兼容的取舍随后续修复决定。

后续用合成来源经正式 Toolkit/Harness 验证正确引用、错误键、冲突/未知编号、旧引用及未核实授权；复跑现行 CORE-01 并检查持久候选和模型回执。当前基线仅是既有真实运行的离线诊断，不是端到端修复验证。预算口径错误需独立验证。

## 2026-12-16 修复

候选引用Schema显式声明id；错误evidence_id返回可定位invalid_arguments，Agent可在同run纠正，失败不增长候选版本或创建等待。保留合法原引用和授权无来源分支。固定Harness错误→纠正回归、真实CORE03自然三跑及单次受控错键注入均完成。受控运行第5模型步报错、第6步修正、候选版本仅增1次。真实自然输出未错填时，不将受控注入描述为自然复现。完整范围、兼容限制和原始证据见[修复记录](../../evals/v01/repair-2026-12-16.md)。
