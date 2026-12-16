from typing import Annotated, Literal

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator


Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
Score = Annotated[float, Field(ge=-3, le=3)]
MinorAmount = Annotated[int, Field(strict=True, ge=0, le=100_000_000_000)]
Mode = Literal["survey", "interview", "comparison", "decision"]
EngineName = Literal["rules", "llm"]
RunStatus = Literal["queued", "running", "cancelling", "succeeded", "partially_succeeded", "failed", "cancelled"]
ResponseStatus = Literal["answered", "declined", "invalid", "skipped_by_logic", "missing"]
ItemKind = Literal[
    "single_choice", "multiple_choice", "number", "scale", "open_text", "variant_choice", "purchase_decision"
]
Value = str | int | float | list[str] | None
PURCHASE_ACTIONS = ("buy", "decline")
PURCHASE_TASK = "purchase@1"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Source(Contract):
    kind: Literal["assumption", "aggregate_reference", "authorized_research"]
    note: Text


class PurchaseProfile(Contract):
    currency: Literal["CNY"]
    billing_period: Literal["month"]
    budget_min_minor: MinorAmount
    budget_max_minor: MinorAmount
    willingness_min_minor: MinorAmount
    willingness_max_minor: MinorAmount

    @model_validator(mode="after")
    def ordered_ranges(self):
        if self.budget_min_minor > self.budget_max_minor or self.willingness_min_minor > self.willingness_max_minor:
            raise ValueError("Purchase profile minimums must not exceed maximums")
        return self


class Segment(Contract):
    id: Key
    label: Text
    description: LongText
    traits: dict[Key, JsonValue] = Field(default_factory=dict, max_length=30)
    preferences: dict[Key, Score] = Field(default_factory=dict, max_length=24)
    purchase_profile: PurchaseProfile | None = Field(default=None, exclude_if=lambda value: value is None)


class IndividualState(Contract):
    experiences: list[Text] = Field(default_factory=list, max_length=12)
    preference_offsets: dict[Key, Score] = Field(default_factory=dict, max_length=24)


class PanelMember(Contract):
    id: Key
    segment_id: Key
    attributes: dict[Text, Text] = Field(default_factory=dict, max_length=40)
    life_history: list[Text] = Field(default_factory=list, max_length=12)


class OriginalPopulationRef(Contract):
    population_id: Key
    total_size: int = Field(ge=1)
    sampling_report: dict[str, JsonValue] | None = None
    quality_report: dict[str, JsonValue] | None = None
    constraint_report: dict[str, JsonValue] | None = None
    panel_sampling: dict[str, JsonValue] | None = None


class Population(Contract):
    title: Text
    sources: list[Source] = Field(min_length=1, max_length=12)
    segments: list[Segment] = Field(min_length=1, max_length=12)
    individual_states: dict[Key, IndividualState] = Field(default_factory=dict, max_length=200)
    panel: list[PanelMember] = Field(default_factory=list, max_length=200)
    original_population: OriginalPopulationRef | None = None

    @model_validator(mode="after")
    def unique_segments(self):
        if len({s.id for s in self.segments}) != len(self.segments):
            raise ValueError("Segment ids must be unique")
        if len({member.id for member in self.panel}) != len(self.panel):
            raise ValueError("Panel member ids must be unique")
        segment_ids = {segment.id for segment in self.segments}
        if any(member.segment_id not in segment_ids for member in self.panel):
            raise ValueError("Every panel member must belong to a segment")
        if self.panel and not self.individual_states.keys() <= {member.id for member in self.panel}:
            raise ValueError("Individual states must refer to a panel member")
        return self


class Option(Contract):
    id: Key
    label: Text
    signals: dict[Key, Score] = Field(default_factory=dict, max_length=24)


class Condition(Contract):
    item_id: Key
    op: Literal["eq", "neq", "contains", "gt", "gte", "lt", "lte"]
    value: str | int | float


class Item(Contract):
    id: Key
    prompt: LongText
    kind: ItemKind
    required: bool = True
    options: list[Option] = Field(default_factory=list, max_length=30)
    show_if: Condition | None = None
    minimum: Annotated[float, Field(ge=-1e9, le=1e9)] | None = None
    maximum: Annotated[float, Field(ge=-1e9, le=1e9)] | None = None
    unit: Text | None = None
    signal: Key | None = None

    @model_validator(mode="after")
    def validate_shape(self):
        choices = self.kind in ("single_choice", "multiple_choice")
        if (choices and len(self.options) < 2) or (not choices and self.options):
            raise ValueError("Choice items need at least two options; other items must not provide options")
        if len({o.id for o in self.options}) != len(self.options):
            raise ValueError("Option ids must be unique")
        if self.kind in ("number", "scale"):
            if self.minimum is None or self.maximum is None or self.minimum >= self.maximum:
                raise ValueError("Numeric items need minimum < maximum")
            if self.kind == "scale" and (self.minimum % 1 or self.maximum % 1 or self.maximum - self.minimum > 20):
                raise ValueError("Scale bounds must be integers at most 20 apart")
        elif self.minimum is not None or self.maximum is not None:
            raise ValueError("Only number and scale items can specify bounds")
        return self


