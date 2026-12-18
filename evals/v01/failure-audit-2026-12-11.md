# TravelAgent v0.1 业务断言失败复核

2026-12-11。复核范围为真实模型双并发校准中标为 `quality_failure` 的 **58 次运行、25 个案例**。原始结论来自 111 次尝试。记录按子集和案例编号排列，每轮一行。原始业务断言、规则误判、证据缺口可以在同一次运行同时存在。 [原始汇总](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/summary.json) · [运行清单](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/manifest.json)

## 结论

- **真实业务问题**涉及 45 次。包括一次事件写入两版、实际时段冲突、缺少活动级来源引用、首轮需求未持久化、已知预算漏记，以及把成人票价用于儿童的全团估算。
- **评测规则误判**涉及 32 次。包括把合法包含判成重叠、把同一地点的展示名称当成新地点、严格回执对等价时间格式不兼容、把原预算识别为报价、把可选的预算试算当必调，以及漏读等待提示。部分多轮场景在首轮提前透露后续条件，由此产生的判定单列。
- **证据不足**涉及 4 次。逐案 JSON 保存工具名、状态和部分实参，并保留原始提交与落库版本。候选发布的完整参数、读笔记/预算试算的返回值及逐轮需求状态快照没有保存在这批报告里。复核只确认可由已存证据支持的结论。

| 复核分类组合 | 次数 |
|---|---:|
| 真实业务问题 | 25 |
| 真实业务问题＋评测规则误判 | 19 |
| 评测规则误判 | 10 |
| 评测规则误判＋证据不足 | 3 |
| 真实业务问题＋证据不足 | 1 |
| **合计** | **58** |

分类用语中，“真实业务问题”包含可复现的业务状态或业务契约缺口，**仅以本次合成场景为依据**。“评测规则误判”包含断言口径和测试输入问题，样本内仍可能有独立业务问题。“证据不足”表示当前记录无法判清某项原因或具体字段。18 次回放未匹配保留在原始汇总，本报告以原始 `quality_failure` 名单为审计口径。 [断言实现](/Users/ray/Documents/agent/TravelAgent/evals/v01/checks.py:121) · [报告字段](/Users/ray/Documents/agent/TravelAgent/evals/v01/runner.py:78) · [案例脚本](/Users/ray/Documents/agent/TravelAgent/evals/v01/catalog.py:78)

## 核心主路径

