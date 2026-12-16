# 营小理策略协调器开发与接入

## 入口

YXL 工作台侧栏的「参考价策略实验」打开 `/workspace/strategy.html`。营小理课堂在实践阶段通过学生端「专家咨询」打开同源页面 `/student/strategy/{room_id}/strategy.html`。外部实验宿主可通过服务端调用 YXL 的 `/v1` 接口。YXL 的 `/docs` 提供交互式接口说明，`/openapi.json` 供客户端生成和核对。

首期模板 `pricing.reference_price@1` 用于同款订阅套餐的参考价展示实验。A、B 组实付月费相同，B 组增加一行参考价。模板固定 CNY、按月计费、组间实验、购买意向 1–7 分，以及两个假设人群共 48 个模拟样本。

## 策略字符串

模板发现接口 `GET /v1/strategy-templates` 返回 JSON Schema、计价单位、指标和可用模板。传输时将以下对象序列化为 UTF-8 JSON，作为 `strategy_json` 字符串提交。JavaScript 宿主可用 `JSON.stringify(strategy)`。策略结果同时返回 `strategy` 对象与规范化的 `strategy_json`。

```json
{
  "schema_version": "1.0",
  "template_ref": "pricing.reference_price@1",
  "theory_ids": ["theory.10"],
  "hypothesis": "实付同为每月 69 元时，额外展示 99 元参考价会提升购买意向。",
  "primary_metric_id": "purchase_intent",
  "price_minor": 6900,
  "reference_price_minor": 9900
}
```

| 策略字段 | 协调器约束 | 写入实验与模拟的位置 |
| --- | --- | --- |
| `schema_version`、`template_ref` | 版本须精确匹配 | 决定解释字段、固定资产和映射方式 |
| `theory_ids` | 1–4 个唯一的已登记理论 ID | 策略记录和讨论依据 |
| `hypothesis` | 1–500 字符 | 预览和 `study.objective` |
| `primary_metric_id` | 固定 `purchase_intent` | `study.design.primary_item_id` |
| `price_minor` | 100–100000 的严格整数，单位分 | A/B `variants[].price.amount_minor` 与两组 `content` |
| `reference_price_minor` | 同一整数范围，且大于实付价 | B 的展示文案、结构化属性与规则信号。A 的属性值为 `null` |

未知字段、重复键、字符串金额和越界值会被拒绝。已解析但无法通过字段校验时，响应的 `details[].path` 为 JSON Pointer。跨字段约束以 `/` 指向整个策略。模型只返回讨论回复及候选价格、参考价和假设。理论引用、模板版本、问卷、人群和执行配置由代码决定。

## 调用顺序

| 步骤 | YXL 路由 | 调用方动作 |
| --- | --- | --- |
| 生成草稿 | `POST /v1/strategy-discussions` | 提交 `question`、可选 `theory_ids` 和 `parent_strategy_id`。返回讨论回复及 `draft` |
| 导入或修改 | `POST /v1/strategies` | 提交 `strategy_json`，修订时带 `parent_strategy_id`。保存新的草稿 ID |
| 预览与回读 | `GET /v1/strategies/{strategy_id}` | 展示 `strategy`、两组 `exposure` 和 `strategy_digest` |
| 确认 | `POST /v1/strategies/{strategy_id}/confirm` | 学生确认后提交 `{"strategy_digest":"…"}`。相同摘要的重复确认返回同一个只读研究草稿 |
| 研究预检 | `POST /v1/studies/{study_id}/validate` | 展示错误、限制及预计模拟单位。预检通过后保存 `preflight_id` 和 `estimated_credits` |
| 启动 | `POST /v1/studies/{study_id}/runs` | 学生明确点击后提交 `preflight_id`、`max_simulation_credits` 和请求头 `Idempotency-Key` |
| 轮询 | `GET /v1/runs/{run_id}` | 读取进度。完成或部分完成后读取反馈 |
| 回读运行 | `GET /v1/strategies/{strategy_id}/runs` | 读取该策略版本最近 50 条模拟运行 |
| 反馈 | `GET /v1/strategies/{strategy_id}/feedback/{run_id}` | 读取模拟报告、主指标差值、有效样本量和课堂反思提示 |

确认在同一事务内创建人群版本、问卷版本和研究草稿。加载已确认的策略后可继续做预检。预检保留 30 分钟。启动前记下幂等键和完整请求体。响应丢失时用原键和原请求体重试。服务明确返回 `STALE_PREFLIGHT` 后先重做预检，再以新键提交。新问题或修订均可创建子版本，原版本及反馈保留。宿主持久化 `strategy_id`、`strategy_digest`、`study_id`、`run_id` 和报告的 `snapshot_id` 即可回溯执行配置。

## 营小理课堂集成

课堂用学生会话和场次名册授权。在 `/api/student/rooms/{room_id}/strategy` 下代理模板、讨论、导入和确认。`GET /strategies` 按 `limit` 和 `offset` 列出本人在当前场次的策略。预检和启动使用 `/strategies/{strategy_id}/validate` 和 `/strategies/{strategy_id}/runs` 相对路径。运行进度和结果分别走 `/strategies/{strategy_id}/runs/{run_id}` 与 `/strategies/{strategy_id}/feedback/{run_id}`。课堂服务端配置 `CLASSROOM_YXL_URL`，并用与 `YXL_API_TOKEN` 一致的 `CLASSROOM_YXL_TOKEN` 访问 YXL。共用前端文件默认从同一工作区的 `YXL/yxl/static` 读取，独立部署可通过 `CLASSROOM_STRATEGY_STATIC_DIR` 指向受控静态文件目录。

该练习是定价课堂的独立栏目。教师原有的两轮价格实践与课时量规通过各自的作答接口保存。第三方宿主应采用相同的服务端转发方式，在自己的用户、课程和场次权限下保存 YXL ID。YXL 的 `/v1` 使用实例级令牌，跨租户部署需在受控网关落实调用方隔离。

## 模拟口径和扩展

`rules` 引擎用显式信号消费参考价。A 的主指标信号为 0，B 使用 `min(1, (参考价 − 实付价) / 实付价)`。这是模板预设的正向教学参数。反馈展示合成答卷上的 B−A、有效样本及结果限制，可用来讨论假设和模拟机制。在真实定价决策中需要独立人群数据和对照实验。新版规则、问卷、字段与处理方式应通过新模板版本发布，旧模板的既有研究及报告按原快照回读。

相关实现位于 [策略契约和映射](../yxl/strategy.py)、[协调器 API](../yxl/app.py) 与 [回归测试](../tests/test_strategy_coordinator.py)。其他服务与配置见 [总控与各端接入边界](integration-ends.md)。
