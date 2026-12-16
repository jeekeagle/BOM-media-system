from yxl.platform import create_scenario_workflow, platform_registry


def test_platform_registry_does_not_claim_unconfigured_media_is_live(monkeypatch):
    for name in ("YXL_MEDIA_BASE_URL", "YXL_MEDIA_API_TOKEN", "YXL_MEDIA_ENABLE_NETWORK",
                 "YXL_LLM_URL", "YXL_LLM_MODEL", "YXL_LLM_KEY"):
        monkeypatch.delenv(name, raising=False)
    registry = {item["id"]: item for item in platform_registry()}
    assert registry["theory-experts"]["status"] == "not_configured"
    assert registry["digital-population"]["status"] == "available"
    assert registry["teaching-media"]["status"] == "not_configured"
    assert registry["teaching-media"]["capabilities"] == []


def test_workflow_is_draft_and_labels_simulation_boundary():
    result = create_scenario_workflow("测试定价场景", [{"id": "t1"}])
    assert result["status"] == "draft"
    assert result["basis"]["simulation_performed"] is False
    assert all(step["requires_user_confirmation"] for step in result["next_steps"][:2])
    assert any("模拟数据" in text for text in result["limitations"])
