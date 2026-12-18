# TravelAgent 三期实施记录

## 2026-11-22 第 1 轮 · M01–M02

### 公共契约和配置

- `travelagent/contracts/sessions.py` 定义 `AuthenticatedUser`、`SessionScope`、`CreateSessionRequest`、`SessionSummary`、`SessionCursor` 和 `SessionPage`。创建请求体为空，使用可选的 `Idempotency-Key`。列表游标使用 `last_activity_at` 和 `session_id`，按该组合倒序做排他读取。HTTP 序列化和路由在后续轮次接入。事件、修订号及等待点沿用现有执行契约。
- `MultiUserConfig.from_env()` 读取 `TRAVELAGENT_MULTI_USER_` 前缀下的配置。本轮只提供配置解析，现有应用工厂仍使用二期配置。

| 后缀 | 默认值及约束 |
|---|---|
| `MODE` | `local`，显式选择 `cloud` 可使用代理配置 |
| `LISTEN_HOST`、`LISTEN_PORT` | `127.0.0.1`、`8000`。两种模式均绑定回环，云端代理与应用同主机 |
| `ORIGIN` | 本机按监听端口生成回环 HTTP Origin。云端显式指定规范的小写 HTTPS 域名 Origin |
| `TRUSTED_PROXIES` | 本机为空，云端填写逗号分隔的代理 IP |
| `DB` | `travelagent-multi-user.db`，解析为绝对路径并与二期 `TRAVELAGENT_DB` 分离 |
| `PROVIDER_CREDENTIAL_ENVIRONMENT` | 可选的稳定非秘密部署标识。私有引用的标识存取及匹配由 M07 接入，旧记录的显式绑定由 M09 接入 |

- 两种配置派生独立的 Cookie 名，云端配置要求 Secure Cookie。HTTP 设置 Cookie 和请求来源校验由 M04 接入。

### 增量存储

- `MultiUserStore` 复用现有业务和执行表。以事务新增 `users`、`login_tokens`、`session_directory`、`session_creations`。打开已有库后，原会话可按原内部路径读取，未映射会话不会进入多用户目录。
- 提供 `create_account()` 和 `find_account()`，由调用方传入规范化登录名和派生密码记录。登录和令牌操作由 M03 完成。
- `create_session()` 将服务端 UUID、目录、空业务状态及可选幂等记录一次提交。相同用户和键重放原创建摘要。 `list_sessions()` 支持按账号分页，并查询最近运行状态。 `resolve_session()` 仅为拥有且账号有效的会话返回作用域。已有事件路径的调用方接线和事务级归属检查由 M06 完成。

### 验证记录

- `.venv/bin/python -m unittest discover -s tests -p test_multi_user_store.py -v`，8 项通过。使用临时 SQLite 覆盖账号查找、并发创建及重放、账号隔离、游标边界、运行状态、创建回滚、旧行程兼容和部署配置。
- `.venv/bin/python -m unittest discover -s tests -v`，184 项通过，无跳过，耗时 11.429 秒。包含既有 HTTP、Harness、AgentScope 受控运行和存储回归。
- 本轮三期范围为契约、配置及存储调用。三期 HTTP、浏览器交互、云端运行和真实供应商联调随各自接入轮次开展。

## 2026-11-22 第 2 轮 · M03–M04

### 账号管理和凭证

- 本机管理员从项目根目录运行以下离线命令。配置取自三期环境，进程变量优先于根目录 `.env`。创建和改密从终端交互输入密码，至少 12 字符，最多 1,024 UTF-8 字节。账号名经过 Unicode NFKC、去除首尾空白和大小写归一，以用户 UUID 保持身份稳定。

```bash
.venv/bin/python -m scripts.manage_accounts create alice
.venv/bin/python -m scripts.manage_accounts reset-password alice
.venv/bin/python -m scripts.manage_accounts disable alice
```

