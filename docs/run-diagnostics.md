# 逐次调用诊断

在项目根目录运行以下命令。默认读取当前多用户 SQLite 库，也可以用 `--db` 选择另一份库或备份。

```bash
.venv/bin/python -m scripts.inspect_run_trace
.venv/bin/python -m scripts.inspect_run_trace --session-id SESSION_ID
.venv/bin/python -m scripts.inspect_run_trace --run-id RUN_ID
.venv/bin/python -m scripts.inspect_run_trace --run-id RUN_ID --call 2
```

无参数时返回库中最新运行。按会话查询会列出该会话的运行，最新在前。按运行和调用查询会保留指定模型调用及其触发的工具和供应商记录。调用编号从 1 开始，每次运行重新计数。工具通过 `tool_call_id` 与供应商排队、请求关联，`model_call` 指向发起工具的模型调用。

| 记录 | 诊断字段 |
| --- | --- |
| `generation` | `budget_input_tokens_before_compaction` 是进入压力压缩前的应用输入估算，`budget_input_tokens` 是准备发给模型的输入估算。工具签名、当前业务上下文和常规历史投影已经计入前者。触发时另有笔记卸载数量和各阶段输入预算。供应商实际用量与缓存读写量单独记录，缺失字段表示未报告 |
| `budget` | 上下文超限而发不出去时，记录尝试编号、压缩前后估算和上限 |
| `tool` | 工具耗时、结果状态和资料复用方式。小红书搜索记录重试次数与原因，以及断路后未再发出请求的工具调用。重复查询超时时，触发提示的工具带 `loop_detected`，收到提示的下一次模型调用带 `loop_hint_injected` |
| `provider_queue` | 排队对应的锁、等待时间及状态。等待期间取消会标记 `request_started: false` |
| `provider_request` | 底层请求操作、耗时、传输与脱敏结果状态。MCP 初始化也属于底层请求，业务工具数和供应商请求数分开统计 |

当前版本在运行收尾时写入脱敏指标。运行尚未收尾、进程中途退出或早于此版本时，`observations: null` 表示逐次记录不可用，仍可读已有的运行状态和应用预算峰值等汇总。已保存的运行若选不到对应调用，会返回空列表。诊断库连接只读。库内指标与 Langfuse 开关独立，只保存关联 ID、白名单字段和耗时，不保存提示词、用户或模型正文、工具参数或供应商原始错误。

## 复跑方法

```bash
.venv/bin/python -m unittest discover -s tests -p test_harness.py -k bc004 -v
.venv/bin/python -m unittest discover -s tests -p test_harness.py -k diagnostics -v
.venv/bin/python -m unittest discover -s tests -p test_harness.py -k legacy_checkpoint -v
.venv/bin/python -m scripts.evaluate_phase4 --model fixed --case shenyang-dalian-family-compare --output /tmp/travelagent-compare
```

“无效工具调用”统计终态为超时、未授权、限流、不可用、参数无效或通用错误的工具调用。正常零结果、部分成功和用户取消单独观察。供应商重试仍属于原工具调用，供应商请求单独计数。固定评测替换供应商传输时，模拟调用次数以评测报告的 `replay` 为准。`query_ms` 和 `diagnostics_query_ms` 衡量本地诊断查询及结果整理耗时，人工判断和复现耗时需要另行采样。

## 验证结果

2026-12-01 使用固定模型、模拟来源和临时 SQLite 复跑。三个场景均达到各自预期（3/3），其中哈尔滨首轮进入等待用户的预期分支。

| 场景 | 业务结果 | 无效工具调用 | 本地诊断查询耗时 |
| --- | --- | ---: | ---: |
| 哈尔滨来源失败 | 首轮等待用户选择。模拟小红书先超时、重试后未授权，后续一次工具调用被拦截。用户明确选择后才展示未核实候选 | 2，终态均为未授权。底层请求各有一次超时和未授权 | 1.34 ms，按调用 |
| 沈阳／大连历史比较 | 固定评测两步完成，复用历史版本和证据，比较未新增行程版本 | 0 | 14.68 ms，按会话 |
| 重复超时 | 三次同条件天气查询超时，触发一次检测，下一次模型调用收到一次收敛提示并完成回复 | 3，均为超时 | 0.81 ms，按会话 |

另用压力用例验证了同一次调用的应用输入估算从 900 降到 100，且仍可按版本回读历史交通。当前多用户库的旧运行只读查询验证通过，逐次记录为空时仍返回运行汇总。全量代码回归 272 项通过，固定模型评测 20/20 通过。以上为受控验证和单次本机查询数据。
