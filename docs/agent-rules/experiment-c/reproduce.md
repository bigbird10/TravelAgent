# T06 · 实验条件、复算与归档

[返回报告](README.md) · [A 冻结清单](../baseline-a/freeze.json) · [B 冻结清单](../experiment-b/freeze.json) · [C 冻结清单](freeze.json)

## 隔离和对照

- A 为原指令与原工具。B 仅改指令，沿用 T05 已有结果。C 从 A 重新出发，仅改工具说明，没有把 B 的指令拼入请求。相对 A 只变工具定义哈希。C 对 B 有两个变量，仅作横向比较。
- 70 个冻结源文件仅 travelagent/tools.py 的内容与 A 不同。比对实际导出的 20 个定义以及固定、真实请求的 19 个 SDK 工具，递归移除 description 后与 A 等值。对定义赋值以外的代码进行 AST 比对，原参数校验、供应商协议、返回状态、运行逻辑和持久化均保留。实际工具没有 read_note_image，含账号偏好三项。
- 每种模式 38 个合成案例，核心 16、边界 14、容错 8，各独立重复 3 次。沿用 v0.1.1 官方评分、固定来源、业务时钟、Harness 与隔离内存 SQLite。固定模型 4 并发，真实模型 deepseek-flash 直连 6 并发，关闭思考，运行与模型时限 180/75 秒，预算 12 次模型、24 次工具。未进行真实旅行供应商、生产会话、浏览器或外部评审。所有尝试均入分母，无人工择优。
- 逐次对照按案例与重复编号连接，未控制生成随机性或跨批次缓存冷热。新增未过、转通过和同一失败样本中的新增规则分开记录。真实模型质量采用官方结果。提交回执、版本和预算漏项为额外诊断，不改原分数。宿主补全了某字段也不能证明模型首调曾提供该字段。
- [SDK 观察脚本](../../../.local/agent-rules/t06-C-20261217/measure.py)与 T03 哈希相同。逐调用将消息和工具按 UTF-8 字节拆入九类，估算为各次总字节除以 4 并四舍五入。固定模型自报常数不参与估算。服务商输入、缓存读、缓存写与输出分别报告。没有可核验账户单价，不折算人民币，不能把缓存量或 SDK 估算当账单。运行执行秒数不含等待用户时间，并发耗时不等于串行成本。
- A、B、C 的评测过程不同于线上请求。T04 的目标分组按案例、用户轮及工具参数近似区分操作意图，首调有效只覆盖可核对的结构与引用。回放未匹配、供应商超时和模型服务错误单列。细节见 [T04 口径](../t04/README.md)。

## 复跑

[本机归档目录](../../../.local/agent-rules/t06-C-20261217/)含 C 的 frozen-inputs.zip、measure.py、全部轨迹、报告和诊断脚本。用原项目的虚拟环境和已有模型配置。以下示例只在新临时目录展开 C，脚本从该目录导入冻结代码。真实模型命令会发送合成评测请求并产生用量，非全过时官方命令可返回 1，需查看 summary 和索引完整性。

```sh
ROOT="$PWD"
C="$ROOT/.local/agent-rules/t06-C-20261217"
D=$(mktemp -d)
"$ROOT/.venv/bin/python" -m zipfile -e "$C/frozen-inputs.zip" "$D"
cd "$D"
"$ROOT/.venv/bin/python" -B "$C/measure.py" --model fixed --jobs 4 --repeats 3 --trace-retention all --output "$D/fixed"
"$ROOT/.venv/bin/python" -B "$C/measure.py" --model real --direct-model --jobs 6 --repeats 3 --trace-retention all --output "$D/real"
```

冻结源码包不含 .env。真实模型所需同名配置须由原受信环境提供，不能把凭证放进报告或归档。冻结包包含业务代码及 v0.1.1 评分代码，T04 诊断器另见 [metrics.py](../../../evals/agent_rules/metrics.py)。只在已导入相应工具定义时重算该组目标，否则工具哈希核对会失败。

## 明细索引

- [C 官方分组与成本](summary.json) · [逐案三轮](cases.csv) · [逐尝试](attempts.csv) · [逐调用](calls.csv) · [断言](checks.csv)
- [逐工具大小](tool-sizes.csv) · [工具调用状态](tool-results.csv) · [错误字段](invalid-arguments.csv) · [说明变化原文](descriptions.json)
- [固定模型汇总](fixed.json) · [固定模型目标](fixed-goals.csv) · [真实模型汇总](real.json) · [真实模型目标](real-goals.csv)
- [三组逐次差异](attempt-diff.csv) · [逐版本核查](saved-audit.csv) · [版本计数](saved-audit.json) · [回归记录](tests.json)
