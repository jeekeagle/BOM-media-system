import sqlite3
import time

from fastapi.testclient import TestClient
from yxl import app as app_module
from yxl.app import create_app
from yxl.demo import checked, marketing
from yxl.expert_engine import AnalysisResult, TheoryAnalysis


def test_expert_workbench_routes(tmp_path, monkeypatch):
    async def mock_analyze(scenario, theory_ids=None, *, settings, prompt_loader, agents):
        ids = theory_ids or ["theory.21"]
        return AnalysisResult(
            mode="single_theory" if len(ids) == 1 else "multi_theory",
            scenario=scenario,
            analyses=[TheoryAnalysis(theory_id=tid, applicability="适用性待核验", mechanism=["参考点机制"],
                                     evidence_gaps=["缺少真实样本"], boundaries=["不得推断真实转化率"],
                                     competing_explanations=["预算约束"], testable_hypotheses=["操控参考价后比较选择"])
                      for tid in ids],
            synthesis="需要实验验证。",
        )
    async def mock_route(_scenario, *, settings, theory_ids, limit, agents):
        from yxl.expert_engine import TheoryRoutingResult
        return TheoryRoutingResult(theory_ids=["theory.21"], rationale="测试路由", uncertainty=[])
    monkeypatch.setattr(app_module, "analyze_async", mock_analyze)
    monkeypatch.setattr(app_module, "route_theories_async", mock_route)
    with TestClient(create_app(tmp_path / "app.sqlite", token="")) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "知行" in home.text
        catalog = client.get("/v1/theories")
        assert catalog.status_code == 200 and catalog.json()["count"] == 66
        assert client.get("/v1/theories/no-such-theory").status_code == 404
        analysis = client.post("/v1/theory-analyses", json={
            "scenario": "新品价格提高后用户购买意愿下降",
            "selected_theories": ["theory.21"],
        })
        assert analysis.status_code == 200
        body = analysis.json()
        assert body["basis"]["llm_used"] is True
        assert body["selected_theory_ids"] == ["theory.21"]
        assert body["analyses"][0]["testable_hypotheses"]
        platforms = client.get("/v1/platforms").json()["items"]
        assert {x["id"] for x in platforms} == {"theory-experts", "digital-population", "teaching-media"}
        workflow = client.post("/v1/workflows", json={"scenario": "比较两款商品的定价接受度"})
        assert workflow.status_code == 202
        assert workflow.json()["status"] == "draft"


def test_automatic_routing_cap_and_timeout_are_visible(tmp_path, monkeypatch):
    from yxl.expert_engine import ProviderTimeout, TheoryRoutingResult

    async def route(_scenario, *, settings, theory_ids, limit, agents):
        return TheoryRoutingResult(theory_ids=["theory.10", "theory.11", "theory.21"], rationale="fixture")

    calls = []

    async def analyze(scenario, ids, *, settings, prompt_loader, agents):
        calls.append(ids)
        if len(calls) == 2:
            raise ProviderTimeout("analysis timed out")
        return AnalysisResult(mode="multi_theory", scenario=scenario, synthesis="fixture", analyses=[
            TheoryAnalysis(theory_id=tid, applicability="fixture", mechanism=["m"], evidence_gaps=["gap"],
                           boundaries=["bound"], competing_explanations=[], testable_hypotheses=["h"])
            for tid in ids
        ])

    monkeypatch.setattr(app_module, "route_theories_async", route)
    monkeypatch.setattr(app_module, "analyze_async", analyze)
    with TestClient(create_app(tmp_path / "routing.sqlite", token="")) as client:
        payload = {"scenario": "The same price is presented with two reference points.", "limit": 2}
        result = checked(client.post("/v1/theory-analyses", json=payload))
        assert result["routing"]["theory_ids"] == result["selected_theory_ids"] == ["theory.10", "theory.11"]
        timed_out = client.post("/v1/theory-analyses", json={**payload, "limit": 1})
        assert timed_out.status_code == 504 and timed_out.json()["code"] == "PROVIDER_TIMEOUT"
        assert calls == [["theory.10", "theory.11"], ["theory.10"]]


def test_analysis_without_provider_returns_explicit_unavailable(tmp_path, monkeypatch):
    async def not_configured(_scenario, _theory_ids=None, *, settings, prompt_loader, agents):
        from yxl.expert_engine import ProviderNotConfigured
        raise ProviderNotConfigured("服务端模型未配置")
    monkeypatch.setattr(app_module, "analyze_async", not_configured)
    with TestClient(create_app(tmp_path / "app.sqlite", token="")) as client:
        response = client.post("/v1/theory-analyses", json={"scenario": "消费者拒绝新品定价", "theory_ids": ["theory.21"]})
        assert response.status_code == 503
        assert response.json()["code"] == "PROVIDER_NOT_CONFIGURED"


