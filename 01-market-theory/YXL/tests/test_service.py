import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from yxl.app import create_app
from yxl.demo import checked, create, marketing, perform, survey
from yxl.engine import Engines
from yxl.store import Store


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "test.sqlite3", token="")) as client:
        yield client


def run_path(study):
    return "/v1/studies/" + study["id"]


def test_marketing_and_survey_share_contract(client):
    marketing_report = perform(client, marketing)
    assert marketing_report["basis"]["type"] == "simulation"
    assert marketing_report["status"] == "succeeded"
    assert "PRICE_AND_ATTRIBUTES_CHANGE" in {w["code"] for w in marketing_report["limitations"]}
    choices = [m for m in marketing_report["metrics"] if m["item_id"] == "choice" and m["segment_id"] is None]
    assert {m["option_id"] for m in choices} == {"basic", "supported", "no_choice"}
    assert {m["denominator"] for m in choices} == {24}
    assert sum(m["numerator"] for m in choices) == 24
    detail_url = f"/v1/runs/{marketing_report['run_id']}/responses"
    first_page = checked(client.get(detail_url, params={"limit": 2, "item_id": "reason"}))
    next_page = checked(client.get(detail_url, params={"limit": 2, "item_id": "reason", "cursor": first_page["next_cursor"]}))
    assert not ({r["id"] for r in first_page["items"]} & {r["id"] for r in next_page["items"]})
    assert all(r["item_id"] == "reason" for r in first_page["items"] + next_page["items"])
    ids = {r["id"] for r in checked(client.get(detail_url, params={"limit": 100}))["items"]}
    assert marketing_report["themes"] and all(set(t["evidence_refs"]) <= ids for t in marketing_report["themes"])

    survey_report = perform(client, survey)
    scale = next(m for m in survey_report["metrics"] if m["item_id"] == "online_ease" and m["segment_id"] is None)
    assert 0 < scale["denominator"] < 24
    assert scale["coverage"]["n_skipped"] + scale["denominator"] == 24
    assert scale["coverage"]["n_eligible"] == scale["denominator"]


def test_idempotency_budget_and_stale_configuration(client):
    study = create(client, survey)
    path = run_path(study)
    pf = checked(client.post(path + "/validate"))
    body = {"preflight_id": pf["preflight_id"], "max_simulation_credits": pf["estimated_credits"]}
    heard = {"Idempotency-Key": "demo"}
    bad_budget = client.post(path + "/runs", headers=heard, json={**body, "max_simulation_credits": 1})
    assert bad_budget.status_code == 422 and bad_budget.json()["code"] == "BUDGET_TOO_LOW"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.post(path + "/runs", headers=heard, json=body), range(2)))
    assert all(res.status_code == 202 for res in results)
    assert results[0].json()["id"] == results[1].json()["id"]
    conflict = client.post(path + "/runs", headers=heard, json={**body, "max_simulation_credits": 200})
    assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"
    patch = {k: v for k, v in study.items() if k not in ("id", "revision")}
    updated = client.put(path, headers={"If-Match": '"1"'}, json={**patch, "title": "Updated"})
    assert updated.status_code == 200 and updated.headers["etag"] == '"2"'
    assert client.put(path, headers={"If-Match": '"1"'}, json=patch).status_code == 412
    stale = client.post(path + "/runs", headers={"Idempotency-Key": "new"}, json=body)
    assert stale.status_code == 409 and stale.json()["code"] == "STALE_PREFLIGHT"


def test_asset_revisions_remain_addressable(client):
    population, _, _ = survey()
    first = checked(client.post("/v1/populations", json=population))
    base = f"/v1/populations/{first['id']}/versions"
    second = checked(client.post(base, json={**population, "title": "New title"}))
    assert second["version"] == 2
    assert checked(client.get(base + "/1"))["title"] == population["title"]
    assert checked(client.get(base + "/2"))["title"] == "New title"


def test_instrument_rejects_forward_references(client):
    payload = {"title": "Forward reference", "items": [
        {"id": "first", "kind": "open_text", "prompt": "Why?", "show_if": {"item_id": "later", "op": "eq", "value": 1}},
        {"id": "later", "kind": "number", "prompt": "How many?", "minimum": 0, "maximum": 10},
    ]}
    response = client.post("/v1/instruments", json=payload)
    assert response.status_code == 422 and response.json()["code"] == "INVALID_REQUEST"


def ab_fixture(exposure="within_subjects", target_n=6):
    def fixture():
        population, _, study = marketing()
        instrument = {"title": "Variant rating", "items": [
            {"id": "score", "kind": "scale", "prompt": "How likely are you to learn more?",
             "minimum": 1, "maximum": 5, "signal": "support"},
        ]}
        study["design"] = {"exposure": exposure, "primary_item_id": "score",
                           "allocations": [{"segment_id": "first_purchase", "target_n": target_n}]}
        return population, instrument, study
    return fixture


