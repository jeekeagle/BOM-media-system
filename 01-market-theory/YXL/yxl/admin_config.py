"""Persistent operator settings for the marketing expert service."""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import RLock
from typing import Any

from .theories import list_theories

_LOCK = RLock()
_DEFAULTS: dict[str, Any] = {
    "provider": {},
    "features": {
        "single_analysis": True,
        "multi_theory_analysis": True,
        "digital_population_bridge": True,
    },
    "enabled_theory_ids": [],
    "auto_theory_limit": 5,
}


def _path() -> Path:
    return Path(os.getenv("YXL_ADMIN_CONFIG_PATH", "data/system-config.json"))


def load_config() -> dict[str, Any]:
    with _LOCK:
        path = _path()
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        result = {**_DEFAULTS, **saved}
        result["features"] = {**_DEFAULTS["features"], **saved.get("features", {})}
        result["provider"] = {
            "url": os.getenv("YXL_LLM_URL", ""),
            "model": os.getenv("YXL_LLM_MODEL", ""),
            "key": "",
        }
        if "provider" in saved:
            result["provider"]["model"] = saved["provider"].get("model", result["provider"]["model"])
        result["provider"]["key"] = ""
        if "enabled_theory_ids" not in saved:
            result["enabled_theory_ids"] = [item.id for item in list_theories(limit=200)]
        return result


def save_config(value: dict[str, Any]) -> None:
    with _LOCK:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        temporary.replace(path)
