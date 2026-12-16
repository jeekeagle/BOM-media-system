import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import httpx
from fastapi.testclient import TestClient

from yxl.app import create_app
from yxl.demo import checked
from yxl.population_source import PopulationSource


SOURCE_ID = str(UUID(int=1000))
EXTERNAL_REF = {"namespace": "classroom", "id": "pricing-1"}


def wait_for(client, path):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        row = checked(client.get(path))
        if row["status"] not in {"queued", "running"}:
            return row
        time.sleep(0.01)
    raise AssertionError(f"Timed out waiting for {path}")


def mock_source(*, broken_page=False):
    calls = []

    def upstream(request):
        assert request.headers["Authorization"] == "Bearer source-key"
        calls.append(request)
        protocol = {"protocol": "yxl.population/v1"}
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["platform"] == "classroom" and payload["external_ref"].startswith("popjob_")
            return httpx.Response(201, json={**protocol, "data": {
                "status": "completed", "population_id": SOURCE_ID, "life_story_generation": {"completed": 1},
            }})
        if request.url.path.endswith("/individuals"):
            offset = int(request.url.params["offset"])
            return httpx.Response(200, json={
                **protocol, "population_id": SOURCE_ID, "total": 100 if broken_page else 101, "offset": offset,
                "items": [{"id": str(UUID(int=index + 1)),
                           "profile": {"attributes": {"budget": "high" if index < 50 else "low"}},
                           "life_history": ["2007: Tried a learning subscription"]}
                          for index in range(offset, min(101, offset + 100))],
            })
        return httpx.Response(200, json={**protocol, "data": {
            "id": SOURCE_ID, "status": "completed", "total_size": 101, "name": "Synthetic research panel",
            "quality_report": {"summary": "synthetic"}, "sampling_report": {"associations": []},
        }})

    return PopulationSource("http://source.test", "source-key", httpx.MockTransport(upstream)), calls


def test_generate_import_and_panel_diagnostics(tmp_path):
    source, calls = mock_source()
    with TestClient(create_app(tmp_path / "db", token="", population_source=source)) as client:
        body = {"kind": "generate", "name": "Panel", "demand": "Subscription learners", "total_size": 101,
                "panel_size": 20, "segment_by": "budget", "external_ref": EXTERNAL_REF, "life_story_count": 1}
        key = {"Idempotency-Key": "generate-1"}
        start = client.post("/v1/population-jobs", json=body, headers=key)
        assert start.status_code == 202
        job = wait_for(client, start.headers["Location"])
        assert job["status"] == "succeeded" and job["life_story_generation"] == {"completed": 1}
        assert checked(client.post("/v1/population-jobs", json=body, headers=key)) == job
        assert client.post("/v1/population-jobs", json={**body, "panel_size": 21}, headers=key).status_code == 409
        assert sum(call.method == "POST" for call in calls) == 1
        assert [int(call.url.params["offset"]) for call in calls if "offset" in call.url.params] == [0, 100]
        panel_id = job["population_ref"]["id"]
        panel = checked(client.get(f"/v1/populations/{panel_id}/versions/1"))
        report = panel["original_population"]["panel_sampling"]
        assert report["panel_size"] == 20 and report["source_size"] == 101
        dim = report["dimensions"][0]
        assert dim["total_variation_distance"] == round(abs(dim["panel_counts"]["high"] / 20 - 50 / 101), 6)
        assert report["members_with_life_history"] == 20
        assert {segment["label"] for segment in panel["segments"]} == {"high", "low"}
        import_body = {"kind": "import", "source_population_id": SOURCE_ID, "panel_size": 20, "segment_by": "budget"}
        import_job = client.post("/v1/population-jobs", json=import_body, headers={"Idempotency-Key": "import-1"})
        imported = wait_for(client, import_job.headers["Location"])
        other_id = imported["population_ref"]["id"]
        other = checked(client.get(f"/v1/populations/{other_id}/versions/1"))
        assert other["panel"] == panel["panel"]


def test_import_rejects_incomplete_source_without_publishing(tmp_path):
    source, _ = mock_source(broken_page=True)
    with TestClient(create_app(tmp_path / "db", token="", population_source=source)) as client:
        response = client.post("/v1/population-jobs", headers={"Idempotency-Key": "bad-source"},
                               json={"kind": "import", "source_population_id": SOURCE_ID})
        job = wait_for(client, response.headers["Location"])
        assert job["status"] == "failed" and job["population_ref"] is None
        assert job["error_code"] == "SOURCE_POPULATION_CHANGED"


