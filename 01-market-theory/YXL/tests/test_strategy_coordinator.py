import json
import time

from fastapi.testclient import TestClient

from yxl import app, strategy
from yxl.store import Store


SAMPLE = {
    "schema_version": "1.0", "template_ref": "pricing.reference_price@1",
    "theory_ids": ["theory.10"], "hypothesis": "展示参考价会提升购买意向。",
    "primary_metric_id": "purchase_intent", "price_minor": 6900, "reference_price_minor": 9900,
}


def import_draft(client, data=SAMPLE, **extras):
    return client.post("/v1/strategies", json={"strategy_json": json.dumps(data), **extras})


def test_strategy_to_simulation_and_revisit(tmp_path):
    target = app.create_app(tmp_path / "strategy.sqlite3", token="test")
    headers = {"Authorization": "Bearer test"}
    with TestClient(target, headers=headers) as client:
        template = client.get("/v1/strategy-templates").json()["items"][0]
        assert template["strategy_schema"]["additionalProperties"] is False
        assert client.get("/workspace/strategy.html").status_code == 200
        draft = import_draft(client).json()
        assert draft["state"] == "draft" and draft["study_id"] is None
        base = f"/v1/strategies/{draft['id']}"
        assert json.loads(draft["strategy_json"]) == SAMPLE
        assert client.post(base + "/confirm", json={"strategy_digest": "0" * 64}).status_code == 409
        confirmation = {"strategy_digest": draft["strategy_digest"]}
        confirmed = client.post(base + "/confirm", json=confirmation).json()
        assert client.post(base + "/confirm", json=confirmation).json() == confirmed
        study_path = f"/v1/studies/{confirmed['study_id']}"
        study = client.get(study_path).json()
        assert study["external_ref"] == {"namespace": "strategy", "id": draft["id"]}
        assert {row["price"]["amount_minor"] for row in study["variants"]} == {6900}
        assert [row["content"] for row in confirmed["exposure"]] == [row["content"] for row in study["variants"]]
        assert "99.00" not in study["variants"][0]["content"]
        assert "99.00" in study["variants"][1]["content"]
        assert study["variants"][1]["signals"]["purchase_intent"] > 0
        assert client.put(study_path, json={k: v for k, v in study.items() if k not in ("id", "revision")},
                          headers={"If-Match": '"1"'}).json()["code"] == "STRATEGY_STUDY_LOCKED"
        preflight = client.post(study_path + "/validate").json()
        assert preflight["valid"] and preflight["expected_units"] == 48
        with Store(tmp_path / "strategy.sqlite3").connect() as database:
            assert database.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        run_body = {"preflight_id": preflight["preflight_id"], "max_simulation_credits": 48}
        run_headers = {"Idempotency-Key": "strategy-test"}
        run = client.post(study_path + "/runs", json=run_body, headers=run_headers).json()
        assert client.post(study_path + "/runs", json=run_body, headers=run_headers).json()["id"] == run["id"]
        for _ in range(70):
            feedback = client.get(f"{base}/feedback/{run['id']}")
            if feedback.status_code == 200:
                break
            time.sleep(0.025)
        assert feedback.status_code == 200, feedback.text
        data = feedback.json()
        assert data["report"]["basis"]["type"] == "simulation"
        assert data["report"]["snapshot_id"] == run["snapshot_id"]
        assert data["primary_comparison"]["n_a"] == data["primary_comparison"]["n_b"] == 24
        child = import_draft(client, {**SAMPLE, "reference_price_minor": 10900}, parent_strategy_id=draft["id"]).json()
        assert child["parent_strategy_id"] == draft["id"]
        assert client.get(f"/v1/strategies/{child['id']}/feedback/{run['id']}").status_code == 404
    with TestClient(app.create_app(tmp_path / "strategy.sqlite3", token="test"), headers=headers) as client:
        assert client.get(base).json() == confirmed
        assert client.get(f"{base}/feedback/{run['id']}").status_code == 200


def test_reject_ambiguous_and_unsupported_strategy(tmp_path):
    with TestClient(app.create_app(tmp_path / "invalid.sqlite3")) as client:
        for data, expected in [
            ({**SAMPLE, "price_minor": "6900"}, "/price_minor"),
            ({**SAMPLE, "reference_price_minor": 6800}, "/"),
            ({**SAMPLE, "simulation_engine": "llm"}, "/simulation_engine"),
            ({**SAMPLE, "theory_ids": ["theory.999"]}, "/theory_ids/0"),
        ]:
            response = import_draft(client, data)
            assert response.status_code == 422
            assert response.json()["details"][0]["path"] == expected
        response = client.post("/v1/strategies", json={
            "strategy_json": '{"price_minor":6900,"price_minor":4900}',
        })
        assert response.status_code == 400


def test_discussion_produces_draft_without_run(tmp_path, monkeypatch):
    from yxl.expert_engine import AnalysisResult, TheoryAnalysis

    async def analysis(scenario, ids, *, settings, prompt_loader, agents):
        assert ids == ["theory.10", "theory.11"]
        return AnalysisResult(mode="multi_theory", scenario=scenario, synthesis="综合分析", analyses=[
            TheoryAnalysis(theory_id=key, applicability="适用", mechanism=["机制"], evidence_gaps=[],
                           boundaries=["条件"], competing_explanations=[], testable_hypotheses=["假设"]) for key in ids
        ])

    async def proposal(question, analysis, parent):
        assert analysis["mode"] == "multi_theory"
        assert json.loads(parent) == SAMPLE
        return strategy.Discussion(reply="建议控制实付价。", proposal=strategy.StrategyProposal(
            price_minor=6900, reference_price_minor=10900, hypothesis="参考价影响购买意向。"))

    monkeypatch.setattr(app, "analyze_async", analysis)
    monkeypatch.setattr(strategy, "generate_proposal", proposal)
    with TestClient(app.create_app(tmp_path / "discussion.sqlite3")) as client:
        parent = import_draft(client).json()["id"]
        result = client.post("/v1/strategy-discussions", json={
            "question": "如果改用109元作为参考价？", "parent_strategy_id": parent,
            "theory_ids": ["theory.10", "theory.11"],
        })
        assert result.status_code == 201, result.text
        data = result.json()
        assert data["reply"] and data["draft"]["state"] == "draft"
        assert data["draft"]["study_id"] is None and data["draft"]["parent_strategy_id"] == parent
        assert data["draft"]["strategy"]["reference_price_minor"] == 10900
