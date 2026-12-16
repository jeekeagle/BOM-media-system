"""Same-origin public demo server; generated drafts use disposable SQLite files."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen
from collections import defaultdict, deque
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent
MEDIA_ROOT = ROOT.parent / "teaching-media"
sys.path.insert(0, str(MEDIA_ROOT))

from teaching_media.generation import MediaGenerator  # noqa: E402
from teaching_media.schema import Generate  # noqa: E402
from teaching_media.service import TeachingMediaService  # noqa: E402
from teaching_media.store import Store  # noqa: E402

PUBLIC_FILES = ("styles.css", "site.js", "grain.svg", "experiment-hero.webp", "lab-plates.webp", "theory-lab.css", "theory-lab.js", "system-config.css", "system-config.js", "media-agent.css", "media-agent-site.css", "media-agent.js", "media-lab.css", "media-lab.js")
PUBLIC_DIRECTORIES = ("vendor",)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1200)
requests_by_ip: dict[str, deque[float]] = defaultdict(deque)
theory_requests_by_ip: dict[str, deque[float]] = defaultdict(deque)


for directory in PUBLIC_DIRECTORIES:
    app.mount(f"/{directory}", StaticFiles(directory=ROOT / directory), name=f"public-{directory}")

@app.middleware("http")
async def prevent_admin_cache(request: Request, call_next):
    if request.url.path.startswith("/api/admin/"):
        client_ip = request.client.host if request.client else ""
        if client_ip not in {"127.0.0.1", "::1"}:
            return JSONResponse(status_code=403, content={"detail": "系统配置仅允许本机访问。"})
    response = await call_next(request)
    if request.url.path.startswith("/api/admin/"):
        response.headers["Cache-Control"] = "no-store"
    return response


class DemoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: Annotated[str, Field(min_length=2, max_length=120)]
    goal: Annotated[str, Field(min_length=8, max_length=240)]
    design: Annotated[str, Field(min_length=20, max_length=1600)]


def enforce_demo_limit(ip: str) -> None:
    now = time.monotonic()
    recent = requests_by_ip[ip]
    while recent and now - recent[0] > 60:
        recent.popleft()
    if len(recent) >= 5:
        raise HTTPException(429, "体验次数较多，请稍等一分钟后再试。")
    recent.append(now)


def enforce_theory_limit(ip: str) -> None:
    now = time.monotonic()
    recent = theory_requests_by_ip[ip]
    while recent and now - recent[0] > 60:
        recent.popleft()
    if len(recent) >= 3:
        raise HTTPException(429, "体验次数较多，请稍等一分钟后再试。")
    recent.append(now)


def expert_request(path: str, method: str = "GET", payload: dict | None = None, *, admin: bool = False):
    """Call the private theory service server-side; never expose its provider key."""
    base = os.environ.get("YXL_PUBLIC_EXPERT_URL", "http://127.0.0.1:8765").rstrip("/")
    headers = {"Accept": "application/json"}
    token = os.environ.get("YXL_API_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if admin:
        admin_token = os.environ.get("YXL_ADMIN_TOKEN", "")
        if not admin_token:
            raise HTTPException(503, "管理员服务尚未配置。")
        headers["X-YXL-Admin-Token"] = admin_token
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = UrlRequest(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=145 if method == "POST" else 12) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise HTTPException(503, "理论体验服务暂不可用。") from exc
        if exc.code == 429:
            raise HTTPException(429, "服务繁忙，请稍后重试。") from exc
        if exc.code in (400, 404, 409, 422):
            raise HTTPException(exc.code, "请求未通过理论服务校验，请检查输入后重试。") from exc
        raise HTTPException(502, "理论分析暂时未能完成，请稍后重试。") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(503, "理论体验服务暂不可用，请稍后重试。") from exc


@app.get("/", include_in_schema=False)
def homepage():
    return FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/media-lab", include_in_schema=False)
def media_lab():
    return FileResponse(ROOT / "media-lab.html", headers={"Cache-Control": "no-cache"})


@app.get("/media-agent", include_in_schema=False)
def media_agent():
    return FileResponse(ROOT / "media-agent.html", headers={"Cache-Control": "no-cache"})


@app.get("/theory-lab", include_in_schema=False)
def theory_lab():
    return FileResponse(ROOT / "theory-lab.html", headers={"Cache-Control": "no-cache"})


@app.get("/system-config", include_in_schema=False)
def system_config_page(request: Request):
    return FileResponse(ROOT / "system-config.html", headers={"Cache-Control": "no-cache"})


def public_asset(filename: str = PUBLIC_FILES[0]):
    return FileResponse(ROOT / filename, headers={"Cache-Control": "public, max-age=300"})


for _public_filename in PUBLIC_FILES:
    app.get(f"/{_public_filename}", include_in_schema=False, name=f"public-{_public_filename}")(
        lambda filename=_public_filename: public_asset(filename)
    )


@app.get("/api/admin/system-config")
def admin_system_config(request: Request):
    return expert_request("/v1/system-config", admin=True)


@app.get("/api/admin/catalog")
def admin_catalog(request: Request):
    theories = expert_request("/v1/admin/theories", admin=True)
    prompts = expert_request("/v1/theory-prompts/stats", admin=True)
    platforms = expert_request("/v1/platforms", admin=True)
    media = expert_request("/v1/media/status", admin=True)
    return {"theories": theories.get("items", []), "prompts": prompts,
            "platforms": platforms.get("items", []), "media": media}


@app.get("/api/admin/agents")
def admin_agents(request: Request):
    return expert_request("/v1/admin/agents", admin=True)


@app.get("/api/admin/agents/{agent_id}/versions")
def admin_agent_versions(agent_id: str, request: Request):
    return expert_request(f"/v1/admin/agents/{agent_id}/versions", admin=True)


@app.put("/api/admin/agents/{agent_id}/draft")
def admin_agent_draft(agent_id: str, payload: dict, request: Request):
    return expert_request(f"/v1/admin/agents/{agent_id}/draft", "PUT", payload, admin=True)


@app.post("/api/admin/agents/{agent_id}/publish")
def admin_agent_publish(agent_id: str, payload: dict, request: Request):
    return expert_request(f"/v1/admin/agents/{agent_id}/publish", "POST", payload, admin=True)


@app.post("/api/admin/agents/{agent_id}/versions/{version}/restore")
def admin_agent_restore(agent_id: str, version: int, request: Request):
    return expert_request(f"/v1/admin/agents/{agent_id}/versions/{version}/restore", "POST", {}, admin=True)


@app.put("/api/admin/system-config")
def update_admin_system_config(payload: dict, request: Request):
    return expert_request("/v1/system-config", "PUT", payload, admin=True)


@app.post("/api/admin/system-config/test")
def test_admin_system_config(request: Request):
    return expert_request("/v1/system-config/test", "POST", {}, admin=True)


@app.get("/api/public-theories")
def public_theories():
    return expert_request("/v1/theories?limit=66")


class PublicTheoryAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Annotated[str, Field(min_length=5, max_length=1800)]
    theory_ids: Annotated[list[str], Field(default_factory=list, max_length=1)]


class PublicTheoryChat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    history: Annotated[list[dict], Field(default_factory=list, max_length=10)]
    message: Annotated[str, Field(min_length=1, max_length=4000)]
    expected_version: int | None = Field(default=None, ge=1)


@app.post("/api/public-theory-analysis")
def public_theory_analysis(payload: PublicTheoryAnalysis, request: Request):
    enforce_theory_limit(request.client.host if request.client else "unknown")
    body = {"scenario": payload.scenario.strip(), "limit": 5}
    if payload.theory_ids:
        body["theory_ids"] = payload.theory_ids
    return expert_request("/v1/theory-analyses", "POST", body)


@app.post("/api/public-theory-chat/{theory_id}")
def public_theory_chat(theory_id: str, payload: PublicTheoryChat, request: Request):
    enforce_theory_limit(request.client.host if request.client else "unknown")
    return expert_request(f"/v1/theory-agents/{theory_id}/chat", "POST",
                          {"history": payload.history, "message": payload.message,
                           "expected_version": payload.expected_version})


@app.post("/api/public-strategy-discussions")
def public_strategy_discussion(payload: dict, request: Request):
    enforce_theory_limit(request.client.host if request.client else "unknown")
    return expert_request("/v1/strategy-discussions", "POST", payload)


@app.post("/api/demo/generate")
def generate_demo(payload: DemoInput, request: Request):
    enforce_demo_limit(request.client.host if request.client else "unknown")
    lesson = Generate.model_validate({
        "title": payload.topic.strip(),
        "goals": [{"id": "learning-goal", "description": payload.goal.strip()}],
        "sources": [{
            "id": "lesson-design",
            "title": "教师提供的教学设计与理论线索",
            "excerpt": payload.design.strip(),
        }],
        "nodes": [
            {
                "id": "prepare", "title": "进入实验情境", "stage": "prepare",
                "design": payload.design.strip(),
                "goal_ids": ["learning-goal"], "source_ids": ["lesson-design"],
            },
            {
                "id": "practice", "title": "实践决策与理论解释", "stage": "practice",
                "design": payload.design.strip(),
                "goal_ids": ["learning-goal"], "source_ids": ["lesson-design"],
            },
            {
                "id": "test", "title": "独立迁移测试", "stage": "test",
                "design": payload.design.strip(),
                "goal_ids": ["learning-goal"], "source_ids": ["lesson-design"],
                "test_mode": "independent", "feedback_release": "after_test_closed",
            },
            {
                "id": "close", "title": "回看与复盘", "stage": "close",
                "design": payload.design.strip(),
                "goal_ids": ["learning-goal"], "source_ids": ["lesson-design"],
            },
        ],
    })

    # Never touch the teacher workbench's configured SQLite database.
    try:
        with tempfile.TemporaryDirectory(prefix="yxl-public-demo-") as scratch:
            service = TeachingMediaService(
                store=Store(Path(scratch) / "ephemeral.sqlite3"),
                generator=MediaGenerator.from_env(),
            )
            draft = service.generate(lesson)
    except Exception as exc:
        # Model access can be transient. Keep the public demonstration usable and
        # label template output truthfully rather than presenting it as AI output.
        try:
            with tempfile.TemporaryDirectory(prefix="yxl-public-demo-fallback-") as scratch:
                service = TeachingMediaService(
                    store=Store(Path(scratch) / "ephemeral.sqlite3"),
                    generator=None,
                )
                draft = service.generate(lesson)
        except Exception as fallback_exc:
            raise HTTPException(503, "生成服务暂时不可用，请稍后重试。") from fallback_exc

    stages = {node.id: node.stage for node in draft.lesson.nodes}
    media = [{
        "media_type": item.media_type,
        "stage": stages[item.recommended_node_id],
        "generated_by": item.generated_by,
        "content": item.content.model_dump(),
        "html": item.html,
        "recommendation": item.recommendation,
    } for item in draft.media]
    sources = {item["generated_by"] for item in media}
    source_summary = (
        "模型生成" if sources == {"model"} else
        "模型生成与模板补全" if "model" in sources else "模板生成"
    )
    return {"media": media, "source_summary": source_summary}