def test_life_story_progress_leaves_the_published_panel_unchanged(tmp_path):
    upstream_source, _ = mock_source()
    story_id = str(UUID(int=1100))
    story_status = "generating"

    def upstream(request):
        if request.method == "POST":
            assert json.loads(request.content)["defer_life_stories"] is True
            return httpx.Response(201, json={"protocol": "yxl.population/v1", "data": {
                "status": "completed", "population_id": SOURCE_ID,
                "life_story_generation": {"status": "scheduled", "requested": 1,
                                          "completed": 0, "failed": 0, "story_ids": [story_id]},
            }})
        if "generation_stories" in request.url.params:
            assert request.url.params["generation_stories"] == story_id
            return httpx.Response(200, json={"protocol": "yxl.population/v1",
                                            "data": [{"id": story_id, "status": story_status}]})
        return upstream_source.transport.handle_request(request)

    source = PopulationSource("http://source.test", "source-key", httpx.MockTransport(upstream))
    with TestClient(create_app(tmp_path / "db", token="", population_source=source)) as client:
        response = client.post("/v1/population-jobs", headers={"Idempotency-Key": "life-story"},
                               json={"kind": "generate", "name": "Panel", "demand": "Learning subscriptions",
                                     "life_story_count": 1})
        path = response.headers["Location"]
        job = wait_for(client, path)
        assert job["status"] == "succeeded"
        assert job["life_story_generation"]["status"] == "scheduled"
        panel_path = f"/v1/populations/{job['population_ref']['id']}/versions/1"
        initial = checked(client.get(panel_path))
        running = checked(client.get(path + "/life-stories"))["life_story_generation"]
        assert (running["status"], running["pending"]) == ("running", 1)
        story_status = "completed"
        completed = checked(client.get(path + "/life-stories"))["life_story_generation"]
        assert (completed["status"], completed["completed"], completed["pending"]) == ("completed", 1, 0)
        assert checked(client.get(panel_path)) == initial


def test_events_and_evolution_change_the_next_run_without_rewriting_history(tmp_path):
    with TestClient(create_app(tmp_path / "db", token="")) as client:
        population = checked(client.post("/v1/populations", json={
            "title": "Panel", "sources": [{"kind": "assumption", "note": "Classroom synthetic data"}],
            "segments": [{"id": "all", "label": "All", "description": "One cohort"}],
            "panel": [{"id": "person", "segment_id": "all"}],
        }))
        instrument = checked(client.post("/v1/instruments", json={"title": "One score", "items": [
            {"id": "score", "kind": "number", "prompt": "Enter a score",
             "minimum": 0, "maximum": 100, "signal": "confidence"},
        ]}))
        study_body = {"title": "Test study", "objective": "Compare the same member over time", "mode": "survey",
                      "population_ref": population, "instrument_ref": instrument,
                      "design": {"allocations": [{"segment_id": "all", "target_n": 1}]}}

        def run_version(version, requested=1):
            study = checked(client.post("/v1/studies", json={
                **study_body, "population_ref": {**population, "version": version},
                "design": {"allocations": [{"segment_id": "all", "target_n": requested}]},
            }))
            base = f"/v1/studies/{study['id']}"
            preflight = checked(client.post(base + "/validate"))
            if requested > 1:
                assert "PANEL_CAPACITY_EXCEEDED" in {error["code"] for error in preflight["errors"]}
                return
            run = checked(client.post(base + "/runs", headers={"Idempotency-Key": f"run-{version}"}, json={
                "preflight_id": preflight["preflight_id"], "max_simulation_credits": preflight["estimated_credits"],
            }))
            path = f"/v1/runs/{run['id']}"
            assert wait_for(client, path)["status"] == "succeeded"
            return run["id"], checked(client.get(path + "/responses"))["items"][0]["value"]

        run_version(1, requested=2)
        run_id, initial = run_version(1)
        run_path = f"/v1/runs/{run_id}"
        feedback = {"external_ref": EXTERNAL_REF, "kind": "validation_note", "note": "Read report"}
        key = {"Idempotency-Key": "feedback"}
        saved = checked(client.post(run_path + "/feedback", headers=key, json=feedback))
        assert checked(client.post(run_path + "/feedback", headers=key, json=feedback)) == saved
        assert client.post(run_path + "/feedback", headers=key, json={**feedback, "note": "Changed"}).status_code == 409

        version_path = f"/v1/populations/{population['id']}/versions"
        path = version_path + "/1/evolutions"
        experience = {"description": "Completed a trial lesson", "preference_delta": {"confidence": 1}}
        evolution = {"source_run_id": run_id, "external_ref": EXTERNAL_REF,
                     "experiences": [{**experience, "sample_id": "person"}]}
        unknown = {**evolution, "experiences": [{**experience, "sample_id": "other"}]}
        assert client.post(path, headers={"Idempotency-Key": "unknown"}, json=unknown).json()["code"] == "SAMPLE_NOT_OBSERVED"
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda k: client.post(path, headers={"Idempotency-Key": k}, json=evolution), ("one", "two"),
            ))
        assert sorted(response.status_code for response in results) == [201, 409]
        winning_key, winning_response = next((k, response) for k, response in zip(("one", "two"), results)
                                             if response.status_code == 201)
        assert checked(client.post(path, headers={"Idempotency-Key": winning_key}, json=evolution)) == winning_response.json()
        assert not checked(client.get(version_path + "/1"))["individual_states"]
        run_id_2, grown = run_version(2)
        assert grown > initial
        auto = checked(client.post(version_path + "/2/evolutions", headers={"Idempotency-Key": "observed"},
                                   json={"source_run_id": run_id_2, "external_ref": EXTERNAL_REF,
                                         "record_observed_exposure": True}))
        assert auto["population_ref"]["version"] == 3
        state = checked(client.get(version_path + "/3"))["individual_states"]["person"]
        assert len(state["experiences"]) == 2 and state["preference_offsets"] == {"confidence": 1}

        page = checked(client.get(run_path + "/events", params={"limit": 2}))
        assert page["has_more"]
        rest = checked(client.get(run_path + "/events", params={"cursor": page["cursor"]}))
        events = page["items"] + rest["items"]
        assert [event["kind"] for event in events] == ["status", "status", "status", "host_feedback", "population_evolved"]
        assert [event["data"]["status"] for event in events[:3]] == ["queued", "running", "succeeded"]
