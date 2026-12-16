from copy import deepcopy
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from yxl.app import create_app
from yxl.demo import checked, create, perform


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "purchase.sqlite3", token="")) as client:
        yield client


def purchase_profile(budget=1500, willingness=1000):
    return {
        "currency": "CNY", "billing_period": "month",
        "budget_min_minor": budget, "budget_max_minor": budget,
        "willingness_min_minor": willingness, "willingness_max_minor": willingness,
    }


def offer(variant_id, amount_minor, **attributes):
    return {
        "id": variant_id, "label": variant_id, "content": "Monthly subscription",
        "price": {"amount_minor": amount_minor, "currency": "CNY", "billing_period": "month"},
        "attributes": attributes,
    }


def purchase_study():
    population = {
        "title": "Subscribers",
        "sources": [{"kind": "assumption", "note": "Authored thresholds for testing"}],
        "segments": [
            {"id": "regular", "label": "Regular", "description": "Regular budget",
             "purchase_profile": purchase_profile()},
            {"id": "limited", "label": "Limited", "description": "Limited budget",
             "purchase_profile": purchase_profile(budget=800)},
        ],
    }
    instrument = {"title": "Offer response", "items": [
        {"id": "decision", "kind": "purchase_decision", "prompt": "Would you buy this subscription?"},
    ]}
    study = {
        "title": "Subscription test", "mode": "decision", "objective": "Evaluate purchase at a specific price",
        "variants": [offer("monthly", 1000, benefit="basic", eligibility="all")],
        "design": {
            "exposure": "between_subjects", "primary_item_id": "decision", "seed": 42,
            "allocations": [{"segment_id": "regular", "target_n": 10}, {"segment_id": "limited", "target_n": 10}],
        },
    }
    return population, instrument, study


def get_responses(client, report):
    return checked(client.get(f"/v1/runs/{report['run_id']}/responses", params={"limit": 100}))["items"]


def test_single_offer_actions_reasons_exact_threshold_and_branching(client):
    def study_with_branch():
        population, instrument, study = purchase_study()
        instrument["items"][0]["id"] = study["design"]["primary_item_id"] = "purchase"
        instrument["items"].append({
            "id": "followup", "kind": "open_text", "prompt": "What would you use it for?",
            "show_if": {"item_id": "purchase", "op": "eq", "value": "buy"},
        })
        return population, instrument, study

    capabilities = checked(client.get("/v1/capabilities"))
    assert capabilities["decision_tasks"] == ["purchase@1"]
    assert "decision" in capabilities["modes"] and "purchase_decision" in capabilities["item_types"]
    manifest = checked(client.get("/v1/platforms"))["items"]
    assert "decision" in next(platform["capabilities"] for platform in manifest if platform["id"] == "digital-population")

    report = perform(client, study_with_branch)
    assert report["basis"]["engine_revision"] == "rules-v1:purchase@1"
    assert not report["comparisons"]
    rows = get_responses(client, report)
    decision_rows = [row for row in rows if row["item_id"] == "purchase"]
    assert len(decision_rows) == 20
    assert {row["status"] for row in decision_rows} == {"answered"}
    assert {(row["segment_id"], row["value"], tuple(row["theme_codes"])) for row in decision_rows} == {
        ("regular", "buy", ("within_budget_and_willingness",)),
        ("limited", "decline", ("over_budget",)),
    }
    assert {(row["segment_id"], row["status"]) for row in rows if row["item_id"] == "followup"} == {
        ("regular", "answered"), ("limited", "skipped_by_logic"),
    }
    metrics = {metric["option_id"]: metric for metric in report["metrics"] if metric["segment_id"] is None}
    assert {action: (m["numerator"], m["denominator"], m["value"]) for action, m in metrics.items()} == {
        "buy": (10, 20, 0.5), "decline": (10, 20, 0.5),
    }
    assert metrics["decline"]["coverage"]["n_declined"] == 0
    for theme in report["themes"]:
        assert theme["n_mentions"] == 10
        assert set(theme["evidence_refs"]) <= {row["id"] for row in decision_rows if theme["code"] in row["theme_codes"]}


