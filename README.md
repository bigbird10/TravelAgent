# TravelAgent

本机旅行决策助手。三期支持多用户登录和私有旅行会话，沿用统一 AgentScope Agent Loop 和只读供应商连接。Harness 管理运行预算、等待、取消、恢复和 SQLite 存储。

## 三期本机启动

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=cryptography -e '.[web,agent]'
python -m scripts.manage_accounts create alice
python -m travelagent.serve
```

从项目根目录运行。浏览器访问 `http://127.0.0.1:8000`，登录后首页直接显示新的对话窗口，发送第一条消息时创建会话。点击侧边栏的「历史规划」进入历史列表，再选择记录继续对话。手机端从「行程菜单」打开侧边栏。不同账号需要同时使用时，使用独立浏览器配置。已有虚拟环境可直接激活。需要带入二期旧行程时，先执行下文迁移步骤，再开通账号。

登录后点击侧边栏中的「旅行偏好」，可保存、修改或删除跨行程复用的默认偏好。也可在聊天里提出长期变更，再按页面提示确认。本次明确提出的要求优先。 [账号偏好说明](docs/account-preferences.md)

应用从根目录 `.env` 加载 `ANTHROPIC_BASE_URL`、`MODEL_ID`、`LLM_API_KEY`，同名进程环境变量优先。保持 TLS 校验，模型及 SDK 隐式重试关闭。

