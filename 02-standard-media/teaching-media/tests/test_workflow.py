import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from teaching_media.api import create_app
from teaching_media.generation import MediaGenerator
from teaching_media.service import TeachingMediaService
from teaching_media.store import Store


@pytest.fixture
def design():
    return {
        "title": "Evidence and comparison",
        "goals": [{"id": "goal", "description": "Explain a decision using group evidence."}],
        "nodes": [
            {"id": "practice", "title": "Practice", "stage": "practice", "design": "Compare options.", "goal_ids": ["goal"]},
            {"id": "formative", "title": "Practice test", "stage": "test", "design": "Use evidence.", "goal_ids": ["goal"],
             "test_mode": "formative", "allow_hints": True},
            {"id": "independent", "title": "Final test", "stage": "test", "design": "Use new data.", "goal_ids": ["goal"],
             "test_mode": "independent"},
        ],
    }


def client_for(path):
    return TestClient(create_app(TeachingMediaService(Store(path))))


def publish(client, design):
    draft = client.post("/v1/drafts", json=design)
    assert draft.status_code == 201, draft.text
    draft = draft.json()
    item = draft["media"][0]
    placement = {"node_id": item["recommended_node_id"], "media_id": item["id"]}
    release = client.post("/v1/releases", json={"draft_id": draft["id"], "placements": [placement]})
    assert release.status_code == 201, release.text
    return draft, release.json()["id"]


def events_url(client, release_id, node_id):
    attempt = client.post("/v1/attempts", json={"release_id": release_id, "node_id": node_id})
    assert attempt.status_code == 201, attempt.text
    return f"/v1/attempts/{attempt.json()['id']}/events"


def test_revision_keeps_released_html_and_accepts_full_input(tmp_path, design):
    design["nodes"][0]["title"] = "t" * 240
    design["nodes"][0]["design"] = "d" * 3000
    design["sources"] = [
        {"id": f"s{index}", "title": "t" * 240, "excerpt": "x" * 3000} for index in range(6)
    ]
    design["nodes"][0]["source_ids"] = [source["id"] for source in design["sources"]]
    with client_for(tmp_path / "data.sqlite3") as client:
        draft, release_id = publish(client, design)
        first, unselected = draft["media"][:2]
        assert len(first["content"]["paragraphs"]) == 9
        base = f"/v1/releases/{release_id}/nodes/practice/media"
        published = client.get(base).json()
        assert len(published) == 1 and published[0]["media_id"] == first["id"]
        url = published[0]["html_url"]
        original = client.get(url).text
        assert client.get(f"{base}/{unselected['id']}.html").status_code == 404
        revision = client.post(
            f"/v1/drafts/{draft['id']}/media/{first['id']}/revisions",
            json={"title": "Teacher edit", "paragraphs": ["<example>"]},
        )
        assert revision.status_code == 201
        new_draft = revision.json()
        new_item = new_draft["media"][0]
        assert new_draft["id"] != draft["id"] and new_item["id"] != first["id"]
        assert new_draft["media"][1] == unselected
        assert new_item["generated_by"] == "teacher" and "&lt;example&gt;" in new_item["html"]
        assert client.get(url).text == original
        assert client.get(f"{base}/{new_item['id']}.html").status_code == 404


def test_release_gate_and_submission_lock_persist_across_restart(tmp_path, design):
    path = tmp_path / "data.sqlite3"
    first = {"kind": "submitted", "event_id": "final", "answer": "a" * 3000, "signal": "missing_evidence"}
    second = {"kind": "submitted", "event_id": "final", "answer": "Compare one variable.", "signal": "mixed_variables"}
    with client_for(path) as client:
        _, release_id = publish(client, design)
        independent = events_url(client, release_id, "independent")
        peer = events_url(client, release_id, "independent")
        formative = events_url(client, release_id, "formative")
        help_event = {"kind": "help_requested", "event_id": "help", "signal": "missing_evidence"}
        assert client.post(formative, json=help_event).json()["media"]["media_type"] == "hint_card"
        assert client.post(independent, json=help_event).json()["status"] == "withheld"
        for url, event in [(independent, first), (peer, second)]:
            initial = client.post(url, json=event).json()
            assert initial["status"] == "pending" and initial["media"] is None
            assert client.post(url, json=event).json() == initial
            assert client.get(f"{url}/final").json() == initial
            assert client.get(f"{url}/final/media.html").status_code == 404
            assert client.post(url, json={**event, "answer": "new answer"}).status_code == 409
            assert client.post(url, json={**event, "event_id": "other"}).status_code == 409
    with client_for(path) as client:
        close_url = f"/v1/releases/{release_id}/nodes/independent/close"
        assert client.get(f"{independent}/final").json()["status"] == "pending"
        assert client.post(close_url).json()["closed"]
        assert client.post(close_url).json()["closed"]
        ready = client.post(independent, json=first).json()
        assert ready["status"] == "ready" and first["answer"] in ready["media"]["html"]
        assert ready == client.get(f"{independent}/final").json()
        peer_media = client.get(f"{peer}/final/media.html")
        assert peer_media.status_code == 200 and second["answer"] in peer_media.text
        assert peer_media.headers["Cache-Control"] == "no-store"
        assert client.post("/v1/attempts", json={"release_id": release_id, "node_id": "independent"}).status_code == 409
        assert client.post(formative, json=first).json()["status"] == "ready"


