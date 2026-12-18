"""Privacy components of Signal Export Beautifier."""
from __future__ import annotations

from typing import Any
from typing import Dict

from .constants import (
    SENSITIVE_FIELDS,
    SENSITIVE_PATH_HINTS,
)
from .terminal import (
    log,
)


def apply_owner_visibility_policy(data: Dict[str, Any], reveal_owner_details: bool) -> Dict[str, Any]:
    if reveal_owner_details:
        return data
    owner = data.get("ownerProfile") if isinstance(data.get("ownerProfile"), dict) else {}
    owner.update({
        "title": "You",
        "subtitle": "Signal account",
        "username": "",
        "phoneNumber": "",
        "about": "",
        "avatar": "",
    })
    data["ownerProfile"] = owner
    settings = data.get("settingsMeta") if isinstance(data.get("settingsMeta"), dict) else {}
    for key in ("currentAppVersion", "phoneNumber", "version"):
        if key in settings:
            settings[key] = "Hidden"
    data["settingsMeta"] = settings
    export_info = data.get("exportInfo") if isinstance(data.get("exportInfo"), dict) else {}
    if "versionRecords" in export_info:
        export_info["versionRecords"] = []
    data["exportInfo"] = export_info
    log("Owner account details and desktop version were hidden from the archive model.")
    return data


def scrub_sensitive(obj: Any, include_fields: set[str], path: str = "") -> Any:
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            child_path = f"{path}.{k}" if path else k
            sensitive = k in SENSITIVE_FIELDS or child_path in SENSITIVE_PATH_HINTS
            if sensitive and k not in include_fields and child_path not in include_fields:
                out[k] = "[REDACTED]"
            else:
                out[k] = scrub_sensitive(v, include_fields, child_path)
        return out
    if isinstance(obj, list):
        return [scrub_sensitive(v, include_fields, path) for v in obj]
    return obj
