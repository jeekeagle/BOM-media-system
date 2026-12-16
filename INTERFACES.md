# BOM 介质模块接口与边界

本文件定义三个模块的最小集成合同。字段、枚举和错误结构以各模块源码及运行中的 OpenAPI 为准。

## 0. 角色与调用关系

- 教师：在宿主或介质工作台输入课程目标、教学设计、理论线索和授权资料，修订、确认并发布介质。
- 宿主平台：保存课程、实验、租户与身份引用；通过服务端网关调用介质与理论 API。
- 标准介质服务：生成 HTML、维护草稿与不可变发布快照、追踪尝试与过程事件。
- 理论/数字人服务：提供理论依据、策略协调与模拟受众反馈，不替代真实教学或市场证据。
- 学生端：只获取已授权发布的 HTML，通过受控 iframe 或宿主页面嵌入，不接触模型密钥与数据库。

## 1. 部署地址

| 服务 | 默认地址 | 说明 |
| --- | --- | --- |
| 标准介质站点 | http://127.0.0.1:8787 | 产品主页、介绍页、实验工作台与理论入口 |
| 理论服务 | http://127.0.0.1:8765 | 理论分析、策略协调与数字人研究 API；OpenAPI 位于 /docs |
| 教学介质 API | 02-standard-media/teaching-media 中的 /v1 | 草稿、发布、尝试与事件；由宿主服务端管理鉴权和隔离 |

127.0.0.1 只供本机访问，不是公网链接。生产环境必须通过 HTTPS 反向代理、统一认证、限流、审计与访问控制暴露服务。

## 2. 模块边界

    01-market-theory/       理论依据、策略协调、数字人研究
    02-standard-media/      HTML 介质生成、发布与实验交付
    03-digital-population/  数字人模拟的接口边界、限制与接入说明

三模块通过稳定的 JSON API 和业务 ID 协作。宿主保留外部 ID、租户 ID、课程 ID、实验 ID 等跨模块引用；不同服务的运行时数据不应直接共享同一个 SQLite 文件。

## 2.1 HTTP 约定

- JSON 请求使用 Content-Type: application/json；错误返回稳定的 code、message 与 request_id，宿主不得解析人类可读提示做业务判断。
- 时间使用 UTC ISO 8601；ID 由服务生成，调用方保存字符串，不推断内部格式。
- 可重试请求由调用方携带幂等键或业务事件 ID；相同事件内容可安全重试，相同 ID 不同内容返回 409。
- 发布、尝试和运行记录使用冻结快照，不以原位更新覆盖历史；修订产生新草稿或新版本。
- 请求应经过服务端网关进行身份、租户和节点访问检查；HTML 使用显式 UTF-8 Content-Type 与 CSP sandbox。

## 2.2 认证与运行密钥

- 教学介质 API 的运行时端点使用 X-Media-Runtime-Key；该密钥绑定发布副本或课堂运行，不写入浏览器公共配置、版本库或日志。
- 补传使用 X-Media-Backfill，仅允许受控服务端路径；不能用它绕过事件幂等与身份校验。
- 理论服务使用 Authorization: Bearer 服务令牌；管理操作另用管理令牌，生产环境关闭本机管理演示开关。
- 模型、数据库与外部人群源凭据均由目标平台的密钥管理服务注入。日志只记录请求 ID、状态与延迟，不记录完整学生答案、个人身份信息或敏感提示。

## 3. 公开演示生成

### POST /api/demo/generate

该路由由 02-standard-media/product-site/demo_server.py 提供，是匿名公开工作台使用的演示接口。每次请求最多 5 次/分钟/IP。

请求：

    {
      "topic": "新能源汽车定价与渠道协同",
      "goal": "理解价格、渠道与品牌定位之间的权衡",
      "design": "教师提供的实验情境、理论线索、课堂约束和学生任务。"
    }

响应：

    {
      "source_summary": "模板生成",
      "media": [
        {
          "media_type": "brief",
          "stage": "prepare",
          "generated_by": "template",
          "content": {"title": "...", "paragraphs": ["..."]},
          "html": "<!doctype html>...",
          "recommendation": "..."
        }
      ]
    }

约束：

- topic 长度 2 到 120 字符；goal 长度 8 到 240 字符；design 长度 20 到 1600 字符。
- 使用临时 SQLite，请求完成后隔离，不读取或写入教师工作台数据库。
- 模型失败或结果不完整时可回退模板；source_summary 只能如实显示“模型生成”“模型生成与模板补全”或“模板生成”。
- 匿名公开站不开放过程化介质。正式开放前必须补齐学生身份、授权、审计、内容安全及教师复核。