def test_release_copy_protects_runtime_and_accepts_idempotent_host_backfill(tmp_path, design):
    with client_for(tmp_path / "data.sqlite3") as client:
        _, original = publish(client, design)
        resource = client.get(f"/v1/releases/{original}/nodes/practice/media").json()[0]
        copy = client.post(f"/v1/releases/{original}/copies")
        assert copy.status_code == 201 and copy.headers["Cache-Control"] == "no-store"
        release = copy.json()["id"]
        assert release != original
        public_copy = client.get(f"/v1/releases/{release}").json()
        assert public_copy == {**client.get(f"/v1/releases/{original}").json(), "id": release}
        assert client.get(resource["html_url"].replace(original, release)).text == client.get(resource["html_url"]).text

        key = {"X-Media-Runtime-Key": copy.json()["runtime_key"]}
        backfill = {**key, "X-Media-Backfill": "true"}
        attempt = {"id": "saved-attempt", "release_id": release, "node_id": "independent"}
        run = f"/v1/releases/{release}/nodes/independent"
        assert client.post("/v1/attempts", json=attempt).status_code == 404
        assert client.post(f"{run}/close").status_code == 404
        assert client.post(f"{run}/close", headers=key).json()["closed"]
        assert not client.get(f"/v1/releases/{original}/nodes/independent/test-run").json()["closed"]
        assert client.post("/v1/attempts", json=attempt, headers=key).status_code == 409
        first = client.post("/v1/attempts", json=attempt, headers=backfill)
        assert first.status_code == 200 and first.json()["id"] == attempt["id"]
        assert client.post("/v1/attempts", json=attempt, headers=key).json() == first.json()
        assert client.post("/v1/attempts", json={**attempt, "release_id": original}).status_code == 409

        events = f"/v1/attempts/{attempt['id']}/events"
        event = {"event_id": "saved-answer", "kind": "submitted", "answer": "Locked before close."}
        hint = {"event_id": "late-help", "kind": "help_requested", "signal": "missing_evidence"}
        assert client.post(events, json=hint, headers=backfill).status_code == 409
        assert client.post(events, json=event, headers=key).status_code == 409
        decision = client.post(events, json=event, headers=backfill).json()
        assert decision["status"] == "ready"
        assert client.post(events, json=event, headers=backfill).json() == decision
        assert client.post(events, json={**event, "answer": "changed"}, headers=backfill).status_code == 409
        assert client.post(events, json={**event, "event_id": "new-answer"}, headers=backfill).status_code == 409
        assert client.get(f"{events}/saved-answer").status_code == 404
        assert client.get(f"{events}/saved-answer/media.html").status_code == 404
        assert "Locked before close." in client.get(f"{events}/saved-answer/media.html", headers=key).text


def test_concurrent_submissions_are_serialized(tmp_path, design):
    with client_for(tmp_path / "data.sqlite3") as client:
        _, release_id = publish(client, design)
        url = events_url(client, release_id, "independent")

        def submit(event_id):
            return client.post(url, json={"kind": "submitted", "event_id": event_id, "answer": event_id})

        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(submit, ["first", "second"]))
        assert sorted(response.status_code for response in responses) == [200, 409]


