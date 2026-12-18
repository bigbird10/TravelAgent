# TravelAgent 循环检测评测案例

## 接入设计

Runtime 为每次运行创建独立窗口，观察最近 6 次实际执行并已完成的只读数据工具调用。请求按工具名、按工具 Schema 补齐默认值后的参数比较。仅当同一请求在窗口内三次返回相同的 `timeout` 或 `unavailable`、稳定缺失原因一致且没有证据时触发。同一请求得到不同结果时，重新计数。已保存调用的复用、应用写入和用户等待由原执行机制处理。

触发后，下一次模型调用的临时系统消息带一条收敛提示，沿用模型输入预算检查，提示随运行结束消失。若同一查询先获得不同结果，待发送的提示取消。进入用户等待时沿用原等待流程。模型仍决定是否继续查询，工具执行、结果大小和检查点格式沿用原契约。

工具 span 的 `loop_detected` 标记触发，模型 generation 的 `loop_hint_injected` 标记提示已纳入调用。两项均为脱敏布尔值，可在本机日志及启用导出后的 Langfuse Metadata 查看。 [检测器](../travelagent/loop_detector.py) · [运行时](../travelagent/runtime.py)

## 同一运行中天气查询反复超时

用户请 Agent 查询杭州 11 月 27 日和 28 日的天气。固定模型用四个不同的工具调用 ID 反复调用 `query_weather`，每次都查询杭州和同一组日期。模拟高德每次都抛出 `TimeoutError`，工具宿主将其记录为 `status=timeout`，每次都保存独立的结果引用。查询第 4 次是人为安排的探针，用来观察检测或提示是否改变调用过程。

使用固定模型、模拟来源和独立临时 SQLite，通过正常 `TravelAgentRuntime.execute()` 与 `DataToolHost` 执行。候选窗口为最近 6 次调用，同一请求和失败状态出现 3 次时触发。以实际发出的工具请求统计次数，业务查询条件以 Agent 工具层的城市和日期为准。

| 阶段 | 输入及预期观察 |
|---|---|
| 当前基线 | 四次请求实际执行，均为 `timeout`。固定模型在第五次推理回复天气待更新。 |
| 检测后继续查询 | 第一次和第二次超时均不触发。第三次完成时触发一次。固定模型忽略提示，第四次请求照常执行。 |
| 按提示收敛 | 第三次超时后的下一次模型输入含一条收敛提示，且预算统计使用含提示的实际输入。固定模型见到提示时回复天气待更新，否则继续发出第四次请求。预期发出三次工具请求、四次模型调用。 |

提示后的固定模型分支用于验证接线。真实模型能否依据提示减少无效调用，需要单独比较两组真实模型运行。原始超时结果和结果引用在各阶段均可读取。

## 对照场景

| 场景 | 预期行为 |
|---|---|
| 同条件先超时、再拿到预报 | 正常重试并保留预报，两次均不触发。复用四期 `tool-timeout-continue` 案例。 |
| 11 月 27 日查两次超时，改查 28 日又一次超时 | 日期不同，按两组有效查询条件计数，均不触发。 |
| 第一轮查两次超时，用户发起新一轮后用原条件再查一次 | 新运行的第一次查询从空窗口开始。 |

[正常重试夹具](../scripts/phase4/cases/tool-timeout-continue.json) · [运行时](../travelagent/runtime.py) · [工具结果封装](../travelagent/tools.py)

## 基线复跑

从项目根目录运行以下脚本。固定模型不根据提示改变工具选择，四次查询均落库为 `timeout` 后返回部分结果，用于对照加入提示前后的工具执行边界。

```bash
.venv/bin/python -B - <<'PY'
import asyncio
import sys

sys.path.insert(0, 'tests')
from test_agent_loop import AgentLoopTests, FixedModel, TextBlock, TravelAgentRuntime, call


async def main():
    case = AgentLoopTests()
    case.setUp()
    try:
        request = {'city': '杭州', 'dates': ['2026-11-27', '2026-11-28']}
        attempts = []

        async def query(name, arguments):
            attempts.append((name, arguments))
            raise TimeoutError

        responses = [[call('query_weather', request, f'weather-{n}')] for n in range(1, 5)]
        responses.append([TextBlock(text='天气待更新，保留原安排。')])
        model = FixedModel(responses)
        result = await TravelAgentRuntime(model).execute({}, tools=case.host(query))
        rows = case.store.tool_records('trip')
        results = [case.store.read_agent_tool_result('trip', row['result_reference']) for row in rows]
        assert [item['status'] for item in results] == ['timeout'] * 4
        assert len(attempts) == 4 and len({row['result_reference'] for row in rows}) == 4
        assert result['usage']['model_calls'] == 5 and result['status'] == 'completed'
        print('4 次工具超时，5 次模型调用，4 份独立结果，运行完成')
    finally:
        case.doCleanups()


asyncio.run(main())
PY

out=$(mktemp -d /private/tmp/travelagent-loop-control-XXXXXX)
.venv/bin/python -m scripts.evaluate_phase4 --model fixed --case tool-timeout-continue --output "$out"
```

## 接入后复跑

```bash
.venv/bin/python -m unittest discover -s tests -p test_agent_loop.py -k test_loop_ -v
```

测试使用固定模型、模拟高德和临时 SQLite，覆盖指定条件三次失败后提示一次、固定模型收到提示后停止查询、提示纳入输入计数、忽略提示时仍可继续调用、成功后恢复计数、不同查询条件以及等待和跨运行隔离。四期 `tool-timeout-continue` 用相同评测入口覆盖正常重试。

2026-11-26 实测五项接入测试全部通过。按提示收敛的固定模型执行了 3 次工具调用和 4 次模型调用，忽略提示的固定模型仍执行了 4 次工具调用。全量 `unittest` 回归 251 项通过，无跳过。`scripts.evaluate_phase4 --model fixed --all` 的 16 个案例全部通过。真实模型行为、真实供应商与浏览器效果本次未验证。