## 4. 教学介质服务

代码位于 02-standard-media/teaching-media/，FastAPI 应用为 teaching_media.api:app。除 HTML 端点外，接口返回 JSON。

### POST /v1/drafts

创建课前介质草稿。课程、目标、教学节点和教师资料使用 Lesson 结构；可指定 media_types：

    brief
    decision_sheet
    theory_card
    test_prompt
    debrief_template

示例请求：

    {
      "title": "市场进入策略",
      "goals": [{"id": "goal-1", "description": "能够比较三种进入策略"}],
      "sources": [{"id": "source-1", "title": "教师资料", "excerpt": "已授权的教学材料摘录"}],
      "nodes": [
        {
          "id": "node-brief",
          "title": "进入实验情境",
          "stage": "prepare",
          "design": "面向本科生的市场进入决策任务。",
          "goal_ids": ["goal-1"],
          "source_ids": ["source-1"]
        }
      ],
      "media_types": ["brief", "decision_sheet", "theory_card"]
    }

响应为 Draft，包含 draft_id、lesson、媒体列表、每件介质的推荐节点与生成来源（template、model 或 teacher）。若模型结果不完整，允许模板补全；调用方必须展示真实来源。

### 介质类型与教学阶段

介质类型：brief、theory_card、decision_sheet、test_prompt、debrief_template。教学阶段：prepare、practice、test、close。生成时必须保留 media_type、stage、title、generated_by、recommendation 与来源标签。

### 修订与重新生成

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | /v1/drafts/{draft_id}/media/{media_id}/revisions | 提交教师修订后的纯文本标题和段落 |
| POST | /v1/drafts/{draft_id}/media/{media_id}/regenerations | 重新生成单件介质，失败返回 502，模型未配置返回 503 |
| GET | /v1/drafts/{draft_id}/media/{media_id}.html | 返回单件 HTML 介质 |

HTML 响应必须带 text/html; charset=utf-8，内容使用 CSP 限制脚本与外部资源，并对教师输入及模型文本做 HTML 转义。

### 发布

### POST /v1/releases

将草稿中的介质放置到教学节点，创建不可变发布版本。请求包含 draft_id 与 placements：

    {
      "draft_id": "draft-xxxx",
      "placements": [{"node_id": "node-brief", "media_id": "media-xxxx", "display": "inline"}]
    }

display 支持 inline 与 on_demand。

### GET /v1/releases/{release_id}

获取发布版本与教学放置关系。宿主应保存 release_id，而不是复制可变的草稿引用。

### POST /v1/releases/{release_id}/copies

为实验或课堂创建隔离发布副本，响应包含 runtime_key。调用方使用 X-Media-Runtime-Key 访问受保护的课堂运行时端点；runtime_key 只通过服务端或受控会话下发，不写入日志、前端公开配置或版本库。

### GET /v1/releases/{release_id}/nodes/{node_id}/media

返回该节点下已经发布的介质清单，包括 media_type、title、html_url 与 display 方式。

### GET /v1/releases/{release_id}/nodes/{node_id}/media/{media_id}.html

返回已发布的 HTML 介质。资源不可见时返回 404。

### 发布副本与运行隔离

发布版本是不可变的教学设计快照；POST /v1/releases/{release_id}/copies 为实验或课堂创建隔离副本并返回 runtime_key。不同班级、租户或实验轮次使用各自副本，避免共享可变运行状态。

### 测试与学习尝试

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | /v1/attempts | 基于 release_id 和 node_id 创建尝试；带 X-Media-Runtime-Key |
| GET | /v1/attempts/{attempt_id} | 获取尝试进度与提交状态 |
| POST | /v1/attempts/{attempt_id}/events | 提交 help_requested 或 submitted 事件 |
| GET | /v1/attempts/{attempt_id}/events/{event_id} | 查询反馈决定及是否释放过程化介质 |
| POST | /v1/releases/{release_id}/nodes/{node_id}/close | 关闭独立测试 |
| GET | /v1/releases/{release_id}/nodes/{node_id}/test-run | 查询测试是否关闭 |

事件示例：

    {
      "event_id": "event-0001",
      "kind": "submitted",
      "answer": "选择的方案及证据说明",
      "signal": "missing_evidence"
    }

