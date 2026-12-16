# 02 标准化介质生成

本模块是独立的介质能力底座，负责把教学目标、教学设计、理论或主题和教师引导转化为可投放的 HTML 介质，并提供营销教学实验和公开演示站点。

## 目录

- teaching-media/：领域模型、生成器、HTML 渲染器、草稿/发布/尝试 API 与测试。
- product-site/：BOM 介质产品主页、介质智能体介绍页、介质实验工作台、理论实验台入口和运行配置页。
- 产品设计.md、教学模式与介质需求.md、教学实验业务设计.md：产品、教学和业务设计文档。

## 启动

要求 Python 3.12+，默认端口 8787。进入本模块目录，创建并激活虚拟环境后安装依赖：

    cd 02-standard-media
    python -m venv .venv
    source .venv/bin/activate                  # Windows PowerShell：.venv\Scripts\Activate.ps1
    pip install -e teaching-media
    python -m uvicorn demo_server:app --host 127.0.0.1 --port 8787 --app-dir product-site

demo_server.py 依赖同级 teaching-media/，不要拆散目录。127.0.0.1 是本机回环地址，不是公网链接。对外部署须增加 HTTPS、统一认证、限流、审计、反向代理和安全响应头。

只演示模板生成时，在服务端环境设置：

    TEACHING_MEDIA_LLM_ENABLED=0

## 页面

| 地址 | 用途 |
| --- | --- |
| / | BOM 介质产品主页，右上角“进入系统”通往工作台 |
| /#explore | 产品理念、介质能力、生成流程与 API 接入说明 |
| /media-agent | 标准介质智能体介绍与测试入口 |
| /media-lab | 介质实验工作台，一键生成五类格式化 HTML 介质 |
| /theory-lab | 理论实验台入口 |
| /system-config | 运行配置说明；管理接口仅允许本机并需管理令牌 |

## 介质类型

| 类型 | 教学用途 | 推荐节点 |
| --- | --- | --- |
| brief | 实验任务简报 | 准备 |
| decision_sheet | 关键决策记录单 | 实践 |
| theory_card | 理论证据与解释卡 | 实践 |
| test_prompt | 独立迁移测试 | 测试 |
| debrief_template | 结构化复盘模板 | 结束 |

每件介质都是完整 HTML，包含格式化内容、使用建议和打印样式。服务端对教师输入和模型内容做 HTML 转义；预览使用隔离 iframe，生成的 HTML 带 CSP。

## API

### 公开演示

POST /api/demo/generate：匿名演示生成五类介质，每个 IP 每分钟最多 5 次。请求字段为 topic、goal、design；使用临时 SQLite，不访问教师正式数据库。

### 草稿与发布

- POST /v1/drafts：创建课前介质草稿。
- POST /v1/drafts/{draft_id}/media/{media_id}/revisions：提交教师修订单件介质。
- POST /v1/drafts/{draft_id}/media/{media_id}/regenerations：重新生成单件介质。
- GET /v1/drafts/{draft_id}/media/{media_id}.html：返回带 CSP 的 HTML 介质。
- POST /v1/releases：发布不可变内容快照与节点放置关系。
- POST /v1/releases/{release_id}/copies：创建隔离课堂副本与运行密钥。
- GET /v1/releases/{release_id}/nodes/{node_id}/media：获取已发布介质清单。
- GET /v1/releases/{release_id}/nodes/{node_id}/media/{media_id}.html：获取已发布 HTML。

### 测试与过程事件

- POST /v1/attempts：基于发布副本创建学习/测试尝试。
- POST /v1/attempts/{attempt_id}/events：提交作答或求助事件，返回反馈决定。
- GET /v1/attempts/{attempt_id}/events/{event_id}：查询反馈发布状态。
- GET /v1/attempts/{attempt_id}/events/{event_id}/media.html：获取已释放的过程化 HTML 介质。

请求字段、鉴权头、错误与数据边界见根目录 INTERFACES.md。模型失败或超时自动回退模板，来源如实标记。过程化介质尚未在匿名公开站开放；正式开放前需补齐身份认证、学生数据授权、运行审计、内容安全和教师复核。

## 与理论、数字人模块的边界

理论服务运行在本机端口 8765；本模块页面可通过 /theory-lab 接入。理论目录和模型输出须由学科专家审核；数字人反馈为模拟数据，不是真实受众证据。外部人群源通过 YXL_ORIGINAL_BASE_URL、YXL_ORIGINAL_API_KEY 仅在服务端配置。公开演示与正式教师数据库隔离。

## 环境与安全

复制根目录 .env.example 到服务端受控位置，填写模型地址、模型名、密钥、超时等变量。密钥、数据库路径和令牌只允许服务端环境变量注入，不进入前端、日志、数据库快照或版本库。

模型配置使用 TEACHING_MEDIA_LLM_ 前缀；理论或数字人服务使用 YXL_ 前缀。真实模型未配置时可设置 TEACHING_MEDIA_LLM_ENABLED=0 验证模板模式。公开演示与教师工作台必须使用隔离数据库；日志不得记录模型密钥、完整学生答案或个人身份信息。