- 离线操作使用数据库旁的独占锁文件，与后续启动入口共用锁。账号管理打开 Store 时跳过运行恢复和资料清理。改密或停用与该账号的令牌清理在同一事务执行，改密保留账号原停用状态。
- 密码记录保存随机盐和版本化 scrypt 派生值。登录签发随机 32 字节令牌，只持久化 SHA-256 摘要及有效期。令牌在签发后 24 小时过期，同浏览器成功重新登录时替换上一令牌。签发写入再次检查账号启用状态和用于校验的密码记录，拒绝在并发改密后签发过时令牌。
- 单 worker 进程内使用 60 秒固定窗口，每个规范化登录名最多 5 次，每个客户端地址最多 30 次。正常登录和失败尝试均计数，进程重启后窗口重新计数。限速返回 429，其他认证失败统一返回 401 和相同错误正文。

### HTTP 与接入

- `travelagent.http.create_multi_user_app(auth, config)` 接入 `POST /auth/login`、`GET /auth/me` 和 `POST /auth/logout`。登录接受 JSON 格式的 `login_name` 和 `password`，返回公开身份。身份依赖只从登录 Cookie 解析用户。响应使用 `Cache-Control: no-store`。
- 中间件检查 Host 与配置 Origin 的 authority。写请求要求精确匹配的 Origin。本机检查原始直连地址为回环地址并忽略转发头。云端从原始可信代理连接读取单个 `X-Forwarded-For` 和 `X-Forwarded-Proto: https`。后续启动入口需要禁用 Uvicorn 转发头自动处理中间件，使应用保留原始连接地址。代理须覆盖客户端传入的转发头。
- Cookie 使用部署专用名称、`HttpOnly`、`SameSite=Lax` 和主机专用作用域，云端额外使用 `Secure`。现有生产工厂仍启动二期入口，三期旅行会话尚未接线。

### 验证记录

- `.venv/bin/python -m unittest discover -s tests -p test_multi_user_auth.py -v`，7 项通过。覆盖认证 HTTP、本机和代理接入策略、令牌轮换与过期、限速、改密和停用撤销、离线锁及账号管理不触发运行恢复。
- `.venv/bin/python -m unittest discover -s tests -v`，191 项通过，无跳过，耗时 15.019 秒。认证 HTTP 使用 FastAPI TestClient 和临时 SQLite。未启动真实代理或执行浏览器实测。

## 2026-11-23 第 3 轮 · M05–M07

### 会话 API 与归属

- `create_multi_user_app(auth, config, harness=...)` 使用同一个 MultiUserStore 接入会话和认证。 `POST /sessions` 接受空请求体或空 JSON 对象及可选 `Idempotency-Key`，返回 201 和创建摘要。 `GET /sessions` 返回 `items` 和 `next_cursor`，默认 20 项，范围 1–100，可用 `cursor` 查询下一页。
- 三期复用二期会话读取、辅助资料、来源结果和事件接口。公共依赖先认证账号，再解析已授权会话作用域。未登录返回 401，未知和他人会话均返回 404。事件 JSON 在作用域解析后读取。
- Harness 在幂等查询和运行调度前校验会话作用域，MultiUserStore 在事件事务内再次核对存在性和归属。任务仍按会话 ID 管理，保留原修订、等待接续和取消语义。
- 目录从最近运行读取状态，接受新事件时在同一事务更新最近活动时间。重放和过期修订均不推进活动时间。业务状态写入结构化目的地后，同事务更新目录标题。

### 来源隔离

- 会话读取和工具宿主沿用会话内查询，模型不能通过工具参数选择其他会话。页面回看的行程和来源快照仍在 `versions[].result` 中，辅助上下文及工具结果按原期限访问。
- 共享 SQLite 私有引用表增量加入 `credential_environment`。三期记录和读取时同时匹配会话、当前凭证环境和原到期时间。旧引用保持原记录，未标记环境的引用在三期入口不可用，显式绑定留待 M09。配置固定环境标识可跨重启继续使用未到期的引用，省略配置时只在本次启动中可用。
- 三期会话 HTTP 已支持工厂内接入。面向用户的页面、离线迁移、生产启动与部署接线分别在第 4–5 轮交付。

### 验证记录

- 多用户专项覆盖创建幂等及分页、公开与私有来源隔离、等待及回复、目录标题和活动更新、旧修订保护、跨账号取消对执行中会话无影响、凭证环境及资料到期。使用 TestClient、ASGITransport、固定运行时和模拟供应商。
- 初次全量运行中，资料过期用例推进测试时钟后也使 24 小时登录令牌过期。用例在读取到期资料前重新登录，并核对上版行程仍可回看。
- `.venv/bin/python -m unittest discover -s tests -v`，196 项通过，无跳过，耗时 28.418 秒。包含既有二期工厂、HTTP、Harness 和 SDK 回归。本轮未使用真实供应商或发布三期服务。

