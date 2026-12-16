from __future__ import annotations

import hashlib
import json
from pathlib import Path

from yxl import prompt_registry as registry


def test_all_66_prompts_are_mapped_to_stable_theory_ids():
    prompts = registry.list_prompts()
    assert len(prompts) == 66
    assert [p.theory_id for p in prompts] == [f"theory.{i:02d}" for i in range(1, 67)]
    assert len({p.filename for p in prompts}) == 66
    assert all(p.name and p.content.strip() for p in prompts)


def test_prompt_content_is_preserved_byte_for_byte_and_hash_matches():
    for prompt in registry.list_prompts():
        original = Path(registry.PROMPT_DIR / prompt.filename).read_bytes()
        assert prompt.content.encode("utf-8") == original
        assert prompt.sha256 == hashlib.sha256(original).hexdigest()
        assert prompt.size_bytes == len(original)


def test_frontmatter_title_and_single_prompt_lookup():
    first = registry.get_prompt("theory.01")
    assert first is not None
    assert first.title == "01-加工流畅性理论分析提示词"
    assert registry.get_prompt("theory.999") is None
    assert registry.get_prompt("../../etc/passwd") is None


def test_stats_reports_missing_and_hash_manifest(monkeypatch, tmp_path):
    monkeypatch.setattr(registry, "PROMPT_DIR", tmp_path)
    stats = registry.prompt_stats()
    assert stats["expected"] == 66
    assert stats["present"] == 0
    assert stats["missing"] == [f"theory.{i:02d}" for i in range(1, 67)]
    assert stats["sha256"] == {}
    assert not stats["all_nonempty"]


def test_markdown_is_returned_as_inert_string_not_interpreted():
    prompt = registry.get_prompt("theory.01")
    assert isinstance(prompt.content, str)
    assert "你是一个加工流畅性理论专家" in prompt.content
    # Registry only reads text and has no execution/evaluation API.
    assert not hasattr(registry, "execute_prompt")

