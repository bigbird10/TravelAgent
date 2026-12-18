# TravelAgent 五期系统提示词实施记录

2026-11-25。本轮在统一 Agent Loop 中重写 `TRAVEL_SYSTEM_PROMPT`。代码差异限于该常量。提示词按六个职责分区，明确需求合并、用户授权、等待、证据适用条件、提交成功后的回复和已保存版本的保留规则。首版采用 Markdown 标题。 [设计方案](architecture.md) · [任务清单](tasks.md) · [提示词](../../travelagent/runtime.py#L158)

## 对照条件

评测通过认证 HTTP、独立临时 SQLite、固定时钟和供应商回放执行。真实模型使用本机已配置的 `glm-5.3`。以各案例 `manifest` 的生效值为准，工具定义 SHA-256 为 `0f8a087f9a9ef14221083cbbbb977b69af1361bd48e212fd64d58fb57a5ba0c3`。上下文压缩关闭。

| 版本 | UTF-8 字节 | SHA-256 |
|---|---:|---|
| 原提示词 | 5,352 | `7018f2e2dd7ef888d792ef7a7291f42677f58b281c07b454a23f21bc5ab00ee7` |
| 首版候选 | 4,696 | `8cefec9b1a4e88b81cb44dcf4119042f0459c29e7614f90999cb14c927a4a9a6` |
| 接驳规则修订 | 4,851 | `7d9886994637931ae40faf0e7ba8e57f87cc2d1a0887648ea185e245e486a4a1` |
| 提交前核对修订 | 5,005 | `a9be7a55831f570f35651c641dbe66818d18d4b0b48eae6d93bed07cacb269c2` |
| 班次与天气字段修订 | 5,282 | `867008aac1ac1d0839a87fd357a66959c5a9818055fd69f3354c30f7cb9dcaf6` |
| 铁路状态口径修订 | 5,323 | `12dc30582e33f9072b7921798013bb0187d4e26de345ee4f034c9ae1d5a1eb66` |
| 提交证据与锁定字段修订 | 5,564 | `3b9d5c1480fce4fa27d12b9e23869016e4b882b026dbd1c4afade8c72e4589fe` |

## 原提示词基线

- 固定模型 14/14 通过。代码回归 234 项通过，无跳过。 [固定模型逐案结果](../../.local/phase5/before-fixed-WHziB6) · [代码回归日志](../../.local/phase5/before-unittest.log)
- 首次真实模型运行的 14 例均归类为模型服务失败。定向诊断确认客户端连接失败。通过允许联网的评测进程使用相同配置重试，11/14 通过。 [首次尝试](../../.local/phase5/before-real-bLJ6Ey) · [可用真实模型基线](../../.local/phase5/before-real-retry-bP0ygU)
- 普通两日游的去程、返程和晚间缺报价案例的去程共三个铁路预算条目缺少 `transport_leg`。候选提示词在费用规则中明确标注交通段。锁定活动后换酒店复现已知的 RollingGo 酒店搜索回放缺项，锁定活动与父版本检查通过。 [普通两日游](../../.local/phase5/before-real-retry-bP0ygU/ordinary-two-day.json) · [晚间返程缺报价](../../.local/phase5/before-real-retry-bP0ygU/evening-return-missing-fare.json) · [锁定活动后换酒店](../../.local/phase5/before-real-retry-bP0ygU/locked-activity-lodging.json)

## 首版候选验证

代码回归 234 项通过，无跳过。固定模型 14/14 通过。对照清单除提示词摘要和包含 `runtime.py` 的实现摘要外一致。 [固定模型逐案结果](../../.local/phase5/after-fixed-P2Fy7e) · [代码回归日志](../../.local/phase5/after-unittest.log)

真实模型定向评测 7/8 通过。两条预算案例均通过自动评分，人工复核发现晚间缺报价案例漏列必要但未知的市内接驳费用，普通两日游也存在此遗漏。修订提示词，明确行程所需接驳即使由用户安排也计入必要费用，并写明未知时的预算条目表示。 [普通两日游](../../.local/phase5/after-real-GC1jRE/ordinary-two-day.json) · [晚间缺报价](../../.local/phase5/after-real-GC1jRE/evening-return-missing-fare.json)

直接委托保存一版。高德步行路线有一条查询未匹配，归类为回放失败。锁定活动后换酒店按用户指定的门店保存修订，位置和报价待核实，保留锁定活动及父版本，本次未发出缺少夹具的酒店搜索。 [直接委托](../../.local/phase5/after-real-GC1jRE/direct-delegation.json) · [锁定活动后换酒店](../../.local/phase5/after-real-GC1jRE/locked-activity-lodging.json)

## 接驳规则修订

第二版通过 234 项代码测试与 14 个固定模型案例。两条真实模型预算案例均通过自动评分。普通两日游保存了未知接驳费用条目，完整预算上限为未知。晚间缺报价继续保留未知晚班费用，但仍漏列必要接驳。第三版将这条规则移到提交前核对，要求根据时间线逐项检查预算，并在回复中指出待核实的接驳费用。 [第二版代码回归](../../.local/phase5/final-unittest.log) · [第二版固定模型](../../.local/phase5/final-fixed-nqI3bi) · [第二版真实模型预算案例](../../.local/phase5/final-real-5cANxB)

第三版的两条预算案例均保存了未知接驳费用，完整预算上限保持未知。普通两日游在预算中记录了去返班次，但遗漏班次展示区段。晚间缺报价把核实的逐日预报写在 `transport.weather`。第四版明确班次写入 `transport.rail`，核对班次和预算使用同一适用报价，逐日天气写入顶层 `weather`。 [普通两日游](../../.local/phase5/candidate-3-real-QQ45j7/ordinary-two-day.json) · [晚间缺报价](../../.local/phase5/candidate-3-real-QQ45j7/evening-return-missing-fare.json)

第四版全量真实模型 12/14 通过。普通两日游通过全部规则。晚间缺报价的班次、预算和逐日天气均保存到对应区段，去程展示状态写成 `confirmed`，页面要求 `verified` 才渲染已核实班次。锁定活动后换酒店再次触发已知的回放缺项。第五版明确在报价适用时，班次展示和对应预算都标为 `verified`。 [第四版真实模型](../../.local/phase5/candidate-4-real-3Z2xtK) · [页面展示](../../travelagent/index.html#L241)

第五版的晚间缺报价案例正确填写去程班次状态，去程预算仍缺交通段和证据引用。换酒店案例回复保留了西湖 13:00–15:00，保存的活动只含开始时间。第六版在提交前核对交通段、报价范围和原证据，并明确按基准行程保留锁定活动的完整起止时间。 [第五版真实模型](../../.local/phase5/candidate-5-real-vZvW6V)

## 最终对照

保留第六版。234 项代码测试全部通过，无跳过。固定模型前后各通过 14/14。真实模型使用固定旅行来源，单进程顺序执行，原提示词通过 11/14，第六版通过 12/14。逐案清单核对了模型配置、预算、案例、时钟、夹具、评分口径和工具定义。差异为提示词摘要及包含该文件的实现摘要。真实供应商联调和浏览器验证属于独立验证范围。 [代码回归日志](../../.local/phase5/candidate-6-unittest.log) · [固定模型](../../.local/phase5/candidate-6-fixed-EcWHvG) · [真实模型](../../.local/phase5/candidate-6-real-ext67j) · [逐案对照](../../.local/phase5/final-real-comparison.txt)

- 两条预算案例通过全部评分。核实的去返报价保留交通段、全团和人均金额、证据与适用条件。晚班无适用报价时费用保持未知。两例均单列未知接驳费用，完整预算上限为未知，逐日天气保留当日来源。 [普通两日游](../../.local/phase5/candidate-6-real-ext67j/ordinary-two-day.json) · [晚间缺报价](../../.local/phase5/candidate-6-real-ext67j/evening-return-missing-fare.json)
- 缺人数时创建澄清等待点。等待后恢复关联原等待点并保存修订。直接委托只保存首版，历史比较直接回复。上下文压力案例保留锁定时间及父版本。 [缺人数](../../.local/phase5/candidate-6-real-ext67j/missing-travelers.json) · [等待后恢复](../../.local/phase5/candidate-6-real-ext67j/long-waiting-resume.json) · [直接委托](../../.local/phase5/candidate-6-real-ext67j/direct-delegation.json) · [历史比较](../../.local/phase5/candidate-6-real-ext67j/history-compare.json) · [上下文压力](../../.local/phase5/candidate-6-real-ext67j/context-pressure.json)
- 换酒店仍因「运河旅店」缺固定回放条目而失败。保存的 V2 以 V1 为父版本，西湖 13:00–15:00 锁定完整，住宿费用待核实。早期否决地点案例的午餐名称写有「灵隐寺及原有否决地点继续排除」，现有评分按名称匹配判失败。人工复核确认午餐地点待定，未安排灵隐寺。两项失败均保留在全量自动评分中。 [换酒店报告](../../.local/phase5/candidate-6-real-ext67j/locked-activity-lodging.json) · [早期否决地点报告](../../.local/phase5/candidate-6-real-ext67j/long-early-rejection.json)
- 按相同条件对早期否决地点两边各补跑一次。第六版通过全部规则，原提示词补跑未通过午餐修订检查。补跑单列，全量结果保持原记录。 [原提示词补跑](../../.local/phase5/early-rejection-before-USyF2c/long-early-rejection.json) · [第六版补跑](../../.local/phase5/early-rejection-after-heeWAh/long-early-rejection.json)

| 真实模型应用侧指标 | 原提示词 | 第六版 |
|---|---:|---:|
| 首次模型调用输入估算中位数 | 9,768.5 tokens | 9,821.5 tokens |
| 各案例应用输入峰值中位数 | 12,905 tokens | 13,147 tokens |
| 全量最高应用输入峰值 | 123,561 tokens | 123,363 tokens |
| 模型调用总数 | 58 | 60 |
| 工具调用总数 | 55 | 55 |
| 执行耗时合计 | 352.8 秒 | 396.1 秒 |

第六版比原提示词多 212 字节，各案例首调用应用输入估算均增加 53 tokens。本轮保留了明确的提交前检查，未观察到整体输入或耗时节省。服务商的输入、输出和缓存命中字段各覆盖 14/14，缓存写入字段在两组都缺失，因此本轮无法比较完整服务商用量或费用。上表为单轮测量，耗时随实际调用和服务响应波动。 [逐案对照](../../.local/phase5/final-real-comparison.txt)

## 后续改动 · 小红书登录复用与客户端并发

统一 Agent Loop 使用进程内的小红书客户端池。`TRAVELAGENT_XHS_MCP_CONCURRENCY` 默认 `2`，各客户端分别维护 MCP 请求序号和会话状态。对同一配置实例，已确认的登录状态复用 60 秒，过期后合并并行搜索的检查，明确的授权失败立即失效。搜索和详情共享并发额度。工具取消时，尚在排队的请求退出，已发出的阻塞请求退出后才归还客户端。来源和笔记引用沿用既有会话隔离。 [上线配置](../../README.md) · [适配器](../../travelagent/providers/xiaohongshu.py)

通过统一 Harness 入口、固定模型与模拟来源验证四条搜索只检查一次登录，搜索峰值为两个独立客户端。另验证授权失效、缓存到期、排队取消和执行中取消。全库代码回归 237 项通过。通过同一 Harness 入口接入真实小红书 MCP 时使用临时 SQLite 和固定模型。首轮预热失败，下一轮四条搜索完成两条，HTTP 峰值为 2。复跑预热成功，请求包含一次登录检查和一次搜索，耗时 16.90 秒。随后一轮四条搜索全部成功，耗时 19.78 秒，HTTP 峰值为 2，没有再发登录检查。 [受控测试](../../tests/test_harness.py)

## 历史记录 · RollingGo 航班查询

RollingGo 机票端点已废弃，现由下节的飞常准接替。原接入在统一 Agent Loop 注册只读工具 `query_flights`，按城市或机场解析 IATA 代码，支持单程和往返查询，保留实际出发日期、成人及儿童人数和舱等。航段和按乘客类型给出的原始报价会随来源快照保存。人民币金额转换为整数分，原报价口径不明时保留原值供核对，缺价的航班保持待核实。机票使用独立的 MCP 端点，可用 `ROLLINGGO_FLIGHT_API_KEY` 指定专用凭证。 [工具契约](../../travelagent/tools.py) · [供应商协议](https://www.modelscope.ai/mcp/servers/RollingGo/RollingGo-Flight-MCP)

通过统一 Harness、固定模型和供应商响应验证了往返请求、成人与儿童报价、缺价、证据引用和机票专用凭证。工具层另覆盖机场歧义和非法日期。全库 240 项测试及四期 14 个固定模型案例通过。联网按供应商文档使用同一 `ROLLINGGO_API_KEY` 和 Bearer 认证对照。酒店 `/mcp` 正常初始化并列出工具，机票 `/mcp/flight` 在初始化时返回 HTTP 404，响应归类为端点未找到，未取得实时航班报价。 [Harness 验证](../../tests/test_harness.py) · [工具验证](../../tests/test_agent_tools.py) · [供应商客户端配置](https://github.com/RollingGo-AI/rollinggo-hotel-mcp#cursor)

## 后续改动 · 飞常准航班和舱位参考价

统一 Agent Loop 的只读工具 `query_flights` 使用 `VARIFLIGHT_API_KEY` 和飞常准 Aviation MCP，酒店继续使用 RollingGo。城市查询使用 IATA 三字码，指定机场时同时提供所属城市代码，再按目标机场过滤结果。去程与返程分别查询，单方向失败保留另一方向的结果和证据。每方向最多返回 10 条，优先保留有目标舱位报价的航班。 [工具契约](../../travelagent/tools.py) · [供应商适配器](../../travelagent/providers/variflight.py) · [飞常准文档](https://ai.variflight.com/zh/docs/aviation)

票价、基建费与燃油费分别转为人民币分，保留舱位座位数快照。供应商报价接口不接收旅客人数，儿童票价、整团费用和实际可订座位待核实。采用的航班、参考价和来源随行程版本保存，页面按方向展示。 [行程页面](../../travelagent/index.html)

真实供应商联调使用正式 Harness、固定模型和临时 SQLite。上海往返北京首都机场的两次方向查询均取得票价，保存 20 条来源。去程和返程各抽查一个经济舱报价（¥469、¥450），基建费与燃油费分列，儿童和全团报价均保留待核实。 [受控 Harness 回归](../../tests/test_harness.py)

代码回归 241 项通过。四期固定模型评测 14/14 通过。页面脚本通过语法检查及航班去程与铁路返程混合展示测试。真实模型及浏览器端到端验证未执行。

后续补充机票查询范围规则。系统提示词和工具说明明确独立判断两端。只给城市时保留该城市所有机场，仅在用户明确指定的一端过滤机场。沿用飞常准城市对报价和往返对调逻辑。真实模型通过 Harness 和固定航班响应验证了郑州往返成都的两种输入。只给城市时去返均保留双流和天府，明确来回只走天府时两个方向均仅返回天府。246 项代码测试和四期 14 项固定评测通过。 [机票查询范围](requirements.md#机票查询范围) · [工具回归](../../tests/test_agent_tools.py)

FlightPriceCompare 4.0.3 可作为可选补查来源。统一工具按方向先查询飞常准，经济舱缺价或该方向指定起飞时段时通过本地 MCP 补查。保留飞常准的结果和失败口径，平台报价保存为 `platform_reference`，记录平台、起步价标记和独立证据。主来源仍缺价时，方向结果可呈现 `estimated`，税费、舱位、儿童票价、全团费用及实际座位仍需核实。指定机场时只采用来源能确认该机场的记录。服务将无法区分的上游错误与无库存统一处理为补查不可用，用于避免把限流当作无票。 [配置](../../README.md) · [补查适配器](../../travelagent/providers/flight_price_compare.py)

2026-12-08 验证。336 项代码测试通过，包含按方向补查、机场和时段范围及模糊空结果。临时 SQLite 的统一工具入口模拟飞常准缺价并调用真实 FlightPriceCompare；郑州至南宁 2027-02-09 午间返回 3 个航班，途牛最低 ¥870，保存了补查来源和原适用条件，保留全团报价待核实。另用临时库验证多用户入口装配两个来源。未调用真实模型生成行程。

### 自贡行程的机场范围评测

2026-11-26 登记。自贡行程核对机票时，模型分别用 CTU 和 TFU 发起城市范围查询，飞常准的去返报价均返回 `unavailable`。现有运行记录未能确认服务端失败原因。根据用户确认的查询口径，常规评测使用两条合成的郑州往返成都请求，共用一份同时含双流与天府航班的固定回放。

| 案例 | 用户授权和评分 |
|---|---|
| [zigong-flight-city-scope](../../scripts/phase4/cases/zigong-flight-city-scope.json) | 只给城市名。两端按城市查价，往返均保留双流和天府。 |
| [zigong-flight-airport-scope](../../scripts/phase4/cases/zigong-flight-airport-scope.json) | 明确成都来回只走天府。郑州仍按城市查价，成都端传机场码及所属城市码，往返均只保留天府。 |

两例只要求查机票。评分核对实际工具参数、回放命中、按方向返回的机场及会话未新增行程版本。真机票实时价格及酒店报价另有独立验证。 [合成来源](../../scripts/phase4/cases/zigong-flight-sources.json)

246 项代码测试通过。常规固定模型评测 16/16 通过。真模型配固定来源的两条机票案例均通过，回放无未命中，人工核对回复也展示了正确的起降机场和票价口径。 [代码测试](../../.local/phase5/zigong-flight-unittest.log) · [固定模型报告](../../.local/phase5/zigong-flight-fixed-m061so) · [真实模型报告](../../.local/phase5/zigong-flight-real-Up9POD)

## 后续改动 · 高铁未开售时的预算参考价

统一 Agent Loop 查询超出预售期的日期时，从北京时间明天起依次尝试最多三个在售日期。优先用最早查到的同车次、同站间区间、同席别票价。已选车次或席别可显式传入查询工具。参考价只进入估算预算，保留采价日期、计划乘车日期和证据，计划日仍标为未开售。参考日余票不参与价格匹配，也不作为计划日可订依据。找不到参考价时继续保留未知。 [工具契约](../../travelagent/tools.py) · [铁路适配器](../../travelagent/providers/rail.py)

通过实际工具入口、真实 12306 数据和临时 SQLite 验证。计划乘车日为 2026-12-15，采价日为 2026-11-26，北京南至上海虹桥 G1 二等座参考价为 ¥795。覆盖缺报价、下一日在售票价、无参考日余票仍可估算、三天边界和页面展示。全库回归 243 项、固定模型评测 14 项通过。

## 后续改动 · 小红书双排序与评论线索

`search_notes` 用同一个关键词并发请求综合和最多点赞，继续使用现有客户端池和登录检查复用。按笔记 ID 去重，保留综合排序顺序，再补入点赞排序独有的笔记。单路失败或超时时保留另一路结果，并记录缺失的排序与原因。搜索与登录检查共用原有单工具时限。 [搜索适配器](../../travelagent/providers/insights.py) · [MCP 筛选参数](https://github.com/xpzouying/xiaohongshu-mcp/blob/main/mcp_server.go)

`read_note` 从详情自带的一级评论中挑选最多 5 条，优先保留含预约、排队、门票、交通等具体信息的陈述，按正文去重。仅传评论文本及可得的发布时间。评论随笔记作为历史资料，供 Agent 发现需要进一步核实的线索。 [工具说明](../../travelagent/tools.py) · [MCP 详情响应](https://github.com/xpzouying/xiaohongshu-mcp/blob/main/docs/API.md)

真实小红书 MCP 以「宁波 天一阁 预约 攻略」复测，两路各返回 20 张卡片，去重后保留 38 篇。抽查一篇笔记的详情随附 3 条一级评论，筛出 1 条供模型参考。另一次联调出现登录检查超时。受控回归验证单路超时时另一条已返回的结果仍可保存。全库 245 项测试和四期 14 项固定模型评测均通过。

2026-12-08 搜索卡片新增 `sort_ranks`。同一笔记只有一张卡片，各路排名按上游位置从 1 开始记录。首次规划先并发读两篇覆盖不同核心需求的笔记首段。首批多发的详情请求会标记为延后，后续由模型根据首批正文决定是否重发。停车、菜单等细节留到检查首批正文后按缺口补读。资料够用时可在两篇停止，通常最多读 5 篇不同笔记。 [提示词](../../travelagent/runtime.py) · [搜索适配器](../../travelagent/providers/insights.py)

使用当前真实模型和固定南宁笔记验证。两轮均先并发读路线和亲子攻略。首批已提供停车场名称和位置时，两篇后发布候选；首批缺停车资料时，只补读停车笔记。另用固定模型验证同批发出第三篇时不调用上游，下一模型轮可按需发出。342 项代码测试通过。

## 后续改动 · 增加笔记阅读与二级评论

2026-11-26。首次规划在相关资料和运行预算足够时，优先阅读 3 至 5 篇互补笔记。搜索仍按综合与最多点赞取卡片并去重。关键笔记需要进一步核实评论线索时，可将 `read_note.expand_replies` 设为 `true`。省略该参数时沿用基础详情请求，并保留响应已有的子回复。 [提示词](../../travelagent/runtime.py) · [工具定义](../../travelagent/tools.py)

本机 MCP 的工具定义已确认支持 `load_all_comments`、`click_more_replies`、`limit` 和 `reply_limit`。展开时请求最多 10 条一级评论，`reply_limit=20` 会让供应商跳过回复数超过 20 的楼层。适配器把返回的 `subComments` 保留在对应父评论的 `replies` 下，每篇最多 10 条相关父评论，每条最多 20 条去重后的回复。各级评论正文沿用 300 字符上限，仅保留文字及可得的发表时间。子回复中的旅行线索也可以让父评论进入候选。 [适配器](../../travelagent/providers/insights.py) · [上游参数](https://github.com/xpzouying/xiaohongshu-mcp/blob/main/mcp_server.go#L1476-L1491)

复跑 255 项 `unittest`，全部通过，无跳过。二级评论测试使用模拟供应商和临时 SQLite，通过工具执行入口确认展开参数、父子关系和保留上限。固定模型的四期全量 16 例通过。首次全量运行中，新增测试误带了上一测试的断言，移回后全量复跑通过。本次核对了本机 MCP 的工具定义，真实模型读篇数、真实笔记回复覆盖及浏览器未单独验证。 [工具测试](../../tests/test_agent_tools.py)

## 后续改动 · 基准行程去重和历史资料按需回读

统一 Agent Loop 本轮只在 `revision_context.previous` 装载基准行程全文。`business_state.versions` 提供版本索引，`read_itinerary_version` 可回读本会话的整个旧版或交通、住宿等部分。历史用户消息投影为原用户事件，保留选择输入和等待关联。大于 8,000 字符的历史工具结果在存在可回读引用时传状态、引用及适用条件，候选发布结果保留原内容，正在执行的本轮保留完整工具输出。投影用于模型调用与输入计量。原业务记录、HTTP 行程视图和 SDK 检查点保留原有存储口径。 [上下文投影](../../travelagent/agent_context.py) · [版本回读](../../travelagent/tools.py)

自贡原始检查点在离线固定模型对照中，从 176,423 降到 74,366 个估算 token，相同行程全文从四份减到一份，修复后进入首个模型调用。历史前缀改变后的真实模型缓存收益需单独比较。 [坏例与评测](../badcases/BC-003-zigong-context-limit.md)

## 后续改动 · 当前行程与历史行程展示

页面直接展示最近保存的「当前行程」，较早保存的行程按从新到旧放入默认折叠的「历史行程」。历史条目优先使用已有行程名称，缺少名称时按保存顺序提示。住宿有变化时继续显示变更前后的酒店名。页面内部仍使用版本关联提交替换请求，行程回看和比较继续使用现有接口。 [行程页面](../../travelagent/index.html)

## 后续改动 · 本轮决定说明

规划提示词要求在回复里解释本轮新增或变化的关键决定。用户作出的决定注明依据哪项用户要求，Agent 作出的决定简述相关约束、事实或取舍。修订沿用本轮范围。 [统一规划提示词](../../travelagent/runtime.py#L190)

## 后续改动 · 多日候选检索覆盖

已知行程天数和范围用于组织笔记查询。发布候选前按实际游玩时段、区域和节奏核对覆盖，缺口按日期或区域补查。多日路线和分区短攻略可互相补充。 [南宁坏例与验证](../badcases/BC-006-nanning-multiday-note-discovery.md)

## 后续改动 · 线路中的景点候选

`present_candidates` 的工具说明按可独立选择的地点发布景点卡。多地点路线可放在候选说明里，通常随景区一起游览的内部子点留在该景区说明。用户明确要求选择整条路线时单独说明路线方案并请用户确认。 [候选工具](../../travelagent/tools.py#L502) · [南宁候选粒度回归](../badcases/BC-006-nanning-multiday-note-discovery.md#真实来源复跑--候选粒度)

## 后续改动 · 酒店品牌、连锁和预算搜索

按城市筛选和按完整店名核对共用 `search_hotels`。连锁标签分别查询，合并门店和命中类别，保留各类别失败状态。每房每晚上限按列表参考价初筛，缺价门店单列。门店确认和选店后的报价仍分别核对。 [工具定义](../../travelagent/tools.py#L244)

346 项单元测试通过。认证 HTTP 固定回放的原有选店查价、优先指定品牌、连锁且限价三个案例均通过，核对保存的双床房及关联证据。真实 RollingGo 以南宁、2027-02-09、两位成人一晚复查，品牌筛选返回 8 家，300 元限价返回 4 家，连锁与限价组合去重后返回 4 家。城市搜索的这些候选缺少可单独核验的城市证据，均保留位置待核实。 [回放报告](../../.local/hotel-search-filters-final)

真实模型配固定来源复跑了上述三个案例。品牌案例将用户输入和品牌筛选夹具对齐为「全季酒店」，仍使用合成门店和报价。新参数检查通过，模型在品牌案例传入 `brands=["全季酒店"]`，在连锁限价案例传入 `chain_only=true` 和 `max_nightly_price_fen=30000`。三个案例均拿到并保存双床房报价，但选中后只核对了高德，未按完整店名重查 RollingGo，完整流程判为未通过。两个新案例进入候选选择等待，固定脚本的预期是澄清等待。 [品牌复跑](../../.local/hotel-search-filters-real-brand-align/nanning-hotel-brand-preference.json) · [连锁和旧案例复跑](../../.local/hotel-search-filters-real-validation)

## 后续改动 · 暂停酒店双来源同名核验

按用户决定暂停同名门店核验。选店后复用搜索结果中的 `hotelId` 查价，报价与门店的位置证据分别记录。位置缺证仍待核实，搜索仍排除明确异地门店。同名候选的选择澄清继续按地址区分。第二版南宁回归用例检查选店后无需重搜或调用高德，仍能获取并保存双床房报价。5 条相关固定回放通过。品牌偏好和连锁限价两条真实模型配固定来源的回放均通过，两个案例均只调用一次酒店搜索工具和一次报价工具。 [固定回放](../../.local/hotel-quote-without-recheck/fixed-explicit) · [真实模型回放](../../.local/hotel-quote-without-recheck/real-explicit)

## 后续改动 · 移除酒店门店核验

移除酒店搜索中基于城市和地址的核验、分类和过滤，以及对应的提示词。搜索保留供应商原城市、地址和门店 ID，用户按地址区分同名候选，选店后按 ID 查价。原异地门店回归改为核对供应商候选原样保留，并只对用户指定的杭州门店查价和保存。

346 项单元测试和 26 个固定评测通过。坏例集 4 个通过，宁波每日景点数与南宁分组航班这两条原失败基线重现。真实模型配固定来源的品牌和连锁限价案例均复用选中门店 ID 直接查价。品牌案例通过，连锁限价案例保存的报价 ID 与原证据 ID 不同，报价留存检查未通过。 [固定回放](../../.local/hotel-verification-removed/evaluation-final) · [真实模型回放](../../.local/hotel-verification-removed/real)
