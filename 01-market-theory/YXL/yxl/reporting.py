from collections import Counter, defaultdict
from itertools import combinations
from statistics import fmean

from .design import NO_CHOICE, plan
from .schema import PURCHASE_ACTIONS, Basis, Coverage, Difference, Metric, Notice, Report, Theme


def option_ids(study, item):
    if item.kind == "variant_choice":
        return [v.id for v in study.variants] + ([NO_CHOICE] if study.design.allow_no_choice else [])
    if item.kind == "purchase_decision":
        return PURCHASE_ACTIONS
    return [o.id for o in item.options]


def selected(value, option):
    return option in value if isinstance(value, list) else value == option


def summarize(run, study, instrument, population, revision, warnings, rows, status):
    expected = Counter()
    for unit in plan(study):
        for segment_id in (None, unit.segment_id):
            expected[segment_id, unit.variant_id] += 1
    grouped = defaultdict(list)
    for row in rows:
        for segment_id in (None, row.segment_id):
            grouped[row.item_id, segment_id, row.variant_id].append(row)
    metrics, themes, comparisons = [], [], []
    for item in instrument.items:
        for (segment_id, variant_id), n_expected in expected.items():
            group = grouped[item.id, segment_id, variant_id]
            counts = Counter(row.status for row in group)
            valid = [row for row in group if row.status == "answered"]
            n_valid = len(valid)
            coverage = Coverage(
                n_expected=n_expected, n_recorded=len(group), n_eligible=len(group) - counts["skipped_by_logic"],
                n_answered=n_valid + counts["invalid"], n_valid=n_valid, n_skipped=counts["skipped_by_logic"],
                n_declined=counts["declined"], n_invalid=counts["invalid"], n_missing=counts["missing"],
            )
            common = dict(item_id=item.id, segment_id=segment_id, variant_id=variant_id,
                          denominator=n_valid, coverage=coverage)
            if item.kind in ("open_text", "purchase_decision"):
                evidence = defaultdict(list)
                for row in valid:
                    for code in row.theme_codes:
                        evidence[code].append(row.id)
                for code, refs in sorted(evidence.items(), key=lambda entry: (-len(entry[1]), entry[0]))[:15]:
                    themes.append(Theme(item_id=item.id, segment_id=segment_id, variant_id=variant_id,
                                        code=code, n_mentions=len(refs), n_valid=n_valid, evidence_refs=refs[:5]))
            if item.kind == "open_text":
                continue
            if options := option_ids(study, item):
                for option in options:
                    n = sum(selected(row.value, option) for row in valid)
                    metrics.append(Metric(**common, aggregation="valid_response_share", option_id=option,
                                          numerator=n, value=n / n_valid if n_valid else None, unit="proportion"))
            else:
                value = fmean(row.value for row in valid) if valid else None
                metrics.append(Metric(**common, aggregation="mean", value=value, unit=item.unit or "score"))
        if study.design.exposure in ("between_subjects", "within_subjects") and item.kind != "open_text":
            comparisons.extend(compare(study, item, grouped))
    limitations = [*warnings, Notice(code="NOT_REAL_WORLD_ESTIMATE", path="/basis",
                                     message="These are simulated responses, not estimates of a real population")]
    if status == "partially_succeeded":
        limitations.append(Notice(code="PARTIAL_DATA", path="/quality",
                                  message="Some expected answers were missing or invalid"))
    usable = any(row.status == "answered" for row in rows)
    return Report(
        run_id=run.id, study_id=run.study_id, snapshot_id=run.snapshot_id, status=status,
        basis=Basis(engine=study.design.engine, engine_revision=revision),
        quality="usable_with_limits" if usable else "insufficient", panel_sources=population.sources,
        limitations=limitations, metrics=metrics, comparisons=comparisons, themes=themes,
    )


def compare(study, item, grouped):
    exposure = study.design.exposure
    for segment in (None, *(a.segment_id for a in study.design.allocations)):
        for a, b in combinations(study.variants, 2):
            initial_a = {r.sample_id: r.value for r in grouped[item.id, segment, a.id] if r.status == "answered"}
            initial_b = {r.sample_id: r.value for r in grouped[item.id, segment, b.id] if r.status == "answered"}
            if exposure == "within_subjects":
                pairs = sorted(initial_a.keys() & initial_b.keys())
                left, right = [initial_a[k] for k in pairs], [initial_b[k] for k in pairs]
                n_pairs = len(pairs)
            else:
                left, right, n_pairs = list(initial_a.values()), list(initial_b.values()), None
            sufficient = min(len(left), len(right)) >= 5
            for option in option_ids(study, item) or [None]:
                value = None
                if sufficient:
                    if option is None:
                        value = fmean(right) - fmean(left)
                    else:
                        value = fmean(selected(v, option) for v in right) - fmean(selected(v, option) for v in left)
                yield Difference(
                    item_id=item.id, segment_id=segment, variant_a=a.id, variant_b=b.id, option_id=option,
                    aggregation="mean_difference" if option is None else "share_difference",
                    method=exposure, n_a=len(initial_a), n_b=len(initial_b), n_pairs=n_pairs,
                    value_b_minus_a=value, unit=(item.unit or "score") if option is None else "proportion",
                    reason=None if sufficient else "INSUFFICIENT_VALID_RESPONSES",
                )
