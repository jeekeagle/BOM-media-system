import hmac
import ipaddress
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Header, Path as PathParam, Query, Request, Response, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .design import MAX_UNITS, digest, inspect
from .engine import Engines
from .schema import (
    PURCHASE_TASK, AssetCreated, Capabilities, EvolutionResult, HostFeedback, Instrument, Key, Notice, Population,
    PopulationEvolution, PopulationJob, PopulationJobRequest, Preflight, Problem, Report, ResponsePage,
    RunEvent, RunEventPage, RunRecord, StartRun, Study, StudyRecord,
)
from .population_source import PopulationSource, execute_population_job
from .store import Fault, Store
from .worker import execute
from .theories import get_theory, list_theories, recommend_theories
from .platform import create_scenario_workflow, platform_registry
from .expert_engine import analyze_async, deterministic_match, route_theories_async, ExpertEngineError, ProviderNotConfigured, ProviderSettings, AUTO_THEORY_LIMIT
from .prompt_registry import prompt_stats
from .media_adapter import create_media_connector, MediaAdapterError
from . import strategy as coordinator
from .admin_config import load_config, save_config
from . import agent_versions
from .reporting_markdown import REPORT_SCHEMA_VERSION, render_report_markdown, report_schema
from .theory_chat import TheoryChatRequest, chat_with_theory


