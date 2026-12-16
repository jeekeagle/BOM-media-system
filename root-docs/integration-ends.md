# 总控与各端的接入边界

本文记录仓库中课堂、YXL 理论与数字人群、教学介质和产品站的入口、数据归属及服务间调用。接口字段以各服务的代码与本地 OpenAPI 为准。

平台子站点划分、共享数据底座边界和分阶段落地方案见[《营小理平台子站点与数据归属方案》](platform-subsites-and-data-ownership.md)。

## 端与职责

| 端 | 入口 | 负责的数据与动作 |
| --- | --- | --- |
| 课堂 · 教师 | `classroom.app:app`，`/#/teacher`，`/api/teacher` | 课程、课时、备课设计、发布、按班开课、阶段推进、监看和教师反馈 |
| 课堂 · 学生 | `/#/student` 或 `/join?code=…`，`/api/student` | 登录后凭课堂码入场，提交实践方案、独立测评与反思，读取本人的结果和反馈 |
| 课堂 · 组织 | `/api/organization` | 管理员在本组织内创建教师、学生和班级，维护学生名单及授课教师授权 |
| YXL · 理论 | `yxl.app:app`，`/workspace/`，`/v1/theories`、`/v1/theory-analyses` | 理论目录、词面推荐、模型驱动的结构化分析 |
| YXL · 数字人群 | 同一 YXL 进程，`/v1/capabilities`、`/v1/studies`、`/v1/runs/{run_id}` | 人群与研究工具版本、研究草稿、预检、异步模拟、结构化报告 |
| 教学介质 | `teaching_media.api:app`，`/`，`/v1/drafts`、`/v1/releases` | 介质生成与修订、发布快照、HTML 渲染，以及介质工作台的测评过程反馈 |
| 产品站 | `product-site/index.html` | 静态产品介绍和页内实验体验 |

## 课堂的现有链路

课堂服务持有用户会话、课程归属、班级授权、开课快照、学生答卷和教师反馈。教师只能为有授课授权的班级开课。开课时复制课时设计和学生名册，后续名册修改影响之后开设的场次。课堂码用于定位场次，学生入场仍须登录并通过名单校验。独立测评答卷由课堂锁定，实践、测评、复盘、结课由教师推进。 [课堂服务](../../classroom/classroom/app.py) · [组织路由](../../classroom/classroom/organization.py)

现有定价样课由课堂服务端调用 YXL 理论分析和数字人群研究 API。理论服务不可用时，课堂以标注来源的本地教学提示降级。课堂仅在 `CLASSROOM_YXL_URL` 显式留空时使用本地模拟。配置了 YXL 地址时，模拟调用失败按服务失败处理。 [课堂连接器](../../classroom/classroom/integrations.py) · [课堂运行说明](../../classroom/README.md)

课堂已有一条**直接调用 `teaching-media` 的连接**。备课时，课堂服务提交教学目标、节点和资料摘录到 `POST /v1/drafts`，再通过 `POST /v1/releases` 发布介质快照。服务不可用时使用课堂备课模板。已接入的课时资源通过课堂同源路由取 HTML，由课堂校验课时或场次归属及开放条件，再以沙箱响应提供给浏览器。教学介质服务另有尝试、提交事件、结束测试及个人复盘 HTML 接口。这些接口与课堂当前的课时资源接线分别验收，个人过程介质的课堂开放状态以实际课堂路由为准。 [课堂路由](../../classroom/classroom/app.py) · [课堂连接器](../../classroom/classroom/integrations.py) · [介质 API](../../teaching-media/teaching_media/api.py)

## YXL 理论、模拟与策略总控

**理论分析。** `GET /v1/theories` 与 `GET /v1/theories/{theory_id}` 提供理论目录，`GET /v1/theory-recommendations` 提供确定性的词面候选。66 份导入资料的目录状态为 `catalog_only_unreviewed`。`POST /v1/theory-analyses` 接收场景和可选理论 ID，未指定 ID 时由模型路由候选，再返回结构化分析及规范 Markdown。报告遵循 `yxl.theory-report/1.0`，JSON Schema 可由 `GET /v1/agent-report-schema` 获取；下游应以 JSON 字段进行程序处理，以 `report_markdown` 进行阅读展示，不应从 Markdown 反向抽取业务字段。服务端模型未配置时返回 `503 PROVIDER_NOT_CONFIGURED`。 [报告协议与 Markdown 结构](theory-report-protocol.md) · [YXL 路由](../yxl/app.py) · [专家服务](../yxl/expert_engine.py)

**数字人群。** 宿主先读取 `GET /v1/capabilities`，发布或复用固定版本的人群和研究工具，再创建 study。更新研究时使用 `If-Match`。执行顺序是对 study 调用 `POST /v1/studies/{study_id}/validate`，确认预检配置和预算后，用 `Idempotency-Key`、`preflight_id` 与 `max_simulation_credits` 调用 `POST /v1/studies/{study_id}/runs`。轮询 run 至终态，`succeeded` 与 `partially_succeeded` 可读取报告，原始模拟回答单独分页。`rules` 引擎可用于无模型的本地联调，由预设规则对场景信号作答。报告及其下游引用应保留 `basis.type=simulation`、引擎版本、有效样本口径和 `limitations`，结论限于模拟条件。 [YXL 宿主接入约定](../README.md) · [模拟执行](../yxl/worker.py) · [报告](../yxl/reporting.py)