服务返回 withheld、pending 或 ready 的反馈决定。独立测试的反馈应在测试关闭后释放。当前过程化信号包括 missing_evidence、mixed_variables、missing_rationale；测试模式包括 formative、independent；过程介质包括 hint_card、evidence_feedback。正式接入时，宿主必须对事件做幂等去重、身份绑定与访问审计，并禁止记录未经授权的完整学生答案。

### 数据模型与错误处理

核心对象包括 Draft、Media、Release、ReleaseCopy、Attempt、TestEvent、Decision 与 Feedback。调用方只持久化稳定 ID 和必要摘要，详细正文由服务读取。常见状态语义：404 表示资源或发布节点不可见；409 表示幂等冲突或测试状态不允许；422 表示输入不合法；502 表示模型生成失败或输出无效；503 表示模型未启用或依赖不可用。宿主应将可重试与不可重试错误区分处理，并记录 request_id 便于追踪。

### HTML 交付与 iframe 边界

HTML 端点返回 text/html; charset=utf-8，并对教师输入与模型文本做转义。默认响应头为 sandbox; default-src 'none'; style-src 'unsafe-inline'，不加载外部脚本、图片或字体。宿主应通过受控 iframe 嵌入，设置明确宽高、可访问标题与同源访问策略；不要用 innerHTML 拼接服务响应，或在宿主页面执行介质脚本。下载、打印与预览需在宿主侧单独做权限检查。

### API 版本与集成清单

/v1 为当前兼容边界；破坏性字段调整应新增版本，保留旧版本迁移窗口。宿主接入前检查：服务健康、运行密钥、发布副本、尝试创建、事件幂等、测试关闭、过程介质释放、HTML CSP、错误处理、日志脱敏、租户隔离与数据库备份。真实模型、浏览器兼容、移动端和权限必须由目标环境重新验收。

## 5. 市场营销理论服务

源码位于 01-market-theory/YXL/，默认端口 8765，OpenAPI 位于 /docs。它提供理论目录、理论分析、理论对话、策略协调与数字人研究/问卷/运行/报告等 API。

约定：

- 服务端调用可使用 Authorization: Bearer <YXL_API_TOKEN>。
- 管理接口使用 YXL_ADMIN_TOKEN；YXL_LOCAL_ADMIN_DEMO=1 仅限本机演示，生产必须关闭。
- 模型地址、模型名和密钥只由服务端管理，浏览器不得持有。
- 理论目录与模型输出必须经专家审核，不能作为未经核验的事实结论。
- 具体字段与响应结构以 01-market-theory/YXL/README.md 及运行服务的 OpenAPI 为准。

## 6. 数字人模拟模块

数字人研究、问卷、预检、异步运行、报告与策略反馈能力随理论服务提供。当前模块主要负责设计、接口边界和接入说明。

- 研究者创建研究前应完成问题、人群、工具、方案、执行和分析配置的预检。
- 运行是冻结快照，completed 或 cancelled 的原始记录不应原位重写；复测创建新运行。
- 报告必须标记 simulation；基于有效模拟样本计算的结果不能冒充真实受访者证据。
- 外部人群/研究源通过 YXL_ORIGINAL_BASE_URL 与 YXL_ORIGINAL_API_KEY 仅在服务端配置。缺失时不得伪造来源。
- 不应输入真实未成年学生、客户或未经授权的个人信息；教学身份应使用匿名 ID。

## 7. 跨模块集成建议

宿主保存以下引用：

    course_id / experiment_id / lesson_node_id
    media_draft_id / release_id / attempt_id
    strategy_id / population_ref / study_id
    external_ref / tenant_id

推荐流程：

1. 宿主通过服务端网关调用 /v1/drafts，保存 draft_id。
2. 教师审阅 HTML，必要时修订单件介质；确认后发布 release。
3. 课堂开始时创建隔离发布副本和尝试，向学生下发经租户与课堂隔离的 HTML。
4. 学生提交事件由介质服务返回学习支持决定；正式开放过程化介质前增加授权、审计和内容安全门禁。
5. 模型密钥、数据库路径与鉴权令牌由宿主密钥管理服务注入。

## 8. 安全与业务边界

- 公开演示隔离：/api/demo/generate 使用临时数据库，不触碰正式教师数据库。
- 过程化介质尚未在匿名公开站开放。
- 数字人结果为模拟数据，不能作为真实市场调研证据或唯一教学评价依据。
- 理论目录、模型输出和教学建议需要学科专家审核。
- 模板回退不得伪装成模型生成。
- 日志只记录请求 ID、状态与耗时，不记录密钥、完整学生答案、个人身份信息或敏感模型提示。