## 2026-11-23 第 4 轮 · M08–M09

### 浏览器会话

- 带 Harness 的三期 HTTP 工厂提供多用户首页，按登录身份加载会话目录，支持登录、退出、新建、翻页和切换。恢复最近打开的会话前向服务端读取并确认归属。二期保留同模板下的现有入口。
- 最后打开的会话按账号保存，候选草稿按账号和会话保存。切换时清理页面及旧轮询，按账号和切换序号约束在途响应渲染。已有运行继续由原会话持有；切回时读取其最新状态。通过浏览器同源存储事件处理同浏览器配置中的跨标签页登录状态变更。

### 旧会话迁移

从项目根目录执行。先干净停止二期服务，设置 `TRAVELAGENT_MULTI_USER_DB` 为尚不存在的目标文件。初始化采用 SQLite 一致性备份，源库以只读方式打开。三期目标库初始化成功后才发布到目标路径，已有同名库时退出。

```bash
.venv/bin/python -m scripts.migrate_sessions init /path/to/phase-two.db
.venv/bin/python -m scripts.manage_accounts create alice
.venv/bin/python -m scripts.migrate_sessions preview
.venv/bin/python -m scripts.migrate_sessions assign /path/to/owners.json
```

- `preview` 从目标库读取已有会话 ID、当前归属和启用账号。映射文件是 JSON 对象，例如 `{"旧会话 ID": "目标用户 UUID"}`。相同映射可重放，冲突、未知会话、无效用户或重复键拒绝。未显式映射的旧会话始终留在目录之外。
- 保留会话、事件、运行、行程版本、恢复点和资料到期时间。目录标题取已有结构化目的地，时间优先取已有事件。没有事件时使用迁移时间。
- 默认保留私有引用的原始记录。仅在确认供应商凭证环境沿用原配置时，对 `assign` 显式传入 `--keep-provider-environment`，并设置 `TRAVELAGENT_MULTI_USER_PROVIDER_CREDENTIAL_ENVIRONMENT`，给本批已归属且未过期的旧私有引用绑定该环境。到期时间保持原值。

### 验证记录

- `.venv/bin/python -m unittest discover -s tests -v`，198 项通过，无跳过，耗时 22.703 秒。包含三期首页 HTTP、旧 SQLite 一致性备份、预览、归属冲突回滚、幂等重放以及引用到期时间保留。
- 使用实际页面 JavaScript 和模拟 DOM、HTTP 响应验证翻页、切换期间的延迟响应、账号切换清理和候选草稿键隔离。真实 Chrome 回环测试的执行许可自动审批超时，本轮未执行真实浏览器或修改用户数据库。

## 2026-11-23 第 5 轮 · M10–M12

### 应用启动与部署

- `python -m travelagent.serve` 从项目根目录加载环境配置，通过 `main.create_multi_user()` 组装统一 Agent Loop、认证、会话接口、浏览器页面及现有只读供应商。两种接入模式均绑定回环地址、运行一个 Uvicorn worker 并启用 ASGI lifespan。云端模式由同主机 HTTPS 代理转发，应用校验原始代理连接及转发头，Uvicorn 的转发头自动处理关闭。
- 生命周期在 Store 初始化和重启恢复前独占数据库锁，等运行任务和后台 SQLite 清理退出后释放。新建数据库使用 0600 权限。原二期和一期入口继续使用各自数据库。三期复用同一服务内的高德串行锁。
- `scripts.manage_backups backup` 和 `restore` 在同一配置数据库的离线锁下执行，使用 SQLite 备份 API 和临时文件发布独立快照。目标路径必须是新文件。恢复保留账号、会话、行程及恢复点，撤销恢复库原有登录令牌。跨环境迁移时单独配服务端凭证及新凭证环境标识。旧的规划清理脚本拒绝三期数据库。
- [README](../../README.md)记录三期本机启动、账号和浏览器操作、归属迁移、备份恢复及云端代理示例。云端上线延期。

### 验证记录