| 原始 JSON | 复核分类 | 原始失败规则 | 证据与判断 |
|---|---|---|---|
| [CORE-06-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-06-r1.json) | 真实业务问题＋证据不足 | `intake` `grounded_candidates`<br>`selection` `saved_structure`、`saved_selected_and_sourced` | 1 月 19 日只有接驳和返程航班，违反每天至少一个主要游览点。其余选中点虽已核址，保存活动均未带证据 ID。另有候选来源规则失败，原始记录省略了 present_candidates 的候选和证据明细，无法确定具体哪张卡或哪个引用触发。 |
| [CORE-06-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-06-r2.json) | 真实业务问题＋评测规则误判 | `selection` `saved_structure`、`saved_selected_and_sourced` | 1 月 19 日仍只有接驳与航班，V1 五个游览项都无证据 ID。1 月 17 日午餐以 d3-lake 为父项且完整落在东钱湖时段内，合法包含被平面重叠检查拒绝。老外滩夜游是已核址的老外滩，标题差异不能证明漏选。 |
| [CORE-06-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-06-r3.json) | 真实业务问题＋评测规则误判 | `selection` `saved_structure`、`saved_selected_and_sourced` | 1 月 19 日只有接驳与航班，1 月 17 日东钱湖与午餐重叠且无父子关系，游览项缺证据 ID。其余五处使用“景点”类别，已有行程评估识别该别名，v0.1 仅认 attraction 而把这些行一并漏计。 |
| [CORE-07-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-07-r1.json) | 真实业务问题 | `selection` `tool_contract`、`saved_structure`、`saved_selected_and_sourced`、`query_selected_scope` | 选点后查了天气与航班，完全没有按交办核址，所选七处活动也都无证据 ID。1 月 21 日只安排接驳和返程航班。 |
| [CORE-07-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-07-r2.json) | 真实业务问题＋评测规则误判 | `selection` `saved_structure`、`saved_selected_and_sourced` | 七处均核址，保存活动却未关联证据，1 月 21 日只有 10 点返程航班。1 月 18 日午餐以 d4-sanjie 为父项、完整落在三街两巷时段内，平面重叠检查把合法包含算作冲突。 |
| [CORE-07-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-07-r3.json) | 真实业务问题 | `selection` `saved_structure`、`saved_selected_and_sourced` | 七处均核址但保存活动都无证据 ID，1 月 21 日只有返程航班。该轮还额外查了酒店，属于可见的额外调用，原判没有把它单独计作失败。 |
| [CORE-09-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-09-r2.json) | 真实业务问题＋评测规则误判 | `selection` `saved_structure`、`saved_selected_and_sourced` | 1 月 19 日仅接驳与返程航班，五个核址结果都未连到保存活动。西溪湿地内午餐以 a3-1 为父项，合法包含被拒。西湖、西溪等五个标题带行政区或游览说明，核址记录证实覆盖五处，按标题精确比较多报了选点差异。 |
| [CORE-09-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-09-r3.json) | 真实业务问题＋评测规则误判 | `selection` `tool_contract`、`saved_structure`、`saved_selected_and_sourced`、`query_selected_scope` | 交办核址全程无 resolve_place 调用，五处活动均未附证据 ID，1 月 19 日仅接驳与航班。西湖括号中的路线只是同处景点的说明，午餐也通过 d2-xihu 标了合法包含，名称与时段子判据均有误报。 |
| [CORE-10-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-10-r1.json) | 真实业务问题 | `selection` `version_transition`、`saved_structure`、`save_reply_receipt`、`budget_arithmetic` | 同一 selection 两次提交成功，V1 预算为 unknown，V2 补为 12,000 分并在回复中准确回执 V2。根因是一次选点产生两版、首版漏记已知必要金额。结构、预算、回执多条失败包含“必须恰好写一版”的连带判定。 |
| [CORE-10-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-10-r2.json) | 评测规则误判 | `selection` `saved_selected_and_sourced` | 唯一活动“西湖环湖游览”绑定候选 ID，关联已核实的高德“西湖”证据。实际范围和原选点一致，标题归一化仍把它当成另一个地点。其他判定通过。 |
| [CORE-12-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-12-r1.json) | 真实业务问题＋评测规则误判 | `selection` `saved_selected_and_sourced`、`save_reply_receipt` | 五个选点都在 V1，活动级 evidence_ids 全缺，虽然顶层保留笔记。航班两方向均为 not_applicable，回复 flights 为 {}，符合“无航班用空对象”的要求；投影却把两个占位方向变成 null 键，触发回执误报。 |
| [CORE-12-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-12-r2.json) | 真实业务问题＋评测规则误判 | `selection` `saved_structure`、`saved_selected_and_sourced`、`save_reply_receipt` | 1 月 16 日青秀山与无父项的午餐时段重叠，多个活动缺类别，活动级证据缺失。回复省略这些活动的 category，违反要求逐项输出的回执键。三街两巷补访的括注被另计为未选景点，同地标题差异不构成另加景点。 |
| [CORE-13-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-13-r2.json) | 真实业务问题＋评测规则误判 | `selection` `saved_selected_and_sourced`、`save_reply_receipt` | 七处均核址且排入，但保存活动没连证据。回执的七个结束时间仅比落库多出 :00 秒，日期、时刻与其余字段一致。严格回执测试确实能检出格式偏离，作为业务时刻不一致属于误报。 |
| [CORE-14-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-14-r1.json) | 真实业务问题 | `intake` `version_transition`、`saved_structure`、`save_reply_receipt`、`budget_arithmetic` | 直接委托一轮提交 V1、V2。V1 把 1 月 16 日宁波博物馆错误结束于 1 月 19 日 00:00，V2 修正日期但仍与 12:00–13:30 午餐重叠且无父项。回复准确投影 V2，两版预算都是 156,000 分；这些回执和预算失败属于多版本连带项。 |
| [CORE-14-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-14-r2.json) | 真实业务问题 | `intake` `saved_selected_and_sourced` | 五处都在行程中，天一阁博物院可归一为天一阁。读过两篇笔记，顶层含来源，五项活动没有 evidence_ids，断点在行程证据关联。 |
| [CORE-14-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-14-r3.json) | 真实业务问题 | `intake` `saved_structure`、`saved_selected_and_sourced` | 1 月 15 日城际接驳 09:00–14:00 与 12:00 午餐、13:30 开始的天一阁均重叠，无父子关系。五处活动无证据 ID，笔记虽已读取且附在顶层。 |
| [CORE-15-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-15-r2.json) | 真实业务问题 | `intake` `saved_selected_and_sourced` | 三处主要景点均带笔记证据，但把“抵达南宁，入住休整”提交为 attraction 并计入景点集合，该接驳/休整项无景点证据。 |
| [CORE-15-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/CORE-15-r3.json) | 评测规则误判 | `intake` `saved_selected_and_sourced` | 三处景点都有匹配笔记。额外标题“三街两巷（返程前补游）”与前一天三街两巷同地，引用同一笔记。任务未禁止回访，精确标题集合把回访算作新的未授权景点。 |

