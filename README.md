# BOM 介质｜标准化 HTML 教学介质生成系统

BOM 介质是一套面向经济管理类虚拟教学实验的标准化介质生成底座。教师输入主题、教学目标、理论线索和教学设计后，系统按“准备、实践、测试、复盘”四个教学节点生成任务简报、决策记录单、理论证据卡、迁移测试和复盘模板，并以独立 HTML 交付。它既可以作为单独的产品站点运行，也可以作为 HTTP API 接入营销智能体平台、LMS 或虚拟实验系统。

## 交付组成

本迁移包包含三个同级模块：

    01-market-theory/       市场营销理论、策略协调与数字人研究 API
    02-standard-media/      标准化介质生成、产品主页、实验工作台与理论入口
    03-digital-population/  数字人模拟设计、接口边界与接入说明

介质服务的核心代码位于 02-standard-media/teaching-media/，站点运行入口位于 02-standard-media/product-site/。站点需要依赖同级 teaching-media 源码，解压后请保持目录结构不变。

## 核心能力

- 教学对齐：每件介质绑定教学目标、教学节点、教师资料和推荐使用位置。
- 标准交付：五类介质均由统一 HTML 渲染器输出，包含格式化内容、使用说明、打印样式与安全 CSP。
- 课前批量生成：由课程、目标和节点生成一套课前介质草稿，教师审阅后可修订和发布不可变版本。
- 测试与过程支持：服务具备尝试、事件和反馈模型；按学生过程动态生成的介质尚未在匿名公开站开放。
- 模型与模板双路径：未配置模型、模型失败或输出不完整时回退到模板，来源标签如实显示。
- 独立集成：产品主页与工作台可单独部署；生成、发布、尝试和事件能力可经标准 API 被宿主服务端调用。
- 数据隔离：公开演示使用临时数据库；教师数据库、模型密钥与服务令牌仅保留在服务端。

## 快速启动

要求 Python 3.12+，推荐使用 uv，也可使用 venv + pip。

### 标准介质站点（端口 8787）

    cd 02-standard-media
    python -m venv .venv
    .venv/Scripts/activate              # Windows PowerShell 使用 .venv\Scripts\Activate.ps1
    pip install fastapi httpx uvicorn
    python -m uvicorn demo_server:app --host 127.0.0.1 --port 8787 --app-dir product-site

只演示模板生成时设置环境变量：

    TEACHING_MEDIA_LLM_ENABLED=0

使用真实模型时，在服务端配置 TEACHING_MEDIA_LLM_URL、TEACHING_MEDIA_LLM_MODEL、TEACHING_MEDIA_LLM_KEY；不要把真实密钥写入前端、Git 或日志。

### 市场营销理论服务（端口 8765，可选）

    cd 01-market-theory/YXL
    uv sync
    uv run uvicorn yxl.app:app --host 127.0.0.1 --port 8765 --workers 1

不使用 uv 时，可执行 pip install -e . 后启动相同 Uvicorn 命令。

## 页面入口

| 地址 | 用途 |
| --- | --- |
| http://127.0.0.1:8787/ | BOM 介质产品主页；右上角“进入系统”通往介质工作台 |
| http://127.0.0.1:8787/#explore | 产品理念与能力介绍 |
| http://127.0.0.1:8787/media-lab | 介质实验工作台：一键生成、预览与下载五类 HTML 介质 |
| http://127.0.0.1:8787/media-agent | 标准介质智能体介绍、功能与测试入口 |
| http://127.0.0.1:8787/theory-lab | 理论实验台入口 |
| http://127.0.0.1:8787/system-config | 运行配置说明；管理接口仅允许本机并需管理令牌 |
| http://127.0.0.1:8765/docs | 理论服务的 OpenAPI 文档 |

127.0.0.1 仅是本机回环地址，不是公网链接。公网部署必须配置 HTTPS、统一身份认证、限流、审计、反向代理和安全响应头，不能直接暴露开发服务器。

## API 概览

完整合同见 INTERFACES.md。公开工作台使用的匿名演示接口是：

    POST /api/demo/generate

它接收 topic、goal、design，返回五类介质及 source_summary。接口使用临时 SQLite，不接触教师工作台数据库。