class Instrument(Contract):
    title: Text
    items: list[Item] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def validate_branches(self):
        seen = {}
        for item in self.items:
            if item.id in seen:
                raise ValueError("Item ids must be unique")
            if c := item.show_if:
                previous = seen.get(c.item_id)
                if previous is None:
                    raise ValueError("A condition must reference an earlier item")
                if previous.kind in ("number", "scale"):
                    if c.op == "contains" or not isinstance(c.value, (int, float)):
                        raise ValueError("Numeric conditions must compare numbers")
                elif previous.kind == "multiple_choice":
                    if c.op != "contains" or c.value not in {o.id for o in previous.options}:
                        raise ValueError("Multiple choice conditions use contains with an option id")
                elif previous.kind in ("single_choice", "variant_choice"):
                    if c.op not in ("eq", "neq") or not isinstance(c.value, str):
                        raise ValueError("Choice conditions use eq or neq with an option id")
                    if previous.options and c.value not in {o.id for o in previous.options}:
                        raise ValueError("Condition references an unknown option id")
                elif previous.kind == "purchase_decision":
                    if c.op not in ("eq", "neq") or c.value not in PURCHASE_ACTIONS:
                        raise ValueError("Purchase decision conditions use eq or neq with buy or decline")
                else:
                    raise ValueError("Open text answers cannot control branching")
            seen[item.id] = item
        return self


class AssetRef(Contract):
    id: Key
    version: int = Field(ge=1)


class AssetCreated(AssetRef):
    pass


class ExternalRef(Contract):
    namespace: Key
    id: Text


class Price(Contract):
    amount_minor: int = Field(ge=0, le=100_000_000_000)
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
    billing_period: Literal["once", "month", "year"]


class Variant(Contract):
    id: Key
    label: Text
    content: LongText
    price: Price | None = None
    attributes: dict[Key, JsonValue] = Field(default_factory=dict, max_length=24)
    signals: dict[Key, Score] = Field(default_factory=dict, max_length=24)


class Allocation(Contract):
    segment_id: Key
    target_n: int = Field(ge=1, le=200)


class Design(Contract):
    engine: EngineName = "rules"
    exposure: Literal["none", "choice_set", "between_subjects", "within_subjects"] = "none"
    allow_no_choice: bool = False
    allocations: list[Allocation] = Field(min_length=1, max_length=12)
    primary_item_id: Key | None = None
    seed: int = Field(default=42, ge=0, le=2**32 - 1)

    @model_validator(mode="after")
    def validate_allocations(self):
        if len({a.segment_id for a in self.allocations}) != len(self.allocations):
            raise ValueError("Allocations must name each segment at most once")
        if sum(a.target_n for a in self.allocations) > 200:
            raise ValueError("Total sample count cannot exceed 200")
        if self.allow_no_choice and self.exposure != "choice_set":
            raise ValueError("No-choice is only supported for choice sets")
        return self


class Study(Contract):
    title: Text
    mode: Mode
    objective: LongText
    locale: Literal["zh-CN", "en-US"] = "zh-CN"
    external_ref: ExternalRef | None = None
    population_ref: AssetRef
    instrument_ref: AssetRef
    scenario: LongText | None = None
    variants: list[Variant] = Field(default_factory=list, max_length=4)
    design: Design


class StudyRecord(Study):
    id: Key
    revision: int


class Notice(Contract):
    code: Key
    path: str
    message: str


class Preflight(Contract):
    preflight_id: Key | None
    configuration_digest: str
    valid: bool
    estimated_credits: int
    expected_units: int
    errors: list[Notice]
    warnings: list[Notice]


class StartRun(Contract):
    preflight_id: Key
    max_simulation_credits: int = Field(ge=1, le=100_000)


class RunRecord(Contract):
    id: Key
    study_id: Key
    status: RunStatus
    snapshot_id: str
    expected_units: int
    completed_units: int
    used_credits: int
    created_at: str
    updated_at: str
    error_code: Key | None = None
    report_url: str | None = None


class HostFeedback(Contract):
    external_ref: ExternalRef
    kind: Literal["accepted", "needs_revision", "teaching_observation", "validation_note"]
    note: Text


class Experience(Contract):
    sample_id: Key
    description: Text
    preference_delta: dict[Key, Annotated[float, Field(ge=-1, le=1)]] = Field(
        default_factory=dict, max_length=8
    )


class PopulationEvolution(Contract):
    source_run_id: Key
    external_ref: ExternalRef
    record_observed_exposure: bool = False
    experiences: list[Experience] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def unique_samples(self):
        if self.record_observed_exposure == bool(self.experiences):
            raise ValueError("Choose either observed exposure or explicit experiences")
        if len({event.sample_id for event in self.experiences}) != len(self.experiences):
            raise ValueError("Each sample may occur once in an evolution request")
        return self


