# TravelAgent 离线评测

新基线使用 [v0.1 独立合成评测集](v01/README.md)。本页保留既有评测入口。运行目录为 TravelAgent 仓库根目录。

## 子集与触发条件

| 子集 | 当前规模 | 覆盖 | 触发名 |
|---|---:|---|---|
| `core_smoke` | 15 | 单人、情侣、亲子三至五日游和两日对照，含选点、直接委托、紧预算和宽裕预算 | `prompt`、`schema` |
| `badcase_regression` | 9 | BC-001 的冲突澄清、定向补搜及中间日缺口变体，另有历史比较、来源未授权、偏好混合续跑、多日候选及酒店分店回归 | `prompt`、`model` |
| `boundary_adversarial` | 20 | 硬预算无解和恰好达线、中途修改预算或日期、过期推广内容、首尾日航班冲突、长会话和锁定条件 | `release`、`nightly` |
| `fault_tolerance` | 9 | 笔记、酒店和航班超时，空列表、空报价、部分天气和铁路缺价，核对状态及降级说明 | `release`、`orchestration` |

[suites.py](suites.py) 定义子集及触发映射。[cases/](cases) 保存案例、用户事件、断言和合成供应商夹具。每个案例有唯一子集归属。既有案例可以保留原 `group` 字段供历史评分和报告读取。核心报告的 `interaction` 记录实际用户轮次、正常候选等待、额外澄清、`ask_user` 调用和模型调用次数，并逐项核对案例上限。

用 `--trigger prompt` 验收 Prompt 改动，改工具 Schema 时用 `--trigger schema`。更换底座模型用 `--trigger model`，编排变更用 `--trigger orchestration`。发布流程用 `--trigger release`，每日夜间调度用 `--trigger nightly`。触发入口默认走真实被测模型与固定来源，`--model fixed` 适用于验证夹具和断言。当前仓库提供触发命令，请由发布流程和夜间调度调用。

```bash
.venv/bin/python -B -m evals.replay.cli --trigger prompt --output "$(mktemp -d)"
.venv/bin/python -B -m evals.replay.cli --trigger release --output "$(mktemp -d)"
.venv/bin/python -B -m evals.replay.cli --trigger nightly --output "$(mktemp -d)"
.venv/bin/python -B -m evals.replay.cli --suite fault_tolerance --model fixed --output "$(mktemp -d)"
```

`--suite` 和 `--trigger` 均可重复，合并后每条案例只执行一次。输出包含 `suite-manifest.json` 和逐案报告。任一必跑案例失败时返回非零退出码。

## 执行和评分

| 架构环节 | 实现 | 当前行为 |
|---|---|---|
| 被测 Agent 与状态沙箱 | [runner.py](replay/runner.py)、[fixed_model.py](replay/fixed_model.py)、[scenarios.py](replay/scenarios.py) | 经认证 HTTP 驱动正式 Agent Loop，支持当前配置的真实模型及固定模型。写入类工具走正式业务逻辑，每个案例使用独立临时 SQLite。真实模型沿用应用的采样配置。 |
| 固定来源回放 | [replay.py](replay/replay.py) | 按供应商、操作和规范化参数匹配合成响应，支持错误与延迟注入，记录未匹配和歧义。 |
| 多轮驱动 | [runner.py](replay/runner.py) 的 `_drive` | 依次执行案例声明的用户事件，从前一轮响应绑定等待 ID、候选版本等动态值。开放式用户模拟器尚待实现。 |
| 硬断言 | [scoring.py](replay/scoring.py) | 基于各案例的断言，核对状态、工具与来源、预算、版本和部分回复内容。业务失败、回放失败和模型故障分别记录。 |
| LLM Judge | [worker.py](judge/worker.py)、[rubric.py](judge/rubric.py)、[contracts.py](judge/contracts.py)、[timing_evidence.py](judge/timing_evidence.py) | 支持固定评审替身与显式配置的真实评审后端。评分附理由和证据编号，保留证据不足与不适用，结果独立落库。 |
| 三层串联示例 | [three_layers.py](examples/three_layers.py) | 运行固定规划模型，保存合成行程及修订版本，按同轮证据串联规则、约束指标及主观评审。规则和指标复用 `travelagent` 中的现有实现。 |

历史案例路径 `scripts/phase4/cases` 指向现行案例目录。`--all`、`--badcases` 和 `--baseline` 保留旧批次，历史命令继续通过 `scripts` 下的兼容入口运行。`--badcases` 包含 BC-001 和 BC-008 的已知失败对照。现行 `badcase_regression` 使用 BC-001 的正向变体，BC-008 待修缺陷保留为独立失败对照。常规回放与 [Judge 合成夹具](../scripts/phase7)分别运行，三层示例用于验证衔接。

以下两个命令默认使用固定模型和合成数据。每次运行会生成新的临时报告目录。

```bash
.venv/bin/python -B -m evals.replay.cli --model fixed --case ordinary-two-day \
  --output "$(mktemp -d)"

.venv/bin/python -B -m evals.examples.three_layers \
  --output-dir "$(mktemp -d)/three-layers"
```

真实规划使用应用的模型配置，供应商查询仍从夹具回放。真实 Judge 通过三层示例的 `--api-endpoint` 或 [Judge 命令](judge/worker.py)单独启用。