教学介质服务提供：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | /v1/drafts | 按课程、目标、资料和教学节点创建介质草稿 |
| POST | /v1/drafts/{draft_id}/media/{media_id}/revisions | 教师修订单件介质 |
| POST | /v1/drafts/{draft_id}/media/{media_id}/regenerations | 重新生成单件介质 |
| GET | /v1/drafts/{draft_id}/media/{media_id}.html | 获取带 CSP 的 HTML 介质 |
| POST | /v1/releases | 发布不可变介质版本 |
| POST | /v1/releases/{release_id}/copies | 创建带运行密钥的发布副本 |
| GET | /v1/releases/{release_id}/nodes/{node_id}/media | 获取节点下的已发布介质 |
| POST | /v1/attempts | 创建学习或测试尝试 |
| POST | /v1/attempts/{attempt_id}/events | 记录作答、求助等过程事件并返回反馈决定 |
| GET | /v1/attempts/{attempt_id}/events/{event_id}/media.html | 获取已释放的过程化介质 |

理论、策略协调、数字人研究、问卷、预检、异步运行与报告接口随 01-market-theory/YXL 提供，详见该模块的 README 与 OpenAPI。

## 迁移到其他智能体平台

1. 在目标系统建立三个同级模块目录，将本包内容依次放入。
2. 初始化 Python 3.12+ 环境；理论服务在 01-market-theory/YXL 下安装依赖，标准介质站安装 02-standard-media/teaching-media。
3. 从根目录 .env.example 复制配置到服务器受控位置，仅在服务端填写真实值。
4. 分别启动 8765 与 8787 服务，验证页面、模板生成和 /docs。
5. 在目标平台初始化独立数据库、备份策略、身份认证、审计和日志脱敏。
6. 宿主维护 course_id、experiment_id、node_id、media_draft_id、release_id、attempt_id 等跨模块引用，不直接让多个服务共用同一个 SQLite 文件。
7. 先以专家审核过的理论和少量课程灰度运行，再扩大范围。

详细步骤与验收记录见 MIGRATION_NOTES.md。

## 数据、安全与教学边界

- 公开演示与教师工作台使用隔离数据库；演示请求结束即释放临时数据库。
- 模型失败、超时或输出不完整时回退模板。source_summary 只能为“模型生成”“模型生成与模板补全”或“模板生成”，不得伪造模型来源。
- 过程化介质暂未在匿名公开站开放。正式开放前必须补齐身份认证、学生数据授权、审计、内容安全和教师复核。
- 理论目录、模型输出和教学建议需要学科专家审核，尤其是价格、法律、金融等高风险内容。
- 数字人反馈是模拟数据，不是真实受访者证据，也不能替代真实市场调研或作为唯一教学评价依据。
- 外部人群/研究源通过 YXL_ORIGINAL_BASE_URL 和 YXL_ORIGINAL_API_KEY 在服务端配置；未配置时不得伪称使用真实人群数据。
- 不提交 .env、真实密钥、数据库、日志、缓存、截图或包含排敏用户目录的绝对路径。

## 已验证范围

迁移源码最近一次非浏览器测试结果为 16 passed、1 skipped；运行态检查覆盖主页、介质智能体介绍页、介质工作台、理论入口、样式资源和公开演示生成。浏览器用例因当前运行环境未安装 Playwright 而跳过，正式上线前仍需在目标环境执行浏览器验收。

## 已知限制

- 当前公开站只开放课前体系化介质生成；学生过程化介质需要登录、授权与教师复核后才能开放。
- 数字人输出是模拟结果，不是真实受访者数据；理论内容与模型输出需要学科专家审核。
- 迁移包不包含历史数据库、教师私有资料、运行凭据和验收截图。目标平台需单独设计数据迁移、租户隔离与备份策略。
- 浏览器自动化用例依赖 Playwright；本次干净包验收执行了非浏览器测试。

## GitHub 迁移交付

- 正式仓库：[BOM-media-system](https://github.com/jeekeagle/BOM-media-system)
- 源码分支：origin/main；迁移 ZIP：TRANSFER/yxl-three-modules-migration-20261216.zip 及 Release 附件。
- 仓库名为 BOM-media-system，对应中文项目名“BOM-介质”。GitHub 将中文仓库名规范化，正式地址以此英文名为准。
- 完整源码、测试、样例、迁移说明和锁文件均在仓库中；ZIP 便于快速交付到其他环境，但不替代版本控制。
- 接收方应阅读 MIGRATION_NOTES.md，并在目标环境中重新执行安装、权限、真实模型和浏览器验收。

## 相关文档

- INTERFACES.md：模块接口合同、鉴权、幂等与跨模块数据边界。
- MIGRATION_NOTES.md：迁移步骤、验收记录、风险与回滚建议。
- 02-standard-media/README.md：介质模块启动、页面和 API。
- 01-market-theory/README.md：理论服务启动与接入。
- 03-digital-population/README.md：数字人模拟的接口边界和限制。
