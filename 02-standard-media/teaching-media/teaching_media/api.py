from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .generation import MediaGenerator
from .schema import (
    Attempt,
    AttemptProgress,
    Copy,
    Decision,
    Draft,
    Generate,
    Publish,
    PublishedMedia,
    Release,
    ReleaseCopy,
    StartAttempt,
    TestEvent,
    TestRun,
)
from .service import GenerationFailed, GenerationUnavailable, StateConflict, TeachingMediaService

WEB = Path(__file__).with_name("web")


def media_response(html: str) -> HTMLResponse:
    return HTMLResponse(html, headers={
        "Cache-Control": "no-store",
        "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
        "X-Content-Type-Options": "nosniff",
    })


def create_app(service: TeachingMediaService | None = None) -> FastAPI:
    platform = service or TeachingMediaService(generator=MediaGenerator.from_env())
    app = FastAPI(
        title="教学介质供给平台",
        version="0.1.0",
        description="面向虚拟教学实验的备课介质生成、发布与过程化介质 API。",
    )
    app.state.platform = platform
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.exception_handler(LookupError)
    async def not_found(_request: Request, exc: LookupError):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid_value(_request: Request, exc: ValueError):
        status = 409 if isinstance(exc, StateConflict) else 422
        return JSONResponse({"detail": str(exc)}, status_code=status)

    @app.get("/", include_in_schema=False)
    def workspace():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "teaching-media"}

    @app.post("/v1/drafts", status_code=201)
    def generate_draft(request: Generate) -> Draft:
        return platform.generate(request)

    @app.get("/v1/drafts/{draft_id}")
    def get_draft(draft_id: str) -> Draft:
        return platform.get_draft(draft_id)

    @app.post("/v1/drafts/{draft_id}/media/{media_id}/revisions", status_code=201)
    def revise_media(draft_id: str, media_id: str, content: Copy) -> Draft:
        return platform.revise_media(draft_id, media_id, content)

    @app.post(
        "/v1/drafts/{draft_id}/media/{media_id}/regenerations", status_code=201,
        responses={502: {"description": "No valid candidate"}, 503: {"description": "Model not configured"}},
    )
    def regenerate_media(draft_id: str, media_id: str) -> Draft:
        try:
            return platform.regenerate_media(draft_id, media_id)
        except GenerationUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except GenerationFailed as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/v1/drafts/{draft_id}/media/{media_id}.html", response_class=HTMLResponse)
    def preview_draft_media(draft_id: str, media_id: str):
        draft = platform.get_draft(draft_id)
        media = next((item for item in draft.media if item.id == media_id), None)
        if media is None:
            raise HTTPException(status_code=404, detail="Media not found")
        return media_response(media.html)

    @app.post("/v1/releases", status_code=201)
    def publish(request: Publish) -> Release:
        return platform.publish(request)

    @app.post("/v1/releases/{release_id}/copies", status_code=201)
    def copy_release(release_id: str, response: Response) -> ReleaseCopy:
        response.headers["Cache-Control"] = "no-store"
        return platform.copy_release(release_id)

    @app.get("/v1/releases/{release_id}")
    def get_release(release_id: str) -> Release:
        return platform.get_release(release_id)

    @app.get("/v1/releases/{release_id}/nodes/{node_id}/media")
    def list_published_media(release_id: str, node_id: str) -> list[PublishedMedia]:
        return platform.published_media(release_id, node_id)

    @app.get("/v1/releases/{release_id}/nodes/{node_id}/media/{media_id}.html", response_class=HTMLResponse)
    def get_published_media(release_id: str, node_id: str, media_id: str):
        return media_response(platform.published_html(release_id, node_id, media_id))

    @app.post("/v1/releases/{release_id}/nodes/{node_id}/close")
    def close_test(release_id: str, node_id: str, x_media_runtime_key: str = Header("")) -> TestRun:
        platform.check_runtime_access(x_media_runtime_key, release_id=release_id)
        return platform.close_test(release_id, node_id)

    @app.get("/v1/releases/{release_id}/nodes/{node_id}/test-run")
    def get_test_run(release_id: str, node_id: str, response: Response, x_media_runtime_key: str = Header("")) -> TestRun:
        platform.check_runtime_access(x_media_runtime_key, release_id=release_id)
        response.headers["Cache-Control"] = "no-store"
        return platform.get_test_run(release_id, node_id)

    @app.post("/v1/attempts", status_code=201, responses={200: {"model": Attempt}})
    def start_attempt(
        request: StartAttempt, response: Response, x_media_runtime_key: str = Header(""),
        x_media_backfill: bool = Header(False),
    ) -> Attempt:
        trusted_host = platform.check_runtime_access(x_media_runtime_key, release_id=request.release_id)
        attempt = platform.start_attempt(request, allow_backfill=trusted_host and x_media_backfill)
        if request.id is not None:
            response.status_code = 200
        return attempt

    @app.get("/v1/attempts/{attempt_id}")
    def get_attempt(attempt_id: str, response: Response, x_media_runtime_key: str = Header("")) -> AttemptProgress:
        platform.check_runtime_access(x_media_runtime_key, attempt_id=attempt_id)
        response.headers["Cache-Control"] = "no-store"
        return platform.get_attempt_progress(attempt_id)

    @app.post("/v1/attempts/{attempt_id}/events")
    def submit_event(
        attempt_id: str, event: TestEvent, response: Response, x_media_runtime_key: str = Header(""),
        x_media_backfill: bool = Header(False),
    ) -> Decision:
        trusted_host = platform.check_runtime_access(x_media_runtime_key, attempt_id=attempt_id)
        response.headers["Cache-Control"] = "no-store"
        return platform.process_event(attempt_id, event, allow_backfill=trusted_host and x_media_backfill)

    @app.get(
        "/v1/attempts/{attempt_id}/events/{event_id}/media.html",
        response_class=HTMLResponse,
    )
    def get_process_media(attempt_id: str, event_id: str, x_media_runtime_key: str = Header("")):
        platform.check_runtime_access(x_media_runtime_key, attempt_id=attempt_id)
        decision = platform.get_decision(attempt_id, event_id)
        if decision.status != "ready" or decision.media is None:
            raise HTTPException(status_code=404, detail="No released media for this event")
        return media_response(decision.media.html)

    @app.get("/v1/attempts/{attempt_id}/events/{event_id}")
    def get_event(attempt_id: str, event_id: str, response: Response, x_media_runtime_key: str = Header("")) -> Decision:
        platform.check_runtime_access(x_media_runtime_key, attempt_id=attempt_id)
        response.headers["Cache-Control"] = "no-store"
        return platform.get_decision(attempt_id, event_id)

    return app


app = create_app()