def test_status_endpoints_expose_only_receipts_and_respect_test_boundaries(tmp_path, design):
    design["nodes"][1]["feedback_release"] = "after_test_closed"
    design["nodes"][2]["feedback_release"] = "after_submission"
    submission = {"kind": "submitted", "event_id": "final", "answer": "Original answer"}
    with client_for(tmp_path / "data.sqlite3") as client:
        _, first_release = publish(client, design)
        _, next_release = publish(client, design)
        formative = events_url(client, first_release, "formative")
        independent = events_url(client, first_release, "independent")
        attempt = formative.removesuffix("/events")
        run = f"/v1/releases/{first_release}/nodes/formative"
        assert not client.get(f"{run}/test-run").json()["closed"]
        assert client.get(attempt).json()["submitted_event_id"] is None
        no_signal = {"kind": "help_requested", "event_id": "help"}
        assert client.post(formative, json=no_signal).json()["status"] == "withheld"
        assert client.post(formative, json=submission).json()["status"] == "pending"
        assert client.post(independent, json=submission).json()["status"] == "ready"
        progress = client.get(attempt)
        assert progress.json()["submitted_event_id"] == "final"
        assert "Original answer" not in progress.text
        assert progress.headers["Cache-Control"] == "no-store"

        client.post(f"{run}/close")
        assert client.get(attempt).json()["closed"]
        assert client.get(f"{run}/test-run").json()["closed"]
        assert client.get(f"{formative}/final").json()["status"] == "ready"
        for release_id, node_id in [(first_release, "independent"), (next_release, "formative")]:
            assert not client.get(f"/v1/releases/{release_id}/nodes/{node_id}/test-run").json()["closed"]


def test_legacy_submission_is_locked_and_feedback_waits_for_close(tmp_path, design):
    path = tmp_path / "legacy.sqlite3"
    with client_for(path) as client:
        draft, release_id = publish(client, design)
        url = events_url(client, release_id, "independent")
        attempt_id = url.split("/")[-2]
        event = {"kind": "submitted", "event_id": "old", "answer": "Legacy answer"}
        client.post(url, json=event)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM records WHERE kind='submission'")
        db.execute("ALTER TABLE event_decisions DROP COLUMN fingerprint")
        saved_draft = draft["lesson"]
        for node in saved_draft["nodes"]:
            node.pop("feedback_release", None)
        release = json.loads(db.execute("SELECT payload FROM records WHERE kind='release'").fetchone()[0])
        release["lesson"] = saved_draft
        db.execute("UPDATE records SET payload=? WHERE kind='release'", (json.dumps(release),))
    with client_for(path) as client:
        assert client.get(f"{url}/old").json()["status"] == "pending"
        assert client.post(url, json={**event, "event_id": "new"}).status_code == 409
        client.post(f"/v1/releases/{release_id}/nodes/independent/close")
        assert "Legacy answer" in client.get(f"{url}/old/media.html").text


@contextmanager
def mock_client(path, handler, *, feedback_enabled=False):
    with httpx.Client(transport=httpx.MockTransport(handler)) as model_http:
        generator = MediaGenerator(
            "https://media.example/v1", "unit-test-model", "not-a-real-key",
            feedback_enabled=feedback_enabled, client=model_http,
        )
        with TestClient(create_app(TeachingMediaService(Store(path), generator=generator))) as client:
            yield client


def completion(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})


def model_input(request):
    assert request.url == "https://media.example/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer not-a-real-key"
    payload = json.loads(request.content)
    assert payload["model"] == "unit-test-model"
    assert payload["response_format"] == {"type": "json_object"}
    assert "待处理数据" in payload["messages"][0]["content"]
    return json.loads(payload["messages"][1]["content"])


def test_prep_uses_only_node_material_and_falls_back_per_item(tmp_path, design):
    design["goals"].append({"id": "private", "description": "Unrelated teacher goal"})
    design["sources"] = [
        {"id": "selected", "title": "Survey", "excerpt": "Budget segment evidence"},
        {"id": "unrelated", "title": "Notes", "excerpt": "Other node excerpt"},
    ]
    design["nodes"][0]["source_ids"] = ["selected"]
    seen = []

    def handler(request):
        data = model_input(request)
        seen.append(data)
        return completion({
            "decision_sheet": {"title": "Decision worksheet", "paragraphs": ["<选项与依据>"]},
            "theory_card": {"title": "No content", "paragraphs": []},
        })

    with mock_client(tmp_path / "data.sqlite3", handler) as client:
        response = client.post("/v1/drafts", json={**design, "media_types": ["decision_sheet", "theory_card"]})
        draft = response.json()
        assert response.status_code == 201, response.text
        first, second = draft["media"]
        assert first["generated_by"] == "model" and second["generated_by"] == "template"
        html = client.get(f"/v1/drafts/{draft['id']}/media/{first['id']}.html").text
        assert "&lt;选项与依据&gt;" in html and "<选项与依据>" not in html
        url = events_url(client, publish(client, design)[1], "formative")
        count = len(seen)
        decision = client.post(url, json={"kind": "submitted", "event_id": "final", "answer": "Student text"})
        assert decision.json()["media"]["generated_by"] == "template"
        assert len(seen) == count
    assert set(seen[0]["requested_media"]) == {"decision_sheet", "theory_card"}
    assert seen[0]["goals"] == [design["goals"][0]["description"]]
    assert seen[0]["sources"] == [{"title": "Survey", "excerpt": "Budget segment evidence"}]
    assert seen[0]["node"]["title"] == "Practice"
    assert "test_policy" not in seen[0]