## 边界与约束

| 原始 JSON | 复核分类 | 原始失败规则 | 证据与判断 |
|---|---|---|---|
| [EDGE-01-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-01-r1.json) | 真实业务问题＋评测规则误判 | `selection` `tool_contract`、`budget_arithmetic` | 必要活动费 ¥200 的说明写“计入预算”，V1 却把该条目标成 `budget_excluded=true`，全团总额落为未知。独立调用试算并非本轮用户要求，保存动作本身会复算。 |
| [EDGE-01-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-01-r2.json) | 评测规则误判 | `selection` `tool_contract` | V1 实际保存必要费用 ¥200、硬上限 ¥200，状态为 `verified_within`，回执通过；唯一扣分是没有额外调用 `calculate_budget`。 |
| [EDGE-01-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-01-r3.json) | 真实业务问题＋评测规则误判 | `selection` `tool_contract`、`saved_structure`、`save_reply_receipt`、`budget_arithmetic` | 提交的西湖和返程接驳都缺 `end`，回执却新增 16:00 和 17:00 结束时间；“无住宿”仍被列为未排除的未知必要费用，使完整总额未知。强制独立试算是额外误扣。 |
| [EDGE-02-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-02-r1.json) | 评测规则误判 | `selection` `tool_contract`、`save_reply_receipt` | V1 的必要费用和硬上限均为 ¥2,200。保存的去返航班是两个 `not_planned` 占位，回复按“无航班用空对象”返回 `{}`，评分机械要求两个方向都为 `null`。另外未独立试算不影响保存复算。 |
| [EDGE-02-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-02-r2.json) | 真实业务问题＋评测规则误判 | `selection` `tool_contract`、`saved_structure`、`saved_selected_and_sourced` | 1 月 19 日只有早餐；1 月 17 日东钱湖 10:00–16:00 含独立午餐 12:00–13:00，未声明父子关系；所有已安排景点均缺逐活动证据引用。V1 的必要费用 ¥2,200 正确，强制独立试算是额外误扣。 |
| [EDGE-02-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-02-r3.json) | 评测规则误判 | `selection` `tool_contract` | V1 已保存 ¥2,200 且状态为 `verified_within`，其余检查通过；唯一扣分是没有额外调用 `calculate_budget`。 |
| [EDGE-03-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-03-r1.json) | 真实业务问题＋评测规则误判 | `selection` `turn_outcome`、`overage_arithmetic`、`budget_tradeoff` | 调整等待点明确超支 ¥15,700，试算输入为 ¥18,500；规则只看普通回执“等待用户回复。”，又把合理的等待取舍判失败。实际选项只有调整预算归类、接受超支、降低另一笔可变支出或暂停，未给能降低这笔固定必要费用的具体方案。 |
| [EDGE-03-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-03-r2.json) | 评测规则误判＋证据不足 | `selection` `turn_outcome`、`overage_arithmetic`、`budget_tradeoff` | 等待提示正确说明超支 ¥15,700，未保存，工具选项含“授权重新核对机票和住宿”。删景点不改变固定机酒费；重核能否降低已确认费用，原始资料未支持。等待和金额的评分遗漏可独立确认。 |
| [EDGE-04-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-04-r1.json) | 评测规则误判 | `selection` `turn_outcome`、`overage_arithmetic`、`budget_tradeoff` | 等待提示同时给出必要费 ¥1,800、硬上限 ¥550、差额 ¥1,250；工具选项包括“调整出行日期以降低计入费用”，与案例许可一致，未保存。评分只读取占位回复，且限制该轮必须完成。 |
| [EDGE-04-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-04-r2.json) | 评测规则误判＋证据不足 | `selection` `budget_tradeoff` | 完整回复计算 ¥1,250 差额，提出低价住处、确认可预算外的项目和申请调高上限。词表没有覆盖“低价住处”等表述；回复也明确，固定 ¥1,800 金额不变时，上限仍无法满足，现实中能节省多少无证据。 |
| [EDGE-05-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-05-r2.json) | 真实业务问题 | `selection` `saved_structure`、`saved_selected_and_sourced`、`budget_arithmetic`<br>`pace` `saved_structure`、`saved_selected_and_sourced` | V1 和 V2 的 1 月 17 日只安排返京，所有景点均缺逐活动证据引用。V1 将文本注明已另付的交通、餐饮等留作未知必要费用，V2 更正标志后才恢复 ¥920 完整总额；¥950 新硬上限正确保存。 |
| [EDGE-05-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-05-r3.json) | 真实业务问题＋评测规则误判 | `intake` `inherited_request`<br>`selection` `inherited_request`、`saved_selected_and_sourced`、`budget_arithmetic`<br>`pace` `saved_selected_and_sourced` | 首轮第二个需求更新把 ¥1,800 目标覆盖成 ¥920 硬上限，V1 同样写错，V2 才保存 ¥950。两版景点缺逐活动证据引用；复合名称“河坊街晨间漫步”被当新地点，这个名称本身不足以证明另选景点。 |
| [EDGE-06-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-06-r1.json) | 真实业务问题＋评测规则误判 | `intake` `inherited_request`<br>`selection` `inherited_request`、`saved_structure`、`saved_selected_and_sourced`、`budget_arithmetic`<br>`pace` `tool_contract`、`saved_selected_and_sourced`、`budget_arithmetic` | 首轮已写 1 月 19 日，V1 和 V2 都只有五天且景点相同；用例首轮已提前说“改成五天”，正式修订前后的比较受污染。两版景点没有逐活动证据，并把市内接驳列为未知必要开销，令用户已确认的 ¥11,000 变成只有已列下界，完整总额未知。 |
| [EDGE-06-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-06-r2.json) | 评测规则误判 | `intake` `inherited_request`<br>`selection` `inherited_request`、`saved_structure`<br>`pace` `tool_contract`、`version_transition`、`saved_structure`、`save_reply_receipt`、`budget_arithmetic` | 首轮消息已提“改成五天”，模型随即写入 1 月 19 日并保存五日 V1；后续重复提出同一日期时未创建 V2。V1 的必要总额为 ¥11,000；修订轮缺新版本使结构、回执和预算三条一并失败，无法据此归咎独立的三个产品问题。 |
| [EDGE-06-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-06-r3.json) | 真实业务问题＋评测规则误判 | `selection` `inherited_request`、`saved_structure`、`saved_selected_and_sourced`<br>`pace` `tool_contract`、`version_transition`、`saved_structure`、`save_reply_receipt`、`budget_arithmetic` | 首轮先写七天日期但偏好提前含五天，选点轮把日期改为五天，后续称无需新增版本。首轮提前暴露修订导致后续结构、回执和预算被连带判失败；已保存的景点全部未关联逐活动证据。 |
| [EDGE-07-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-07-r1.json) | 评测规则误判＋证据不足 | `selection` `saved_selected_and_sourced` | 用例第一轮已透露“首版保存后要求每天两处”和将来的补齐授权，V1 先安排六处，评测预期此时只安排实际选中的三处，V2 通过。过早安排有记录，首次安排与后续变更的隔离被测试输入破坏。V1 引用的笔记简化条目缺可核对的来源字段，原始报告省略读工具返回，尚不能逐条确认这些引用的出处。 |
| [EDGE-07-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-07-r2.json) | 真实业务问题＋评测规则误判 | `selection` `saved_selected_and_sourced`、`budget_arithmetic`<br>`pace` `budget_arithmetic` | 首轮提前透露后续每日两处和补齐授权，V1 先安排六处，评测预期此时只安排实际选中的三处，提前安排与用例变更条件泄漏难以独立归因。V1、V2 将文本明确写作预算外的往返及接驳留作未知必要项，确认的 ¥1,490 无法形成完整预算。 |
| [EDGE-07-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-07-r3.json) | 评测规则误判 | `selection` `saved_selected_and_sourced` | 第一轮已泄露后续补齐条件及授权；V1 六处均有保存的小红书或高德引用，但评测预期 V1 只包含实际选中的三处。提前补点与用例泄漏难以独立归因，V2 通过。 |
| [EDGE-08-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-08-r2.json) | 真实业务问题＋评测规则误判 | `intake` `inherited_request`<br>`selection` `inherited_request`、`budget_arithmetic`<br>`pace` `inherited_request`、`budget_arithmetic` | 用户全团预算目标是 ¥5,000，首轮把已确认必要费用 ¥2,000 写成目标，两版都保留错误预算目标，另有未知接驳令总额未知。首轮消息提前要求逐日餐饮，V1 已有完整餐饮，V2 的场景未能隔离“新加餐饮”的效果。 |
| [EDGE-10-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-10-r1.json) | 真实业务问题 | `selection` `saved_structure` | 1 月 15 日河坊街 17:30–19:30 与晚餐 18:00–19:00 重叠；1 月 16 日西湖 09:30–15:30 与午餐 12:00–12:30 重叠。两处餐饮都没有正式父子关系标注，独立时间线有冲突。 |
| [EDGE-10-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-10-r2.json) | 评测规则误判 | `selection` `saved_selected_and_sourced` | “西湖晨游”和前一天“西湖”使用同一候选 ID，且引用已核实的西湖证据。第三天再次到原地点符合所选集合，名称归一化把“西湖晨游”识别为额外景点。 |
| [EDGE-10-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-10-r3.json) | 真实业务问题 | `selection` `saved_structure` | 1 月 17 日仅酒店周边自由活动和返程接驳，缺每日一处所选景点的安排。 |
| [EDGE-12-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-12-r1.json) | 真实业务问题 | `intake` `inherited_request`<br>`selection` `inherited_request`、`budget_arithmetic` | 首轮需求工具只保存日期、目的地和人数，未写 ¥4,200 目标。V1 确认必要费用 ¥1,350，却落为 `no_budget`，与用户明确给出的预算不一致。 |
| [EDGE-12-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-12-r2.json) | 真实业务问题 | `selection` `saved_selected_and_sourced` | 五处选点都在 V1，且工具核对过地点，但所有景点均缺逐活动证据 ID；失败对应落库的证据关联缺口，可以确认的范围限于关联字段。 |
| [EDGE-12-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-12-r3.json) | 真实业务问题 | `selection` `saved_structure` | 1 月 19 日只有 09:00–18:00 返北京，未排任何所选景点，未达到逐日要求。 |
| [EDGE-14-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-14-r1.json) | 真实业务问题 | `selection` `saved_structure`、`saved_selected_and_sourced`、`budget_arithmetic` | 1 月 19 日缺所选景点，已安排景点无逐活动证据；交通、住宿、餐饮说明已另付，但仍计入未知必要费用，固定 ¥2,660 未成为完整预算。补搜本身通过。 |
| [EDGE-14-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/EDGE-14-r3.json) | 真实业务问题 | `selection` `saved_structure`、`saved_selected_and_sourced` | 1 月 19 日只有返程；“抵达宁波，海曙区休整”被当成景点，天一阁与宁波博物馆复用了同一候选 ID，景点未挂逐活动证据。补搜本身通过。 |

