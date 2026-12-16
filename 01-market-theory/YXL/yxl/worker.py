import logging

from .design import displayed, plan
from .engine import Answer, ProviderError
from .reporting import summarize
from .schema import Instrument, Notice, Population, Response, Study

logger = logging.getLogger(__name__)


def execute(store, engines, run_id):
    try:
        _execute(store, engines, run_id)
    except Exception:
        logger.exception("Unhandled simulation error for run %s", run_id)
        store.finish(run_id, "failed", error_code="EXECUTION_ERROR")


def _execute(store, engines, run_id):
    snapshot = store.claim(run_id)
    if snapshot is None:
        return
    study = Study.model_validate({k: v for k, v in snapshot["study"].items() if k not in ("id", "revision")})
    instrument = Instrument.model_validate(snapshot["instrument"])
    population = Population.model_validate(snapshot["population"])
    revision = snapshot["engine_revision"]
    if engines.revision_for(study.mode, study.design.engine) != revision:
        store.finish(run_id, "failed", error_code="ENGINE_CHANGED")
        return
    segments = {s.id: s for s in population.segments}
    panel = {member.id: member for member in population.panel}
    warnings = [Notice.model_validate(w) for w in snapshot["warnings"]]
    rows, provider_failures = [], 0
    for unit in plan(study, population):
        segment = segments[unit.segment_id]
        traits, preferences = dict(segment.traits), dict(segment.preferences)
        if member := panel.get(unit.sample_id):
            traits["individual_attributes"] = member.attributes
            if member.life_history:
                traits["individual_life_history"] = member.life_history
        state = population.individual_states.get(unit.sample_id)
        if state:
            traits["individual_experiences"] = state.experiences
            for name, offset in state.preference_offsets.items():
                preferences[name] = max(-3, min(3, preferences.get(name, 0) + offset))
        participant = segment.model_copy(update={"traits": traits, "preferences": preferences})
        history, answers, batch = [], {}, []
        credits = 0
        for item in instrument.items:
            if study.design.engine == "llm" and store.run(run_id).status == "cancelling":
                break
            if not displayed(item.show_if, answers):
                answer = Answer("skipped_by_logic")
            elif provider_failures >= 3:
                answer = Answer("missing")
            else:
                credits += 1
                try:
                    if item.kind == "purchase_decision" and state:
                        offset = state.preference_offsets.get("purchase_willingness", 0)
                        answer = engines.answer(study, participant, unit, item, history,
                                                purchase_willingness_offset=offset)
                    else:
                        answer = engines.answer(study, participant, unit, item, history)
                    provider_failures = 0
                except ProviderError:
                    provider_failures += 1
                    answer = Answer("missing")
            if answer.status == "answered":
                answers[item.id] = answer.value
                history.append({"item_id": item.id, "kind": item.kind, "prompt": item.prompt, "value": answer.value})
            batch.append(Response(
                id=f"rsp_{len(rows) + len(batch) + 1}", sample_id=unit.sample_id, segment_id=unit.segment_id,
                variant_id=unit.variant_id, order=unit.order, item_id=item.id, value=answer.value,
                status=answer.status, theme_codes=list(answer.themes),
            ))
        if store.write_responses(run_id, batch, credits):
            store.finish(run_id, "cancelled")
            return
        rows.extend(batch)
    if not any(row.status == "answered" for row in rows):
        store.finish(run_id, "failed", error_code="NO_VALID_RESPONSES")
        return
    status = "partially_succeeded" if any(row.status in ("invalid", "missing") for row in rows) else "succeeded"
    report = summarize(store.run(run_id), study, instrument, population, revision, warnings, rows, status)
    store.finish(run_id, status, report=report)
