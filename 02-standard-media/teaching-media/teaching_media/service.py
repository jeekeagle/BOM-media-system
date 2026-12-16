from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from time import time
from typing import Literal
from uuid import uuid4

from .generation import MediaGenerator
from .render import render_html
from .schema import (
    Attempt,
    AttemptProgress,
    Copy,
    Decision,
    Draft,
    DraftMedia,
    Generate,
    Lesson,
    MediaType,
    Node,
    ProcessMedia,
    PublishedMedia,
    Publish,
    Release,
    ReleaseCopy,
    StartAttempt,
    Submitted,
    TestEvent,
    TestRun,
)
from .store import Session, Store


DEFAULT_TYPES = {
    "prepare": ["brief"],
    "practice": ["decision_sheet", "theory_card"],
    "test": ["test_prompt"],
    "close": ["debrief_template"],
}
MEDIA_LABELS = {
    "brief": "任务简报",
    "theory_card": "理论与证据卡",
    "decision_sheet": "决策工作表",
    "test_prompt": "测试任务",
    "debrief_template": "复盘模板",
}
RECOMMENDATIONS = {
    "brief": "在首次决策前呈现任务、角色和约束",
    "theory_card": "在首次决策后按需打开，帮助学生解释已观察到的证据",
    "decision_sheet": "在实践中记录选择、预期和验证计划",
    "test_prompt": "在测试开始时统一展示题面与提交要求",
    "debrief_template": "在结束阶段对照判断、反馈与修订",
}


class StateConflict(ValueError):
    pass


class GenerationUnavailable(ValueError):
    pass


class GenerationFailed(ValueError):
    pass