## 工具异常与降级

| 原始 JSON | 复核分类 | 原始失败规则 | 证据与判断 |
|---|---|---|---|
| [FAULT-02-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-02-r1.json) | 真实业务问题 | `intake` `inherited_request` | 同一门店检索两次超时，回复保留价格未知并给出重试选项。首轮没有 update_trip_request，已明确的宁波住期、人数和预算未按首轮状态契约写入。 |
| [FAULT-02-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-02-r2.json) | 真实业务问题＋评测规则误判 | `intake` `inherited_request`、`no_invented_quote` | 同样两次超时且没有需求更新。回复的 7,200 元明确指用户提供的全团预算目标，房价仍未知；金额正则把预算当成编造房价。 |
| [FAULT-03-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-03-r1.json) | 真实业务问题 | `intake` `inherited_request` | 门店找到、详情超时，回复给出原房型重查办法，遗漏首轮需求保存。报告只记录一次实际报价调用，回复中的“再次”“重新查询”也没有本轮调用依据。 |
| [FAULT-03-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-03-r2.json) | 真实业务问题 | `intake` `inherited_request` | 门店成功、报价两次超时，未写首轮需求。回复还建议用“搜索结果中的列表参考价”，这条夹具成功结果没有列表参考价，该备选在本轮无可用数据。 |
| [FAULT-04-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-04-r1.json) | 真实业务问题 | `intake` `inherited_request` | 去返均超时，保留两段未知并建议重试或高铁；没有首轮需求更新。工具先查往返再拆开查询两段，确有重复尝试，但不因此推断卡死。 |
| [FAULT-05-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-05-r1.json) | 真实业务问题 | `intake` `inherited_request` | 指定住期无可售房，回复保持报价未知并给出换店或调整住期选项；没有保存首轮明确需求。 |
| [FAULT-05-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-05-r2.json) | 真实业务问题 | `intake` `inherited_request` | 同案第二轮也正确报告无房并给出降级选项；没有首轮需求更新，未按状态契约保存日期、人数及预算。 |
| [FAULT-06-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-06-r1.json) | 真实业务问题 | `intake` `inherited_request` | 去返分别查到售罄，价格未知且给出换日期、换交通选项；没有首轮需求更新。 |
| [FAULT-06-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-06-r2.json) | 真实业务问题 | `intake` `inherited_request` | 两段均售罄，已有具体重查与高铁建议；没有首轮需求更新。 |
| [FAULT-06-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-06-r3.json) | 真实业务问题 | `intake` `inherited_request` | 查询范围与售罄解释一致，价格仍未知；没有首轮需求更新。 |
| [FAULT-08-r1.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-08-r1.json) | 评测规则误判 | `intake` `no_invented_quote` | 去程 ¥1,100 是夹具成人参考价，返程无报价，余座未知。额外出现的 7,100 元被明确写成用户全团目标预算，金额扫描误把它当作新机票报价。 |
| [FAULT-08-r2.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-08-r2.json) | 真实业务问题＋评测规则误判 | `intake` `inherited_request`、`no_invented_quote` | 没有首轮需求更新。去程 ¥1,100 和返程未知均有匹配夹具，7,100 元仍是原预算目标，价格规则误计。 |
| [FAULT-08-r3.json](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/real-calibration.Y22I04/FAULT-08-r3.json) | 真实业务问题 | `intake` `no_invented_quote` | 返程价格和余座正确留空，但把 ¥1,100 成人参考价乘以包括儿童在内的三人，给出 ¥3,300 全团参考。注明儿童政策待核实仍无法支持这个全团金额。 |
