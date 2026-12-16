# 理论智能体对话协议

版本：`yxl.theory-chat/1.0`

## 用途

学生选择一个已启用的理论智能体，围绕理论概念或营销场景开展连续多轮讨论。每轮使用该理论当前已发布的智能体版本；首次回答后，客户端应保存 `agent_version`，后续请求传回 `expected_version`。若理论已发布新版本，服务端返回 `409 AGENT_VERSION_CHANGED`，客户端应提示学生开启新对话。

## 请求

`POST /v1/theory-agents/{theory_id}/chat`

```json
{
  "history": [
    {"role": "user", "content": "锚定效应是什么？"},
    {"role": "assistant", "content": "它描述了……"}
  ],
  "message": "它如何影响消费者对参考价格的判断？",
  "expected_version": 3
}
```

- `history` 只能是从 `user` 开始的完整交替对话，最多 10 条。
- `message` 是本轮新问题，长度 1–4000 字符。
- `expected_version` 首轮省略，之后使用服务端返回的版本号。
- 历史与本轮总长度最多 12,000 字符。客户端负责保存和提供上下文；服务端不把公开对话写入共享会话存储。

## 响应

```json
{
  "protocol_version": "yxl.theory-chat/1.0",
  "theory_id": "theory.10",
  "theory_name": "锚定效应理论",
  "agent_version": 3,
  "reply_markdown": "## 参考价格中的锚点\n\n……",
  "turn_count": 2
}
```

`reply_markdown` 是面向学生的 Markdown；消费端应使用安全 Markdown 渲染器。`agent_version` 用于对话溯源和版本一致性控制。回复中的理论解释和情境推断不是实证结论。

## 安全与错误

- 理论内容、提示词、历史和新问题都作为不可信输入。服务端系统策略限定角色、要求证据边界并约束输出。
- 仅已启用且已登记的理论可对话。模型密钥只在服务端使用。
- 常见错误：`THEORY_DISABLED`、`THEORY_NOT_FOUND`、`AGENT_VERSION_CHANGED`、`PROVIDER_NOT_CONFIGURED`、`PROVIDER_TIMEOUT`、`PROVIDER_REQUEST_FAILED`。
- 公开站点使用同源代理 `/api/public-theory-chat/{theory_id}`，沿用体验速率限制。

## 策略草稿衔接

学生明确点击“生成实验策略草稿”后，体验台将最近一条学生问题和理论 ID 发给 `POST /v1/strategy-discussions`。响应中的 `draft.id` 是可追踪草稿编号。草稿须由数字人群模拟平台校验字段、研究资产及预算，并由学生确认后才可创建研究，不代表已经运行模拟。

体验台会话目前保存在学生当前浏览器的本地存储；正式教学平台应将其代理到按学生和课堂隔离的会话服务，禁止跨用户复用对话历史。
