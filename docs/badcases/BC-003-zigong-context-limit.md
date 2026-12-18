# BC-003 自贡比较请求超过模型输入上限

## 实际情况

2026-11-26 14:38 的自贡比较运行在首次模型请求前触发 `ContextLimitExceeded`。应用估算输入 176,179 token，硬上限为 160,000。上一轮复查机票和酒店价格的用户消息在检查点中保留了两份相同的行程全文，本轮新快照又装入两份。四份内容一致，每份序列化后约 4.8 万字符。

## 修复

本轮输入在修订上下文中保留一份基准行程全文，其他历史版本传版本号、父版和概览供回读。发给模型的历史用户消息保留用户事件，旧业务快照从本次输入中移除。较大的历史工具结果用结果引用、状态和适用条件表示，保留原工具调用与结果的配对。旧版完整行程及工具结果仍可通过会话内工具回读。 [实施记录](../phase5/implementation.md)

## 修复前后评测

从本机 SQLite 只读提取原检查点，固定模型隔离执行，按运行时原有方法重新计量。原 176,179 token 来自线上记录，下表两列都使用当前工具定义，以排除工具定义变动对对照的影响。

| 指标 | 原装载方式 | 修复后的装载方式 |
|---|---:|---:|
| 应用估算峰值 | 176,423 | 74,366 |
| 用户消息中相同的基准行程 | 4 份 | 1 份 |
| 进入模型调用 | 0 次 | 1 次 |

合成回归通过统一 Harness 建立旧格式检查点，验证历史投影、旧高铁片段回读、调用与结果配对、版本保留。 [Harness 回归](../../tests/test_harness.py)

```bash
.venv/bin/python -m unittest discover -s tests -p test_harness.py -k legacy_checkpoint -v
.venv/bin/python -m scripts.evaluate_phase4 --model fixed --case history-compare --case long-waiting-resume --case locked-activity-lodging --case context-pressure --output .local/badcases/bc003-fixed
```

## 回归结果

全库 254 项测试、四期 16 项固定模型评测通过。真实模型配固定来源的历史比较通过，模型回读了历史版本并保留原版本。锁定活动后换住宿的真实模型运行保留了锁定活动和父版本。夹具没有命中「运河旅店」的 RollingGo 搜索，报告归类为回放缺项。 [历史比较报告](../../.local/badcases/bc003-real.QuxqmS/history-compare.json) · [换住宿报告](../../.local/badcases/bc003-real.QuxqmS/locked-activity-lodging.json)