七期可用独立命令对内置的 E–H 合成样本做后台评审。选择 `anthropic-api-v1` 时，用 `TRAVELAGENT_REVIEW_MODEL_ID` 显式指定评审模型，并用 `--api-endpoint` 确认与现有 `ANTHROPIC_BASE_URL` 一致的完整 HTTPS 地址。命令沿用该地址已配置的 `LLM_API_KEY`，评审输出保存在 `--ledger` 指定的本机评估库。服务启动流程独立。 [七期评审命令与验证](docs/phase7/implementation.md#python-直连模型后台评审)

三期启动器输出带请求和运行关联的脱敏本地日志，HTTP 日志仅记录请求 ID、状态和耗时。本地运行记录分别保存服务商用量和应用输入预算峰值。服务商缺失或不完整的用量由结构化指标标明，旧记录沿用原格式。Langfuse Cloud 默认关闭，可在三期启动时显式启用。 [四期观测设计](docs/phase4/architecture.md)

| 可选来源配置 | 用途 |
|---|---|
| `TRAVELAGENT_XHS_MCP_URL` | 本机小红书 MCP，需已登录 |
| `TRAVELAGENT_XHS_MCP_CONCURRENCY` | 统一 Agent Loop 的小红书请求并发上限，默认 `2`。设 `1` 使用单客户端串行，修改后重启 |
| `AMAP_MAPS_API_KEY` | 地点、天气和路线，同 Key 串行 |
| `ROLLINGGO_API_KEY` | 酒店门店及一间房的只读报价 |
| `VARIFLIGHT_API_KEY` | 飞常准航班、舱位参考价和座位数快照。修改后重启服务 |
| `TRAVELAGENT_FLIGHT_PRICE_COMPARE` | 默认关闭。设为 `1` 后启用 FlightPriceCompare 4.0.3 辅助查价。先安装 `flight-compare` 可选依赖，修改后重启服务 |
| `TRAVELAGENT_RAIL_MCP_EXECUTABLE` | 已安装 `mcp-server-12306` 的绝对路径，使用时明确车站名 |
| `TRAVELAGENT_DB` | 二期和一期旧入口使用的 SQLite 路径，默认 `travelagent.db` |

统一 Agent Loop 的小红书搜索在服务进程内复用已确认的登录状态，有效期 60 秒。并发搜索合并同一轮缓存刷新，收到明确的授权失败后，下次搜索重新检查登录。搜索和详情共用并发额度，每个在途请求使用独立的 MCP 客户端。工具排队计入单数据工具时限。调用取消后，已经发出的阻塞请求占用的额度会在请求退出后释放。每次用相同关键词请求「综合」和「最多点赞」，按笔记 ID 去重并保留各路排名，单路失败或超时后保留另一路卡片。首次规划先并发读取两篇主题互补的笔记首段，再按正文暴露的信息缺口补读，资料够用时即可停止。3 至 5 篇是按需阅读的预算。详情最多保留 10 条相关一级评论，每条最多 20 条二级回复。关键笔记可按需展开回复，供应商可能跳过回复数超过阈值的楼层。

小红书笔记配图按需读取。本机使用智谱 Anthropic 兼容入口和 `glm-5.3-flash` 时，`read_note` 返回图片总数、可用图号和会话内引用。Agent 根据正文长度、「见图」提示或旅行信息缺口选择具体图片，`read_note_image` 只将选中的公开小红书图片 URL 传给智谱，返回识别文字及对应图号的历史证据。此工具使用通用数据工具时限。图片 URL 留在会话私有来源记录，不进入工具结果或观测导出。

统一 Agent Loop 的机票查询使用飞常准 Aviation MCP。出发端和到达端分别确定查询范围。用户只给城市时用城市 IATA 三字码查询，允许该城市所有机场。用户明确指定机场的一端同时使用机场和所属城市代码。去程和返程分别按单程查价，采用的航班随行程保存。舱位参考价、基建费和燃油费分列。默认展示成人参考价。全团费用和实际可订座位按待核实处理。飞常准按方向计费，每次查价 25 积分（¥0.25）。 [飞常准工具及计费说明](https://ai.variflight.com/zh/docs/aviation)

FlightPriceCompare 可用 `python -m pip install -e '.[flight-compare]'` 安装到同一服务环境。打开配置后，经济舱查询在飞常准该方向缺价或指定起飞时段时补查国内直飞。去返可以分别指定时段。报价展示平台及起步价标记，税费、舱位、全团费用和可订座位缺少依据时保留待核实。指定机场时只使用返回中能够确认机场的航班。补查通过本地子进程仅向供应商传送查询城市、日期、时段及排序方式。 [FlightPriceCompare 服务说明](https://www.modelscope.cn/mcp/servers/mako2026/FlightPriceCompare)

高铁出行日期超出预售期时，统一 Agent Loop 按北京时间从明天起查询最多三天的在售日期，优先使用最早取得的同车次、同区间和同席别票价估算。采价日和计划乘车日分开记录，计划日班次和余票继续待核实。没有匹配参考价时费用保留未知。

三期使用下列配置。服务启动期间独占三期库，同一数据库只启动一个 worker。账号管理、迁移和备份使用同一把锁。请避免多个入口并行使用同一高德 Key。

| 配置 | 默认值与用途 |
|---|---|
| `TRAVELAGENT_EVALUATION_CAPTURE` | 默认 `0`。设为 `1` 后在多用户入口记录七期本机规则所需的最小事实，评估由独立命令显式启动。 [七期实施](docs/phase7/implementation.md) |
| `TRAVELAGENT_MULTI_USER_DB` | `travelagent-multi-user.db`，与二期数据库分开 |
| `TRAVELAGENT_MULTI_USER_MODE` | `local`，云端部署时显式设置为 `cloud` |
| `TRAVELAGENT_MULTI_USER_LISTEN_PORT` | `8000`。监听地址固定为 `127.0.0.1` |
| `TRAVELAGENT_MULTI_USER_ORIGIN` | 本机按端口生成回环 HTTP Origin，云端必须显式设置 HTTPS Origin |
| `TRAVELAGENT_MULTI_USER_TRUSTED_PROXIES` | 本机留空，云端填入同主机代理的连接 IP |
| `TRAVELAGENT_MULTI_USER_PROVIDER_CREDENTIAL_ENVIRONMENT` | 可选的非秘密环境标识。固定值允许有效私有引用跨重启使用。换部署环境或供应商凭证时使用新值 |


### Langfuse Cloud

安装可选依赖。

```bash
.venv/bin/python -m pip install -e '.[observability]'
```

根目录 `.env` 使用 `LANGFUSE_BASE_URL`、`LANGFUSE_PUBLIC_KEY` 和 `LANGFUSE_SECRET_KEY` 指向同一个 Cloud 项目。地址应为项目所在区域的官方 HTTPS 根地址。设置 `TRAVELAGENT_LANGFUSE_ENABLED=1` 后，三期服务在下一次启动时接入；设为 `0` 可关闭。进程同名变量优先，二期和一期入口不使用该开关。 [Cloud 区域地址](https://langfuse.com/security/data-regions)

导出范围是新运行的脱敏指标。业务、存储和本地日志独立执行，初始化或发送失败会留下脱敏状态。应用使用正式依赖中的 SDK 版本和已配置项目的访问与保留设置。 [四期观测设计](docs/phase4/architecture.md)

设置 `TRAVELAGENT_LANGFUSE_TOOL_IO=1` 后，新进程将工具摘要写入 Langfuse 节点的 Input / Output。该开关默认关闭，并依赖 Cloud 导出已开启。工具 Metadata 的 `model_call` 对应同一 trace 下 generation 的 `call`。 [工具 I/O 白名单](docs/observability-evaluation-handoff.md#工具-io-白名单)

`TRAVELAGENT_LANGFUSE_NOTE_QUERY_SUMMARY=1` 可在新进程的 `search_notes` Input 中增加时长类别、是否有关键词、偏好项数量和白名单主题。该选项默认关闭，并依赖已开启工具 I/O。 [笔记搜索摘要](docs/observability-evaluation-handoff.md#工具-io-白名单)

在项目根目录运行 `.venv/bin/python -m scripts.inspect_latest_run`，可用只读连接查看整个多用户库最新用户事件。新运行的 `model_steps` 按模型调用编号列出回复正文和工具调用 ID，`tools` 中可按 `model_call` 核对完整工具输入输出。旧运行仍使用 `model_messages` 中的 SDK 消息。`final_reply` 是页面使用的回复，`output_expired` 标记过期工具结果。`--db` 可指定数据库路径。 [查看脚本](scripts/inspect_latest_run.py)

用 `.venv/bin/python -m scripts.inspect_run_trace` 查看本地脱敏诊断。支持按会话、运行和模型调用筛选，可查看压缩前后输入估算、缓存用量、工具排队、失败和重试。 [查询及评测说明](docs/run-diagnostics.md)

多用户页面通过 SSE 显示运行、重试、等待和保存进度。云端反向代理应允许事件流逐块返回。 [运行事件与验证口径](docs/run-events.md)

## 账号、迁移与备份

停止三期进程后可使用以下账号命令。创建、改密在终端输入密码，停用及改密会撤销该账号的登录令牌。

```bash
python -m scripts.manage_accounts create alice
python -m scripts.manage_accounts reset-password alice
python -m scripts.manage_accounts disable alice
```

迁移旧行程时先干净停止二期，将三期数据库配置为尚不存在的文件。初始化完成后创建账号，预览会话 ID 与账号 UUID，再提交 JSON 映射，例如 `{"旧会话ID":"用户UUID"}`。源库保留。

```bash
python -m scripts.migrate_sessions init /path/to/phase-two.db
python -m scripts.manage_accounts create alice
python -m scripts.migrate_sessions preview
python -m scripts.migrate_sessions assign /path/to/owners.json
```

备份和恢复均离线执行。恢复前将三期数据库路径设为新的文件，恢复成功后使用该路径启动，账号需要重新登录。

```bash
python -m scripts.manage_backups backup /path/to/snapshot.db
TRAVELAGENT_MULTI_USER_DB=/path/to/restored.db python -m scripts.manage_backups restore /path/to/snapshot.db
```

## 云端部署配置

云端使用与本机相同的启动命令。将三期数据库路径指向持久磁盘，单独配置模型与供应商凭证。跨环境恢复请使用新的供应商凭证环境标识。云端上线仍延期。

```dotenv
TRAVELAGENT_MULTI_USER_MODE=cloud
TRAVELAGENT_MULTI_USER_DB=/srv/travelagent/data/sessions.db
TRAVELAGENT_MULTI_USER_ORIGIN=https://travel.example.com
TRAVELAGENT_MULTI_USER_TRUSTED_PROXIES=127.0.0.1
```

在同主机的 Nginx HTTPS 虚拟主机中转发到回环端口。代理覆盖请求中的转发头，应用校验 Host、Origin 和原始代理连接地址。下例假设 HTTPS 使用默认端口，代理直接接收客户端连接。

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 180s;
}
```

## 旅行运行与旧入口

未配置来源时，工具向模型返回不可用状态，模型说明缺口或询问用户是否手动提供信息。小红书当前仅支持首页检索，铁路受预售窗口限制；报价与路线均为查询快照，未知必要费用保留未知。

铁路 MCP 可安装到项目独立环境：

```bash
.venv/bin/python -m venv .rail-venv
.rail-venv/bin/python -m pip install --only-binary=cryptography mcp-server-12306
```

在 `.env` 将 `TRAVELAGENT_RAIL_MCP_EXECUTABLE` 设置为 `.rail-venv/bin/mcp-server-12306` 的绝对路径，然后重启应用。应用通过 stdio 自动启动该程序，无需另开 HTTP 端口。独立环境已加入忽略规则。

页面支持澄清回复、候选选择、行程与来源、历史版本、比较及换酒店，也可直接发送自然语言修改。执行时显示状态，可取消；中断或失败后可继续。等待用户期间释放模型和供应商资源。二期未增加单步业务检查、纠错循环或上下文压缩。

已显式归属的旧会话可在三期继续，保留选择、锁定及仍可得的辅助资料。行程来源快照不随短期工具资料到期清除。

单个会话仅一个执行实例，新需求可取消旧执行。二期入口可用 `uvicorn travelagent.main:create --factory --host 127.0.0.1`。一期对照入口使用 `uvicorn travelagent.main:create_legacy --factory`。各入口使用独立数据库。

HTTP 保留 `/sessions/{session_id}` 接口族，原 intake、selection、replacement、lodging、retry、reselect 等请求继续使用，新增 reply、continue、cancel、compare、pace 和 delegation。请求可携带 revision 和 waiting_id，旧请求未带 revision 时在接收时绑定当前版本。过期修订号返回 409。`Idempotency-Key` 为 1–128 个可见 ASCII 字符，同内容重放不重复执行并返回当前会话视图；同键不同内容返回 409。客户端收到 `X-Request-ID` 可关联日志。

将 `travelagent.telemetry` 日志级别设为 INFO 可查看模型首段、结束、供应商调用和运行耗时，使用 request_id、event_id、run_id、tool_call_id 关联。日志排除用户原文、参数、密钥、Cookie、详情令牌及供应商原始错误。

执行测试：

```bash
python -m unittest discover -s tests -v
```

测试主要使用固定模型和模拟来源，不代表真实模型、供应商及浏览器的全部验证范围。实际范围见[二期实施记录](docs/phase2/implementation.md)。文档导航见[文档目录](docs/README.md)，当前设计与任务见[二期架构](docs/phase2/architecture.md)和[任务清单](docs/phase2/tasks.md)。

三期复用以下运行预算配置：

| 配置 | 默认值 | 含义 |
|---|---|---|
| `TRAVELAGENT_AGENT_ENGINE` | `harness-v1` | 二期引擎标识，目前只支持此值 |
| `TRAVELAGENT_AGENT_RUN_TIMEOUT` | `45` | 单轮执行总时限，秒，不含用户等待 |
| `TRAVELAGENT_AGENT_MODEL_TIMEOUT` | `40` | 单模型调用时限，含流式读取，秒 |
| `TRAVELAGENT_AGENT_TOOL_TIMEOUT` | `25` | 通用数据工具时限，秒，包含小红书搜索的登录检查和供应商排队 |
| `TRAVELAGENT_AGENT_READ_NOTE_TIMEOUT` | `36` | 小红书笔记读取时限，秒，包含供应商排队。底层单 HTTP 请求响应时限仍为 20 秒 |
| `TRAVELAGENT_AGENT_MAX_MODEL_CALLS` | `12` | 单轮模型调用上限 |
| `TRAVELAGENT_AGENT_MAX_TOOL_CALLS` | `24` | 单轮业务工具调用上限 |
| `TRAVELAGENT_AGENT_INPUT_TOKEN_LIMIT` | 模型窗口的 80% | 含工具定义的模型输入上限。装载基准行程和历史资料的精简视图后，超限时保留进度并结束 |

数值配置必须为有限正数，次数和 token 上限必须为整数。模型连接和来源凭证继续使用既有配置，TLS 校验和隐式重试约定保持。单库仅支持一个服务进程；重启时未完成运行标记为 interrupted，由用户继续。已完成来源结果保留，因中断重发的只读请求作为新工具调用记录。

一期或二期可使用以下命令清理规划会话、历史行程及工具缓存。先停止应用。

```bash
# 预览，不删除数据
.venv/bin/python scripts/clear_planning_cache.py --dry-run
# 默认先备份到 .local/backups，再清理
.venv/bin/python scripts/clear_planning_cache.py
# 也可以明确指定数据库
.venv/bin/python scripts/clear_planning_cache.py --db /path/to/sessions.db
```

脚本从项目根目录 `.env` 读取 `TRAVELAGENT_DB`，进程环境变量优先，`--db` 优先于二者。不存在的数据库不会创建；检测到运行中的规划或一期未完成检查点时拒绝清理。清理不调用 Store 的启动恢复逻辑，不触碰代码、配置和凭证；浏览器 localStorage 中的会话 ID 和勾选草稿仍保留。清理后启动应用并刷新页面即可开始新规划。备份包含原会话及工具资料，请保存在本机。
