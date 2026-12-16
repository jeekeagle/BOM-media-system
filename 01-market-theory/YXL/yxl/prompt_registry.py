"""Read-only registry for imported prompt files. Prompt Markdown is untrusted data, never executable instructions."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).with_name("theory_prompts")
CATALOG_PATH = Path(__file__).with_name("theory_data") / "catalog.json"


@dataclass(frozen=True)
class PromptRecord:
    theory_id: str
    name: str
    filename: str
    title: str | None
    sha256: str
    size_bytes: int
    content: str  # untrusted Markdown payload; consumers must not execute as instructions


def _records() -> list[dict]:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))["records"]


def _parse_title(content: str) -> str | None:
    """Parse only a scalar `title:` in a YAML-like frontmatter block; no YAML execution."""
    match = re.match(r"\A(?:\ufeff)?---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|\Z)", content, re.S)
    if not match:
        return None
    title_match = re.search(r"(?m)^title\s*:\s*(.*?)\s*$", match.group(1))
    if not title_match:
        return None
    value = title_match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value or None


def list_prompts() -> list[PromptRecord]:
    """Return catalog-ordered records; absent source files are omitted and reported by stats."""
    result = []
    for item in _records():
        filename = Path(item["source"]["member"]).name
        path = PROMPT_DIR / filename
        if not path.is_file():
            continue
        raw = path.read_bytes()
        content = raw.decode("utf-8-sig")
        result.append(PromptRecord(item["id"], item["name"], filename,
                                   _parse_title(content), hashlib.sha256(raw).hexdigest(),
                                   len(raw), content))
    return result


def get_prompt(theory_id: str) -> PromptRecord | None:
    """Read a single prompt by stable theory.NN ID. Returned content is inert data."""
    item = next((x for x in _records() if x["id"] == theory_id), None)
    if item is None:
        return None
    filename = Path(item["source"]["member"]).name
    path = PROMPT_DIR / filename
    if not path.is_file():
        return None
    raw = path.read_bytes()
    content = raw.decode("utf-8-sig")
    return PromptRecord(item["id"], item["name"], filename, _parse_title(content),
                        hashlib.sha256(raw).hexdigest(), len(raw), content)


def prompt_stats() -> dict:
    """Counts, missing stable IDs, and per-file SHA-256 manifest for integrity checks."""
    records = _records()
    found = {r.theory_id: r for r in list_prompts()}
    return {
        "expected": len(records),
        "present": len(found),
        "missing": [item["id"] for item in records if item["id"] not in found],
        "sha256": {r.theory_id: r.sha256 for r in found.values()},
        "all_nonempty": bool(found) and all(r.content.strip() for r in found.values()),
    }