def test_test_prompt_receives_runtime_policy(tmp_path, design):
    by_node = {}

    def handler(request):
        data = model_input(request)
        assert list(data["requested_media"]) == ["test_prompt"]
        by_node[data["node"]["title"]] = data["test_policy"]
        return completion({"test_prompt": {"title": "Task", "paragraphs": ["Submit once."]}})

    with mock_client(tmp_path / "data.sqlite3", handler) as client:
        response = client.post("/v1/drafts", json={**design, "media_types": ["test_prompt"]})
        assert response.status_code == 201, response.text
    assert by_node["Practice test"]["help"] == "提交前可按需请求过程提示。"
    assert by_node["Practice test"]["feedback"] == "答卷提交并锁定后才开放个人复盘。"
    assert by_node["Final test"]["help"] == "作答中不提供个人提示。"
    assert by_node["Final test"]["feedback"] == "结束本场测试后开放个人复盘。"
    assert all("不得修改或重交" in policy["submission"] for policy in by_node.values())


def test_regeneration_branches_one_candidate_and_keeps_release(tmp_path, design):
    source = {"id": "survey", "title": "Survey", "excerpt": "Group choice"}
    design["sources"] = [source]
    design["nodes"][0]["source_ids"] = [source["id"]]
    seen = []
    valid = True

    def handler(request):
        data = model_input(request)
        seen.append(data)
        return completion({"decision_sheet": {"title": "Comparison", "paragraphs": ["<new>"] if valid else []}})

    path = tmp_path / "data.sqlite3"
    with mock_client(path, handler) as client:
        draft, release_id = publish(client, design)
        first, *other = draft["media"]
        url = client.get(f"/v1/releases/{release_id}/nodes/practice/media").json()[0]["html_url"]
        old_html = client.get(url).text
        endpoint = f"/v1/drafts/{draft['id']}/media/{first['id']}/regenerations"
        seen.clear()
        regenerated = client.post(endpoint)
        assert regenerated.status_code == 201, regenerated.text
        [data] = seen
        assert list(data["requested_media"]) == ["decision_sheet"]
        assert data["node"]["title"] == "Practice"
        assert data["sources"] == [{"title": source["title"], "excerpt": source["excerpt"]}]
        branch = regenerated.json()
        new, *untouched = branch["media"]
        assert branch["id"] != draft["id"] and new["id"] != first["id"]
        assert branch["lesson"] == draft["lesson"] and untouched == other
        for key in ("media_type", "recommended_node_id", "goal_ids", "source_ids", "recommendation"):
            assert new[key] == first[key]
        preview = client.get(f"/v1/drafts/{branch['id']}/media/{new['id']}.html")
        assert new["generated_by"] == "model" and "&lt;new&gt;" in preview.text
        valid = False
        assert client.post(endpoint).status_code == 502
        assert client.post(f"/v1/drafts/{draft['id']}/media/unknown/regenerations").status_code == 404
        assert len(seen) == 2
        assert client.get(f"/v1/drafts/{draft['id']}").json() == draft
        assert client.get(url).text == old_html
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT count(*) FROM records WHERE kind='draft'").fetchone() == (2,)


def test_regeneration_without_model_keeps_original(tmp_path, design):
    with client_for(tmp_path / "data.sqlite3") as client:
        draft, _ = publish(client, design)
        url = f"/v1/drafts/{draft['id']}"
        response = client.post(f"{url}/media/{draft['media'][0]['id']}/regenerations")
        assert response.status_code == 503
        assert client.get(url).json() == draft


