"""Versioned marketing-theory catalog and deterministic, non-LLM recommendations.

The catalog is intentionally metadata-only: source ZIP filenames establish names and
provenance, not theoretical validity, expert review, or deployment readiness.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CATALOG_PATH = Path(__file__).with_name("theory_data") / "catalog.json"
DISCLAIMER = (
    "候选仅由理论名称与场景的词面匹配启发式生成，不构成经过审核的理论判断、"
    "研究结论或专业建议；目录条目尚未完成专家审核。请由教师/研究者核验理论来源、"
    "适用条件与证据，并结合真实数据验证。"
)


class TheorySource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    archive: str
    member: str
    evidence: str


class Theory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    name: str
    aliases: tuple[str, ...] = ()
    category: str
    status: Literal["catalog_only_unreviewed"]
    version: str
    summary: str | None = None
    source: TheorySource


class CatalogMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    catalog_id: str
    catalog_version: str
    generated_from: dict[str, str]


class TheoryMatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    theory: Theory
    score: int = Field(ge=1)
    rationale: str


class RecommendationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    scenario: str
    method: Literal["deterministic_lexical_heuristic"] = "deterministic_lexical_heuristic"
    candidates: tuple[TheoryMatch, ...]
    disclaimer: str = DISCLAIMER


@lru_cache(maxsize=1)
def _load() -> tuple[CatalogMetadata, tuple[Theory, ...]]:
    raw = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    metadata = CatalogMetadata.model_validate({
        "catalog_id": raw["catalog_id"],
        "catalog_version": raw["catalog_version"],
        "generated_from": raw["generated_from"],
    })
    records = tuple(Theory.model_validate(item) for item in raw["records"])
    ids = [item.id for item in records]
    if len(ids) != len(set(ids)):
        raise ValueError("Theory catalog contains duplicate ids")
    return metadata, records


def list_theories(
    query: str | None = None, category: str | None = None, limit: int = 100
) -> list[Theory]:
    """List catalog entries, optionally matching name/id/alias and category."""
    if limit < 1:
        raise ValueError("limit must be >= 1")
    _, records = _load()
    q = query.strip().casefold() if query else ""
    cat = category.strip().casefold() if category else ""
    matches = [
        item for item in records
        if (not cat or cat in item.category.casefold())
        and (not q or q in item.name.casefold() or q in item.id.casefold()
             or any(q in alias.casefold() for alias in item.aliases))
    ]
    return matches[:limit]


def get_theory(id: str) -> Theory | None:
    """Return one catalog record by stable ID, or None when not found."""
    _, records = _load()
    return next((item for item in records if item.id == id), None)


def _terms(text: str) -> set[str]:
    """Extract simple Latin tokens and CJK n-grams for transparent lexical matching."""
    text = text.casefold()
    terms = set(re.findall(r"[a-z0-9]+", text))
    cjk = "".join(re.findall(r"[\u3400-\u9fff]", text))
    terms.update(cjk[i:i + n] for n in (2, 3, 4) for i in range(max(0, len(cjk) - n + 1)))
    terms.difference_update({"理论", "模型", "效应"})
    # Also retain the complete phrase; this catches exact theory-name mentions.
    if cjk:
        terms.add(cjk)
    return terms


def recommend_theories(scenario: str, limit: int = 5) -> RecommendationResult:
    """Rank exact/partial lexical overlaps; this is retrieval, not theory reasoning."""
    if not scenario or not scenario.strip():
        raise ValueError("scenario must not be empty")
    if limit < 1:
        raise ValueError("limit must be >= 1")
    scenario_terms = _terms(scenario)
    found: list[TheoryMatch] = []
    for theory in _load()[1]:
        labels = (theory.name, *theory.aliases)
        score = 0
        matched: list[str] = []
        for label in labels:
            label_terms = _terms(label)
            overlap = scenario_terms & label_terms
            if label.casefold() in scenario.casefold():
                score += 100
                matched.append(f"场景中直接出现理论名称“{label}”")
            elif overlap:
                score += len(overlap)
                matched.extend(sorted(overlap))
        if score:
            found.append(TheoryMatch(
                theory=theory,
                score=score,
                rationale="词面重合：" + "、".join(dict.fromkeys(matched)),
            ))
    found.sort(key=lambda item: (-item.score, item.theory.id))
    return RecommendationResult(scenario=scenario, candidates=tuple(found[:limit]))




