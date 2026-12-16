# 01 市场营销理论

本模块承载营销理论分析、理论目录、策略协调以及数字人研究 API，是虚拟教学实验的理论依据与策略探究层。

## 目录

- YXL/：FastAPI 服务、理论目录、提示、策略协调、数字人研究接口、测试与协议文档。
- product-site/：理论实验台静态页面，可挂载到目标站点的理论子站。
- 模块功能设计.md：模块能力、业务边界与扩展方向。
- 教学模式说明.md：虚拟教学实验中的理论使用方式。

## 启动

要求 Python 3.12+，默认端口 8765。进入 YXL 目录后执行：

    uv sync
    uv run uvicorn yxl.app:app --host 127.0.0.1 --port 8765 --workers 1

不使用 uv 时，可执行 pip install -e .，再用相同参数的 uvicorn 启动。启动后访问 http://127.0.0.1:8765/docs 查看 OpenAPI。127.0.0.1 仅本机可访问，不是公网链接。

## 环境配置

从根目录 .env.example 复制配置到服务端受控位置，按目标部署环境填写：

- YXL_LLM_URL、YXL_LLM_MODEL、YXL_LLM_KEY：模型服务配置，仅在服务端注入。
- YXL_API_TOKEN、YXL_ADMIN_TOKEN：服务调用令牌和管理令牌。
- YXL_DB_PATH：服务数据库路径；生产环境应使用独立持久化目录并备份。
- YXL_PUBLIC_EXPERT_URL：介质站转发请求时使用的理论服务地址。
- YXL_ORIGINAL_BASE_URL、YXL_ORIGINAL_API_KEY：数字人外部人群/研究源。
- YXL_LOCAL_ADMIN_DEMO：仅本机演示使用，生产环境必须为 0。

不得提交 .env、真实密钥、数据库、日志或缓存。公开前端只能调用同源服务端适配器，不得把模型密钥下发到浏览器。

## 接口

理论与数字人 API 以 YXL/README.md、运行中的 /docs 和 OpenAPI 结构为准。核心能力包括理论目录与分析、理论对话、策略协调、数字人研究、问卷、预检、异步运行和报告。调用方应使用 YXL_API_TOKEN 鉴权，管理操作使用 YXL_ADMIN_TOKEN。

## 与其他模块协作

标准介质生成与实验台位于同级 02-standard-media/，默认端口 8787。理论子站可通过 /theory-lab 挂载，并可跳转 /media-agent、/media-lab。三模块通过稳定 JSON API 和业务 ID 协作，不直接共享同一个 SQLite 文件。

## 业务与安全边界

理论目录、模型生成结果和教学建议需由学科专家审核，尤其是价格、法律、金融等高风险内容。数字人反馈是模拟数据，不是真实受众证据，不能替代真实市场调研，也不能作为唯一教学评价依据。外部人群源缺失时，不得伪称已取得真实数据；生产部署须配置 HTTPS、认证、限流、审计和日志脱敏。
