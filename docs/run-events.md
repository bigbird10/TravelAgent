# 多用户运行事件流

多用户页面通过 `GET /sessions/{session_id}/events` 订阅 SSE。请求复用现有登录 Cookie 和会话归属校验。流式通知只传递运行标识、阶段、预定义工具状态、等待标识和版本号。用户选项和完整行程由页面从原会话接口读取。会话提交、回复和取消沿用既有 HTTP 入口及幂等规则。 [路由](../travelagent/http.py) · [AG-UI 事件规范](https://docs.ag-ui.com/concepts/events)

| 事件 | 页面用途 |
| --- | --- |
| `STATE_SNAPSHOT` | 初次连接或重连时同步最新运行、等待点和版本。运行中的快照带最近一条进度 |
| `RUN_STARTED` | 显示本轮已开始，并启用取消 |
| `CUSTOM` `travelagent.progress` | 显示工具开始、结束、部分结果、失败、重试或行程已保存 |
| `RUN_FINISHED` | 根据最新会话状态更新页面。等待用户时携带关联现有 `waiting_id` 的 interrupt outcome |
| `RUN_ERROR` | 标记执行失败、中断或取消，并读取会话的实际终态 |

SSE 通道使用上述 AG-UI 事件格式，应用使用自己的 HTTP 命令和等待回复契约。每条连接最长约 30 秒，空闲时发心跳，并在推送事件或心跳前复查登录和归属。浏览器切换会话和退出登录时关闭连接。断线期间，页面需要跟踪正在执行的请求时沿用状态轮询。连接恢复或订阅队列溢出时，从 SQLite 状态和当前运行进度重新同步。生产反向代理需允许 `text/event-stream` 按块返回，应用已设置 `X-Accel-Buffering: no`。 [事件分发](../travelagent/run_events.py) · [浏览器处理](../travelagent/index.html)

## 验证口径

认证 HTTP 回归覆盖搜索超时重试、重连恢复、未授权后的等待选择、提交后保存提示、会话隔离、重复幂等请求、取消以及退出登录后的旧连接撤销。 [回归测试](../tests/test_run_events.py)

浏览器 Performance Timeline 的 `travelagent:first-visible-progress` 记录从提交到首次收到流事件并更新进度文本的耗时，单位为毫秒。此指标用于本地检查和对照，现阶段没有自动导出。

Chrome 无头验证使用临时 SQLite、合成账号和固定来源。页面显示了超时重试、未授权的等待选项，选项出现后立即点击即可继续并保存第 1 版。首次进度更新的单次样本为 **46.1 毫秒**。 [浏览器记录](../.local/phase6/run-events-chrome-cyYdc6/result.json) · [复跑脚本](../.local/phase6/run-events-chrome-cyYdc6/reproduce.py)

全库 269 项测试通过，常规固定模型评测 20/20 通过。 [固定模型报告](../.local/phase6/run-events-final-fixed-kHmEQT)
