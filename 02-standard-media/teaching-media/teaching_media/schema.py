from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
Stage = Literal["prepare", "practice", "test", "close"]
MediaType = Literal["brief", "theory_card", "decision_sheet", "test_prompt", "debrief_template"]
TestMode = Literal["formative", "independent"]
FeedbackRelease = Literal["after_submission", "after_test_closed"]
Signal = Literal["missing_evidence", "mixed_variables", "missing_rationale"]
Display = Literal["inline", "on_demand"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Goal(Contract):
    id: Key
    description: Line


class Source(Contract):
    id: Key
    title: Line
    excerpt: Text


class Node(Contract):
    id: Key
    title: Line
    stage: Stage
    design: Text
    goal_ids: list[Key] = Field(min_length=1, max_length=6)
    source_ids: list[Key] = Field(default_factory=list, max_length=6)
    test_mode: TestMode | None = None
    allow_hints: bool = False
    feedback_release: FeedbackRelease | None = None

    @model_validator(mode="after")
    def validate_policy(self):
        if (self.stage == "test") != (self.test_mode is not None):
            raise ValueError("Test mode is required only for test nodes")
        if self.allow_hints and self.test_mode != "formative":
            raise ValueError("Only formative test nodes can enable hints")
        if self.feedback_release is not None and self.stage != "test":
            raise ValueError("Feedback release can only be set on test nodes")
        if len(set(self.goal_ids)) != len(self.goal_ids) or len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("Node references must be unique")
        return self

    @property
    def feedback_timing(self) -> FeedbackRelease:
        if self.feedback_release is not None:
            return self.feedback_release
        if self.test_mode == "independent":
            return "after_test_closed"
        return "after_submission"


class Lesson(Contract):
    title: Line
    goals: list[Goal] = Field(min_length=1, max_length=8)
    nodes: list[Node] = Field(min_length=1, max_length=8)
    sources: list[Source] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_references(self):
        for items in (self.goals, self.nodes, self.sources):
            if len({item.id for item in items}) != len(items):
                raise ValueError("Goal, node and source IDs must be unique within their lists")
        known_goals = {item.id for item in self.goals}
        known_sources = {item.id for item in self.sources}
        for node in self.nodes:
            if not set(node.goal_ids) <= known_goals or not set(node.source_ids) <= known_sources:
                raise ValueError(f"Unknown goal or source reference in node {node.id}")
        return self


class Generate(Lesson):
    media_types: list[MediaType] | None = Field(default=None, min_length=1, max_length=5)

    @model_validator(mode="after")
    def validate_media_types(self):
        if self.media_types and len(set(self.media_types)) != len(self.media_types):
            raise ValueError("Media types must be unique")
        return self


class Copy(Contract):
    title: Line
    paragraphs: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3400)]
    ] = Field(min_length=1, max_length=9)


class DraftMedia(Contract):
    id: Key
    recommended_node_id: Key
    media_type: MediaType
    goal_ids: list[Key]
    source_ids: list[Key]
    recommendation: Line
    generated_by: Literal["template", "model", "teacher"]
    content: Copy
    html: str


class Draft(Contract):
    id: Key
    lesson: Lesson
    media: list[DraftMedia]


class Placement(Contract):
    node_id: Key
    media_id: Key
    display: Display = "inline"


class PublishedMedia(Placement):
    media_type: MediaType
    title: Line
    html_url: str


class Publish(Contract):
    draft_id: Key
    placements: list[Placement] = Field(min_length=1, max_length=24)


class Release(Contract):
    id: Key
    draft_id: Key
    lesson: Lesson
    placements: list[Placement]


class ReleaseCopy(Release):
    runtime_key: str


class StartAttempt(Contract):
    release_id: Key
    node_id: Key
    id: Key | None = None


class Attempt(Contract):
    id: Key
    release_id: Key
    node_id: Key
    test_mode: TestMode


class AttemptProgress(Attempt):
    closed: bool
    submitted_event_id: Key | None = None


class TestRun(Contract):
    release_id: Key
    node_id: Key
    closed: bool


class HelpRequested(Contract):
    event_id: Key
    kind: Literal["help_requested"]
    signal: Signal | None = None


class Submitted(Contract):
    event_id: Key
    kind: Literal["submitted"]
    answer: Text
    signal: Signal | None = None


TestEvent = Annotated[HelpRequested | Submitted, Field(discriminator="kind")]


class ProcessMedia(Contract):
    id: Key
    media_type: Literal["hint_card", "evidence_feedback"]
    basis_event_id: Key
    signal: Signal | None
    generated_by: Literal["template", "model"]
    content: Copy
    html: str


class Decision(Contract):
    attempt_id: Key
    event_id: Key
    status: Literal["withheld", "pending", "ready"]
    reason: str
    media: ProcessMedia | None = None
