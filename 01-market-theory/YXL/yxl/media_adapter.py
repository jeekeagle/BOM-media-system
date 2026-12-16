from __future__ import annotations

"""安全边界明确的教育教学介质服务适配器（接口草案）。

产品设计文档不是服务实现或 API 契约。本模块默认不联网；只有基地址、令牌、
显式 opt-in 均具备时，capability probe 才会向配置地址发送无业务数据的 GET。
生成能力暂不实现。
"""

from dataclasses import dataclass
import json
import os
from typing import Any, Mapping, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class MediaAdapterError(RuntimeError):
    """Base error for adapter configuration and transport issues."""


class MediaConfigurationError(MediaAdapterError, ValueError):
    """Configuration is incomplete or unsafe."""


class MediaContractError(MediaAdapterError, ValueError):
    """Remote capability response does not satisfy the draft contract."""


@dataclass(frozen=True)
class MediaConfig:
    base_url: str | None = None
    token: str | None = None
    explicit_opt_in: bool = False
    capability_path: str = "/v1/capabilities"
    timeout_seconds: float = 3.0

    @classmethod
    def from_env(cls) -> "MediaConfig":
        """Load configuration. Network access remains disabled absent exact opt-in."""
        base_url = os.getenv("YXL_MEDIA_BASE_URL") or None
        token = os.getenv("YXL_MEDIA_API_TOKEN") or None
        opt_in = os.getenv("YXL_MEDIA_ENABLE_NETWORK", "").strip().lower() in {"1", "true", "yes"}
        return cls(
            base_url=base_url,
            token=token,
            explicit_opt_in=opt_in,
            capability_path=os.getenv("YXL_MEDIA_CAPABILITIES_PATH", "/v1/capabilities"),
        )

    def validate_for_probe(self) -> None:
        if not self.base_url or not self.token:
            raise MediaConfigurationError("YXL_MEDIA_BASE_URL and YXL_MEDIA_API_TOKEN are required")
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise MediaConfigurationError("base_url must be an absolute http(s) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise MediaConfigurationError("base_url must not contain credentials, query, or fragment")
        if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise MediaConfigurationError("non-local service URLs must use HTTPS")
        if not self.capability_path.startswith("/") or self.capability_path.startswith("//"):
            raise MediaConfigurationError("capability_path must be an absolute-path reference")
        if "?" in self.capability_path or "#" in self.capability_path:
            raise MediaConfigurationError("capability_path must not contain query or fragment")
        if not 0 < self.timeout_seconds <= 30:
            raise MediaConfigurationError("timeout_seconds must be in (0, 30]")


class HttpTransport(Protocol):
    def get_json(self, url: str, *, token: str, timeout: float) -> Mapping[str, Any]: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class UrllibTransport:
    """Minimal JSON GET transport. Only invoked by an explicitly opted-in probe."""

    def get_json(self, url: str, *, token: str, timeout: float) -> Mapping[str, Any]:
        request = Request(
            url,
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            method="GET",
        )
        try:
            # Never forward a bearer token through an HTTP redirect to another origin.
            with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
                if response.status != 200:
                    raise MediaAdapterError(f"capability probe returned HTTP {response.status}")
                data = json.loads(response.read(256_001))
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise MediaAdapterError("capability probe failed") from exc
        if not isinstance(data, dict):
            raise MediaContractError("capability response must be a JSON object")
        return data


@dataclass(frozen=True)
class MediaStatus:
    status: str
    configured: bool
    connected: bool
    capabilities: tuple[str, ...] = ()
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "configured": self.configured,
            "connected": self.connected,
            "capabilities": list(self.capabilities),
            "detail": self.detail,
        }


class TeachingMediaConnector(Protocol):
    def status(self) -> MediaStatus: ...
    def probe_capabilities(self) -> MediaStatus: ...
    def generate(self, request: Mapping[str, Any]) -> Mapping[str, Any]: ...


class TeachingMediaAdapter:
    """Connector draft; generation deliberately remains unavailable."""

    def __init__(self, config: MediaConfig | None = None, *, transport: HttpTransport | None = None):
        self.config = config or MediaConfig.from_env()
        self._transport = transport or UrllibTransport()
        self._last_status: MediaStatus | None = None

    def status(self) -> MediaStatus:
        if self._last_status and self._last_status.connected:
            return self._last_status
        configured = bool(self.config.base_url and self.config.token)
        if not configured:
            return MediaStatus("not_configured", False, False, detail="service credentials are not configured")
        if not self.config.explicit_opt_in:
            return MediaStatus("not_configured", True, False, detail="network access requires explicit opt-in")
        return MediaStatus("configured_not_probed", True, False, detail="capabilities have not been probed")

    def probe_capabilities(self) -> MediaStatus:
        """Probe only the explicitly configured capability URL; never submits user content."""
        if not self.config.explicit_opt_in:
            return self.status()
        self.config.validate_for_probe()
        assert self.config.base_url is not None and self.config.token is not None
        base = self.config.base_url.rstrip("/")
        # Path is constrained to a local absolute-path reference; no caller data is appended.
        url = base + self.config.capability_path
        payload = self._transport.get_json(url, token=self.config.token, timeout=self.config.timeout_seconds)
        capabilities = payload.get("capabilities")
        if not isinstance(capabilities, list) or any(not isinstance(item, str) or not item.strip() for item in capabilities):
            raise MediaContractError("capability response requires capabilities: list[str]")
        if "service" not in payload or not isinstance(payload["service"], str) or not payload["service"].strip():
            raise MediaContractError("capability response requires a non-empty service field")
        self._last_status = MediaStatus("available", True, True, tuple(capabilities), "capability probe succeeded")
        return self._last_status

    def generate(self, request: Mapping[str, Any]) -> Mapping[str, Any]:
        """Generation is intentionally disabled until a real API contract is approved."""
        del request
        return {
            "status": "not_configured",
            "accepted": False,
            "reason": "generation is not implemented; product design is not a callable service contract",
        }


def create_media_connector(
    config: MediaConfig | None = None, *, transport: HttpTransport | None = None
) -> TeachingMediaConnector:
    """Factory suitable for dependency injection by a future host integration."""
    return TeachingMediaAdapter(config, transport=transport)


