# BC-005 舟山确认长期偏好后未继续规划

登记于 2026-12-02。已修复，固定与真实模型回放通过。

## 需求和实况

当轮同时提出元旦从北京去舟山的旅行需求、人均 2,000 元硬上限，以及长期住宿偏好。用户随后通过页面确认保存长期偏好。

只读核对本机会话记录。首轮调用了 `update_trip_request` 和 `remember_preference`，保留了出发地、目的地和人均硬预算，并进入长期偏好确认。确认后服务返回「已保存长期偏好」，运行状态为 `completed`，该轮没有工具调用。会话候选和已保存行程均为零，也没有询问仍缺的返程日期和出行人数。

确认分支在提交偏好并记录回执后直接返回，未继续交由 Agent 处理同一条消息中的旅行任务。系统提示词允许先保存旅行条件再提议长期偏好，工具返回待确认时会结束当轮。 [确认分支](../../travelagent/harness.py#L159) · [长期偏好流程](../account-preferences.md)

## 预期和拟议修复

偏好确认或拒绝后，如果仍有同轮旅行任务，继续用已保存需求处理。条件不全时先澄清，不猜人数或返程日期。条件齐全时进入候选检索与展示。纯偏好请求继续返回原有回执。

在偏好等待点中显式标记待续旅行任务。处理本人决定时，将偏好结果与待续事件引用一起保存，恢复时重新读取当前有效偏好。兼容同一等待轮已保存旅行条件的旧确认卡。续跑失败可通过继续事件恢复，已处理的偏好决定保持原结果。同一续跑不提供偏好变更工具。 [执行入口](../../travelagent/harness.py#L134) · [账号偏好流程](../account-preferences.md)

## 对应评测

`zhoushan-preference-stops-intake` 使用合成住宿偏好和新的临时账号，经认证 HTTP 发送混合请求并确认偏好。评分检查已知旅行条件前后保留、偏好仅在确认后写入、确认后恢复到询问日期和人数的等待点，以及行程版本不变。夹具预期在澄清前无需供应商查询。 [案例输入](../../scripts/phase4/cases/zhoushan-preference-stops-intake.json)

```bash
.venv/bin/python -B -m scripts.evaluate_phase4 --model fixed --case zhoushan-preference-stops-intake --output .local/badcases/bc-005-fixed-run
.venv/bin/python -B -m scripts.evaluate_phase4 --model real --case zhoushan-preference-stops-intake --output .local/badcases/bc-005-real-run
```

## 修复前结果

固定模型和真实模型都复现。两轮 HTTP 请求成功，确认前账号偏好为空，确认后成功写入，出发地、目的地和硬预算保留，行程版本数为零。确认轮提前以 `completed` 结束，`event_contract` 和 `mixed_intake_resumes_clarification` 失败。回放无未匹配项。代码回归 281 项通过。 [固定模型报告](../../.local/badcases/bc-005-fixed-xUkdMD/zhoushan-preference-stops-intake.json) · [真实模型报告](../../.local/badcases/bc-005-real-tYD8yu/zhoushan-preference-stops-intake.json) · [代码测试](../../.local/badcases/bc-005-unittest.log)

## 修复后结果

固定和真实模型均通过全部 11 条规则。真实模型在确认轮调用 `ask_user`，询问具体出发、返程日期和出行人数，保留偏好保存回执与原旅行需求。常规固定模型评测 24/24、代码测试 283 项通过。认证 HTTP 回归覆盖纯偏好、同意或拒绝后直接发布候选、重复提交确认，以及续跑失败后继续处理而偏好修订号保持为 1。 [固定模型报告](../../.local/badcases/bc-005-verified-fixed-wTbNXJ/zhoushan-preference-stops-intake.json) · [真实模型报告](../../.local/badcases/bc-005-after-real-DPUUYG/zhoushan-preference-stops-intake.json) · [代码测试](../../.local/badcases/bc-005-after-unittest.log)