**策略协调器。** YXL 工作台和课堂学生端均提供参考价策略实验。协调器负责策略模板、讨论或导入、审核确认、研究草稿映射，以及按策略版本读取关联反馈。研究的预检、显式启动和运行状态沿用数字人群 API。课堂代理使用场次与学生身份查询策略和运行。 [策略协调器开发与接入](strategy-coordinator.md)

## 教学介质适配器与产品站

YXL 的 **`media_adapter.py` 仍待接入生成**。`GET /v1/media/status` 默认只读取配置状态。带 `probe=true` 且显式允许联网时，适配器才会发送无业务内容的能力探测 GET。探测还要求服务地址和令牌，默认路径为 `/v1/capabilities`，响应须包含 `service` 和 `capabilities`。当前仓库的教学介质服务未提供这条默认探测路由。配置探测也不会启用 YXL 的生成能力，课堂现有连接由 `CLASSROOM_MEDIA_URL` 单独配置。 [YXL 介质适配器](../yxl/media_adapter.py) · [介质 API](../../teaching-media/teaching_media/api.py)

产品站使用本地 HTML、CSS、脚本、图片和静态动画依赖。「体验实验」跳转到本页的 `#experiment`，由站内脚本驱动，课堂登录与这些后端服务各自有独立入口。 [产品站页面](../../product-site/index.html) · [产品站脚本](../../product-site/site.js)

## 运行与配置

本机联调启动三个独立服务，分别使用自己的 SQLite 文件。课堂连接器未设置地址时默认访问回环端口 `8765`（YXL）和 `8000`（教学介质）。课堂 README 的三进程示例改用 `8766` 和 `8001`，课堂监听 `8781`，通过环境变量匹配端口。可分别请求课堂 `/api/health`、YXL `/healthz` 和介质 `/health` 检查服务是否启动。 [课堂启动示例](../../classroom/README.md) · [YXL 运行说明](../README.md) · [介质运行说明](../../teaching-media/README.md)

| 配置归属 | 服务端变量与边界 |
| --- | --- |
| 课堂服务 | `CLASSROOM_DB` 指定课堂库。`CLASSROOM_YXL_URL` 与 `CLASSROOM_MEDIA_URL` 指向内部服务，`CLASSROOM_YXL_TOKEN` 由课堂服务端发送给 YXL。跨设备试讲用 `CLASSROOM_PUBLIC_URL` 生成可达的扫码地址，HTTPS 启用 `CLASSROOM_SECURE_COOKIE=1`。 |
| 课堂组织 | 用 `CLASSROOM_DEMO=0` 关闭试用。正式组织首次初始化使用 `CLASSROOM_ADMIN_USERNAME`、`CLASSROOM_ADMIN_PASSWORD`，可配置 `CLASSROOM_ORG_ID`、`CLASSROOM_ORG_NAME`、`CLASSROOM_ADMIN_NAME`。已有管理员的密码由数据库管理。 |
| YXL 服务 | `YXL_DB_PATH` 指定独立 SQLite 文件，每库由单个 YXL 进程运行，模拟由单工作线程执行。配置 `YXL_API_TOKEN` 后 `/v1` 要求 Bearer 认证，课堂侧配置对应的 `CLASSROOM_YXL_TOKEN`。缺省仅允许回环访问。Bearer 作用于整个服务实例，生产租户和角色隔离需另行落实。 |
| YXL 模型与探测 | `YXL_LLM_URL`、`YXL_LLM_MODEL`、`YXL_LLM_KEY` 管理服务端模型。`YXL_MEDIA_BASE_URL`、`YXL_MEDIA_API_TOKEN`、`YXL_MEDIA_ENABLE_NETWORK` 和 `YXL_MEDIA_CAPABILITIES_PATH` 仅用于可选介质探测。 |
| 教学介质服务 | `TEACHING_MEDIA_DB` 指定介质库。`TEACHING_MEDIA_LLM_ENABLED=0` 可在当前进程使用模板联调。模型连接由服务端 `TEACHING_MEDIA_LLM_URL`、`TEACHING_MEDIA_LLM_MODEL`、`TEACHING_MEDIA_LLM_KEY` 配置。`TEACHING_MEDIA_LLM_FEEDBACK` 控制提交后模型复盘，默认关闭。介质服务宜部署在学生设备不可直达的内部地址。 |

浏览器使用课堂会话及受控介质 URL。服务间令牌、模型凭据留在各自服务端。调用模型前按授权范围筛选场景、资料和作答，课前生成只提交必要的课程目标、教学节点和资料摘录，正式答案及教师评分材料由课堂保管。排查问题时记录状态码及业务 ID，YXL 错误可用 `X-Request-Id` 关联。 [YXL 运行说明](../README.md) · [介质运行说明](../../teaching-media/README.md)
