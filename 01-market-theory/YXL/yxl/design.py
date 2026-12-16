import hashlib
import json
from dataclasses import dataclass
from random import Random

from .schema import Instrument, Notice, Population, Study, Variant

NO_CHOICE = "no_choice"
MAX_UNITS = 1200


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass
class Unit:
    sample_id: str
    segment_id: str
    order: int | None
    variants: list[Variant]

    @property
    def variant_id(self):
        return self.variants[0].id if self.order is not None else None


def plan(study, population=None):
    rng = Random(study.design.seed)
    variants = sorted(study.variants, key=lambda v: v.id)
    for allocation in study.design.allocations:
        members = [member.id for member in population.panel if member.segment_id == allocation.segment_id] if population else []
        ordered = list(variants)
        rng.shuffle(ordered)
        period = len(ordered)
        for i in range(allocation.target_n):
            sample_id = members[i] if members else f"{allocation.segment_id[:48]}.{digest(allocation.segment_id)[:8]}.{i + 1}"
            offset = i % max(1, period)
            rotated = ordered[offset:] + ordered[:offset]
            segment_id = allocation.segment_id
            if study.design.exposure == "within_subjects":
                for order, variant in enumerate(rotated, start=1):
                    yield Unit(sample_id, segment_id, order, [variant])
            elif study.design.exposure == "between_subjects":
                yield Unit(sample_id, segment_id, 1, rotated[:1])
            else:
                yield Unit(sample_id, segment_id, None, rotated)


