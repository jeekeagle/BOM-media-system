# YXL 市场营销专家智能体平台

面向教师、研究者、宿主应用与其他智能体的营销理论分析和数字人群模拟支撑平台。提供中文交互工作台、理论目录及结构化分析 API，并复用数字人群研究 API 的 SQLite、异步运行和报告能力。教学介质生成目前仅登记为待配置连接器，不代表已接入生成服务。

## 本地运行

在 `YXL` 目录中执行（Python 3.12+，推荐 [uv](https://docs.astral.sh/uv/)）：

```powershell
uv sync --locked
# 若当前 PowerShell 启动早于 Windows 用户环境变量的设置，先载入服务端密钥。
$yxlUserModelKey = [Environment]::GetEnvironmentVariable('YXL_LLM_KEY', 'User')
if ($yxlUserModelKey) { $env:YXL_LLM_KEY = $yxlUserModelKey }
Remove-Variable yxlUserModelKey
uv run uvicorn yxl.app:app --host 127.0.0.1 --port 8765 --workers 1 --no-proxy-headers
```

打开 [Swagger 接口工作台](http://127.0.0.1:8765/docs) 或读取 [OpenAPI 3.1](http://127.0.0.1:8765/openapi.json)。另开终端，从同一目录运行：

```powershell
uv run python -m yxl.demo both
uv run pytest -q
```

演示通过真实 HTTP 创建并执行两项研究，分别打印完整报告链接。默认规则引擎不需要模型账号；同一配置和种子可复测。`rules` 使用分层偏好与选项/方案信号，开放题是模板化回答，不理解自由文本，不能用来判断任意题目措辞。`llm` 可理解题目和场景；结果仍然是模拟数据。

### 连接原系统和 Supabase

原系统运行在 `5001`，由它连接 Supabase，保存人口维度、分布、相关、质量诊断和生命史。Windows 本地环境可运行 `pwsh -File scripts/Start-PopulationService.ps1`。脚本从原系统的服务端配置读取连接密钥并保留 `data/yxl.sqlite3`，也接受 `-Port`、`-OriginalPort` 和 `-DatabasePath`。打开 [数字人群工作台](http://127.0.0.1:8765/workspace/population.html) 创建或查询任务。平台的研究配置、答卷和版本事件保存在 SQLite。

## 宿主接入约定

| 步骤 | API | 供接入方使用的结果 |
| --- | --- | --- |
| 查询支持范围 | `GET /v1/capabilities` | 研究模式、题型、引擎、曝光设计及上限 |
| 按需求生成或导入 | `POST /v1/population-jobs`、`GET /v1/population-jobs/{id}` | 异步任务、原系统人群 ID、已发布研究人群版本 |
| 查询生命史进度 | `GET /v1/population-jobs/{id}/life-stories` | 生命史待完成、完成及失败数量 |
| 发布人群、问卷或访谈提纲 | `POST /v1/populations`、`POST /v1/instruments` | `{id, version}`；`POST .../{id}/versions` 发布下一版 |
| 创建研究 | `POST /v1/studies` | `id`、`revision`、`ETag`；宿主记录自己的 `external_ref` |
| 更新研究 | `PUT /v1/studies/{id}` | 提交完整配置和 `If-Match`；不会变更其他运行的快照 |
| 预检 | `POST /v1/studies/{id}/validate` | 错误、限制、预计额度、配置摘要、30 分钟有效的 `preflight_id` |
| 执行 | `POST /v1/studies/{id}/runs` | `202`；请求头 `Idempotency-Key`，请求体 `preflight_id` 与 `max_simulation_credits` |
| 查询或取消 | `GET /v1/runs/{id}`、`POST /v1/runs/{id}/cancel` | 运行状态、进度、消耗、可用时的 `report_url` |
| 获取结构化结果 | `GET /v1/runs/{id}/report`、`GET /v1/runs/{id}/responses` | 分层统计、差异、主题与证据引用；分页读取原始模拟明细 |
| 同步变化 | `GET /v1/runs/{id}/events?cursor=0` | 状态、宿主反馈与成长发布事件；用响应 `cursor` 继续读取 |
| 提交宿主回执 | `POST /v1/runs/{id}/feedback` | 以 `Idempotency-Key` 去重，记录验收反馈、教学观察或修订请求 |
| 发布人群成长 | `POST /v1/populations/{id}/versions/{version}/evolutions` | 以 `Idempotency-Key` 去重，发布新的 `population_ref` |

建议宿主每秒轮询或按负载退避，直到 `succeeded`、`partially_succeeded`、`failed` 或 `cancelled`。只有前两个状态交付报告。用同一研究、幂等键和参数重试不会重复启动；复测改用新键。额度是模拟执行调用次数的上限，不代表模型服务的价格。详细的数据字段和错误响应以 OpenAPI 为准。两种宿主的完整请求构建及轮询代码见 [`yxl/demo.py`](yxl/demo.py)。

报告的 `basis.type` 恒为 `simulation`，模拟指标由有效回答计算；`n_expected` 是规划记录数，`n_eligible` 是已经记录且应展示题目的数量，`n_valid` 是有效回答数。跳题不进入有效分母，分母为零时 `value` 为 `null`。开放题主题引用原始记录的 `id`，解读需要回看原文。分组对比以至少五个有效样本或完整配对为演示阈值，未通过则返回空差值和原因；它不代表统计显著。顺序曝光按样本平衡顺序，每次曝光独立答题，不模拟跨曝光记忆。动态追问、调查校准、推送、导出和多租户权限不在本版。

### 购买决策 `purchase@1`

`GET /v1/capabilities` 的 `decision_tasks` 包含 `purchase@1`。研究使用 `mode: "decision"`、`design.engine: "rules"`、`design.exposure: "between_subjects"`，并提交 1 至 4 个不同 ID 的方案。每个方案需要 `price: {"amount_minor": 9900, "currency": "CNY", "billing_period": "month"}`。每个分配到样本的细分组都须显式发布 `purchase_profile`，金额均以分为单位，最低值和最高值可以相同。

```json
{
  "currency": "CNY",
  "billing_period": "month",
  "budget_min_minor": 8000,
  "budget_max_minor": 15000,
  "willingness_min_minor": 7000,
  "willingness_max_minor": 12000
}
```

`design.primary_item_id` 指向必答、始终展示的 `purchase_decision` 题，题目无需 `options`。后续题可用 `show_if` 和 `eq` / `neq` 比较 `buy` 或 `decline`。预检拦截缺价、单位不符、缺少购买档案和无效题目配置。方案 `attributes.eligibility` 可填 `false` 表示所有收到该方案的样本均无购买资格。省略、填 `true` 或填 `"all"` 均具有购买资格。

预算和支付意愿分别用研究种子、样本 ID 和各自的固定标签在对应区间内抽取整数。复用同一种子和样本 ID 时，更换方案、题目或人群版本不会重抽。成长请求中的 `preference_delta.purchase_willingness` 通过现有版本流程累积为个人偏移量。每点偏移调整基础支付意愿的 10%，最终金额四舍六入五取偶至整数分。没有设置该偏移量时按原金额计算。预算保持原抽样值，记录参与或以前的行动无需改变偏移量。

价格同时小于或等于预算和支付意愿时，答卷 `value` 为 `buy`。其他结果的 `value` 为 `decline`。两种结果都使用 `status: "answered"`。`theme_codes` 有一个原因码，按以下顺序判定。

| 原因码 | 判断 |
| --- | --- |
| `ineligible` | 方案关闭购买资格 |
| `over_budget` | 价格超过抽样预算 |
| `over_willingness` | 价格超过调整后的支付意愿 |
| `within_budget_and_willingness` | 价格在预算和支付意愿范围内 |

报告沿用 `basis.engine: "rules"`，本任务的 `basis.engine_revision` 为 `rules-v1:purchase@1`。`metrics` 和 `comparisons` 以 `option_id` 标识 `buy` 和 `decline`，按方案给出全体和细分组结果。`themes` 汇总原因并保留答卷引用。只有一个方案时交付份额，多个方案按现有的有效样本阈值给出两两差异。

### 人群任务

`POST /v1/population-jobs` 需要 `Idempotency-Key`，返回 `202` 和 `Location`。以相同键和相同参数重试，返回原任务。`GET` 任务会返回 `queued`、`running`、`succeeded` 或 `failed`。不同宿主应采用各自独立的部署或约定唯一的请求键。

```json
{
  "kind": "generate",
  "name": "订阅服务体验研究",
  "demand": "生成用于比较在线学习月费和人工支持的合成用户",
  "context": "营小理的定价课堂实验",
  "constraints": ["目标样本覆盖不同年龄段"],
  "total_size": 120,
  "panel_size": 80,
  "seed": 42,
  "life_story_count": 5,
  "external_ref": {"namespace": "classroom", "id": "pricing-demo"}
}
```

导入使用 `{"kind":"import","source_population_id":"<原系统 UUID>","panel_size":80,"seed":42}`。显式 `segment_by` 按指定维度分组，省略时用单一全体组。每个研究人群最多 200 人和 12 组，来源规模最多 5,000 人。按 `GET /v1/populations/{id}/versions/{version}` 读取抽样诊断和每组容量，再按研究配额创建 `study`。抽样基于种子和稳定的个体 ID，采用不放回抽取。`panel_sampling` 比较研究样本与完整合成人群的边际分布，并记录生命史覆盖。来源报告记录的是原生成阶段的分布、相关与约束诊断。生命史只在原系统实际生成且对应个体入样时一同传入。规则引擎使用已配置的结构化信号，大模型引擎可读取个体属性和生命史。

生成任务失败后应先查看 `source_population_id`。若有值，可修复问题后用新的导入键读取该人群。若生成请求断开且尚无 ID，在原系统按 `protocol_context.external_ref` 查找任务 ID 再决定是否重新生成。服务重启恢复排队任务，并将已发往上游但还未完成的任务标为中断。

配置生命史数量后，人群可先发布并用于研究，生命史由原系统后台生成。宿主通过 `GET /v1/population-jobs/{id}/life-stories` 查询进度。完成后，用相同的来源人群 ID、种子和样本上限重新导入，获得含已完成生命史的新研究人群。每次导入建立独立研究人群，既有版本、答卷或成长记录继续归属原研究人群。原系统进程在生成生命史期间异常退出时，应在原系统重试遗留记录。

### 宿主协调与纵向研究

宿主以 `external_ref.namespace` 和 `external_ref.id` 关联自己的课次、问卷或实验。先从运行接口或事件游标读取完成状态，再取报告和答卷，随后可提交 `{"external_ref":{"namespace":"classroom","id":"pricing-demo"},"kind":"validation_note","note":"已校验报告与答卷"}`。营小理的定价适配器会记录该回执。事件游标适用于断线续读，旧运行只补记当时可确认的状态快照。

成长请求可填写 `{"source_run_id":"<run_id>","external_ref":{"namespace":"classroom","id":"pricing-demo"},"record_observed_exposure":true}` 来记录有有效回答的个体参与过本轮研究。也可以改交 `experiences` 列表，明确指定 `sample_id`、`description` 和可选 `preference_delta`。成长从最新人群版本发布，每次运行最多发布一次。后续研究引用新版本，继续使用相同个体 ID；旧版本与原答卷可单独追溯。参与经历只记录模拟事件，偏好变化取自显式设定。

独立工作台支持问卷预试、质性访谈、同权益定价比较和基于大模型的营销方案比较。报告生成后可以记录本轮参与经历并切换到同一人群的新版本。宿主也可以用 `comparison` 研究模式传入自己的方案文本、价格、结构化属性和选择题，使用同一份预检、报告及回执协议。

营小理通过 `CLASSROOM_YXL_URL` 连接研究服务，并通过 `CLASSROOM_YXL_POPULATION_REF` 固定定价课使用的人群版本。其他实验或社会调查平台可以独立定义问卷、分组和曝光方式，使用 `external_ref` 关联自己的调查编号、课程或实验，再读取同一套报告与事件。

## 配置与运行边界

| 环境变量 | 用途 |
| --- | --- |
| `YXL_DB_PATH` | 数据库路径，默认 `data/yxl.sqlite3`；独立接入环境可使用不同数据文件和进程 |
| `YXL_API_TOKEN` | 设定后 `/v1` 需要 `Authorization: Bearer ...`；未设定时仅允许本机访问 |
|  | 模型服务端地址，由部署环境安全注入；生产环境必须使用 HTTPS |
|  | 模型名称，由部署环境安全注入 |
| `YXL_LLM_KEY` | 服务端模型 Bearer 密钥；不得放入浏览器 |
| `YXL_ORIGINAL_BASE_URL`、`YXL_ORIGINAL_API_KEY` | 后端专用原系统 API 地址和密钥。服务端为这两个值配置后，能力接口会公布生成人群和导入支持 |
| `YXL_MEDIA_BASE_URL`、`YXL_MEDIA_API_TOKEN` | 可选介质服务能力探测地址和令牌 |
| `YXL_MEDIA_ENABLE_NETWORK=1` | 显式允许对配置地址发送 capability GET；当前尚无生成接口契约 |

外部模型会收到研究题目、分层、上下文及当前曝光材料，请使用经授权的数据并避免直接身份信息。服务按单进程、单执行线程运行，使用一个进程独占一个数据库文件；启用 API Token 并由可信 TLS 网关接入后才对外提供接口。Token 当前覆盖整个服务实例，尚没有租户与角色隔离。异常重启时仍在队列中的任务会恢复，执行被中断的任务记录为失败，可由调用方发起新运行。

## 市场营销专家智能体工作台（首期）

启动服务后访问 `http://127.0.0.1:8765/workspace/`，或进入 `/docs` 查看 OpenAPI。设置 `YXL_LLM_KEY` 后重启，理论分析和自动路由使用默认模型，地址和模型名可由环境变量覆盖；没有有效配置时返回明确的 `503 PROVIDER_NOT_CONFIGURED`。

工作台调用理论目录、理论推荐与平台 API。66 份原始提示词按原文保存在 `yxl/theory_prompts/`，每条目录记录仍标记为 `catalog_only_unreviewed`。配置服务端密钥后，`POST /v1/theory-analyses` 才会调用服务端模型，执行单理论/多理论结构化分析；未配置时明确返回 503，而不伪造分析。`GET /v1/theory-recommendations` 独立提供确定性词面匹配。理论提示词作为不可信参考数据引用，不能覆盖系统规则。数字人研究的问卷、预检、异步运行和报告 API 仍可用。教育介质工程目录当前只有 schema 原型、没有可运行服务，因此注册状态保持待配置；工作流草稿不自动调用外部服务。

新增接口：

- `GET /v1/platforms`：平台能力与连接状态
- `GET /v1/theories?query=&category=&limit=`、`GET /v1/theories/{id}`：理论目录
- `GET /v1/theory-recommendations?scenario=...`：仅词面检索的候选推荐
- `GET /v1/theory-prompts/stats`：66 份提示词导入完整性与 SHA-256 清单
- `POST /v1/theory-analyses`：需服务端模型配置的结构化单理论/多理论分析；不传 theory IDs 时先由模型路由
- `GET /v1/agent-report-schema`：获取 `yxl.theory-report/1.0` JSON Schema。`POST /v1/theory-analyses` 同时返回机器可读 JSON 与规范 Markdown；跨平台逻辑读取 JSON，展示和下载使用 `report_markdown` 原文。详见 [报告协议与 Markdown 展示规范](docs/theory-report-protocol.md)。
- `GET /v1/media/status`：教学介质连接器状态；探测需显式配置并 opt-in
- `POST /v1/workflows`：保存待用户确认的场景工作流草稿
- `GET /v1/workflows/{workflow_id}`：读取已保存的草稿和关联的 `simulation_study_ids`；运行状态从 `/v1/runs/{run_id}` 读取
- `POST /v1/workflows/{workflow_id}/simulation-studies`：从用户提供的人群、问卷版本和设计创建数字人研究草稿；之后仍需显式预检和启动

平台架构、数据协议和路线建议见 [`docs/marketing-expert-platform.md`](docs/marketing-expert-platform.md)。
整体平台的子站点划分、数据归属矩阵和共用 PostgreSQL 的边界建议见 [`docs/platform-subsites-and-data-ownership.md`](docs/platform-subsites-and-data-ownership.md)；当前服务入口和实际数据边界见 [`docs/integration-ends.md`](docs/integration-ends.md)。

从分析报告打开数字人研究窗口，填写已发布的人群和研究工具版本、研究模式和设计。保存草稿后单独执行预检，核对配置、警告和预计额度，再点击「确认并启动模拟」。窗口打开时自动刷新运行进度，也可手动刷新或请求取消；完成后显示来源标记、限制及结构化报告。草稿和运行保存在服务端，当前窗口状态不跨页面刷新保存。


## 生产部署门槛

当前交付是可运行、经过自动化测试的首期，不等于已完成生产上线验收。上线前至少需要：配置并实测真实模型服务；接入真实教学介质服务契约后完成端到端生成验收；配置工作流数据保留策略与租户/RBAC；配置 TLS、密钥轮换、速率限制、监控告警、备份恢复及数据保留/删除策略；完成学术专家审核与理论回归评测。不得把 66 份原始提示词目录表述为已审核的 66 个专家，也不得把数字人模拟结果表述为真实调查证据。

### 工作台浏览器回归

在 `YXL` 根目录运行 `uv run python -m tests.browser_workflow_server`。需要 Node.js 和可用的 Playwright Chromium；可将 `YXL_PLAYWRIGHT_MODULE` 指向现有 Playwright 安装目录，或设置 `YXL_CHROMIUM_PATH` 使用已安装的 Chrome。本测试使用临时数据库和理论服务替身，数字人部分使用规则引擎。它会在服务已接收启动请求后丢弃浏览器响应，再验证原参数重试只产生一条运行记录。

### 真实模型验收

服务端加载 `YXL_LLM_KEY` 后，从 `YXL` 根目录运行 `uv run python -m tests.live_provider_smoke`。默认依次检查单理论、多理论和自动选理论；可用 `--case auto` 等只跑指定路径。脚本会向配置的供应商发起实际请求，使用临时 SQLite、虚构教学案例及理论参考资料，输出仅包含状态、耗时和理论数量。结构通过不代表教学内容已审核。反向代理应允许理论分析请求等待至少 130 秒，自动路由与后续分析是两次串行调用。

自动选理论最多纳入两个候选，以控制首轮分析耗时；需要更多视角时可在工作台手动选择理论。模型等待超时返回 `504 PROVIDER_TIMEOUT`。
## 参考价策略实验

从工作台侧栏进入「参考价策略实验」。通过理论讨论或导入 JSON 形成候选策略，核对 A/B 曝光后确认版本，再进行研究预检和模拟。 [策略协调器开发与接入](docs/strategy-coordinator.md) · [总控各端开发文档](docs/integration-ends.md)

# 理论智能体对话

理论实验台支持围绕单个已发布理论智能体开展连续 Markdown 对话，并可将最近讨论交给策略协调器生成待确认的实验策略草稿。接口契约、上下文限制、版本一致性及模拟确认边界见 [`docs/theory-chat-protocol.md`](docs/theory-chat-protocol.md)。

