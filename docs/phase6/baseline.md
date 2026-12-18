# 六期 L0 实施前基线

2026-11-27 冻结 `same-turn-long-notes`。从新会话经认证 HTTP 驱动统一 Harness 和 AgentScope Runtime，每次使用独立的临时 SQLite。模型、业务时钟和小红书响应固定。冻结版本沿用 8,000 字符跨轮历史结果投影，冻结时 L0 和 L2 均未实施。 [冻结报告](baseline-data.json) · [仅 L0 对照](l0.md) · [案例](../../scripts/phase4/cases/same-turn-long-notes.json) · [固定来源](../../scripts/phase4/cases/same-turn-long-notes-sources.json)

## 冻结结果

综合和最多点赞各返回两张卡片，去重后逐篇读取三篇。正文末段支持西湖和河坊街候选，两篇笔记的评论回复共同支持湖畔旅店，第三篇未用于候选。六条供应商回放均严格命中。候选版本 1 进入 `waiting_user`，三条候选均保留对应来源，父评论和回复关系通过核对。本轮无行程提交。

| 详情 | 首次进入模型的请求序号 | 字符数 | UTF-8 字节数 | 结果状态 |
|---|---:|---:|---:|---|
| 步行路线随记 | 4 | 149,884 | 150,100 | `historical` |
| 市区接驳随记 | 5 | 153,951 | 154,135 | `historical` |
| 较远区域随记 | 6 | 157,014 | 157,198 | `historical` |

大小取自进入模型预算检查的 `read_note` 序列化工具结果文本。各次应用输入估算为 **12,525 → 12,710 → 13,158 → 50,701 → 89,252 → 128,569** token。峰值约为 160,000 硬上限的 80.4%。第 6 次请求仍携带全部三篇详情。共 6 次模型、6 次应用工具调用，Agent `read_evidence` 回读 0 次。HTTP 来源权限与到期检查单独计量。归档样本执行约 1.72 秒，本地执行耗时随运行环境波动。

## 复跑与验证

冻结报告包含案例、原始与展开后夹具、提示词、工具定义、实现摘要、依赖及预算。实现摘要覆盖 `agent_context.py`。当时用冻结清单校验后重跑，逐次输入、结果大小、调用数、评分及候选来源一致。以下命令在当前代码上使用同一案例、固定来源、模型计数口径和预算执行，报告记录实际压缩方式、实现摘要和工具定义。

```bash
.venv/bin/python -m scripts.evaluate_phase4 --model fixed \
  --case same-turn-long-notes --output "$(mktemp -d)"
```

全库 256 项单元测试通过，无跳过。另行复跑的 `context-pressure`、`history-compare`、`long-waiting-resume` 和 `locked-activity-lodging` 固定模型回归均通过。自贡长会话基线继续采用修复后的离线参考值 74,366 个应用估算 token。固定模型无服务商用量，缓存字段覆盖为 0/6。真实模型配固定来源、真实供应商联调和浏览器验证留在后续对照。 [自贡对照](../badcases/BC-003-zigong-context-limit.md)