def inspect(study: Study, population: Population, instrument: Instrument, engine_revision: str | None):
    errors, warnings = [], []

    def add(target, code, path, message):
        target.append(Notice(code=code, path=path, message=message))

    exposure = study.design.exposure
    variant_ids = {variant.id for variant in study.variants}
    option_ids = variant_ids | ({NO_CHOICE} if study.design.allow_no_choice else set())
    item_by_id = {item.id: item for item in instrument.items}
    segments = {segment.id: segment for segment in population.segments}
    if engine_revision is None:
        add(errors, "ENGINE_UNAVAILABLE", "/design/engine", "The selected engine is not configured")
    if study.mode == "comparison":
        if exposure == "none" or len(variant_ids) < 2 or len(variant_ids) != len(study.variants) or NO_CHOICE in variant_ids:
            add(errors, "INVALID_VARIANTS", "/variants", "Provide distinct variants and an exposure mode; no_choice is reserved")
        if exposure == "choice_set" and not any(item.kind == "variant_choice" for item in instrument.items):
            add(errors, "CHOICE_ITEM_REQUIRED", "/instrument_ref", "Choice sets need a variant_choice item")
        priced = [v.price for v in study.variants if v.price is not None]
        if priced and (len(priced) != len(study.variants) or len({(p.currency, p.billing_period) for p in priced}) != 1):
            add(errors, "PRICE_UNITS_MISMATCH", "/variants", "Provide comparable prices in the same currency and billing period")
        if priced and len({p.amount_minor for p in priced}) > 1 and len({canonical(v.attributes) for v in study.variants}) > 1:
            add(warnings, "PRICE_AND_ATTRIBUTES_CHANGE", "/variants", "This comparison cannot isolate the effect of price")
    elif study.mode == "decision":
        if exposure != "between_subjects":
            add(errors, "INVALID_EXPOSURE", "/design/exposure", "Purchase decisions require between_subjects exposure")
        if study.design.engine != "rules":
            add(errors, "INVALID_DECISION_ENGINE", "/design/engine", "Purchase decisions require the rules engine")
        if not variant_ids or len(variant_ids) != len(study.variants):
            add(errors, "INVALID_VARIANTS", "/variants", "Provide one to four distinct priced variants")
        for index, variant in enumerate(study.variants):
            path = f"/variants/{index}"
            if variant.price is None:
                add(errors, "PRICE_REQUIRED", path + "/price", "Purchase decisions require a price for every variant")
            elif (variant.price.currency, variant.price.billing_period) != ("CNY", "month"):
                add(errors, "PRICE_UNITS_MISMATCH", path + "/price", "Purchase profiles require monthly CNY prices")
            eligibility = variant.attributes.get("eligibility", True)
            if type(eligibility) is not bool and eligibility != "all":
                add(errors, "INVALID_ELIGIBILITY", path + "/attributes/eligibility",
                    'Eligibility must be a boolean or "all"')
        priced = [variant.price for variant in study.variants if variant.price is not None]
        if len({price.amount_minor for price in priced}) > 1 and len({canonical(v.attributes) for v in study.variants}) > 1:
            add(warnings, "PRICE_AND_ATTRIBUTES_CHANGE", "/variants", "This comparison cannot isolate the effect of price")
        primary = item_by_id.get(study.design.primary_item_id)
        if study.design.primary_item_id is None or (
            primary is not None and (primary.kind != "purchase_decision" or not primary.required or primary.show_if)
        ):
            add(errors, "PURCHASE_DECISION_PRIMARY_REQUIRED", "/design/primary_item_id",
                "The primary item must be a required purchase_decision displayed to every sample")
    elif study.variants or exposure != "none":
        add(errors, "UNEXPECTED_VARIANTS", "/variants", "Only comparison and decision studies have variants and exposure modes")

    if study.mode == "interview" and not any(item.kind == "open_text" for item in instrument.items):
        add(errors, "OPEN_ITEM_REQUIRED", "/instrument_ref", "Interview guides need at least one open question")
    if study.design.primary_item_id and study.design.primary_item_id not in item_by_id:
        add(errors, "UNKNOWN_PRIMARY_ITEM", "/design/primary_item_id", "Primary item is not in the instrument")
    for index, item in enumerate(instrument.items):
        path = f"/instrument/items/{index}"
        if item.kind == "variant_choice" and exposure != "choice_set":
            add(errors, "INVALID_EXPOSURE", path, "variant_choice requires choice_set exposure")
        if item.kind == "purchase_decision" and study.mode != "decision":
            add(errors, "INVALID_ITEM_MODE", path, "purchase_decision requires decision mode")
        if item.show_if and item_by_id[item.show_if.item_id].kind == "variant_choice" and item.show_if.value not in option_ids:
            add(errors, "UNKNOWN_VARIANT_CONDITION", path + "/show_if", "Branch references an unavailable choice")
    for index, allocation in enumerate(study.design.allocations):
        path = f"/design/allocations/{index}"
        segment = segments.get(allocation.segment_id)
        if segment is None:
            add(errors, "UNKNOWN_SEGMENT", path, "Segment is not in the selected population version")
        elif study.mode == "decision" and segment.purchase_profile is None:
            add(errors, "PURCHASE_PROFILE_REQUIRED", path, "The allocated segment needs an explicit purchase profile")
        if population.panel and sum(member.segment_id == allocation.segment_id for member in population.panel) < allocation.target_n:
            add(errors, "PANEL_CAPACITY_EXCEEDED", path, "The selected segment has fewer synthetic individuals than requested")
        if exposure == "between_subjects" and allocation.target_n < len(variant_ids):
            add(errors, "INFEASIBLE_ALLOCATION", path, "Each segment must cover every variant")
        elif allocation.target_n < 5 * (len(variant_ids) if exposure == "between_subjects" else 1):
            add(warnings, "SMALL_ALLOCATION", path, "A subgroup may be too small for comparisons")
    if all(source.kind == "assumption" for source in population.sources):
        add(warnings, "ASSUMPTION_PANEL", "/population_ref", "All population sources are assumptions")
    if population.original_population:
        add(warnings, "SYNTHETIC_SOURCE_PANEL", "/population_ref",
            "Panel diagnostics are relative to the synthetic source; check the population version before interpreting results")
    if study.design.engine == "rules":
        message = ("Purchase actions reflect authored profiles, price thresholds and eligibility; prompts are not interpreted"
                   if study.mode == "decision" else
                   "Results reflect declared preferences and configured signals; prompts are not interpreted")
        add(warnings, "RULES_ENGINE", "/design/engine", message)
        if population.panel:
            add(warnings, "RULES_PANEL_ATTRIBUTES_UNUSED", "/population_ref", "The rules engine uses preference signals, not individual text attributes")
    count = sum(a.target_n for a in study.design.allocations)
    count *= max(1, len(variant_ids)) if exposure == "within_subjects" else 1
    units = count * len(instrument.items)
    if units > MAX_UNITS:
        add(errors, "EXECUTION_LIMIT", "/design", "Reduce sample size, exposure count, or items")
    return errors, warnings, units


def displayed(condition, answers):
    if condition is None:
        return True
    left = answers.get(condition.item_id)
    if left is None:
        return False
    right = condition.value
    match condition.op:
        case "eq": return left == right
        case "neq": return left != right
        case "contains": return isinstance(left, list) and right in left
        case "gt": return left > right
        case "gte": return left >= right
        case "lt": return left < right
        case "lte": return left <= right
    return False