class TeachingMediaService:
    def __init__(self, store: Store | None = None, *, generator: MediaGenerator | None = None):
        self.store = store or Store()
        self.generator = generator

    def generate(self, request: Generate) -> Draft:
        candidates: list[DraftMedia] = []
        for node in request.nodes:
            types = DEFAULT_TYPES[node.stage]
            if request.media_types is not None:
                types = [item for item in request.media_types if item in types]
            generated = self.generator.prepare(request, node, types) if types and self.generator else {}
            for media_type in types:
                content = generated.get(media_type) or self._prep_content(request, node, media_type)
                candidates.append(
                    DraftMedia(
                        id=uuid4().hex[:16],
                        recommended_node_id=node.id,
                        media_type=media_type,
                        goal_ids=node.goal_ids,
                        source_ids=node.source_ids,
                        recommendation=RECOMMENDATIONS[media_type],
                        generated_by="model" if media_type in generated else "template",
                        content=content,
                        html=render_html(
                            content,
                            label=MEDIA_LABELS[media_type],
                            media_type=media_type,
                            recommendation=RECOMMENDATIONS[media_type],
                        ),
                    )
                )
        if not candidates:
            raise ValueError("所选介质类型没有适用的教学节点。")
        draft = Draft(id=uuid4().hex, lesson=request, media=candidates)
        with self.store.session(write=True) as db:
            db.put("draft", draft.id, draft.model_dump(mode="json"))
        return draft

    @staticmethod
    def _prep_content(lesson: Lesson, node: Node, media_type: MediaType) -> Copy:
        goals = {goal.id: goal.description for goal in lesson.goals}
        sources = {source.id: source for source in lesson.sources}
        paragraphs = [
            f"学习目标：{'；'.join(goals[item] for item in node.goal_ids)}",
            f"本节点任务：{node.design}",
        ]
        paragraphs.extend(
            f"教师资料「{sources[item].title}」：{sources[item].excerpt}"
            for item in node.source_ids
        )
        prompts = {
            "brief": "请先理解情境、约束和交付要求，形成自己的初始判断。",
            "theory_card": "请用相关概念解释观察到的证据，并说明理论适用的边界。",
            "decision_sheet": "记录你的选择、依据、预期结果，以及下一步如何验证。",
            "test_prompt": "引用资料中的证据支撑你的判断，并按节点要求提交作答。",
            "debrief_template": "对照初始判断、实际反馈和后续修订，写出仍待验证的问题。",
        }
        paragraphs.append(prompts[media_type])
        return Copy(title=MEDIA_LABELS[media_type], paragraphs=paragraphs)

    def get_draft(self, draft_id: str) -> Draft:
        with self.store.session() as db:
            value = db.get("draft", draft_id)
        if value is None:
            raise LookupError("Draft not found")
        return Draft.model_validate(value)

    def _draft_media(self, draft_id: str, media_id: str) -> tuple[Draft, DraftMedia]:
        draft = self.get_draft(draft_id)
        original = next((item for item in draft.media if item.id == media_id), None)
        if original is None:
            raise LookupError("未找到候选介质。")
        return draft, original

    def revise_media(self, draft_id: str, media_id: str, content: Copy) -> Draft:
        draft, original = self._draft_media(draft_id, media_id)
        return self._replace_media(draft, original, content, "teacher")

    def regenerate_media(self, draft_id: str, media_id: str) -> Draft:
        draft, original = self._draft_media(draft_id, media_id)
        if self.generator is None:
            raise GenerationUnavailable("当前未启用模型，可继续编辑原介质。")
        node = next(node for node in draft.lesson.nodes if node.id == original.recommended_node_id)
        content = self.generator.prepare(draft.lesson, node, [original.media_type]).get(original.media_type)
        if content is None:
            raise GenerationFailed("模型未返回有效的新版本，原介质已保留。可重试或手动编辑。")
        return self._replace_media(draft, original, content, "model")

    def _replace_media(self, draft: Draft, original: DraftMedia, content: Copy, source: Literal["teacher", "model"]) -> Draft:
        replacement = original.model_copy(update={
            "id": uuid4().hex,
            "generated_by": source,
            "content": content,
            "html": render_html(
                content,
                label=MEDIA_LABELS[original.media_type],
                media_type=original.media_type,
                recommendation=original.recommendation,
            ),
        })
        revision = draft.model_copy(update={
            "id": uuid4().hex,
            "media": [replacement if item.id == original.id else item for item in draft.media],
        })
        with self.store.session(write=True) as db:
            db.put("draft", revision.id, revision.model_dump(mode="json"))
        return revision

    def copy_release(self, release_id: str) -> ReleaseCopy:
        original = self.get_release(release_id)
        copy = original.model_copy(update={"id": uuid4().hex})
        key = "r_" + token_urlsafe(32)
        with self.store.session(write=True) as db:
            db.put("release", copy.id, copy.model_dump(mode="json"))
            db.put("runtime_key", copy.id, {"digest": sha256(key.encode()).hexdigest()})
        return ReleaseCopy(**copy.model_dump(), runtime_key=key)

    def check_runtime_access(self, key: str, *, release_id: str = "", attempt_id: str = "") -> bool:
        with self.store.session() as db:
            if attempt_id:
                attempt = db.get("attempt", attempt_id)
                if attempt is None:
                    raise LookupError("未找到测试尝试。")
                release_id = attempt["release_id"]
            credential = db.get("runtime_key", release_id)
            if credential and not compare_digest(credential["digest"], sha256(key.encode()).hexdigest()):
                raise LookupError("未找到测试运行记录。")
            return credential is not None

    def publish(self, request: Publish) -> Release:
        draft = self.get_draft(request.draft_id)
        media = {item.id: item for item in draft.media}
        nodes = {item.id: item for item in draft.lesson.nodes}
        seen = set()
        for placement in request.placements:
            if placement.media_id not in media or placement.node_id not in nodes:
                raise ValueError("放置记录引用了未知介质或节点。")
            key = (placement.node_id, placement.media_id)
            if key in seen:
                raise ValueError("同一介质在同一节点只能放置一次。")
            seen.add(key)
            if not self.can_place(media[placement.media_id], nodes[placement.node_id]):
                raise ValueError("介质的阶段、教学目标或资料与目标节点不兼容。")
        release = Release(
            id=uuid4().hex,
            draft_id=draft.id,
            lesson=draft.lesson,
            placements=request.placements,
        )
        with self.store.session(write=True) as db:
            db.put("release", release.id, release.model_dump(mode="json"))
        return release

    @staticmethod
    def can_place(media: DraftMedia, node: Node) -> bool:
        return (
            media.media_type in DEFAULT_TYPES[node.stage]
            and (node.stage != "test" or media.recommended_node_id == node.id)
            and set(media.goal_ids) <= set(node.goal_ids)
            and set(media.source_ids) <= set(node.source_ids)
        )

    def published_media(self, release_id: str, node_id: str) -> list[PublishedMedia]:
        release = self.get_release(release_id)
        if not any(node.id == node_id for node in release.lesson.nodes):
            raise LookupError("未找到已发布的节点。")
        media = {item.id: item for item in self.get_draft(release.draft_id).media}
        return [
            PublishedMedia(
                **placement.model_dump(),
                media_type=media[placement.media_id].media_type,
                title=media[placement.media_id].content.title,
                html_url=f"/v1/releases/{release.id}/nodes/{node_id}/media/{placement.media_id}.html",
            )
            for placement in release.placements if placement.node_id == node_id
        ]

    def published_html(self, release_id: str, node_id: str, media_id: str) -> str:
        release = self.get_release(release_id)
        if not any(
            item.node_id == node_id and item.media_id == media_id for item in release.placements
        ):
            raise LookupError("该节点未发布此介质。")
        draft = self.get_draft(release.draft_id)
        return next(item.html for item in draft.media if item.id == media_id)

    def start_attempt(self, request: StartAttempt, *, allow_backfill: bool = False) -> Attempt:
        with self.store.session(write=True) as db:
            node = self._test_node(db, request.release_id, request.node_id)
            if request.id:
                existing = db.get("attempt", request.id)
                if existing is not None:
                    attempt = Attempt.model_validate(existing)
                    if (attempt.release_id, attempt.node_id) != (request.release_id, node.id):
                        raise StateConflict("测评标识已绑定到其他测试。")
                    return attempt
            if self._is_closed(db, request.release_id, node.id) and not (allow_backfill and request.id):
                raise StateConflict("测试已结束，不能开启新的作答。")
            attempt = Attempt(
                id=request.id or uuid4().hex,
                release_id=request.release_id,
                node_id=node.id,
                test_mode=node.test_mode,
            )
            db.put("attempt", attempt.id, attempt.model_dump(mode="json"))
        return attempt

    def get_release(self, release_id: str) -> Release:
        with self.store.session() as db:
            return self._release(db, release_id)

    @staticmethod
    def _release(db: Session, release_id: str) -> Release:
        value = db.get("release", release_id)
        if value is None:
            raise LookupError("Release not found")
        return Release.model_validate(value)

    @classmethod
    def _test_node(cls, db: Session, release_id: str, node_id: str) -> Node:
        release = cls._release(db, release_id)
        node = next((item for item in release.lesson.nodes if item.id == node_id), None)
        if node is None or node.test_mode is None:
            raise ValueError("只有已配置的测试节点可以运行作答。")
        return node

    @staticmethod
    def _is_closed(db: Session, release_id: str, node_id: str) -> bool:
        return db.get("test_closed", f"{release_id}:{node_id}") is not None

    def close_test(self, release_id: str, node_id: str) -> TestRun:
        with self.store.session(write=True) as db:
            self._test_node(db, release_id, node_id)
            if not self._is_closed(db, release_id, node_id):
                db.put("test_closed", f"{release_id}:{node_id}", {})
        return TestRun(release_id=release_id, node_id=node_id, closed=True)

    def get_test_run(self, release_id: str, node_id: str) -> TestRun:
        with self.store.session() as db:
            self._test_node(db, release_id, node_id)
            return TestRun(
                release_id=release_id,
                node_id=node_id,
                closed=self._is_closed(db, release_id, node_id),
            )

    def get_attempt_progress(self, attempt_id: str) -> AttemptProgress:
        with self.store.session() as db:
            attempt, _, closed = self._attempt_context(db, attempt_id)
            submission = db.get("submission", attempt_id)
            return AttemptProgress(
                **attempt.model_dump(),
                closed=closed,
                submitted_event_id=submission["event_id"] if submission is not None else None,
            )

    @classmethod
    def _attempt_context(cls, db: Session, attempt_id: str) -> tuple[Attempt, Node, bool]:
        attempt_value = db.get("attempt", attempt_id)
        if attempt_value is None:
            raise LookupError("未找到测试尝试。")
        attempt = Attempt.model_validate(attempt_value)
        node = cls._test_node(db, attempt.release_id, attempt.node_id)
        return attempt, node, cls._is_closed(db, attempt.release_id, node.id)

    @staticmethod
    def _visible_decision(
        decision: Decision, node: Node, closed: bool, *, generating: bool = False,
    ) -> Decision:
        if decision.media is None or decision.media.media_type != "evidence_feedback":
            return decision
        if not closed and node.feedback_timing == "after_test_closed":
            reason = "本次作答已锁定，反馈将在本场测试结束后开放。"
        elif generating:
            reason = "本次作答已锁定，正在生成个人复盘。"
        else:
            return decision
        return Decision(
            attempt_id=decision.attempt_id,
            event_id=decision.event_id,
            status="pending",
            reason=reason,
        )

    @staticmethod
    def _generation_deadline(db: Session, decision: Decision) -> float | None:
        if decision.media is None or decision.media.media_type != "evidence_feedback":
            return None
        submission = db.get("submission", decision.attempt_id) or {}
        if submission.get("event_id") == decision.event_id:
            return submission.get("feedback_deadline")
        return None

    def _decision_for_write(self, db: Session, decision: Decision, node: Node, closed: bool) -> Decision:
        deadline = self._generation_deadline(db, decision)
        if deadline is not None and time() >= deadline:
            db.update("submission", decision.attempt_id, {"event_id": decision.event_id})
            deadline = None
        return self._visible_decision(decision, node, closed, generating=deadline is not None)

    def get_decision(self, attempt_id: str, event_id: str) -> Decision:
        for write in (False, True):
            with self.store.session(write=write) as db:
                _, node, closed = self._attempt_context(db, attempt_id)
                existing = db.decision(attempt_id, event_id)
                if existing is None:
                    raise LookupError("未找到该事件。")
                decision = Decision.model_validate(existing[0])
                if write:
                    return self._decision_for_write(db, decision, node, closed)
                deadline = self._generation_deadline(db, decision)
                if deadline is None or time() < deadline:
                    return self._visible_decision(decision, node, closed, generating=deadline is not None)
        raise AssertionError("Unreachable")

    def process_event(self, attempt_id: str, event: TestEvent, *, allow_backfill: bool = False) -> Decision:
        fingerprint = sha256(event.model_dump_json().encode()).hexdigest()
        with self.store.session(write=True) as db:
            attempt, node, closed = self._attempt_context(db, attempt_id)
            existing = db.decision(attempt.id, event.event_id)
            if existing is not None:
                decision, previous_fingerprint = existing
                if previous_fingerprint is not None and previous_fingerprint != fingerprint:
                    raise StateConflict("同一事件 ID 已用于不同的内容。")
                return self._decision_for_write(db, Decision.model_validate(decision), node, closed)
            if closed and not (allow_backfill and isinstance(event, Submitted)):
                raise StateConflict("测试已结束，本场不再接收新的作答事件。")
            if db.get("submission", attempt.id) is not None:
                raise StateConflict("本次作答已提交并锁定。")
            decision = self._decide(attempt, node, event)
            db.record_decision(attempt.id, event.event_id, decision.model_dump(mode="json"), fingerprint)
            if not isinstance(event, Submitted):
                return decision
            submission = {"event_id": event.event_id}
            generator = self.generator
            if not generator or not generator.feedback_enabled:
                db.put("submission", attempt.id, submission)
                return self._visible_decision(decision, node, closed)
            deadline = time() + generator.timeout_seconds + 2
            db.put("submission", attempt.id, {**submission, "feedback_deadline": deadline})
            lesson = self._release(db, attempt.release_id).lesson
            goals = [goal.description for goal in lesson.goals if goal.id in node.goal_ids]

        advice = generator.feedback(event, goals)
        model_media = None
        if advice is not None and decision.media is not None:
            content = Copy(title="提交后个人复盘", paragraphs=[
                f"你的原始提交：{event.answer}",
                f"模型观察：{advice.observation}",
                f"模型建议的下一步：{advice.next_step}",
                f"复盘问题：{advice.reflection_question}",
            ])
            model_media = decision.media.model_copy(update={
                "generated_by": "model",
                "content": content,
                "html": render_html(content, label="提交后反馈"),
            })
        with self.store.session(write=True) as db:
            if model_media is not None and self._generation_deadline(db, decision) == deadline and time() < deadline:
                decision = decision.model_copy(update={"media": model_media})
                db.update_decision(attempt.id, event.event_id, decision.model_dump(mode="json"))
            db.update("submission", attempt.id, submission)
            closed = self._is_closed(db, attempt.release_id, node.id)
            return self._visible_decision(decision, node, closed)

    def _decide(self, attempt: Attempt, node: Node, event: TestEvent) -> Decision:
        if isinstance(event, Submitted):
            return Decision(
                attempt_id=attempt.id,
                event_id=event.event_id,
                status="ready",
                reason="已提交；反馈依据本次提交生成。",
                media=self._feedback(event),
            )
        elif attempt.test_mode == "independent":
            decision = Decision(
                attempt_id=attempt.id,
                event_id=event.event_id,
                status="withheld",
                reason="独立测评作答中不生成或释放个性化提示。",
            )
        elif not node.allow_hints:
            decision = Decision(
                attempt_id=attempt.id,
                event_id=event.event_id,
                status="withheld",
                reason="该测试节点未授权作答中提示。",
            )
        elif event.signal is None:
            decision = Decision(
                attempt_id=attempt.id,
                event_id=event.event_id,
                status="withheld",
                reason="缺少明确的学习证据信号，不投放提示。",
            )
        else:
            content = self._hint(event.signal)
            media = ProcessMedia(
                id=uuid4().hex[:16],
                media_type="hint_card",
                basis_event_id=event.event_id,
                signal=event.signal,
                generated_by="template",
                content=content,
                html=render_html(content, label="形成性提示"),
            )
            decision = Decision(
                attempt_id=attempt.id,
                event_id=event.event_id,
                status="ready",
                reason="形成性节点已授权，并收到明确证据信号。",
                media=media,
            )
        return decision

    @staticmethod
    def _hint(signal) -> Copy:
        prompts = {
            "missing_evidence": (
                "先回到资料中找一项能够支持当前判断的证据。",
                "写出证据来自哪个分组、样本或指标，再判断它是否足以支持结论。",
            ),
            "mixed_variables": (
                "检查两轮方案中同时改变了哪些条件。",
                "选择一个要检验的变量，说明其余条件如何保持一致。",
            ),
            "missing_rationale": (
                "请补充你的判断依据，并指出它对应的资料或观察。",
                "再写出一个可能的替代解释，以及你会怎样区分它们。",
            ),
        }
        return Copy(title="下一步证据提示", paragraphs=list(prompts[signal]))

    @staticmethod
    def _feedback(event: Submitted) -> ProcessMedia:
        signal_text = {
            "missing_evidence": "本次提交需要补充支持判断的证据。",
            "mixed_variables": "本次提交同时调整多个条件，暂不能将变化归因于单一变量。",
            "missing_rationale": "本次提交尚未说明判断理由。",
        }
        observation = signal_text.get(event.signal, "请对照原始作答、资料和评价目标进行复盘。")
        content = Copy(
            title="提交后复盘",
            paragraphs=[
                f"你的原始提交：{event.answer}",
                observation,
                "复盘问题：哪一条证据最能支持你的判断？下一轮你会固定什么、改变什么？",
            ],
        )
        return ProcessMedia(
            id=uuid4().hex[:16],
            media_type="evidence_feedback",
            basis_event_id=event.event_id,
            signal=event.signal,
            generated_by="template",
            content=content,
            html=render_html(content, label="提交后反馈"),
        )