- 第五轮新增 4 项专项测试，覆盖工厂锁定及释放、中断恢复后的认证 HTTP 与行程生成、云端代理和 Secure Cookie、启动器参数，以及离线备份恢复和令牌撤销。使用 FastAPI TestClient、固定模型输出和临时 SQLite。
- `.venv/bin/python -m unittest discover -s tests -v`，202 项通过，无跳过，耗时 16.246 秒。包含一期和二期现有入口、三期全链路及迁移回归。
- 本轮使用 ASGI 生命周期和进程内 HTTP 测试，没有启动真实浏览器、真实 HTTPS 代理或调用真实供应商，也没有启动或迁移用户数据库。

## 2026-11-23 行程结构与页面兼容修复

- 修复[缺陷记录第 1 项](itinerary-defects.md)。`submit_itinerary` 声明页面所需的嵌套参数结构。新提交和历史 HTTP 读取共用字段投影，兼容对象型住宿、`timeline`、扁平铁路和住宿报价、汇总天气。旧预算中的参考合计按原口径展示。保留源金额、状态、来源、版本号、原始存储及已有修订关系。
- 页面兼容只有时分的活动、缺失可选字段、单条待核实交通备选及纯文字备选。历史投影与页面呈现只处理结构和字段，Agent 继续负责行程及事实决策。
- 用受认证的三期 HTTP 读取历史异常结构，确认显示字段投影且原始版本数据一致。另从本机 SQLite 只读提取真实行程，通过模拟 DOM 运行实际页面 JavaScript，核对主行程与备选完整渲染，含住宿、活动、铁路、报价、预算和天气状态。未重启用户进程或调用供应商。
- `.venv/bin/python -m unittest discover -s tests -v`，203 项通过，无跳过，耗时 17.909 秒。

## 2026-11-23 铁路出发时段与查价覆盖

- 修复[缺陷记录第 2 项](itinerary-defects.md)。`query_rail` 增加可选的 `departure_from` 和 `departure_until`。使用北京时间 `HH:MM`，边界按分钟包含。两端均提供且上界早于下界时跨午夜，上界为次日。省略边界时按起始日的查询范围处理，旧请求继续使用无时段筛选的结果契约。
- 适配器按日期、站点、出发时段及人数确定可查价班次，再使用每次工具调用最多 3 趟的查价额度。跨午夜在预售范围内读取两天库存，共用这一额度。来源记录使用对应班次的实际出发日期。结果记录查询日期、未覆盖日期、候选数及报价覆盖；区分无匹配班次、已知库存不足、库存未知及票价缺失。
- Agent 指令要求根据用户时段偏好和行程约束设置查询时段，返程考虑活动结束、取行李、接驳和进站余量。本次改动为查询契约与覆盖表达，预算口径见缺陷记录第 3 项。
- 8 项铁路专项测试通过，使用模拟库存和报价覆盖早晚混排、报价缺失、库存未知、跨午夜、预售边界及原调用兼容。`.venv/bin/python -m unittest discover -s tests -v`，207 项通过，无跳过，耗时 17.118 秒。本轮未调用真实 12306 或重启用户进程。

## 2026-11-23 铁路预算口径与报价条件

- 修复[缺陷记录第 3 项](itinerary-defects.md)。Agent 指令要求分列去程、返程和接驳。铁路费用仅在所采用的日期、出发时段、车站、席别和人数均有相符快照时标为已核实。借用其他条件下的价格应标为估算并说明差异，缺少依据的必要成本保留未知。改动通过 Agent 指令与工具契约表达。
- 提交契约支持全团与人均范围、必要与可选、交通分项、报价适用条件和来源 ID。已列必要费用的参考合计独立于完整费用。页面按原记录显示历史金额及状态，对明确缺少必要费用或总额上限的预算显示待确认。已保存行程及历史金额未改写。
- 新增提交存储回归，覆盖已核实去程、参考早班的返程估算、未知接驳及原条件和金额保留。用实际页面 JavaScript 和模拟 DOM 验证分项、未知总额、可选项和历史口径的显示。
- `.venv/bin/python -m unittest discover -s tests -v`，208 项通过，无跳过，耗时 15.719 秒。本轮使用固定输入，未调用真实模型、供应商或重启服务。