def test_purchase_ab_shares_and_variant_eligibility(client):
    def ab_study():
        population, instrument, study = purchase_study()
        study["variants"] = [offer("low", 1000), offer("high", 1001), offer("excluded", 0, eligibility=False)]
        for allocation in study["design"]["allocations"]:
            allocation["target_n"] = 15
        return population, instrument, study

    report = perform(client, ab_study)
    rows = get_responses(client, report)
    assert len(rows) == len({row["sample_id"] for row in rows}) == 30
    assert {(row["variant_id"], row["value"], row["theme_codes"][0]) for row in rows if row["segment_id"] == "regular"} == {
        ("low", "buy", "within_budget_and_willingness"),
        ("high", "decline", "over_willingness"),
        ("excluded", "decline", "ineligible"),
    }
    differences = {
        (d["segment_id"], d["option_id"]): (d["n_a"], d["n_b"], d["value_b_minus_a"])
        for d in report["comparisons"] if (d["variant_a"], d["variant_b"]) == ("low", "high")
    }
    assert differences == {
        (None, "buy"): (10, 10, -0.5), (None, "decline"): (10, 10, 0.5),
        ("regular", "buy"): (5, 5, -1), ("regular", "decline"): (5, 5, 1),
        ("limited", "buy"): (5, 5, 0), ("limited", "decline"): (5, 5, 0),
    }


def test_purchase_draws_ignore_offer_assignment_and_instrument(client):
    def build(variant_ids, item_id):
        def fixture():
            population, instrument, study = purchase_study()
            profile = population["segments"][0]["purchase_profile"]
            profile.update(budget_min_minor=500, willingness_min_minor=500, willingness_max_minor=1500)
            study["design"]["allocations"] = [{"segment_id": "regular", "target_n": 40}]
            study["design"]["primary_item_id"] = item_id
            study["variants"] = [offer(variant_id, 1000) for variant_id in variant_ids]
            instrument["items"][0]["id"] = item_id
            return population, instrument, study
        return fixture

    one = get_responses(client, perform(client, build(["one"], "purchase")))
    two = get_responses(client, perform(client, build(["other", "another"], "changed")))
    assert {row["variant_id"] for row in two} == {"other", "another"}
    assert {row["theme_codes"][0] for row in one} == {
        "within_budget_and_willingness", "over_budget", "over_willingness",
    }
    assert {row["sample_id"]: (row["value"], row["theme_codes"]) for row in one} == {
        row["sample_id"]: (row["value"], row["theme_codes"]) for row in two
    }


@pytest.mark.parametrize(("change", "expected"), [
    ("profile", "PURCHASE_PROFILE_REQUIRED"),
    ("currency", "PRICE_UNITS_MISMATCH"),
    ("period", "PRICE_UNITS_MISMATCH"),
    ("unpriced", "PRICE_REQUIRED"),
    ("exposure", "INVALID_EXPOSURE"),
    ("engine", "INVALID_DECISION_ENGINE"),
    ("primary", "PURCHASE_DECISION_PRIMARY_REQUIRED"),
    ("optional", "PURCHASE_DECISION_PRIMARY_REQUIRED"),
    ("eligibility", "INVALID_ELIGIBILITY"),
    ("duplicate", "INVALID_VARIANTS"),
])
def test_purchase_preflight_rejects_invalid_configuration(client, change, expected):
    def fixture():
        population, instrument, study = purchase_study()
        variant = study["variants"][0]
        match change:
            case "profile":
                population["segments"][1].pop("purchase_profile")
            case "currency":
                variant["price"]["currency"] = "USD"
            case "period":
                variant["price"]["billing_period"] = "year"
            case "unpriced":
                variant.pop("price")
            case "exposure":
                study["design"]["exposure"] = "within_subjects"
            case "primary":
                study["design"].pop("primary_item_id")
            case "optional":
                instrument["items"][0]["required"] = False
            case "eligibility":
                variant["attributes"]["eligibility"] = "false"
            case "duplicate":
                study["variants"].append(deepcopy(variant))
        return population, instrument, study

    created = create(client, fixture, engine="llm" if change == "engine" else "rules")
    preflight = checked(client.post(f"/v1/studies/{created['id']}/validate"))
    assert not preflight["valid"] and preflight["preflight_id"] is None
    assert expected in {error["code"] for error in preflight["errors"]}