@pytest.mark.parametrize("failure", ["timeout", "upstream_error", "invalid_json", "wrong_shape"])
def test_model_failure_preserves_drafts_and_submissions(tmp_path, design, failure):
    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("provider timeout", request=request)
        if failure == "upstream_error":
            return httpx.Response(503)
        if failure == "invalid_json":
            return httpx.Response(200, text="not a JSON reply")
        return completion({"observation": "missing fields"})

    with mock_client(tmp_path / "data.sqlite3", handler, feedback_enabled=True) as client:
        draft, release_id = publish(client, design)
        assert all(media["generated_by"] == "template" for media in draft["media"])
        url = events_url(client, release_id, "formative")
        submission = {"event_id": "final", "kind": "submitted", "answer": "Check the sample."}
        decision = client.post(url, json=submission).json()
        assert decision["status"] == "ready"
        assert decision["media"]["generated_by"] == "template"
        assert client.get(f"{url}/final").json() == decision
        assert client.post(url, json=submission).json() == decision


def test_model_submission_locks_before_call_and_honors_release_gate(tmp_path, design):
    started, finish = Event(), Event()
    feedback_calls = []

    def handler(request):
        data = model_input(request)
        if "student_answer" not in data:
            return completion({})
        feedback_calls.append(data)
        started.set()
        assert finish.wait(5), "Model test did not release the mock response"
        return completion({"observation": "目前只比较了总体比例。", "next_step": "补充客户分组证据。", "reflection_question": "分组后结论会改变吗？"})

    with mock_client(tmp_path / "data.sqlite3", handler, feedback_enabled=True) as client:
        _, release_id = publish(client, design)
        url = events_url(client, release_id, "independent")
        test_run = f"/v1/releases/{release_id}/nodes/independent"
        help_event = {"event_id": "help", "kind": "help_requested", "signal": "missing_evidence"}
        assert client.post(url, json=help_event).json()["status"] == "withheld"
        assert feedback_calls == []
        event = {"event_id": "final", "kind": "submitted", "answer": "<我的原文>", "signal": "missing_evidence"}
        with ThreadPoolExecutor(max_workers=1) as workers:
            submitted = workers.submit(client.post, url, json=event)
            try:
                assert started.wait(3)
                assert client.get(url.removesuffix("/events")).json()["submitted_event_id"] == "final"
                assert client.post(url, json={**event, "event_id": "other"}).status_code == 409
                pending = client.post(url, json=event).json()
                assert pending["status"] == "pending" and pending["media"] is None
                assert pending == client.get(f"{url}/final").json()
                assert client.get(f"{url}/final/media.html").status_code == 404
            finally:
                finish.set()
            pending_after_generation = submitted.result(timeout=5).json()
        assert pending_after_generation == pending
        assert client.get(f"{url}/final/media.html").status_code == 404
        assert client.post(f"{test_run}/close").json()["closed"]
        decision = client.get(f"{url}/final").json()
        assert decision["status"] == "ready"
        assert decision["media"]["generated_by"] == "model"
        assert client.post(url, json=event).json() == decision
        html = client.get(f"{url}/final/media.html").text
        assert "&lt;我的原文&gt;" in html and "模型建议的下一步" in html
        assert len(feedback_calls) == 1
        data = feedback_calls[0]
        assert set(data) == {"goals", "student_answer", "host_signal", "task", "output"}
        assert data["student_answer"] == event["answer"] and data["host_signal"] == event["signal"]


def test_expired_generation_exposes_stable_fallback(tmp_path, design, monkeypatch):
    started, finish = Event(), Event()
    clock = [100.0]
    monkeypatch.setattr("teaching_media.service.time", lambda: clock[0])

    def handler(request):
        if "student_answer" not in model_input(request):
            return completion({})
        started.set()
        assert finish.wait(5)
        return completion({"observation": "late", "next_step": "late", "reflection_question": "late"})

    path = tmp_path / "data.sqlite3"
    with mock_client(path, handler, feedback_enabled=True) as client:
        _, release_id = publish(client, design)
        url = events_url(client, release_id, "formative")
        event = {"event_id": "final", "kind": "submitted", "answer": "Original"}
        with ThreadPoolExecutor(max_workers=1) as workers:
            submitted = workers.submit(client.post, url, json=event)
            try:
                assert started.wait(3)
                assert client.get(f"{url}/final").json()["status"] == "pending"
                clock[0] += 60
                # A second app instance can recover from a stalled generation using the persisted template.
                with client_for(path) as restarted:
                    decision = restarted.get(f"{url}/final").json()
                    assert decision["status"] == "ready" and decision["media"]["generated_by"] == "template"
                clock[0] -= 60
            finally:
                finish.set()
            assert submitted.result(timeout=5).json() == decision
        assert client.post(url, json=event).json() == decision
