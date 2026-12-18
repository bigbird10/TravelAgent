# 铁路模型协议实施记录

2026-12-15 已实施。[原方案](query-rail-protocol-plan.md)。

`rail_context.py` 提供铁路模型副本投影，复用 `structured_context.py`、数据工具返回、历史消息和证据回读入口。`options/reference_options` 按保存证据的唯一身份和完整业务内容匹配，删除内嵌证据，保留价格、日期、规范化车站及席别等业务内容，关联 `evidence_id`。轻量目录保留ID、原引用和证据状态；批次source、meta.currency/unit以及scope人数/方向承载同值公共字段，逐项不同值保留。映射冲突或缺ID保留原项并给有界提示；旧空值/畸形列表保守保留。

完整SQLite结果、HTTP来源、版本来源和SDK控制元数据不反向采用轻量目录。显式单证据回读保留完整单条data；轻量索引不能在原保存期限后冒充可用来源。可信提交从本机活动记录或历史来源补全完整铁路证据；参考预算项按唯一可信铁路证据恢复quote_scope的实际采价日、planned_date、班次区间席别与单位，覆盖同ID伪造值，无法唯一确认时不猜配。

## 时间与覆盖语义

- `expires_at` 沿用原7天本机保存期限。`freshness_expires_at` 从原查询时刻加30分钟计算，并不晚于已知保存期限；`freshness_status` 为within_window/stale/unknown。无法解析或无时区的旧查询时间为unknown，不用回读时间补算。该窗口仅是应用复核策略，不是12306票价、余票有效保证。
- 首次、幂等、整份/单证据/别名回读、历史模型请求和重启恢复均不续期。历史投影按当前时钟重算状态及相关提示，旧within_window不永久保留；不改原verified/estimated/供应商失败状态。已过复核窗仍可作历史快照，核实时由Agent按需新查，不自动刷新。
- 新增 `departure_status=upcoming/departed/unknown` 是模型侧可选性提示，依据各条实际departure原时间重算。departed不得当作当前可选班次；参考项该字段描述采价日班次，不代表计划日可订。已过出发时刻不删除历史事实或伪造供应商失败。
- 原coverage不存在时不生成。存在时保留partial与四项覆盖计数；未知库存、缺日与错误非空时保留；跨日/缺日保留queried_dates。不能从明确scope边界完整还原时，以effective_window保留规范化起止（包含单边默认补齐和跨午夜）；保留partial_coverage缺失说明。原完整coverage仍在SQLite。
- 超预售期仍为outside_presale_window，options为空，参考项仍仅estimated；采价日留在选项，planned_date仅在等于scope.date时省略。没有补余票或人数可满足承诺。

供应商 `providers/rail.py`、筛选、排序、最多3候选班次查价、参考1～3天采样及7天Store口径未修改。工具说明与Runtime系统指令同步了继承、单证据关联、预算字段、参考计划日期、保存期限/复核窗和已出发语义。既有host测试改用meta.unit/scope.direction读取继承字段，未修改评测夹具。

## 实际定向验证

均为本机模拟transport/固定模型与临时SQLite，没有业务库访问：

| 命令范围 | 结果 | 日志 |
| --- | --- | --- |
| `.venv/bin/python -m unittest discover -s tests -p test_rail_protocol.py -v` | 7项通过 | `/tmp/travelagent-rail-protocol.log` |
| 同命令 `-p test_rail.py` | 10项通过 | `/tmp/travelagent-rail-adapter.log` |
| 同命令 `-p test_structured_tool_protocol.py` | 14项通过 | `/tmp/travelagent-rail-structured.log` |
| 同命令 `-p test_application_tool_protocol.py` | 5项通过 | `/tmp/travelagent-rail-application.log` |
| `PYTHONPATH=tests .venv/bin/python -m unittest -v` 指定AgentToolTests三项铁路host/禁用来源测试 | 3项通过 | `/tmp/travelagent-rail-host.log` |

共39项通过。铁路协议专项覆盖生产Rail适配器、正式Toolkit、Harness固定模型及认证HTTP：首次/重放/整份/单证据/别名、跨复核窗/已出发/unknown/重启到期/跨会话与跨账号、参考采价与计划日期恢复、可信提交、完整HTTP来源与版本、跨午夜coverage、畸形旧值及重复投影稳定。适配器10项继续覆盖限额、筛选、排序、无匹配/无余票/未知库存/缺价、跨日缺日、参考无结果与原失败行为。

同一合成3报价结果完整JSON为4933字节，模型JSON为2129字节；供应商调用仍为1次班次+3次查价。此数值仅为该合成回执，不是整个模型请求或token估算；未开展完整输入序列成本对照或质量评分。

未跑全量回归、evals/v01批次、真实模型/供应商或浏览器验证。没有新增缓存、会话账本、自动修复或固定刷新流程。
