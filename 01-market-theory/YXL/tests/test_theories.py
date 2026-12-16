from yxl.theories import (
    DISCLAIMER,
    RecommendationResult,
    Theory,
    get_theory,
    list_theories,
    recommend_theories,
)


def test_catalog_has_66_provenanced_unreviewed_entries():
    theories = list_theories(limit=100)
    assert len(theories) == 66
    assert len({item.id for item in theories}) == 66
    assert all(item.status == "catalog_only_unreviewed" for item in theories)
    assert all(item.source.archive == "260617-Agent-市场营销.zip" for item in theories)
    assert all(item.source.member.startswith("prompt/") for item in theories)
    assert all(item.source.evidence for item in theories)


def test_search_by_name_and_category_and_limit():
    found = list_theories(query="前景理论", limit=10)
    assert len(found) == 1
    assert found[0].id == "theory.21"
    assert list_theories(category="待专家归类", limit=3) == list_theories(limit=3)
    assert len(list_theories(limit=2)) == 2
    assert list_theories(query="definitely-not-a-theory") == []


def test_get_theory_and_not_found():
    entry = get_theory("theory.01")
    assert entry is not None
    assert entry.name == "加工流畅性理论"
    assert get_theory("no-such-id") is None


def test_recommendation_is_explicitly_heuristic_and_disclaimed():
    result = recommend_theories("请分析前景理论在产品定价中的应用", limit=3)
    assert isinstance(result, RecommendationResult)
    assert result.method == "deterministic_lexical_heuristic"
    assert result.candidates[0].theory.id == "theory.21"
    assert "词面重合" in result.candidates[0].rationale
    assert result.disclaimer == DISCLAIMER
    assert result.candidates[0].theory.status == "catalog_only_unreviewed"


def test_public_schema_is_strict_and_json_serializable():
    entry = get_theory("theory.02")
    assert entry is not None
    payload = entry.model_dump(mode="json")
    assert Theory.model_validate(payload) == entry
    assert payload["source"]["member"].startswith("prompt/")
    result = recommend_theories("双加工理论")
    assert RecommendationResult.model_validate(result.model_dump(mode="json")) == result
