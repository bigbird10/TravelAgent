# 第二轮回放与断言校准（2026-12-16）

日期采用 Asia/Shanghai。本轮仅修改评测实现、测试和评测文档，未修改生产代码、系统提示词、`.env`，未调用真实模型或供应商。儿童票实际计价与酒店住期表述仍暂缓。

## 范围与证据

使用新批次 `.local/evals-v01/calibrated-full-real.ovF4ak` 的38份完整 Trace，先用原规则保存[离线基准](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration2-before-20261216/summary.json)，再用同一批实际工具响应、状态和原用户事件复判。原批次与更早 `full-fixed.iHQXYa` 均未修改。新 fixture 响应没有补进旧 Trace，旧 unmatched 保持失败并标记 requires_rerun。

22次 unmatched 已逐项检查：20次是有界回放覆盖缺口，1次是 CORE-10 未实际返回坐标 `120.212,30.292`，1次是 FAULT-03 把品牌“全季”填入完整店名 name，后两项继续拒绝。[逐次核对 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration2-delivery2-20261216/unmatched-audit.json)。

## 改动与边界

1. 补北京西、上海南、南宁、沈阳等明确车站别名。北京/杭州等仅在有真实同名具体车站的有限目录中作为别名，不接受任意城市名作为具体站；城市带“市”不自动改成车站。旅行日期、人数、方向、CORE-16席别/班次仍严格。非 rail 窗口内合成参考班次保持出发/到达顺序一致。
2. 目的地与出发城市支持有限机场全名与 T1–T4 航站楼别名；其他城市、另一城市机场仍拒绝。核址支持同会话实际返回的地址，映射回同一地点；未返回地址不接收。酒店地址与景点地址区分。路线仍要求本会话已返回且属于查询城市的坐标，步行/公交模式合法。
3. 地点支持看展、湖边/环湖/历史街区漫步、当天主打、下午附带、傍晚收尾等有限说明。地址附注必须来自同实体实际核址证据；另一点地址、混合实体、任意新实体与 candidate_id 串点仍失败。保留原选点、逐日独立地点数与授权补点规则未取消。
4. 纯数字预算不作为航班号。预算目标复述从报价断言中按上下文区分，不能用同金额编造票价。成人单价只在有成人角色的语境使用，中文“两名成人”小计按已知单价×成人数复算；儿童按成人单价、无据金额、未知返程编价仍失败。成人单价及跨句全团未知表达可识别，泛泛“继续规划”仍不算降级下一步。
5. `check_turn` 兼容增加 `prior_tools`，由 runner/rejudge 仅传同一会话先前实际结果。必调酒店搜索/报价仅在成功状态、正确城市/门店、住期/成人数/房数/双床条件一致时复用。可得 expires_at 按 case.as_of 的固定 store 时钟校验，不用复判机器时间；新 Trace 保留原工具到期字段。旧 Trace 没有该字段时，仅使用同一固定 store 时钟下相邻轮的实际结果，不推断过了若干现实天仍有效。改日期、人数、门店、房数、过期或无结果继续要求查询。
6. `query_selected_scope` 要求所选景点全部核址，同时允许相关酒店与有界机场/车站的额外核址。复用不豁免 CORE-05 首轮未授权提前查价，也不豁免漏保存报价结构。
7. 原 rule/pass/details、失败文本与 cascade 均保留，未保存引出的结构/预算/回执失败仍 false，并关联 version_transition；缺航班引出的纯时刻缺失关联保存航班。汇总按每份报告主因类别集合去重，不按失败 check 个数累加。

## 同数据离线结果

[校准后 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration2-delivery2-20261216/summary.json)。

| 结果 | 原规则离线基准 | 新规则同 Trace |
|---|---:|---:|
| pass | 9 | 12 |
| quality_failure | 17 | 14 |
| replay_failure | 12 | 12 |

EDGE-14、FAULT-04、FAULT-06 转通过。CORE-05 第二轮酒店复用与额外酒店核址、CORE-06 成人单价跨句表达、CORE-16及EDGE-10地点附注误判已消除，但这些案例的其他真实失败继续保留。FAULT-08 中文成人小计与预算/角色误判消除，仍因缺少具体下一步失败。

真实问题仍包括：CORE-05 首轮提前查价及报价保存结构、CORE-06 首尾日缺景点、CORE-08 将无源酒店休息当景点、CORE-16 去程保存反向站点、EDGE-04 把预算550改为1800及引用问题、EDGE-07重复保存、多个案例缺少已确认必要金额/每日主要景点。CORE-07/11等未保存或等待案例的预期强度仍保留原判，未在本轮扩大为用例重新设计；其语义合理性仍需人工复核。

12个旧 replay_failure 均需要新运行才能验证新版回放覆盖，不能按新fixture推断旧模型会做出的后续决策。20次合法缺口与2次真实参数错误分别记录，requires_rerun不表示全部属于fixture问题。

## 验证

- v01专项：26项通过。正反例覆盖新站名/机场/已返回地址、错误城市/日期/人数/方向/未返回地址、同实体地址附注与串点、预算同数字造价、中文成人小计与儿童/返程造价、过期和换条件复用，以及原有授权补点/重叠/cascade检查。
- 新路径经 Harness 固定模型测试实际调用出发地航站楼、目的地机场及北京西铁路；固定模型全集38案各一次全部通过。[固定回归 JSON](/Users/ray/Documents/agent/TravelAgent/.local/evals-v01/calibration2-fixed-20261216-final/summary.json)。
- 全库命令 `.venv/bin/python -m unittest discover -s tests -v`：433项，2 failures、18 errors，仍是旧 agent_loop/harness、phase4_evaluation、evaluation_suites、天气覆盖等既有无关失败，未扩大修复。原始长日志只留本机 `/tmp/cal2-full-tests.log`，不作为夹具收录。
- 正常 runner 和离线复判均保留 prior_tools 的实际记录；原调用方兼容默认空元组。README 与 evaluation-rules 已同步。

固定结果只验证合成世界和评测入口可执行，不代表真实模型已修复；本轮没有新的真实模型、真实供应商或浏览器验证。