def test_workflow_runs_simulation_only_after_explicit_valid_confirmation(tmp_path):
    db_path = tmp_path / "workflow.sqlite"

    def assert_run_count(expected):
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == expected

    with TestClient(create_app(db_path, token="")) as client:
        population, instrument, config = marketing()
        config.pop("external_ref")
        config["population_ref"] = checked(client.post("/v1/populations", json=population))
        config["instrument_ref"] = checked(client.post("/v1/instruments", json=instrument))
        workflow = checked(client.post("/v1/workflows", json={"scenario": config["scenario"]}))
        draft_response = client.post(f"/v1/workflows/{workflow['id']}/simulation-studies", json=config)
        assert draft_response.status_code == 201, draft_response.text
        draft = draft_response.json()
        assert draft["simulation_started"] is False and draft["next_action"] == "validate"
        study = draft["study"]
        path = f"/v1/studies/{study['id']}"
        headers = {"Idempotency-Key": "confirmed-workflow"}
        assert_run_count(0)

        unknown = client.post(path + "/runs", headers=headers, json={
            "preflight_id": "pf_missing", "max_simulation_credits": 24,
        })
        assert unknown.status_code == 409 and unknown.json()["code"] == "STALE_PREFLIGHT"
        first = checked(client.post(path + "/validate"))
        assert first["valid"] and first["expected_units"] == 72
        assert_run_count(0)

        invalid = {**config, "design": {**config["design"], "allocations": [
            {"segment_id": "not_in_population", "target_n": 12},
        ]}}
        checked(client.put(path, headers={"If-Match": '"1"'}, json=invalid))
        rejected = checked(client.post(path + "/validate"))
        assert not rejected["valid"] and rejected["preflight_id"] is None and rejected["errors"]
        stale = client.post(path + "/runs", headers=headers, json={
            "preflight_id": first["preflight_id"], "max_simulation_credits": first["estimated_credits"],
        })
        assert stale.status_code == 409 and stale.json()["code"] == "STALE_PREFLIGHT"
        assert_run_count(0)

        checked(client.put(path, headers={"If-Match": '"2"'}, json=config))
        preflight = checked(client.post(path + "/validate"))
        assert preflight["valid"]
        assert_run_count(0)
        confirmed = {"preflight_id": preflight["preflight_id"], "max_simulation_credits": preflight["estimated_credits"]}
        started = client.post(path + "/runs", headers=headers, json=confirmed)
        assert started.status_code == 202, started.text
        run = started.json()
        retry = client.post(path + "/runs", headers=headers, json=confirmed)
        assert retry.status_code == 202 and retry.json()["id"] == run["id"]
        assert_run_count(1)

        deadline = time.monotonic() + 10
        while run["status"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.025)
            run = checked(client.get(f"/v1/runs/{run['id']}"))
        assert run["status"] == "succeeded", run
        report = checked(client.get(run["report_url"]))
        assert report["run_id"] == run["id"] and report["study_id"] == study["id"]
        assert report["snapshot_id"] == preflight["configuration_digest"]
        assert report["basis"]["type"] == "simulation" and report["basis"]["engine"] == "rules"
        assert report["panel_sources"][0]["note"] == population["sources"][0]["note"]
        assert {"NOT_REAL_WORLD_ESTIMATE", "PRICE_AND_ATTRIBUTES_CHANGE"} <= {
            item["code"] for item in report["limitations"]
        }


def test_saved_workflow_and_study_links_survive_restart(tmp_path):
    db_path = tmp_path / "durable-workflow.sqlite"
    population, instrument, config = marketing()
    config.pop("external_ref")
    with TestClient(create_app(db_path, token="deployment-test")) as client:
        client.headers["Authorization"] = "Bearer deployment-test"
        workflow = checked(client.post("/v1/workflows", json={"scenario": config["scenario"]}))
        config["population_ref"] = checked(client.post("/v1/populations", json=population))
        config["instrument_ref"] = checked(client.post("/v1/instruments", json=instrument))

    path = f"/v1/workflows/{workflow['id']}"
    headers = {"Authorization": "Bearer deployment-test"}
    with TestClient(create_app(db_path, token="deployment-test")) as client:
        assert client.get(path).status_code == 401
        assert checked(client.get(path, headers=headers)) == workflow
        assert client.post("/v1/workflows/wf_missing/simulation-studies", headers=headers, json=config).status_code == 404
        study = checked(client.post(path + "/simulation-studies", headers=headers, json=config))["study"]

    with TestClient(create_app(db_path, token="deployment-test")) as client:
        assert checked(client.get(path, headers=headers))["simulation_study_ids"] == [study["id"]]
        assert checked(client.get(f"/v1/studies/{study['id']}", headers=headers)) == study


def test_platform_and_prompt_metadata_routes(tmp_path, monkeypatch):
    for key in ("YXL_LLM_URL", "YXL_LLM_MODEL", "YXL_LLM_KEY", "YXL_MEDIA_BASE_URL", "YXL_MEDIA_API_TOKEN", "YXL_MEDIA_ENABLE_NETWORK"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("YXL_ADMIN_TOKEN", "test-admin")
    with TestClient(create_app(tmp_path / "meta.sqlite", token="")) as client:
        assert client.get("/v1/theory-prompts/stats").status_code == 401
        stats = client.get("/v1/theory-prompts/stats", headers={"X-YXL-Admin-Token": "test-admin"})
        assert stats.status_code == 200 and stats.json()["expected"] == stats.json()["present"] == 66
        caps = client.get("/v1/platform-capabilities")
        assert caps.status_code == 200 and caps.json()["theory_count"] == 66
        media = client.get("/v1/media/status")
        assert media.status_code == 200 and media.json()["status"] == "not_configured"
        platforms = {x["id"]: x for x in client.get("/v1/platforms").json()["items"]}
        assert platforms["theory-experts"]["status"] == "not_configured"
        assert platforms["teaching-media"]["status"] == "not_configured"