def test_paired_and_between_subjects_comparisons(client):
    paired = perform(client, ab_fixture())
    result = next(d for d in paired["comparisons"] if d["segment_id"] is None)
    assert result["n_pairs"] == 6 and result["value_b_minus_a"] is not None
    rows = checked(client.get(f"/v1/runs/{paired['run_id']}/responses"))["items"]
    assert len({r["sample_id"] for r in rows}) == 6
    assert {(r["variant_id"], r["order"]) for r in rows} == {("basic", 1), ("basic", 2), ("supported", 1), ("supported", 2)}
    between = perform(client, ab_fixture("between_subjects", target_n=9))
    result = next(d for d in between["comparisons"] if d["segment_id"] is None)
    assert sorted((result["n_a"], result["n_b"])) == [4, 5]
    assert result["n_pairs"] is None and result["reason"] == "INSUFFICIENT_VALID_RESPONSES"
    rows = checked(client.get(f"/v1/runs/{between['run_id']}/responses"))["items"]
    assert len({r["sample_id"] for r in rows}) == 9


def test_llm_filters_invalid_output_and_only_sees_assigned_variant(tmp_path):
    seen = []

    def provider(request):
        payload = json.loads(request.content)
        data = json.loads(payload["messages"][-1]["content"])
        assert len(data["shown_variants"]) == 1
        seen.append(data["shown_variants"][0]["id"])
        answer = 100 if len(seen) == 1 else 4
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"status": "answered", "value": answer})}}]})

    engine = Engines("https://provider.example/v1/chat/completions", "demo-model", transport=httpx.MockTransport(provider))
    with TestClient(create_app(tmp_path / "llm.db", token="", engines=engine)) as client:
        result = perform(client, ab_fixture("between_subjects", target_n=12), engine="llm")
    assert set(seen) == {"basic", "supported"} and len(seen) == 12
    assert result["status"] == "partially_succeeded" and result["basis"]["engine"] == "llm"
    assert sum(m["coverage"]["n_invalid"] for m in result["metrics"] if m["segment_id"] is None) == 1


def test_interview_uses_prior_answers_and_returns_traceable_themes(tmp_path):
    def fixture():
        population, _, study = survey()
        instrument = {"title": "Scripted guide", "items": [
            {"id": "first", "kind": "open_text", "prompt": "What happened?"},
            {"id": "followup", "kind": "open_text", "prompt": "What would have helped?"},
        ]}
        return population, instrument, {**study, "mode": "interview", "design": {
            "allocations": [{"segment_id": "online_users", "target_n": 1}],
        }}

    def provider(request):
        data = json.loads(json.loads(request.content)["messages"][-1]["content"])
        history = data["prior_questions_and_answers_in_this_exposure"]
        if data["question"]["id"] == "followup":
            assert history[0]["value"] == "I could not find the form."
        content = json.dumps({"status": "answered", "value": "I could not find the form.", "theme_codes": ["navigation"]})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    engines = Engines("https://provider.example/chat", "test", transport=httpx.MockTransport(provider))
    with TestClient(create_app(tmp_path / "interview.db", token="", engines=engines)) as client:
        result = perform(client, fixture, engine="llm")
    assert any(t["code"] == "navigation" and t["n_mentions"] == 1 for t in result["themes"])


def test_cancel_and_persistence(tmp_path):
    started, unblocked = Event(), Event()

    class Paused(Engines):
        def answer(self, *args):
            started.set()
            assert unblocked.wait(10)
            return super().answer(*args)

    db = tmp_path / "persistent.db"
    with TestClient(create_app(db, token="", engines=Paused())) as client:
        path = run_path(create(client, survey))
        pf = checked(client.post(path + "/validate"))
        run = checked(client.post(path + "/runs", headers={"Idempotency-Key": "cancel"}, json={
            "preflight_id": pf["preflight_id"], "max_simulation_credits": pf["estimated_credits"],
        }))
        assert started.wait(3)
        url = f"/v1/runs/{run['id']}"
        try:
            cancelled = checked(client.post(url + "/cancel"))
            assert cancelled["status"] == "cancelling"
        finally:
            unblocked.set()
    with TestClient(create_app(db, token="")) as client:
        assert checked(client.get(url))["status"] == "cancelled"
        assert client.get(url + "/report").status_code == 409


def test_openapi_and_bearer(tmp_path):
    with TestClient(create_app(tmp_path / "auth.db", token="test-secret")) as client:
        assert client.get("/v1/capabilities").status_code == 401
        schema = checked(client.get("/openapi.json"))
        assert schema["openapi"].startswith("3.1")
        assert "HTTPBearer" in schema["components"]["securitySchemes"]
        assert checked(client.get("/v1/capabilities", headers={"Authorization": "Bearer test-secret"}))["authentication"] == "bearer"
