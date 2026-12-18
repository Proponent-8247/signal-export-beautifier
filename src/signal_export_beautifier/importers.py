"""Importers components of Signal Export Beautifier."""
from __future__ import annotations

import json
from collections import Counter
from collections import defaultdict
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from .common import (
    as_str_id,
    find_chat_id,
)
from .constants import (
    EXPORT_SETTING_KEYS,
    KNOWN_TOP_LEVEL,
)
from .models import (
    ParseResult,
)


def collect_export_settings(obj: Any, depth: int = 0, max_depth: int = 8) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in EXPORT_SETTING_KEYS and key not in out:
                out[key] = value
            if isinstance(value, (dict, list)):
                nested = collect_export_settings(value, depth + 1, max_depth)
                for nested_key, nested_value in nested.items():
                    out.setdefault(nested_key, nested_value)
    elif isinstance(obj, list):
        for value in obj:
            nested = collect_export_settings(value, depth + 1, max_depth)
            for nested_key, nested_value in nested.items():
                out.setdefault(nested_key, nested_value)
    return out


def load_json_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": str(exc)}



def get_record_id(record: Any) -> Optional[str]:
    if isinstance(record, dict):
        for key in ("id", "uuid", "aci", "serviceId", "recipientId", "chatId"):
            v = as_str_id(record.get(key))
            if v:
                return v
    return None


def parse_export(input_dir: Path) -> ParseResult:
    metadata = load_json_file(input_dir / "metadata.json")
    main_path = input_dir / "main.jsonl"
    if not main_path.exists():
        raise FileNotFoundError(f"Missing main.jsonl in {input_dir}")

    version_records: List[Any] = []
    account: Optional[Dict[str, Any]] = None
    recipients: Dict[str, Dict[str, Any]] = {}
    sticker_packs: Dict[str, Dict[str, Any]] = {}
    chats: Dict[str, Dict[str, Any]] = {}
    chat_folders: Dict[str, Dict[str, Any]] = {}
    notification_profiles: List[Dict[str, Any]] = []
    global_settings: Dict[str, Any] = {}
    chat_items_by_chat_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    unknown_records: List[Dict[str, Any]] = []
    parse_errors: List[Dict[str, Any]] = []
    top_level_counts: Counter = Counter()
    chat_item_key_counts: Counter = Counter()

    total_lines = 0
    with main_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            total_lines = line_no
            raw = line.rstrip("\n")
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except Exception as exc:
                parse_errors.append({
                    "line": line_no,
                    "error": str(exc),
                    "raw_prefix": raw[:500],
                })
                continue

            if not isinstance(obj, dict):
                unknown_records.append({"line": line_no, "reason": "top-level not object", "record": obj})
                continue

            for setting_key, setting_value in collect_export_settings(obj).items():
                global_settings.setdefault(setting_key, setting_value)
            profile_record = obj.get("notificationProfile")
            if isinstance(profile_record, dict):
                notification_profiles.append(profile_record)

            keys = list(obj.keys())
            matched = [k for k in keys if k in KNOWN_TOP_LEVEL]
            if not matched:
                unknown_records.append({"line": line_no, "reason": "unknown top-level key", "record": obj})
                continue


            if len(matched) != 1 or len(keys) != 1:
                unknown_records.append({"line": line_no, "reason": "non-canonical top-level shape", "record": obj})

            key = matched[0]
            value = obj.get(key)
            top_level_counts[key] += 1

            if key == "version":
                version_records.append(value)
            elif key == "account":
                account = value if isinstance(value, dict) else {"value": value}
            elif key == "recipient":
                if isinstance(value, dict):
                    rid = get_record_id(value) or f"recipient-line-{line_no}"
                    recipients[rid] = value
                else:
                    unknown_records.append({"line": line_no, "reason": "recipient not object", "record": obj})
            elif key == "stickerPack":
                if isinstance(value, dict):
                    sid = get_record_id(value) or f"stickerPack-line-{line_no}"
                    sticker_packs[sid] = value
                else:
                    unknown_records.append({"line": line_no, "reason": "stickerPack not object", "record": obj})
            elif key == "chat":
                if isinstance(value, dict):
                    cid = get_record_id(value) or f"chat-line-{line_no}"
                    chats[cid] = value
                else:
                    unknown_records.append({"line": line_no, "reason": "chat not object", "record": obj})
            elif key == "chatFolder":
                if isinstance(value, dict):
                    fid = get_record_id(value) or f"chatFolder-line-{line_no}"
                    chat_folders[fid] = value
                else:
                    unknown_records.append({"line": line_no, "reason": "chatFolder not object", "record": obj})
            elif key == "notificationProfile":
                if not isinstance(value, dict):
                    unknown_records.append({"line": line_no, "reason": "notificationProfile not object", "record": obj})
            elif key == "chatItem":
                if isinstance(value, dict):
                    chat_item_key_counts.update(value.keys())
                    cid = find_chat_id(value)
                    if not cid:
                        cid = "__unknown_chat__"
                        unknown_records.append({"line": line_no, "reason": "chatItem missing chatId", "record": obj})
                    value.setdefault("_line", line_no)
                    chat_items_by_chat_id[cid].append(value)
                else:
                    unknown_records.append({"line": line_no, "reason": "chatItem not object", "record": obj})

    return ParseResult(
        input_dir=input_dir,
        metadata=metadata,
        version_records=version_records,
        account=account,
        recipients=recipients,
        sticker_packs=sticker_packs,
        chats=chats,
        chat_folders=chat_folders,
        notification_profiles=notification_profiles,
        global_settings=global_settings,
        chat_items_by_chat_id=dict(chat_items_by_chat_id),
        unknown_records=unknown_records,
        parse_errors=parse_errors,
        top_level_counts=top_level_counts,
        chat_item_key_counts=chat_item_key_counts,
        total_lines=total_lines,
    )