def create_app(db_path=None, *, token=None, engines=None, population_source=None, strategy_lab=False):
    store = Store(db_path or os.getenv("YXL_DB_PATH") or Path("data/yxl.sqlite3"))
    token = token if token is not None else os.getenv("YXL_API_TOKEN")
    provider = ProviderSettings.from_env()
    bearer = HTTPBearer(auto_error=False)
    source = population_source if population_source is not None else PopulationSource.from_env()
    system_config = load_config()
    provider_settings = ProviderSettings.model_validate(system_config["provider"])
    if engines is None:
        try:
            completion_url = provider_settings.completion_url()
        except ProviderNotConfigured:
            completion_url = None
        engines = Engines(completion_url, provider_settings.model, provider_settings.key)

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="yxl-runner")
        population_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="yxl-population")
        app.state.pool = pool
        app.state.population_pool = population_pool
        try:
            for run_id in store.recover():
                pool.submit(execute, store, engines, run_id)
            for job_id in store.recover_population_jobs():
                population_pool.submit(execute_population_job, store, source, job_id)
            yield
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
            population_pool.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(
        title="YXL Reference Price Lab API" if strategy_lab else "YXL Marketing Expert Platform API",
        version="1.0.0",
        description="Marketing theory expert analysis, digital-population simulation workflows, and teaching-media adapter status. "
                    "Simulation outputs are synthetic and are not evidence from real respondents. Teaching-media generation is not available until an external contract is configured.",
        lifespan=lifespan,
    )
    if not token:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.middleware("http")
    async def correlate(request, call_next):
        request.state.request_id = uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        if request.url.path.startswith("/v1/admin/") or request.url.path in {
            "/v1/admin/theories", "/v1/theory-prompts/stats",
            "/v1/system-config", "/v1/system-config/test",
        }:
            response.headers["Cache-Control"] = "no-store"
        return response

    def problem(request, fault):
        body = Problem(code=fault.code, message=fault.message, request_id=request.state.request_id,
                       retryable=fault.retryable, details=fault.details)
        headers = {"Retry-After": "3"} if fault.status == 429 else {}
        if fault.status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        return JSONResponse(body.model_dump(mode="json"), status_code=fault.status, headers=headers)

    @app.exception_handler(Fault)
    async def fault_handler(request: Request, exc: Fault):
        return problem(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        details = [
            Notice(code="INVALID_FIELD", path="/" + "/".join(
                str(part).replace("~", "~0").replace("/", "~1") for part in e["loc"]
            ), message=e["msg"]) for e in exc.errors()
        ]
        malformed = any(e["type"] == "json_invalid" for e in exc.errors())
        return problem(request, Fault(400 if malformed else 422, "INVALID_JSON" if malformed else "INVALID_REQUEST",
                                      "Request failed validation", details=details))

    def authorize(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)]):
        if token:
            if credentials is None or not hmac.compare_digest(credentials.credentials.encode(), token.encode()):
                raise Fault(401, "INVALID_TOKEN", "A valid deployment bearer token is required")
        else:
            peer = request.client.host if request.client else ""
            try:
                is_local = ipaddress.ip_address(peer).is_loopback
            except ValueError:
                is_local = peer == "testclient" and request.url.hostname == "testserver"
            if not is_local:
                raise Fault(403, "LOCAL_ONLY", "Configure YXL_API_TOKEN before making remote requests")

    def authorize_admin(request: Request):
        admin_token = os.getenv("YXL_ADMIN_TOKEN", "")
        supplied = request.headers.get("X-YXL-Admin-Token", "")
        if not admin_token:
            raise Fault(503, "ADMIN_NOT_CONFIGURED", "Administrator access is not configured")
        if not hmac.compare_digest(supplied.encode(), admin_token.encode()):
            raise Fault(401, "INVALID_ADMIN_TOKEN", "A valid administrator token is required")

    api = APIRouter(prefix="/v1", dependencies=[Depends(authorize)], responses={
        code: {"model": Problem} for code in (400, 401, 403, 404, 409, 412, 422, 429)
    })

    static_dir = Path(__file__).with_name("static")
    if strategy_lab:
        @app.get("/strategy.{extension}", include_in_schema=False)
        def lab_asset(extension: str):
            if extension not in {"html", "css", "js"}:
                return Response(status_code=404)
            return FileResponse(static_dir / f"strategy.{extension}", headers={"Cache-Control": "no-cache"})
    elif static_dir.is_dir() and (static_dir / "index.html").is_file():
        app.mount("/workspace", StaticFiles(directory=static_dir, html=True), name="workspace")

    @app.get("/", include_in_schema=False)
    def root():
        if strategy_lab:
            return RedirectResponse("/strategy.html")
        return RedirectResponse("/workspace/" if (static_dir / "index.html").is_file() else "/docs")

    @app.get("/healthz", tags=["System"])
    def health():
        with store.connect() as database:
            database.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
        return {"status": "ok"}

    @api.get("/capabilities", response_model=Capabilities, tags=["System"])
    def capabilities():
        return Capabilities(
            api_version="1", modes=["survey", "interview", "comparison", "decision"],
            item_types=["single_choice", "multiple_choice", "number", "scale", "open_text", "variant_choice",
                        "purchase_decision"],
            exposure_modes=["choice_set", "between_subjects", "within_subjects"], engines=list(engines.revisions),
            decision_tasks=[PURCHASE_TASK],
            max_samples=200, max_items=24, max_variants=4, max_execution_units=MAX_UNITS,
            authentication="bearer" if token else "local", delivery=["polling", "event_cursor"],
            original_population_import=source is not None, original_population_generation=source is not None,
        )

    @api.get("/platforms", tags=["Platform"])
    def platforms():
        return {"items": platform_registry(), "contract_version": "1.0"}

    @api.get("/platform-capabilities", tags=["Platform"])
    def expert_capabilities():
        items = platform_registry()
        return {
            "contract_version": "1.0",
            "api_version": "1",
            "platforms": items,
            "theory_count": len(list_theories(limit=200)),
            "prompt_integrity": {k: v for k, v in prompt_stats().items() if k != "sha256"},
            "auth": "bearer" if token else "loopback_only",
        }

    @api.get("/theory-prompts/stats", tags=["Theory Experts"], dependencies=[Depends(authorize_admin)])
    def theory_prompt_stats():
        return prompt_stats()

    @api.get("/agent-report-schema", tags=["Theory Experts"])
    def get_agent_report_schema():
        return report_schema()

    @api.get("/admin/agents", tags=["System"], dependencies=[Depends(authorize_admin)])
    def admin_agents():
        items = agent_versions.list_agents()
        return {"items": items, "count": len(items)}

    @api.get("/admin/agents/{agent_id}/versions", tags=["System"], dependencies=[Depends(authorize_admin)])
    def admin_agent_versions(agent_id: str):
        items = agent_versions.versions(agent_id)
        if items is None:
            raise Fault(404, "AGENT_NOT_FOUND", "Agent not found")
        return {"items": items}

    class AgentDraft(BaseModel):
        name: str = Field(min_length=1, max_length=160)
        essence: str = Field(min_length=1, max_length=12000)
        content: str = Field(default="", max_length=40000)
        prompt: str = Field(default="", max_length=40000)
        change_note: str = Field(default="编辑草稿", max_length=500)

    @api.put("/admin/agents/{agent_id}/draft", tags=["System"], dependencies=[Depends(authorize_admin)])
    def save_agent_draft(agent_id: str, body: AgentDraft):
        result = agent_versions.save_draft(agent_id, body.model_dump(exclude={"change_note"}), body.change_note)
        if result is None:
            raise Fault(404, "AGENT_NOT_FOUND", "Agent not found")
        return result

    class AgentPublish(BaseModel):
        version: int = Field(ge=1)

    @api.post("/admin/agents/{agent_id}/publish", tags=["System"], dependencies=[Depends(authorize_admin)])
    def publish_agent(agent_id: str, body: AgentPublish):
        result = agent_versions.publish(agent_id, body.version)
        if result is None:
            raise Fault(404, "AGENT_NOT_FOUND", "Agent not found")
        if result.get("error") == "NO_DRAFT":
            raise Fault(409, "NO_AGENT_DRAFT", "Create a draft before publishing")
        if result.get("error") == "STALE_DRAFT":
            raise Fault(409, "STALE_AGENT_DRAFT", "Draft changed; reload before publishing")
        return result

    @api.post("/admin/agents/{agent_id}/versions/{version}/restore", tags=["System"], dependencies=[Depends(authorize_admin)])
    def restore_agent_version(agent_id: str, version: int):
        history = agent_versions.versions(agent_id)
        source = next((item for item in history or [] if item["version"] == version), None)
        if source is None:
            raise Fault(404, "AGENT_VERSION_NOT_FOUND", "Agent version not found")
        return agent_versions.save_draft(agent_id, {key: source[key] for key in ("name", "essence", "content", "prompt")},
                                         f"从 v{version} 恢复为新草稿")

    @api.get("/admin/theories", tags=["System"], dependencies=[Depends(authorize_admin)])
    def admin_theories():
        prompt_data = prompt_stats()
        hashes = prompt_data.get("sha256", {})
        return {"items": [
            {**item.model_dump(mode="json"),
             "enabled": item.id in system_config["enabled_theory_ids"],
             "prompt_present": item.id in hashes}
            for item in list_theories(limit=200)
        ]}

    @api.get("/media/status", tags=["Teaching Media"])
    def media_status(probe: bool = False):
        connector = create_media_connector()
        try:
            status = connector.probe_capabilities() if probe else connector.status()
        except MediaAdapterError as exc:
            raise Fault(502, "MEDIA_ADAPTER_ERROR", str(exc)) from exc
        return status.as_dict()

    @api.get("/theories", tags=["Theory Experts"])
    def theories(query: str | None = None, category: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=200)] = 100):
        active_ids = set(system_config["enabled_theory_ids"])
        items = [item for item in list_theories(query, category, 200) if item.id in active_ids][:limit]
        return {"items": [item.model_dump(mode="json") for item in items],
                "count": len(items), "catalog_version": "1.0"}

    @api.get("/theories/{theory_id}", tags=["Theory Experts"])
    def theory_detail(theory_id: str):
        if theory_id not in system_config["enabled_theory_ids"]:
            raise Fault(404, "THEORY_NOT_FOUND", "Theory catalog entry was not found")
        item = get_theory(theory_id)
        if item is None:
            raise Fault(404, "THEORY_NOT_FOUND", "Theory catalog entry was not found")
        return item.model_dump(mode="json")

    class TheoryAnalysisRequest(BaseModel):
        scenario: str = Field(min_length=5, max_length=6000)
        limit: int = Field(default=5, ge=1, le=20)
        selected_theory_ids: list[str] = Field(default_factory=list, max_length=20)
        theory_ids: list[str] = Field(default_factory=list, max_length=20)
        selected_theories: list[str] = Field(default_factory=list, max_length=20)
        goal: str | None = Field(default=None, max_length=80)
        audience: str | None = Field(default=None, max_length=80)
        context: dict | None = None

    class SystemConfigUpdate(BaseModel):
        provider_url: str = Field(min_length=8, max_length=300)
        provider_model: str = Field(min_length=1, max_length=120)
        provider_key: str | None = Field(default=None, max_length=1000)
        clear_provider_key: bool = False
        enabled_theory_ids: list[str] = Field(max_length=200)
        auto_theory_limit: int = Field(ge=1, le=5)
        features: dict[str, bool]

    @api.get("/system-config", tags=["System"], dependencies=[Depends(authorize_admin)])
    def get_system_config():
        prompt_data = prompt_stats()
        return {
            "provider": {
                "url": provider_settings.url,
                "model": provider_settings.model,
                "key_configured": bool(provider_settings.key),
            },
            "features": dict(system_config["features"]),
            "enabled_theory_ids": list(system_config["enabled_theory_ids"]),
            "auto_theory_limit": system_config["auto_theory_limit"],
            "catalog_count": len(list_theories(limit=200)),
            "prompt_integrity": {key: value for key, value in prompt_data.items() if key != "sha256"},
            "api_version": "1",
        }

    @api.put("/system-config", tags=["System"], dependencies=[Depends(authorize_admin)])
    def update_system_config(body: SystemConfigUpdate):
        catalog_ids = {item.id for item in list_theories(limit=200)}
        if len(set(body.enabled_theory_ids)) != len(body.enabled_theory_ids) or not set(body.enabled_theory_ids) <= catalog_ids:
            raise Fault(422, "INVALID_THEORY_SELECTION", "启用列表包含重复或未知理论。")
        required_features = {"single_analysis", "multi_theory_analysis", "digital_population_bridge"}
        if set(body.features) != required_features:
            raise Fault(422, "INVALID_FEATURES", "功能配置字段不完整。")
        key = provider_settings.key if body.provider_key is None else body.provider_key.strip()
        if body.clear_provider_key:
            key = ""
        updated_provider = ProviderSettings(
            url=body.provider_url.strip(), model=body.provider_model.strip(), key=key,
            timeout_seconds=provider_settings.timeout_seconds,
        )
        if updated_provider.url.rstrip("/") != provider_settings.url.rstrip("/"):
            raise Fault(422, "PROVIDER_URL_ENV_MANAGED", "模型服务地址由部署环境管理，配置页只允许调整模型名称。")
        if key:
            updated_provider.completion_url()
        next_config = {
            **system_config, "features": dict(body.features),
            "enabled_theory_ids": list(body.enabled_theory_ids),
            "auto_theory_limit": body.auto_theory_limit,
            "provider": {"url": updated_provider.url, "model": updated_provider.model},
        }
        try:
            save_config(next_config)
        except OSError as exc:
            raise Fault(500, "CONFIG_SAVE_FAILED", "配置文件写入失败，运行配置未变更。") from exc
        system_config.clear()
        system_config.update(next_config)
        provider_settings.url = updated_provider.url
        provider_settings.model = updated_provider.model
        provider_settings.key = updated_provider.key
        engines.url = updated_provider.completion_url() if updated_provider.key else None
        engines.model = updated_provider.model
        engines.key = updated_provider.key
        return get_system_config()

    @api.post("/system-config/test", tags=["System"], dependencies=[Depends(authorize_admin)])
    async def test_system_provider():
        if not provider_settings.key:
            raise Fault(422, "MODEL_KEY_MISSING", "请先填写模型服务密钥。")
        import httpx
        try:
            async with httpx.AsyncClient(timeout=provider_settings.timeout_seconds, trust_env=False) as client:
                response = await client.post(
                    provider_settings.completion_url(),
                    headers={"Authorization": f"Bearer {provider_settings.key}"},
                    json={"model": provider_settings.model, "temperature": 0, "max_tokens": 8,
                          "messages": [{"role": "user", "content": "Reply with OK."}]},
                )
                response.raise_for_status()
                if not response.json().get("choices"):
                    raise ValueError("empty completion")
        except Exception as exc:
            raise Fault(502, "MODEL_CONNECTION_FAILED", "模型连接测试失败，请检查地址、模型名和密钥。") from exc
        return {"status": "connected", "model": provider_settings.model}

    @api.post("/theory-analyses", tags=["Theory Experts"], responses={504: {"model": Problem}})
    async def theory_analysis(body: TheoryAnalysisRequest):
        selected_ids = list(dict.fromkeys(body.selected_theory_ids + body.theory_ids + body.selected_theories))
        if len(selected_ids) > 1 and not system_config["features"].get("multi_theory_analysis", True):
            raise Fault(403, "FEATURE_DISABLED", "多理论综合分析功能当前已关闭。")
        if len(selected_ids) == 1 and not system_config["features"].get("single_analysis", True):
            raise Fault(403, "FEATURE_DISABLED", "单理论分析功能当前已关闭。")
        if not selected_ids and not system_config["features"].get("multi_theory_analysis", True):
            raise Fault(403, "FEATURE_DISABLED", "多理论综合分析功能当前已关闭。")
        settings = provider_settings.model_copy()
        snapshot = agent_versions.snapshot()
        def load_prompt(theory_id):
            return snapshot[theory_id]["prompt"]
        try:
            if selected_ids:
                if not set(selected_ids) <= set(system_config["enabled_theory_ids"]):
                    raise Fault(422, "THEORY_DISABLED", "所选理论中包含未启用的条目。")
                result = await analyze_async(body.scenario, selected_ids, settings=settings,
                                             prompt_loader=load_prompt, agents=snapshot)
                routing = None
            else:
                cap = min(body.limit, system_config["auto_theory_limit"])
                routing = await route_theories_async(
                    body.scenario, settings=settings,
                    theory_ids=system_config["enabled_theory_ids"], limit=cap, agents=snapshot,
                )
                selected_ids = routing.theory_ids[:cap]
                if not selected_ids:
                    raise Fault(422, "NO_ACTIVE_THEORIES", "没有可用于本问题的已启用理论。")
                if len(routing.theory_ids) > cap:
                    routing = routing.model_copy(update={
                        "theory_ids": selected_ids,
                        "uncertainty": [*routing.uncertainty, f"按本次上限使用前 {cap} 个候选理论。"],
                    })
                result = await analyze_async(body.scenario, selected_ids, settings=settings,
                                             prompt_loader=load_prompt, agents=snapshot)
            recs = []
            for analysis in result.analyses:
                theory = get_theory(analysis.theory_id)
                recs.append({"theory": theory.model_dump(mode="json") if theory else {"id": analysis.theory_id},
                             "analysis": analysis.model_dump(mode="json")})
            used = [*selected_ids, 'workflow.report']
            if routing:
                used += ['workflow.dispatch', 'workflow.evaluate']
            versions_used = {key: snapshot[key]['version'] for key in used}
            created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            markdown = render_report_markdown(result, {key: snapshot[key]['name'] for key in selected_ids},
                                              created_at=created_at, routing=routing, agent_versions=versions_used)
            return {
                **result.model_dump(mode="json"),
                "protocol_version": REPORT_SCHEMA_VERSION,
                "report_schema_ref": "/v1/agent-report-schema",
                "report_id": uuid4().hex,
                "created_at": created_at,
                "report_markdown": markdown,
                "provenance": {"selected_theory_ids": [item.theory_id for item in result.analyses],
                               "agent_versions": versions_used,
                               "provider_model": settings.model},
                "summary": result.synthesis or "理论分析完成；请结合证据缺口与适用边界复核。",
                "recommendations": recs,
                "candidates": [entry["theory"] for entry in recs],
                "selected_theory_ids": [item.theory_id for item in result.analyses],
                "basis": {"type": "llm_structured_analysis", "llm_used": True,
                          "provider_model": settings.model},
                "routing": routing.model_dump(mode="json") if routing else None,
                "limitations": ["理论提示词资料与目录尚未经本平台专家审核。",
                                "模型分析不是实证结果；需要通过研究或实验检验假设。"],
            }
        except Fault:
            raise
        except ExpertEngineError as exc:
            raise Fault(getattr(exc, "status_code", 422), exc.code, exc.message) from exc
        except Exception as exc:
            # Do not leak provider response bodies, credentials, or transport internals.
            raise Fault(502, "EXPERT_SERVICE_FAILURE", "专家分析服务暂时失败，请稍后重试。") from exc

    @api.post("/theory-agents/{theory_id}/chat", tags=["Theory Experts"])
    async def theory_agent_chat(theory_id: str, body: TheoryChatRequest):
        if theory_id not in system_config["enabled_theory_ids"]:
            raise Fault(422, "THEORY_DISABLED", "该理论未启用，暂不能对话。")
        record = get_theory(theory_id)
        if record is None:
            raise Fault(404, "THEORY_NOT_FOUND", "未找到该理论。")
        snapshot = agent_versions.snapshot()
        agent = snapshot.get(theory_id)
        if not agent:
            raise Fault(503, "THEORY_AGENT_UNAVAILABLE", "该理论智能体版本尚未初始化。")
        if body.expected_version is not None and body.expected_version != agent["version"]:
            raise Fault(409, "AGENT_VERSION_CHANGED", "该理论已发布新版本，请新建对话后继续，以免同一对话混用版本。")
        try:
            history = body.ordered_history()[:-1]
        except ValueError as exc:
            raise Fault(422, "INVALID_CHAT_HISTORY", str(exc)) from exc
        try:
            answer = await chat_with_theory(
                theory_id, record.name, history, body.message, settings=provider_settings.model_copy(),
                agent=agent,
            )
            return {"protocol_version": "yxl.theory-chat/1.0", "theory_id": theory_id,
                    "theory_name": agent["name"], "agent_version": agent["version"],
                    "reply_markdown": answer, "turn_count": len(body.history) // 2 + 1}
        except ExpertEngineError as exc:
            raise Fault(exc.status_code, exc.code, exc.message) from exc
        except Exception as exc:
            raise Fault(502, "THEORY_CHAT_FAILURE", "理论对话暂时失败，请稍后重试。") from exc

    @api.get("/theory-recommendations", tags=["Theory Experts"])
    def theory_recommendations(scenario: str = Query(min_length=1, max_length=6000),
                               limit: Annotated[int, Query(ge=1, le=20)] = 5):
        try:
            return deterministic_match(scenario, limit).model_dump(mode="json")
        except ExpertEngineError as exc:
            raise Fault(getattr(exc, "status_code", 422), exc.code, exc.message) from exc

    class SimulationStudyDraft(BaseModel):
        title: str = Field(min_length=1, max_length=200)
        mode: str = Field(default="survey", pattern="^(survey|interview|comparison)$")
        objective: str = Field(min_length=1, max_length=6000)
        population_ref: dict
        instrument_ref: dict
        scenario: str | None = Field(default=None, min_length=1, max_length=6000)
        variants: list[dict] = Field(default_factory=list, max_length=4)
        design: dict

    @api.post("/workflows/{workflow_id}/simulation-studies", status_code=201, tags=["Platform"])
    def workflow_simulation_draft(workflow_id: Key, body: SimulationStudyDraft):
        """Create a digital-population study draft from explicit user-supplied study assets."""
        try:
            study = Study.model_validate({"title": body.title, "mode": body.mode, "objective": body.objective,
                "population_ref": body.population_ref, "instrument_ref": body.instrument_ref,
                "scenario": body.scenario, "variants": body.variants, "design": body.design})
        except ValidationError as exc:
            raise Fault(422, "INVALID_STUDY_DRAFT", "Study draft failed validation; verify asset refs and design") from exc
        created = store.put_study(study.model_dump(mode="json"), workflow_id=workflow_id)
        return {"workflow_id": workflow_id, "study": created, "next_action": "validate",
                "simulation_started": False,
                "notice": "Study is a draft. Validate and explicitly start a run after user review.",
                "basis": "simulation_planned_not_executed"}

    class WorkflowRequest(BaseModel):
        scenario: str = Field(min_length=5, max_length=6000)
        max_theories: int = Field(default=5, ge=1, le=10)

    @api.post("/workflows", status_code=202, tags=["Platform"])
    def create_workflow(body: WorkflowRequest):
        rec = recommend_theories(body.scenario, body.max_theories)
        workflow = create_scenario_workflow(body.scenario, [item.model_dump(mode="json") for item in rec.candidates])
        return {**store.put_workflow(workflow), "simulation_study_ids": []}

    @api.get("/workflows/{workflow_id}", tags=["Platform"])
    def get_workflow(workflow_id: Key):
        """Retrieve the saved plan and its linked study IDs; run state has a separate contract."""
        return store.workflow(workflow_id)

    def read_asset(kind, asset_id, version):
        return {"id": asset_id, "version": version, **store.asset(kind, asset_id, version)}

    class PopulationRecord(Population, AssetCreated):
        pass

    class InstrumentRecord(Instrument, AssetCreated):
        pass

    @api.post("/population-jobs", status_code=202, response_model=PopulationJob, tags=["Assets"],
              responses={503: {"model": Problem}})
    def queue_population_job(body: PopulationJobRequest, idempotency_key: Annotated[Key, Header()],
                             request: Request, response: Response):
        data = body.model_dump(mode="json")
        job, created = store.queue_population(idempotency_key, data, digest(data), enabled=source is not None)
        if created:
            request.app.state.population_pool.submit(execute_population_job, store, source, job["id"])
        response.headers["Location"] = f"/v1/population-jobs/{job['id']}"
        return job

    @api.get("/population-jobs/{job_id}", response_model=PopulationJob, tags=["Assets"])
    def population_job(job_id: Key):
        return store.population_job(job_id)

    @api.get("/population-jobs/{job_id}/life-stories", tags=["Assets"], responses={502: {"model": Problem}})
    def population_job_life_stories(job_id: Key):
        job = store.population_job(job_id)
        summary = job["life_story_generation"]
        if summary and summary.get("status") == "scheduled":
            if source is None:
                raise Fault(503, "POPULATION_SOURCE_NOT_CONFIGURED", "Configure the original population connector")
            summary = source.life_story_progress(job["source_population_id"], summary)
        return {"job_id": job_id, "life_story_generation": summary}

    @api.post("/populations", status_code=201, response_model=AssetCreated, tags=["Assets"])
    def create_population(body: Population):
        return store.put_asset("populations", body.model_dump(mode="json"))

    @api.post("/populations/{asset_id}/versions", status_code=201, response_model=AssetCreated, tags=["Assets"])
    def publish_population(asset_id: Key, body: Population):
        return store.put_asset("populations", body.model_dump(mode="json"), asset_id)

    @api.get("/populations/{asset_id}/versions/{version}", response_model=PopulationRecord, tags=["Assets"])
    def get_population(asset_id: Key, version: Annotated[int, PathParam(ge=1)]):
        return read_asset("populations", asset_id, version)

    @api.post("/populations/{asset_id}/versions/{version}/evolutions", status_code=201,
              response_model=EvolutionResult, tags=["Assets"])
    def evolve_population(asset_id: Key, version: Annotated[int, PathParam(ge=1)], body: PopulationEvolution,
                          idempotency_key: Annotated[Key, Header()]):
        return store.evolve(asset_id, version, idempotency_key, body, digest(body.model_dump(mode="json")))

    @api.post("/instruments", status_code=201, response_model=AssetCreated, tags=["Assets"])
    def create_instrument(body: Instrument):
        return store.put_asset("instruments", body.model_dump(mode="json"))

    @api.post("/instruments/{asset_id}/versions", status_code=201, response_model=AssetCreated, tags=["Assets"])
    def publish_instrument(asset_id: Key, body: Instrument):
        return store.put_asset("instruments", body.model_dump(mode="json"), asset_id)

    @api.get("/instruments/{asset_id}/versions/{version}", response_model=InstrumentRecord, tags=["Assets"])
    def get_instrument(asset_id: Key, version: Annotated[int, PathParam(ge=1)]):
        return read_asset("instruments", asset_id, version)

    def etag(response, study):
        response.headers["ETag"] = f'"{study["revision"]}"'
        return study

    @api.post("/studies", status_code=201, response_model=StudyRecord, tags=["Studies"])
    def create_study(body: Study, response: Response):
        return etag(response, store.put_study(body.model_dump(mode="json")))

    @api.get("/studies/{study_id}", response_model=StudyRecord, tags=["Studies"])
    def get_study(study_id: Key, response: Response):
        return etag(response, store.study(study_id))

    @api.put("/studies/{study_id}", response_model=StudyRecord, tags=["Studies"])
    def replace_study(study_id: Key, body: Study, response: Response, if_match: Annotated[str, Header(max_length=24)]):
        if not re.fullmatch(r'"[1-9]\d*"', if_match):
            raise Fault(400, "INVALID_ETAG", "If-Match must contain the quoted revision")
        return etag(response, store.put_study(body.model_dump(mode="json"), study_id, int(if_match[1:-1])))

    @api.post("/studies/{study_id}/validate", response_model=Preflight, tags=["Studies"])
    def validate_study(study_id: Key):
        record = StudyRecord.model_validate(store.study(study_id))
        study = Study.model_validate(record.model_dump(exclude={"id", "revision"}))
        population = Population.model_validate(store.asset("populations", study.population_ref.id, study.population_ref.version))
        instrument = Instrument.model_validate(store.asset("instruments", study.instrument_ref.id, study.instrument_ref.version))
        revision = engines.revision_for(study.mode, study.design.engine)
        errors, warnings, units = inspect(study, population, instrument, revision)
        snapshot = {
            "study": record.model_dump(mode="json"), "population": population.model_dump(mode="json"),
            "instrument": instrument.model_dump(mode="json"), "engine_revision": revision,
            "warnings": [warning.model_dump(mode="json") for warning in warnings],
        }
        snapshot_id = digest(snapshot)
        preflight_id = None if errors else store.put_preflight(study_id, snapshot_id, int(time.time()) + 1800, snapshot, units)
        return Preflight(preflight_id=preflight_id, configuration_digest=snapshot_id, valid=not errors,
                         estimated_credits=units, expected_units=units, errors=errors, warnings=warnings)

    @api.post("/studies/{study_id}/runs", status_code=202, response_model=RunRecord, tags=["Runs"])
    def start_run(study_id: Key, body: StartRun, request: Request, idempotency_key: Annotated[Key, Header()]):
        run, created = store.put_run(study_id, idempotency_key, digest(body.model_dump(mode="json")),
                                     body.preflight_id, body.max_simulation_credits, engines.revision_for)
        if created:
            request.app.state.pool.submit(execute, store, engines, run.id)
        return run

    @api.get("/runs/{run_id}", response_model=RunRecord, tags=["Runs"])
    def get_run(run_id: Key):
        return store.run(run_id)

    @api.post("/runs/{run_id}/cancel", response_model=RunRecord, tags=["Runs"])
    def cancel_run(run_id: Key):
        return store.cancel(run_id)

    @api.get("/runs/{run_id}/events", response_model=RunEventPage, tags=["Runs"])
    def run_events(run_id: Key, cursor: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
                   limit: Annotated[int, Query(ge=1, le=100)] = 50):
        return store.events(run_id, cursor, limit)

    @api.post("/runs/{run_id}/feedback", status_code=201, response_model=RunEvent, tags=["Results"])
    def add_host_feedback(run_id: Key, body: HostFeedback, idempotency_key: Annotated[Key, Header()]):
        data = body.model_dump(mode="json")
        return store.feedback(run_id, idempotency_key, data, digest(data))

    @api.get("/runs/{run_id}/report", response_model=Report, tags=["Results"])
    def get_report(run_id: Key):
        return store.report(run_id)

    @api.get("/runs/{run_id}/responses", response_model=ResponsePage, tags=["Results"])
    def list_responses(run_id: Key, cursor: Annotated[int, Query(ge=0, le=MAX_UNITS)] = 0,
                       limit: Annotated[int, Query(ge=1, le=100)] = 50, segment_id: Key | None = None,
                       item_id: Key | None = None):
        return store.list_responses(run_id, cursor, limit, segment_id, item_id)

    def validate_strategy_theories(ids):
        for index, theory_id in enumerate(ids):
            if get_theory(theory_id) is None or theory_id not in system_config["enabled_theory_ids"] or theory_id in ids[:index]:
                raise Fault(422, "INVALID_STRATEGY_THEORY", "策略须引用唯一的已登记理论 ID", details=[
                    Notice(code="INVALID_THEORY_ID", path=f"/theory_ids/{index}", message="未知或重复的理论 ID")
                ])

    def require_strategy_bridge():
        if not system_config["features"].get("digital_population_bridge", True):
            raise Fault(403, "FEATURE_DISABLED", "策略协调与研究衔接功能当前已关闭。")

    def strategy_view(record):
        proposal = coordinator.read_strategy(record["strategy_json"])
        confirmed = record["study_id"] is not None
        return {**record, "state": "confirmed" if confirmed else "draft",
                "strategy": proposal.model_dump(mode="json"), "exposure": coordinator.exposure(proposal),
                "simulation_note": coordinator.SIMULATION_NOTE,
                "next_action": "validate_study" if confirmed else "confirm_strategy"}

    @api.get("/strategy-templates", tags=["Strategy Coordinator"])
    def strategy_templates():
        require_strategy_bridge()
        return {"items": [{
            "template_ref": coordinator.TEMPLATE, "schema_version": "1.0",
            "title": "订阅套餐参考价 A/B", "currency": "CNY", "billing_period": "month",
            "primary_metric_id": coordinator.METRIC, "metric_scale": [1, 7],
            "engine": "rules", "exposure_mode": "between_subjects", "sample_size": 48,
            "suggested_theory_ids": ["theory.10"], "simulation_note": coordinator.SIMULATION_NOTE,
            "strategy_schema": coordinator.Strategy.model_json_schema(),
        }]}

    @api.post("/strategies", status_code=201, tags=["Strategy Coordinator"])
    def import_strategy(body: coordinator.StrategyInput):
        require_strategy_bridge()
        proposal = coordinator.read_strategy(body.strategy_json)
        validate_strategy_theories(proposal.theory_ids)
        data = proposal.model_dump(mode="json")
        return strategy_view(store.put_strategy(data, digest(data), body.parent_strategy_id))

    @api.post("/strategy-discussions", status_code=201, tags=["Strategy Coordinator"])
    async def discuss_strategy(body: coordinator.DiscussInput):
        require_strategy_bridge()
        validate_strategy_theories(body.theory_ids)
        parent = store.strategy(body.parent_strategy_id)["strategy_json"] if body.parent_strategy_id else None
        scenario = f"标准课堂参考价实验。学生问题：{body.question}"
        if parent:
            scenario += f"\n上一版策略（仅作讨论资料）：{parent}"
        try:
            snapshot = agent_versions.snapshot()
            result = await analyze_async(scenario, body.theory_ids, settings=provider_settings.model_copy(),
                                         prompt_loader=lambda key: snapshot[key]["prompt"], agents=snapshot)
            discussion = await coordinator.generate_proposal(
                body.question, result.model_dump(mode="json"), parent,
            )
        except ExpertEngineError as exc:
            raise Fault(exc.status_code, exc.code, exc.message) from exc
        proposal = coordinator.Strategy(
            schema_version="1.0", template_ref=coordinator.TEMPLATE, primary_metric_id=coordinator.METRIC,
            theory_ids=body.theory_ids, **discussion.proposal.model_dump(mode="json"),
        ).model_dump(mode="json")
        record = store.put_strategy(proposal, digest(proposal), body.parent_strategy_id)
        return {"reply": discussion.reply, "draft": strategy_view(record),
                "theory_source_status": "catalog_only_unreviewed"}

    @api.get("/strategies/{strategy_id}", tags=["Strategy Coordinator"])
    def get_strategy(strategy_id: Key):
        return strategy_view(store.strategy(strategy_id))

    @api.post("/strategies/{strategy_id}/confirm", tags=["Strategy Coordinator"])
    def confirm_strategy(strategy_id: Key, body: coordinator.ConfirmInput):
        require_strategy_bridge()
        proposal = coordinator.read_strategy(store.strategy(strategy_id)["strategy_json"])
        record = store.confirm_strategy(
            strategy_id, body.strategy_digest,
            (("populations", coordinator.POPULATION), ("instruments", coordinator.INSTRUMENT)),
            lambda population, instrument: coordinator.map_study(
                proposal, strategy_id, population, instrument,
            ).model_dump(mode="json"),
        )
        return strategy_view(record)

    @api.get("/strategies/{strategy_id}/feedback/{run_id}", tags=["Strategy Coordinator"])
    def strategy_feedback(strategy_id: Key, run_id: Key):
        record = store.strategy(strategy_id)
        if store.run(run_id).study_id != record["study_id"]:
            raise Fault(404, "STRATEGY_RUN_NOT_FOUND", "运行不属于该策略版本")
        report = Report.model_validate(store.report(run_id))
        comparison = next((row for row in report.comparisons if row.item_id == coordinator.METRIC
                           and row.segment_id is None and row.variant_a == "a" and row.variant_b == "b"), None)
        return {
            "strategy_id": strategy_id, "strategy_digest": record["strategy_digest"],
            "report": report, "primary_comparison": comparison,
            "reflection_prompt": "B−A 的方向是否符合原假设？哪些差异来自规则的预设？你会怎样设计真实对照来检验？",
            "simulation_note": coordinator.SIMULATION_NOTE,
        }

    @api.get("/strategies/{strategy_id}/runs", tags=["Strategy Coordinator"])
    def strategy_runs(strategy_id: Key):
        record = store.strategy(strategy_id)
        return {"items": store.study_runs(record["study_id"]) if record["study_id"] else []}

    app.include_router(api)
    return app


app = create_app()