class EvolutionResult(Contract):
    population_ref: AssetRef
    parent_version: int
    source_run_id: Key
    external_ref: ExternalRef
    changed_sample_ids: list[Key]
    simulation_only: Literal[True] = True


class RunEvent(Contract):
    sequence: int
    kind: Literal["status", "host_feedback", "population_evolved"]
    created_at: str
    data: dict[str, JsonValue]


class RunEventPage(Contract):
    run_id: Key
    items: list[RunEvent]
    cursor: int
    has_more: bool


class Response(Contract):
    id: Key
    sample_id: Key
    segment_id: Key
    variant_id: Key | None = None
    order: int | None = None
    item_id: Key
    status: ResponseStatus
    value: Value = None
    theme_codes: list[Key] = Field(default_factory=list, max_length=8)
    source_kind: Literal["simulation_response"] = "simulation_response"


class ResponsePage(Contract):
    items: list[Response]
    next_cursor: int | None


class Basis(Contract):
    type: Literal["simulation"] = "simulation"
    calibration_status: Literal["none"] = "none"
    scope: Literal["simulated_panel"] = "simulated_panel"
    engine: EngineName
    engine_revision: str


class Coverage(Contract):
    n_expected: int
    n_recorded: int
    n_eligible: int
    n_answered: int
    n_valid: int
    n_skipped: int
    n_declined: int
    n_invalid: int
    n_missing: int


class Metric(Contract):
    item_id: Key
    segment_id: Key | None
    variant_id: Key | None
    aggregation: Literal["valid_response_share", "mean"]
    option_id: Key | None = None
    numerator: int | None = None
    denominator: int
    value: float | None = None
    unit: str
    coverage: Coverage
    source_kind: Literal["simulation_response"] = "simulation_response"


class Difference(Contract):
    item_id: Key
    segment_id: Key | None
    variant_a: Key
    variant_b: Key
    option_id: Key | None
    aggregation: Literal["share_difference", "mean_difference"]
    method: Literal["between_subjects", "within_subjects"]
    n_a: int
    n_b: int
    n_pairs: int | None = None
    value_b_minus_a: float | None
    unit: str
    reason: Key | None = None


class Theme(Contract):
    item_id: Key
    segment_id: Key | None
    variant_id: Key | None
    code: Key
    n_mentions: int
    n_valid: int
    evidence_refs: list[Key]
    source_kind: Literal["analysis_inference"] = "analysis_inference"


class Report(Contract):
    run_id: Key
    study_id: Key
    snapshot_id: str
    status: Literal["succeeded", "partially_succeeded"]
    basis: Basis
    quality: Literal["usable_with_limits", "insufficient"]
    panel_sources: list[Source]
    limitations: list[Notice]
    metrics: list[Metric]
    comparisons: list[Difference]
    themes: list[Theme]


class Capabilities(Contract):
    api_version: str
    modes: list[Mode]
    item_types: list[ItemKind]
    exposure_modes: list[Literal["choice_set", "between_subjects", "within_subjects"]]
    engines: list[EngineName]
    decision_tasks: list[Literal["purchase@1"]] = Field(default_factory=list)
    max_samples: int
    max_items: int
    max_variants: int
    max_execution_units: int
    authentication: Literal["local", "bearer"]
    delivery: list[Literal["polling", "event_cursor"]]
    host_feedback: bool = True
    population_evolution: bool = True
    original_population_import: bool = False
    original_population_generation: bool = False


class PanelSelection(Contract):
    panel_size: int = Field(default=100, ge=1, le=200)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    segment_by: Text | None = None


class ImportPopulation(PanelSelection):
    kind: Literal["import"]
    source_population_id: UUID
    external_ref: ExternalRef | None = None


class GeneratePopulation(PanelSelection):
    kind: Literal["generate"]
    name: Annotated[Text, Field(max_length=120)]
    demand: LongText
    context: Annotated[LongText, Field(max_length=4000)] | None = None
    constraints: list[Annotated[Text, StringConstraints(pattern=r"^[^\r\n]+$")]] = Field(
        default_factory=list, max_length=30,
    )
    total_size: int = Field(default=100, ge=1, le=5000)
    life_story_count: int = Field(default=0, ge=0, le=10)
    external_ref: ExternalRef | None = None

    @model_validator(mode="after")
    def story_capacity(self):
        if self.life_story_count > self.total_size:
            raise ValueError("life_story_count cannot exceed total_size")
        return self


PopulationJobRequest = Annotated[ImportPopulation | GeneratePopulation, Field(discriminator="kind")]


class PopulationJob(Contract):
    id: Key
    status: Literal["queued", "running", "succeeded", "failed"]
    kind: Literal["import", "generate"]
    external_ref: ExternalRef | None
    source_population_id: UUID | None
    population_ref: AssetRef | None
    life_story_generation: dict[str, JsonValue] | None
    error_code: Key | None
    error_message: str | None
    created_at: str
    updated_at: str


class Problem(Contract):
    code: Key
    message: str
    request_id: str
    retryable: bool
    details: list[Notice] = Field(default_factory=list)