def test_purchase_instrument_rejects_authored_options_and_unknown_branch_actions(client):
    _, instrument, _ = purchase_study()
    decision = instrument["items"][0]
    decision["options"] = [{"id": "buy", "label": "Buy"}, {"id": "decline", "label": "Decline"}]
    assert client.post("/v1/instruments", json=instrument).status_code == 422
    del decision["options"]
    instrument["items"].append({
        "id": "reason", "kind": "open_text", "prompt": "Why?",
        "show_if": {"item_id": "decision", "op": "eq", "value": "maybe"},
    })
    assert client.post("/v1/instruments", json=instrument).status_code == 422


def test_purchase_evolution_preserves_sample_ids_and_original_run(client):
    population, instrument, study = purchase_study()
    study["design"]["allocations"] = [{"segment_id": "regular", "target_n": 2}]
    population["panel"] = [{"id": sample_id, "segment_id": "regular"} for sample_id in ("changed", "control")]
    population["segments"][0]["preferences"] = {"purchase_willingness": 3}
    population_ref = checked(client.post("/v1/populations", json=population))
    instrument_ref = checked(client.post("/v1/instruments", json=instrument))

    def run(population_ref, amount_minor=1100):
        record = checked(client.post("/v1/studies", json={
            **study, "population_ref": population_ref, "instrument_ref": instrument_ref,
            "variants": [offer("monthly", amount_minor, benefit="basic", eligibility="all")],
        }))
        path = f"/v1/studies/{record['id']}"
        preflight = checked(client.post(path + "/validate"))
        assert preflight["valid"]
        run = checked(client.post(path + "/runs", headers={"Idempotency-Key": uuid4().hex}, json={
            "preflight_id": preflight["preflight_id"], "max_simulation_credits": preflight["estimated_credits"],
        }))
        deadline = monotonic() + 5
        while run["status"] in {"queued", "running"} and monotonic() < deadline:
            sleep(0.01)
            run = checked(client.get(f"/v1/runs/{run['id']}"))
        assert run["status"] == "succeeded", run
        return run["id"]

    def results(run_id):
        report = checked(client.get(f"/v1/runs/{run_id}/report"))
        return report, {row["sample_id"]: row["value"] for row in get_responses(client, report)}

    initial_id = run(population_ref)
    initial = results(initial_id)
    assert initial[1] == {"changed": "decline", "control": "decline"}
    versions = f"/v1/populations/{population_ref['id']}/versions"
    evolution = checked(client.post(versions + "/1/evolutions", headers={"Idempotency-Key": "trial"},
                                    json={
        "source_run_id": initial_id, "external_ref": {"namespace": "classroom", "id": "trial"},
        "experiences": [{"sample_id": "changed", "description": "Completed a synthetic trial",
                         "preference_delta": {"purchase_willingness": 1}}],
    }))
    assert evolution["changed_sample_ids"] == ["changed"]
    assert evolution["population_ref"] == {**population_ref, "version": 2}
    assert checked(client.get(versions + "/1"))["individual_states"] == {}
    new_version = checked(client.get(versions + "/2"))
    assert new_version["segments"][0]["purchase_profile"] == purchase_profile()
    assert new_version["individual_states"]["changed"]["preference_offsets"] == {"purchase_willingness": 1}

    followup_id = run(evolution["population_ref"])
    assert results(followup_id)[1] == {"changed": "buy", "control": "decline"}

    neutral = checked(client.post(versions + "/2/evolutions", headers={"Idempotency-Key": "record-action"},
                                 json={
        "source_run_id": followup_id, "external_ref": {"namespace": "classroom", "id": "trial"},
        "experiences": [{"sample_id": "control", "description": "Declined the round 2 offer"}],
    }))
    version_three = checked(client.get(versions + "/3"))
    assert version_three["individual_states"]["control"]["preference_offsets"] == {}
    assert results(run(neutral["population_ref"]))[1] == {"changed": "buy", "control": "decline"}
    assert results(run(neutral["population_ref"], amount_minor=1000))[1] == {"changed": "buy", "control": "buy"}
    assert results(initial_id) == initial
