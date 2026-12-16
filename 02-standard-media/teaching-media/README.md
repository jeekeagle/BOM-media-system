# 营小理教学介质工作台

本地试用版覆盖教师备课介质与测试过程介质，提供教师工作台、API 和 HTML 展示入口。首个示例是新品套餐定价与复测。模板生成无需模型密钥。

## 启动

需要 Python 3.12 或更新版本。

``powershell
cd teaching-media
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
python -m teaching_media
``

启动后打开 [教师工作台](http://127.0.0.1:8000/) 或 [交互式 API](http://127.0.0.1:8000/docs)。服务监听本机回环地址，SQLite 数据默认保存在 `teaching-media.sqlite3`。可用 `TEACHING_MEDIA_DB` 指定数据库路径。

## 教师试用

1. 修改预载的定价示例，或选择“新建空白”。录入课程目标、学生可见的资料摘录和教学节点，为每个节点勾选目标与资料。
2. 一键生成课前介质。按准备、实践、测试和结束四个阶段提供任务简报、理论与证据卡、决策工作表、测试任务和复盘模板。
3. 预览或编辑单件介质，勾选要使用的内容，选择兼容节点和展示方式，再发布。测试题面绑定原测试节点，防止放入其他试题场景。“重新生成”只请求当前介质，先并排预览原版和模型版，再决定采用或保留原版。采用模型版或保存手工编辑都会生成新草稿，保留选用状态、放置节点和展示方式。旧发布仍可读取发布时的 HTML。
4. 候选与过程反馈会标注“模型生成”“模板生成”或“教师修订”，供教师审阅和对照。
5. 在预演中分别选择形成性测试与独立测评，创建模拟作答。试试“缺少证据”和“同时改变多个对照条件”两类信号。独立测评默认到“结束本场测试”后才开放提交后的反馈。

刷新时，当前浏览器标签页会恢复已生成的草稿、介质放置选择、发布版本及模拟尝试。浏览器仅保留相关标识和界面选项。尚未生成的备课输入、未提交的模拟答卷需要在刷新前完成对应操作。

## 样课验收

[完整样课与教师验收表](examples/pricing/README.md)提供统一教案、五份合成答卷和预演脚本，可分别生成模板与模型报告，核对课堂放置、提交锁定和复盘质量。

[渠道预算分配样课](examples/channel-budget/README.md)使用同一套介质类型、HTML 容器和作答接口，覆盖固定预算取舍、归因与增量验证。预演脚本支持 `--sample` 切换教案与合成答卷。

## 宿主接入

[课堂接入计划](docs/classroom-integration.md)记录现有接线和下一步的接口、权限与验收条件。

| 操作 | API |
| --- | --- |
| 批量生成、读取草稿 | `POST /v1/drafts`、`GET /v1/drafts/{draft_id}` |
| 预览、单件修订 | `GET /v1/drafts/{draft_id}/media/{media_id}.html`、`POST /v1/drafts/{draft_id}/media/{media_id}/revisions` |
| 单件模型重生成 | `POST /v1/drafts/{draft_id}/media/{media_id}/regenerations`，无需请求体，返回一个新草稿；确认采用前继续使用原草稿 ID。模型未启用返回 `503`，未返回有效内容返回 `502`，不生成模板分支。 |
| 发布、读取发布快照 | `POST /v1/releases`、`GET /v1/releases/{release_id}` |
| 获取节点实际发布的介质 | `GET /v1/releases/{release_id}/nodes/{node_id}/media`，使用列表中的 `html_url` 嵌入介质 |
| 创建尝试、上报事件 | `POST /v1/attempts`、`POST /v1/attempts/{attempt_id}/events` |
| 读取本场状态与提交回执 | `GET /v1/releases/{release_id}/nodes/{node_id}/test-run`、`GET /v1/attempts/{attempt_id}` |
| 查询事件与查看过程介质 | `GET /v1/attempts/{attempt_id}/events/{event_id}`，状态为 `ready` 时可访问同路径下的 `/media.html` |
| 结束测试并开放延迟反馈 | `POST /v1/releases/{release_id}/nodes/{node_id}/close` |

本版以一个发布版本的一个测试节点作为一场测试。多班使用同一备课设计时，每班应创建自己的发布版本。结束本场后，已提交的延迟反馈变为可读，宿主不能再创建尝试或发送新事件。相同事件 ID 与内容可重试，重新提交不同内容返回 `409`。如果反馈尚待开放，事件 API 只返回 `pending` 及原因，HTML 入口返回 `404`。

若提交请求的响应丢失，工作台会查询尝试的提交回执，更新答卷锁定与反馈状态。“刷新测试状态”也可以手动同步由宿主执行的提交和测试结束操作。

发布前须审阅题面、节点设计和资料。模板可能直接引用输入，模型也可能改写输入或生成不准确的内容。正式参考答案和教师评分材料由宿主单独持有。

### 可选模型配置

没有模型配置时，备课和过程介质均使用模板。模型 URL、模型名称和密钥应由部署环境通过服务端安全注入，不要写入源码、数据库导出或迁移包。

部署时应在**服务端**同时设置 URL、模型名和密钥。显式设置进程级连接配置会整体覆盖其他用户级配置，避免混用不同服务商的地址和密钥。接口需兼容 Chat Completions，支持 JSON 对象输出；URL 可以是接口基址或完整的 `/chat/completions` 地址。非本机接口须使用 HTTPS。

| 环境变量 | 用途 |
| --- | --- |
| `TEACHING_MEDIA_LLM_ENABLED` | 设为 `0` 在当前进程禁用模型，使用模板 |
| `TEACHING_MEDIA_LLM_URL` | 模型接口地址 |
| `TEACHING_MEDIA_LLM_MODEL` | 服务商的模型名称 |
| `TEACHING_MEDIA_LLM_KEY` | 服务端密钥；不进入浏览器或备课资料 |
| `TEACHING_MEDIA_LLM_TIMEOUT` | 单次 HTTP 调用的超时设置，单位秒，默认 10，范围为大于 0 且不超过 60 |
| `TEACHING_MEDIA_LLM_FEEDBACK` | 默认为关闭；设为 `1` 才允许在提交锁定后调用模型生成个人复盘 |

课前按教学节点同步请求，每次只发送课程名称、该节点的教学设计、关联目标和资料摘录。模型输出按件校验，缺件、结构不合格或调用失败时，由对应模板补齐。响应通过 `generated_by` 标明实际来源，HTML 由系统根据文本统一渲染。批量请求时间随所选节点增加。

开启个人复盘模型前，须确认允许将当前作答、相关目标和可选的宿主证据信号发给所配置的服务商。模型请求不含教师资料、其他作答、正式答案或尝试标识。作答中的求助不调用模型；独立测评作答中不提供个人提示。

提交时先锁定答卷并保存模板复盘，再发起模型请求。调用期间查询事件可能得到 `pending`，宿主可以轮询事件，也可查询尝试确认答卷已锁定；重复上报同一提交不会再次发起调用。若模型调用失败或生成超过反馈等待窗口，保留模板，既有反馈开放规则对两种来源都适用。

### 生成请求示例

``json
{
  "title": "新品套餐定价与复测",
  "goals": [
    {"id": "evidence", "description": "能引用细分证据解释方案取舍"}
  ],
  "sources": [
    {"id": "survey", "title": "客户调研摘要", "excerpt": "预算敏感组更关注价格；保障偏好组更关注权益。"}
  ],
  "nodes": [
    {
      "id": "prepare-1",
      "title": "进入定价任务",
      "stage": "prepare",
      "design": "阅读客户分组资料并提交初始套餐判断。",
      "goal_ids": ["evidence"],
      "source_ids": ["survey"]
    },
    {
      "id": "test-1",
      "title": "独立迁移测试",
      "stage": "test",
      "design": "在新产品情境中引用证据并设计验证计划。",
      "goal_ids": ["evidence"],
      "test_mode": "independent",
      "feedback_release": "after_test_closed"
    }
  ]
}
``

### 测试事件示例

``json
{"event_id":"evt-001","kind":"help_requested","signal":"mixed_variables"}
``

或提交后生成个人复盘：

``json
{
  "event_id":"evt-002",
  "kind":"submitted",
  "answer":"我选择低价套餐，因为总体选择比例较高。",
  "signal":"missing_evidence"
}
``

## 验证

``powershell
pip install pytest
python -m pytest -q -m "not browser"
``

浏览器回归测试会启动临时本地服务，使用独立的 SQLite 数据库。安装 Chromium 后可以执行全部用例。

``powershell
pip install playwright
python -m playwright install chromium
python -m pytest -q
``

## 试用范围

课前支持同步批量生成和单件重生成，过程介质根据宿主信号与当前作答生成。工作台预演使用模拟资料和作答。服务应部署在受限内网，不应作为无认证的公网教学入口。

### 课堂宿主对接

- `POST /v1/releases/{release_id}/copies` 返回独立快照 ID 和一次性交付的 `runtime_key`；内容沿用原发布快照，测试状态彼此隔离。宿主保存凭据，仅在服务端用 `X-Media-Runtime-Key` 调用副本的测评端点。
- `POST /v1/attempts` 可传 `id` 固定尝试标识，与同一副本、节点绑定时幂等返回；相同 `event_id` 和载荷重复提交也只产生一次反馈。宿主应先在本地校验阶段并保存锁定答卷。
- 授权宿主可用 `X-Media-Backfill: true` 补传其已在测评开放阶段锁定的答卷，即使介质端已经关闭该测试；只允许稳定 ID 的尝试和提交事件，不允许补发作答中提示。介质服务信任宿主对答卷提交时机的校验。学生身份、名册和 HTML 可见性由宿主控制，浏览器不接触运行凭据。