## 2026-11-23 独立活动时段与包含关系

- 修复[缺陷记录第 4 项](itinerary-defects.md)。Agent 指令要求独立活动采用不重叠的本地日期时间，安排接驳与必要余量。同日内的包含式活动可用 `activity_id` 和 `parent_activity_id` 表达一层从属，子活动完整落在父活动时段内。无法同时落实的锁定时段与接驳由 Agent 给出冲突或条件安排。
- 提交契约支持上述活动字段，以及冲突的日期和受影响活动 ID。页面对已关联子活动显示所属活动，对缺少父记录的子活动显示待确认，冲突说明按已有日期展示。原行程、已有锁定和时段保持原值。
- 新增提交回归覆盖时间相接的活动、父子时段、独立接驳和锁定冲突的保存。通过模拟 DOM 执行实际页面 JavaScript，核对所属活动、缺失父记录、接驳及冲突的显示。`.venv/bin/python -m unittest discover -s tests -v`，209 项通过，无跳过，耗时 17.654 秒。本轮未调用真实模型、供应商或重启用户进程。

## 2026-11-23 单次模型超时误记为取消

- 本机两次同会话修订被记录为 `CancelledError`。最新一次耗时 40.10 秒，调用模型 1 次，尚未调用工具。前一次在路线结果返回约 40 秒后中止。数据库未发现相邻的取消或替换事件。
- 固定模型模拟 AgentScope 将模型调用取消转换成 `INTERRUPTED` 响应的行为，复现单模型截止时间被误记为取消。Runtime 检查截止时间，将这条路径保存为失败及 `ModelTimeoutError`。Anthropic 请求超时使用同一分类。整轮超时仍记作 `TimeoutError`，外部取消仍按原语义处理。页面区分单次模型和整轮超时。
- 本机 `.env` 的单模型时限从默认 40 秒放宽到 75 秒。整轮仍为 180 秒，工具仍为 25 秒。配置需由新进程加载。
- `.venv/bin/python -m unittest discover -s tests -v`，210 项通过，无跳过，耗时 16.616 秒。未重启用户进程、调用真实模型或改写既有运行记录。

## 2026-11-23 酒店门店位置与报价状态

- 修复[缺陷记录第 5 项](itinerary-defects.md)。三期 `search_hotels` 区分位置已匹配的 `hotels` 和 `unconfirmed_hotels`，记录匹配依据及明确异地的排除数量。依据供应商城市及可辨认的行政地址匹配。城市与地址对目标地的判断相冲突，或仅有名称、坐标或不完整地址时，保留位置待核实。地理补查由 Agent 自主决定。
- 报价继续按供应商门店 ID、日期及适用入住条件处理。查价成功与门店位置是独立事实。原行程和一期对照路径保留。
- 使用模拟结果验证城市后缀及省前缀、地址匹配、疑似目的地同名、位置证据冲突和名称不足。对杭州原搜索结果做了只读回放，1 家可由地址确认，4 家证据不足，包括合浦龙翔招待所。未重新查询真实供应商。
- `.venv/bin/python -m unittest discover -s tests -v`，211 项通过，无跳过，耗时 16.433 秒。本轮未重启服务或改写用户会话。

## 2026-11-23 天气按旅行日期展示

- 修复[缺陷记录第 6 项](itinerary-defects.md)。天气工具按请求日期返回当天的预报、状态、来源引用和查询时间，缺失日单独返回 `pending_update`。结果仍区分全部、部分和无预报覆盖。未匹配请求日期的供应商记录不进入结果。
- 行程提交契约和 Agent 指令按日期表达天气。历史视图兼容汇总格式，对缺失日期补充待更新状态，保留已保存的逐日天气、来源和查询时间。原始历史数据保持不变。页面示明当天预报及其来源，缺失日只显示待更新。
- 新增模拟天气覆盖测试，涵盖全部、部分、无覆盖及 0°C。有认证的历史 HTTP 回归验证汇总和逐日资料共存。以模拟 DOM 运行页面代码验证同一行程中的预报、来源与待更新状态。只读回放原杭州行程，两天均显示待更新。
- `.venv/bin/python -m unittest discover -s tests -v`，212 项通过，无跳过，耗时 17.629 秒。本轮未发起真实天气查询或重启服务。
