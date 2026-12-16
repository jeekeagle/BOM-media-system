from __future__ import annotations

from typing import Any

import pytest

from yxl.media_adapter import (
    MediaConfig,
    MediaConfigurationError,
    MediaContractError,
    TeachingMediaAdapter,
)


class FakeTransport:
    def __init__(self, response: dict[str, Any] | None = None):
        self.response = response if response is not None else {
            "service": "teaching-media", "capabilities": ["courseware", "case_material"]
        }
        self.calls: list[tuple[str, str, float]] = []

    def get_json(self, url: str, *, token: str, timeout: float):
        self.calls.append((url, token, timeout))
        return self.response


def test_default_is_not_configured_and_does_not_connect(monkeypatch):
    for key in ("YXL_MEDIA_BASE_URL", "YXL_MEDIA_API_TOKEN", "YXL_MEDIA_ENABLE_NETWORK"):
        monkeypatch.delenv(key, raising=False)
    adapter = TeachingMediaAdapter()
    result = adapter.status()
    assert result.status == "not_configured"
    assert not result.configured and not result.connected
    assert adapter.probe_capabilities().status == "not_configured"


def test_credentials_without_explicit_opt_in_never_connects():
    transport = FakeTransport()
    adapter = TeachingMediaAdapter(
        MediaConfig("https://media.example", "secret", explicit_opt_in=False), transport=transport
    )
    result = adapter.probe_capabilities()
    assert result.status == "not_configured"
    assert result.configured and not result.connected
    assert transport.calls == []


def test_explicit_opt_in_probes_only_capabilities_endpoint():
    transport = FakeTransport()
    adapter = TeachingMediaAdapter(
        MediaConfig("https://media.example/", "secret", True), transport=transport
    )
    result = adapter.probe_capabilities()
    assert result.status == "available"
    assert result.capabilities == ("courseware", "case_material")
    assert transport.calls == [("https://media.example/v1/capabilities", "secret", 3.0)]
    assert "secret" not in str(result.as_dict())


@pytest.mark.parametrize("config", [
    MediaConfig(base_url="https://host", token=None, explicit_opt_in=True),
    MediaConfig(base_url="http://remote.example", token="t", explicit_opt_in=True),
    MediaConfig(base_url="https://u:p@host", token="t", explicit_opt_in=True),
    MediaConfig(base_url="https://host", token="t", explicit_opt_in=True, capability_path="//evil"),
])
def test_missing_or_unsafe_probe_fields_are_rejected(config):
    transport = FakeTransport()
    with pytest.raises(MediaConfigurationError):
        TeachingMediaAdapter(config, transport=transport).probe_capabilities()
    assert transport.calls == []


@pytest.mark.parametrize("response", [
    {},
    {"service": "media"},
    {"capabilities": []},
    {"service": "media", "capabilities": "courseware"},
    {"service": "media", "capabilities": ["ok", 3]},
])
def test_capability_response_missing_or_invalid_fields_fail_closed(response):
    adapter = TeachingMediaAdapter(
        MediaConfig("https://media.example", "secret", True), transport=FakeTransport(response)
    )
    with pytest.raises(MediaContractError):
        adapter.probe_capabilities()


def test_generation_is_not_implemented_even_when_configured():
    transport = FakeTransport()
    adapter = TeachingMediaAdapter(MediaConfig("https://media.example", "secret", True), transport=transport)
    response = adapter.generate({"topic": "private lesson content"})
    assert response["accepted"] is False
    assert response["status"] == "not_configured"
    assert transport.calls == []


def test_from_env_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("YXL_MEDIA_BASE_URL", "https://media.example")
    monkeypatch.setenv("YXL_MEDIA_API_TOKEN", "secret")
    monkeypatch.setenv("YXL_MEDIA_ENABLE_NETWORK", "no")
    adapter = TeachingMediaAdapter()
    assert adapter.status().status == "not_configured"
