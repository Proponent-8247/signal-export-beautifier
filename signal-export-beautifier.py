#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import dataclasses
import datetime as _dt
import hashlib
import html
import json
import mimetypes
import os
import re
import shutil
import sys
import time
import traceback
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse, unquote

try:
    import questionary
except Exception:
    questionary = None

APP_NAME = "Signal Export Beautifier"
KNOWN_TOP_LEVEL = {
    "version",
    "account",
    "recipient",
    "stickerPack",
    "chat",
    "chatFolder",
    "chatItem",
    "notificationProfile",
}

SENSITIVE_FIELDS = {
    "profileKey",
    "identityKey",
    "masterKey",
    "packKey",
    "mediaRootBackupKey",
    "svrPin",
    "entropy",
    "key",
    "localKey",
}

SENSITIVE_PATH_HINTS = {
    "usernameLink.entropy",
    "locatorInfo.key",
    "locatorInfo.localKey",
}

TEXT_KEYS = {
    "text",
    "body",
    "message",
    "messageText",
    "displayText",
    "caption",
    "description",
    "note",
    "title",
}

TIMESTAMP_KEYS = [


    "dateSent",
    "dateSentMs",
    "sentAt",
    "sentAtMs",
    "timestamp",
    "timestampMs",
    "serverTimestamp",
    "dateServerSent",
    "dateServerSentMs",
    "receivedAt",
    "receivedAtMs",
    "dateReceived",
    "dateReceivedMs",
    "createdAt",
    "date",
]

DIRECT_PATH_KEYS = {
    "path",
    "localPath",
    "filePath",
    "absolutePath",
    "relativePath",
    "backupPath",
    "exportPath",
}

HASH_KEYS = {
    "plaintextHash",
    "sha256",
    "digest",
    "hash",
    "fileHash",
    "contentHash",
}

MIME_KEYS = {"contentType", "mimeType", "mime", "type"}
SIZE_KEYS = {"size", "sizeBytes", "byteLength", "length"}
FILENAME_KEYS = {"fileName", "filename", "name", "displayName"}

EXPORT_SETTING_KEYS = {
    "version",
    "backupTimeMs",
    "currentAppVersion",
    "bubbleColorPreset",
    "appTheme",
    "linkPreviews",
    "preferContactAvatars",
    "keepMutedChatsArchived",
    "defaultSentMediaQuality",
    "universalExpireTimerSeconds",
    "universalExpireTimer",
    "displayBadgesOnProfile",
    "hasSetMyStoriesPrivacy",
    "storiesDisabled",
    "phoneNumberSharingMode",
    "phoneNumberDiscoverability",
    "notDiscoverableByPhoneNumber",
    "storyViewReceiptsEnabled",
}

OWNER_ABOUT_KEYS = {
    "about",
    "profileAbout",
    "profileAboutText",
    "aboutText",
    "status",
    "bio",
}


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

MEDIA_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"}
MEDIA_VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
MEDIA_AUDIO_EXT = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac", ".weba"}


@dataclasses.dataclass
class BuildOptions:
    input_dir: Path
    output_dir: Path
    selected_chat_ids: Optional[set[str]]
    copy_media: bool
    debug: bool
    include_sensitive_fields: set[str]
    reveal_owner_details: bool
    max_initial_messages: int = 120


@dataclasses.dataclass
class ParseResult:
    input_dir: Path
    metadata: Dict[str, Any]
    version_records: List[Any]
    account: Optional[Dict[str, Any]]
    recipients: Dict[str, Dict[str, Any]]
    sticker_packs: Dict[str, Dict[str, Any]]
    chats: Dict[str, Dict[str, Any]]
    chat_folders: Dict[str, Dict[str, Any]]
    notification_profiles: List[Dict[str, Any]]
    global_settings: Dict[str, Any]
    chat_items_by_chat_id: Dict[str, List[Dict[str, Any]]]
    unknown_records: List[Dict[str, Any]]
    parse_errors: List[Dict[str, Any]]
    top_level_counts: Counter
    chat_item_key_counts: Counter
    total_lines: int


@dataclasses.dataclass
class MediaFile:
    path: Path
    rel_from_input: str
    size: int
    ext: str
    mime: str
    sha256_hex: str
    sha256_b64: str
    sha256_b64url: str


@dataclasses.dataclass
class MediaIndexes:
    files: List[MediaFile]
    by_rel: Dict[str, MediaFile]
    by_name: Dict[str, List[MediaFile]]
    by_size: Dict[int, List[MediaFile]]
    by_hash: Dict[str, MediaFile]


@dataclasses.dataclass
class AttachmentOut:
    id: str
    filename: str
    mime: str
    size: Optional[int]
    kind: str
    src_root: Optional[str]
    src_single: Optional[str]
    broken: bool
    debug_reason: Optional[str] = None


def _stream_supports_color(stream: Any = None) -> bool:
    stream = stream or sys.stdout
    try:
        if not stream.isatty():
            return False
    except Exception:
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return True


def _ansi_wrap(text: str, code: str, stream: Any = None) -> str:
    if not _stream_supports_color(stream):
        return text
    return f"\033[{code}m{text}\033[0m"


_ACTIVE_TERMINAL_PROGRESS: Any = None


def _plain_log(message: str) -> None:
    print(f"{_ansi_wrap('[+]', '1;32')} {message}")


def _plain_eprint(message: str) -> None:
    print(f"{_ansi_wrap('[!]', '1;33', sys.stderr)} {message}", file=sys.stderr)


def log(message: str) -> None:
    progress = globals().get("_ACTIVE_TERMINAL_PROGRESS")
    if progress is not None and getattr(progress, "enabled", False):
        progress.log_line(f"{_ansi_wrap('[+]', '1;32')} {message}")
        return
    _plain_log(message)


def eprint(message: str) -> None:
    progress = globals().get("_ACTIVE_TERMINAL_PROGRESS")
    if progress is not None and getattr(progress, "enabled", False):
        progress.log_line(f"{_ansi_wrap('[!]', '1;33', sys.stderr)} {message}", stream=sys.stderr)
        return
    _plain_eprint(message)


def as_str_id(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (str, int)):
        return str(value)
    return None


def load_json_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": str(exc)}


def unique_slug(raw: str, used: set[str], fallback: str = "chat") -> str:
    raw = raw.strip() or fallback
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", raw).strip(".-_").lower()
    slug = slug[:80] or fallback
    base = slug
    i = 2
    while slug in used:
        slug = f"{base}-{i}"
        i += 1
    used.add(slug)
    return slug


def safe_filename(raw: str, fallback: str = "file") -> str:
    raw = raw.strip() or fallback
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1F]+", "_", raw).strip(" ._")
    return name[:120] or fallback


def short_hash_text(text: str, n: int = 12) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:n]


def normalize_hash(value: str) -> List[str]:
    variants = set()
    s = str(value).strip()
    if not s:
        return []
    variants.add(s)
    variants.add(s.lower())
    variants.add(s.replace("-", "+").replace("_", "/"))

    raw: Optional[bytes] = None
    if re.fullmatch(r"[0-9a-fA-F]{64}", s):
        try:
            raw = bytes.fromhex(s)
        except Exception:
            raw = None
    if raw is None:
        for candidate in [s, s + "=", s + "=="]:
            try:
                raw = base64.b64decode(candidate, validate=False)
                if len(raw) >= 16:
                    break
            except Exception:
                raw = None
    if raw:
        variants.add(raw.hex())
        variants.add(base64.b64encode(raw).decode("ascii"))
        variants.add(base64.urlsafe_b64encode(raw).decode("ascii").rstrip("="))
    return [v for v in variants if v]


def guess_mime(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(str(path))
    if guessed:
        return guessed
    try:
        with path.open("rb") as f:
            head = f.read(16)
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if head.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
            return "image/gif"
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return "image/webp"
        if head[4:8] == b"ftyp":
            return "video/mp4"
        if head.startswith(b"ID3"):
            return "audio/mpeg"
        if head.startswith(b"OggS"):
            return "audio/ogg"
    except Exception:
        pass
    return "application/octet-stream"


def media_kind(mime: str, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if mime.startswith("image/") or ext in MEDIA_IMAGE_EXT:
        return "image"
    if mime.startswith("video/") or ext in MEDIA_VIDEO_EXT:
        return "video"
    if mime.startswith("audio/") or ext in MEDIA_AUDIO_EXT:
        return "audio"
    return "file"


def iter_files(root: Path) -> Iterable[Path]:
    for p in root.rglob("*"):
        if p.is_file():
            yield p


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_media_indexes(input_dir: Path) -> MediaIndexes:
    files_root = input_dir / "files"
    targets = list(iter_files(files_root)) if files_root.exists() else []
    out_files: List[MediaFile] = []
    by_rel: Dict[str, MediaFile] = {}
    by_name: Dict[str, List[MediaFile]] = defaultdict(list)
    by_size: Dict[int, List[MediaFile]] = defaultdict(list)
    by_hash: Dict[str, MediaFile] = {}

    for p in targets:
        try:
            stat = p.stat()
            digest_hex = sha256_file(p)
            raw = bytes.fromhex(digest_hex)
            mf = MediaFile(
                path=p,
                rel_from_input=p.relative_to(input_dir).as_posix(),
                size=stat.st_size,
                ext=p.suffix.lower(),
                mime=guess_mime(p),
                sha256_hex=digest_hex,
                sha256_b64=base64.b64encode(raw).decode("ascii"),
                sha256_b64url=base64.urlsafe_b64encode(raw).decode("ascii").rstrip("="),
            )
            out_files.append(mf)
            by_rel[mf.rel_from_input] = mf
            by_rel[p.relative_to(files_root).as_posix()] = mf
            by_name[p.name].append(mf)
            by_size[mf.size].append(mf)
            by_hash[mf.sha256_hex] = mf
            by_hash[mf.sha256_b64] = mf
            by_hash[mf.sha256_b64url] = mf
        except Exception as exc:
            eprint(f"Skipping unreadable media file {p}: {exc}")

    return MediaIndexes(
        files=out_files,
        by_rel=dict(by_rel),
        by_name=dict(by_name),
        by_size=dict(by_size),
        by_hash=dict(by_hash),
    )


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


def find_chat_id(item: Dict[str, Any]) -> Optional[str]:
    for key in ("chatId", "chat_id"):
        v = as_str_id(item.get(key))
        if v:
            return v

    found = find_first_key(item, {"chatId", "chat_id"})
    return as_str_id(found)


def find_first_key(obj: Any, keys: set[str], depth: int = 0) -> Any:
    if depth > 8:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys:
                return v
        for v in obj.values():
            r = find_first_key(v, keys, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_first_key(v, keys, depth + 1)
            if r is not None:
                return r
    return None


def find_all_dicts_with_keys(obj: Any, wanted_keys: set[str], depth: int = 0) -> Iterable[Dict[str, Any]]:
    if depth > 12:
        return
    if isinstance(obj, dict):
        if any(k in wanted_keys for k in obj.keys()):
            yield obj
        for v in obj.values():
            yield from find_all_dicts_with_keys(v, wanted_keys, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from find_all_dicts_with_keys(v, wanted_keys, depth + 1)


def collect_key_values(obj: Any, keys: set[str], depth: int = 0) -> List[Any]:
    values: List[Any] = []
    if depth > 12:
        return values
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys:
                values.append(v)
            values.extend(collect_key_values(v, keys, depth + 1))
    elif isinstance(obj, list):
        for v in obj:
            values.extend(collect_key_values(v, keys, depth + 1))
    return values


def parse_ts(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        n = int(value)
        if n <= 0:
            return None

        if n > 10**17:
            return n // 1_000_000_000
        if n > 10**14:
            return n // 1_000_000
        if n > 10**11:
            return n // 1000
        if n > 10**8:
            return n
        return None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if re.fullmatch(r"\d+(\.\d+)?", s):
            try:
                return parse_ts(float(s))
            except Exception:
                return None
        try:
            s2 = s.replace("Z", "+00:00")
            dt = _dt.datetime.fromisoformat(s2)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_dt.timezone.utc)
            return int(dt.timestamp())
        except Exception:
            return None
    return None


def extract_timestamp(obj: Any) -> Optional[int]:
    for key in TIMESTAMP_KEYS:
        v = find_first_key(obj, {key})
        ts = parse_ts(v)
        if ts:
            return ts
    return None


def dt_from_ts(ts: Optional[int]) -> _dt.datetime:
    if not ts:
        return _dt.datetime.fromtimestamp(0, tz=_dt.timezone.utc)
    try:
        return _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc)
    except Exception:
        return _dt.datetime.fromtimestamp(0, tz=_dt.timezone.utc)


def date_sep(ts: Optional[int]) -> str:
    if not ts:
        return "N/A"
    dt = dt_from_ts(ts)


    return f"{dt.strftime('%a, %b')} {dt.day}"


def date_full(ts: Optional[int]) -> str:
    if not ts:
        return "N/A"
    dt = dt_from_ts(ts)
    return f"{dt.strftime('%B')} {dt.day}, {dt.year}"


def date_full_from_dt(dt: _dt.datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    dt = dt.astimezone(_dt.timezone.utc)
    return f"{dt.strftime('%B')} {dt.day}, {dt.year}"


def time_short(ts: Optional[int]) -> str:
    if not ts:
        return "N/A"
    try:
        return dt_from_ts(ts).strftime("%-I:%M %p")
    except ValueError:
        return dt_from_ts(ts).strftime("%I:%M %p").lstrip("0")


def sidebar_date(ts: Optional[int]) -> str:
    if not ts:
        return "N/A"
    try:
        return dt_from_ts(ts).strftime("%b %-d")
    except ValueError:
        return dt_from_ts(ts).strftime("%b %d").replace(" 0", " ")


def extract_direction(item: Dict[str, Any]) -> str:
    raw = item.get("direction") or find_first_key(item, {"direction"})
    if isinstance(raw, str):
        s = raw.lower()
        if "out" in s:
            return "outgoing"
        if "in" in s:
            return "incoming"
        if "less" in s:
            return "directionless"

    outgoing = item.get("outgoing")
    incoming = item.get("incoming")

    if outgoing is not None and incoming is None:
        return "outgoing"
    if incoming is not None and outgoing is None:
        return "incoming"
    if outgoing is True:
        return "outgoing"
    if incoming is True:
        return "incoming"

    if isinstance(find_first_key(item, {"outgoing"}), (dict, list)):
        return "outgoing"
    if isinstance(find_first_key(item, {"incoming"}), (dict, list)):
        return "incoming"

    return "directionless"


def extract_outgoing_send_status(item: Dict[str, Any]) -> str:
    if extract_direction(item) != "outgoing":
        return ""

    outgoing = item.get("outgoing")
    if not isinstance(outgoing, dict):
        found = find_first_key(item, {"outgoing"})
        outgoing = found if isinstance(found, dict) else None
    if not isinstance(outgoing, dict):
        return ""

    send_status = outgoing.get("sendStatus")
    entries: List[Any]
    if isinstance(send_status, list):
        entries = send_status
    elif isinstance(send_status, dict):
        entries = [send_status]
    else:
        entries = list(find_all_dicts_with_keys(outgoing, {"sent", "delivered", "read"}))

    best = ""
    rank = {"sent": 1, "delivered": 2, "read": 3}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        keys = {str(k).lower() for k in flatten_keys(entry, depth=0)}
        for status in ("read", "delivered", "sent"):
            if status in keys and rank[status] > rank.get(best, 0):
                best = status
    return best


def outgoing_send_status_entries(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    if extract_direction(item) != "outgoing":
        return []
    outgoing = item.get("outgoing")
    if not isinstance(outgoing, dict):
        found = find_first_key(item, {"outgoing"})
        outgoing = found if isinstance(found, dict) else None
    if not isinstance(outgoing, dict):
        return []
    raw = outgoing.get("sendStatus")
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, dict):
        entries = [raw]
    else:
        entries = []
    out: List[Dict[str, Any]] = []
    for entry in entries[:50]:
        if not isinstance(entry, dict):
            continue
        status = ""
        keys = {str(k).lower() for k in flatten_keys(entry, depth=0)}
        for candidate in ("read", "delivered", "sent"):
            if candidate in keys:
                status = candidate
                break
        out.append({
            "recipientId": as_str_id(entry.get("recipientId")) or as_str_id(find_first_key(entry, {"recipientId"})) or "",
            "status": status,
            "timestamp": parse_ts(entry.get("timestamp")) or parse_ts(find_first_key(entry, {"timestamp"})) or 0,
        })
    return out


def message_timestamp_metadata(item: Dict[str, Any]) -> Dict[str, int]:
    wanted = (
        "dateSent",
        "dateReceived",
        "dateServerSent",
        "serverTimestamp",
        "timestamp",
        "receivedAt",
        "sentAt",
        "createdAt",
    )
    out: Dict[str, int] = {}
    for key in wanted:
        value = item.get(key)
        ts = parse_ts(value)
        if not ts:
            found = find_first_key(item, {key})
            ts = parse_ts(found)
        if ts:
            out[key] = int(ts)
    return out

def clean_text(s: Any) -> str:
    if not isinstance(s, str):
        return ""
    s = s.replace("\x00", "")
    s = re.sub(r"\r\n?", "\n", s)

    return s.strip()


def extract_text_candidates(obj: Any, depth: int = 0) -> List[str]:
    out: List[str] = []
    if depth > 10:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in TEXT_KEYS and isinstance(v, str):
                t = clean_text(v)
                if t and not looks_like_hash_or_path(t):
                    out.append(t)
            elif isinstance(v, (dict, list)):
                out.extend(extract_text_candidates(v, depth + 1))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(extract_text_candidates(v, depth + 1))
    return out


def looks_like_domain_or_url(value: str) -> bool:
    s = value.strip()
    if not s or any(ch.isspace() for ch in s):
        return False
    return bool(re.fullmatch(
        r"(?:(?:https?|ftp)://)?(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?::\d{2,5})?(?:[/?#][^\s]*)?",
        s,
        flags=re.IGNORECASE,
    ))


URL_TRAILING_PUNCTUATION = ".,!?;:)]}>'\"”’"
URL_TEXT_RE = re.compile(
    r"(?:(?:https?://|www\.)[^\s<>\"']+)",
    flags=re.IGNORECASE,
)
URL_VALUE_KEYS = {"url", "href", "link", "canonicalUrl", "previewUrl"}
URL_TITLE_KEYS = {"title", "urlTitle", "previewTitle", "siteTitle"}


def clean_url_candidate(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    s = value.strip().strip(URL_TRAILING_PUNCTUATION)
    if not s or len(s) > 2048:
        return ""
    if not looks_like_domain_or_url(s):
        return ""
    if not re.match(r"^[a-z][a-z0-9+.-]*://", s, flags=re.IGNORECASE):
        s = "https://" + s
    parsed = urlparse(s)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return s


def link_site_from_url(url: str) -> str:
    try:
        parsed = urlparse(url)
    except Exception:
        return ""
    return (parsed.netloc or "").strip().lower()


def display_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
    except Exception:
        return raw
    host = parsed.netloc or ""
    path = parsed.path or ""
    query = f"?{parsed.query}" if parsed.query else ""
    frag = f"#{parsed.fragment}" if parsed.fragment else ""
    return f"{host}{path}{query}{frag}".strip("/") or raw


def extract_urls_from_text(text: str) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for match in URL_TEXT_RE.finditer(text or ""):
        url = clean_url_candidate(match.group(0))
        if not url:
            continue
        key = url.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(url)
    return out


def collect_link_preview_titles(obj: Any, depth: int = 0, max_depth: int = 10) -> Dict[str, str]:
    if depth > max_depth:
        return {}
    found: Dict[str, str] = {}
    if isinstance(obj, dict):
        url_values: List[str] = []
        title_values: List[str] = []
        for key, value in obj.items():
            if key in URL_VALUE_KEYS and isinstance(value, str):
                url = clean_url_candidate(value)
                if url:
                    url_values.append(url)
            if key in URL_TITLE_KEYS and isinstance(value, str):
                title = clean_text(value)
                if title and not looks_like_hash_or_path(title):
                    title_values.append(title)
        if url_values and title_values:
            title = title_values[0]
            for url in url_values:
                found[url.lower()] = title
        for value in obj.values():
            if isinstance(value, (dict, list)):
                found.update(collect_link_preview_titles(value, depth + 1, max_depth))
    elif isinstance(obj, list):
        for value in obj:
            found.update(collect_link_preview_titles(value, depth + 1, max_depth))
    return found


def extract_links_for_message(item: Dict[str, Any], text: str, attachments: Optional[Sequence[Dict[str, Any]]] = None) -> List[Dict[str, str]]:
    if attachments:
        return []
    clean = clean_text(text)
    if not clean or "\n" in clean:
        return []
    urls = extract_urls_from_text(clean)
    if len(urls) != 1:
        return []
    only = clean_url_candidate(clean)
    if not only or only.lower() != urls[0].lower():
        return []
    titles = collect_link_preview_titles(item)
    url = urls[0]
    site = link_site_from_url(url)
    title = titles.get(url.lower()) or ""
    return [{
        "url": url,
        "displayUrl": url,
        "site": site,
        "title": title,
    }]


def looks_like_hash_or_path(s: str) -> bool:
    if len(s) > 1200:
        return False
    if looks_like_domain_or_url(s):
        return False
    if re.fullmatch(r"[A-Za-z0-9+/=_-]{32,}", s):
        return True

    stripped = s.strip()

    if "\n" in stripped:
        return False
    if re.match(r"^(?:[A-Za-z]:[\\/]|/|\./|\.\./|~/)", stripped):
        return True
    if "\\" in stripped and len(stripped) < 260:
        return True

    if "/" in stripped and len(stripped) < 260:
        first_segment = stripped.split("/", 1)[0].lower()
        if first_segment in {"files", "file", "media", "attachments", "attachment", "avatars", "stickers", "thumbnails"}:
            return True
        suffix = Path(stripped.split("?", 1)[0].split("#", 1)[0]).suffix.lower()
        if suffix in MEDIA_IMAGE_EXT | MEDIA_VIDEO_EXT | MEDIA_AUDIO_EXT | {".pdf", ".txt", ".json", ".jsonl", ".vcf", ".csv", ".zip"}:
            return True
    return False


def first_clean_path_text(obj: Any, path: Sequence[str]) -> str:
    cur = obj
    for part in path:
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(part)
    return clean_text(cur)


def extract_primary_message_text(item: Dict[str, Any]) -> str:
    preferred_paths = (
        ("standardMessage", "text", "body"),
        ("standardMessage", "body"),
        ("message", "text", "body"),
        ("message", "body"),
        ("text", "body"),
        ("body",),
    )
    for path in preferred_paths:
        text = first_clean_path_text(item, path)
        if text and not looks_like_hash_or_path(text):
            return text
    return ""


def choose_message_text(item: Dict[str, Any]) -> str:
    primary = extract_primary_message_text(item)
    if primary:
        return primary
    candidates = extract_text_candidates(item)
    if not candidates:
        flat_keys = " ".join(map(str, flatten_keys(item))).lower()
        if "remotedeletedmessage" in flat_keys or "deletedmessage" in flat_keys:
            return "Message deleted"
        if "expirationtimerchange" in flat_keys or "groupexpirationtimerupdate" in flat_keys:
            return "Disappearing message timer changed"
        if "unsupported" in flat_keys:
            return "Unsupported message"
        return ""

    scored: List[Tuple[int, str]] = []
    for c in candidates:
        score = len(c)
        if "\n" in c:
            score += 40
        scored.append((score, c))
    scored.sort(reverse=True, key=lambda x: x[0])

    return scored[0][1]


SUPPORTED_BODY_RANGE_STYLES = {"BOLD", "ITALIC", "STRIKETHROUGH", "SPOILER", "MONOSPACE"}


def primary_text_object(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    preferred_paths = (
        ("standardMessage", "text"),
        ("message", "text"),
        ("text",),
    )
    for path in preferred_paths:
        cur: Any = item
        for part in path:
            if not isinstance(cur, dict):
                cur = None
                break
            cur = cur.get(part)
        if isinstance(cur, dict) and isinstance(cur.get("body"), str):
            return cur
    found = find_first_key(item, {"text"})
    if isinstance(found, dict) and isinstance(found.get("body"), str):
        return found
    return None


def extract_body_ranges(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    text_obj = primary_text_object(item)
    if not isinstance(text_obj, dict):
        return []
    ranges = text_obj.get("bodyRanges")
    if not isinstance(ranges, list):
        ranges = text_obj.get("bodyRange")
    if not isinstance(ranges, list):
        return []
    out: List[Dict[str, Any]] = []
    for entry in ranges[:300]:
        if not isinstance(entry, dict):
            continue
        start = value_as_int(entry.get("start"))
        length = value_as_int(entry.get("length"))
        style = str(entry.get("style") or entry.get("type") or "").strip().upper()
        if start is None:
            start = 0
        if length is None or length <= 0 or start < 0 or style not in SUPPORTED_BODY_RANGE_STYLES:
            continue
        out.append({"start": int(start), "length": int(length), "style": style})
    return out


def flatten_keys(obj: Any, depth: int = 0) -> List[str]:
    if depth > 8:
        return []
    keys: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.append(k)
            keys.extend(flatten_keys(v, depth + 1))
    elif isinstance(obj, list):
        for v in obj:
            keys.extend(flatten_keys(v, depth + 1))
    return keys


def detect_item_kind(item: Dict[str, Any]) -> str:
    keys = {k.lower() for k in flatten_keys(item)}
    joined = " ".join(keys)
    if extract_expiration_timer_change(item) is not None:
        return "autodelete"
    if extract_group_change_update_entries(item):
        return "group_update"
    if extract_group_creation_update(item) is not None:
        return "group_creation"
    if is_identity_verified_update(item):
        return "safety_verified"
    if is_message_request_accepted_update(item):
        return "message_request_accepted"
    if is_block_status_update(item):
        return "block_status"
    if is_start_chat_update(item):
        return "start_chat"
    if is_pin_message_update(item):
        return "pin_message"
    if is_profile_change_update(item):
        return "profile_change"
    if "call" in joined:
        return "call"
    if "remotedeletedmessage" in joined or "deleted" in joined:
        return "deleted"
    if "sticker" in joined:
        return "sticker"
    if "payment" in joined:
        return "system"
    if "unsupported" in joined:
        return "unsupported"
    return "message"


RECIPIENT_MATCH_KEYS = {
    "id",
    "uuid",
    "aci",
    "pni",
    "serviceId",
    "recipientId",
    "recipient_id",
    "threadRecipientId",
    "conversationId",
    "phoneNumber",
    "e164",
    "number",
}

CHAT_RECIPIENT_KEYS = {
    "recipientId",
    "recipient_id",
    "threadRecipientId",
    "conversationId",
    "serviceId",
    "aci",
    "pni",
    "e164",
    "phoneNumber",
}

MESSAGE_PARTICIPANT_KEYS = {
    "authorId",
    "senderId",
    "sourceId",
    "sourceServiceId",
    "sourceUuid",
    "fromId",
    "from",
    "recipientId",
    "destinationId",
    "destinationServiceId",
    "toId",
    "to",
    "aci",
    "pni",
    "serviceId",
    "phoneNumber",
    "e164",
}

GROUP_TITLE_KEYS = {
    "title",
    "name",
    "displayName",
    "groupName",
}

NICKNAME_KEYS = {
    "nickname",
    "nicknameName",
    "nicknameDisplayName",
    "nicknameGivenName",
    "nicknameFamilyName",
    "localName",
    "customName",
    "alias",
}

CONTACT_NAME_KEYS = {
    "name",
    "displayName",
    "contactName",
    "systemName",
    "systemDisplayName",
    "systemNickname",
    "systemGivenName",
    "systemFamilyName",
    "givenName",
    "familyName",
    "firstName",
    "lastName",
}

PROFILE_NAME_KEYS = {
    "profileName",
    "profileDisplayName",
    "profileGivenName",
    "profileFamilyName",
}

USERNAME_KEYS = {
    "username",
    "usernameLink",
    "usernameLinkHandle",
}

PHONE_NAME_KEYS = {
    "phoneNumber",
    "e164",
    "number",
}

NAME_PART_PAIRS = (
    ("nicknameGivenName", "nicknameFamilyName"),
    ("systemGivenName", "systemFamilyName"),
    ("contactGivenName", "contactFamilyName"),
    ("profileGivenName", "profileFamilyName"),
    ("givenName", "familyName"),
    ("firstName", "lastName"),
)

NICKNAME_PART_PAIRS = (
    ("given", "family"),
    ("givenName", "familyName"),
    ("firstName", "lastName"),
    ("nicknameGivenName", "nicknameFamilyName"),
)

NICKNAME_VALUE_KEYS = {
    "nickname",
    "name",
    "displayName",
    "value",
    "given",
    "family",
    "givenName",
    "familyName",
    "firstName",
    "lastName",
}


AVATAR_COLOR_PALETTE: Dict[str, Tuple[str, str]] = {
    "A100": ("#e3e3fe", "#3838f5"),
    "A110": ("#dde7fc", "#1251d3"),
    "A120": ("#d8e8f0", "#086da0"),
    "A130": ("#cde4cd", "#067906"),
    "A140": ("#eae0fd", "#661aff"),
    "A150": ("#f5e3fe", "#9f00f0"),
    "A160": ("#f6d8ec", "#b8057c"),
    "A170": ("#f5d7d7", "#be0404"),
    "A180": ("#fef5d0", "#836b01"),
    "A190": ("#eae6d5", "#7d6f40"),
    "A200": ("#d2d2dc", "#4f4f6d"),
    "A210": ("#d7d7d9", "#5c5c5c"),
}
SUPPORTED_AVATAR_COLOR_KEYS = frozenset(AVATAR_COLOR_PALETTE.keys())
DEFAULT_AVATAR_COLOR_KEY = "A200"
DEFAULT_AVATAR_COLORS: Tuple[str, str] = AVATAR_COLOR_PALETTE[DEFAULT_AVATAR_COLOR_KEY]

NOTE_TO_SELF_TITLE = "Note to Self"
RESOURCE_IMAGES_ROOT = "resources/images"
RESOURCE_ICONS_ROOT = f"{RESOURCE_IMAGES_ROOT}/icons"
RESOURCE_AVATARS_ROOT = f"{RESOURCE_IMAGES_ROOT}/avatars"
NOTE_TO_SELF_AVATAR_DATA_URL = f"{RESOURCE_AVATARS_ROOT}/note-to-self.png"
GROUP_AVATAR_FILENAME_TEMPLATE = "default-group-{color_key}.png"


def normalize_match_values(value: Any) -> List[str]:
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        raw = str(int(value))
    elif isinstance(value, str):
        raw = value.strip()
    else:
        return []
    if not raw:
        return []

    variants = {raw}
    lower = raw.lower()
    variants.add(lower)

    digits = re.sub(r"\D+", "", raw)
    if digits and len(digits) >= 7:
        variants.add(digits)
        variants.add("+" + digits)

    if re.fullmatch(r"[0-9a-fA-F-]{32,40}", raw):
        variants.add(raw.lower())

    return [v for v in variants if v]


def collect_strings_for_keys(obj: Any, keys: set[str], depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys:
                if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                    out.append(str(v))
                elif isinstance(v, dict):

                    nested_id = get_record_id(v)
                    if nested_id:
                        out.append(nested_id)
            if isinstance(v, (dict, list)):
                out.extend(collect_strings_for_keys(v, keys, depth + 1, max_depth))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_strings_for_keys(v, keys, depth + 1, max_depth))
    return out


def build_recipient_lookup(recipients: Dict[str, Dict[str, Any]]) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    lookup: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for rid, recipient in recipients.items():
        raw_values: List[Any] = [rid]
        raw_values.extend(collect_strings_for_keys(recipient, RECIPIENT_MATCH_KEYS, max_depth=6))
        for raw in raw_values:
            for key in normalize_match_values(raw):
                lookup.setdefault(key, (rid, recipient))
    return lookup


def account_match_values(account: Optional[Dict[str, Any]]) -> set[str]:
    values: set[str] = set()
    if not isinstance(account, dict):
        return values
    for raw in collect_strings_for_keys(account, RECIPIENT_MATCH_KEYS | MESSAGE_PARTICIPANT_KEYS, max_depth=6):
        values.update(normalize_match_values(raw))
    return values


def own_match_values(account: Optional[Dict[str, Any]], recipients: Dict[str, Dict[str, Any]]) -> set[str]:
    values = account_match_values(account)
    for rid, recipient in recipients.items():
        if not is_self_recipient(recipient):
            continue
        raw_values: List[Any] = [rid]
        raw_values.extend(collect_strings_for_keys(recipient, RECIPIENT_MATCH_KEYS | MESSAGE_PARTICIPANT_KEYS, max_depth=6))
        for raw in raw_values:
            values.update(normalize_match_values(raw))
    return values


def value_matches_any(raw: Any, values: set[str]) -> bool:
    if raw is None or not values:
        return False
    return any(v in values for v in normalize_match_values(raw))


def chat_to_recipient_id(chat: Dict[str, Any]) -> Optional[str]:
    for key in ("recipientId", "recipient_id", "threadRecipientId", "conversationId"):
        v = as_str_id(chat.get(key))
        if v:
            return v
    return as_str_id(find_first_key(chat, {"recipientId", "recipient_id", "threadRecipientId", "conversationId"}))


def candidate_chat_recipient_values(chat_id: str, chat: Dict[str, Any]) -> List[str]:
    values: List[str] = [chat_id]
    direct = chat_to_recipient_id(chat)
    if direct:
        values.append(direct)

    for key in CHAT_RECIPIENT_KEYS:
        v = chat.get(key)
        if isinstance(v, (str, int)) and not isinstance(v, bool):
            values.append(str(v))
        elif isinstance(v, dict):
            nested_id = get_record_id(v)
            if nested_id:
                values.append(nested_id)

    values.extend(collect_strings_for_keys(chat, CHAT_RECIPIENT_KEYS, max_depth=5))

    deduped: List[str] = []
    seen: set[str] = set()
    for value in values:
        for norm_value in normalize_match_values(value):
            if norm_value not in seen:
                seen.add(norm_value)
                deduped.append(norm_value)
    return deduped


def resolve_chat_recipient(
    chat_id: str,
    chat: Dict[str, Any],
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    raw_items: Optional[List[Dict[str, Any]]] = None,
    own_values: Optional[set[str]] = None,
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    for value in candidate_chat_recipient_values(chat_id, chat):
        hit = recipient_lookup.get(value)
        if hit:
            return hit

    if raw_items:
        own_values = own_values or set()
        counts: Counter = Counter()
        for item in raw_items[:300] + raw_items[-300:]:
            for raw in collect_strings_for_keys(item, MESSAGE_PARTICIPANT_KEYS, max_depth=5):
                for value in normalize_match_values(raw):
                    if value in own_values:
                        continue
                    if value in recipient_lookup:
                        counts[value] += 1
        if counts:
            value, _count = counts.most_common(1)[0]
            return recipient_lookup[value]

    return None, None


def looks_like_opaque_identifier(value: str) -> bool:
    s = value.strip()
    if not s:
        return True
    if looks_like_hash_or_path(s):
        return True
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", s):
        return True
    if re.fullmatch(r"[0-9a-fA-F]{24,}", s):
        return True
    if re.fullmatch(r"[A-Za-z0-9_-]{32,}", s):
        return True
    return False


def clean_display_name_candidate(value: Any, allow_phone: bool = False) -> str:
    if not isinstance(value, str):
        return ""
    s = clean_text(value)
    s = re.sub(r"\s+", " ", s).strip()
    if not s or len(s) > 160:
        return ""

    low = s.lower()
    if low in {"unknown", "none", "null", "n/a", "deleted account"}:
        return ""
    if re.fullmatch(r"chat\s+\d+", s, flags=re.IGNORECASE):
        return ""
    if re.fullmatch(r"\d+", s):
        return ""
    if looks_like_opaque_identifier(s):
        return ""

    if allow_phone:
        digits = re.sub(r"\D+", "", s)
        if digits and len(digits) >= 7:
            return s

    if re.fullmatch(r"\+?[\d\s().-]{7,}", s):
        return ""
    return s


def collect_joined_name_pairs(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for left_key, right_key in NAME_PART_PAIRS:
            left = clean_display_name_candidate(obj.get(left_key))
            right = clean_display_name_candidate(obj.get(right_key))
            full = " ".join(part for part in (left, right) if part).strip()
            if full:
                out.append(full)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                out.extend(collect_joined_name_pairs(v, depth + 1, max_depth))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_joined_name_pairs(v, depth + 1, max_depth))
    return out


def collect_signal_nickname_candidates(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out

    if isinstance(obj, dict):
        for k, v in obj.items():
            key_l = str(k).lower()
            if key_l == "nickname":
                if isinstance(v, str):
                    cleaned = clean_display_name_candidate(v)
                    if cleaned:
                        out.append(cleaned)
                elif isinstance(v, dict):

                    for left_key, right_key in NICKNAME_PART_PAIRS:
                        left = clean_display_name_candidate(v.get(left_key))
                        right = clean_display_name_candidate(v.get(right_key))
                        full = " ".join(part for part in (left, right) if part).strip()
                        if full:
                            out.append(full)

                    for value_key in ("displayName", "name", "value"):
                        cleaned = clean_display_name_candidate(v.get(value_key))
                        if cleaned:
                            out.append(cleaned)
                elif isinstance(v, list):
                    out.extend(collect_signal_nickname_candidates(v, depth + 1, max_depth))

            if k in {"nicknameName", "nicknameDisplayName", "localName", "customName", "alias"}:
                cleaned = clean_display_name_candidate(v)
                if cleaned:
                    out.append(cleaned)

            if isinstance(v, (dict, list)):
                out.extend(collect_signal_nickname_candidates(v, depth + 1, max_depth))

    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_signal_nickname_candidates(v, depth + 1, max_depth))

    return dedupe_preserve_order(out)


def collect_contact_notes(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "note":
                cleaned = clean_text(v) if isinstance(v, str) else ""
                cleaned = re.sub(r"\s+", " ", cleaned).strip()
                if cleaned:
                    out.append(cleaned[:500])
            if isinstance(v, (dict, list)):
                out.extend(collect_contact_notes(v, depth + 1, max_depth))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_contact_notes(v, depth + 1, max_depth))
    return dedupe_preserve_order(out)


def first_contact_note(recipient: Optional[Dict[str, Any]], chat: Optional[Dict[str, Any]]) -> str:
    for obj in (recipient, chat):
        notes = collect_contact_notes(obj)
        if notes:
            return notes[0]
    return ""


def collect_name_candidates(obj: Optional[Dict[str, Any]], keys: set[str], allow_phone: bool = False) -> List[str]:
    if not isinstance(obj, dict):
        return []
    out: List[str] = []
    for raw in collect_strings_for_keys(obj, keys, max_depth=8):
        cleaned = clean_display_name_candidate(raw, allow_phone=allow_phone)
        if cleaned:
            out.append(cleaned)
    return out


def dedupe_preserve_order(values: Sequence[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def group_title_candidates(*objects: Optional[Dict[str, Any]]) -> List[str]:
    candidates: List[str] = []
    for obj in objects:
        if not isinstance(obj, dict):
            continue

        has_group_marker = is_group_record(obj) or any(str(k).lower().startswith("group") for k in obj.keys())

        if has_group_marker:
            for key in ("title", "name", "displayName", "groupName"):
                cleaned = clean_display_name_candidate(obj.get(key))
                if cleaned:
                    candidates.append(cleaned)

        for nested_key in ("group", "groupV2", "groupInfo", "groupContext", "conversation"):
            nested = obj.get(nested_key)
            if isinstance(nested, dict):
                candidates.extend(collect_name_candidates(nested, GROUP_TITLE_KEYS))

    return dedupe_preserve_order(candidates)


def is_self_recipient(recipient: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(recipient, dict):
        return False
    self_value = recipient.get("self")
    return self_value is True or isinstance(self_value, dict)


def is_group_record(obj: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(obj, dict):
        return False
    for key in ("group", "groupV2", "groupInfo", "groupContext"):
        value = obj.get(key)
        if isinstance(value, dict):
            return True
    return False


def is_group_chat_record(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
) -> bool:
    return is_group_record(recipient) or is_group_record(chat) or bool(group_title_candidates(recipient, chat))


def first_group_snapshot(*objects: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        for key in ("group", "groupV2", "groupInfo", "groupContext"):
            group = obj.get(key)
            if not isinstance(group, dict):
                continue
            snapshot = group.get("snapshot")
            if isinstance(snapshot, dict):
                return snapshot
            return group
    return {}


def group_member_counts(*objects: Optional[Dict[str, Any]]) -> Tuple[int, int]:
    snapshot = first_group_snapshot(*objects)
    members = snapshot.get("members") if isinstance(snapshot, dict) else None
    if not isinstance(members, list):
        return 0, 0
    total = 0
    admins = 0
    for member in members:
        if not isinstance(member, dict):
            continue
        total += 1
        role = str(member.get("role") or "").strip().upper()
        if role in {"ADMINISTRATOR", "ADMIN", "OWNER"}:
            admins += 1
    return total, admins


def group_description_text(*objects: Optional[Dict[str, Any]]) -> str:
    snapshot = first_group_snapshot(*objects)
    if not isinstance(snapshot, dict):
        return ""

    def clean_description_value(value: Any) -> str:
        if isinstance(value, str):
            cleaned = clean_text(value)
            return "" if looks_like_opaque_identifier(cleaned) else cleaned
        if isinstance(value, dict):
            for key in ("descriptionText", "groupDescriptionText", "description", "text", "body", "value", "displayText"):
                cleaned = clean_description_value(value.get(key))
                if cleaned:
                    return cleaned
        return ""

    for key in ("description", "groupDescription", "about", "note"):
        cleaned = clean_description_value(snapshot.get(key))
        if cleaned:
            return cleaned
    return ""

def group_announcements_only(*objects: Optional[Dict[str, Any]]) -> bool:
    snapshot = first_group_snapshot(*objects)
    if not isinstance(snapshot, dict):
        return False
    value = find_first_key(snapshot, {"announcementsOnly", "announcementOnly", "isAnnouncementOnly"})
    parsed = bool_or_none(value)
    return bool(parsed) if parsed is not None else False


def member_primary_id(member: Dict[str, Any]) -> str:
    return first_scalar_from_keys(member, ("userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "uuid", "phoneNumber", "e164")) or ""


def group_member_label_text(member: Dict[str, Any]) -> str:
    if not isinstance(member, dict):
        return ""

    def label_from_obj(value: Any) -> str:
        if isinstance(value, str):
            cleaned = clean_text(value)
            if cleaned and not looks_like_opaque_identifier(cleaned):
                return cleaned[:80]
            return ""
        if not isinstance(value, dict):
            return ""
        emoji = first_nonempty([clean_text(value.get(k)) for k in ("emoji", "symbol", "icon") if isinstance(value.get(k), str)])
        text = first_nonempty([clean_text(value.get(k)) for k in ("text", "title", "name", "label", "value", "displayName") if isinstance(value.get(k), str)])
        joined = " ".join(part for part in (emoji, text) if part).strip()
        return joined[:80] if joined and not looks_like_opaque_identifier(joined) else ""

    emoji = clean_text(member.get("labelEmoji")) if isinstance(member.get("labelEmoji"), str) else ""
    text = clean_text(member.get("labelString")) if isinstance(member.get("labelString"), str) else ""
    direct_label = " ".join(part for part in (emoji, text) if part).strip()
    if direct_label and not looks_like_opaque_identifier(direct_label):
        return direct_label[:80]

    for key in ("memberLabel", "groupMemberLabel", "label", "customLabel", "roleLabel"):
        if key in member:
            label = label_from_obj(member.get(key))
            if label:
                return label
    for found in find_all_dicts_with_keys(member, {"memberLabel", "groupMemberLabel", "label", "labelEmoji", "labelString"}):
        for key in ("memberLabel", "groupMemberLabel", "label"):
            if key in found:
                label = label_from_obj(found.get(key))
                if label:
                    return label
    return ""


def group_member_rows_for_profile(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    direct_chat_by_value: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    snapshot = first_group_snapshot(recipient, chat)
    members = snapshot.get("members") if isinstance(snapshot, dict) else None
    if not isinstance(members, list):
        return []
    direct_chat_by_value = direct_chat_by_value or {}
    owner_fallback_index: Optional[int] = None
    if own_values:
        for candidate_index, candidate_member in enumerate(members):
            if not isinstance(candidate_member, dict):
                continue
            candidate_values: set[str] = set()
            for raw in collect_strings_for_keys(candidate_member, {"userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "uuid", "phoneNumber", "e164"}, max_depth=4):
                candidate_values.update(normalize_match_values(raw))
            if candidate_values & own_values:
                owner_fallback_index = candidate_index
                break
    if owner_fallback_index is None:
        for candidate_index, candidate_member in enumerate(members):
            if isinstance(candidate_member, dict) and group_member_label_text(candidate_member):
                owner_fallback_index = candidate_index
                break
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, member in enumerate(members):
        if not isinstance(member, dict):
            continue
        raw_id = member_primary_id(member)
        values: set[str] = set()
        for raw in collect_strings_for_keys(member, {"userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "uuid", "phoneNumber", "e164"}, max_depth=4):
            values.update(normalize_match_values(raw))
        if raw_id:
            values.update(normalize_match_values(raw_id))
        key = raw_id or f"member-{index}"
        if key in seen:
            continue
        seen.add(key)

        is_owner = bool(values & own_values) or index == owner_fallback_index
        role = group_member_role_label(member.get("role"))
        label = group_member_label_text(member)
        row: Dict[str, Any]
        if is_owner:
            row = {
                "id": "",
                "title": "You",
                "avatar": "",
                "avatarImage": NOTE_TO_SELF_AVATAR_DATA_URL,
                "avatarBg": DEFAULT_AVATAR_COLORS[0],
                "avatarFg": DEFAULT_AVATAR_COLORS[1],
                "role": role,
                "label": label,
                "isNoteToSelf": True,
                "isGroup": False,
            }
        else:
            hit: Optional[Tuple[str, Dict[str, Any]]] = None
            for value in values:
                if value in recipient_lookup:
                    hit = recipient_lookup[value]
                    break
            if hit:
                rid, member_recipient = hit
                member_title = display_name_from_recipient(member_recipient, None, fallback=f"Recipient {rid}")
                color_key = normalize_avatar_color_key(avatar_color_key_from_record(member_recipient, None))
                avatar_bg, avatar_fg = avatar_colors_from_key(color_key)
                row = {
                    "id": direct_chat_id_for_participant(raw_id, direct_chat_by_value, own_values),
                    "title": member_title,
                    "avatar": avatar_text_from_recipient(member_recipient, None, member_title),
                    "avatarImage": avatar_image_from_recipient(member_recipient, None),
                    "avatarBg": avatar_bg,
                    "avatarFg": avatar_fg,
                    "role": role,
                    "label": label,
                    "isNoteToSelf": False,
                    "isGroup": False,
                }
            else:
                member_title = first_nonempty(collect_signal_nickname_candidates(member) + collect_joined_name_pairs(member) + collect_name_candidates(member, CONTACT_NAME_KEYS) + collect_name_candidates(member, PHONE_NAME_KEYS, allow_phone=True)) or "Unknown member"
                row = {
                    "id": "",
                    "title": member_title,
                    "avatar": avatar_initial(member_title),
                    "avatarImage": "",
                    "avatarBg": DEFAULT_AVATAR_COLORS[0],
                    "avatarFg": DEFAULT_AVATAR_COLORS[1],
                    "role": role,
                    "label": label,
                    "isNoteToSelf": False,
                    "isGroup": False,
                }
        out.append(row)
    return out


def recipient_blocked_timestamp(recipient: Optional[Dict[str, Any]]) -> int:
    if not isinstance(recipient, dict):
        return 0
    for key in ("blockedTimestamp", "blockedAt", "blockTimestamp", "dateBlocked"):
        ts = parse_ts(find_first_key(recipient, {key}))
        if ts:
            return int(ts)
    return 0


def recipient_is_blocked(recipient: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(recipient, dict):
        return False
    value = find_first_key(recipient, {"blocked"})
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def recipient_registration_info(recipient: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(recipient, dict):
        return {"registered": True, "unregisteredTimestamp": 0}
    not_registered = find_first_key(recipient, {"notRegistered"})
    if isinstance(not_registered, dict):
        ts = parse_ts(not_registered.get("unregisteredTimestamp")) or parse_ts(find_first_key(not_registered, {"unregisteredTimestamp"})) or 0
        return {"registered": False, "unregisteredTimestamp": int(ts or 0)}
    if not_registered is True:
        return {"registered": False, "unregisteredTimestamp": 0}
    registered = find_first_key(recipient, {"registered"})
    if isinstance(registered, bool):
        return {"registered": bool(registered), "unregisteredTimestamp": 0}
    return {"registered": True, "unregisteredTimestamp": 0}


def display_name_from_recipient(recipient: Optional[Dict[str, Any]], chat: Optional[Dict[str, Any]], fallback: str) -> str:
    if is_self_recipient(recipient):
        return NOTE_TO_SELF_TITLE

    candidate_buckets: List[List[str]] = [
        group_title_candidates(recipient, chat),
        collect_signal_nickname_candidates(recipient),
        collect_signal_nickname_candidates(chat),
        collect_joined_name_pairs(recipient) + collect_name_candidates(recipient, NICKNAME_KEYS),
        collect_joined_name_pairs(chat) + collect_name_candidates(chat, NICKNAME_KEYS),
        collect_name_candidates(recipient, CONTACT_NAME_KEYS),
        collect_name_candidates(chat, CONTACT_NAME_KEYS),
        collect_name_candidates(recipient, PROFILE_NAME_KEYS),
        collect_name_candidates(chat, PROFILE_NAME_KEYS),
        collect_name_candidates(recipient, USERNAME_KEYS),
        collect_name_candidates(chat, USERNAME_KEYS),
        collect_name_candidates(recipient, PHONE_NAME_KEYS, allow_phone=True),
        collect_name_candidates(chat, PHONE_NAME_KEYS, allow_phone=True),
    ]

    for bucket in candidate_buckets:
        for candidate in dedupe_preserve_order(bucket):
            if candidate:
                return candidate

    return fallback


def first_visible_initial(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    for ch in text:
        if ch.isalnum():
            return ch
    for ch in text:
        if ch.isspace() or ch in {"\u200d", "\ufe0e", "\ufe0f"}:
            continue
        if unicodedata.category(ch)[0] in {"C", "M"}:
            continue
        return ch
    return ""


def first_signal_nickname_parts(obj: Any, depth: int = 0, max_depth: int = 8) -> Optional[Tuple[str, str]]:
    if depth > max_depth:
        return None
    if isinstance(obj, dict):
        for key, value in obj.items():
            if str(key).lower() == "nickname" and isinstance(value, dict):
                for left_key, right_key in NICKNAME_PART_PAIRS:
                    given = clean_display_name_candidate(value.get(left_key))
                    family = clean_display_name_candidate(value.get(right_key))
                    if given or family:
                        return given, family


                for value_key in ("displayName", "name", "value"):
                    single = clean_display_name_candidate(value.get(value_key))
                    if single:
                        return single, ""
            if isinstance(value, (dict, list)):
                found = first_signal_nickname_parts(value, depth + 1, max_depth)
                if found:
                    return found
    elif isinstance(obj, list):
        for value in obj:
            found = first_signal_nickname_parts(value, depth + 1, max_depth)
            if found:
                return found
    return None


def normalize_avatar_color_key(key: str, fallback: str = DEFAULT_AVATAR_COLOR_KEY) -> str:
    k = str(key or "").strip().upper()
    return k if k in SUPPORTED_AVATAR_COLOR_KEYS else fallback


def group_avatar_data_url(record: Optional[Dict[str, Any]]) -> str:
    if not is_group_record(record):
        return ""
    color_key = normalize_avatar_color_key(avatar_color_key_from_record(record, None))
    return f"{RESOURCE_AVATARS_ROOT}/" + GROUP_AVATAR_FILENAME_TEMPLATE.format(color_key=color_key.lower())


def avatar_image_from_recipient(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]] = None,
) -> str:
    if is_self_recipient(recipient):
        return NOTE_TO_SELF_AVATAR_DATA_URL
    for obj in (recipient, chat):
        if is_group_record(obj):
            return group_avatar_data_url(obj)
    return ""


def avatar_text_from_recipient(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    title: str,
) -> str:
    if is_self_recipient(recipient):
        return ""

    for obj in (recipient, chat):
        parts = first_signal_nickname_parts(obj)
        if parts:
            given, family = parts
            text = first_visible_initial(given) + first_visible_initial(family)
            if text:
                return text[:2]

    words = [w for w in re.split(r"\s+", clean_text(title)) if w]
    if len(words) >= 2:
        text = first_visible_initial(words[0]) + first_visible_initial(words[1])
        if text:
            return text[:2]
    single = first_visible_initial(title)
    return single or "?"


def avatar_color_key_from_record(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
) -> str:
    for obj in (recipient, chat):
        raw = find_first_key(obj, {"avatarColor"}) if isinstance(obj, dict) else None
        if isinstance(raw, str):
            key = raw.strip().upper()
            if key:
                return key
    return ""


def avatar_colors_from_key(key: str) -> Tuple[str, str]:
    return AVATAR_COLOR_PALETTE.get(normalize_avatar_color_key(key), DEFAULT_AVATAR_COLORS)


def avatar_initial(title: str) -> str:
    return avatar_text_from_recipient(None, None, title)


def pinned_order(chat: Dict[str, Any]) -> Optional[int]:
    raw = chat.get("pinnedOrder")
    if raw is None:
        raw = find_first_key(chat, {"pinnedOrder"})
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        order = int(raw)
    except (TypeError, ValueError):
        return None
    if order <= 0:
        return None
    return order


def is_pinned(chat: Dict[str, Any]) -> bool:
    if pinned_order(chat) is not None:
        return True
    for key in ("pinned", "isPinned"):
        if chat.get(key) is True:
            return True
    raw = find_first_key(chat, {"pinned", "isPinned"})
    return raw is True


def iter_folder_member_values(value: Any) -> Iterable[Any]:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, (str, int, float)):
        yield value
        return
    if isinstance(value, dict):
        nested_id = get_record_id(value)
        if nested_id:
            yield nested_id
            return
        for nested in value.values():
            yield from iter_folder_member_values(nested)
        return
    if isinstance(value, list):
        for nested in value:
            yield from iter_folder_member_values(nested)


def chat_folder_display_name(folder: Dict[str, Any], fallback: str) -> str:
    name = clean_display_name_candidate(folder.get("name"))
    if name:
        return name
    for key in ("title", "displayName", "label"):
        name = clean_display_name_candidate(folder.get(key))
        if name:
            return name
    return fallback


def chat_folder_type(folder: Dict[str, Any]) -> str:
    raw = folder.get("folderType")
    if raw is None:
        raw = find_first_key(folder, {"folderType"})
    return str(raw or "").strip().upper()


def should_render_chat_folder(folder: Dict[str, Any]) -> bool:
    folder_type = chat_folder_type(folder)
    if folder_type == "ALL":
        return False

    explicit_members = chat_folder_included_recipient_values(folder)
    explicit_name = chat_folder_display_name(folder, fallback="")

    if (
        not explicit_name
        and not explicit_members
        and folder.get("includeAllIndividualChats") is True
        and folder.get("includeAllGroupChats") is True
    ):
        return False

    return bool(explicit_name or explicit_members)


def chat_folder_included_recipient_values(folder: Dict[str, Any]) -> List[Any]:
    values: List[Any] = []
    for key in ("includedRecipientIds", "includedRecipients", "recipientIds", "recipients"):
        if key in folder:
            values.extend(iter_folder_member_values(folder.get(key)))
    return values


def chat_folder_match_values(
    chat_id: str,
    chat: Dict[str, Any],
    rec_id: Optional[str],
    recipient: Optional[Dict[str, Any]],
) -> set[str]:

    values: set[str] = set(candidate_chat_recipient_values(chat_id, chat))
    for raw in (chat_id, rec_id):
        values.update(normalize_match_values(raw))
    if isinstance(recipient, dict):
        for raw in collect_strings_for_keys(recipient, RECIPIENT_MATCH_KEYS, max_depth=6):
            values.update(normalize_match_values(raw))
    return values


QUOTE_AUTHOR_TEXT_KEYS = {
    "authorName",
    "senderName",
    "fromName",
    "sourceName",
    "displayName",
}

QUOTE_AUTHOR_ID_KEYS = {
    "authorId",
    "senderId",
    "sourceId",
    "sourceServiceId",
    "sourceUuid",
    "fromId",
    "from",
    "recipientId",
}

QUOTE_TARGET_TIMESTAMP_KEYS = {
    "targetSentTimestamp",
    "targetTimestamp",
    "targetDateSent",
    "quotedSentTimestamp",
    "quotedTimestamp",
    "quotedMessageSentTimestamp",
    "sentTimestamp",
    "dateSent",
    "timestamp",
    "id",
}


def first_author_id_value(obj: Any) -> str:
    if not isinstance(obj, dict):
        return ""

    for key in ("authorId", "senderId", "sourceId", "sourceServiceId", "sourceUuid", "fromId"):
        value = as_str_id(obj.get(key))
        if value:
            return value

    for key in ("author", "sender", "from", "source"):
        value = obj.get(key)
        if isinstance(value, dict):
            nested = get_record_id(value)
            if nested:
                return nested
        else:
            value_id = as_str_id(value)
            if value_id and not clean_display_name_candidate(value_id):
                return value_id

    for key in QUOTE_AUTHOR_ID_KEYS:
        found = find_first_key(obj, {key})
        if isinstance(found, dict):
            nested = get_record_id(found)
            if nested:
                return nested
        else:
            value = as_str_id(found)
            if value and not clean_display_name_candidate(value):
                return value

    return ""


def source_message_author_display(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> str:
    author_id = first_author_id_value(item)
    if author_id:
        return author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)

    direction = extract_direction(item)
    if direction == "outgoing":
        return "You"
    if direction == "incoming":
        return chat_title or "Someone"
    return ""


def build_message_author_display_index(
    raw_items: List[Dict[str, Any]],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[int, str]:
    by_ts: Dict[int, str] = {}
    for raw_item in raw_items:
        ts = extract_timestamp(raw_item)
        if not ts:
            continue
        display = source_message_author_display(raw_item, chat_id, chat_title, recipient_lookup, own_values)
        if display:
            by_ts.setdefault(ts, display)
    return by_ts


def extract_quote_target_timestamp(quote_obj: Dict[str, Any]) -> int:
    for key in QUOTE_TARGET_TIMESTAMP_KEYS:
        value = find_first_key(quote_obj, {key})
        ts = parse_ts(value)
        if ts:
            return ts
    return 0


def quote_author_display_name(
    quote_obj: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    message_author_by_ts: Optional[Dict[int, str]] = None,
) -> str:

    for key in QUOTE_AUTHOR_TEXT_KEYS:
        value = find_first_key(quote_obj, {key})
        cleaned = clean_display_name_candidate(value)
        if cleaned:
            return cleaned

    author_id = first_author_id_value(quote_obj)
    if author_id:
        return author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)

    target_ts = extract_quote_target_timestamp(quote_obj)
    if target_ts and message_author_by_ts:
        display = message_author_by_ts.get(target_ts)
        if display:
            return display

    direction = extract_direction(quote_obj)
    if direction == "outgoing":
        return "You"
    if direction == "incoming":
        return chat_title or "Someone"

    return ""


def extract_quote(
    item: Dict[str, Any],
    chat_id: str = "",
    chat_title: str = "",
    recipient_lookup: Optional[Dict[str, Tuple[str, Dict[str, Any]]]] = None,
    own_values: Optional[set[str]] = None,
    message_author_by_ts: Optional[Dict[int, str]] = None,
) -> Optional[Dict[str, Any]]:
    quote_obj = None
    for key in ("quote", "quotedMessage", "replyTo", "quoted"):
        found = find_first_key(item, {key})
        if isinstance(found, dict):
            quote_obj = found
            break
    if not quote_obj:
        return None

    text = choose_message_text(quote_obj)
    author = ""
    if recipient_lookup is not None and own_values is not None:
        author = quote_author_display_name(
            quote_obj=quote_obj,
            chat_id=chat_id,
            chat_title=chat_title,
            recipient_lookup=recipient_lookup,
            own_values=own_values,
            message_author_by_ts=message_author_by_ts,
        )

    if not author:
        for key in ("author", "authorName", "sender", "senderName", "from"):
            value = find_first_key(quote_obj, {key})
            cleaned = clean_display_name_candidate(value, allow_phone=False)
            if cleaned:
                author = cleaned
                break

    target_ts = extract_quote_target_timestamp(quote_obj)

    if not text and not author and not target_ts:
        return None

    return {
        "author": author[:120],
        "text": text[:500],
        "targetTs": int(target_ts or 0),
    }


def extract_reactions(item: Dict[str, Any]) -> List[Dict[str, str]]:
    found = find_first_key(item, {"reactions", "reaction"})
    reactions: List[Dict[str, str]] = []
    raw_list: List[Any]
    if isinstance(found, list):
        raw_list = found
    elif isinstance(found, dict):
        raw_list = [found]
    else:
        return []

    for r in raw_list[:40]:
        if not isinstance(r, dict):
            continue
        emoji = ""
        author = ""
        for key in ("emoji", "reaction", "value"):
            v = r.get(key)
            if isinstance(v, str) and v.strip():
                emoji = v.strip()
                break
        for key in ("author", "authorName", "sender", "senderName", "from"):
            v = r.get(key)
            if isinstance(v, str) and v.strip():
                author = v.strip()
                break
        if emoji:
            reactions.append({"emoji": emoji, "author": author[:80]})
    return reactions


def extract_sticker_object(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    sticker_message = item.get("stickerMessage")
    if isinstance(sticker_message, dict):
        sticker = sticker_message.get("sticker")
        if isinstance(sticker, dict):
            return sticker
    sticker = find_first_key(item, {"sticker"})
    return sticker if isinstance(sticker, dict) else None


def sticker_emoji_from_item(item: Dict[str, Any]) -> str:
    sticker = extract_sticker_object(item)
    if not isinstance(sticker, dict):
        return ""
    return clean_text(sticker.get("emoji"))


def sticker_attachment_candidate(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    sticker = extract_sticker_object(item)
    if not isinstance(sticker, dict):
        return None
    data = sticker.get("data")
    if not isinstance(data, dict):
        return None

    candidate: Dict[str, Any] = {}
    locator = data.get("locatorInfo")
    for key, value in data.items():
        if key != "locatorInfo":
            candidate[key] = value
    if isinstance(locator, dict):
        for key, value in locator.items():
            candidate.setdefault(key, value)

    sticker_id = sticker.get("stickerId")
    if "fileName" not in candidate and sticker_id is not None:
        candidate["fileName"] = f"sticker-{sticker_id}.webp"
    if "contentType" not in candidate:
        candidate["contentType"] = "image/webp"
    if "emoji" not in candidate:
        candidate["emoji"] = sticker_emoji_from_item(item)
    if "stickerId" not in candidate and sticker_id is not None:
        candidate["stickerId"] = sticker_id
    return candidate if attachment_candidate_score(candidate) >= 2 else None


def attachment_candidate_score(d: Dict[str, Any]) -> int:
    score = 0
    if any(k in d for k in DIRECT_PATH_KEYS | HASH_KEYS):
        score += 2
    if any(k in d for k in MIME_KEYS):
        score += 1
    if any(k in d for k in SIZE_KEYS):
        score += 1
    if any(k in d for k in FILENAME_KEYS):
        score += 1
    keys_lower = " ".join(d.keys()).lower()
    if "attachment" in keys_lower or "thumbnail" in keys_lower or "file" in keys_lower:
        score += 1
    return score


def normalize_attachment_candidate(entry: Dict[str, Any]) -> Dict[str, Any]:
    pointer = entry.get("pointer")
    if isinstance(pointer, dict):
        candidate: Dict[str, Any] = {}
        for key, value in pointer.items():
            if key != "locatorInfo":
                candidate[key] = value
        locator = pointer.get("locatorInfo")
        if isinstance(locator, dict):
            for key, value in locator.items():
                candidate.setdefault(key, value)
        for key, value in entry.items():
            if key == "pointer":
                continue
            candidate.setdefault(key, value)
        return candidate
    return entry

def attachment_list_candidates_from_obj(obj: Any, depth: int = 0, max_depth: int = 8) -> List[Dict[str, Any]]:
    if depth > max_depth:
        return []
    out: List[Dict[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_l = str(k).lower()
            if key_l in {"revisions", "edithistory"}:
                continue
            if key_l in {"attachments", "attachmentlist", "files"} and isinstance(v, list):
                for entry in v:
                    if not isinstance(entry, dict):
                        continue
                    candidate = normalize_attachment_candidate(entry)
                    if attachment_candidate_score(candidate) >= 2:
                        out.append(candidate)
                if out:
                    return out[:50]
            if isinstance(v, (dict, list)):
                nested = attachment_list_candidates_from_obj(v, depth + 1, max_depth)
                if nested:
                    return nested[:50]
    elif isinstance(obj, list):
        for v in obj:
            nested = attachment_list_candidates_from_obj(v, depth + 1, max_depth)
            if nested:
                return nested[:50]
    return out[:50]


def extract_attachment_candidates(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    sticker_candidate = sticker_attachment_candidate(item)
    if sticker_candidate:
        return [sticker_candidate]

    explicit = attachment_list_candidates_from_obj(item)
    if explicit:
        return explicit[:50]

    candidates: List[Dict[str, Any]] = []
    wanted = DIRECT_PATH_KEYS | HASH_KEYS | MIME_KEYS | SIZE_KEYS | FILENAME_KEYS | {"attachment", "attachments", "thumbnail"}
    for d in find_all_dicts_with_keys(item, wanted):

        if attachment_candidate_score(d) >= 2:
            candidates.append(d)

    seen_ids: set[int] = set()
    out: List[Dict[str, Any]] = []
    for c in candidates:
        ident = id(c)
        if ident in seen_ids:
            continue
        seen_ids.add(ident)
        out.append(c)
    return out[:50]


def value_as_int(v: Any) -> Optional[int]:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"\d+", v.strip()):
        return int(v.strip())
    return None


def candidate_filename(c: Dict[str, Any], fallback_id: str, mf: Optional[MediaFile]) -> str:
    for key in FILENAME_KEYS:
        v = c.get(key)
        if isinstance(v, str) and v.strip() and not looks_like_hash_or_path(v.strip()):
            return safe_filename(v.strip(), fallback=f"attachment-{fallback_id}")
    if mf:
        if mf.path.name:
            return safe_filename(mf.path.name, fallback=f"attachment-{fallback_id}{mf.ext}")
    mime = candidate_mime(c, mf)
    ext = mimetypes.guess_extension(mime) or (mf.ext if mf else "") or ".bin"
    return f"attachment-{fallback_id}{ext}"


def candidate_mime(c: Dict[str, Any], mf: Optional[MediaFile]) -> str:
    for key in MIME_KEYS:
        v = c.get(key)
        if isinstance(v, str) and "/" in v and len(v) < 120:
            return v.split(";", 1)[0].strip()
    if mf:
        return mf.mime
    return "application/octet-stream"


def candidate_size(c: Dict[str, Any], mf: Optional[MediaFile]) -> Optional[int]:
    for key in SIZE_KEYS:
        v = value_as_int(c.get(key))
        if v is not None and v >= 0:
            return v
    if mf:
        return mf.size
    return None


def resolve_media_candidate(
    c: Dict[str, Any],
    input_dir: Path,
    indexes: MediaIndexes,
) -> Tuple[Optional[MediaFile], str]:

    for key in DIRECT_PATH_KEYS:
        v = c.get(key)
        if isinstance(v, str) and v.strip():
            raw = v.strip()
            p = Path(raw)
            possible = []
            if p.is_absolute():
                possible.append(p)
            else:
                possible.append(input_dir / raw)
                possible.append(input_dir / "files" / raw)
            for pp in possible:
                try:
                    if pp.exists() and pp.is_file():
                        rel = pp.relative_to(input_dir).as_posix()
                        mf = indexes.by_rel.get(rel)
                        if mf:
                            return mf, "direct-path"

                        digest_hex = sha256_file(pp)
                        raw_digest = bytes.fromhex(digest_hex)
                        return MediaFile(
                            path=pp,
                            rel_from_input=rel,
                            size=pp.stat().st_size,
                            ext=pp.suffix.lower(),
                            mime=guess_mime(pp),
                            sha256_hex=digest_hex,
                            sha256_b64=base64.b64encode(raw_digest).decode("ascii"),
                            sha256_b64url=base64.urlsafe_b64encode(raw_digest).decode("ascii").rstrip("="),
                        ), "direct-path"
                except Exception:
                    pass
            norm = raw.replace("\\", "/").lstrip("./")
            if norm in indexes.by_rel:
                return indexes.by_rel[norm], "relative-path-index"
            if ("files/" + norm) in indexes.by_rel:
                return indexes.by_rel["files/" + norm], "relative-path-index"

    for key in HASH_KEYS:
        v = c.get(key)
        if isinstance(v, str) and v.strip():
            for hv in normalize_hash(v):
                if hv in indexes.by_hash:
                    return indexes.by_hash[hv], f"hash:{key}"

    filenames = [c.get(k) for k in FILENAME_KEYS if isinstance(c.get(k), str)]
    sizes = [value_as_int(c.get(k)) for k in SIZE_KEYS]
    sizes = [s for s in sizes if s is not None]
    for fn in filenames:
        assert isinstance(fn, str)
        name = Path(fn).name
        if name in indexes.by_name:
            matches = indexes.by_name[name]
            if sizes:
                exact = [m for m in matches if m.size in sizes]
                if len(exact) == 1:
                    return exact[0], "filename+size"
            if len(matches) == 1:
                return matches[0], "filename"

    mime_values = [c.get(k) for k in MIME_KEYS if isinstance(c.get(k), str)]
    for size in sizes:
        matches = indexes.by_size.get(size, [])
        if not matches:
            continue
        if mime_values:
            mime_matches = [m for m in matches if any(m.mime == mv or m.mime.startswith(str(mv).split(";", 1)[0]) for mv in mime_values)]
            if len(mime_matches) == 1:
                return mime_matches[0], "size+mime"
        if len(matches) == 1:
            return matches[0], "size-only"

    return None, "unresolved"


def copy_media_file(src: Path, dest_dir: Path, preferred_name: str, digest: str) -> str:
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = safe_filename(preferred_name, fallback="media")
    stem = Path(name).stem or "media"
    ext = Path(name).suffix
    if not ext:
        ext = src.suffix or ".bin"
    out_name = f"{digest[:16]}_{stem[:60]}{ext}"
    dest = dest_dir / out_name
    if not dest.exists():
        shutil.copy2(src, dest)
    return out_name


def transform_attachments(
    item: Dict[str, Any],
    input_dir: Path,
    indexes: MediaIndexes,
    root_media_dir: Path,
    single_media_dir: Path,
    copy_media: bool,
    media_failures: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    candidates = extract_attachment_candidates(item)
    out: List[Dict[str, Any]] = []
    for idx, c in enumerate(candidates, start=1):
        mf, reason = resolve_media_candidate(c, input_dir, indexes)
        aid = short_hash_text(json.dumps(c, sort_keys=True, default=str)[:2000] + str(idx), 10)
        filename = candidate_filename(c, aid, mf)
        mime = candidate_mime(c, mf)
        size = candidate_size(c, mf)
        kind = media_kind(mime, filename)
        src_root: Optional[str] = None
        src_single: Optional[str] = None
        broken = mf is None or not copy_media

        if mf is not None:
            if copy_media:
                copied_name_root = copy_media_file(mf.path, root_media_dir, filename, mf.sha256_hex)
                copied_name_single = copy_media_file(mf.path, single_media_dir, filename, mf.sha256_hex)
                src_root = f"resources/media/{copied_name_root}"
                src_single = f"_assets/media/{copied_name_single}"
                broken = False
        else:
            media_failures.append({
                "line": item.get("_line"),
                "chatId": find_chat_id(item),
                "reason": reason,
                "candidate": c,
            })

        att_out = dataclasses.asdict(AttachmentOut(
            id=aid,
            filename=filename,
            mime=mime,
            size=size,
            kind=kind,
            src_root=src_root,
            src_single=src_single,
            broken=broken,
            debug_reason=reason,
        ))
        width = value_as_int(c.get("width"))
        height = value_as_int(c.get("height"))
        if width is not None and width > 0:
            att_out["width"] = int(width)
        if height is not None and height > 0:
            att_out["height"] = int(height)
        emoji = clean_text(c.get("emoji"))
        if emoji:
            att_out["emoji"] = emoji
        out.append(att_out)
    return out


def time_short_plain(ts: Optional[int]) -> str:
    if not ts:
        return "N/A"
    try:
        return dt_from_ts(ts).strftime("%-I:%M %p")
    except ValueError:
        return dt_from_ts(ts).strftime("%I:%M %p").lstrip("0")


def extract_individual_call(item: Dict[str, Any]) -> Dict[str, Any]:
    call = find_first_key(item, {"individualCall"})
    return call if isinstance(call, dict) else {}


def extract_call_timestamp(item: Dict[str, Any]) -> Optional[int]:
    call = extract_individual_call(item)
    for key in ("startedCallTimestamp", "startedCallTimestampMs", "timestamp", "timestampMs"):
        ts = parse_ts(call.get(key))
        if ts:
            return ts
    return None


def call_display_info(item: Dict[str, Any], fallback_direction: str, ts: Optional[int]) -> Dict[str, Any]:
    call = extract_individual_call(item)
    call_type = str(call.get("type") or "").upper()
    state = str(call.get("state") or "").upper()
    direction = str(call.get("direction") or "").upper()

    if not direction:
        if fallback_direction == "incoming":
            direction = "INCOMING"
        elif fallback_direction == "outgoing":
            direction = "OUTGOING"

    keys = " ".join(flatten_keys(item)).lower()
    medium = "video" if "VIDEO" in call_type or "video" in keys else "voice"
    accepted = state == "ACCEPTED"

    if direction == "INCOMING":
        if state == "MISSED":
            label = f"Missed {medium} call"
            list_label = "Missed"
        elif state == "NOT_ACCEPTED":
            label = f"Declined {medium} call"
            list_label = "Declined"
        elif accepted:
            label = f"Incoming {medium} call"
            list_label = "Incoming"
        else:
            label = f"Incoming {medium} call"
            list_label = "Incoming"
    elif direction == "OUTGOING":
        if accepted:
            label = f"Outgoing {medium} call"
            list_label = "Outgoing"
        elif state in {"NOT_ACCEPTED", "MISSED"}:
            label = f"Unanswered {medium} call"
            list_label = "Unanswered"
        else:
            label = f"Outgoing {medium} call"
            list_label = "Outgoing"
    else:
        label = f"{medium.capitalize()} call"
        list_label = "Call"

    short_date = sidebar_date(ts)
    list_text = list_label if short_date == "N/A" else f"{list_label} ‧ {short_date}"

    return {
        "label": label,
        "listLabel": list_label,
        "listText": list_text,
        "text": f"{label} ‧ {time_short_plain(ts)}",
        "state": state,
        "callDirection": direction,
        "callType": call_type,
        "accepted": accepted,
    }


def call_text(item: Dict[str, Any], direction: str, ts: Optional[int]) -> str:
    return str(call_display_info(item, direction, ts).get("text") or "Call")


def extract_simple_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        simple = update.get("simpleUpdate")
        if isinstance(simple, dict):
            return simple
    simple = find_first_key(item, {"simpleUpdate"})
    return simple if isinstance(simple, dict) else None


def simple_update_type(item: Dict[str, Any]) -> str:
    simple = extract_simple_update(item)
    if not isinstance(simple, dict):
        return ""
    return str(simple.get("type") or "").strip().upper()


def is_identity_verified_update(item: Dict[str, Any]) -> bool:
    return simple_update_type(item) in {"IDENTITY_VERIFIED", "IDENTITY_UPDATE"}


def is_message_request_accepted_update(item: Dict[str, Any]) -> bool:
    return simple_update_type(item) == "MESSAGE_REQUEST_ACCEPTED"


def is_block_status_update(item: Dict[str, Any]) -> bool:
    return simple_update_type(item) in {"BLOCKED", "UNBLOCKED"}


def extract_learned_profile_change(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        change = update.get("learnedProfileChange")
        if isinstance(change, dict):
            return change
    change = find_first_key(item, {"learnedProfileChange"})
    return change if isinstance(change, dict) else None


def learned_profile_username(item: Dict[str, Any]) -> str:
    change = extract_learned_profile_change(item)
    if not isinstance(change, dict):
        return ""
    return clean_text(change.get("username"))


def is_start_chat_update(item: Dict[str, Any]) -> bool:
    return bool(learned_profile_username(item))


def safety_number_verified_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    update_type = simple_update_type(item)
    if update_type == "IDENTITY_UPDATE":
        return {
            "text": "Safety Number has changed",
            "changed": True,
        }

    target = clean_text(chat_title) or "this contact"
    return {
        "text": f"You marked your Safety Number with {target} as verified",
        "changed": False,
    }


def message_request_accepted_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:

    target = clean_text(chat_title) or "this contact"
    return {
        "text": f"You accepted {target}'s message request",
    }


def block_status_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:

    update_type = simple_update_type(item)
    blocked = update_type == "BLOCKED"
    text = "You blocked this person" if blocked else "You unblocked this person"
    return {
        "text": text,
        "type": update_type,
        "blocked": blocked,
    }


def start_chat_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    username = learned_profile_username(item)
    target = username or "this contact"
    return {
        "text": f"You started this chat with {target}",
        "username": username,
    }


def extract_pin_details(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    details = item.get("pinDetails")
    if isinstance(details, dict):
        return details
    details = find_first_key(item, {"pinDetails"})
    return details if isinstance(details, dict) else None


def pin_details_pinned_at_ts(item: Dict[str, Any]) -> int:
    details = extract_pin_details(item) or {}
    for key in ("pinnedAtTimestamp", "pinnedAtTimestampMs", "pinnedAt", "datePinned", "timestamp"):
        ts = parse_ts(details.get(key))
        if ts:
            return ts
    return 0


def pin_details_expires_at_ts(item: Dict[str, Any]) -> int:
    details = extract_pin_details(item) or {}
    for key in ("pinExpiresAtTimestamp", "pinExpiresAtTimestampMs", "expiresAt", "expirationTimestamp"):
        ts = parse_ts(details.get(key))
        if ts:
            return ts
    return 0


def extract_pin_message_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict) and "pinMessage" in update:
        pin = update.get("pinMessage")
        return pin if isinstance(pin, dict) else {}
    pin = find_first_key(item, {"pinMessage"})
    return pin if isinstance(pin, dict) else None


def is_pin_message_update(item: Dict[str, Any]) -> bool:
    return extract_pin_message_update(item) is not None


def pin_message_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    pin = extract_pin_message_update(item) or {}
    author_id = as_str_id(item.get("authorId"))
    if not author_id:
        author_id = as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)
    target_ts = parse_ts(pin.get("targetSentTimestamp"))
    target_author_id = as_str_id(pin.get("authorId"))
    return {
        "text": f"{actor} pinned a message",
        "targetTs": target_ts or 0,
        "targetAuthorId": target_author_id or "",
    }


def deleted_message_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    author_id = as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)
    if actor == "You":
        text = "You deleted this message"
    else:
        text = f"{actor} deleted this message"
    return {"text": text, "actor": actor}


def message_author_name_from_model(
    msg: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    fallback_author_id: str = "",
) -> str:
    author_id = as_str_id(msg.get("authorId")) or fallback_author_id
    return author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)


def attachment_preview_srcs(att: Dict[str, Any]) -> Tuple[str, str]:
    root = str(att.get("src_root") or "").strip()
    single = str(att.get("src_single") or "").strip()
    return root, single


def build_pinned_preview_for_message(
    target: Optional[Dict[str, Any]],
    pin_event: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    target_author_id = str(pin_event.get("pinTargetAuthorId") or "")
    source = target if isinstance(target, dict) else {}
    author_name = message_author_name_from_model(
        source,
        chat_id,
        chat_title,
        recipient_lookup,
        own_values,
        fallback_author_id=target_author_id,
    )
    body_text = clean_text(source.get("text"))
    attachments = source.get("attachments") if isinstance(source.get("attachments"), list) else []

    preview_kind = "text"
    preview_text = body_text or "Pinned message"
    thumb_root = ""
    thumb_single = ""
    file_name = ""

    if attachments:
        first = attachments[0] if isinstance(attachments[0], dict) else {}
        first_kind = str(first.get("kind") or "file").strip().lower()
        file_name = str(first.get("filename") or "").strip()
        if first_kind in {"image", "video"} and not first.get("broken"):
            preview_kind = first_kind
            preview_text = "Photo" if first_kind == "image" else "Video"
            thumb_root, thumb_single = attachment_preview_srcs(first)
        else:
            preview_kind = "file"
            preview_text = body_text or file_name or "File"

    if str(source.get("kind") or "") == "deleted" and body_text:
        preview_kind = "deleted"
        preview_text = body_text

    return {
        "targetTs": int(pin_event.get("pinTargetTs") or source.get("ts") or 0),
        "targetMsgId": str(source.get("id") or ""),
        "authorName": author_name or "Someone",
        "previewKind": preview_kind,
        "previewText": preview_text,
        "thumbSrcRoot": thumb_root,
        "thumbSrcSingle": thumb_single,
        "fileName": file_name,
        "pinEventTs": int(pin_event.get("ts") or 0),
    }


def build_pinned_messages_for_chat(
    messages: List[Dict[str, Any]],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> List[Dict[str, Any]]:

    pinned: List[Dict[str, Any]] = []
    seen_targets: set[int] = set()

    pinned_targets = [m for m in messages if m.get("isPinnedTarget") and int(m.get("ts") or 0) > 0]
    for target in sorted(
        pinned_targets,
        key=lambda m: (int(m.get("pinPinnedAtTs") or 0), int(m.get("ts") or 0), int(m.get("line") or 0)),
        reverse=True,
    ):
        target_ts = int(target.get("ts") or 0)
        if not target_ts or target_ts in seen_targets:
            continue
        seen_targets.add(target_ts)
        pin_event = {
            "pinTargetTs": target_ts,
            "pinTargetAuthorId": str(target.get("authorId") or ""),
            "ts": int(target.get("pinPinnedAtTs") or target_ts or 0),
        }
        pinned.append(build_pinned_preview_for_message(target, pin_event, chat_id, chat_title, recipient_lookup, own_values))

    pin_events = [m for m in messages if m.get("kind") == "pin_message" and int(m.get("pinTargetTs") or 0) > 0]
    if not pin_events:
        return pinned

    by_ts: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for msg in messages:
        ts = int(msg.get("ts") or 0)
        if ts:
            by_ts[ts].append(msg)

    for pin in sorted(pin_events, key=lambda m: (int(m.get("ts") or 0), int(m.get("line") or 0)), reverse=True):
        target_ts = int(pin.get("pinTargetTs") or 0)
        if not target_ts or target_ts in seen_targets:
            continue
        seen_targets.add(target_ts)
        candidates = [m for m in by_ts.get(target_ts, []) if m.get("kind") != "pin_message"]
        target_author_id = str(pin.get("pinTargetAuthorId") or "")
        if target_author_id:
            exact = [m for m in candidates if any(v in set(normalize_match_values(m.get("authorId"))) for v in normalize_match_values(target_author_id))]
            if exact:
                candidates = exact
        target = candidates[0] if candidates else None
        pinned.append(build_pinned_preview_for_message(target, pin, chat_id, chat_title, recipient_lookup, own_values))
    return pinned

def extract_profile_change_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        change = update.get("profileChange")
        if isinstance(change, dict):
            return change
    change = find_first_key(item, {"profileChange"})
    return change if isinstance(change, dict) else None


def is_profile_change_update(item: Dict[str, Any]) -> bool:
    change = extract_profile_change_update(item)
    return isinstance(change, dict) and bool(clean_text(change.get("previousName")) or clean_text(change.get("newName")))


def profile_change_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:

    change = extract_profile_change_update(item) or {}
    previous_name = clean_text(change.get("previousName")) or clean_text(chat_title) or "This contact"
    new_name = clean_text(change.get("newName"))
    name_line = f"{previous_name} changed their profile name to :{new_name}" if new_name else f"{previous_name} changed their profile name"
    return {
        "previousName": previous_name,
        "newName": new_name,
        "safetyText": "Safety Number has changed",
        "nameText": name_line,
        "text": f"Safety Number has changed\n{name_line}",
    }


def extract_expiration_timer_change(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict) and "expirationTimerChange" in update:
        change = update.get("expirationTimerChange")
        return change if isinstance(change, dict) else {}

    if isinstance(update, dict):
        group_change = update.get("groupChange")
        if isinstance(group_change, dict):
            updates = group_change.get("updates")
            if isinstance(updates, list):
                for entry in updates:
                    if isinstance(entry, dict) and "groupExpirationTimerUpdate" in entry:
                        change = entry.get("groupExpirationTimerUpdate")
                        if isinstance(change, dict):
                            return {**change, "_groupExpirationTimerUpdate": True}
                        return {"_groupExpirationTimerUpdate": True}

    change = find_first_key(item, {"expirationTimerChange"})
    if isinstance(change, dict):
        return change
    change = find_first_key(item, {"groupExpirationTimerUpdate"})
    if isinstance(change, dict):
        return {**change, "_groupExpirationTimerUpdate": True}
    return None


def extract_group_creation_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        group_change = update.get("groupChange")
        if isinstance(group_change, dict):
            updates = group_change.get("updates")
            if isinstance(updates, list):
                for entry in updates:
                    if isinstance(entry, dict) and "groupCreationUpdate" in entry:
                        change = entry.get("groupCreationUpdate")
                        return change if isinstance(change, dict) else {}
    change = find_first_key(item, {"groupCreationUpdate"})
    if isinstance(change, dict):
        return change
    return None


def expiration_timer_ms(change: Dict[str, Any]) -> Optional[int]:
    for key in ("expiresInMs", "expireTimerMs", "expirationTimerMs", "timerMs"):
        ms = value_as_int(change.get(key))
        if ms is not None:
            return ms
    for key in ("expiresInSeconds", "expireTimer", "expirationTimer", "timerSeconds"):
        seconds = value_as_int(change.get(key))
        if seconds is not None:
            return seconds * 1000
    return None


def chat_expiration_timer_ms(
    chat: Optional[Dict[str, Any]],
    recipient: Optional[Dict[str, Any]] = None,
) -> Optional[int]:

    for obj in (chat, recipient):
        if not isinstance(obj, dict):
            continue
        for key in ("expirationTimerMs", "expireTimerMs", "expiresInMs", "timerMs"):
            ms = value_as_int(obj.get(key))
            if ms is not None and ms > 0:
                return ms
        for key in ("expirationTimerSeconds", "expireTimerSeconds", "expiresInSeconds", "timerSeconds", "expireTimer"):
            seconds = value_as_int(obj.get(key))
            if seconds is not None and seconds > 0:
                return seconds * 1000

        timer = find_first_key(obj, {"disappearingMessagesTimer"})
        if isinstance(timer, dict):
            for key in ("expiresInMs", "expireTimerMs", "expirationTimerMs", "timerMs"):
                ms = value_as_int(timer.get(key))
                if ms is not None and ms > 0:
                    return ms
            for key in ("disappearingMessagesDuration", "expiresInSeconds", "expireTimer", "expirationTimer", "timerSeconds"):
                seconds = value_as_int(timer.get(key))
                if seconds is not None and seconds > 0:
                    return seconds * 1000
    return None


def format_duration_ms(ms: Optional[int]) -> str:
    if ms is None or ms <= 0:
        return "off"
    units = (
        (7 * 24 * 60 * 60 * 1000, "week"),
        (24 * 60 * 60 * 1000, "day"),
        (60 * 60 * 1000, "hour"),
        (60 * 1000, "minute"),
        (1000, "second"),
    )
    for unit_ms, label in units:
        if ms >= unit_ms and ms % unit_ms == 0:
            n = ms // unit_ms
            return f"{n} {label}" + ("" if n == 1 else "s")
    if ms % 1000 == 0:
        seconds = ms // 1000
        return f"{seconds} second" + ("" if seconds == 1 else "s")
    return f"{ms} ms"


def author_display_name(
    author_id: Optional[str],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> str:
    if value_matches_any(author_id, own_values):
        return "You"

    if author_id:
        for value in normalize_match_values(author_id):
            hit = recipient_lookup.get(value)
            if hit:
                rid, recipient = hit
                return display_name_from_recipient(recipient, None, fallback=chat_title or f"Recipient {rid}")


        if any(v in set(normalize_match_values(chat_id)) for v in normalize_match_values(author_id)):
            return chat_title or "Someone"

    return chat_title or "Someone"


def autodelete_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    change = extract_expiration_timer_change(item) or {}
    ms = expiration_timer_ms(change)
    enabled = ms is not None and ms > 0
    author_id = as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)

    if enabled:
        duration = format_duration_ms(ms)
        text = f"{actor} set the disappearing message time to {duration}."
    else:
        text = f"{actor} turned off disappearing messages."

    return {
        "text": text,
        "enabled": enabled,
        "durationMs": ms or 0,
    }


def group_creation_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    author_id = as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)
    if actor == "You":
        text = "You created the group."
    else:
        text = f"{actor} created the group."
    return {"text": text, "actor": actor}


GROUP_UPDATE_KEYS = {
    "groupCreationUpdate",
    "groupMemberRemovedUpdate",
    "groupMemberAddedUpdate",
    "groupAnnouncementOnlyChangeUpdate",
    "groupMemberLabelAccessLevelChangeUpdate",
    "groupAttributesAccessLevelChangeUpdate",
    "groupMembershipAccessLevelChangeUpdate",
    "groupInviteLinkEnabledUpdate",
    "groupInviteLinkAdminApprovalUpdate",
    "groupAdminStatusUpdate",
    "groupDescriptionUpdate",
    "groupNameUpdate",
    "groupAvatarUpdate",
}

GROUP_UPDATE_DEFAULT_ICON = "megaphone.png"
GROUP_UPDATE_ICON_BY_TYPE = {
    "groupCreationUpdate": "people.png",
    "groupMemberRemovedUpdate": "minus-person.png",
    "groupMemberAddedUpdate": "plus-person.png",
    "groupAnnouncementOnlyChangeUpdate": "megaphone.png",
    "groupMemberLabelAccessLevelChangeUpdate": "megaphone.png",
    "groupAttributesAccessLevelChangeUpdate": "megaphone.png",
    "groupMembershipAccessLevelChangeUpdate": "megaphone.png",
    "groupInviteLinkEnabledUpdate": "megaphone.png",
    "groupInviteLinkAdminApprovalUpdate": "megaphone.png",
    "groupAdminStatusUpdate": "megaphone.png",
    "groupDescriptionUpdate": "pencil.png",
    "groupNameUpdate": "pencil.png",
    "groupAvatarUpdate": "media.png",
}


def extract_group_change_update_entries(item: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:

    entries: List[Tuple[str, Dict[str, Any]]] = []
    update = item.get("updateMessage")
    if isinstance(update, dict):
        group_change = update.get("groupChange")
        if isinstance(group_change, dict):
            updates = group_change.get("updates")
            if isinstance(updates, list):
                for entry in updates:
                    if not isinstance(entry, dict):
                        continue
                    for update_type, payload in entry.items():
                        if update_type not in GROUP_UPDATE_KEYS:
                            continue
                        entries.append((update_type, payload if isinstance(payload, dict) else {}))

    if entries:
        return entries

    for update_type in GROUP_UPDATE_KEYS:
        found = find_first_key(item, {update_type})
        if isinstance(found, dict):
            entries.append((update_type, found))
    return entries


def first_scalar_from_keys(obj: Any, keys: Sequence[str]) -> Optional[str]:
    if not isinstance(obj, dict):
        return None
    for key in keys:
        value = obj.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            s = str(value).strip()
            if s:
                return s
    for key in keys:
        value = find_first_key(obj, {key})
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            s = str(value).strip()
            if s:
                return s
    return None


def item_author_id(item: Dict[str, Any]) -> Optional[str]:
    return as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))


def group_update_actor_id(update_type: str, payload: Dict[str, Any], item: Dict[str, Any]) -> Optional[str]:
    keys_by_type = {
        "groupMemberRemovedUpdate": ("removerAci", "updaterAci"),
    }
    candidate_keys = keys_by_type.get(update_type, ("updaterAci", "editorAci", "removerAci"))
    actor_id = first_scalar_from_keys(payload, candidate_keys)
    if actor_id:
        return actor_id
    return item_author_id(item)


def participant_display_from_id(
    raw_id: Optional[str],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    fallback: str = "this member",
    own_label: str = "You",
) -> str:
    if raw_id and value_matches_any(raw_id, own_values):
        return own_label
    if raw_id:
        for value in normalize_match_values(raw_id):
            hit = recipient_lookup.get(value)
            if hit:
                rid, recipient = hit
                return display_name_from_recipient(recipient, None, fallback=f"Recipient {rid}")
    return fallback


def group_update_actor_display(
    update_type: str,
    payload: Dict[str, Any],
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> str:

    payload_actor_id = group_update_actor_id(update_type, payload, item)
    actor = participant_display_from_id(
        payload_actor_id,
        chat_id,
        chat_title,
        recipient_lookup,
        own_values,
        fallback="",
        own_label="You",
    )
    if actor:
        return actor

    author_id = item_author_id(item)
    if author_id and author_id != payload_actor_id:
        actor = participant_display_from_id(
            author_id,
            chat_id,
            chat_title,
            recipient_lookup,
            own_values,
            fallback="",
            own_label="You",
        )
        if actor:
            return actor

    if extract_direction(item) == "outgoing":
        return "You"

    return "Someone"


def group_update_access_level_label(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if s in {"ADMINISTRATOR", "ADMIN", "OWNER", "ONLY_ADMINS"}:
        return "Only admins"
    if s in {"MEMBER", "MEMBERS", "ALL", "ALL_MEMBERS", "ANY"}:
        return "All members"
    cleaned = clean_text(raw) if isinstance(raw, str) else ""
    return cleaned or "All members"


def group_avatar_update_removed(payload: Dict[str, Any]) -> bool:
    trueish_keys = {
        "removed",
        "isRemoved",
        "wasRemoved",
        "avatarRemoved",
        "wasAvatarRemoved",
        "removedAvatar",
        "delete",
        "deleted",
        "isDeleted",
        "isRemoval",
    }
    for key in trueish_keys:
        value = payload.get(key)
        if value is True:
            return True
        if isinstance(value, str) and value.strip().lower() in {"true", "yes", "removed", "delete", "deleted"}:
            return True
    for key in ("newAvatar", "avatar", "avatarPath", "avatarFile"):
        if key in payload and not payload.get(key):
            return True
    return False


def direct_chat_id_for_participant(
    raw_id: Optional[str],
    direct_chat_by_value: Dict[str, str],
    own_values: set[str],
) -> str:

    if not raw_id or value_matches_any(raw_id, own_values):
        return ""
    for value in normalize_match_values(raw_id):
        chat_id = direct_chat_by_value.get(value)
        if chat_id:
            return chat_id
    return ""


def group_update_display_infos(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    direct_chat_by_value: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    infos: List[Dict[str, Any]] = []
    direct_chat_by_value = direct_chat_by_value or {}
    for update_type, payload in extract_group_change_update_entries(item):
        actor_id = group_update_actor_id(update_type, payload, item) or item_author_id(item) or ""
        actor = group_update_actor_display(
            update_type,
            payload,
            item,
            chat_id,
            chat_title,
            recipient_lookup,
            own_values,
        )
        actor_chat_id = direct_chat_id_for_participant(actor_id, direct_chat_by_value, own_values)
        target_id = ""
        target = ""
        icon = GROUP_UPDATE_ICON_BY_TYPE.get(update_type, GROUP_UPDATE_DEFAULT_ICON)
        description = ""

        if update_type == "groupCreationUpdate":
            text = f"{actor} created the group."

        elif update_type == "groupMemberRemovedUpdate":
            target_id = first_scalar_from_keys(payload, ("removedAci", "removedMemberAci", "memberAci")) or ""
            target = participant_display_from_id(target_id, chat_id, chat_title, recipient_lookup, own_values, own_label="you")
            text = f"{actor} removed {target}."

        elif update_type == "groupMemberAddedUpdate":
            target_id = first_scalar_from_keys(payload, ("newMemberAci", "addedAci", "memberAci")) or ""
            target = participant_display_from_id(target_id, chat_id, chat_title, recipient_lookup, own_values, own_label="you")
            text = f"{actor} added {target}."

        elif update_type == "groupAnnouncementOnlyChangeUpdate":
            announcement_only = payload.get("isAnnouncementOnly") is True
            if announcement_only:
                text = f"{actor} changed the group settings to only allow admins to send messages."
            else:
                text = f"{actor} changed the group settings to allow all members to send messages."

        elif update_type == "groupMemberLabelAccessLevelChangeUpdate":
            level = group_update_access_level_label(payload.get("accessLevel"))
            text = f"{actor} changed who can add member labels to \"{level}\"."

        elif update_type == "groupAttributesAccessLevelChangeUpdate":
            level = group_update_access_level_label(payload.get("accessLevel"))
            text = f"{actor} changed who can edit group info to \"{level}\"."

        elif update_type == "groupMembershipAccessLevelChangeUpdate":
            level = group_update_access_level_label(payload.get("accessLevel"))
            text = f"{actor} changed who can edit group membership to \"{level}\"."

        elif update_type == "groupInviteLinkEnabledUpdate":
            explicitly_disabled = payload.get("isEnabled") is False or payload.get("enabled") is False
            if explicitly_disabled:
                text = f"{actor} turned off the group link."
            else:
                text = f"{actor} turned on the group link with admin approval disabled."

        elif update_type == "groupInviteLinkAdminApprovalUpdate":
            requires_approval = payload.get("linkRequiresAdminApproval") is not False
            if requires_approval:
                text = f"{actor} enabled admin approval for the group link."
            else:
                text = f"{actor} disabled admin approval for the group link."

        elif update_type == "groupAdminStatusUpdate":
            target_id = first_scalar_from_keys(payload, ("memberAci", "aci", "updatedMemberAci")) or ""
            target = participant_display_from_id(target_id, chat_id, chat_title, recipient_lookup, own_values, own_label="you")
            if payload.get("wasAdminStatusGranted") is True:
                text = f"{actor} made {target} an admin."
            else:
                text = f"{actor} revoked admin privileges from {target}."

        elif update_type == "groupDescriptionUpdate":
            description = clean_text(payload.get("newDescription"))
            if "newDescription" in payload and not description:
                text = f"{actor} removed the group description."
            else:
                text = f"{actor} changed the group description."

        elif update_type == "groupNameUpdate":
            new_name = clean_text(payload.get("newGroupName")) or clean_text(payload.get("newName")) or clean_text(payload.get("newTitle"))
            text = f"{actor} changed the group name to \"{new_name}\"." if new_name else f"{actor} changed the group name."

        elif update_type == "groupAvatarUpdate":
            if group_avatar_update_removed(payload):
                text = f"{actor} removed the group avatar."
            else:
                text = f"{actor} changed the group avatar."

        else:
            text = f"{actor} updated the group."

        target_chat_id = direct_chat_id_for_participant(target_id, direct_chat_by_value, own_values)
        infos.append({
            "type": update_type,
            "icon": icon,
            "text": text,
            "actor": actor,
            "actorId": actor_id,
            "actorChatId": actor_chat_id,
            "target": target,
            "targetId": target_id,
            "targetChatId": target_chat_id,
            "description": description,
        })
    return infos


def message_date_summary(messages_by_chat: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    timestamps = [
        int(m.get("ts") or 0)
        for messages in messages_by_chat.values()
        for m in messages
        if int(m.get("ts") or 0) > 0
    ]
    first_ts = min(timestamps) if timestamps else 0
    last_ts = max(timestamps) if timestamps else 0
    return {
        "firstMessageTimestamp": first_ts,
        "lastMessageTimestamp": last_ts,
        "firstMessageDateText": date_full(first_ts) if first_ts else "N/A",
        "lastMessageDateText": date_full(last_ts) if last_ts else "N/A",
    }


PROFILE_USERNAME_KEYS = USERNAME_KEYS | {"usernameLinkHandle", "handle"}
PROFILE_PHONE_KEYS = PHONE_NAME_KEYS | {"phone", "phoneNumber", "e164"}


def first_nonempty(values: Sequence[str]) -> str:
    for value in values:
        value = clean_text(value)
        if value:
            return value
    return ""


def first_clean_value_from_objects(
    objects: Sequence[Optional[Dict[str, Any]]],
    keys: set[str],
    allow_phone: bool = False,
) -> str:
    for obj in objects:
        candidates = collect_name_candidates(obj, keys, allow_phone=allow_phone)
        value = first_nonempty(candidates)
        if value:
            return value
    return ""


def collect_profile_display_candidates(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:

    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):

        for left_key, right_key in (("profileGivenName", "profileFamilyName"),):
            left = clean_display_name_candidate(obj.get(left_key))
            right = clean_display_name_candidate(obj.get(right_key))
            full = " ".join(part for part in (left, right) if part).strip()
            if full:
                out.append(full)
        for key in ("profileName", "profileDisplayName"):
            cleaned = clean_display_name_candidate(obj.get(key))
            if cleaned:
                out.append(cleaned)

        profile = obj.get("profile")
        if isinstance(profile, dict):
            for left_key, right_key in (("given", "family"), ("givenName", "familyName"), ("firstName", "lastName")):
                left = clean_display_name_candidate(profile.get(left_key))
                right = clean_display_name_candidate(profile.get(right_key))
                full = " ".join(part for part in (left, right) if part).strip()
                if full:
                    out.append(full)
            for key in ("name", "displayName", "profileName"):
                cleaned = clean_display_name_candidate(profile.get(key))
                if cleaned:
                    out.append(cleaned)

        for value in obj.values():
            if isinstance(value, (dict, list)):
                out.extend(collect_profile_display_candidates(value, depth + 1, max_depth))
    elif isinstance(obj, list):
        for value in obj:
            out.extend(collect_profile_display_candidates(value, depth + 1, max_depth))
    return dedupe_preserve_order(out)


def first_profile_display_name(recipient: Optional[Dict[str, Any]], chat: Optional[Dict[str, Any]]) -> str:
    for obj in (recipient, chat):
        value = first_nonempty(collect_profile_display_candidates(obj))
        if value:
            return value
    return ""


def first_start_chat_username(raw_items: Sequence[Dict[str, Any]]) -> str:
    ordered = sorted(raw_items, key=lambda item: (extract_timestamp(item) or 0, item.get("_line") or 0))
    for item in ordered:
        username = learned_profile_username(item)
        if username:
            return username
    return ""


def profile_identity_values(
    recipient_id: Optional[str],
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
) -> set[str]:
    values: set[str] = set()
    for raw in (recipient_id,):
        values.update(normalize_match_values(raw))
    for obj in (recipient, chat):
        if not isinstance(obj, dict):
            continue
        keys = RECIPIENT_MATCH_KEYS | MESSAGE_PARTICIPANT_KEYS | PROFILE_USERNAME_KEYS | PROFILE_PHONE_KEYS
        for raw in collect_strings_for_keys(obj, keys, max_depth=7):
            values.update(normalize_match_values(raw))
    return values


def group_member_role_label(role: Any) -> str:
    normalized = str(role or "").strip().upper()
    if normalized in {"ADMINISTRATOR", "ADMIN", "OWNER"}:
        return "Admin"
    return "Member"


def collect_group_membership_index(
    parsed: ParseResult,
    all_chat_ids: set[str],
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> List[Dict[str, Any]]:

    memberships: List[Dict[str, Any]] = []
    member_id_keys = {"userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "phoneNumber", "e164", "uuid"}
    for group_chat_id in sorted(all_chat_ids):
        group_chat = parsed.chats.get(group_chat_id, {"id": group_chat_id})
        raw_items = parsed.chat_items_by_chat_id.get(group_chat_id, [])
        group_rec_id, group_recipient = resolve_chat_recipient(
            chat_id=group_chat_id,
            chat=group_chat,
            recipient_lookup=recipient_lookup,
            raw_items=raw_items,
            own_values=own_values,
        )
        if not is_group_chat_record(group_recipient, group_chat):
            continue
        group_title = display_name_from_recipient(group_recipient, group_chat, fallback=f"Chat {group_chat_id}")
        snapshot = first_group_snapshot(group_recipient, group_chat)
        members = snapshot.get("members") if isinstance(snapshot, dict) else None
        if not isinstance(members, list):
            continue
        for member in members:
            if not isinstance(member, dict):
                continue
            member_values: set[str] = set()
            for raw in collect_strings_for_keys(member, member_id_keys, max_depth=4):
                member_values.update(normalize_match_values(raw))
            if not member_values:
                continue
            memberships.append({
                "chatId": group_chat_id,
                "title": group_title,
                "role": group_member_role_label(member.get("role")),
                "values": member_values,
            })
    return memberships


def common_groups_for_profile(
    profile_values: set[str],
    current_chat_id: Optional[str],
    group_memberships: Sequence[Dict[str, Any]],
) -> List[Dict[str, str]]:
    if not profile_values:
        return []
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for membership in group_memberships:
        if current_chat_id and str(membership.get("chatId") or "") == str(current_chat_id):
            continue
        member_values = membership.get("values")
        if not isinstance(member_values, set) or not (profile_values & member_values):
            continue
        group_id = str(membership.get("chatId") or "")
        if group_id in seen:
            continue
        seen.add(group_id)
        out.append({
            "chatId": group_id,
            "title": str(membership.get("title") or "Group"),
            "role": str(membership.get("role") or "Member"),
        })
    return out


def sensitive_value_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return str(value)


def collect_sensitive_metadata_for_profile(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    include_fields: set[str],
) -> List[Dict[str, str]]:

    selected = set(include_fields or set())
    if not selected:
        return []

    allowed = (SENSITIVE_FIELDS | SENSITIVE_PATH_HINTS) & selected
    if not allowed:
        return []

    rows: List[Dict[str, str]] = []
    seen: set[Tuple[str, str]] = set()

    def walk(obj: Any, path: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                child_path = f"{path}.{k}" if path else str(k)
                matched = (
                    child_path in allowed
                    or str(k) in allowed
                    or any(child_path.endswith(f".{allowed_path}") for allowed_path in allowed if "." in allowed_path)
                )
                if matched:
                    text = sensitive_value_to_text(v)
                    if text:
                        row = (child_path, text)
                        if row not in seen:
                            seen.add(row)
                            rows.append({"key": child_path, "value": text})
                if isinstance(v, (dict, list)):
                    walk(v, child_path)
        elif isinstance(obj, list):
            for index, v in enumerate(obj):
                child_path = f"{path}[{index}]" if path else f"[{index}]"
                if isinstance(v, (dict, list)):
                    walk(v, child_path)

    for obj in (recipient, chat):
        if isinstance(obj, dict):
            walk(obj)
    return rows


def build_chat_profile_metadata(
    recipient_id: Optional[str],
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    title: str,
    raw_items: Optional[Sequence[Dict[str, Any]]] = None,
    common_groups: Optional[Sequence[Dict[str, str]]] = None,
    include_sensitive_fields: Optional[set[str]] = None,
    recipient_lookup: Optional[Dict[str, Tuple[str, Dict[str, Any]]]] = None,
    own_values: Optional[set[str]] = None,
    direct_chat_by_value: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:

    objects: Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]] = (recipient, chat)
    nickname = first_nonempty(
        collect_signal_nickname_candidates(recipient)
        + collect_signal_nickname_candidates(chat)
    )
    profile_name = first_profile_display_name(recipient, chat)
    username = first_clean_value_from_objects(objects, PROFILE_USERNAME_KEYS)
    chat_start_username = first_start_chat_username(raw_items or [])
    phone_number = first_clean_value_from_objects(objects, PROFILE_PHONE_KEYS, allow_phone=True)
    note = first_contact_note(recipient, chat)

    is_group = is_group_chat_record(recipient, chat)
    is_self = is_self_recipient(recipient)
    account_type = "Note to Self" if is_self else ("Group chat" if is_group else "Signal contact")
    member_count, admin_count = group_member_counts(recipient, chat)
    group_members = group_member_rows_for_profile(
        recipient,
        chat,
        recipient_lookup or {},
        own_values or set(),
        direct_chat_by_value or {},
    ) if is_group else []
    group_description = group_description_text(recipient, chat) if is_group else ""
    signal_connection = bool(is_self or is_group or profile_name or username or chat_start_username or phone_number)

    return {
        "accountType": account_type,
        "displayName": title,
        "nickname": nickname,
        "profileName": profile_name,
        "username": username,
        "chatStartUsername": chat_start_username,
        "phoneNumber": phone_number,
        "recipientId": recipient_id or "",
        "contactNote": note,
        "isGroup": is_group,
        "memberCount": member_count,
        "adminCount": admin_count,
        "groupDescription": group_description,
        "groupAnnouncementsOnly": group_announcements_only(recipient, chat) if is_group else False,
        "groupWhoCanSendMessages": "Only Admins" if (group_announcements_only(recipient, chat) if is_group else False) else "Everyone",
        "groupMembers": group_members,
        "signalConnection": signal_connection,
        "commonGroups": list(common_groups or []),
        "sensitiveMetadata": collect_sensitive_metadata_for_profile(
            recipient,
            chat,
            include_sensitive_fields or set(),
        ),
    }


def extract_revisions(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    revisions = item.get("revisions")
    if isinstance(revisions, list):
        return [r for r in revisions if isinstance(r, dict)]
    return []


def has_revisions(item: Dict[str, Any]) -> bool:
    return bool(extract_revisions(item))


def extract_revision_original_timestamp(item: Dict[str, Any]) -> int:
    revisions = extract_revisions(item)
    if not revisions:
        return 0
    return extract_timestamp(revisions[0]) or 0


def extract_revision_latest_timestamp(item: Dict[str, Any]) -> int:
    revisions = extract_revisions(item)
    candidates = [extract_timestamp(item) or 0]
    candidates.extend(extract_timestamp(rev) or 0 for rev in revisions)
    return max(candidates) if candidates else 0


EDIT_TARGET_TIMESTAMP_KEYS = {
    "targetSentTimestamp",
    "targetTimestamp",
    "targetDateSent",
    "targetSentAt",
    "originalSentTimestamp",
    "originalTimestamp",
    "originalDateSent",
}

EDIT_TIMESTAMP_KEYS = {
    "editMessageTimestamp",
    "editTimestamp",
    "editedAt",
    "dateEdited",
}


def extract_edit_message_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        edit = update.get("editMessage")
        if isinstance(edit, dict):
            return edit
    edit = item.get("editMessage")
    if isinstance(edit, dict):
        return edit
    found = find_first_key(item, {"editMessage"})
    return found if isinstance(found, dict) else None


def extract_edit_target_timestamp(item: Dict[str, Any]) -> int:
    edit = extract_edit_message_update(item)
    if not isinstance(edit, dict):
        return 0
    for key in EDIT_TARGET_TIMESTAMP_KEYS:
        ts = parse_ts(edit.get(key))
        if ts:
            return ts
    for key in EDIT_TARGET_TIMESTAMP_KEYS:
        ts = parse_ts(find_first_key(edit, {key}))
        if ts:
            return ts
    return 0


def extract_edit_timestamp(item: Dict[str, Any]) -> int:
    edit = extract_edit_message_update(item)
    for obj in (edit, item):
        if not isinstance(obj, dict):
            continue
        for key in EDIT_TIMESTAMP_KEYS:
            ts = parse_ts(obj.get(key))
            if ts:
                return ts
        for key in EDIT_TIMESTAMP_KEYS:
            ts = parse_ts(find_first_key(obj, {key}))
            if ts:
                return ts
    return extract_timestamp(item) or 0


def message_has_edit_history(item: Dict[str, Any]) -> bool:
    if has_revisions(item):
        return True
    history = find_first_key(item, {"editHistory"})
    if isinstance(history, list) and history:
        return True
    if extract_edit_message_update(item):
        return True
    for key in EDIT_TIMESTAMP_KEYS:
        if parse_ts(find_first_key(item, {key})):
            return True
    return False


def edit_history_entry_from_raw(obj: Dict[str, Any], fallback_ts: int = 0) -> Dict[str, Any]:
    ts = extract_timestamp(obj) or fallback_ts or 0
    text = choose_message_text(obj)
    return {
        "text": text,
        "bodyRanges": extract_body_ranges(obj),
        "ts": int(ts or 0),
        "date": date_sep(ts) if ts else "",
        "time": time_short(ts) if ts else "",
        "attachments": [],
    }


def dedupe_edit_history_entries(entries: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[Tuple[str, int]] = set()
    for entry in entries:
        text_value = clean_text(entry.get("text"))
        ts_value = int(entry.get("ts") or 0)
        attachments = entry.get("attachments") if isinstance(entry.get("attachments"), list) else []
        if not text_value and not attachments:
            continue
        key = (text_value, ts_value)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "text": text_value,
            "bodyRanges": entry.get("bodyRanges") if isinstance(entry.get("bodyRanges"), list) else [],
            "ts": ts_value,
            "date": clean_text(entry.get("date")) or (date_sep(ts_value) if ts_value else ""),
            "time": clean_text(entry.get("time")) or (time_short(ts_value) if ts_value else ""),
            "attachments": attachments,
        })
    return out


def build_edit_history(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for rev in extract_revisions(item):
        entries.append(edit_history_entry_from_raw(rev))

    raw_history = find_first_key(item, {"editHistory"})
    if isinstance(raw_history, list):
        for entry in raw_history:
            if isinstance(entry, dict):
                entries.append(edit_history_entry_from_raw(entry))

    return dedupe_edit_history_entries(entries)


def edit_history_entry_from_message_model(msg: Dict[str, Any]) -> Dict[str, Any]:
    ts = int(msg.get("ts") or 0)
    return {
        "text": clean_text(msg.get("text")),
        "bodyRanges": msg.get("bodyRanges") if isinstance(msg.get("bodyRanges"), list) else [],
        "ts": ts,
        "date": clean_text(msg.get("date")) or (date_sep(ts) if ts else ""),
        "time": clean_text(msg.get("time")) or (time_short(ts) if ts else ""),
        "attachments": msg.get("attachments") if isinstance(msg.get("attachments"), list) else [],
    }


def edited_message_key(m: Dict[str, Any]) -> Tuple[str, str, str, int]:
    return (
        str(m.get("chatId") or ""),
        str(m.get("authorId") or ""),
        str(m.get("direction") or ""),
        int(m.get("editTargetTs") or m.get("ts") or 0),
    )


def coalesce_edited_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not messages:
        return messages

    best_edit_by_key: Dict[Tuple[str, str, str, int], Dict[str, Any]] = {}
    for msg in messages:
        if not msg.get("edited") or not int(msg.get("editTargetTs") or 0):
            continue
        key = edited_message_key(msg)
        previous = best_edit_by_key.get(key)
        if previous is None or (int(msg.get("editTimestamp") or 0), int(msg.get("line") or 0)) >= (int(previous.get("editTimestamp") or 0), int(previous.get("line") or 0)):
            best_edit_by_key[key] = msg

    if not best_edit_by_key:
        return messages

    out: List[Dict[str, Any]] = []
    emitted_edit_keys: set[Tuple[str, str, str, int]] = set()
    for msg in messages:
        key = edited_message_key(msg)
        replacement = best_edit_by_key.get(key)
        if replacement is not None:
            if key in emitted_edit_keys:
                continue
            emitted_edit_keys.add(key)


            original_line = int(msg.get("line") or replacement.get("line") or 0)
            replacement_line = int(replacement.get("line") or original_line or 0)
            original_entry = edit_history_entry_from_message_model(msg)
            replacement_history = replacement.get("editHistory") if isinstance(replacement.get("editHistory"), list) else []
            msg = {
                **replacement,
                "ts": int(replacement.get("editTargetTs") or replacement.get("ts") or 0),
                "line": min(original_line or replacement_line, replacement_line or original_line),
                "edited": True,
                "editHistory": dedupe_edit_history_entries([original_entry, *replacement_history]),
            }
        out.append(msg)
    return out


def collect_owner_about_candidates(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in OWNER_ABOUT_KEYS and isinstance(value, str):
                cleaned = clean_text(value)
                if cleaned and not looks_like_opaque_identifier(cleaned):
                    out.append(cleaned)
            if isinstance(value, (dict, list)):
                out.extend(collect_owner_about_candidates(value, depth + 1, max_depth))
    elif isinstance(obj, list):
        for value in obj:
            out.extend(collect_owner_about_candidates(value, depth + 1, max_depth))
    return dedupe_preserve_order(out)


def first_owner_about(account: Optional[Dict[str, Any]]) -> str:
    if not isinstance(account, dict):
        return ""
    return first_nonempty(collect_owner_about_candidates(account))


def build_owner_profile(parsed: ParseResult) -> Dict[str, Any]:
    account = parsed.account if isinstance(parsed.account, dict) else {}
    title = first_nonempty(
        collect_signal_nickname_candidates(account)
        + collect_joined_name_pairs(account)
        + collect_name_candidates(account, CONTACT_NAME_KEYS)
        + collect_name_candidates(account, PROFILE_NAME_KEYS)
    ) or "You"
    username = first_nonempty(collect_name_candidates(account, PROFILE_USERNAME_KEYS))
    phone = first_nonempty(collect_name_candidates(account, PROFILE_PHONE_KEYS, allow_phone=True))
    subtitle = username or phone or "Signal account"
    about = first_owner_about(account)
    return {
        "title": title,
        "subtitle": subtitle,
        "username": username,
        "phoneNumber": phone,
        "about": about,
        "avatar": avatar_initial(title),
        "avatarBg": DEFAULT_AVATAR_COLORS[0],
        "avatarFg": DEFAULT_AVATAR_COLORS[1],
    }


def bool_or_none(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        s = value.strip().lower()
        if s in {"true", "yes", "1", "on"}:
            return True
        if s in {"false", "no", "0", "off"}:
            return False
    return None


def parse_hhmm(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    try:
        n = int(value)
    except Exception:
        return ""
    if n < 0:
        return ""
    hour = n // 100
    minute = n % 100
    if hour > 23 or minute > 59:
        return ""
    suffix = "AM" if hour < 12 else "PM"
    hour12 = hour % 12 or 12
    return f"{hour12}:{minute:02d} {suffix}"


def compact_sensitive_rows(parsed: ParseResult, include_fields: set[str]) -> List[Dict[str, str]]:
    selected = set(include_fields or set())
    allowed = (SENSITIVE_FIELDS | SENSITIVE_PATH_HINTS) & selected
    if not allowed:
        return []
    rows: List[Dict[str, str]] = []
    seen: set[Tuple[str, str]] = set()

    def walk(obj: Any, path: str = "") -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                child_path = f"{path}.{key}" if path else str(key)
                matched = (
                    child_path in allowed
                    or str(key) in allowed
                    or any(child_path.endswith(f".{allowed_path}") for allowed_path in allowed if "." in allowed_path)
                )
                if matched:
                    text = sensitive_value_to_text(value)
                    if text:
                        row = (child_path, text)
                        if row not in seen:
                            seen.add(row)
                            rows.append({"key": child_path, "value": text})
                if isinstance(value, (dict, list)):
                    walk(value, child_path)
        elif isinstance(obj, list):
            for index, value in enumerate(obj):
                if isinstance(value, (dict, list)):
                    walk(value, f"{path}[{index}]" if path else f"[{index}]")

    for source in (parsed.metadata, parsed.account, parsed.version_records, parsed.unknown_records):
        walk(source)
    return rows[:200]


def compact_chat_row_model(chat: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(chat.get("id") or ""),
        "title": str(chat.get("title") or "Unknown"),
        "avatar": str(chat.get("avatar") or ""),
        "avatarImage": str(chat.get("avatarImage") or ""),
        "avatarBg": str(chat.get("avatarBg") or DEFAULT_AVATAR_COLORS[0]),
        "avatarFg": str(chat.get("avatarFg") or DEFAULT_AVATAR_COLORS[1]),
        "isNoteToSelf": bool(chat.get("isNoteToSelf")),
        "isGroup": bool(chat.get("isGroup")),
    }


def find_note_to_self_chat(chat_infos: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for chat in chat_infos:
        if chat.get("isNoteToSelf"):
            return chat
    return None


def chat_info_matches_values(chat: Dict[str, Any], values: set[str]) -> bool:
    if not values:
        return False
    match_values = chat.get("matchValues")
    if isinstance(match_values, list) and values & {str(v) for v in match_values}:
        return True
    for raw in (chat.get("id"), chat.get("recipientId")):
        if values & set(normalize_match_values(raw)):
            return True
    profile = chat.get("profileMeta") if isinstance(chat.get("profileMeta"), dict) else {}
    for raw in (profile.get("recipientId"), profile.get("phoneNumber"), profile.get("username")):
        if values & set(normalize_match_values(raw)):
            return True
    return False


def chat_row_for_values(values: set[str], chat_infos: Sequence[Dict[str, Any]], own_values: Optional[set[str]] = None) -> Optional[Dict[str, Any]]:
    own_values = own_values or set()
    if values & own_values:
        own_chat = find_note_to_self_chat(chat_infos)
        if own_chat:
            return compact_chat_row_model(own_chat)
    for chat in chat_infos:
        if chat_info_matches_values(chat, values):
            return compact_chat_row_model(chat)
    return None


def folder_chat_rows_for_values(raw_values: Sequence[Any], chat_infos: Sequence[Dict[str, Any]], own_values: set[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_values:
        values: set[str] = set()
        for nested in iter_folder_member_values(raw):
            values.update(normalize_match_values(nested))
        if not values:
            values.update(normalize_match_values(raw))
        row = chat_row_for_values(values, chat_infos, own_values)
        if not row:
            continue
        row_id = row.get("id") or row.get("title") or ""
        if row_id in seen:
            continue
        seen.add(str(row_id))
        rows.append(row)
    return rows


def notification_allowed_member_values(member: Any) -> set[str]:
    values: set[str] = set()
    member_id_keys = {"recipientId", "recipient_id", "id", "uuid", "aci", "pni", "serviceId", "phoneNumber", "e164", "userId"}
    if isinstance(member, (str, int, float)) and not isinstance(member, bool):
        values.update(normalize_match_values(member))
    elif isinstance(member, dict):
        nested_id = get_record_id(member)
        if nested_id:
            values.update(normalize_match_values(nested_id))
        for raw in collect_strings_for_keys(member, member_id_keys, max_depth=5):
            values.update(normalize_match_values(raw))
    return values


def schedule_days_label(days: Any) -> str:
    if not isinstance(days, list) or not days:
        return ""
    cleaned = [str(d).strip().title()[:3] for d in days if str(d).strip()]
    canonical = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"}
    if canonical.issubset(set(cleaned)) and len(set(cleaned)) >= 7:
        return "Daily"
    return ", ".join(cleaned[:7])


def notification_profile_model(profile: Dict[str, Any], chat_infos: Sequence[Dict[str, Any]], own_values: set[str]) -> Dict[str, Any]:
    start = parse_hhmm(profile.get("scheduleStartTime"))
    end = parse_hhmm(profile.get("scheduleEndTime"))
    raw_allowed = profile.get("allowedMembers") if isinstance(profile.get("allowedMembers"), list) else []
    allowed_rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for member in raw_allowed:
        values = notification_allowed_member_values(member)
        row = chat_row_for_values(values, chat_infos, own_values)
        if row:
            row_id = str(row.get("id") or row.get("title") or "")
            if row_id and row_id not in seen:
                seen.add(row_id)
                allowed_rows.append(row)
            continue
        if isinstance(member, dict):
            title = first_nonempty(
                collect_signal_nickname_candidates(member)
                + collect_joined_name_pairs(member)
                + collect_name_candidates(member, CONTACT_NAME_KEYS)
                + collect_name_candidates(member, PROFILE_NAME_KEYS)
                + collect_name_candidates(member, PHONE_NAME_KEYS, allow_phone=True)
            )
            if title:
                key = title.casefold()
                if key not in seen:
                    seen.add(key)
                    allowed_rows.append({
                        "id": "",
                        "title": title,
                        "avatar": avatar_initial(title),
                        "avatarImage": "",
                        "avatarBg": DEFAULT_AVATAR_COLORS[0],
                        "avatarFg": DEFAULT_AVATAR_COLORS[1],
                        "isNoteToSelf": False,
                        "isGroup": False,
                    })
    return {
        "name": clean_text(profile.get("name")) or "Notification profile",
        "emoji": clean_text(profile.get("emoji")),
        "color": profile.get("color"),
        "createdAt": parse_ts(profile.get("createdAtMs")) or 0,
        "allowAllCalls": bool_or_none(profile.get("allowAllCalls")),
        "allowAllMentions": bool_or_none(profile.get("allowAllMentions")),
        "allowedMembersCount": len(raw_allowed),
        "allowedMembers": allowed_rows,
        "scheduleEnabled": bool_or_none(profile.get("scheduleEnabled")),
        "scheduleStart": start,
        "scheduleEnd": end,
        "scheduleDays": schedule_days_label(profile.get("scheduleDaysEnabled")),
        "id": as_str_id(profile.get("id")) or short_hash_text(json.dumps(profile, sort_keys=True, default=str), 10),
    }


def count_word(n: int, singular: str, plural: str) -> str:
    if n == 0:
        return "None"
    if n == 1:
        return f"One {singular}"
    return f"{n} {plural}"


def phone_number_sharing_label(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return "Everyone"
    if s in {"NOBODY", "NO_ONE", "NONE", "HIDDEN", "NEVER"}:
        return "Nobody"
    return "Everyone"


def phone_number_discoverability_label(raw: Any) -> str:
    value = bool_or_none(raw)
    if value is True:
        return "Nobody"
    if value is False:
        return "Everyone"
    s = str(raw or "").strip().upper()
    if s in {"NOBODY", "NO_ONE", "NONE", "NOT_DISCOVERABLE", "DISABLED", "FALSE"}:
        return "Nobody"
    return "Everyone"


def story_view_receipts_enabled(account: Optional[Dict[str, Any]], settings: Dict[str, Any]) -> bool:
    for source in (account, settings):
        if not isinstance(source, dict):
            continue
        value = find_first_key(source, {"storyViewReceiptsEnabled"})
        parsed = bool_or_none(value)
        if parsed is not None:
            return parsed
    return False


def build_settings_model(
    parsed: ParseResult,
    options: BuildOptions,
    chat_folders: Sequence[Dict[str, Any]],
    chat_infos: Sequence[Dict[str, Any]],
    own_values: set[str],
) -> Dict[str, Any]:
    settings = dict(parsed.global_settings or {})
    backup_ts = parse_ts(settings.get("backupTimeMs")) or 0
    blocked_chats = [compact_chat_row_model(chat) for chat in chat_infos if chat.get("blocked")]
    blocked_count = len(blocked_chats)
    active_timers = sum(1 for chat in chat_infos if int(chat.get("expirationTimerMs") or 0) > 0)
    owner = build_owner_profile(parsed)
    universal_seconds = value_as_int(settings.get("universalExpireTimerSeconds"))
    universal_ms = universal_seconds * 1000 if universal_seconds else value_as_int(settings.get("universalExpireTimer"))
    notification_profiles = [notification_profile_model(p, chat_infos, own_values) for p in parsed.notification_profiles]
    sharing_label = phone_number_sharing_label(settings.get("phoneNumberSharingMode"))
    discovery_label = phone_number_discoverability_label(settings.get("notDiscoverableByPhoneNumber"))
    folder_count = len(chat_folders)
    return {
        "version": str(settings.get("version") or ""),
        "backupTimeMs": int(settings.get("backupTimeMs") or 0) if value_as_int(settings.get("backupTimeMs")) is not None else 0,
        "backupTimestamp": backup_ts,
        "backupDateText": date_full(backup_ts) if backup_ts else "N/A",
        "backupTimeText": time_short(backup_ts) if backup_ts else "N/A",
        "currentAppVersion": clean_text(settings.get("currentAppVersion")) or "N/A",
        "totalLines": parsed.total_lines,
        "chatCount": len(chat_infos),
        "messageCount": sum(len(v) for v in parsed.chat_items_by_chat_id.values()),
        "appTheme": clean_text(settings.get("appTheme")) or "N/A",
        "bubbleColorPreset": clean_text(settings.get("bubbleColorPreset")) or "N/A",
        "linkPreviews": bool_or_none(settings.get("linkPreviews")),
        "preferContactAvatars": bool_or_none(settings.get("preferContactAvatars")),
        "keepMutedChatsArchived": bool_or_none(settings.get("keepMutedChatsArchived")),
        "chatFolderCount": folder_count,
        "chatFolderSummary": f"{folder_count} folder" + ("" if folder_count == 1 else "s"),
        "notificationProfiles": notification_profiles,
        "notificationProfileSummary": count_word(len(notification_profiles), "profile", "profiles"),
        "phoneNumber": owner.get("phoneNumber") or "N/A",
        "blockedCount": blocked_count,
        "blockedUsers": blocked_chats,
        "universalExpireTimerMs": int(universal_ms or 0),
        "universalExpireTimerText": format_duration_ms(int(universal_ms or 0)) if universal_ms else "Off",
        "activeDisappearingChatCount": active_timers,
        "storiesEnabled": story_view_receipts_enabled(parsed.account, settings),
        "displayBadgesOnProfile": bool_or_none(settings.get("displayBadgesOnProfile")),
        "phoneNumberSharingMode": sharing_label,
        "phoneNumberDiscoverability": discovery_label,
        "defaultSentMediaQuality": clean_text(settings.get("defaultSentMediaQuality")) or "N/A",
        "sensitiveMetadata": compact_sensitive_rows(parsed, options.include_sensitive_fields),
    }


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

def build_archive_model(parsed: ParseResult, options: BuildOptions) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    log("Scanning files/ and indexing media by name, size, path, and hash...")
    media_indexes = build_media_indexes(parsed.input_dir)
    log(f"Indexed {len(media_indexes.files)} media file(s) from files/.")

    log(f"Building recipient lookup from {len(parsed.recipients)} recipient record(s)...")
    recipient_lookup = build_recipient_lookup(parsed.recipients)
    own_values = own_match_values(parsed.account, parsed.recipients)

    used_slugs: set[str] = set()
    chat_infos: List[Dict[str, Any]] = []
    messages_by_chat: Dict[str, List[Dict[str, Any]]] = {}
    media_failures: List[Dict[str, Any]] = []

    root_media_dir = options.output_dir / "resources" / "media"

    all_chat_ids = set(parsed.chats.keys()) | set(parsed.chat_items_by_chat_id.keys())
    if options.selected_chat_ids is not None:
        all_chat_ids = {cid for cid in all_chat_ids if cid in options.selected_chat_ids}
    chat_id_list = sorted(all_chat_ids)
    log(f"Preparing {len(chat_id_list)} chat(s) for the archive...")

    log("Building group membership index...")
    group_membership_index = collect_group_membership_index(parsed, all_chat_ids, recipient_lookup, own_values)

    direct_chat_by_value: Dict[str, str] = {}
    for lookup_chat_id in chat_id_list:
        lookup_chat = parsed.chats.get(lookup_chat_id, {"id": lookup_chat_id})
        lookup_items = parsed.chat_items_by_chat_id.get(lookup_chat_id, [])
        lookup_rec_id, lookup_recipient = resolve_chat_recipient(
            chat_id=lookup_chat_id,
            chat=lookup_chat,
            recipient_lookup=recipient_lookup,
            raw_items=lookup_items,
            own_values=own_values,
        )
        if is_group_chat_record(lookup_recipient, lookup_chat) or is_self_recipient(lookup_recipient):
            continue
        for value in profile_identity_values(lookup_rec_id, lookup_recipient, lookup_chat):
            direct_chat_by_value.setdefault(value, lookup_chat_id)

    chat_folder_defs: List[Dict[str, Any]] = []
    chat_folder_match_sets: Dict[str, set[str]] = {}
    used_folder_ids: set[str] = set()
    visible_folder_index = 0
    log(f"Resolving {len(parsed.chat_folders)} chat folder record(s)...")
    for folder_key, folder in parsed.chat_folders.items():
        if not isinstance(folder, dict):
            continue
        if not should_render_chat_folder(folder):
            continue
        visible_folder_index += 1
        name = chat_folder_display_name(folder, fallback=f"Folder {visible_folder_index}")
        folder_id = unique_slug(
            f"folder-{short_hash_text(str(folder_key) + ':' + name, 10)}",
            used_folder_ids,
            fallback=f"folder-{visible_folder_index}",
        )
        included_raw = chat_folder_included_recipient_values(folder)
        excluded_raw = list(iter_folder_member_values(folder.get("excludedRecipientIds"))) if "excludedRecipientIds" in folder else []
        included_values: set[str] = set()
        for raw_value in included_raw:
            included_values.update(normalize_match_values(raw_value))
        chat_folder_defs.append({
            "id": folder_id,
            "name": name,
            "includedRaw": [str(v) for v in included_raw],
            "excludedRaw": [str(v) for v in excluded_raw],
            "includedChats": [],
            "excludedChats": [],
            "showOnlyUnread": bool_or_none(folder.get("showOnlyUnread")),
            "showMutedChats": bool_or_none(folder.get("showMutedChats")),
        })
        chat_folder_match_sets[folder_id] = included_values

    for chat_index, chat_id in enumerate(chat_id_list, start=1):
        chat = parsed.chats.get(chat_id, {"id": chat_id})
        raw_items = parsed.chat_items_by_chat_id.get(chat_id, [])
        rec_id, recipient = resolve_chat_recipient(
            chat_id=chat_id,
            chat=chat,
            recipient_lookup=recipient_lookup,
            raw_items=raw_items,
            own_values=own_values,
        )
        title = display_name_from_recipient(recipient, chat, fallback=f"Chat {chat_id}")
        log(f"Processing chat {chat_index}/{len(chat_id_list)}: {title} ({len(raw_items)} item(s))")
        contact_note = first_contact_note(recipient, chat)
        chat_match_values = chat_folder_match_values(chat_id, chat, rec_id, recipient)
        folder_ids = [
            folder_def["id"]
            for folder_def in chat_folder_defs
            if chat_match_values & chat_folder_match_sets.get(folder_def["id"], set())
        ]
        avatar_text = avatar_text_from_recipient(recipient, chat, title)
        avatar_image = avatar_image_from_recipient(recipient, chat)
        avatar_color_key = normalize_avatar_color_key(avatar_color_key_from_record(recipient, chat))
        avatar_bg, avatar_fg = avatar_colors_from_key(avatar_color_key)
        raw_chat_color = chat.get("bubbleColorPreset") if isinstance(chat, dict) else None
        if raw_chat_color is None:
            raw_chat_color = find_first_key(chat, {"bubbleColorPreset"}) if isinstance(chat, dict) else None
        chat_color_preset = clean_text(raw_chat_color) or clean_text(parsed.global_settings.get("bubbleColorPreset")) or "Default"
        slug = unique_slug(title, used_slugs, fallback=f"chat-{short_hash_text(chat_id, 8)}")

        single_media_dir = options.output_dir / "chats" / slug / "_assets" / "media"
        message_author_by_ts = build_message_author_display_index(
            raw_items=raw_items,
            chat_id=chat_id,
            chat_title=title,
            recipient_lookup=recipient_lookup,
            own_values=own_values,
        )
        msg_out: List[Dict[str, Any]] = []
        for n, item in enumerate(raw_items, start=1):
            ts = extract_timestamp(item)
            raw_ts = ts or 0
            revision_original_ts = extract_revision_original_timestamp(item)
            revision_latest_ts = extract_revision_latest_timestamp(item) if revision_original_ts else 0
            edit_target_ts = revision_original_ts or extract_edit_target_timestamp(item)
            is_edited_message = message_has_edit_history(item)
            edit_timestamp = revision_latest_ts or (extract_edit_timestamp(item) if is_edited_message else 0)
            if edit_target_ts:
                ts = edit_target_ts
            direction = extract_direction(item)
            kind = detect_item_kind(item)
            call_info: Dict[str, Any] = {}
            autodelete_info: Dict[str, Any] = {}
            safety_info: Dict[str, Any] = {}
            message_request_info: Dict[str, Any] = {}
            block_status_info: Dict[str, Any] = {}
            start_chat_info: Dict[str, Any] = {}
            pin_message_info: Dict[str, Any] = {}
            deleted_info: Dict[str, Any] = {}
            profile_change_info: Dict[str, Any] = {}
            group_creation_info: Dict[str, Any] = {}
            group_update_infos: List[Dict[str, Any]] = []
            if kind == "call":
                ts = extract_call_timestamp(item) or ts
                call_info = call_display_info(item, direction, ts)
                text = str(call_info.get("text") or "Call")
            elif kind == "autodelete":
                autodelete_info = autodelete_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(autodelete_info.get("text") or "Disappearing message timer changed")
            elif kind == "safety_verified":
                safety_info = safety_number_verified_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(safety_info.get("text") or f"You marked your Safety Number with {title} as verified")
            elif kind == "message_request_accepted":
                message_request_info = message_request_accepted_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(message_request_info.get("text") or f"You accepted {title}'s message request")
            elif kind == "block_status":
                block_status_info = block_status_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(block_status_info.get("text") or "You updated this person's blocked status")
            elif kind == "start_chat":
                start_chat_info = start_chat_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(start_chat_info.get("text") or "You started this chat")
            elif kind == "pin_message":
                pin_message_info = pin_message_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(pin_message_info.get("text") or "You pinned a message")
            elif kind == "deleted":
                deleted_info = deleted_message_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(deleted_info.get("text") or "You deleted this message")
            elif kind == "profile_change":
                profile_change_info = profile_change_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(profile_change_info.get("text") or "Safety Number has changed")
            elif kind == "group_update":
                group_update_infos = group_update_display_infos(item, chat_id, title, recipient_lookup, own_values, direct_chat_by_value)
                text = str((group_update_infos[0].get("text") if group_update_infos else "") or "Group update")
            elif kind == "group_creation":
                group_creation_info = group_creation_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(group_creation_info.get("text") or "Group created")
            else:
                text = choose_message_text(item)

            if kind == "group_update":
                base_msg_id = as_str_id(item.get("id")) or f"{chat_id}-{item.get('_line', n)}-{n}"
                send_status = extract_outgoing_send_status(item)
                if not group_update_infos:
                    group_update_infos = [{"type": "groupUpdate", "icon": GROUP_UPDATE_DEFAULT_ICON, "text": "Group update", "actor": "", "description": ""}]
                for update_index, group_update_info in enumerate(group_update_infos, start=1):
                    msg_out.append({
                        "id": f"{base_msg_id}-group-update-{update_index}",
                        "line": item.get("_line"),
                        "chatId": chat_id,
                        "authorId": as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"})),
                        "authorName": source_message_author_display(item, chat_id, title, recipient_lookup, own_values),
                        "ts": ts or 0,
                        "date": date_sep(ts),
                        "time": time_short(ts) if ts else "N/A",
                        "direction": direction,
                        "kind": kind,
                        "sendStatus": send_status,
                        "sendStatusDetails": outgoing_send_status_entries(item),
                        "timestampMeta": message_timestamp_metadata(item),
                        "edited": False,
                        "editTargetTs": 0,
                        "editTimestamp": 0,
                        "callState": "",
                        "callDirection": "",
                        "callType": "",
                        "callAccepted": False,
                        "callListLabel": "",
                        "callListText": "",
                        "autodeleteEnabled": False,
                        "autodeleteDurationMs": 0,
                        "safetyVerified": False,
                        "messageRequestAccepted": False,
                        "blockStatusType": "",
                        "blockStatusBlocked": False,
                        "startChatUsername": "",
                        "pinTargetTs": 0,
                        "pinTargetAuthorId": "",
                        "isPinnedTarget": False,
                        "pinPinnedAtTs": 0,
                        "pinExpiresAtTs": 0,
                        "deletedBy": "",
                        "profileChangePreviousName": "",
                        "profileChangeNewName": "",
                        "profileChangeSafetyText": "",
                        "profileChangeNameText": "",
                        "groupCreationActor": "",
                        "groupUpdateType": str(group_update_info.get("type") or ""),
                        "groupUpdateIcon": str(group_update_info.get("icon") or GROUP_UPDATE_DEFAULT_ICON),
                        "groupUpdateActor": str(group_update_info.get("actor") or ""),
                        "groupUpdateActorId": str(group_update_info.get("actorId") or ""),
                        "groupUpdateActorChatId": str(group_update_info.get("actorChatId") or ""),
                        "groupUpdateTarget": str(group_update_info.get("target") or ""),
                        "groupUpdateTargetId": str(group_update_info.get("targetId") or ""),
                        "groupUpdateTargetChatId": str(group_update_info.get("targetChatId") or ""),
                        "groupUpdateDescription": str(group_update_info.get("description") or ""),
                        "text": str(group_update_info.get("text") or "Group update"),
                        "stickerEmoji": "",
                        "attachments": [],
                        "quote": None,
                        "reactions": [],
                        "links": [],
                        "bodyRanges": [],
                        "editHistory": [],
                    })
                continue

            attachments = transform_attachments(
                item=item,
                input_dir=parsed.input_dir,
                indexes=media_indexes,
                root_media_dir=root_media_dir,
                single_media_dir=single_media_dir,
                copy_media=options.copy_media,
                media_failures=media_failures,
            )

            if not text and kind in {"deleted", "unsupported", "system"}:
                text = kind.capitalize()

            msg_id = as_str_id(item.get("id")) or f"{chat_id}-{item.get('_line', n)}-{n}"
            send_status = extract_outgoing_send_status(item)
            msg_out.append({
                "id": msg_id,
                "line": item.get("_line"),
                "chatId": chat_id,
                "authorId": as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"})),
                "authorName": source_message_author_display(item, chat_id, title, recipient_lookup, own_values),
                "ts": ts or 0,
                "date": date_sep(ts),
                "time": time_short(ts) if ts else "N/A",
                "direction": direction,
                "kind": kind,
                "sendStatus": send_status,
                "sendStatusDetails": outgoing_send_status_entries(item),
                "timestampMeta": message_timestamp_metadata(item),
                "edited": bool(is_edited_message),
                "editTargetTs": int(edit_target_ts or 0),
                "editTimestamp": int(edit_timestamp or raw_ts or 0),
                "callState": call_info.get("state", ""),
                "callDirection": call_info.get("callDirection", ""),
                "callType": call_info.get("callType", ""),
                "callAccepted": bool(call_info.get("accepted", False)),
                "callListLabel": call_info.get("listLabel", ""),
                "callListText": call_info.get("listText", ""),
                "autodeleteEnabled": bool(autodelete_info.get("enabled", False)),
                "autodeleteDurationMs": int(autodelete_info.get("durationMs") or 0),
                "safetyVerified": bool(safety_info),
                "messageRequestAccepted": bool(message_request_info),
                "blockStatusType": str(block_status_info.get("type") or ""),
                "blockStatusBlocked": bool(block_status_info.get("blocked", False)),
                "startChatUsername": str(start_chat_info.get("username") or ""),
                "pinTargetTs": int(pin_message_info.get("targetTs") or 0),
                "pinTargetAuthorId": str(pin_message_info.get("targetAuthorId") or ""),
                "isPinnedTarget": bool(extract_pin_details(item)),
                "pinPinnedAtTs": int(pin_details_pinned_at_ts(item) or 0),
                "pinExpiresAtTs": int(pin_details_expires_at_ts(item) or 0),
                "deletedBy": str(deleted_info.get("actor") or ""),
                "profileChangePreviousName": str(profile_change_info.get("previousName") or ""),
                "profileChangeNewName": str(profile_change_info.get("newName") or ""),
                "profileChangeSafetyText": str(profile_change_info.get("safetyText") or ""),
                "profileChangeNameText": str(profile_change_info.get("nameText") or ""),
                "groupCreationActor": str(group_creation_info.get("actor") or ""),
                "groupUpdateType": "",
                "groupUpdateIcon": "",
                "groupUpdateActor": "",
                "groupUpdateActorId": "",
                "groupUpdateActorChatId": "",
                "groupUpdateTarget": "",
                "groupUpdateTargetId": "",
                "groupUpdateTargetChatId": "",
                "groupUpdateDescription": "",
                "text": "" if kind == "sticker" and attachments else text,
                "stickerEmoji": sticker_emoji_from_item(item) if kind == "sticker" else "",
                "bodyRanges": extract_body_ranges(item) if text else [],
                "attachments": attachments,
                "quote": extract_quote(
                    item,
                    chat_id=chat_id,
                    chat_title=title,
                    recipient_lookup=recipient_lookup,
                    own_values=own_values,
                    message_author_by_ts=message_author_by_ts,
                ),
                "reactions": extract_reactions(item),
                "links": extract_links_for_message(item, text, attachments) if kind == "message" else [],
                "editHistory": build_edit_history(item),
            })

        msg_out = coalesce_edited_messages(msg_out)
        msg_out.sort(key=lambda m: (m.get("ts") or 0, m.get("line") or 0))
        messages_by_chat[chat_id] = msg_out
        pinned_messages = build_pinned_messages_for_chat(msg_out, chat_id, title, recipient_lookup, own_values)

        last_msg = msg_out[-1] if msg_out else None
        first_msg = msg_out[0] if msg_out else None
        last_ts = int(last_msg.get("ts") or 0) if last_msg else 0
        first_ts = int(first_msg.get("ts") or 0) if first_msg else 0
        last_preview = preview_text(last_msg) if last_msg else "No messages"
        last_status = str(last_msg.get("sendStatus") or "") if last_msg else ""
        chat_timer_ms = chat_expiration_timer_ms(chat, recipient)
        pin_order = pinned_order(chat)
        call_count = sum(1 for m in msg_out if m.get("kind") == "call")
        attachment_count = sum(len(m.get("attachments") or []) for m in msg_out)
        message_request_accepted = any(m.get("kind") == "message_request_accepted" for m in msg_out)
        profile_values = profile_identity_values(rec_id, recipient, chat)
        common_groups = common_groups_for_profile(profile_values, chat_id, group_membership_index)
        registration = recipient_registration_info(recipient)
        blocked_event_timestamps = [int(m.get("ts") or 0) for m in msg_out if m.get("kind") == "block_status" and m.get("blockStatusBlocked")]
        blocked_ts = max(blocked_event_timestamps) if blocked_event_timestamps else recipient_blocked_timestamp(recipient)

        chat_infos.append({
            "id": chat_id,
            "slug": slug,
            "title": title,
            "recipientId": rec_id,
            "contactNote": contact_note,
            "profileMeta": build_chat_profile_metadata(
                rec_id,
                recipient,
                chat,
                title,
                raw_items=raw_items,
                common_groups=common_groups,
                include_sensitive_fields=options.include_sensitive_fields,
                recipient_lookup=recipient_lookup,
                own_values=own_values,
                direct_chat_by_value=direct_chat_by_value,
            ),
            "isNoteToSelf": is_self_recipient(recipient),
            "isGroup": is_group_chat_record(recipient, chat),
            "blocked": recipient_is_blocked(recipient),
            "blockedTimestamp": int(blocked_ts or 0),
            "messageRequestAccepted": message_request_accepted,
            "avatar": avatar_text,
            "avatarImage": avatar_image,
            "avatarColor": avatar_color_key,
            "chatColorPreset": chat_color_preset,
            "avatarBg": avatar_bg,
            "avatarFg": avatar_fg,
            "pinned": is_pinned(chat),
            "pinnedOrder": pin_order,
            "pinnedMessage": pinned_messages[0] if pinned_messages else None,
            "pinnedMessages": pinned_messages,
            "folderIds": folder_ids,
            "matchValues": sorted(chat_match_values),
            "registered": bool(registration.get("registered", True)),
            "unregisteredTimestamp": int(registration.get("unregisteredTimestamp") or 0),
            "messageCount": len(msg_out),
            "callCount": call_count,
            "attachmentCount": attachment_count,
            "expirationTimerMs": int(chat_timer_ms or 0),
            "expirationTimerText": format_duration_ms(chat_timer_ms) if chat_timer_ms else "",
            "firstTimestamp": first_ts,
            "firstMessageDate": date_full(first_ts) if first_ts else "N/A",
            "lastTimestamp": last_ts,
            "lastDate": sidebar_date(last_ts),
            "lastFullDate": date_full(last_ts) if last_ts else "N/A",
            "lastPreview": last_preview,
            "lastStatus": last_status,
            "singlePath": f"chats/{slug}/chat-export.html",
        })

    chat_infos.sort(key=lambda c: (
        0 if c.get("pinned") else 1,
        c.get("pinnedOrder") if c.get("pinnedOrder") is not None else 999,
        -(c.get("lastTimestamp") or 0),
        c.get("title", "").lower(),
    ))

    for folder_def in chat_folder_defs:
        folder_def["includedChats"] = folder_chat_rows_for_values(folder_def.get("includedRaw") or [], chat_infos, own_values)
        folder_def["excludedChats"] = folder_chat_rows_for_values(folder_def.get("excludedRaw") or [], chat_infos, own_values)

    log("Building settings metadata and call history...")
    settings_meta = build_settings_model(parsed, options, chat_folder_defs, chat_infos, own_values)

    generated_at = _dt.datetime.now(_dt.timezone.utc)
    export_info = {
        "app": APP_NAME,
        "generatedAt": generated_at.isoformat(),
        "generatedDateText": date_full_from_dt(generated_at),
        "repoUrl": f"https://github.com/{PROJECT_REPO}",
        "releaseVersion": PROJECT_RELEASE,
        "totalLines": parsed.total_lines,
        "metadataKeys": sorted(parsed.metadata.keys()) if isinstance(parsed.metadata, dict) else [],
        "versionRecords": parsed.version_records,
        "chatFoldersPreserved": len(chat_folder_defs),
        "chatFoldersSkipped": len(parsed.chat_folders) - len(chat_folder_defs),
        "stickerPacksPreserved": len(parsed.sticker_packs),
        "maxInitialMessages": options.max_initial_messages,
        "mode": "root",
        **message_date_summary(messages_by_chat),
    }

    data = {
        "exportInfo": export_info,
        "chats": chat_infos,
        "chatFolders": chat_folder_defs,
        "ownerProfile": build_owner_profile(parsed),
        "settingsMeta": settings_meta,
        "messagesByChat": messages_by_chat,
        "calls": collect_calls(chat_infos, messages_by_chat),
    }
    data = apply_owner_visibility_policy(data, options.reveal_owner_details)
    debug = {
        "mediaFailures": media_failures,
        "mediaIndexed": len(media_indexes.files),
    }
    return data, messages_by_chat, debug


def preview_text(msg: Optional[Dict[str, Any]]) -> str:
    if not msg:
        return ""
    if msg.get("kind") == "call":
        return msg.get("text", "Call")[:140]
    if msg.get("kind") == "sticker":
        emoji = clean_text(msg.get("stickerEmoji"))
        return f"Sticker {emoji}".strip()[:180]
    text = clean_text(msg.get("text") or "")
    if not text and msg.get("attachments"):
        text = "Attachment"
    text = re.sub(r"\s+", " ", text).strip()
    return text[:180]


def call_sidebar_label(list_label: str) -> str:
    return "Outgoing" if list_label == "Unanswered" else list_label


def call_sidebar_text(display_label: str, short_date: str, count: int = 1) -> str:
    prefix = f"({count}) " if count > 1 else ""
    if short_date == "N/A":
        return f"{prefix}{display_label}".strip()
    return f"{prefix}{display_label} ‧ {short_date}"


def call_group_key(call: Dict[str, Any]) -> Tuple[str, str, str, str, str]:
    return (
        str(call.get("chatId") or ""),
        str(call.get("callListLabel") or ""),
        str(call.get("callState") or ""),
        str(call.get("callDirection") or ""),
        str(call.get("callType") or ""),
    )


def collect_calls(chat_infos: List[Dict[str, Any]], messages_by_chat: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    title_by_id = {c["id"]: c["title"] for c in chat_infos}
    calls: List[Dict[str, Any]] = []
    for cid, msgs in messages_by_chat.items():
        for m in msgs:
            if m.get("kind") == "call":
                ts = int(m.get("ts") or 0)
                list_label = str(m.get("callListLabel") or "Call")
                display_label = call_sidebar_label(list_label)
                short_date = sidebar_date(ts)
                calls.append({
                    "chatId": cid,
                    "title": title_by_id.get(cid, cid),
                    "ts": ts,
                    "date": m.get("date"),
                    "shortDate": short_date,
                    "text": m.get("text"),
                    "callListLabel": list_label,
                    "callSidebarLabel": display_label,
                    "callListText": call_sidebar_text(display_label, short_date, 1),
                    "callState": m.get("callState", ""),
                    "callDirection": m.get("callDirection", ""),
                    "callType": m.get("callType", ""),
                    "callAccepted": bool(m.get("callAccepted", False)),
                    "callCount": 1,
                })

    calls.sort(key=lambda c: c.get("ts") or 0, reverse=True)

    grouped: List[Dict[str, Any]] = []
    active: Optional[Dict[str, Any]] = None
    active_key: Optional[Tuple[str, str, str, str, str]] = None
    active_oldest_ts = 0
    group_window_seconds = 15 * 60

    for call in calls:
        key = call_group_key(call)
        ts = int(call.get("ts") or 0)
        if (
            active is not None
            and active_key == key
            and int(active.get("ts") or 0)
            and ts
            and abs(int(active.get("ts") or 0) - ts) <= group_window_seconds
        ):
            active["callCount"] = int(active.get("callCount") or 1) + 1
            active["groupedCallTimestamps"] = [*active.get("groupedCallTimestamps", []), ts]
            active_oldest_ts = min(active_oldest_ts, ts)
            active["callListText"] = call_sidebar_text(
                str(active.get("callSidebarLabel") or active.get("callListLabel") or "Call"),
                str(active.get("shortDate") or "N/A"),
                int(active.get("callCount") or 1),
            )
            continue

        active = {**call, "groupedCallTimestamps": [ts] if ts else []}
        active_key = key
        active_oldest_ts = ts
        grouped.append(active)

    return grouped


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


def write_jsonl(path: Path, rows: Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def safe_js_json(data: Any) -> str:
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return s.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def write_data_js(path: Path, var_name: str, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"window.{var_name} = {safe_js_json(data)};\n", encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


RESOURCE_IMAGE_MANIFEST = {
    "icons": [
        "accept-message-request.png",
        "all-media.png",
        "audio.png",
        "audio-attachment.png",
        "attachment-file.png",
        "clipboard.png",
        "checkmark.png",
        "circled-x.png",
        "information.png",
        "autodelete-timer-off.png",
        "autodelete-timer-on.png",
        "blocked.png",
        "chat-bubble-hollow.png",
        "chat-bubble-filled.png",
        "gear-hollow.png",
        "gear-filled.png",
        "github.png",
        "folder.png",
        "key.png",
        "appearance.png",
        "notification.png",
        "lock.png",
        "pie-chart.png",
        "go-to-message.png",
        "list.png",
        "link.png",
        "magnifying-glass.png",
        "media.png",
        "megaphone.png",
        "message-check-one-hollow.png",
        "message-check-two-hollow.png",
        "message-check-two-filled.png",
        "minus-person.png",
        "people.png",
        "pin.png",
        "plus-person.png",
        "person.png",
        "signal-connection.png",
        "username.png",
        "notepad.png",
        "file.png",
        "phone-hollow.png",
        "phone-filled.png",
        "phone-hollow-red.png",
        "pencil.png",
        "safety-num-verified.png",
        "sort.png",
        "signal-certified-checkmark.png",
        "signal-chat-logo.png",
        "top-right-arrow.png",
    ],
    "avatars": [
        "note-to-self.png",
        "default-group-a100.png",
        "default-group-a110.png",
        "default-group-a120.png",
        "default-group-a130.png",
        "default-group-a140.png",
        "default-group-a150.png",
        "default-group-a160.png",
        "default-group-a170.png",
        "default-group-a180.png",
        "default-group-a190.png",
        "default-group-a200.png",
        "default-group-a210.png",
    ],
}


def script_resource_images_dir() -> Path:
    script_dir = Path(__file__).resolve().parent
    preferred = script_dir / "images"
    if preferred.exists():
        return preferred
    return Path.cwd() / "images"


def copy_resource_images(output_dir: Path) -> None:
    src_root = script_resource_images_dir()
    dest_root = output_dir / "resources" / "images"

    if dest_root.exists():
        shutil.rmtree(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)

    if not src_root.exists() or not src_root.is_dir():
        for section in RESOURCE_IMAGE_MANIFEST:
            (dest_root / section).mkdir(parents=True, exist_ok=True)
        eprint(f"Resource images folder not found: {src_root}")
        eprint("Expected ./images/icons/*.png and ./images/avatars/*.png beside main.py.")
        return


    for child in src_root.iterdir():
        dest = dest_root / child.name
        if child.is_dir():
            shutil.copytree(child, dest, dirs_exist_ok=True)
        elif child.is_file():
            shutil.copy2(child, dest)

    missing: List[str] = []
    for section, filenames in RESOURCE_IMAGE_MANIFEST.items():
        (dest_root / section).mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            if not (dest_root / section / filename).is_file():
                missing.append(f"{section}/{filename}")
    if missing:
        eprint("Missing UI resource image(s): " + ", ".join(missing))


def style_css_for_image_root(image_root: str) -> str:
    return STYLE_CSS.replace("__RESOURCE_IMAGES__", image_root.rstrip("/"))


def write_archive(parsed: ParseResult, options: BuildOptions, progress: Optional[TerminalProgress] = None) -> None:
    progress = progress or TerminalProgress(enabled=False)
    progress.update(5, "Validating output folder")
    log(f"Preparing output folder: {options.output_dir}")
    if options.output_dir.exists():
        marker = options.output_dir / ".signal-export-beautifier"
        if marker.exists():
            log(f"Removing previous beautified archive: {options.output_dir}")
            shutil.rmtree(options.output_dir)
        else:
            raise FileExistsError(f"Output directory already exists and is not marked as a previous build: {options.output_dir}")
    options.output_dir.mkdir(parents=True, exist_ok=True)
    (options.output_dir / ".signal-export-beautifier").write_text(_dt.datetime.now().isoformat(), encoding="utf-8")

    progress.update(12, "Building archive data model")
    log("Building chat, message, media, folder, calls, and settings models...")
    data, messages_by_chat, debug = build_archive_model(parsed, options)

    progress.update(45, "Copying interface resources")
    log("Copying bundled UI images and icons...")
    copy_resource_images(options.output_dir)

    progress.update(52, "Writing root archive files")
    log("Writing root export.html, CSS, JavaScript, and data payload...")
    write_text(options.output_dir / "export.html", ROOT_HTML)
    write_text(options.output_dir / "resources" / "css" / "style.css", style_css_for_image_root("../images"))
    write_text(options.output_dir / "resources" / "js" / "app.js", APP_JS)
    write_data_js(options.output_dir / "resources" / "js" / "data.js", "SIGNAL_EXPORT_DATA", data)

    chat_by_id = {c["id"]: c for c in data["chats"]}
    total_single_exports = len(messages_by_chat)
    log(f"Writing {total_single_exports} standalone chat export page(s)...")
    for single_index, (chat_id, messages) in enumerate(messages_by_chat.items(), start=1):
        chat = chat_by_id.get(chat_id)
        if not chat:
            continue
        slug = chat["slug"]
        single_dir = options.output_dir / "chats" / slug
        single_messages_by_chat = {chat_id: messages}
        single_data = {
            "exportInfo": {**data["exportInfo"], "mode": "single", **message_date_summary(single_messages_by_chat)},
            "chats": [{**chat, "singlePath": "chat-export.html"}],
            "chatFolders": [],
            "ownerProfile": data.get("ownerProfile", {}),
            "settingsMeta": data.get("settingsMeta", {}),
            "messagesByChat": {chat_id: rewrite_attachment_src(messages, "single")},
            "calls": collect_calls([{**chat}], {chat_id: messages}),
        }
        write_text(single_dir / "chat-export.html", SINGLE_HTML)
        write_text(single_dir / "_assets" / "style.css", style_css_for_image_root("../../../resources/images"))
        write_text(single_dir / "_assets" / "app.js", APP_JS)
        write_data_js(single_dir / "_assets" / "data.js", "SIGNAL_EXPORT_DATA", single_data)
        if total_single_exports:
            step_percent = 55 + int((single_index / total_single_exports) * 30)
            if single_index == 1 or single_index == total_single_exports or single_index % max(1, total_single_exports // 10) == 0:
                progress.update(step_percent, f"Writing chat exports ({single_index}/{total_single_exports})")

    if options.debug:
        progress.update(88, "Writing debug reports")
        log("Writing debug reports with sensitive fields redacted unless explicitly allowed...")
        debug_dir = options.output_dir / "debug"
        write_jsonl(debug_dir / "parse_errors.jsonl", parsed.parse_errors)
        write_jsonl(debug_dir / "unknown_records.jsonl", [scrub_sensitive(x, options.include_sensitive_fields) for x in parsed.unknown_records])
        write_jsonl(debug_dir / "media_failures.jsonl", [scrub_sensitive(x, options.include_sensitive_fields) for x in debug["mediaFailures"]])
        write_text(debug_dir / "schema_keys.json", json.dumps({
            "topLevelCounts": dict(parsed.top_level_counts),
            "chatItemKeyCounts": dict(parsed.chat_item_key_counts),
            "metadataKeys": sorted(parsed.metadata.keys()) if isinstance(parsed.metadata, dict) else [],
        }, indent=2, ensure_ascii=False, default=str))
        write_text(debug_dir / "build_summary.json", json.dumps({
            "inputDir": str(parsed.input_dir),
            "outputDir": str(options.output_dir),
            "generatedAt": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "lines": parsed.total_lines,
            "chats": len(data["chats"]),
            "messages": sum(len(v) for v in messages_by_chat.values()),
            "calls": len(data["calls"]),
            "parseErrors": len(parsed.parse_errors),
            "unknownRecords": len(parsed.unknown_records),
            "mediaIndexed": debug["mediaIndexed"],
            "mediaFailures": len(debug["mediaFailures"]),
            "sensitiveFieldsIncludedInDebug": sorted(options.include_sensitive_fields),
        }, indent=2, ensure_ascii=False, default=str))

    progress.update(100, "Archive ready")
    log(f"Wrote archive: {options.output_dir}")
    log(f"Open in Chromium/Brave: {export_html_uri(options.output_dir)}")


def rewrite_attachment_src(messages: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
    out = json.loads(json.dumps(messages, ensure_ascii=False, default=str))

    def rewrite_one_attachment(a: Dict[str, Any]) -> None:
        if mode == "single":
            a["src"] = a.get("src_single")
        else:
            a["src"] = a.get("src_root")

    for m in out:
        for a in m.get("attachments", []):
            if isinstance(a, dict):
                rewrite_one_attachment(a)
        for entry in m.get("editHistory", []) if isinstance(m.get("editHistory"), list) else []:
            for a in entry.get("attachments", []) if isinstance(entry, dict) and isinstance(entry.get("attachments"), list) else []:
                if isinstance(a, dict):
                    rewrite_one_attachment(a)

    return out


FULL_BANNER = r"""

                   ░░░░  ░░░░░░░  ░░░░
               ░░░░░░░            ░░░░░░░░
               ░░░       ░░░░░░░       ░░░
          ░░░░     ░░░░░░░░░░░░░░░░░░░     ░░░░
         ░░░░   ░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░            ░░░░░░░╗░░╗ ░░░░░░╗ ░░░╗   ░░╗ ░░░░░╗ ░░╗
       ░░░░   ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░          ░░╔════╝░░║░░╔════╝ ░░░░╗  ░░║░░╔══░░╗░░║
            ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░               ░░░░░░░╗░░║░░║  ░░░╗░░╔░░╗ ░░║░░░░░░░║░░║
     ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░        ╚════░░║░░║░░║   ░░║░░║╚░░╗░░║░░╔══░░║░░║
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░       ░░░░░░░║░░║╚░░░░░░╔╝░░║ ╚░░░░║░░║  ░░║░░░░░░░╗
   ░░░░ ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ ░░░░      ╚══════╝╚═╝ ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═╝╚══════╝
  ░░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░░
       ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░          ░░░░░░░╗░░╗  ░░╗░░░░░░╗  ░░░░░░╗ ░░░░░░╗ ░░░░░░░░╗
  ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░     ░░╔════╝╚░░╗░░╔╝░░╔══░░╗░░╔═══░░╗░░╔══░░╗╚══░░╔══╝
 ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░    ░░░░░╗   ╚░░░╔╝ ░░░░░░╔╝░░║   ░░║░░░░░░╔╝   ░░║
 ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░    ░░╔══╝   ░░╔░░╗ ░░╔═══╝ ░░║   ░░║░░╔══░░╗   ░░║
  ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░     ░░░░░░░╗░░╔╝ ░░╗░░║     ╚░░░░░░╔╝░░║  ░░║   ░░║
       ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░          ╚══════╝╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝   ╚═╝
  ░░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░░
   ░░░░ ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ ░░░░      ░░░░░░╗ ░░░░░░░╗ ░░░░░╗ ░░╗   ░░╗░░░░░░░░╗░░╗░░░░░░░╗░░╗░░░░░░░╗░░░░░░╗
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░       ░░╔══░░╗░░╔════╝░░╔══░░╗░░║   ░░║╚══░░╔══╝░░║░░╔════╝░░║░░╔════╝░░╔══░░╗
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░        ░░░░░░╔╝░░░░░╗  ░░░░░░░║░░║   ░░║   ░░║   ░░║░░░░░╗  ░░║░░░░░╗  ░░░░░░╔╝
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░           ░░╔══░░╗░░╔══╝  ░░╔══░░║░░║   ░░║   ░░║   ░░║░░╔══╝  ░░║░░╔══╝  ░░╔══░░╗
        ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░          ░░░░░░╔╝░░░░░░░╗░░║  ░░║╚░░░░░░╔╝   ░░║   ░░║░░║     ░░║░░░░░░░╗░░║  ░░║
   ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░            ╚═════╝ ╚══════╝╚═╝  ╚═╝ ╚═════╝    ╚═╝   ╚═╝╚═╝     ╚═╝╚══════╝╚═╝  ╚═╝
  ░░░░ ░░░░░       ░░░░░░░░░░░░░░░░░       ░░░░
  ░░░░       ░░░░       ░░░░░░░░      ░░░░                  Release v1.0.0  [ https://github.com/Tormented/signal-export-beautifier ]
  ░░░░░░░░░  ░░░░░░░░             ░░░░░░░░
    ░░░░         ░░░░  ░░░░░░░░░░ ░░░░


""".strip("\n")


SMALL_BANNER = r"""
░░░░░░░╗░░╗ ░░░░░░╗ ░░░╗   ░░╗ ░░░░░╗ ░░╗
░░╔════╝░░║░░╔════╝ ░░░░╗  ░░║░░╔══░░╗░░║
░░░░░░░╗░░║░░║  ░░░╗░░╔░░╗ ░░║░░░░░░░║░░║
╚════░░║░░║░░║   ░░║░░║╚░░╗░░║░░╔══░░║░░║
░░░░░░░║░░║╚░░░░░░╔╝░░║ ╚░░░░║░░║  ░░║░░░░░░░╗
╚══════╝╚═╝ ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═╝╚══════╝

░░░░░░░╗░░╗  ░░╗░░░░░░╗  ░░░░░░╗ ░░░░░░╗ ░░░░░░░░╗
░░╔════╝╚░░╗░░╔╝░░╔══░░╗░░╔═══░░╗░░╔══░░╗╚══░░╔══╝
░░░░░╗   ╚░░░╔╝ ░░░░░░╔╝░░║   ░░║░░░░░░╔╝   ░░║
░░╔══╝   ░░╔░░╗ ░░╔═══╝ ░░║   ░░║░░╔══░░╗   ░░║
░░░░░░░╗░░╔╝ ░░╗░░║     ╚░░░░░░╔╝░░║  ░░║   ░░║
╚══════╝╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝   ╚═╝

░░░░░░╗ ░░░░░░░╗ ░░░░░╗ ░░╗   ░░╗░░░░░░░░╗░░╗░░░░░░░╗░░╗░░░░░░░╗░░░░░░╗
░░╔══░░╗░░╔════╝░░╔══░░╗░░║   ░░║╚══░░╔══╝░░║░░╔════╝░░║░░╔════╝░░╔══░░╗
░░░░░░╔╝░░░░░╗  ░░░░░░░║░░║   ░░║   ░░║   ░░║░░░░░╗  ░░║░░░░░╗  ░░░░░░╔╝
░░╔══░░╗░░╔══╝  ░░╔══░░║░░║   ░░║   ░░║   ░░║░░╔══╝  ░░║░░╔══╝  ░░╔══░░╗
░░░░░░╔╝░░░░░░░╗░░║  ░░║╚░░░░░░╔╝   ░░║   ░░║░░║     ░░║░░░░░░░╗░░║  ░░║
╚═════╝ ╚══════╝╚═╝  ╚═╝ ╚═════╝    ╚═╝   ╚═╝╚═╝     ╚═╝╚══════╝╚═╝  ╚═╝

Release v1.0.0 [ https://github.com/Tormented/signal-export-beautifier ]
""".strip("\n")

FULL_BANNER_MIN_WIDTH = 132
FULL_BANNER_MIN_HEIGHT = 32
SMALL_BANNER_MIN_WIDTH = 72
SMALL_BANNER_MIN_HEIGHT = 28
BANNER_ROW_DELAY_SECONDS = 0.05
PROJECT_REPO = "Tormented/signal-export-beautifier"
PROJECT_RELEASE = "v1.0.0"

ANSI_RESET = "\033[0m"
ANSI_RED = "\033[31m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_LIGHT_YELLOW = "\033[93m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_CURSOR_HOME = "\033[H"
ANSI_CLEAR_LINE = "\033[2K"
ANSI_CLEAR_SCREEN = "\033[2J\033[H"


def enable_windows_ansi() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def terminal_size() -> Tuple[int, int]:
    try:
        size = os.get_terminal_size(sys.__stdout__.fileno())
    except Exception:
        size = shutil.get_terminal_size(fallback=(80, 24))
    return int(size.columns or 80), int(size.lines or 24)


def terminal_supports_color() -> bool:
    if not sys.stdout.isatty():
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return True


def colorize_terminal_dimension(value: int, minimum: int) -> str:
    if not terminal_supports_color():
        return str(value)
    color = ANSI_GREEN if value >= minimum else ANSI_RED
    return f"{color}{value}{ANSI_RESET}"


def clear_terminal() -> None:
    if sys.stdout.isatty():
        print(ANSI_CLEAR_SCREEN, end="", flush=True)
    else:
        print("\n" * 3, end="")


def print_terminal_too_small(width: int, height: int) -> None:
    clear_terminal()
    print("Terminal size too small:")
    print(f"Width = {colorize_terminal_dimension(width, SMALL_BANNER_MIN_WIDTH)}  Height = {colorize_terminal_dimension(height, SMALL_BANNER_MIN_HEIGHT)}")
    print()
    print("Minimum dimensions:")
    print(f"Width = {SMALL_BANNER_MIN_WIDTH}  Height = {SMALL_BANNER_MIN_HEIGHT}")
    print()
    print(f"{ANSI_DIM if terminal_supports_color() else ''}Resize the terminal to continue. Press Ctrl+C to cancel.{ANSI_RESET if terminal_supports_color() else ''}", flush=True)


def wait_for_usable_terminal_size() -> Tuple[int, int]:
    last_size: Optional[Tuple[int, int]] = None
    while True:
        width, height = terminal_size()
        if width >= SMALL_BANNER_MIN_WIDTH and height >= SMALL_BANNER_MIN_HEIGHT:
            return width, height
        current = (width, height)
        if current != last_size:
            print_terminal_too_small(width, height)
            last_size = current
        time.sleep(0.15)


def selected_banner_for_terminal(width: int, height: int) -> str:
    if width >= FULL_BANNER_MIN_WIDTH and height >= FULL_BANNER_MIN_HEIGHT:
        return FULL_BANNER
    return SMALL_BANNER


def banner_lines(banner: str) -> List[str]:
    lines = banner.splitlines() if banner else []
    return lines or [APP_NAME]


def print_banner_line_by_line(lines: Sequence[str]) -> None:
    for line in lines:
        print(line, flush=True)
        time.sleep(BANNER_ROW_DELAY_SECONDS)


def erase_banner_line_by_line(lines: Sequence[str]) -> None:
    if sys.stdout.isatty():
        print(ANSI_CURSOR_HOME, end="", flush=True)
        for _line in lines:
            print(ANSI_CLEAR_LINE, end="\n", flush=True)
            time.sleep(BANNER_ROW_DELAY_SECONDS)
        clear_terminal()
    else:
        print("\n" * 2, end="")
    time.sleep(1.0)


def run_terminal_intro() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return
    enable_windows_ansi()
    width, height = wait_for_usable_terminal_size()
    chosen = selected_banner_for_terminal(width, height)
    lines = banner_lines(chosen)
    clear_terminal()
    print_banner_line_by_line(lines)
    print()
    input("Press Enter to continue")
    erase_banner_line_by_line(lines)


def should_show_terminal_intro(args: argparse.Namespace) -> bool:
    if args.no_interactive:
        return False
    if args.input or args.output or args.all_chats or args.no_media or args.debug:
        return False
    return True


def print_interactive_prompt_header() -> None:
    if not sys.stdout.isatty():
        return
    print()


def normalize_user_path_text(raw: str) -> str:
    text = str(raw or "").strip()
    if text.startswith("file://"):
        try:
            parsed = urlparse(text)
            if parsed.scheme == "file":
                text = unquote(parsed.path or "")
                if os.name == "nt" and re.match(r"^/[A-Za-z]:/", text):
                    text = text[1:]
        except Exception:
            pass
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text


def questionary_style() -> Any:
    if not questionary:
        return None
    try:
        return questionary.Style([
            ("qmark", "fg:#5fafff bold"),
            ("question", "bold"),
            ("answer", "fg:#7ee787 bold"),
            ("pointer", "fg:#5fafff bold"),
            ("highlighted", "fg:#5fafff bold"),
            ("selected", "fg:#7ee787"),
            ("separator", "fg:#6a737d"),
            ("instruction", "fg:#8b949e"),
            ("text", ""),
            ("disabled", "fg:#6a737d italic"),
        ])
    except Exception:
        return None


QUESTIONARY_QMARK = "[?]"
QUESTIONARY_STYLE = questionary_style()


def questionary_kwargs() -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {"qmark": QUESTIONARY_QMARK}
    if QUESTIONARY_STYLE is not None:
        kwargs["style"] = QUESTIONARY_STYLE
    return kwargs


def make_choice(title: str, value: Optional[str] = None, checked: bool = False) -> Any:
    if questionary and hasattr(questionary, "Choice"):
        return questionary.Choice(title=title, value=value if value is not None else title, checked=checked)
    return value if value is not None else title


def debug_reports_explanation() -> None:
    warning = (
        "Debug reports are extra JSONL/JSON files that help diagnose parsing, media resolution, "
        "unknown export records, and schema weirdness. If you choose to write debug reports, the next prompt "
        "lets you select whether any sensitive metadata should be preserved inside the beautified export and "
        "debug files. Proceed with caution: fields such as svrPin, profileKey, identityKey, masterKey, entropy, "
        "key, and localKey can reveal sensitive information and should only be reflected in an export when you "
        "are certain nobody else will see it. If you plan to send a single-chat export to someone else, include "
        "only what you know is needed, or include none at all."
    )
    print()
    print(_ansi_wrap("[!] Debug report warning", "1;33"))
    print(warning)
    print()
    if sys.stdin.isatty():
        input("Press Enter to choose an option")


def prompt_yes_no_select(message: str, yes_title: str, no_title: str, default_yes: bool) -> bool:
    choices = [yes_title, no_title]
    default = yes_title if default_yes else no_title
    answer = prompt_select(message, choices, default=default)
    return str(answer).startswith("Yes")

def prompt_text(message: str, default: str = "") -> str:
    if questionary:
        ans = questionary.text(message, default=default, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return str(ans)
    if default:
        raw = input(f"{message} [{default}]: ").strip()
        return raw or default
    return input(f"{message}: ").strip()


def prompt_confirm(message: str, default: bool = True) -> bool:
    if questionary:
        ans = questionary.confirm(message, default=default, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return bool(ans)
    suffix = "Y/n" if default else "y/N"
    raw = input(f"{message} [{suffix}]: ").strip().lower()
    if not raw:
        return default
    return raw.startswith("y")


def prompt_select(message: str, choices: Sequence[str], default: Optional[str] = None) -> str:
    if questionary:
        ans = questionary.select(message, choices=list(choices), default=default or (choices[0] if choices else None), **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return str(ans)
    print(message)
    for i, choice in enumerate(choices, start=1):
        print(f"  {i}. {choice}")
    while True:
        raw = input("Select number: ").strip()
        try:
            return choices[int(raw) - 1]
        except Exception:
            print("Invalid selection.")


def prompt_checkbox(message: str, choices: Sequence[str], default: Optional[Sequence[str]] = None) -> List[str]:
    default_set = {str(x) for x in (default or [])}
    normalized_choices = [str(choice) for choice in choices]

    if questionary:
        q_choices = []
        for choice in normalized_choices:
            if hasattr(questionary, "Choice"):
                q_choices.append(questionary.Choice(title=choice, value=choice, checked=choice in default_set))
            else:
                q_choices.append(choice)
        ans = questionary.checkbox(message, choices=q_choices, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return [str(x) for x in ans]

    print(message)
    for i, choice in enumerate(normalized_choices, start=1):
        mark = "*" if choice in default_set else " "
        print(f"  {i}. [{mark}] {choice}")
    raw = input("Comma-separated numbers, blank for default: ").strip()
    if not raw:
        return list(default_set)
    selected: List[str] = []
    for part in raw.split(","):
        try:
            selected.append(normalized_choices[int(part.strip()) - 1])
        except Exception:
            pass
    return selected


def prompt_filepath(message: str, default: str = "") -> str:
    if questionary:
        ans = questionary.path(message, default=default, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return str(ans)
    return prompt_text(message, default)


class TerminalProgress:
    def __init__(self, enabled: bool = True, width: int = 34) -> None:
        self.enabled = bool(enabled and sys.stdout.isatty())
        self.width = max(10, width)
        self.percent = -1
        self.label = ""
        self._drawn = False
        self._closed = False
        if self.enabled:
            globals()["_ACTIVE_TERMINAL_PROGRESS"] = self

    def _line(self) -> str:
        percent = max(0, min(100, int(self.percent if self.percent >= 0 else 0)))
        filled = int(self.width * (percent / 100.0))
        bar = "█" * filled + "░" * (self.width - filled)
        return f"{_ansi_wrap('[+]', '1;32')} [{bar}] {percent:3d}% {self.label}".rstrip()

    def _clear_current_line(self) -> None:
        if not self.enabled or not self._drawn:
            return
        sys.stdout.write("\r\033[2K")
        sys.stdout.flush()
        self._drawn = False

    def _draw(self) -> None:
        if not self.enabled or self._closed:
            return
        sys.stdout.write("\r\033[2K" + self._line())
        sys.stdout.flush()
        self._drawn = True

    def log_line(self, line: str, stream: Any = None) -> None:
        if not self.enabled or self._closed:
            print(line, file=stream or sys.stdout)
            return
        self._clear_current_line()
        print(line, file=stream or sys.stdout, flush=True)
        self._draw()

    def update(self, percent: int, label: str = "") -> None:
        percent = max(0, min(100, int(percent)))
        if percent < self.percent:
            percent = self.percent
        self.percent = percent
        self.label = str(label or "")
        if not self.enabled:
            if label:
                _plain_log(label)
            return
        self._draw()

    def finish(self, clear: bool = False) -> None:
        if not self.enabled:
            return
        self._clear_current_line()
        if not clear:
            print(self._line(), flush=True)
        self._closed = True
        if globals().get("_ACTIVE_TERMINAL_PROGRESS") is self:
            globals()["_ACTIVE_TERMINAL_PROGRESS"] = None

def export_html_uri(output_dir: Path) -> str:
    html_path = (output_dir / "export.html").resolve()
    try:
        return html_path.as_uri()
    except Exception:
        return str(html_path)


def print_final_success(output_dir: Path) -> None:
    if sys.stdout.isatty():
        clear_terminal()
    html_path_text = export_html_uri(output_dir)
    warning_title = "[!] PRIVACY WARNING:"
    warning_body = (
        "Signal does not permanently store your messages on its servers by default. By creating a copy of your chat export, "
        "you increase the risk that your private messages could be compromised and viewed by anyone who gains access to your "
        "device, backups, cloud storage, or any other locations where these files containing your chats are stored. It is HIGHLY "
        "recommended to treat chat archives as highly sensitive data, and to keep your raw export, as well as your beautified "
        "export, stored somewhere safe and encrypted!"
    )
    if terminal_supports_color():
        print(f"{ANSI_BOLD}{ANSI_YELLOW}[!]{ANSI_RESET} Your Signal export is now beautified! You can open it in a chromium-based browser:")
        print(html_path_text)
        print()
        print(f"{ANSI_GREEN}[+]{ANSI_RESET} Export created using https://github.com/{PROJECT_REPO} | Release {PROJECT_RELEASE}")
        print("\n")
        print(f"{ANSI_BOLD}{ANSI_YELLOW}{warning_title}{ANSI_RESET}")
        print(f"{ANSI_LIGHT_YELLOW}{warning_body}{ANSI_RESET}")
    else:
        print("[!] Your Signal export is now beautified! You can open it in a chromium-based browser:")
        print(html_path_text)
        print()
        print(f"[+] Export created using https://github.com/{PROJECT_REPO} | Release {PROJECT_RELEASE}")
        print("\n")
        print(warning_title)
        print(warning_body)

def choose_options(args: argparse.Namespace) -> BuildOptions:
    if not questionary and not args.input:
        raise RuntimeError("questionary is not installed. Install it with: python3 -m pip install --user questionary")

    if not (args.input and args.no_interactive):
        print_interactive_prompt_header()

    input_raw = args.input or prompt_filepath("Paste the Signal export folder path (contains main.jsonl):")
    input_dir = Path(normalize_user_path_text(input_raw)).expanduser().resolve()
    if not input_dir.exists() or not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")
    if not (input_dir / "main.jsonl").is_file():
        raise FileNotFoundError(f"Missing main.jsonl in Signal export folder: {input_dir}")

    log(f"Using Signal export folder: {input_dir}")
    log("Reading metadata.json and main.jsonl...")
    parsed = parse_export(input_dir)
    total_items = sum(len(v) for v in parsed.chat_items_by_chat_id.values())
    log(f"Parsed {parsed.total_lines} JSONL lines, {len(parsed.chats)} chats, {total_items} chatItems, {len(parsed.parse_errors)} parse errors.")

    if args.output:
        output_raw = args.output
    elif args.input and args.no_interactive:
        output_raw = str(input_dir.parent / f"signal-export-{_dt.datetime.now().strftime('%Y-%m-%d')}")
    else:
        output_raw = ""
        while not normalize_user_path_text(output_raw):
            output_raw = prompt_filepath("Where should the beautified archive be saved to?", default="")
    output_dir = Path(normalize_user_path_text(output_raw)).expanduser().resolve()

    strict_output_path = bool(args.input and args.no_interactive and args.output)
    marker = output_dir / ".signal-export-beautifier"
    if output_dir.exists() and output_dir.is_dir() and not marker.exists() and not strict_output_path:
        nested_name = f"signal-export-{_dt.datetime.now().strftime('%Y-%m-%d-%H%M%S')}"
        nested_output_dir = output_dir / nested_name
        log(f"Output folder exists, so a new archive folder will be created inside it: {nested_output_dir}")
        output_dir = nested_output_dir
    log(f"Archive output folder: {output_dir}")

    copy_media = not args.no_media
    debug = bool(args.debug)
    reveal_owner_details = not bool(getattr(args, "hide_owner", False))

    include_sensitive_fields: set[str] = set()

    if not (args.input and args.no_interactive):
        copy_media = prompt_yes_no_select(
            "Copy all media into generated archive?",
            "Yes (Default)",
            "No",
            default_yes=True,
        )

        while True:
            debug_answer = prompt_select(
                "Write debug reports?",
                ["Yes", "No (Default)", "What does this mean?"],
                default="No (Default)",
            )
            if debug_answer == "What does this mean?":
                debug_reports_explanation()
                continue
            debug = debug_answer == "Yes"
            break

        if debug:
            sensitive_choices = sorted(SENSITIVE_FIELDS | SENSITIVE_PATH_HINTS)
            include_sensitive_fields = set(prompt_checkbox(
                "Select sensitive metadata fields to include",
                sensitive_choices,
                default=[],
            ))
            if include_sensitive_fields:
                log("Sensitive metadata selected for export/debug: " + ", ".join(sorted(include_sensitive_fields)))
            else:
                log("No sensitive metadata fields selected for export/debug.")

    selected_chat_ids: Optional[set[str]] = None
    all_ids = sorted(set(parsed.chats.keys()) | set(parsed.chat_items_by_chat_id.keys()))
    recipient_lookup = build_recipient_lookup(parsed.recipients)
    own_values = own_match_values(parsed.account, parsed.recipients)
    if args.all_chats or (args.input and args.no_interactive):
        selected_chat_ids = None
    else:
        mode = prompt_select(
            "Which chats should be included in the archive?",
            ["All chats (Default)", "Choose chats"],
            default="All chats (Default)",
        )
        if mode == "Choose chats":
            labels: List[str] = []
            label_to_id: Dict[str, str] = {}
            for cid in all_ids:
                chat = parsed.chats.get(cid, {"id": cid})
                raw_items = parsed.chat_items_by_chat_id.get(cid, [])
                _rec_id, recipient = resolve_chat_recipient(
                    chat_id=cid,
                    chat=chat,
                    recipient_lookup=recipient_lookup,
                    raw_items=raw_items,
                    own_values=own_values,
                )
                title = display_name_from_recipient(recipient, chat, fallback=f"Chat {cid}")
                count = len(raw_items)
                label = f"{title} ({count}) [{cid}]"
                labels.append(label)
                label_to_id[label] = cid
            picked = prompt_checkbox("Select chats to include", labels, default=labels)
            selected_chat_ids = {label_to_id[x] for x in picked if x in label_to_id}
            log(f"Selected {len(selected_chat_ids)} chat(s) for export.")
        else:
            log("Selected all chats for export.")

    if not (args.input and args.no_interactive):
        reveal_owner_details = prompt_yes_no_select(
            "Do you want to reveal the Signal account owner username, display name, and desktop version in the archive?",
            "Yes (Preferred if you want to see owner account details)",
            "No (Preferred if keeping owner hidden inside the export is ideal)",
            default_yes=True,
        )

    log("Media copy: " + ("enabled" if copy_media else "disabled"))
    log("Debug reports: " + ("enabled" if debug else "disabled"))
    log("Owner account details: " + ("visible" if reveal_owner_details else "hidden"))

    options = BuildOptions(
        input_dir=input_dir,
        output_dir=output_dir,
        selected_chat_ids=selected_chat_ids,
        copy_media=copy_media,
        debug=debug,
        include_sensitive_fields=include_sensitive_fields,
        reveal_owner_details=reveal_owner_details,
    )
    options._parsed = parsed
    return options

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build a static Signal-like HTML archive from a Signal export folder.")
    p.add_argument("--input", "-i", help="Signal export folder containing metadata.json/main.jsonl/files/.")
    p.add_argument("--output", "-o", help="Output archive folder.")
    p.add_argument("--all-chats", action="store_true", help="Include all chats without prompting for chat selection.")
    p.add_argument("--no-media", action="store_true", help="Do not copy media; render attachments as metadata cards.")
    p.add_argument("--debug", action="store_true", help="Write debug reports.")
    p.add_argument("--hide-owner", action="store_true", help="Hide Signal account owner details and desktop version in the generated archive.")
    p.add_argument("--no-interactive", action="store_true", help="Run from CLI flags only where possible.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    progress: Optional[TerminalProgress] = None
    try:
        if should_show_terminal_intro(args):
            run_terminal_intro()
        options = choose_options(args)
        parsed = getattr(options, "_parsed", None)
        if parsed is None:
            parsed = parse_export(options.input_dir)
        if options.output_dir.exists():
            marker = options.output_dir / ".signal-export-beautifier"
            if marker.exists():
                log(f"Previous beautified archive detected and will be replaced: {options.output_dir}")
            else:
                raise FileExistsError(f"Output folder exists and is not a previous build: {options.output_dir}")
        progress = TerminalProgress(enabled=not args.no_interactive)
        progress.update(1, "Starting export build")
        write_archive(parsed, options, progress)
        progress.finish(clear=True)
        print_final_success(options.output_dir)
        return 0
    except KeyboardInterrupt:
        if progress is not None:
            progress.finish(clear=True)
        eprint("Cancelled.")
        return 130
    except Exception as exc:
        if progress is not None:
            progress.finish(clear=True)
        eprint(str(exc))
        if "--debug-trace" in sys.argv:
            traceback.print_exc()
        return 1


ROOT_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Signal Export</title>
  <link rel="stylesheet" href="resources/css/style.css">
</head>
<body>
  <div id="app"></div>
  <script src="resources/js/data.js"></script>
  <script src="resources/js/app.js"></script>
</body>
</html>
"""

SINGLE_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Signal Chat Export</title>
  <link rel="stylesheet" href="_assets/style.css">
</head>
<body>
  <div id="app"></div>
  <script src="_assets/data.js"></script>
  <script src="_assets/app.js"></script>
</body>
</html>
"""

STYLE_CSS = r"""
:root {
  --bg: #121212;
  --panel: #2e2e2e;
  --panel-2: #3a3a3a;
  --panel-3: #4a4a4a;
  --bubble-in: #2b2f36;
  --bubble-out: #1f6feb;
  --bubble-out-2: #1a5fc5;
  --text: #f0f2f5;
  --muted: #9aa4b2;
  --faint: #6f7782;
  --border: #3a3a3a;
  --accent: #6a6a6a;
  --danger: #ef4444;
  --call: #868e96;
  --shadow: 0 14px 40px rgba(0,0,0,.35);
  --font: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
}
* { box-sizing: border-box; scrollbar-width: thin; scrollbar-color: rgba(255,255,255,.28) transparent; }
*::-webkit-scrollbar { width: 10px; height: 10px; }
*::-webkit-scrollbar-track { background: transparent; }
*::-webkit-scrollbar-thumb { background: rgba(255,255,255,.22); border: 3px solid transparent; border-radius: 999px; background-clip: padding-box; }
*::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,.36); background-clip: padding-box; }
*::-webkit-scrollbar-corner { background: transparent; }
html, body, #app { height: 100%; width: 100%; margin: 0; min-height: 0; }
body { background: var(--bg); color: var(--text); font-family: var(--font); overflow: hidden; }
button, input { font: inherit; }
.app-shell { display: grid; grid-template-columns: 72px 360px minmax(0, 1fr); height: 100vh; height: 100dvh; min-height: 0; overflow: hidden; background: var(--bg); }
.rail { background: #2e2e2e; border-right: 1px solid var(--border); display: flex; flex-direction: column; align-items: center; padding: 14px 8px; gap: 5px; }
.rail-btn { width: 54px; min-height: 39px; border: 0; border-radius: 10px; background: transparent; color: var(--muted); cursor: pointer; display: flex; align-items: center; justify-content: center; padding: 0; }
.rail-icon { width: 26px; height: 20px; display: block; object-fit: contain; pointer-events: none; }
.rail-btn.active, .rail-btn:hover { color: var(--text); background: var(--panel-3); }
.rail-spacer { flex: 1 1 auto; }
.sidebar { background: var(--panel); border-right: 1px solid var(--border); min-width: 0; min-height: 0; overflow: hidden; display: flex; flex-direction: column; }
.sidebar-head { flex: 0 0 auto; padding: 18px 16px 12px; }
.sidebar-title { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; }
.sidebar-title h1 { font-size: 21px; line-height: 1; margin: 0; }
.search { width: 100%; border: 1px solid var(--border); background-color: #474747; background-image: url("__RESOURCE_IMAGES__/icons/magnifying-glass.png"); background-repeat: no-repeat; background-position: 12px center; background-size: 16px 16px; color: #dedede; border-radius: 10px; padding: 5px 14px; text-indent: 24px; outline: none; }
.search::placeholder { color: #dedede; opacity: 1; }
.search:focus { border-color: var(--border); box-shadow: none; }
.folder-tabs { display: flex; flex-wrap: nowrap; gap: 8px; overflow-x: auto; padding: 12px 0 0; scrollbar-width: thin; }
.folder-tab { flex: 1 0 auto; border: 0; border-radius: 999px; background: transparent; color: var(--muted); padding: 7px 14px; cursor: pointer; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; line-height: 1.2; text-align: center; }
.folder-tab:hover { background: rgba(255,255,255,.055); color: var(--text); }
.folder-tab.active { background: #4a4a4a; color: var(--text); }
.chat-list { flex: 1 1 auto; min-height: 0; overflow: auto; padding: 6px; }
.chat-section { margin: 0 0 8px; }
.chat-section-title { padding: 8px 14px 6px; color: var(--text); font-size: 14px; line-height: 1.25; font-weight: 650; }
.chat-section + .chat-section { margin-top: 10px; }
.chat-row { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 12px; margin-top: 5px; border-radius: 14px; cursor: pointer; color: var(--text); text-decoration: none; }
.chat-row:hover { background: rgba(255,255,255,.045); }
.chat-row.active { background: #4a4a4a; }
.avatar { width: 48px; height: 48px; border-radius: 50%; display: grid; place-items: center; background: var(--avatar-bg, #d7d7d9); color: var(--avatar-fg, #5c5c5c); font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 22px; font-weight: 500; letter-spacing: .01em; line-height: 1; text-align: center; overflow: hidden; }
.avatar.avatar-image { background: transparent; color: transparent; }
.avatar img { width: 100%; height: 100%; display: block; object-fit: cover; border-radius: inherit; }
.chat-mid { min-width: 0; }
.chat-top { display: flex; align-items: baseline; gap: 7px; min-width: 0; }
.chat-title { font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 15px; margin-top: -10px; display: inline-flex; align-items: center; gap: 5px; min-width: 0; max-width: 100%; }
.chat-title-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.note-self-badge { width: 20px; height: 20px; flex: 0 0 20px; display: inline-block; object-fit: contain; align-self: center; vertical-align: middle; }
.profile-note-self-badge { width: 30px; height: 30px; }
.profile-name-static { margin-top: 15px; border: 0; background: transparent; color: #f2f2f2; display: inline-flex; align-items: center; justify-content: center; gap: 8px; max-width: min(620px, 86vw); padding: 0; }
.pin { color: #eab308; font-size: 12px; }
.chat-preview { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; font-weight: 450; margin-top: 3px; }
.chat-preview-blocked { display: inline-flex; align-items: center; gap: 4px; color: var(--muted); min-width: 0; }
.chat-preview-blocked img { width: 15px; height: 15px; display: block; flex: 0 0 15px; opacity: .95; }
.chat-side-meta { align-self: start; display: flex; flex-direction: column; align-items: flex-end; gap: 4px; padding-top: 4px; }
.chat-date { color: var(--muted); font-size: 12px; font-weight: 450; }
.chat-status-icon { width: 20px; height: 20px; display: block; object-fit: contain; opacity: .9; }
.settings-side { display: flex; flex-direction: column; height: 100%; padding: 14px 12px; gap: 12px; }
.settings-side-title { margin: 0 0 8px 4px; color: #eeeeee; font-size: 19px; line-height: 1.2; font-weight: 650; }
.settings-account-card { width: 100%; min-height: 72px; border: 0; border-radius: 8px; background: #4a4a4a; color: #f1f1f1; display: grid; grid-template-columns: 52px minmax(0, 1fr); align-items: center; gap: 11px; padding: 9px 10px; text-align: left; cursor: default; }
.settings-account-card .avatar { width: 48px; height: 48px; font-size: 18px; }
.settings-account-main { min-width: 0; display: grid; gap: 4px; }
.settings-account-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 15px; line-height: 1.15; font-weight: 650; }
.settings-account-subtitle { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #c9c9c9; font-size: 12px; line-height: 1.2; }
.settings-account-qr { width: 34px; height: 34px; border: 0; border-radius: 50%; background: rgba(255,255,255,.10); color: #e8e8e8; display: grid; place-items: center; font-size: 18px; line-height: 1; }
.settings-nav { display: grid; gap: 3px; }
.settings-nav-item { width: 100%; min-height: 42px; border: 0; border-radius: 8px; background: transparent; color: #dedede; display: flex; align-items: center; gap: 8px; padding: 9px 12px; text-align: left; cursor: default; font-size: 15px; line-height: 1.2; }
.settings-nav-item:hover, .settings-nav-item.active { background: rgba(255,255,255,.055); }
.settings-nav-icon { width: 30px; height: 30px; flex: 0 0 30px; object-fit: contain; opacity: .95; }
.settings-main { position: relative; height: 100%; overflow: auto; background: #121212; color: #dedede; padding: 16px max(28px, calc((100% - 760px) / 2)) 88px; }
.settings-profile-title { margin: 0 0 28px; color: #eeeeee; font-size: 15px; line-height: 1.2; font-weight: 650; text-align: center; }
.settings-profile-hero { display: grid; place-items: center; gap: 12px; margin-bottom: 28px; }
.settings-profile-hero .avatar { width: 84px; height: 84px; border-radius: 50%; font-size: 30px; }
.settings-profile-block { max-width: 720px; margin: 0 auto; border-top: 1px solid rgba(255,255,255,.16); padding: 20px 6px; }
.settings-profile-block:first-of-type { border-top: 0; }
.settings-profile-row { min-height: 40px; display: grid; grid-template-columns: 32px minmax(0, 1fr); align-items: center; gap: 12px; margin: 4px 0 14px; color: #dcdcdc; }
.settings-profile-row img { width: 21px; height: 21px; object-fit: contain; opacity: .94; }
.settings-profile-note { color: #b9b9b9; font-size: 13px; line-height: 1.45; margin: 18px 0 0; }
.settings-account-card { cursor: pointer; }
.settings-account-card.active, .settings-account-card:hover { background: #525252; }
.settings-page { max-width: 860px; margin: 0 auto; }
.settings-page-title { margin: 0 0 26px; color: #eeeeee; font-size: 16px; line-height: 1.2; font-weight: 650; text-align: center; }
.settings-section { border-top: 1px solid rgba(255,255,255,.16); padding: 24px 0; }
.settings-section:first-of-type { border-top: 0; }
.settings-section-title { margin: 0 0 14px; color: #eeeeee; font-size: 15px; line-height: 1.25; font-weight: 650; }
.settings-row { min-height: 42px; display: grid; grid-template-columns: minmax(0, 1fr) minmax(180px, auto); gap: 22px; align-items: center; padding: 9px 12px; border-radius: 10px; }
.settings-row-main { min-width: 0; }
.settings-row-title { color: #eeeeee; font-size: 15px; line-height: 1.3; font-weight: 430; }
.settings-profile-item .settings-row-title { margin-left: 0; }
.settings-row-subtitle { margin-top: 3px; color: #b7b7b7; font-size: 13px; line-height: 1.35; overflow-wrap: anywhere; }
.settings-row-value { justify-self: end; color: #cfcfcf; font-size: 13px; line-height: 1.35; text-align: right; overflow-wrap: anywhere; max-width: 430px; }
.settings-checkbox-row { grid-template-columns: 28px minmax(0, 1fr); gap: 12px; }
.settings-checkbox { width: 18px; height: 18px; border-radius: 3px; border: 1px solid #777; background: #383838; display: inline-grid; place-items: center; color: #111; font-size: 14px; line-height: 1; }
.settings-checkbox.checked { background: #9bc9ff; border-color: #9bc9ff; }
.settings-select-fake { min-width: 170px; min-height: 40px; border: 1px solid #5f5f5f; border-radius: 4px; display: inline-flex; align-items: center; justify-content: space-between; gap: 20px; padding: 0 13px; color: #eeeeee; background: #1d1d1d; }
.settings-select-real { min-width: 240px; max-width: 360px; min-height: 40px; border: 1px solid #5f5f5f; border-radius: 4px; padding: 0 12px; color: #eeeeee; background: #1d1d1d; outline: none; }
.settings-select-real:focus { border-color: #8a8a8a; }
.settings-pill-button { border: 0; border-radius: 999px; background: #303030; color: #e7e7e7; padding: 9px 18px; font-size: 13px; line-height: 1; font-weight: 650; }
.settings-danger-button { color: #ff453a; }
.settings-color-preview { width: 20px; height: 20px; border-radius: 50%; background: var(--settings-chat-color, #6d6a86); display: inline-block; box-shadow: inset 0 0 0 1px rgba(255,255,255,.10); }
.settings-profile-list { display: grid; gap: 10px; }
.settings-profile-item { display: grid; grid-template-columns: 38px minmax(0, 1fr) auto; gap: 12px; align-items: center; min-height: 54px; padding: 8px 12px; border-radius: 10px; }
.settings-profile-emoji { width: 34px; height: 34px; border-radius: 50%; background: #383838; display: grid; place-items: center; font-size: 18px; }
.settings-empty-note { color: #a9a9a9; font-size: 13px; line-height: 1.45; padding: 2px 0 8px; }
.main { position: relative; min-width: 0; min-height: 0; overflow: hidden; display: flex; flex-direction: column; background: #121212; }
.chat-head { flex: 0 0 auto; min-height: 68px; background: #121212; display: flex; align-items: center; gap: 12px; padding: 10px 18px; }
.chat-head .avatar { width: 44px; height: 44px; }
.chat-head-main { min-width: 0; display: flex; flex-direction: column; justify-content: center; }
.chat-head-title-row { display: flex; align-items: center; gap: 6px; min-width: 0; max-width: 100%; }
.chat-head h2 { flex: 0 1 auto; min-width: 0; font-size: 17px; margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chat-expiration { display: flex; align-items: center; gap: 5px; font-size: 16px; color: var(--muted); margin: 3px 0 0; line-height: 1.2; }
.chat-expiration img { width: 20px; height: 20px; margin-right: -3px; display: block; opacity: .9; }
.chat-head-main { flex: 1 1 auto; }
.chat-actions { margin-left: auto; position: relative; flex: 0 0 auto; display: flex; align-items: center; justify-content: center; }
.chat-menu-trigger { width: 36px; height: 36px; border: 0; border-radius: 50%; background: transparent; color: #dedede; cursor: pointer; display: grid; place-items: center; padding: 0; outline: none; }
.chat-menu-trigger:hover, .chat-actions:focus-within .chat-menu-trigger { background: #464646; }
.chat-menu-trigger:focus-visible { box-shadow: 0 0 0 2px rgba(222,222,222,.18); }
.chat-menu-dots { display: flex; align-items: center; justify-content: center; gap: 3px; pointer-events: none; }
.chat-menu-dots span { width: 4px; height: 4px; border-radius: 999px; background: currentColor; display: block; }
.chat-menu { position: absolute; top: calc(100% + 7px); right: 0; min-width: 224px; background: #3f3f3f; border: 0; border-radius: 12px; padding: 6px; box-shadow: 0 4px 9px rgba(0,0,0,.18); z-index: 80; display: none; }
.chat-actions:focus-within .chat-menu { display: block; }
.chat-menu-item { width: 100%; min-height: 36px; border: 0; border-radius: 9px; background: transparent; color: #dedede; display: flex; align-items: center; gap: 4px; padding: 8px 10px; font-size: 12px; line-height: 1.2; text-align: left; text-decoration: none; cursor: pointer; }
.chat-menu-item:hover, .chat-menu-item:focus-visible { background: rgba(255,255,255,.10); outline: none; }
.chat-menu-icon { width: 24px; height: 24px; flex: 0 0 24px; object-fit: contain; opacity: .95; }

.chat-profile-open { flex: 1 1 auto; min-width: 0; border: 0; background: transparent; color: inherit; display: flex; align-items: center; gap: 12px; padding: 0; margin: 0; text-align: left; cursor: pointer; border-radius: 12px; }
.chat-profile-open:hover .avatar, .chat-profile-open:focus-visible .avatar { filter: brightness(1.08); }
.chat-profile-open:focus-visible { outline: 2px solid rgba(255,255,255,.18); outline-offset: 4px; }
.profile-panel-layer { position: absolute; inset: 0; z-index: 140; pointer-events: none; overflow: hidden; }
.profile-panel-layer.open { pointer-events: auto; }
.profile-panel-backdrop { position: absolute; inset: 0; background: rgba(18,18,18,0); transition: background .28s ease; }
.profile-panel-layer.open .profile-panel-backdrop { background: rgba(18,18,18,.12); }
.profile-panel { position: absolute; inset: 0; display: flex; flex-direction: column; background: #121212; color: var(--text); transform: translateX(100%); transition: transform .34s cubic-bezier(.22,.8,.2,1); box-shadow: -18px 0 38px rgba(0,0,0,.24); }
.profile-panel-layer.open .profile-panel { transform: translateX(0); }
.profile-back { position: absolute; top: 14px; left: 18px; z-index: 2; width: 38px; height: 38px; border: 0; border-radius: 50%; background: transparent; color: #dedede; cursor: pointer; display: grid; place-items: center; padding: 0; }
.profile-back:hover, .profile-back:focus-visible { background: rgba(255,255,255,.08); outline: none; }
.profile-back svg { width: 24px; height: 24px; stroke: currentColor; }
.profile-panel-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 42px max(24px, calc((100% - 760px) / 2)) 52px; }
.profile-hero { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 8px 0 22px; }
.profile-hero .avatar { width: 82px; height: 82px; font-size: 34px; }
.profile-name-row { display: inline-flex; align-items: center; justify-content: center; gap: 7px; max-width: 100%; margin-top: 15px; }
.profile-name { min-width: 0; max-width: min(520px, 80vw); margin: 0; color: #f2f2f2; font-size: 27px; line-height: 1.32; font-weight: 430; overflow: visible; text-overflow: clip; white-space: nowrap; padding-bottom: 4px; }
.profile-subtitle { margin: 7px 0 0; color: var(--muted); font-size: 13px; line-height: 1.35; max-width: 520px; overflow-wrap: anywhere; }
.profile-actions-grid { display: flex; align-items: center; justify-content: center; gap: 16px; margin: 10px 0 24px; }
.profile-action { width: 76px; min-height: 58px; border: 0; border-radius: 9px; background: #464646; color: #f2f2f2; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 5px; padding: 8px 6px; font-size: 12px; line-height: 1.1; cursor: default; opacity: .96; }
.profile-action svg { width: 22px; height: 22px; stroke: currentColor; fill: none; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.profile-section { max-width: 100%; border-top: 1px solid var(--border); padding: 14px 0; }
.profile-section:last-child { border-bottom: 0; }
.profile-section-heading { margin: 10px 0 8px 24px; color: #dedede; font-size: 15px; line-height: 1.2; font-weight: 650; }
.profile-section-note { margin: 0 24px 10px; color: var(--muted); font-size: 13px; line-height: 1.4; }
.profile-row { width: 100%; min-height: 53px; display: grid; grid-template-columns: 36px minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 8px 24px; color: #f0f0f0; text-decoration: none; }
.profile-row.disabled { cursor: default; }
.profile-row-icon { width: 24px; height: 24px; color: #dedede; display: grid; place-items: center; }
.profile-row-icon svg { width: 22px; height: 22px; stroke: currentColor; fill: none; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.profile-row-main { min-width: 0; }
.profile-row-title { color: #f1f1f1; font-size: 15px; line-height: 1.25; font-weight: 440; }
.profile-row-subtitle { margin-top: 4px; color: #b7b7b7; font-size: 13px; line-height: 1.35; overflow-wrap: anywhere; }
.profile-row-trailing { justify-self: end; display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 13px; min-width: 0; max-width: 260px; }
.profile-pill { display: inline-flex; align-items: center; min-height: 30px; border-radius: 999px; background: #303030; color: #dedede; padding: 6px 12px; font-size: 13px; line-height: 1; white-space: nowrap; }
.profile-color-trailing { display: inline-flex; align-items: center; gap: 9px; min-width: 0; }
.profile-color-label { max-width: 190px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #cfcfcf; }
.profile-color-dot { width: 20px; height: 20px; flex: 0 0 20px; border-radius: 50%; background: var(--profile-chat-color, #6d6a86); box-shadow: inset 0 0 0 1px rgba(255,255,255,.08); }
.profile-meta-table { display: grid; padding: 0 24px 8px; }
.profile-meta-row { display: grid; grid-template-columns: minmax(126px, .38fr) minmax(0, 1fr); gap: 18px; padding: 8px 0; border-top: 1px solid rgba(255,255,255,.04); }
.profile-meta-row:first-child { border-top: 0; }
.profile-meta-key { color: var(--muted); font-size: 13px; line-height: 1.35; }
.profile-meta-value { color: #e7e7e7; font-size: 13px; line-height: 1.35; overflow-wrap: anywhere; text-align: right; }
.profile-danger .profile-row-title { color: #ff453a; }
.profile-danger .profile-row-icon { color: #ff453a; }
.profile-danger .profile-row-subtitle { color: rgba(255,69,58,.78); }


.profile-name-button { margin-top: 15px; border: 0; background: transparent; color: #f2f2f2; display: inline-flex; align-items: center; justify-content: center; gap: 10px; max-width: min(560px, 82vw); padding: 0; cursor: pointer; }
.profile-name-button:hover .profile-name, .profile-name-button:focus-visible .profile-name { text-decoration: none; }
.profile-name-button:focus-visible { outline: 2px solid rgba(255,255,255,.22); outline-offset: 5px; border-radius: 10px; }
.profile-name-arrow { color: #bdbdbd; font-size: 28px; line-height: 1; font-weight: 300; transform: translateY(-1px); }
.profile-about-layer { position: absolute; inset: 0; z-index: 6; display: grid; place-items: center; padding: 24px; background: rgba(0,0,0,.22); }
.profile-about-card { position: relative; width: min(432px, calc(100vw - 36px)); max-height: calc(100vh - 48px); overflow: auto; border: 0; border-radius: 8px; background: #2f2f2f; color: #eeeeee; padding: 42px 28px 34px; box-shadow: 0 18px 70px rgba(0,0,0,.5); }
.profile-about-close { position: absolute; top: 16px; right: 18px; border: 0; background: transparent; color: #dedede; font-size: 34px; line-height: 1; padding: 0; cursor: pointer; }
.profile-about-avatar { display: grid; place-items: center; margin-bottom: 24px; }
.profile-about-avatar .avatar { width: 230px; height: 230px; font-size: 72px; }
.profile-about-heading { margin: 0 0 18px; color: #f1f1f1; font-size: 25px; line-height: 1.2; font-weight: 600; }
.profile-about-rows { display: grid; gap: 1px; }
.profile-about-row { min-height: 40px; display: grid; grid-template-columns: 28px minmax(0, 1fr); align-items: center; gap: 11px; color: #e7e7e7; font-size: 17px; line-height: 1.25; }
.profile-about-row-icon { width: 24px; height: 24px; object-fit: contain; display: block; opacity: .95; }
.profile-about-row-text { min-width: 0; overflow-wrap: anywhere; }
.profile-about-muted { color: #9c9c9c; }
.profile-about-row-button { width: 100%; border: 0; background: transparent; color: inherit; font: inherit; text-align: left; padding: 0; cursor: pointer; }
.profile-about-row-button:hover .profile-about-row-text, .profile-about-row-button:focus-visible .profile-about-row-text { color: #ffffff; }
.profile-about-row-button:focus-visible { outline: 2px solid rgba(255,255,255,.18); outline-offset: 4px; border-radius: 8px; }
.profile-about-row-note .profile-about-row-text { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.profile-note-card { position: relative; width: min(430px, calc(100vw - 36px)); max-height: calc(100vh - 48px); overflow: auto; border: 0; border-radius: 20px; background: #2f2f2f; color: #eeeeee; padding: 18px 18px 16px; box-shadow: none; }
.profile-note-title { margin: 0 44px 20px 0; color: #f1f1f1; font-size: 18px; line-height: 1.2; font-weight: 650; }
.profile-note-body { color: #eeeeee; font-size: 16px; line-height: 1.45; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; padding-right: 4px; }
.profile-note-actions { display: flex; justify-content: flex-end; margin-top: 36px; }
.profile-note-done { border: 0; border-radius: 5px; background: #2f6df2; color: #ffffff; padding: 11px 20px; font-size: 16px; line-height: 1.1; font-weight: 650; cursor: pointer; }
.profile-note-done:hover { filter: brightness(1.08); }
.profile-note-close { position: absolute; top: 14px; right: 18px; border: 0; background: transparent; color: #dedede; font-size: 34px; line-height: 1; padding: 0; cursor: pointer; }
.profile-about-row-text[data-tooltip] { position: relative; cursor: default; }
.profile-about-row-text[data-tooltip]::after {
  content: attr(data-tooltip);
  position: absolute;
  left: 50%;
  bottom: calc(100% + 9px);
  z-index: 20;
  width: max-content;
  max-width: min(340px, calc(100vw - 72px));
  padding: 9px 11px;
  border-radius: 8px;
  background: #4a4a4a;
  color: #f2f2f2;
  font-size: 13px;
  line-height: 1.35;
  font-weight: 430;
  box-shadow: none;
  opacity: 0;
  transform: translate(-50%, 3px);
  pointer-events: none;
  transition: opacity .12s ease, transform .12s ease;
}
.profile-about-row-text[data-tooltip]:hover::after { opacity: 1; transform: translate(-50%, 0); }
.profile-common-groups { display: grid; gap: 2px; padding: 0 24px 8px; }
.profile-common-group-row { width: 100%; min-height: 54px; border: 0; border-radius: 12px; background: transparent; color: #f0f0f0; display: grid; grid-template-columns: 40px minmax(0, 1fr); align-items: center; gap: 12px; padding: 7px 10px; text-align: left; cursor: pointer; }
.profile-common-group-row:hover, .profile-common-group-row:focus-visible { background: rgba(255,255,255,.06); outline: none; }
.profile-common-group-row .avatar { width: 38px; height: 38px; font-size: 16px; }
.profile-common-group-title { min-width: 0; color: #f1f1f1; font-size: 15px; line-height: 1.25; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.profile-sensitive-table .profile-meta-value { font-family: var(--mono); font-size: 12px; }
.jump-bottom { position: absolute; right: 22px; bottom: 22px; z-index: 40; width: 44px; height: 44px; border: 0; border-radius: 999px; background: #3f3f3f; color: #f2f2f2; display: grid; place-items: center; font-size: 24px; line-height: 1; box-shadow: 0 4px 14px rgba(0,0,0,.35); cursor: pointer; opacity: .96; }
.jump-bottom:hover { background: #515151; }
.jump-bottom[hidden] { display: none; }

.archive-page-layer { position: absolute; inset: 0; z-index: 132; pointer-events: none; overflow: hidden; }
.archive-page-layer.open { pointer-events: auto; }
.archive-page-backdrop { position: absolute; inset: 0; background: rgba(18,18,18,0); transition: background .24s ease; }
.archive-page-layer.open .archive-page-backdrop { background: rgba(18,18,18,.10); }
.archive-page { position: absolute; inset: 0; display: flex; flex-direction: column; background: #121212; color: var(--text); transform: translateX(100%); transition: transform .30s cubic-bezier(.22,.8,.2,1); box-shadow: -18px 0 38px rgba(0,0,0,.24); }
.archive-page-layer.open .archive-page { transform: translateX(0); }
.archive-page-head { flex: 0 0 68px; min-height: 68px; display: grid; grid-template-columns: 56px minmax(0, 1fr) 56px; align-items: center; gap: 10px; padding: 0 18px; }
.archive-page-head h2 { margin: 0; color: #f1f1f1; font-size: 18px; line-height: 1.2; font-weight: 650; text-align: center; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.archive-page-back { width: 40px; height: 40px; border: 0; border-radius: 0; background: transparent; color: #dedede; cursor: pointer; display: grid; place-items: center; padding: 0; }
.archive-page-back:hover, .archive-page-back:focus-visible { color: #fff; outline: none; }
.archive-page-back svg { width: 26px; height: 26px; stroke: currentColor; }
.archive-page-spacer { width: 40px; height: 40px; }
.archive-page-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 22px 120px 34px; }
.archive-empty { color: var(--muted); display: grid; place-items: center; min-height: 220px; text-align: center; font-size: 14px; }
.archive-loading { color: var(--muted); text-align: center; padding: 22px 0 8px; font-size: 13px; }

.all-media-head { grid-template-columns: 56px minmax(0, 1fr) 56px; }
.all-media-tabs { justify-self: center; display: flex; align-items: center; gap: 8px; min-width: 0; }
.all-media-tab { min-width: 86px; border: 0; border-radius: 999px; background: transparent; color: var(--muted); padding: 8px 14px; font-size: 14px; line-height: 1; cursor: pointer; }
.all-media-tab:hover { background: rgba(255,255,255,.06); color: #f2f2f2; }
.all-media-tab.active { background: #4a4a4a; color: #ffffff; }
.all-media-sort-wrap { position: relative; justify-self: end; width: 40px; height: 40px; display: grid; place-items: center; }
.all-media-sort { width: 40px; height: 40px; border: 0; border-radius: 50%; background: transparent; color: #dedede; cursor: pointer; display: grid; place-items: center; padding: 0; }
.all-media-sort:hover, .all-media-sort:focus-visible, .all-media-sort-wrap.open .all-media-sort { background: rgba(255,255,255,.08); outline: none; }
.all-media-sort img { width: 20px; height: 20px; object-fit: contain; display: block; }
.all-media-sort-menu { position: absolute; top: calc(100% + 7px); right: 0; z-index: 160; min-width: 198px; padding: 8px 0; border-radius: 10px; background: #3f3f3f; box-shadow: 0 6px 18px rgba(0,0,0,.22); display: none; }
.all-media-sort-wrap.open .all-media-sort-menu, .all-media-sort-wrap:focus-within .all-media-sort-menu { display: block; }
.all-media-sort-title { padding: 6px 18px 8px 32px; color: #9f9f9f; font-size: 14px; line-height: 1.2; }
.all-media-sort-choice { width: 100%; min-height: 34px; border: 0; background: transparent; color: #f2f2f2; display: grid; grid-template-columns: 24px minmax(0, 1fr); align-items: center; gap: 7px; padding: 7px 16px; text-align: left; cursor: pointer; font-size: 14px; line-height: 1.2; }
.all-media-sort-choice:hover, .all-media-sort-choice:focus-visible { background: rgba(255,255,255,.08); outline: none; }
.all-media-sort-check { width: 16px; height: 16px; object-fit: contain; opacity: .95; }
.all-media-content { max-width: 1060px; margin: 0 auto; }
.all-media-month { margin: 0 0 34px; }
.all-media-month h3 { margin: 0 0 14px; color: #f1f1f1; font-size: 16px; line-height: 1.2; font-weight: 650; }
.all-media-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; align-items: start; }
.all-media-item { position: relative; aspect-ratio: 1 / 1; min-width: 0; border: 0; border-radius: 4px; padding: 0; background: #111; overflow: hidden; cursor: pointer; display: block; }
.all-media-item:hover, .all-media-item:focus-visible { filter: brightness(1.08); outline: 2px solid rgba(255,255,255,.22); outline-offset: 2px; }
.all-media-item img, .all-media-item video { width: 100%; height: 100%; display: block; object-fit: cover; background: #111; }
.all-media-duration { position: absolute; right: 6px; bottom: 5px; min-height: 18px; border-radius: 4px; background: rgba(0,0,0,.62); color: #fff; padding: 2px 5px; font-size: 12px; line-height: 1.1; font-weight: 560; text-shadow: 0 1px 2px rgba(0,0,0,.75); }

.pinned-message-bar { flex: 0 0 54px; min-height: 54px; display: flex; align-items: center; gap: 10px; padding: 5px 18px 5px 10px; background: #121212; border-top: 1px solid rgba(255,255,255,.055); border-bottom: 1px solid rgba(255,255,255,.055); }
.pinned-main { flex: 1 1 auto; min-width: 0; height: 44px; border: 0; border-radius: 0; background: transparent; color: #f2f2f2; display: flex; align-items: center; gap: 10px; padding: 0; text-align: left; cursor: pointer; }
.pinned-main:hover, .pinned-main:focus-visible { background: transparent; outline: none; }
.pinned-rail { width: 9px; align-self: stretch; flex: 0 0 9px; display: flex; flex-direction: column; justify-content: center; gap: 4px; }
.pinned-rail span { width: 3px; height: 15px; border-radius: 999px; background: rgba(255,255,255,.42); display: block; }
.pinned-preview-thumb, .pinned-list-thumb { width: 18px; height: 18px; flex: 0 0 18px; border-radius: 3px; background: transparent; overflow: hidden; display: grid; place-items: center; }
.pinned-preview-thumb img, .pinned-preview-thumb video, .pinned-list-thumb img, .pinned-list-thumb video { width: 100%; height: 100%; display: block; object-fit: cover; }
.pinned-preview-thumb.is-file img, .pinned-list-thumb.is-file img { width: 17px; height: 17px; object-fit: contain; opacity: .94; }
.pinned-copy, .pinned-list-copy { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.pinned-author { color: #f1f1f1; font-size: 13px; line-height: 1.05; font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pinned-snippet { color: #e1e1e1; font-size: 14px; line-height: 1.18; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: inline-flex; align-items: center; gap: 5px; min-width: 0; }
.pinned-snippet .pinned-inline-icon { width: 16px; height: 16px; flex: 0 0 16px; object-fit: contain; opacity: .95; }
.pinned-actions { flex: 0 0 auto; position: relative; display: grid; place-items: center; }
.pinned-menu-trigger { width: 38px; height: 38px; border: 0; border-radius: 50%; background: transparent; cursor: pointer; display: grid; place-items: center; padding: 0; }
.pinned-menu-trigger:hover, .pinned-actions:focus-within .pinned-menu-trigger { background: transparent; }
.pinned-menu-trigger img { width: 24px; height: 24px; display: block; object-fit: contain; }
.pinned-actions:focus-within .pinned-menu { display: block; }
.pinned-menu { top: calc(100% + 7px); right: 0; }
.pinned-menu-icon { width: 20px; height: 20px; flex: 0 0 20px; object-fit: contain; opacity: .95; margin-right: 6px; }
.pinned-menu-item { gap: 4px; }
.pinned-conversation { width: 100%; min-height: 100%; padding: 8px max(28px, calc((100% - 980px) / 2)) 120px; box-sizing: border-box; }
.pinned-page-scroll { padding: 0; }
.pinned-page .date-sep { margin-top: 24px; }
.pinned-page .msg-wrap { padding-left: 0; padding-right: 0; }
.pinned-list { max-width: 760px; margin: 0 auto; display: grid; gap: 6px; }
.pinned-list-row { width: 100%; min-height: 60px; border: 0; border-radius: 12px; background: transparent; color: #f1f1f1; display: grid; grid-template-columns: 44px minmax(0, 1fr); align-items: center; gap: 12px; padding: 8px; text-align: left; cursor: pointer; }
.pinned-list-row:hover, .pinned-list-row:focus-visible { background: rgba(255,255,255,.06); outline: none; }
.pinned-list-thumb { width: 44px; height: 44px; flex-basis: 44px; }
.pinned-list-thumb.is-empty { background: transparent; }

.deleted.msg-wrap { margin: 3px 0; }
.deleted.msg-wrap.incoming { justify-content: flex-start; }
.deleted.msg-wrap.outgoing { justify-content: flex-end; }
.deleted.msg-wrap.directionless { justify-content: center; }
.deleted-bubble { width: fit-content; max-width: min(680px, 74%); min-height: 38px; display: inline-flex; align-items: center; gap: 7px; border: 1px solid rgba(255,255,255,.20); border-radius: 999px; background: transparent; color: #e8e8e8; padding: 7px 11px; font-size: 14px; line-height: 1.2; box-shadow: none; }
.deleted-icon { width: 19px; height: 19px; flex: 0 0 19px; display: block; object-fit: contain; opacity: .95; }
.deleted-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.deleted-time { color: rgba(255,255,255,.56); font-size: 12px; line-height: 1; white-space: nowrap; margin-left: 6px; }


.msg-long-text { min-width: 0; overflow-wrap: anywhere; word-break: break-word; white-space: pre-wrap; }
.msg-long-preview, .msg-long-full { white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; }
.msg-long-preview { display: -webkit-box; -webkit-line-clamp: 17; -webkit-box-orient: vertical; overflow: hidden; }
.msg-long-full { display: block; }
.msg-long-full[hidden], .msg-read-more[hidden] { display: none; }
.msg-read-more { display: inline-block; border: 0; background: transparent; color: inherit; padding: 0; margin: 4px 0 0; font: inherit; font-weight: 700; line-height: inherit; cursor: pointer; }
.msg-spoiler { border-radius: 4px; background: rgba(255,255,255,.22); color: transparent; text-shadow: 0 0 7px rgba(255,255,255,.46); padding: 0 2px; transition: color .12s ease, text-shadow .12s ease, background .12s ease; }
.msg-spoiler:hover, .msg-spoiler:focus-within { color: inherit; text-shadow: none; background: rgba(255,255,255,.14); }
.msg-mono { font-family: var(--mono); font-size: .95em; background: rgba(0,0,0,.18); border-radius: 4px; padding: 0 3px; }
.msg-read-more:hover, .msg-read-more:focus-visible { text-decoration: underline; outline: none; }
.sticker-shell { width: fit-content; max-width: min(220px, 64vw); background: transparent; box-shadow: none; padding: 0; border: 0; border-radius: 0; position: relative; overflow: visible; }
.sticker-frame { width: 200px; height: 200px; max-width: min(200px, 64vw); max-height: min(200px, 64vw); display: grid; place-items: center; background: transparent; border: 0; box-shadow: none; }
.sticker-frame img, .sticker-frame video { width: 100%; height: 100%; object-fit: contain; display: block; border: 0; border-radius: 0; background: transparent; }
.sticker-fallback { width: 200px; height: auto; min-height: 122px; max-width: min(220px, 64vw); padding: 18px 16px; border-radius: 18px; background: rgba(255,255,255,.07); color: #dedede; text-align: center; gap: 8px; align-content: center; box-sizing: border-box; }
.sticker-fallback-emoji { font-size: 44px; line-height: 1; }
.sticker-fallback-text { font-size: 13px; line-height: 1.25; color: #cfcfcf; font-weight: 500; overflow-wrap: anywhere; }
.sticker-meta { display: flex; justify-content: flex-end; margin-top: 4px; padding-right: 2px; }
.sticker-shell .msg-time-group { margin-bottom: 0; padding-left: 0; }

.all-audio-list { display: grid; gap: 0; }
.all-audio-row { min-height: 74px; border-radius: 10px; display: grid; grid-template-columns: 52px minmax(0, 1fr) auto; align-items: center; gap: 18px; padding: 10px 20px; color: var(--text); text-decoration: none; border: 0; background: transparent; cursor: pointer; }
.all-audio-row:hover, .all-audio-row:focus-visible { background: rgba(255,255,255,.035); outline: none; }
.all-audio-icon-box { width: 52px; height: 52px; border-radius: 6px; background: #454545; display: grid; place-items: center; overflow: hidden; }
.all-audio-icon-box img { width: 38px; height: 38px; display: block; object-fit: contain; opacity: .92; }
.all-audio-main { min-width: 0; display: grid; gap: 4px; }
.all-audio-title, .all-audio-meta { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.all-audio-title { color: #eeeeee; font-size: 15px; line-height: 1.25; font-weight: 450; }
.all-audio-meta { color: var(--muted); font-size: 13px; line-height: 1.25; }
.all-audio-date { color: var(--muted); font-size: 14px; line-height: 1; white-space: nowrap; justify-self: end; }
.all-audio-probe { display: none; }

.all-link-list, .all-file-list { display: grid; gap: 0; }
.all-link-row, .all-file-row { min-height: 74px; border-radius: 10px; display: grid; grid-template-columns: 52px minmax(0, 1fr) auto; align-items: center; gap: 18px; padding: 10px 20px; color: var(--text); text-decoration: none; border: 0; background: transparent; cursor: pointer; width: 100%; text-align: left; }
.all-link-row:hover, .all-link-row:focus-visible, .all-file-row:hover, .all-file-row:focus-visible { background: rgba(255,255,255,.035); outline: none; }
.all-link-icon-box { width: 50px; height: 50px; border-radius: 8px; background: #454545; display: grid; place-items: center; justify-self: center; overflow: hidden; }
.all-link-icon-box img { width: 22px; height: 22px; display: block; object-fit: contain; opacity: .95; }
.all-file-icon { width: 50px; height: 50px; border-radius: 8px; display: block; object-fit: contain; justify-self: center; }
.all-link-main, .all-file-main { min-width: 0; display: grid; gap: 3px; }
.all-link-title, .all-link-url, .all-link-meta, .all-file-title, .all-file-meta { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.all-link-title, .all-file-title { color: #eeeeee; font-size: 15px; line-height: 1.25; font-weight: 450; }
.all-link-url { color: #b8b8b8; font-size: 14px; line-height: 1.25; text-decoration: underline; text-underline-offset: 2px; }
.all-link-url.primary { color: #eeeeee; font-size: 15px; font-weight: 450; text-decoration: underline; }
.all-link-meta, .all-file-meta { color: var(--muted); font-size: 13px; line-height: 1.25; }
.all-link-date, .all-file-date { color: var(--muted); font-size: 14px; line-height: 1; white-space: nowrap; justify-self: end; }

.unregistered-footer { flex: 0 0 auto; min-height: 64px; border-top: 1px solid rgba(255,255,255,.12); background: #121212; color: #e5e5e5; display: grid; place-items: center; gap: 4px; padding: 12px 22px; text-align: center; font-size: 14px; line-height: 1.35; }
.unregistered-footer strong { color: #f2f2f2; font-weight: 700; }
.unregistered-footer span { color: #dddddd; }
.messages { flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden; padding: 18px 20px 28px; overscroll-behavior: contain; }
.welcome { position: relative; height: 100%; display: grid; place-items: center; color: #fff; text-align: center; padding: 30px; }
.export-overview { display: flex; flex-direction: column; align-items: center; justify-content: center; color: #fff; }
.export-overview-icon { width: 125px; height: 125px; display: block; object-fit: contain; }
.export-overview-title { color: #fff; font-size: 18px; line-height: 1.15; font-weight: 650; margin: 0 0 12px; }
.export-overview-line { color: #fff; font-size: 12px; line-height: 1.55; margin: 0; }
.export-overview-spacer { height: 14px; }
.load-older { display: block; margin: 0 auto 18px; border: 1px solid var(--border); border-radius: 999px; background: var(--panel-2); color: var(--text); padding: 8px 14px; cursor: pointer; }
.load-older:hover { background: var(--panel-3); }
.date-sep { color: var(--muted); font-size: 12px; text-align: center; margin: 35px 0 30px; line-height: 1.2; }
.date-sep::before, .date-sep::after { content: none; display: none; }
.msg-wrap { display: flex; align-items: center; margin: 2px 0; position: relative; }
.msg-wrap.group-gap { margin-top: 14px; }
.msg-wrap.has-reactions { margin-bottom: 16px; }
.msg-wrap.incoming { justify-content: flex-start; }
.msg-wrap.outgoing { justify-content: flex-end; }
.msg-wrap.directionless, .msg-wrap.call { justify-content: center; }
.msg-wrap.call { margin: 12px 0; }
.bubble {
  width: fit-content;
  max-width: min(680px, 74%);
  border-radius: 18px;
  padding: 7px 11px 8px;
  line-height: 1.28;
  font-size: 14px;
  white-space: pre-wrap;
  word-wrap: break-word;
  overflow-wrap: anywhere;
  word-break: break-word;
  box-shadow: 0 1px 0 rgba(0,0,0,.18);
  position: relative;
  overflow: visible;
}
.incoming .bubble { background: #3a3b40; }
.outgoing .bubble { background: linear-gradient(180deg, #2366df, #1f5ac4); }
.directionless .bubble { background: transparent; color: var(--muted); box-shadow: none; font-size: 12px; text-align: center; }


.incoming .bubble.group-start { border-bottom-left-radius: 5px; }
.incoming .bubble.group-middle { border-top-left-radius: 5px; border-bottom-left-radius: 5px; }
.incoming .bubble.group-end { border-top-left-radius: 5px; }
.outgoing .bubble.group-start { border-bottom-right-radius: 5px; }
.outgoing .bubble.group-middle { border-top-right-radius: 5px; border-bottom-right-radius: 5px; }
.outgoing .bubble.group-end { border-top-right-radius: 5px; }
.msg-inline { display: inline-flex; align-items: flex-end; gap: 8px; flex-wrap: wrap; max-width: 100%; }
.msg-inline .msg-text { margin: 0; }
.msg-meta { display: flex; justify-content: flex-end; margin-top: 4px; }
.call-line { color: #bdbdbd; font-size: 13px; line-height: 1.35; text-align: center; white-space: pre-wrap; word-wrap: break-word; display: inline-flex; align-items: center; justify-content: center; gap: 8px; }
.call-event-icon { width: 16px; height: 16px; flex: 0 0 16px; object-fit: contain; display: block; opacity: .94; }
.call-line.call-failed { color: #cb392f; }
.call-stack { width: fit-content; max-width: min(680px, 74%); margin: 8px auto; }
.call-stack > summary { width: fit-content; margin: 0 auto; list-style: none; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 10px; background: #282828; color: #dedede; border-radius: 20px; padding: 8px 13px; font-size: 13px; line-height: 1.25; user-select: none; }
.call-stack > summary::-webkit-details-marker { display: none; }
.call-stack-arrow { display: inline-block; font-size: 12px; transition: transform .14s ease; }
.call-stack[open] .call-stack-arrow { transform: rotate(180deg); }
.call-stack-items { display: grid; gap: 6px; margin-top: 8px; padding: 2px 0; }
.call-stack .msg-wrap.call { margin: 3px 0; }
.msg-wrap.autodelete, .msg-wrap.safety, .msg-wrap.message-request, .msg-wrap.block-status, .msg-wrap.start-chat, .msg-wrap.pin-message, .msg-wrap.profile-change, .msg-wrap.group-creation, .msg-wrap.group-update { justify-content: center; margin: 12px 0; }
.event-line { display: flex; align-items: center; justify-content: center; gap: 8px; color: #bdbdbd; font-size: 13px; line-height: 1.35; text-align: center; white-space: pre-wrap; word-wrap: break-word; }
.event-icon { width: 20px; height: 20px; flex: 0 0 20px; object-fit: contain; opacity: .94; }
.event-inline-svg { width: 16px; height: 16px; flex: 0 0 16px; display: inline-grid; place-items: center; color: #bdbdbd; opacity: .94; }
.event-inline-svg svg { width: 16px; height: 16px; stroke: currentColor; fill: none; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.profile-change-card { display: grid; justify-items: center; gap: 18px; }
.pin-card { display: grid; justify-items: center; gap: 9px; }
.group-update-card { display: grid; justify-items: center; gap: 9px; }
.group-update-contact-link { border: 0; background: transparent; color: inherit; font: inherit; padding: 0; margin: 0; cursor: pointer; text-decoration: none; }
.group-update-contact-link:hover { text-decoration: underline; text-underline-offset: 2px; }
.group-update-stack > summary .event-icon { width: 20px; height: 20px; margin-right: -2px; }
.group-description-view { border: 0; border-radius: 999px; background: #4b4b4b; color: #fff; padding: 7px 15px; font-size: 13px; font-weight: 650; line-height: 1; cursor: pointer; }
.group-description-view:hover, .group-description-view:focus-visible { background: #5a5a5a; outline: none; }
.pin-jump { border: 0; border-radius: 999px; background: #4b4b4b; color: #fff; padding: 7px 15px; font-size: 13px; font-weight: 650; line-height: 1; cursor: pointer; }
.pin-jump:hover { background: #5a5a5a; }
.pin-jump:active { transform: translateY(1px); }
.jump-flash .bubble, .jump-flash.event-target, .jump-flash .event-line { outline: 2px solid rgba(255,255,255,.36); outline-offset: 3px; border-radius: 14px; transition: outline-color .4s ease; }
.event-stack { width: fit-content; max-width: min(680px, 74%); margin: 8px auto; }
.event-stack > summary { width: fit-content; margin: 0 auto; list-style: none; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 10px; background: #282828; color: #dedede; border-radius: 20px; padding: 8px 13px; font-size: 13px; line-height: 1.25; user-select: none; }
.event-stack > summary::-webkit-details-marker { display: none; }
.event-stack[open] .call-stack-arrow { transform: rotate(180deg); }
.event-stack-items { display: grid; gap: 6px; margin-top: 8px; padding: 2px 0; }
.event-stack .msg-wrap.autodelete, .event-stack .msg-wrap.safety, .event-stack .msg-wrap.message-request, .event-stack .msg-wrap.block-status, .event-stack .msg-wrap.start-chat, .event-stack .msg-wrap.pin-message, .event-stack .msg-wrap.group-creation, .event-stack .msg-wrap.group-update { margin: 3px 0; }
.msg-text:empty { display:none; }
.msg-text { min-width: 0; overflow-wrap: anywhere; word-break: break-word; }
.msg-time {
  color: rgba(255,255,255,.52);
  font-size: 11px;
  line-height: 1;
  white-space: nowrap;
  flex: 0 0 auto;
}
.incoming .msg-time { color: rgba(255,255,255,.48); }
.msg-edited { color: rgba(255,255,255,.52); font-size: 11px; line-height: 1; white-space: nowrap; }
.incoming .msg-edited { color: rgba(255,255,255,.48); }
.msg-time-group { display: inline-flex; align-items: center; gap: 4px; flex: 0 0 auto; white-space: nowrap; padding-left: 5px; margin-bottom: -3px; }
.msg-status-icon { width: 17px; height: 17px; display: block; object-fit: contain; opacity: .9; flex: 0 0 17px; }
.msg-pin-icon { width: 13px; height: 13px; flex: 0 0 13px; display: block; object-fit: contain; opacity: .78; filter: brightness(1.35); }
.quote { border-left: 3px solid rgba(255,255,255,.42); background: rgba(0,0,0,.16); padding: 6px 8px; border-radius: 8px; margin-bottom: 6px; color: rgba(255,255,255,.82); font-size: 13px; }
.quote[data-target-ts] { cursor: pointer; }
.quote[data-target-ts]:hover { background: rgba(255,255,255,.08); }
.quote-author { font-weight: 700; margin-bottom: 2px; }
.quote-text { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
.quote-more { color: rgba(255,255,255,.72); line-height: 1.1; }
.reactions {
  position: absolute;
  bottom: -16px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  z-index: 3;
  pointer-events: auto;
}
.incoming .reactions { right: -10px; justify-content: flex-end; }
.outgoing .reactions { left: -10px; justify-content: flex-start; }
.reaction {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  min-height: 19px;
  background: #4a4b51;
  border: 1px solid rgba(255,255,255,.16);
  border-radius: 999px;
  padding: 2px 6px;
  font-size: 13px;
  line-height: 1;
  box-shadow: 0 1px 3px rgba(0,0,0,.35);
}
.media-shell { width: fit-content; max-width: min(390px, 74vw); position: relative; overflow: visible; }
.media-only .media-shell, .media-card .media-shell { background: transparent; box-shadow: none; padding: 0; border-radius: 18px; }
.attachments { display: grid; gap: 8px; margin-top: 7px; }
.media-shell .attachments, .attachments.attachment-gallery-wrap { margin-top: 0; gap: 0; }
.attachment img { max-width: min(480px, 100%); max-height: 520px; border-radius: 13px; display: block; background: rgba(0,0,0,.2); }
.attachment video { max-width: min(520px, 100%); max-height: 540px; border-radius: 13px; display: block; }
.attachment audio { width: min(420px, 100%); display:block; }
.attachment-gallery-wrap { width: fit-content; max-width: 100%; }
.media-gallery { width: fit-content; max-width: 100%; display: grid; gap: 2px; border: 1px solid rgba(255,255,255,.18); border-radius: 18px; overflow: hidden; background: rgba(255,255,255,.10); box-shadow: 0 1px 0 rgba(0,0,0,.24); }
.media-gallery.media-count-1 { display: block; width: fit-content; max-width: min(390px, 74vw); background: #111; box-shadow: 0 1px 0 rgba(0,0,0,.24); }
.media-gallery.media-count-1 .media-tile { width: min(var(--media-w, 390px), 74vw); aspect-ratio: var(--media-aspect, 1 / 1); max-height: 540px; min-width: 0; }
.media-gallery.media-count-2 { width: 390px; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: 220px; }
.media-gallery.media-count-3 { width: 390px; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: repeat(2, 109px); }
.media-gallery.media-count-4 { width: 390px; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: repeat(2, 150px); }
.media-gallery.media-count-5, .media-gallery.media-count-more { width: 390px; grid-template-columns: repeat(6, minmax(0, 1fr)); grid-template-rows: 150px 100px; }
.media-gallery.media-count-2, .media-gallery.media-count-3, .media-gallery.media-count-4, .media-gallery.media-count-5, .media-gallery.media-count-more { max-width: min(390px, 74vw); }
.media-gallery.media-count-3 .media-tile:nth-child(1) { grid-row: 1 / 3; }
.media-gallery.media-count-5 .media-tile:nth-child(1), .media-gallery.media-count-more .media-tile:nth-child(1) { grid-column: 1 / 4; grid-row: 1; }
.media-gallery.media-count-5 .media-tile:nth-child(2), .media-gallery.media-count-more .media-tile:nth-child(2) { grid-column: 4 / 7; grid-row: 1; }
.media-gallery.media-count-5 .media-tile:nth-child(3), .media-gallery.media-count-more .media-tile:nth-child(3) { grid-column: 1 / 3; grid-row: 2; }
.media-gallery.media-count-5 .media-tile:nth-child(4), .media-gallery.media-count-more .media-tile:nth-child(4) { grid-column: 3 / 5; grid-row: 2; }
.media-gallery.media-count-5 .media-tile:nth-child(5), .media-gallery.media-count-more .media-tile:nth-child(5) { grid-column: 5 / 7; grid-row: 2; }
.media-tile { position: relative; min-width: 0; min-height: 0; border: 0; padding: 0; margin: 0; display: block; background: #111; cursor: pointer; overflow: hidden; appearance: none; }
.media-gallery.media-count-1 .media-tile { border-radius: 17px; overflow: hidden; max-width: min(390px, 74vw); }
.media-tile img, .media-tile video { width: 100%; height: 100%; display: block; object-fit: cover; background: #111; }
.media-gallery.media-count-1 .media-tile img, .media-gallery.media-count-1 .media-tile video { width: 100%; height: 100%; min-width: 0; max-width: none; max-height: none; object-fit: contain; object-position: center center; }

.media-gallery.media-count-1.media-has-video { border: 0; background: transparent; box-shadow: none; }
.video-play-overlay { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); width: 48px; height: 48px; border-radius: 50%; background: #111111; display: grid; place-items: center; pointer-events: none; box-shadow: 0 1px 10px rgba(0,0,0,.35); }
.video-play-overlay::before { content: ''; width: 0; height: 0; border-top: 11px solid transparent; border-bottom: 11px solid transparent; border-left: 16px solid #FFFFFF; transform: translateX(2px); }
.video-play-overlay.small { width: 24px; height: 24px; }
.video-play-overlay.small::before { border-top-width: 6px; border-bottom-width: 6px; border-left-width: 9px; }
.media-more-overlay { position: absolute; inset: 0; display: grid; place-items: center; background: rgba(0,0,0,.48); color: #fff; font-size: 16px; font-weight: 450; line-height: 1; text-shadow: 0 1px 3px rgba(0,0,0,.65); }
.media-caption { width: 100%; max-width: min(390px, 74vw); margin-top: 0; padding: 8px 12px 9px; border-radius: 0 0 18px 18px; color: #f3f4f6; background: #68677d; line-height: 1.28; font-size: 14px; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; display: flex; align-items: flex-end; justify-content: space-between; gap: 10px; }
.outgoing .media-caption { background: linear-gradient(180deg, #2366df, #1f5ac4); }
.media-caption .msg-text { min-width: 0; }
.media-caption .msg-time-group { padding-left: 0; margin-bottom: 0; }
.media-card .media-gallery { border-bottom-left-radius: 0; border-bottom-right-radius: 0; }
.media-meta-overlay { position: absolute; right: 8px; bottom: 7px; min-height: 19px; display: inline-flex; align-items: center; justify-content: center; padding: 3px 6px; border-radius: 999px; background: rgba(0,0,0,.42); color: rgba(255,255,255,.92); pointer-events: none; backdrop-filter: blur(5px); }
.media-meta-overlay .msg-time-group { padding-left: 0; margin-bottom: 0; gap: 3px; }
.media-meta-overlay .msg-time { color: rgba(255,255,255,.92); text-shadow: 0 1px 2px rgba(0,0,0,.65); }
.media-meta-overlay .msg-status-icon { width: 16px; height: 16px; flex-basis: 16px; filter: drop-shadow(0 1px 2px rgba(0,0,0,.65)); }
.media-preview-dialog { position: fixed; inset: 0; width: 100dvw; height: 100dvh; max-width: none; max-height: none; margin: 0; border: 0; padding: 0; border-radius: 0; background: #000000; color: #fff; overflow: hidden; box-shadow: none; box-sizing: border-box; }
.media-preview-dialog::backdrop { background: #000000; }
.media-preview-frame { position: absolute; inset: 0; width: 100%; height: 100%; display: block; background: #000000; overflow: hidden; cursor: default; }
.media-preview-slot { position: absolute; inset: 56px 88px 110px; display: flex; align-items: center; justify-content: center; pointer-events: auto; box-sizing: border-box; min-width: 0; min-height: 0; overflow: hidden; }
.media-preview-content-box { --media-ratio: 1; --media-aspect: 1 / 1; width: min(calc(100dvw - 176px), calc((100dvh - 166px) * var(--media-ratio))); max-width: 100%; max-height: 100%; aspect-ratio: var(--media-aspect); display: flex; align-items: center; justify-content: center; pointer-events: auto; }
.media-preview-img, .media-preview-video { width: 100%; height: 100%; max-width: 100%; max-height: 100%; object-fit: contain; object-position: center center; display: block; pointer-events: auto; }
.media-preview-img { max-height: 775px; }
.media-preview-video { background: #000; }
.media-preview-close, .media-preview-nav { position: absolute; z-index: 6; border: 0; color: #fff; background: transparent; cursor: pointer; display: grid; place-items: center; text-shadow: 0 1px 6px rgba(0,0,0,.9); }
.media-preview-close { top: 18px; right: 24px; width: auto; height: auto; border-radius: 0; font-size: 38px; line-height: 1; padding: 0; }
.media-preview-nav { top: 50%; transform: translateY(-50%); width: auto; height: auto; border-radius: 0; font-size: 64px; line-height: 1; padding: 0 24px; }
.media-preview-prev { left: 0; }
.media-preview-next { right: 0; }
.media-preview-nav[hidden] { display: none; }
.media-preview-thumbs-wrap { position: absolute; left: 0; right: 0; bottom: 54px; height: 56px; overflow: hidden; pointer-events: none; z-index: 5; }
.media-preview-thumbs { height: 56px; display: flex; align-items: center; gap: 8px; padding: 0; transition: transform .16s ease; will-change: transform; pointer-events: auto; }
.media-preview-thumb { position: relative; width: 46px; height: 46px; flex: 0 0 46px; border: 0; padding: 0; border-radius: 8px; overflow: hidden; background: #111; cursor: pointer; opacity: .72; box-shadow: 0 0 0 1px rgba(255,255,255,.14); }
.media-preview-thumb img, .media-preview-thumb video { width: 100%; height: 100%; display: block; object-fit: cover; }
.media-preview-thumb.is-active { border: 4px solid #FFFFFF; opacity: 1; box-shadow: none; }
.media-preview-caption { position: absolute; left: 50%; bottom: 18px; transform: translateX(-50%); max-width: min(720px, calc(100% - 120px)); border-radius: 0; background: transparent; padding: 0; color: rgba(255,255,255,.82); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-shadow: 0 1px 4px rgba(0,0,0,.9); z-index: 5; }
.bubble > .attachments:first-child { margin-top: 0; }
.attachments + .msg-text, .attachments + .msg-inline { margin-top: 7px; }
.file-card { width: min(205px, 58vw); min-height: 42px; border: 0; background: transparent; border-radius: 12px; padding: 0; color: inherit; text-decoration: none; display: grid; grid-template-columns: 38px minmax(0, 1fr); align-items: center; gap: 9px; }
.file-card:hover .file-title, .file-card:focus-visible .file-title { text-decoration: underline; }
.file-card:focus-visible { outline: 2px solid rgba(255,255,255,.18); outline-offset: 3px; }
.file-card.is-broken { opacity: .72; }
.file-icon-box { width: 38px; height: 38px; border-radius: 0; display: grid; place-items: center; background: transparent; overflow: visible; }
.file-icon-box img { width: 32px; height: 32px; display: block; object-fit: contain; opacity: .96; }
.file-copy { min-width: 0; display: grid; gap: 3px; }
.file-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: rgba(255,255,255,.96); font-size: 14px; line-height: 1.08; font-weight: 650; }
.file-meta { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: rgba(255,255,255,.62); font-size: 12px; line-height: 1.1; }
.incoming .file-meta { color: rgba(255,255,255,.56); }
.audio-card { width: min(245px, 62vw); min-height: 48px; border: 0; background: transparent; color: inherit; display: grid; grid-template-columns: 38px minmax(0, 1fr); align-items: center; gap: 9px; padding: 0; }
.audio-open { border: 0; padding: 0; margin: 0; background: transparent; color: inherit; cursor: pointer; }
.audio-open:focus-visible { outline: 2px solid rgba(255,255,255,.2); outline-offset: 3px; border-radius: 999px; }
.audio-play { width: 38px; height: 38px; border-radius: 999px; display: grid; place-items: center; background: rgba(255,255,255,.20); }
.audio-play::before { content: ''; width: 0; height: 0; border-top: 8px solid transparent; border-bottom: 8px solid transparent; border-left: 12px solid rgba(255,255,255,.92); transform: translateX(2px); }
.audio-wave { min-width: 0; height: 34px; border-radius: 9px; display: flex; align-items: center; justify-content: stretch; overflow: hidden; }
.audio-wave img { width: 100%; height: 28px; display: block; object-fit: fill; opacity: .78; pointer-events: none; }
.audio-card.is-broken { opacity: .55; }
.message-hover-actions { flex: 0 0 auto; position: relative; z-index: 18; opacity: 0; visibility: hidden; transition: opacity .12s ease, visibility .12s ease; }
.msg-wrap:hover .message-hover-actions, .msg-wrap:focus-within .message-hover-actions, .message-hover-actions.open { opacity: 1; visibility: visible; }
.incoming .message-hover-actions { order: 2; margin-left: 20px; }
.outgoing .message-hover-actions { order: -1; margin-right: 20px; }
.directionless .message-hover-actions, .msg-wrap.call .message-hover-actions, .msg-wrap.event-target .message-hover-actions { order: 2; margin-left: 16px; }
.message-menu-trigger { width: 30px; height: 30px; border: 0; border-radius: 999px; background: transparent; color: #dedede; display: grid; place-items: center; cursor: pointer; padding: 0; }
.message-menu-trigger:hover, .message-hover-actions.open .message-menu-trigger, .message-menu-trigger:focus-visible { background: rgba(255,255,255,.10); }
.message-menu-dots { display: flex; align-items: center; justify-content: center; gap: 3px; pointer-events: none; }
.message-menu-dots span { width: 4px; height: 4px; border-radius: 999px; background: currentColor; display: block; }
.message-menu { position: absolute; top: calc(100% + 6px); min-width: 176px; background: #3f3f3f; border: 0; border-radius: 12px; padding: 6px; box-shadow: 0 4px 9px rgba(0,0,0,.18); display: none; z-index: 90; }
.incoming .message-menu, .directionless .message-menu, .msg-wrap.call .message-menu, .msg-wrap.event-target .message-menu { left: 0; }
.outgoing .message-menu { right: 0; }
.message-hover-actions.open .message-menu { display: block; }
.message-menu-item { width: 100%; min-height: 36px; border: 0; border-radius: 9px; background: transparent; color: #dedede; display: flex; align-items: center; gap: 8px; padding: 8px 10px; font-size: 12px; line-height: 1.2; text-align: left; cursor: pointer; }
.message-menu-item:hover, .message-menu-item:focus-visible { background: rgba(255,255,255,.10); outline: none; }
.message-menu-icon { width: 20px; height: 20px; flex: 0 0 20px; object-fit: contain; opacity: .95; }
.message-info-panel .profile-panel-scroll { padding-top: 64px; }
.message-info-preview-section { max-width: 760px; margin: 0 auto 22px; padding: 2px 0 18px; }
.message-info-preview-wrap { display: flex; align-items: center; }
.message-info-preview-wrap.outgoing { justify-content: flex-end; }
.message-info-preview-wrap.incoming { justify-content: flex-start; }
.message-info-preview-wrap.directionless { justify-content: center; }
.message-info-preview-wrap .bubble, .message-info-preview-wrap .media-shell { max-width: min(390px, 72vw); }
.message-info-status-block { max-width: 760px; margin: 0 auto; border-top: 1px solid rgba(255,255,255,.16); padding: 18px 0 16px; }
.message-info-status-row { display: grid; grid-template-columns: minmax(120px, .32fr) minmax(0, 1fr); align-items: baseline; gap: 18px; padding: 4px 0; }
.message-info-status-key { color: #f1f1f1; font-size: 14px; line-height: 1.3; font-weight: 650; }
.message-info-status-value { color: #dcdcdc; font-size: 14px; line-height: 1.35; overflow-wrap: anywhere; }
.message-info-edit-action-wrap { max-width: 760px; margin: 0 auto; border-top: 1px solid rgba(255,255,255,.16); padding: 9px 0; }
.message-info-edit-action { width: 100%; min-height: 44px; border: 0; border-radius: 0; background: transparent; color: #f1f1f1; display: flex; align-items: center; gap: 16px; padding: 8px 12px; text-align: left; cursor: pointer; font-size: 14px; line-height: 1.2; }
.message-info-edit-action:hover, .message-info-edit-action:focus-visible { background: rgba(255,255,255,.055); outline: none; }
.message-info-edit-action img { width: 22px; height: 22px; flex: 0 0 22px; object-fit: contain; opacity: .96; }
.message-info-receipt-head { max-width: 760px; margin: 0 auto; border-top: 1px solid rgba(255,255,255,.16); padding: 18px 0 12px; display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.message-info-receipt-title { color: #f1f1f1; font-size: 15px; line-height: 1.25; font-weight: 650; }
.message-info-receipt-icons { display: inline-flex; align-items: center; gap: 4px; min-height: 18px; }
.message-info-receipt-icons img { width: 18px; height: 18px; object-fit: contain; opacity: .92; }
.message-info-person-row { max-width: 760px; margin: 0 auto; display: grid; grid-template-columns: 44px minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 8px 0 20px; }
.message-info-person-row .avatar { width: 44px; height: 44px; font-size: 18px; }
.message-info-person-main { min-width: 0; }
.message-info-person-title { color: #f1f1f1; font-size: 14px; line-height: 1.25; font-weight: 560; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.message-info-person-subtitle { color: var(--muted); font-size: 12px; line-height: 1.3; margin-top: 3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.message-info-person-time { color: #dcdcdc; font-size: 13px; white-space: nowrap; }
.message-info-meta-section { max-width: 760px; margin: 0 auto; border-top: 1px solid rgba(255,255,255,.16); padding: 16px 0 12px; }
.message-info-meta-heading { margin: 0 0 12px; color: #f1f1f1; font-size: 15px; line-height: 1.25; font-weight: 650; }
.message-info-meta-table { display: grid; }
.message-info-meta-row { display: grid; grid-template-columns: minmax(138px, .36fr) minmax(0, 1fr); gap: 18px; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.045); }
.message-info-meta-row:first-child { border-top: 0; }
.message-info-meta-key { color: var(--muted); font-size: 13px; line-height: 1.35; }
.message-info-meta-value { color: #e7e7e7; font-family: var(--mono); font-size: 12px; line-height: 1.35; overflow-wrap: anywhere; text-align: right; }
.edit-history-layer { position: absolute; inset: 0; z-index: 8; display: grid; place-items: center; padding: 20px; background: rgba(0,0,0,.22); }
.edit-history-card { position: relative; width: min(520px, calc(100vw - 32px)); min-height: min(430px, calc(100vh - 48px)); max-height: min(84vh, 720px); overflow: hidden; border: 0; border-radius: 24px; background: #2f2f2f; color: #eeeeee; box-shadow: 0 18px 70px rgba(0,0,0,.42); display: flex; }
.edit-history-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; margin: 10px 8px 10px 0; padding: 42px 20px 20px 28px; scrollbar-gutter: stable; }
.edit-history-scroll::before, .edit-history-scroll::after { content: ''; display: block; height: 10px; }
.edit-history-close { position: absolute; top: 10px; right: 12px; z-index: 3; width: 30px; height: 30px; border: 0; border-radius: 50%; background: transparent; color: #dedede; font-size: 26px; line-height: 1; padding: 0; cursor: pointer; }
.edit-history-close:hover, .edit-history-close:focus-visible { background: rgba(255,255,255,.08); outline: none; }
.edit-history-date { color: #ababab; font-size: 13px; line-height: 1.25; text-align: center; margin: 0 0 28px; }
.edit-history-preview { display: flex; justify-content: flex-end; padding: 0 12px 22px; }
.edit-history-preview .bubble { max-width: min(390px, 78vw); background: linear-gradient(180deg, #2366df, #1f5ac4); color: #fff; }
.edit-history-divider { height: 1px; background: rgba(255,255,255,.13); margin: 8px 0 25px; }
.edit-history-title { margin: 0 0 10px; color: #eeeeee; font-size: 15px; line-height: 1.25; font-weight: 650; }
.edit-history-list { display: grid; gap: 14px; justify-items: end; padding: 0 12px 10px; }
.edit-history-list .bubble { max-width: min(360px, 74vw); background: #666579; color: #f2f2f2; box-shadow: 0 1px 0 rgba(0,0,0,.20); }
.edit-history-list .media-shell { max-width: min(360px, 74vw); }
.edit-history-empty { color: var(--muted); font-size: 13px; text-align: center; padding: 14px 0 4px; }
mark { background: #facc15; color: #111827; border-radius: 4px; padding: 0 2px; }
.calls-list { padding: 6px; overflow: visible; }
.call-row { display: grid; grid-template-columns: 48px minmax(0, 1fr) 28px; gap: 10px; align-items: center; padding: 10px; border-radius: 14px; cursor: pointer; color: var(--text); margin-top: 5px; }
.call-row:hover { background: rgba(255,255,255,.045); }
.call-row.active { background: #4a4a4a; }
.call-row .avatar { width: 48px; height: 48px; }
.call-row-main { min-width: 0; }
.call-title { font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.call-meta { color: var(--muted); font-size: 15px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.call-row.missed .call-meta, .call-row.declined .call-meta { color: var(--danger); }
.call-icon { width: 28px; height: 28px; display: grid; place-items: center; color: #d7d7d7; opacity: .92; }
.call-icon svg, .call-icon img { width: 21px; height: 21px; display: block; object-fit: contain; stroke: currentColor; }
.empty-list { color: var(--muted); padding: 20px; text-align:center; }
@media (max-width: 920px) {
  .app-shell { grid-template-columns: 58px 290px minmax(0,1fr); }
  .bubble { max-width: 86%; }
  .profile-panel-scroll { padding-left: 18px; padding-right: 18px; }
  .profile-actions-grid { gap: 10px; }
  .profile-action { width: 68px; }
  .profile-row { padding-left: 18px; padding-right: 18px; }
  .profile-meta-table { padding-left: 18px; padding-right: 18px; }
  .all-media-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .all-media-tab { min-width: 70px; padding-left: 10px; padding-right: 10px; }
}


.settings-sub-main { position: relative; }
.settings-back { position: absolute; left: 18px; top: 18px; width: 34px; height: 34px; border: 0; background: transparent; color: #ffffff; display: grid; place-items: center; cursor: pointer; padding: 0; z-index: 2; }
.settings-back svg { width: 22px; height: 22px; stroke: #ffffff; fill: none; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.settings-back:hover, .settings-back:focus-visible { outline: none; background: rgba(255,255,255,.06); border-radius: 50%; }
.settings-click-row { width: 100%; border: 0; background: transparent; text-align: left; color: inherit; cursor: pointer; }
.settings-click-row:hover, .settings-click-row:focus-visible { background: rgba(255,255,255,.035); outline: none; border-radius: 8px; }
.settings-page-subtitle { margin: 0 0 22px; color: #b8b8b8; font-size: 15px; line-height: 1.35; }
.settings-help-text { margin: 18px 0 0; color: #b8b8b8; font-size: 15px; line-height: 1.4; }
.privacy-radio-section { padding-left: 4px; }
.settings-radio-row { min-height: 48px; display: flex; align-items: center; gap: 20px; color: #e7e7e7; font-size: 17px; line-height: 1.2; }
.settings-radio { width: 22px; height: 22px; border-radius: 50%; border: 1.5px solid #555b66; display: inline-block; position: relative; flex: 0 0 22px; }
.settings-radio.selected { border-color: #2f7cff; }
.settings-radio.selected::after { content: ''; position: absolute; inset: 4px; border-radius: 50%; background: #2f7cff; }
.settings-person-list, .settings-folder-list { display: grid; gap: 6px; }
.settings-person-row { min-height: 56px; border: 0; border-radius: 10px; background: transparent; color: #e6e6e6; display: grid; grid-template-columns: 48px minmax(0, 1fr); gap: 14px; align-items: center; text-align: left; padding: 6px 12px; }
button.settings-person-row.clickable { cursor: pointer; }
button.settings-person-row.clickable:hover, button.settings-person-row.clickable:focus-visible { background: rgba(255,255,255,.045); outline: none; }
.settings-person-row .avatar { width: 48px; height: 48px; font-size: 18px; }
.settings-person-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 16px; line-height: 1.2; }
.settings-folder-row { min-height: 56px; width: 100%; border: 0; background: transparent; color: #e5e5e5; display: grid; grid-template-columns: 48px minmax(0,1fr); gap: 14px; align-items: center; text-align: left; cursor: pointer; padding: 4px 8px; font-size: 16px; }
.settings-folder-row:hover, .settings-folder-row:focus-visible { background: rgba(255,255,255,.035); border-radius: 10px; outline: none; }
.settings-folder-icon, .settings-plus-avatar { width: 44px; height: 44px; border-radius: 50%; background: rgba(255,255,255,.06); display: grid; place-items: center; color: #d8d8d8; font-size: 28px; line-height: 1; }
.settings-folder-icon img { width: 25px; height: 25px; display: block; object-fit: contain; opacity: .92; }
.settings-input-fake { min-height: 48px; border: 2px solid #777; border-radius: 6px; background: #303030; color: #e5e5e5; display: flex; align-items: center; justify-content: space-between; padding: 0 13px; font-size: 16px; }
.settings-profile-button { width: 100%; border: 0; background: transparent; color: #e5e5e5; text-align: left; cursor: pointer; }
.settings-profile-button:hover, .settings-profile-button:focus-visible { background: rgba(255,255,255,.045); outline: none; }
.settings-profile-emoji { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center; background: #f6efcf; color: #111; font-size: 24px; line-height: 1; }
.settings-profile-emoji.large { width: 48px; height: 48px; font-size: 25px; }
.notification-profile-hero-row { display: flex; align-items: center; gap: 16px; border-top: 0; }
.notification-profile-title { color: #e8e8e8; font-size: 17px; line-height: 1.2; }
.settings-select-real { min-width: 245px; max-width: 360px; min-height: 38px; border: 1px solid #5f5f5f; border-radius: 5px; background: #1d1d1d; color: #eeeeee; padding: 0 10px; }

.profile-group-description { margin: 7px auto 0; max-width: min(520px, 80vw); color: #bdbdbd; font-size: 15px; line-height: 1.35; text-align: center; white-space: normal; overflow-wrap: anywhere; }
.profile-group-description.clamped { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.profile-group-description-read-more { margin-top: 4px; border: 0; background: transparent; color: #eeeeee; font-size: 14px; line-height: 1.2; font-weight: 700; cursor: pointer; padding: 2px 4px; }
.profile-group-description-read-more:hover, .profile-group-description-read-more:focus-visible { text-decoration: underline; text-underline-offset: 2px; outline: none; }
.profile-member-list { display: grid; gap: 2px; padding: 0 24px 8px; }
.profile-member-row { min-height: 62px; display: grid; grid-template-columns: 48px minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 6px 0; color: #ededed; }
.profile-member-row .avatar { width: 48px; height: 48px; font-size: 18px; }
.profile-member-main { min-width: 0; display: grid; gap: 4px; }
.profile-member-name { color: #eeeeee; font-size: 15px; line-height: 1.2; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.profile-member-label { width: fit-content; max-width: 260px; min-height: 20px; border-radius: 999px; background: rgba(255,255,255,.10); color: #dcdcdc; padding: 2px 8px; font-size: 12px; line-height: 1.25; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.profile-member-role { justify-self: end; color: #a8a8a8; font-size: 14px; line-height: 1.2; }
.profile-group-permissions-page .profile-panel-scroll { padding-top: 64px; }
.profile-permissions-section { max-width: 760px; margin: 0 auto; padding: 24px 24px 0; }
.profile-permissions-heading { margin: 0 0 18px; color: #eeeeee; font-size: 17px; line-height: 1.25; font-weight: 650; }
.profile-permission-row { min-height: 54px; display: flex; align-items: center; justify-content: space-between; gap: 20px; color: #eeeeee; font-size: 16px; line-height: 1.25; }
.profile-permission-value { color: #b8b8b8; font-size: 15px; line-height: 1.25; white-space: nowrap; }
.profile-row-button { border: 0; border-radius: 10px; background: transparent; text-align: left; cursor: pointer; }
.profile-row-button:hover, .profile-row-button:focus-visible { background: rgba(255,255,255,.035); outline: none; }
.profile-image-row-icon { width: 24px; height: 24px; object-fit: contain; opacity: .94; }
.settings-action-row { cursor: default; }
.settings-action-row:hover, .settings-action-row:focus-within { background: transparent; }
.settings-action-row .settings-pill-button { cursor: pointer; }
.settings-action-row .settings-pill-button:hover, .settings-action-row .settings-pill-button:focus-visible { background: #444; outline: none; }
.export-created-footer { position: absolute; left: 0; right: 0; bottom: 20px; z-index: 55; color: rgba(255,255,255,.42); font-size: 12px; line-height: 1.35; text-align: center; pointer-events: none; }
.main > .export-created-footer { position: absolute; left: 0; right: 0; bottom: 20px; }

"""

APP_JS = r"""
(() => {
  const data = window.SIGNAL_EXPORT_DATA || {chats: [], chatFolders: [], ownerProfile: {}, settingsMeta: {}, messagesByChat: {}, calls: [], exportInfo: {}};
  data.chatFolders = Array.isArray(data.chatFolders) ? data.chatFolders : [];
  const state = {
    view: 'chats',
    settingsSection: 'profile',
    selectedChatId: null,
    selectedFolderId: sessionStorage.getItem(storageKey('selectedFolderId')) || 'all',
    search: '',
    visibleCounts: {},
    pendingOlderRestore: null,
    pendingJumpToMessage: null,
    allMediaVisibleCounts: {},
    allMediaActiveTabs: {},
    allMediaSorts: {},
    exportTimeZone: localStorage.getItem(storageKey('exportTimeZone')) || 'UTC',
    exportAppearanceMode: localStorage.getItem(storageKey('exportAppearanceMode')) || 'dark',
  };
  const root = document.getElementById('app');
  const maxInitial = Number(data.exportInfo?.maxInitialMessages || 120);
  if (data.exportInfo?.mode === 'single' && data.chats.length) state.selectedChatId = data.chats[0].id;

  const IMAGE_ROOT = data.exportInfo?.mode === 'single' ? '../../resources/images' : 'resources/images';
  function imageAsset(section, file) {
    return `${IMAGE_ROOT}/${section}/${file}`;
  }
  function iconAsset(file) {
    return imageAsset('icons', file);
  }

  const SIGNAL_CHAT_EXPORT_ICON = iconAsset('signal-chat-logo.png');

  function storageKey(k) {
    const mode = (window.SIGNAL_EXPORT_DATA?.exportInfo?.mode || 'root');
    return `sigexport:${mode}:${location.pathname}:${k}`;
  }

  function railIconSrc(view) {
    const iconSet = RAIL_ICONS[view] || {};
    return iconSet[state.view === view ? 'filled' : 'hollow'] || '';
  }

  function renderRailButton(view, label) {
    return `<button class="rail-btn ${state.view === view ? 'active' : ''}" data-view="${esc(view)}" aria-label="${esc(label)}" title="${esc(label)}"><img class="rail-icon" src="${railIconSrc(view)}" alt=""></button>`;
  }

  const AUTODELETE_TIMER_ICONS = {
    on: iconAsset('autodelete-timer-on.png'),
    off: iconAsset('autodelete-timer-off.png'),
  };

  const RAIL_ICONS = {
    chats: {
      filled: iconAsset('chat-bubble-filled.png'),
      hollow: iconAsset('chat-bubble-hollow.png'),
    },
    calls: {
      filled: iconAsset('phone-filled.png'),
      hollow: iconAsset('phone-hollow.png'),
    },
    settings: {
      filled: iconAsset('gear-filled.png'),
      hollow: iconAsset('gear-hollow.png'),
    },
  };

  const CHAT_ACTION_ICONS = {
    settings: iconAsset('gear-hollow.png'),
    allMedia: iconAsset('all-media.png'),
    openSingle: iconAsset('top-right-arrow.png'),
  };

  const SAFETY_NUMBER_VERIFIED_ICON = iconAsset('safety-num-verified.png');
  const MESSAGE_REQUEST_ACCEPTED_ICON = iconAsset('accept-message-request.png');
  const BLOCKED_ICON = iconAsset('blocked.png');
  const UNBLOCKED_ICON = iconAsset('accept-message-request.png');
  const START_CHAT_ICON = iconAsset('accept-message-request.png');
  const PERSON_ICON = iconAsset('person.png');
  const NEW_PIN_ICON = iconAsset('pin.png');
  const GROUP_UPDATE_SUMMARY_ICON = iconAsset('people.png');
  const GROUP_UPDATE_DEFAULT_ICON = iconAsset('megaphone.png');
  const CIRCLED_X_ICON = iconAsset('circled-x.png');
  const FILE_ICON = iconAsset('file.png');
  const AUDIO_ICON = iconAsset('audio.png');
  const ATTACHMENT_FILE_ICON = iconAsset('attachment-file.png');
  const LINK_ICON = iconAsset('link.png');
  const AUDIO_ATTACHMENT_IMAGE = iconAsset('audio-attachment.png');
  const CLIPBOARD_ICON = iconAsset('clipboard.png');
  const INFORMATION_ICON = iconAsset('information.png');
  const EDIT_HISTORY_ICON = iconAsset('pencil.png');
  const SORT_ICON = iconAsset('sort.png');
  const CHECKMARK_ICON = iconAsset('checkmark.png');
  const GO_TO_MESSAGE_ICON = iconAsset('go-to-message.png');
  const LIST_ICON = iconAsset('list.png');
  const APPEARANCE_ICON = iconAsset('appearance.png');
  const NOTIFICATION_ICON = iconAsset('notification.png');
  const LOCK_ICON = iconAsset('lock.png');
  const PIE_CHART_ICON = iconAsset('pie-chart.png');
  const GITHUB_ICON = iconAsset('github.png');
  const FOLDER_ICON = iconAsset('folder.png');
  const KEY_ICON = iconAsset('key.png');

  const MESSAGE_STATUS_ICONS = {
    sent: iconAsset('message-check-one-hollow.png'),
    delivered: iconAsset('message-check-two-hollow.png'),
    read: iconAsset('message-check-two-filled.png'),
  };

  const PHONE_ICON_HOLLOW = iconAsset('phone-hollow.png');
  const RED_PHONE_ICON_HOLLOW = iconAsset('phone-hollow-red.png');
  const NOTE_TO_SELF_CERTIFIED_CHECKMARK_ICON = iconAsset('signal-certified-checkmark.png');

  function esc(s) {
    return String(s ?? '').replace(/[&<>'"]/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[ch]));
  }
  function avatarStyle(chat) {
    const bg = /^#[0-9a-f]{6}$/i.test(chat?.avatarBg || '') ? chat.avatarBg : '#d7d7d9';
    const fg = /^#[0-9a-f]{6}$/i.test(chat?.avatarFg || '') ? chat.avatarFg : '#5c5c5c';
    return `--avatar-bg:${bg};--avatar-fg:${fg}`;
  }
  function resolveImageSrc(value) {
    const src = String(value || '').trim();
    if (!src) return '';
    if (/^data:image\/(?:png|svg\+xml);base64,[A-Za-z0-9+/=]+$/i.test(src)) return src;
    if (/^(?:https?:|file:|javascript:)/i.test(src)) return '';
    if (src.startsWith('resources/images/')) {
      return data.exportInfo?.mode === 'single'
        ? src.replace(/^resources\/images\//, '../../resources/images/')
        : src;
    }
    if (src.startsWith('_assets/images/')) {
      return data.exportInfo?.mode === 'single'
        ? src
        : src.replace(/^_assets\/images\//, 'resources/images/');
    }
    if (/^(?:icons|avatars)\//.test(src)) return `${IMAGE_ROOT}/${src}`;
    if (/^images\/(?:icons|avatars)\//.test(src)) return `${IMAGE_ROOT}/${src.replace(/^images\//, '')}`;
    return '';
  }
  function avatarImageSrc(chat) {
    return resolveImageSrc(chat?.avatarImage);
  }
  function renderAvatar(chat) {
    const src = avatarImageSrc(chat);
    if (src) {
      return `<div class="avatar avatar-image"><img src="${esc(src)}" alt="${esc(chat?.title || 'avatar')}"></div>`;
    }
    return `<div class="avatar" style="${avatarStyle(chat)}">${esc(chat?.avatar || '?')}</div>`;
  }
  function renderCallIcon(failed = false) {
    const icon = failed ? RED_PHONE_ICON_HOLLOW : PHONE_ICON_HOLLOW;
    return `<div class="call-icon" aria-hidden="true"><img src="${esc(icon)}" alt=""></div>`;
  }
  function renderNoteToSelfBadge(chat, className = 'note-self-badge') {
    if (!chat?.isNoteToSelf) return '';
    return `<img class="${esc(className)}" src="${NOTE_TO_SELF_CERTIFIED_CHECKMARK_ICON}" alt="" aria-hidden="true">`;
  }
  function renderChatTitle(chat, q) {
    return `<span class="chat-title-text">${highlight(chat?.title || '', q)}</span>${renderNoteToSelfBadge(chat)}`;
  }
  function renderEventStackSummary(icon, label) {
    return `<summary><img class="event-icon event-stack-summary-icon" src="${icon}" alt="" aria-hidden="true"><span>${label}</span><span class="call-stack-arrow">⌄</span></summary>`;
  }
  function callRowClass(c) {
    const label = norm(c?.callListLabel);
    const display = norm(c?.callSidebarLabel || c?.callDisplayLabel || '');
    if (label === 'missed' || display === 'missed') return 'missed';
    if (label === 'declined' || display === 'declined') return 'declined';
    if (label === 'unanswered' || display === 'unanswered') return 'missed';
    return '';
  }
  function fmtCount(n) { return new Intl.NumberFormat().format(n || 0); }
  function norm(s) { return String(s || '').toLowerCase(); }
  function fullDateFromIso(value) {
    const d = value ? new Date(value) : null;
    if (!d || Number.isNaN(d.getTime())) return 'N/A';
    return new Intl.DateTimeFormat(undefined, {month: 'long', day: 'numeric', year: 'numeric'}).format(d);
  }
  function exportInfoDateText(key, fallbackIsoKey = '') {
    const value = String(data.exportInfo?.[key] || '').trim();
    if (value) return value;
    return fallbackIsoKey ? fullDateFromIso(data.exportInfo?.[fallbackIsoKey]) : 'N/A';
  }

  function renderArchiveFooter() {
    const repoUrl = String(data.exportInfo?.repoUrl || 'https://github.com/').trim();
    const release = String(data.exportInfo?.releaseVersion || 'v1.0.0').trim();
    return `<div class="export-created-footer">Export created using ${esc(repoUrl)} | Release ${esc(release)}</div>`;
  }

  const TIME_ZONE_OPTIONS = [
    ['Pacific/Midway', 'UTC-11: Samoa Standard Time'],
    ['Pacific/Honolulu', 'UTC-10: Hawaii Standard Time'],
    ['America/Anchorage', 'UTC-9: Alaska Standard Time'],
    ['America/Los_Angeles', 'UTC-8: Pacific Standard Time'],
    ['America/Denver', 'UTC-7: Mountain Standard Time'],
    ['America/Chicago', 'UTC-6: Central Standard Time'],
    ['America/New_York', 'UTC-5: Eastern Standard Time'],
    ['America/Halifax', 'UTC-4: Atlantic Standard Time'],
    ['America/Sao_Paulo', 'UTC-3: Brasilia Standard Time'],
    ['Atlantic/South_Georgia', 'UTC-2: South Georgia Time'],
    ['Atlantic/Azores', 'UTC-1: Azores Time'],
    ['UTC', 'UTC+0: Greenwich Mean Time'],
    ['Europe/Paris', 'UTC+1: Central European Time'],
    ['Europe/Athens', 'UTC+2: Eastern European Time'],
    ['Europe/Moscow', 'UTC+3: Moscow Standard Time'],
    ['Asia/Dubai', 'UTC+4: Gulf Standard Time'],
    ['Asia/Karachi', 'UTC+5: Pakistan Standard Time'],
    ['Asia/Dhaka', 'UTC+6: Bangladesh Standard Time'],
    ['Asia/Bangkok', 'UTC+7: Indochina Time'],
    ['Asia/Shanghai', 'UTC+8: China Standard Time'],
    ['Asia/Tokyo', 'UTC+9: Japan Standard Time'],
    ['Australia/Sydney', 'UTC+10: Australian Eastern Time'],
    ['Pacific/Noumea', 'UTC+11: New Caledonia Time'],
    ['Pacific/Auckland', 'UTC+12: New Zealand Standard Time'],
  ];

  function supportedTimeZones() {
    return TIME_ZONE_OPTIONS.filter(([tz]) => {
      try {
        new Intl.DateTimeFormat(undefined, {timeZone: tz}).format(new Date());
        return true;
      } catch (_) {
        return tz === 'UTC';
      }
    });
  }

  function currentTimeZone() {
    const tz = String(state.exportTimeZone || '').trim() || 'UTC';
    try {
      new Intl.DateTimeFormat(undefined, {timeZone: tz}).format(new Date());
      return tz;
    } catch (_) {
      state.exportTimeZone = 'UTC';
      localStorage.setItem(storageKey('exportTimeZone'), 'UTC');
      return 'UTC';
    }
  }

  function formatInTimeZone(ts, options, fallback = '') {
    const n = Number(ts || 0);
    if (!n) return fallback || '';
    const d = new Date(n * 1000);
    if (Number.isNaN(d.getTime())) return fallback || '';
    try { return new Intl.DateTimeFormat(undefined, {...options, timeZone: currentTimeZone()}).format(d); }
    catch (_) { return fallback || ''; }
  }

  function displayMessageTime(m, fallback = '') {
    return formatTimestampTime(Number(m?.ts || 0)) || fallback || (m?.time && m.time !== 'N/A' ? String(m.time) : '');
  }

  function displayMessageDate(m, fallback = '') {
    return formatTimestampDate(Number(m?.ts || 0)) || fallback || (m?.date && m.date !== 'N/A' ? String(m.date) : 'N/A');
  }

  function displayShortDate(ts, fallback = 'N/A') {
    return formatInTimeZone(ts, {month: 'short', day: 'numeric'}, fallback);
  }

  function displayMonthYear(ts, fallback = 'Unknown date') {
    return formatInTimeZone(ts, {month: 'long', year: 'numeric'}, fallback);
  }

  function renderExportOverview() {
    const exportedOn = exportInfoDateText('generatedDateText', 'generatedAt');
    const firstMessage = exportInfoDateText('firstMessageDateText');
    const lastMessage = exportInfoDateText('lastMessageDateText');
    return `<div class="welcome"><div class="export-overview">
      <img class="export-overview-icon" src="${SIGNAL_CHAT_EXPORT_ICON}" alt="" aria-hidden="true">
      <h2 class="export-overview-title">Signal Chat Export</h2>
      <p class="export-overview-line">Export created on ${esc(exportedOn)}</p>
      <div class="export-overview-spacer" aria-hidden="true"></div>
      <p class="export-overview-line">First message ... ${esc(firstMessage)}</p>
      <p class="export-overview-line">Last message ... ${esc(lastMessage)}</p>
    </div></div>`;
  }
  function highlight(s, q) {
    const safe = esc(s);
    if (!q) return safe;
    const terms = q.trim().split(/\s+/).filter(Boolean).slice(0, 8).map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    if (!terms.length) return safe;
    return safe.replace(new RegExp(`(${terms.join('|')})`, 'ig'), '<mark>$1</mark>');
  }
  function chatById(id) { return data.chats.find(c => c.id === id); }
  function messagesFor(id) { return data.messagesByChat[id] || []; }

  function srcForMode(rootSrc, singleSrc) {
    const mode = data.exportInfo?.mode === 'single' ? 'single' : 'root';
    return String((mode === 'single' ? singleSrc : rootSrc) || rootSrc || singleSrc || '').trim();
  }

  function pinnedThumbSrc(pin) {
    return srcForMode(pin?.thumbSrcRoot, pin?.thumbSrcSingle);
  }

  function renderPinnedPreviewThumb(pin, className = 'pinned-preview-thumb') {
    const kind = String(pin?.previewKind || 'text');
    const src = pinnedThumbSrc(pin);
    if ((kind === 'image' || kind === 'video') && src) {
      const inner = kind === 'video'
        ? `<video muted playsinline preload="metadata" src="${esc(src)}"></video>`
        : `<img loading="lazy" src="${esc(src)}" alt="">`;
      return `<span class="${esc(className)} ${kind === 'video' ? 'is-video' : 'is-image'}">${inner}</span>`;
    }
    if (kind === 'file' || kind === 'audio') {
      return `<span class="${esc(className)} is-file"><img src="${kind === 'audio' ? AUDIO_ICON : FILE_ICON}" alt="" aria-hidden="true"></span>`;
    }
    if (kind === 'deleted') {
      return `<span class="${esc(className)} is-file"><img src="${CIRCLED_X_ICON}" alt="" aria-hidden="true"></span>`;
    }
    return '';
  }

  function pinnedPreviewIcon(pin) {
    const kind = String(pin?.previewKind || 'text');
    if (kind === 'file') return FILE_ICON;
    if (kind === 'deleted') return CIRCLED_X_ICON;
    if (kind === 'audio') return AUDIO_ICON;
    if (kind === 'image' || kind === 'video') return '';
    return '';
  }

  function pinnedTopLabel(pin) {
    return '#';
  }

  function renderPinnedMessageBarInner(pin) {
    const thumb = renderPinnedPreviewThumb(pin);
    const preview = String(pin?.previewText || 'Pinned message').trim() || 'Pinned message';
    const inlineIcon = !thumb && pinnedPreviewIcon(pin)
      ? `<img class="pinned-inline-icon" src="${esc(pinnedPreviewIcon(pin))}" alt="" aria-hidden="true">`
      : '';
    return `
      <button type="button" class="pinned-main" data-action="pinned-go" data-target-ts="${Number(pin?.targetTs || 0)}" data-target-msg="${esc(pin?.targetMsgId || '')}" title="Go to pinned message">
        <span class="pinned-rail" aria-hidden="true"><span></span><span></span></span>
        <span class="pinned-copy">
          <span class="pinned-author">${esc(pinnedTopLabel(pin))}</span>
          <span class="pinned-snippet">${thumb || inlineIcon}<span>${esc(preview)}</span></span>
        </span>
      </button>
      <div class="pinned-actions">
        <button class="pinned-menu-trigger" type="button" aria-label="Pinned message options" aria-haspopup="true"><img src="${NEW_PIN_ICON}" alt="" aria-hidden="true"></button>
        <div class="chat-menu pinned-menu" role="menu" aria-label="Pinned message options">
          <button class="chat-menu-item pinned-menu-item" type="button" role="menuitem" data-action="pinned-go" data-target-ts="${Number(pin?.targetTs || 0)}" data-target-msg="${esc(pin?.targetMsgId || '')}"><img class="pinned-menu-icon" src="${GO_TO_MESSAGE_ICON}" alt="" aria-hidden="true"><span>Go to message</span></button>
          <button class="chat-menu-item pinned-menu-item" type="button" role="menuitem" data-action="pinned-all"><img class="pinned-menu-icon" src="${LIST_ICON}" alt="" aria-hidden="true"><span>See all messages</span></button>
        </div>
      </div>`;
  }

  function renderPinnedMessageBar(chat) {
    const pins = pinnedMessagesForChat(chat);
    if (!pins.length) return '';
    const pin = pins[0];
    return `<section class="pinned-message-bar" id="pinnedMessageBar" data-target-ts="${Number(pin.targetTs || 0)}" data-target-msg="${esc(pin.targetMsgId || '')}" aria-label="Pinned message">${renderPinnedMessageBarInner(pin)}</section>`;
  }

  function messageElementForTs(pane, ts) {
    if (!pane || !ts) return null;
    return pane.querySelector(`[data-ts="${Number(ts)}"]`);
  }

  function activePinnedMessage(chat, pane) {
    const pins = pinnedMessagesForChat(chat).slice().sort((a, b) => Number(a.targetTs || 0) - Number(b.targetTs || 0));
    if (!pins.length) return null;
    if (!pane) return pins[pins.length - 1];
    let best = null;
    let bestTop = -Infinity;
    const threshold = pane.scrollTop + 8;
    for (const pin of pins) {
      const el = messageElementForTs(pane, Number(pin.targetTs || 0));
      if (!el) continue;
      const top = el.offsetTop;
      if (top <= threshold && top > bestTop) {
        best = pin;
        bestTop = top;
      }
    }
    return best || pins[0];
  }

  function bindPinnedBarActions(chat, bar = document.getElementById('pinnedMessageBar')) {
    if (!bar) return;
    bar.querySelectorAll('[data-action="pinned-go"][data-target-ts]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const msgId = btn.getAttribute('data-target-msg') || '';
      const ts = Number(btn.getAttribute('data-target-ts') || 0);
      jumpToMessageId(chat.id, msgId, ts);
    }));
    bar.querySelectorAll('[data-action="pinned-all"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openPinnedMessagesPage(chat.id);
    }));
  }

  function updatePinnedMessageBar(chat, pane) {
    const bar = document.getElementById('pinnedMessageBar');
    if (!bar) return;
    const pin = activePinnedMessage(chat, pane);
    if (!pin) return;
    const targetTs = String(Number(pin.targetTs || 0));
    const targetMsg = String(pin.targetMsgId || '');
    if (bar.getAttribute('data-target-ts') === targetTs && bar.getAttribute('data-target-msg') === targetMsg) return;
    bar.setAttribute('data-target-ts', targetTs);
    bar.setAttribute('data-target-msg', targetMsg);
    bar.innerHTML = renderPinnedMessageBarInner(pin);
    bindPinnedBarActions(chat, bar);
  }

  function setupPinnedMessageBar(chat, pane) {
    const bar = document.getElementById('pinnedMessageBar');
    if (!bar || !pane) return;
    bindPinnedBarActions(chat, bar);
    const update = () => updatePinnedMessageBar(chat, pane);
    pane.addEventListener('scroll', update, { passive: true });
    requestAnimationFrame(update);
  }

  function pinnedMessagesForChat(chat) {
    return Array.isArray(chat?.pinnedMessages) ? chat.pinnedMessages.filter(p => p && Number(p.targetTs || 0)) : [];
  }

  function pinnedMessageTargetsForChat(chat) {
    const messages = messagesFor(chat?.id || '');
    const pins = pinnedMessagesForChat(chat);
    const seen = new Set();
    const out = [];
    for (const pin of pins) {
      const msgId = String(pin?.targetMsgId || '');
      const ts = Number(pin?.targetTs || 0);
      const target = (msgId ? messages.find(m => String(m.id || '') === msgId) : null)
        || (ts ? messages.find(m => Number(m.ts || 0) === ts) : null);
      if (!target) continue;
      const key = String(target.id || `${target.ts || ''}:${target.line || ''}`);
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(target);
    }
    return out.sort((a, b) => (Number(a.ts || 0) - Number(b.ts || 0)) || (Number(a.line || 0) - Number(b.line || 0)));
  }

  function bindPinnedPageMessageControls(layer, chat) {
    if (!layer || !chat) return;
    layer.querySelectorAll('.quote[data-target-ts]').forEach(quote => quote.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      closePinnedMessagesPage();
      jumpToMessage(chat.id, Number(quote.dataset.targetTs || 0));
    }));
    layer.querySelectorAll('.media-tile[data-gallery-msg]').forEach(tile => tile.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openMediaPreview(tile.dataset.galleryChat || chat.id, tile.dataset.galleryMsg || '', Number(tile.dataset.galleryIndex || 0));
    }));
    layer.querySelectorAll('[data-action="read-more-message"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      const wrap = btn.closest('.msg-long-text');
      if (!wrap) return;
      const preview = wrap.querySelector('.msg-long-preview');
      const full = wrap.querySelector('.msg-long-full');
      if (preview) preview.hidden = true;
      if (full) full.hidden = false;
      btn.hidden = true;
    }));
    bindMessageActionControls(layer);
  }

  function renderPinnedMessagesPage(chat) {
    const targets = pinnedMessageTargetsForChat(chat);
    const rows = targets.length
      ? `<div class="pinned-conversation">${renderMessages(targets)}</div>`
      : `<div class="archive-empty">No pinned messages found in this export.</div>`;
    return `<div class="archive-page-backdrop" data-pinned-page-close></div>
      <section class="archive-page pinned-page" role="dialog" aria-modal="true" aria-label="Pinned messages">
        <header class="archive-page-head">
          <button type="button" class="archive-page-back" data-pinned-page-close aria-label="Back">${profileSvg('back')}</button>
          <h2>Pinned messages</h2>
          <span class="archive-page-spacer"></span>
        </header>
        <div class="archive-page-scroll pinned-page-scroll">${rows}</div>
      </section>`;
  }

  function closePinnedMessagesPage() {
    const layer = document.getElementById('pinnedMessagesLayer');
    if (!layer) return;
    layer.classList.remove('open');
    window.setTimeout(() => layer.remove(), 260);
  }

  function openPinnedMessagesPage(chatId = state.selectedChatId) {
    const chat = chatById(chatId);
    const main = document.getElementById('mainPane');
    if (!chat || !main) return;
    const existing = document.getElementById('pinnedMessagesLayer');
    if (existing) existing.remove();
    main.insertAdjacentHTML('beforeend', `<div class="archive-page-layer pinned-page-layer" id="pinnedMessagesLayer">${renderPinnedMessagesPage(chat)}</div>`);
    const layer = document.getElementById('pinnedMessagesLayer');
    if (!layer) return;
    layer.querySelectorAll('[data-pinned-page-close]').forEach(el => el.addEventListener('click', closePinnedMessagesPage));
    bindPinnedPageMessageControls(layer, chat);
    layer.querySelectorAll('[data-action="pinned-list-go"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      const ts = Number(btn.getAttribute('data-target-ts') || 0);
      const msgId = btn.getAttribute('data-target-msg') || '';
      closePinnedMessagesPage();
      jumpToMessageId(chat.id, msgId, ts);
    }));
    requestAnimationFrame(() => layer.classList.add('open'));
  }

  function formatMonthYear(ts) {
    return displayMonthYear(ts, 'Unknown date');
  }

  function shortDateFromTs(ts) {
    return displayShortDate(ts, 'N/A');
  }

  function monthKeyFromTs(ts) {
    const n = Number(ts || 0);
    if (!n) return 'unknown';
    try {
      const parts = new Intl.DateTimeFormat('en-CA', {year: 'numeric', month: '2-digit', timeZone: currentTimeZone()}).formatToParts(new Date(n * 1000));
      const year = parts.find(p => p.type === 'year')?.value || '0000';
      const month = parts.find(p => p.type === 'month')?.value || '00';
      return `${year}-${month}`;
    } catch (_) {
      const d = new Date(n * 1000);
      if (Number.isNaN(d.getTime())) return 'unknown';
      return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
    }
  }

  function allMediaVisibleKey(chatId, tab = 'media') {
    return `${chatId}:${tab}`;
  }

  function activeAllMediaTab(chatId) {
    return state.allMediaActiveTabs[chatId] || 'media';
  }
  function allMediaSortKey(chatId, tab = 'media') {
    return String(chatId || '');
  }

  function activeAllMediaSort(chatId, tab = 'media') {
    return state.allMediaSorts[allMediaSortKey(chatId, tab)] || 'date';
  }

  function attachmentItemSize(item) {
    return Number(item?.attachment?.size || item?.link?.size || 0) || 0;
  }

  function sortAttachmentItems(items, chatId, tab = 'media') {
    const mode = activeAllMediaSort(chatId, tab);
    const out = Array.isArray(items) ? items.slice() : [];
    if (mode === 'size') {
      out.sort((a, b) => (attachmentItemSize(b) - attachmentItemSize(a)) || (Number(b.ts || 0) - Number(a.ts || 0)) || (Number(b.line || 0) - Number(a.line || 0)));
    } else {
      out.sort((a, b) => (Number(b.ts || 0) - Number(a.ts || 0)) || (Number(b.line || 0) - Number(a.line || 0)) || (Number(a.attachmentIndex || 0) - Number(b.attachmentIndex || 0)) || (Number(a.linkIndex || 0) - Number(b.linkIndex || 0)));
    }
    return out;
  }


  function attachmentItemsForChat(chatId, predicate) {
    const items = [];
    for (const m of messagesFor(chatId)) {
      const atts = Array.isArray(m.attachments) ? m.attachments : [];
      let typedIndex = 0;
      atts.forEach((a, attachmentIndex) => {
        if (!predicate(a)) return;
        items.push({
          chatId,
          messageId: String(m.id || ''),
          attachmentIndex,
          mediaIndex: typedIndex,
          ts: Number(m.ts || 0),
          line: Number(m.line || 0),
          monthKey: monthKeyFromTs(m.ts),
          monthLabel: formatMonthYear(m.ts),
          shortDate: shortDateFromTs(m.ts),
          authorName: messageAuthorLabel(m, chatById(chatId)),
          message: m,
          attachment: a,
        });
        typedIndex += 1;
      });
    }
    items.sort((a, b) => (b.ts - a.ts) || (b.line - a.line) || (a.attachmentIndex - b.attachmentIndex));
    return items;
  }

  function allMediaItemsForChat(chatId) {
    return attachmentItemsForChat(chatId, isPreviewableMediaAttachment);
  }

  function allAudioItemsForChat(chatId) {
    return attachmentItemsForChat(chatId, isPreviewableAudioAttachment);
  }

  function isFileAttachment(a) {
    return String(a?.kind || '').toLowerCase() === 'file';
  }

  function allFileItemsForChat(chatId) {
    return attachmentItemsForChat(chatId, isFileAttachment);
  }

  function urlHostname(value) {
    const raw = String(value || '').trim();
    if (!raw) return '';
    try {
      return new URL(raw).hostname;
    } catch (_) {
      return raw.replace(/^https?:\/\//i, '').split(/[/?#]/)[0];
    }
  }

  function linkDisplayUrl(link) {
    const explicit = String(link?.displayUrl || '').trim();
    if (explicit) return explicit;
    const raw = String(link?.url || '').trim();
    if (!raw) return '';
    try {
      const u = new URL(raw);
      return `${u.hostname}${u.pathname}${u.search}${u.hash}`.replace(/\/$/, '');
    } catch (_) {
      return raw.replace(/^https?:\/\//i, '').replace(/\/$/, '');
    }
  }

  function allLinkItemsForChat(chatId) {
    const items = [];
    for (const m of messagesFor(chatId)) {
      const links = Array.isArray(m.links) ? m.links : [];
      links.forEach((link, linkIndex) => {
        const url = String(link?.url || '').trim();
        if (!url) return;
        items.push({
          chatId,
          messageId: String(m.id || ''),
          linkIndex,
          ts: Number(m.ts || 0),
          line: Number(m.line || 0),
          monthKey: monthKeyFromTs(m.ts),
          monthLabel: formatMonthYear(m.ts),
          shortDate: shortDateFromTs(m.ts),
          authorName: messageAuthorLabel(m, chatById(chatId)),
          message: m,
          link,
        });
      });
    }
    items.sort((a, b) => (b.ts - a.ts) || (b.line - a.line) || (a.linkIndex - b.linkIndex));
    return items;
  }

  function allMediaItemsForTab(chatId, tab = 'media') {
    let items = [];
    if (tab === 'audio') items = allAudioItemsForChat(chatId);
    else if (tab === 'links') items = allLinkItemsForChat(chatId);
    else if (tab === 'files') items = allFileItemsForChat(chatId);
    else if (tab === 'media') items = allMediaItemsForChat(chatId);
    return sortAttachmentItems(items, chatId, tab);
  }

  function messageAuthorLabel(m, chat) {
    const explicit = String(m?.authorName || '').trim();
    if (explicit) return explicit;
    if ((m?.direction || '') === 'outgoing') return 'You';
    return String(chat?.title || 'Someone');
  }

  function fileSizeLabel(size) {
    const n = Number(size);
    if (!Number.isFinite(n) || n < 0) return '';
    const units = ['bytes', 'kB', 'MB', 'GB'];
    let value = n;
    let unit = units[0];
    for (let i = 1; i < units.length && value >= 1000; i++) {
      value = value / 1000;
      unit = units[i];
    }
    const digits = unit === 'bytes' ? 0 : (value >= 10 ? 1 : 1);
    return `${new Intl.NumberFormat(undefined, {maximumFractionDigits: digits}).format(value)} ${unit}`;
  }

  function audioTypeLabel(a) {
    const filename = String(a?.filename || '').trim();
    const mime = String(a?.mime || '').trim();
    if (/^signal-\d{4}-\d{2}-\d{2}-/i.test(filename) || /voice/i.test(`${filename} ${mime}`)) return 'Voice Message';
    return 'Audio';
  }

  function mediaAspectMetrics(a, maxW = 390, maxH = 540) {
    const w = Number(a?.width || 0);
    const h = Number(a?.height || 0);
    if (!Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) return null;
    const safeW = Math.max(1, Math.round(w));
    const safeH = Math.max(1, Math.round(h));
    const ratio = safeW / safeH;
    let displayW = maxW;
    let displayH = displayW / ratio;
    if (displayH > maxH) {
      displayH = maxH;
      displayW = displayH * ratio;
    }
    displayW = Math.max(96, Math.min(maxW, Math.round(displayW)));
    displayH = Math.max(96, Math.min(maxH, Math.round(displayH)));
    return {safeW, safeH, ratio, displayW, displayH};
  }

  function attachmentAspectStyle(a) {
    const metrics = mediaAspectMetrics(a);
    if (!metrics) return '';
    return ` style="--media-aspect:${metrics.safeW} / ${metrics.safeH};--media-w:${metrics.displayW}px"`;
  }

  function previewAspectStyle(a) {
    const metrics = mediaAspectMetrics(a, 390, 540);
    if (!metrics) return ' style="--media-aspect:1 / 1;--media-ratio:1"';
    return ` style="--media-aspect:${metrics.safeW} / ${metrics.safeH};--media-ratio:${metrics.ratio}"`;
  }

  function renderAllMediaItem(item, sortMode = 'date') {
    const a = item.attachment || {};
    const src = attachmentSrc(a);
    const label = a.kind === 'video' ? 'Open video' : 'Open photo';
    const showSize = sortMode === 'size';
    const sizeLabel = fileSizeLabel(a.size) || fileMeta(a, true) || 'Unknown size';
    const overlay = showSize
      ? `<span class="all-media-duration all-media-size">${esc(sizeLabel)}</span>`
      : (a.kind === 'video' ? `<span class="all-media-duration" data-video-duration>0:00</span>` : '');
    const thumb = a.kind === 'video'
      ? `<video class="all-media-video-thumb" muted playsinline preload="metadata" src="${esc(src)}"></video>${overlay}`
      : `<img loading="lazy" src="${esc(src)}" alt="${esc(a.filename || 'media')}">${overlay}`;
    return `<button type="button" class="all-media-item ${a.kind === 'video' ? 'is-video' : 'is-image'}" data-gallery-chat="${esc(item.chatId)}" data-gallery-msg="${esc(item.messageId)}" data-gallery-index="${Number(item.mediaIndex || 0)}" aria-label="${esc(label)}"${attachmentAspectStyle(a)}>${thumb}</button>`;
  }

  function renderAllAudioItem(item) {
    const a = item.attachment || {};
    const src = attachmentSrc(a);
    const filename = String(a.filename || 'Audio').trim() || 'Audio';
    const author = String(item.authorName || 'Someone').trim() || 'Someone';
    const size = fileSizeLabel(a.size);
    const kind = audioTypeLabel(a);
    const metaPrefix = [size, kind].filter(Boolean).join(' · ');
    const probe = src ? `<audio class="all-audio-probe" preload="metadata" src="${esc(src)}" data-audio-duration></audio>` : '';
    const rowTag = src ? 'a' : 'div';
    const href = src ? ` href="${esc(src)}"` : '';
    return `<${rowTag} class="all-audio-row"${href}>
      <span class="all-audio-icon-box"><img src="${AUDIO_ICON}" alt="" aria-hidden="true"></span>
      <span class="all-audio-main">
        <span class="all-audio-title">${esc(filename)} · ${esc(author)}</span>
        <span class="all-audio-meta"><span>${esc(metaPrefix)}</span><span data-audio-duration-label> · 0:00</span></span>
      </span>
      <span class="all-audio-date">${esc(item.shortDate || 'N/A')}</span>${probe}
    </${rowTag}>`;
  }


  function renderAllLinkItem(item) {
    const link = item.link || {};
    const url = String(link.url || '').trim();
    const title = String(link.title || '').trim();
    const display = linkDisplayUrl(link) || url;
    const author = String(item.authorName || 'Someone').trim() || 'Someone';
    const site = String(link.site || '').trim() || urlHostname(url) || display;
    const titleHtml = title ? `<span class="all-link-title">${esc(title)}</span>` : '';
    return `<button type="button" class="all-link-row" data-jump-chat="${esc(item.chatId)}" data-jump-msg="${esc(item.messageId)}" data-target-ts="${Number(item.ts || 0)}" aria-label="Go to message containing ${esc(title || display)}">
      <span class="all-link-icon-box"><img src="${LINK_ICON}" alt="" aria-hidden="true"></span>
      <span class="all-link-main">
        ${titleHtml}
        <span class="all-link-url ${title ? '' : 'primary'}">${esc(display)}</span>
        <span class="all-link-meta">${esc(author)} · ${esc(site)}</span>
      </span>
      <span class="all-link-date">${esc(item.shortDate || 'N/A')}</span>
    </button>`;
  }

  function renderAllFileItem(item) {
    const a = item.attachment || {};
    const filename = String(a.filename || 'Attachment').trim() || 'Attachment';
    const author = String(item.authorName || 'Someone').trim() || 'Someone';
    const size = fileSizeLabel(a.size) || fileMeta(a, true) || 'Unknown size';
    return `<button type="button" class="all-file-row" data-jump-chat="${esc(item.chatId)}" data-jump-msg="${esc(item.messageId)}" data-target-ts="${Number(item.ts || 0)}" aria-label="Go to message containing ${esc(filename)}">
      <img class="all-file-icon" src="${ATTACHMENT_FILE_ICON}" alt="" aria-hidden="true">
      <span class="all-file-main">
        <span class="all-file-title">${esc(filename)} · ${esc(author)}</span>
        <span class="all-file-meta">${esc(size)}</span>
      </span>
      <span class="all-file-date">${esc(item.shortDate || 'N/A')}</span>
    </button>`;
  }

  function renderAttachmentMonthSections(items, limit, renderItem, emptyText, listClass) {
    const shown = items.slice(0, Math.max(0, Number(limit) || 0));
    if (!items.length) return `<div class="archive-empty">${esc(emptyText)}</div>`;
    let html = '';
    let open = false;
    let currentKey = '';
    for (const item of shown) {
      if (item.monthKey !== currentKey) {
        if (open) html += `</div></section>`;
        currentKey = item.monthKey;
        open = true;
        html += `<section class="all-media-month"><h3>${esc(item.monthLabel)}</h3><div class="${esc(listClass)}">`;
      }
      html += renderItem(item);
    }
    if (open) html += `</div></section>`;
    if (shown.length < items.length) html += `<div class="archive-loading" data-all-media-more>Loading more…</div>`;
    return html;
  }

  function renderAttachmentFlatSections(items, limit, renderer, emptyText, listClass) {
    if (!items.length) return `<div class="archive-empty">${esc(emptyText)}</div>`;
    const shown = items.slice(0, limit);
    let html = `<section class="all-media-month"><div class="${esc(listClass)}">${shown.map(renderer).join('')}</div></section>`;
    if (shown.length < items.length) html += `<div class="archive-loading" data-all-media-more>Loading more…</div>`;
    return html;
  }

  function renderSortedAttachmentSections(chat, tab, rawItems, limit, renderer, emptyText, listClass) {
    const mode = activeAllMediaSort(chat.id, tab);
    const items = sortAttachmentItems(rawItems, chat.id, tab);
    const renderWithSort = item => renderer(item, mode, tab);
    if (mode === 'size') return renderAttachmentFlatSections(items, limit, renderWithSort, emptyText, listClass);
    return renderAttachmentMonthSections(items, limit, renderWithSort, emptyText, listClass);
  }

  function renderAllMediaContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'media', allMediaItemsForChat(chat.id), limit, renderAllMediaItem, 'No photos or videos were found in this chat.', 'all-media-grid');
  }

  function renderAllAudioContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'audio', allAudioItemsForChat(chat.id), limit, renderAllAudioItem, 'No audio files were found in this chat.', 'all-audio-list');
  }

  function renderAllLinksContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'links', allLinkItemsForChat(chat.id), limit, renderAllLinkItem, 'No links were found in this chat.', 'all-link-list');
  }

  function renderAllFilesContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'files', allFileItemsForChat(chat.id), limit, renderAllFileItem, 'No files were found in this chat.', 'all-file-list');
  }

  function renderAllMediaTabContent(chat, tab, limit) {
    if (tab === 'audio') return renderAllAudioContent(chat, limit);
    if (tab === 'links') return renderAllLinksContent(chat, limit);
    if (tab === 'files') return renderAllFilesContent(chat, limit);
    return renderAllMediaContent(chat, limit);
  }

  function renderAllMediaSortMenu(chatId, tab) {
    const current = activeAllMediaSort(chatId, tab);
    const row = (value, label) => `<button type="button" class="all-media-sort-choice ${current === value ? 'active' : ''}" data-media-sort-choice="${value}" role="menuitemradio" aria-checked="${current === value ? 'true' : 'false'}"><span>${current === value ? `<img class="all-media-sort-check" src="${CHECKMARK_ICON}" alt="" aria-hidden="true">` : ''}</span><span>${label}</span></button>`;
    return `<div class="all-media-sort-menu" role="menu" aria-label="Sort media"><div class="all-media-sort-title">Sort by</div>${row('date', 'Date')}${row('size', 'Size')}</div>`;
  }

  function updateAllMediaSortMenu(layer, chat) {
    const wrap = layer?.querySelector('[data-all-media-sort-wrap]');
    if (!wrap || !chat) return;
    const tab = activeAllMediaTab(chat.id);
    const menu = wrap.querySelector('.all-media-sort-menu');
    if (menu) menu.outerHTML = renderAllMediaSortMenu(chat.id, tab);
    bindAllMediaSortControls(layer, chat);
  }

  function bindAllMediaSortControls(layer, chat) {
    const wrap = layer?.querySelector('[data-all-media-sort-wrap]');
    if (!wrap || !chat) return;
    const toggle = wrap.querySelector('[data-all-media-sort-toggle]');
    if (toggle && !toggle.dataset.boundSortToggle) {
      toggle.dataset.boundSortToggle = '1';
      toggle.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        wrap.classList.toggle('open');
      });
    }
    wrap.querySelectorAll('[data-media-sort-choice]').forEach(btn => {
      if (btn.dataset.boundSortChoice) return;
      btn.dataset.boundSortChoice = '1';
      btn.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        const tab = activeAllMediaTab(chat.id);
        const value = btn.getAttribute('data-media-sort-choice') || 'date';
        state.allMediaSorts[allMediaSortKey(chat.id, tab)] = value === 'size' ? 'size' : 'date';
        const scroll = layer.querySelector('.all-media-scroll');
        if (scroll) scroll.scrollTop = 0;
        wrap.classList.remove('open');
        updateAllMediaContent(layer, chat);
        updateAllMediaSortMenu(layer, chat);
      });
    });
  }

  function renderAllMediaPage(chat) {
    const key = String(chat?.id || '');
    const activeTab = activeAllMediaTab(key);
    const visible = state.allMediaVisibleCounts[allMediaVisibleKey(key, activeTab)] || 80;
    return `<div class="archive-page-backdrop" data-all-media-close></div>
      <section class="archive-page all-media-page" role="dialog" aria-modal="true" aria-label="All media">
        <header class="archive-page-head all-media-head">
          <button type="button" class="archive-page-back" data-all-media-close aria-label="Back">${profileSvg('back')}</button>
          <nav class="all-media-tabs" aria-label="Attachment types">
            <button type="button" class="all-media-tab ${activeTab === 'media' ? 'active' : ''}" data-media-tab="media">Media</button>
            <button type="button" class="all-media-tab ${activeTab === 'audio' ? 'active' : ''}" data-media-tab="audio">Audio</button>
            <button type="button" class="all-media-tab ${activeTab === 'links' ? 'active' : ''}" data-media-tab="links">Links</button>
            <button type="button" class="all-media-tab ${activeTab === 'files' ? 'active' : ''}" data-media-tab="files">Files</button>
          </nav>
          <div class="all-media-sort-wrap" data-all-media-sort-wrap>
            <button type="button" class="all-media-sort" data-all-media-sort-toggle aria-label="Sort media"><img src="${SORT_ICON}" alt="" aria-hidden="true"></button>
            ${renderAllMediaSortMenu(key, activeTab)}
          </div>
        </header>
        <div class="archive-page-scroll all-media-scroll"><div class="all-media-content" id="allMediaContent">${renderAllMediaTabContent(chat, activeTab, visible)}</div></div>
      </section>`;
  }

  function formatDuration(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return '0:00';
    const total = Math.floor(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function setupAllMediaVideoDurations(rootEl) {
    rootEl.querySelectorAll('.all-media-item video').forEach(video => {
      const label = video.parentElement?.querySelector('[data-video-duration]');
      if (!label) return;
      const update = () => { label.textContent = formatDuration(video.duration); };
      if (Number.isFinite(video.duration) && video.duration > 0) update();
      else video.addEventListener('loadedmetadata', update, { once: true });
    });
  }

  function setupAllMediaAudioDurations(rootEl) {
    rootEl.querySelectorAll('.all-audio-probe').forEach(audio => {
      const row = audio.closest('.all-audio-row');
      const label = row?.querySelector('[data-audio-duration-label]');
      if (!label) return;
      const update = () => { label.textContent = ` · ${formatDuration(audio.duration)}`; };
      if (Number.isFinite(audio.duration) && audio.duration > 0) update();
      else audio.addEventListener('loadedmetadata', update, { once: true });
    });
  }


  function bindAllMediaJumpRows(rootEl, chat) {
    rootEl.querySelectorAll('[data-jump-msg]').forEach(row => row.addEventListener('click', event => {
      event.preventDefault();
      const chatId = row.getAttribute('data-jump-chat') || chat?.id || state.selectedChatId;
      const msgId = row.getAttribute('data-jump-msg') || '';
      const ts = Number(row.getAttribute('data-target-ts') || 0);
      closeAllMediaPage();
      jumpToMessageId(chatId, msgId, ts);
    }));
  }

  function updateAllMediaContent(layer, chat) {
    const scroller = layer.querySelector('.all-media-scroll');
    const content = layer.querySelector('#allMediaContent');
    if (!scroller || !content) return;
    const oldTop = scroller.scrollTop;
    const tab = activeAllMediaTab(chat.id);
    const visible = state.allMediaVisibleCounts[allMediaVisibleKey(chat.id, tab)] || 80;
    content.innerHTML = renderAllMediaTabContent(chat, tab, visible);
    if (tab === 'media') {
      setupAllMediaVideoDurations(content);
      content.querySelectorAll('.all-media-item[data-gallery-msg]').forEach(tile => tile.addEventListener('click', event => {
        event.preventDefault();
        openMediaPreview(tile.dataset.galleryChat || chat.id, tile.dataset.galleryMsg || '', Number(tile.dataset.galleryIndex || 0));
      }));
    } else if (tab === 'audio') {
      setupAllMediaAudioDurations(content);
    } else if (tab === 'links' || tab === 'files') {
      bindAllMediaJumpRows(content, chat);
    }
    scroller.scrollTop = oldTop;
  }

  function closeAllMediaPage() {
    const layer = document.getElementById('allMediaLayer');
    if (!layer) return;
    layer.classList.remove('open');
    window.setTimeout(() => layer.remove(), 260);
  }

  function openAllMediaPage(chatId = state.selectedChatId) {
    const chat = chatById(chatId);
    const main = document.getElementById('mainPane');
    if (!chat || !main) return;
    const existing = document.getElementById('allMediaLayer');
    if (existing) existing.remove();
    const activeTab = activeAllMediaTab(chat.id);
    const visibleKey = allMediaVisibleKey(chat.id, activeTab);
    if (!state.allMediaVisibleCounts[visibleKey]) state.allMediaVisibleCounts[visibleKey] = 80;
    main.insertAdjacentHTML('beforeend', `<div class="archive-page-layer all-media-layer" id="allMediaLayer">${renderAllMediaPage(chat)}</div>`);
    const layer = document.getElementById('allMediaLayer');
    if (!layer) return;
    const scroller = layer.querySelector('.all-media-scroll');
    layer.querySelectorAll('[data-all-media-close]').forEach(el => el.addEventListener('click', closeAllMediaPage));
    updateAllMediaContent(layer, chat);
    bindAllMediaSortControls(layer, chat);
    layer.addEventListener('click', event => {
      const wrap = layer.querySelector('[data-all-media-sort-wrap]');
      if (wrap && !event.target.closest('[data-all-media-sort-wrap]')) wrap.classList.remove('open');
    });
    if (scroller) {
      scroller.addEventListener('scroll', () => {
        const tab = activeAllMediaTab(chat.id);
        const key = allMediaVisibleKey(chat.id, tab);
        const total = allMediaItemsForTab(chat.id, tab).length;
        const visible = state.allMediaVisibleCounts[key] || 80;
        if (visible >= total) return;
        if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 260) {
          state.allMediaVisibleCounts[key] = Math.min(total, visible + 60);
          updateAllMediaContent(layer, chat);
        }
      });
    }
    layer.querySelectorAll('.all-media-tab').forEach(tab => tab.addEventListener('click', event => {
      event.preventDefault();
      const nextTab = tab.getAttribute('data-media-tab') || 'media';
      state.allMediaActiveTabs[chat.id] = nextTab;
      const key = allMediaVisibleKey(chat.id, nextTab);
      if (!state.allMediaVisibleCounts[key]) state.allMediaVisibleCounts[key] = 80;
      layer.querySelectorAll('.all-media-tab').forEach(t => t.classList.toggle('active', t === tab));
      updateAllMediaSortMenu(layer, chat);
      const scroll = layer.querySelector('.all-media-scroll');
      if (scroll) scroll.scrollTop = 0;
      updateAllMediaContent(layer, chat);
    }));
    requestAnimationFrame(() => layer.classList.add('open'));
  }

  let profilePanelKeydownHandler = null;
  let messageInfoKeydownHandler = null;
  let messageGlobalClickBound = false;

  function profileSvg(kind) {
    const icons = {
      back: '<path d="M15 6 9 12l6 6"/>',
      video: '<path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h7A2.5 2.5 0 0 1 16 7.5v9A2.5 2.5 0 0 1 13.5 19h-7A2.5 2.5 0 0 1 4 16.5v-9Z"/><path d="m16 10 4-2.5v9L16 14"/>',
      audio: '<path d="M22 16.9v2.4a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1A19.4 19.4 0 0 1 5.1 12 19.8 19.8 0 0 1 2 3.4 2 2 0 0 1 4 1.2h2.5a2 2 0 0 1 2 1.7c.1.9.3 1.7.6 2.5a2 2 0 0 1-.45 2.1L7.6 8.6a16 16 0 0 0 6 6l1.1-1.1a2 2 0 0 1 2.1-.45c.8.27 1.6.48 2.5.6a2 2 0 0 1 1.7 2Z"/>',
      mute: '<path d="M18 8a6 6 0 0 1-12 0V5a6 6 0 0 1 12 0v3Z"/><path d="M4 10a8 8 0 0 0 16 0"/><path d="M12 18v4"/><path d="M8 22h8"/>',
      search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
      timer: '<path d="M12 8v5l3 2"/><circle cx="12" cy="13" r="8"/><path d="M9 2h6"/>',
      edit: '<path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/>',
      palette: '<path d="M12 3a9 9 0 0 0 0 18h1.2a2 2 0 0 0 1.2-3.6 1.4 1.4 0 0 1 .9-2.5H17a4 4 0 0 0 4-4C21 6.6 17 3 12 3Z"/><circle cx="7.5" cy="10" r=".8"/><circle cx="10" cy="7" r=".8"/><circle cx="14" cy="7" r=".8"/>',
      shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-5"/>',
      group: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
      plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
      block: '<circle cx="12" cy="12" r="9"/><path d="m5.7 18.3 12.6-12.6"/>',
      report: '<path d="M12 22a9 9 0 0 0 9-9V5l-9-3-9 3v8a9 9 0 0 0 9 9Z"/><path d="M12 8v5"/><path d="M12 17h.01"/>',
      info: '<circle cx="12" cy="12" r="9"/><path d="M12 10v6"/><path d="M12 7h.01"/>'
    };
    return `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[kind] || icons.info}</svg>`;
  }

  function profileValue(value, fallback = 'Not found in export') {
    const clean = String(value ?? '').trim();
    return clean || fallback;
  }

  function profilePrimarySubtitle(chat) {
    const meta = chat?.profileMeta || {};
    if (chat?.isNoteToSelf) return 'Your Signal account';
    if (chat?.isGroup || meta.isGroup) {
      const count = Number(meta.memberCount || 0);
      return count > 0 ? `${fmtCount(count)} member${count === 1 ? '' : 's'}` : 'Signal group chat';
    }
    return profileValue(meta.phoneNumber || meta.username || meta.profileName || meta.accountType, 'Signal contact');
  }

  function renderProfileAction(kind, label) {
    return `<button type="button" class="profile-action" aria-disabled="true" tabindex="-1">${profileSvg(kind)}<span>${esc(label)}</span></button>`;
  }

  function renderProfileRow(kind, title, subtitle = '', trailing = '', extraClass = '') {
    const sub = subtitle ? `<div class="profile-row-subtitle">${esc(subtitle)}</div>` : '';
    const trail = trailing ? `<div class="profile-row-trailing">${trailing}</div>` : '';
    return `<div class="profile-row disabled ${esc(extraClass)}" aria-disabled="true">
      <div class="profile-row-icon">${profileSvg(kind)}</div>
      <div class="profile-row-main"><div class="profile-row-title">${esc(title)}</div>${sub}</div>
      ${trail}
    </div>`;
  }

  function profileColorStyle(chat) {
    const bg = /^#[0-9a-f]{6}$/i.test(chat?.avatarBg || '') ? chat.avatarBg : '#6d6a86';
    return `--profile-chat-color:${bg}`;
  }

  function renderProfileMetaRows(chat) {
    const meta = chat?.profileMeta || {};
    const rows = [
      ['Account type', meta.accountType || (chat?.isNoteToSelf ? 'Note to Self' : 'Signal contact')],
      ['Local nickname', meta.nickname],
      ['Signal profile name', meta.profileName],
      ['Username', meta.username],
      ['Chat start username', meta.chatStartUsername],
      ['Phone number', meta.phoneNumber],
      ['Recipient ID', meta.recipientId || chat?.recipientId],
      ['Group members', meta.memberCount ? fmtCount(meta.memberCount) : ''],
      ['Group admins', meta.adminCount ? fmtCount(meta.adminCount) : ''],
      ['Avatar color', chat?.avatarColor],
      ['Messages', fmtCount(chat?.messageCount || 0)],
      ['Calls', fmtCount(chat?.callCount || 0)],
      ['Attachments', fmtCount(chat?.attachmentCount || 0)],
      ['First message', chat?.firstMessageDate],
      ['Last message', chat?.lastFullDate],
      ['Message request', chat?.messageRequestAccepted ? 'Accepted' : 'No accepted-request event found'],
    ].filter(([, value]) => String(value ?? '').trim());
    return `<div class="profile-meta-table">${rows.map(([key, value]) => `<div class="profile-meta-row"><div class="profile-meta-key">${esc(key)}</div><div class="profile-meta-value">${esc(value)}</div></div>`).join('')}</div>`;
  }

  function profilePanelDisplayName(chat) {
    const meta = chat?.profileMeta || {};
    return String(meta.nickname || chat?.title || meta.profileName || meta.displayName || 'Unknown').trim();
  }

  function commonGroupsForChat(chat) {
    return Array.isArray(chat?.profileMeta?.commonGroups) ? chat.profileMeta.commonGroups : [];
  }

  function groupsInCommonHeading(chat) {
    const groups = commonGroupsForChat(chat);
    if (!groups.length) return 'No groups in common';
    return `${fmtCount(groups.length)} group${groups.length === 1 ? '' : 's'} in common`;
  }

  function profileAboutGroupText(chat) {
    const groups = commonGroupsForChat(chat);
    if (!groups.length) return 'No groups in common';
    if (groups.length === 1) {
      const first = groups[0] || {};
      const role = String(first.role || 'Member').toLowerCase() === 'admin' ? 'Admin' : 'Member';
      return `${role} of ${first.title || 'group'}`;
    }
    return groupsInCommonHeading(chat);
  }

  function renderSensitiveMetadataRows(chat) {
    const rows = Array.isArray(chat?.profileMeta?.sensitiveMetadata) ? chat.profileMeta.sensitiveMetadata : [];
    const cleaned = rows.filter(row => String(row?.key || '').trim() && String(row?.value || '').trim());
    if (!cleaned.length) return '';
    return `<section class="profile-section">
      <div class="profile-section-heading">Sensitive metadata</div>
      <div class="profile-meta-table profile-sensitive-table">${cleaned.map(row => `<div class="profile-meta-row"><div class="profile-meta-key">${esc(row.key)}</div><div class="profile-meta-value">${esc(row.value)}</div></div>`).join('')}</div>
    </section>`;
  }

  function profileAboutIcon(file) {
    return `<img class="profile-about-row-icon" src="${esc(iconAsset(file))}" alt="" aria-hidden="true">`;
  }

  function renderProfileAboutRow(iconFile, text, options = {}) {
    const muted = Boolean(options.muted);
    const tooltip = String(options.tooltip || '').trim();
    const tooltipAttr = tooltip ? ` data-tooltip="${esc(tooltip)}"` : '';
    const rowClass = `profile-about-row ${String(options.className || '').trim()}`.trim();
    const rowAttrs = String(options.rowAttrs || '').trim();
    const textHtml = `<div class="profile-about-row-text ${muted ? 'profile-about-muted' : ''}"${tooltipAttr}>${esc(text)}</div>`;
    const inner = `<div>${profileAboutIcon(iconFile)}</div>${textHtml}`;
    if (options.button) {
      return `<button type="button" class="${esc(rowClass)} profile-about-row-button" ${rowAttrs}>${inner}</button>`;
    }
    return `<div class="${esc(rowClass)}" ${rowAttrs}>${inner}</div>`;
  }

  function signalConnectionText(chat) {
    const meta = chat?.profileMeta || {};
    if (chat?.isNoteToSelf) return 'Signal Connection';
    if (chat?.isGroup || meta.isGroup) return 'Signal group';
    return meta.signalConnection ? 'Signal Connection' : 'Not a Signal Connection';
  }

  function renderProfileAboutCard(chat) {
    const meta = chat?.profileMeta || {};
    const signalDisplay = String(meta.profileName || meta.displayName || chat?.title || '').trim();
    const nickname = String(meta.nickname || '').trim();
    const username = String(meta.chatStartUsername || '').trim();
    const note = String(meta.contactNote || chat?.contactNote || '').trim();
    const rows = [];
    if (nickname) {
      rows.push(renderProfileAboutRow('pencil.png', nickname, {
        tooltip: `"${nickname}" is the nickname the account owner gave this person in Signal.`
      }));
    }
    if (username) {
      rows.push(renderProfileAboutRow('username.png', username, {
        tooltip: `"${username}" is the username this person set for themselves in Signal that the account owner used to start this chat with.`
      }));
    }
    rows.push(renderProfileAboutRow('person.png', signalDisplay || 'Signal display not found', {
      tooltip: `"${signalDisplay || 'Signal display not found'}" is the profile name this person set for themselves in Signal.`
    }));
    rows.push(renderProfileAboutRow('signal-connection.png', signalConnectionText(chat), {
      tooltip: "Signal Connections are people you've chosen to trust, either by starting a chat, accepting a message request, or having them in your system contacts."
    }));
    rows.push(renderProfileAboutRow('people.png', profileAboutGroupText(chat)));
    if (note) rows.push(renderProfileAboutRow('notepad.png', note, { button: true, className: 'profile-about-row-note', rowAttrs: 'data-about-note-open' }));
    return `<div class="profile-about-layer" id="profileAboutLayer" data-about-close>
      <div class="profile-about-card" role="dialog" aria-modal="true" aria-label="About ${esc(profilePanelDisplayName(chat))}" data-about-card>
        <button type="button" class="profile-about-close" data-about-close aria-label="Close">×</button>
        <div class="profile-about-avatar">${renderAvatar(chat)}</div>
        <h3 class="profile-about-heading">About</h3>
        <div class="profile-about-rows">${rows.join('')}</div>
      </div>
    </div>`;
  }

  function closeProfileAboutCard() {
    const about = document.getElementById('profileAboutLayer');
    if (about) about.remove();
  }

  function profileNoteText(chat) {
    return String(chat?.profileMeta?.contactNote || chat?.contactNote || '').trim();
  }

  function renderProfileNoteCardContent(chat, note) {
    return `<div class="profile-note-card" role="dialog" aria-modal="true" aria-label="Note" data-note-card>
      <button type="button" class="profile-note-close" data-note-back aria-label="Back to About">×</button>
      <h3 class="profile-note-title">Note</h3>
      <div class="profile-note-body">${esc(note)}</div>
      <div class="profile-note-actions"><button type="button" class="profile-note-done" data-note-back>Done</button></div>
    </div>`;
  }

  function bindProfileAboutCardEvents(about, chat) {
    if (!about) return;
    about.onclick = event => {
      if (event.target.closest('[data-about-card]') && !event.target.closest('[data-about-close]')) return;
      event.preventDefault();
      closeProfileAboutCard();
    };
    about.querySelectorAll('[data-about-note-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openProfileNoteCard(chat);
    }));
  }

  function bindProfileNoteCardEvents(about, chat) {
    if (!about) return;
    about.onclick = event => {
      if (event.target.closest('[data-note-card]') && !event.target.closest('[data-note-back]')) return;
      event.preventDefault();
      if (!chat?.isNoteToSelf) openProfileAboutCard(chat);
    };
  }

  function openProfileNoteCard(chat) {
    const about = document.getElementById('profileAboutLayer');
    const note = profileNoteText(chat);
    if (!about || !note) return;
    about.innerHTML = renderProfileNoteCardContent(chat, note);
    bindProfileNoteCardEvents(about, chat);
  }

  function openProfileAboutCard(chat) {
    const panel = document.querySelector('#profilePanelLayer .profile-panel');
    if (!panel || !chat) return;
    closeProfileAboutCard();
    panel.insertAdjacentHTML('beforeend', renderProfileAboutCard(chat));
    const about = document.getElementById('profileAboutLayer');
    bindProfileAboutCardEvents(about, chat);
  }

  function closeDescriptionModal() {
    const layer = document.getElementById('descriptionModalLayer');
    if (layer) layer.remove();
  }

  function openDescriptionModal(title, text) {
    const body = String(text || '').trim();
    if (!body) return;
    closeDescriptionModal();
    const host = document.querySelector('#profilePanelLayer .profile-panel') || document.getElementById('mainPane') || document.body;
    host.insertAdjacentHTML('beforeend', `<div class="profile-about-layer" id="descriptionModalLayer" data-description-close>
      <div class="profile-note-card" role="dialog" aria-modal="true" aria-label="${esc(title || 'Description')}" data-description-card>
        <button type="button" class="profile-note-close" data-description-close aria-label="Close">×</button>
        <h3 class="profile-note-title">${esc(title || 'Description')}</h3>
        <div class="profile-note-body">${esc(body)}</div>
      </div>
    </div>`);
    const layer = document.getElementById('descriptionModalLayer');
    if (!layer) return;
    layer.addEventListener('click', event => {
      if (event.target.closest('[data-description-card]') && !event.target.closest('[data-description-close]')) return;
      event.preventDefault();
      closeDescriptionModal();
    });
  }

  function groupDescriptionForChat(chat) {
    return String(chat?.profileMeta?.groupDescription || '').trim();
  }

  function renderGroupDescriptionSummary(chat) {
    const desc = groupDescriptionForChat(chat);
    if (!desc) return '';
    const needsReadMore = desc.length > 120 || desc.split(/\n/).length > 2;
    return `<div class="profile-group-description-wrap"><p class="profile-group-description ${needsReadMore ? 'clamped' : ''}">${esc(desc)}</p>${needsReadMore ? `<button type="button" class="profile-group-description-read-more" data-group-description-open data-description="${esc(desc)}">Read more</button>` : ''}</div>`;
  }

  function groupMembersForChat(chat) {
    return Array.isArray(chat?.profileMeta?.groupMembers) ? chat.profileMeta.groupMembers : [];
  }

  function renderProfileImageRow(iconSrc, title, subtitle = '', trailing = '', extraClass = '') {
    const sub = subtitle ? `<div class="profile-row-subtitle">${esc(subtitle)}</div>` : '';
    const trail = trailing ? `<div class="profile-row-trailing">${trailing}</div>` : '';
    return `<div class="profile-row disabled ${esc(extraClass)}" aria-disabled="true">
      <div class="profile-row-icon"><img class="profile-image-row-icon" src="${esc(iconSrc)}" alt="" aria-hidden="true"></div>
      <div class="profile-row-main"><div class="profile-row-title">${esc(title)}</div>${sub}</div>
      ${trail}
    </div>`;
  }

  function renderProfileImageButtonRow(iconSrc, title, subtitle = '', trailing = '', extraClass = '', attrs = '') {
    const sub = subtitle ? `<div class="profile-row-subtitle">${esc(subtitle)}</div>` : '';
    const trail = trailing ? `<div class="profile-row-trailing">${trailing}</div>` : '';
    return `<button type="button" class="profile-row profile-row-button ${esc(extraClass)}" ${attrs}>
      <div class="profile-row-icon"><img class="profile-image-row-icon" src="${esc(iconSrc)}" alt="" aria-hidden="true"></div>
      <div class="profile-row-main"><div class="profile-row-title">${esc(title)}</div>${sub}</div>
      ${trail}
    </button>`;
  }

  function renderGroupMemberRow(member) {
    const role = String(member?.role || '').toLowerCase() === 'admin' ? 'Admin' : '';
    const label = String(member?.label || '').trim();
    return `<div class="profile-member-row">
      ${renderAvatar(member || {})}
      <div class="profile-member-main"><div class="profile-member-name">${esc(member?.title || 'Unknown member')}</div>${label ? `<div class="profile-member-label">${esc(label)}</div>` : ''}</div>
      ${role ? `<div class="profile-member-role">${esc(role)}</div>` : '<span></span>'}
    </div>`;
  }

  function renderCommonGroupsProfileSection(chat) {
    if (chat?.isGroup || chat?.profileMeta?.isGroup) {
      const members = groupMembersForChat(chat);
      const count = members.length || Number(chat?.profileMeta?.memberCount || 0);
      const rows = members.length ? members.map(renderGroupMemberRow).join('') : renderProfileRow('group', 'Members', profilePrimarySubtitle(chat));
      return `<section class="profile-section">
        <div class="profile-section-heading">${count ? `${fmtCount(count)} member${count === 1 ? '' : 's'}` : 'Members'}</div>
        <div class="profile-member-list">${rows}</div>
      </section>
      <section class="profile-section">
        ${renderProfileImageButtonRow(KEY_ICON, 'Permissions', '', '', '', 'data-group-permissions-open')}
      </section>`;
    }
    const groups = commonGroupsForChat(chat);
    const rows = groups.map(group => {
      const groupChat = chatById(group.chatId) || {
        id: group.chatId,
        title: group.title || 'Group',
        avatar: '👥',
        avatarBg: '#d2d2dc',
        avatarFg: '#4f4f6d'
      };
      return `<button type="button" class="profile-common-group-row" data-common-group-chat="${esc(group.chatId || '')}" title="Open ${esc(groupChat.title || group.title || 'group')}">
        ${renderAvatar(groupChat)}
        <span class="profile-common-group-title">${esc(groupChat.title || group.title || 'Group')}</span>
      </button>`;
    }).join('');
    return `<section class="profile-section">
      <div class="profile-section-heading">${esc(groupsInCommonHeading(chat))}</div>
      ${groups.length ? `<div class="profile-common-groups">${rows}</div>` : ''}
    </section>`;
  }

  function renderUserProfilePanel(chat) {
    const disappearingLabel = profileValue(chat?.expirationTimerText, 'Off');
    const chatColorLabel = profileValue(chat?.chatColorPreset || settingsMeta().bubbleColorPreset || 'Default', 'Default');
    const nicknameText = chat?.isGroup ? 'Group names cannot be edited in this static export' : (chat?.profileMeta?.nickname ? `Local nickname: ${chat.profileMeta.nickname}` : 'No local nickname was found in the export');
    const note = String(chat?.profileMeta?.contactNote || chat?.contactNote || '').trim();
    const displayName = profilePanelDisplayName(chat);
    return `<div class="profile-panel-backdrop" data-profile-close></div>
      <aside class="profile-panel" role="dialog" aria-modal="true" aria-label="${esc(chat?.title || 'Profile')}">
        <button type="button" class="profile-back" data-profile-close aria-label="Back">${profileSvg('back')}</button>
        <div class="profile-panel-scroll">
          <section class="profile-hero">
            ${renderAvatar(chat)}
            ${chat?.isNoteToSelf
              ? `<div class="profile-name-static"><span class="profile-name">${esc(displayName)}</span>${renderNoteToSelfBadge(chat, 'profile-note-self-badge')}</div>`
              : chat?.isGroup
                ? `<div class="profile-name-static"><span class="profile-name">${esc(displayName)}</span></div>${renderGroupDescriptionSummary(chat)}`
                : `<button type="button" class="profile-name-button" data-profile-about-open title="View profile details"><span class="profile-name">${esc(displayName)}</span><span class="profile-name-arrow" aria-hidden="true">›</span></button>`}
          </section>
          <section class="profile-section">
            ${renderProfileRow('timer', 'Disappearing messages', "When enabled, messages sent and received in this chat disappear after they've been seen.", `<span class="profile-pill">${esc(disappearingLabel)}</span>`)}
            ${chat?.isGroup ? '' : renderProfileRow('edit', 'Nickname', nicknameText)}
            ${renderProfileRow('palette', 'Chat color', '', `<span class="profile-color-trailing"><span class="profile-color-label">${esc(chatColorLabel)}</span><span class="profile-color-dot" style="${profileColorStyle(chat)}"></span></span>`)}
          </section>
          ${renderCommonGroupsProfileSection(chat)}
          <section class="profile-section">
            <div class="profile-section-heading">Export metadata</div>
            ${renderProfileMetaRows(chat)}
          </section>
          ${renderSensitiveMetadataRows(chat)}
        </div>
      </aside>`;
  }

  function renderGroupPermissionsPanel(chat) {
    const who = chat?.profileMeta?.groupWhoCanSendMessages || (chat?.profileMeta?.groupAnnouncementsOnly ? 'Only Admins' : 'Everyone');
    return `<div class="profile-panel-backdrop" data-profile-close></div>
      <aside class="profile-panel profile-group-permissions-page" role="dialog" aria-modal="true" aria-label="Permissions">
        <button type="button" class="profile-back" data-profile-permissions-back aria-label="Back">${profileSvg('back')}</button>
        <div class="profile-panel-scroll">
          <section class="profile-hero profile-permissions-hero">
            <div class="profile-name-static"><span class="profile-name">Permissions</span></div>
          </section>
          <section class="profile-section profile-permissions-section">
            <h3 class="profile-permissions-heading">Who can send messages</h3>
            <div class="profile-permission-row"><span>Who can send messages</span><span class="profile-permission-value">${esc(who)}</span></div>
          </section>
        </div>
      </aside>`;
  }

  function openGroupPermissionsPanel(chat) {
    const layer = document.getElementById('profilePanelLayer');
    if (!layer || !chat) return;
    closeDescriptionModal();
    closeProfileAboutCard();
    layer.innerHTML = renderGroupPermissionsPanel(chat);
    layer.querySelectorAll('[data-profile-close]').forEach(el => el.addEventListener('click', closeProfilePanel));
    layer.querySelectorAll('[data-profile-permissions-back]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      openProfilePanel(chat.id || state.selectedChatId);
    }));
  }

  function closeProfilePanel() {
    saveCurrentChatScroll();
    closeProfileAboutCard();
    closeDescriptionModal();
    const layer = document.getElementById('profilePanelLayer');
    if (!layer) return;
    layer.classList.remove('open');
    if (profilePanelKeydownHandler) {
      document.removeEventListener('keydown', profilePanelKeydownHandler);
      profilePanelKeydownHandler = null;
    }
    window.setTimeout(() => layer.remove(), 360);
  }

  function openProfilePanel(chatId = state.selectedChatId) {
    saveCurrentChatScroll();
    const chat = chatById(chatId);
    const main = document.getElementById('mainPane');
    if (!chat || !main) return;
    const existing = document.getElementById('profilePanelLayer');
    if (existing) existing.remove();
    main.insertAdjacentHTML('beforeend', `<div class="profile-panel-layer" id="profilePanelLayer">${renderUserProfilePanel(chat)}</div>`);
    const layer = document.getElementById('profilePanelLayer');
    if (!layer) return;
    layer.querySelectorAll('[data-profile-close]').forEach(el => el.addEventListener('click', closeProfilePanel));
    layer.querySelectorAll('[data-profile-about-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      if (!chat?.isNoteToSelf) openProfileAboutCard(chat);
    }));
    layer.querySelectorAll('[data-group-description-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openDescriptionModal('Group description', el.getAttribute('data-description') || groupDescriptionForChat(chat));
    }));
    layer.querySelectorAll('[data-group-permissions-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openGroupPermissionsPanel(chat);
    }));
    layer.querySelectorAll('[data-common-group-chat]').forEach(el => el.addEventListener('click', event => {
      const targetChat = el.getAttribute('data-common-group-chat');
      if (!targetChat) return;
      event.preventDefault();
      closeProfilePanel();
      selectChat(targetChat);
    }));
    profilePanelKeydownHandler = event => {
      if (event.key !== 'Escape') return;
      if (document.getElementById('profileAboutLayer')) {
        closeProfileAboutCard();
        return;
      }
      if (document.getElementById('descriptionModalLayer')) {
        closeDescriptionModal();
        return;
      }
      closeProfilePanel();
    };
    document.addEventListener('keydown', profilePanelKeydownHandler);
    requestAnimationFrame(() => layer.classList.add('open'));
  }
  function renderChatExpiration(chat) {
    if (chat?.isNoteToSelf) {
      return `<p class="chat-expiration"><span>Official chat</span></p>`;
    }
    const ms = Number(chat?.expirationTimerMs || 0);
    const label = String(chat?.expirationTimerText || '').trim();
    if (!ms || !label || label === 'off') return '';
    return `<p class="chat-expiration"><img src="${AUTODELETE_TIMER_ICONS.on}" alt="" aria-hidden="true"><span>${esc(label)}</span></p>`;
  }
  function renderChatActions(chat) {
    const openSingleItem = data.exportInfo?.mode === 'root' && chat?.singlePath
      ? `<a class="chat-menu-item" href="${esc(chat.singlePath)}" role="menuitem"><img class="chat-menu-icon" src="${CHAT_ACTION_ICONS.openSingle}" alt="" aria-hidden="true"><span>Open single-chat export</span></a>`
      : '';
    return `<div class="chat-actions">
      <button class="chat-menu-trigger" type="button" aria-label="Chat options" aria-haspopup="true">
        <span class="chat-menu-dots" aria-hidden="true"><span></span><span></span><span></span></span>
      </button>
      <div class="chat-menu" role="menu" aria-label="Chat options">
        <button class="chat-menu-item" type="button" role="menuitem" data-action="chat-settings"><img class="chat-menu-icon" src="${CHAT_ACTION_ICONS.settings}" alt="" aria-hidden="true"><span>Chat settings</span></button>
        <button class="chat-menu-item" type="button" role="menuitem" data-action="all-media"><img class="chat-menu-icon" src="${CHAT_ACTION_ICONS.allMedia}" alt="" aria-hidden="true"><span>All media</span></button>
        ${openSingleItem}
      </div>
    </div>`;
  }
  function allFolders() {
    return [{id: 'all', name: 'All chats'}, ...data.chatFolders.filter(f => f && f.id && f.name)];
  }
  function currentFolderId() {
    const ids = new Set(allFolders().map(f => f.id));
    if (!ids.has(state.selectedFolderId)) state.selectedFolderId = 'all';
    return state.selectedFolderId || 'all';
  }
  function chatInCurrentFolder(chat) {
    const folderId = currentFolderId();
    if (folderId === 'all') return true;
    return Array.isArray(chat.folderIds) && chat.folderIds.includes(folderId);
  }
  function renderFolderTabs() {
    if (state.view !== 'chats' || !data.chatFolders.length) return '';
    const activeId = currentFolderId();
    return `<div class="folder-tabs" id="folderTabs">${allFolders().map(folder => `
      <button class="folder-tab ${folder.id === activeId ? 'active' : ''}" data-folder="${esc(folder.id)}" title="${esc(folder.name)}">${esc(folder.name)}</button>
    `).join('')}</div>`;
  }
  function searchDirectionTitle(chat, message) {
    if (chat?.isNoteToSelf) return 'Note to Self';
    const peer = String(chat?.title || 'Unknown').trim() || 'Unknown';
    const direction = String(message?.direction || '').toLowerCase();
    return direction === 'outgoing' ? `You to ${peer}` : `${peer} to You`;
  }

  function searchMessageExcerpt(message) {
    const body = String(displayMessageText(message) || message?.text || '').replace(/\s+/g, ' ').trim();
    return body || ((message?.attachments || []).length ? '[attachment]' : '');
  }

  function searchHitsForChat(chat, q) {
    if (!q) {
      return {match: true, snippet: chat.lastPreview || '', titleOverride: '', msgId: '', targetTs: 0};
    }

    const terms = norm(q).split(/\s+/).filter(Boolean);
    for (const m of messagesFor(chat.id)) {
      if (String(m?.kind || 'message') !== 'message') continue;
      const hay = norm(`${displayMessageText(m) || ''} ${(m.attachments || []).map(a => a.filename).join(' ')}`);
      if (!terms.length || !terms.every(t => hay.includes(t))) continue;
      return {
        match: true,
        snippet: searchMessageExcerpt(m),
        titleOverride: searchDirectionTitle(chat, m),
        msgId: String(m?.id || ''),
        targetTs: Number(m?.ts || 0),
      };
    }

    if (norm(chat.title || '').includes(norm(q))) {
      return {match: true, snippet: chat.lastPreview || '', titleOverride: '', msgId: '', targetTs: 0};
    }

    return {match: false, snippet: '', titleOverride: '', msgId: '', targetTs: 0};
  }

  function noResultsText(query) {
    const raw = String(query || '').replace(/\s+/g, ' ').trim();
    if (!raw) return 'No results.';
    const clipped = raw.length > 92 ? `${raw.slice(0, 89)}…` : raw;
    return `No results for “${clipped}”`;
  }

  const SETTINGS_ITEMS = [
    ['general', 'General', iconAsset('gear-hollow.png')],
    ['appearance', 'Appearance', APPEARANCE_ICON],
    ['chats', 'Chats', iconAsset('chat-bubble-hollow.png')],
    ['notifications', 'Notifications', NOTIFICATION_ICON],
    ['privacy', 'Privacy', LOCK_ICON],
    ['data', 'Data usage', PIE_CHART_ICON],
    ['export', 'Export', GITHUB_ICON],
  ];

  function ownerProfile() {
    const owner = data.ownerProfile || {};
    const nts = data.chats.find(c => c && c.isNoteToSelf);
    return {
      title: String(owner.title || nts?.title || 'You'),
      subtitle: String(owner.subtitle || owner.username || owner.phoneNumber || 'Signal account'),
      avatar: String(owner.avatar || nts?.avatar || 'Y'),
      avatarBg: owner.avatarBg || nts?.avatarBg || '#d7d7d9',
      avatarFg: owner.avatarFg || nts?.avatarFg || '#5c5c5c',
      avatarImage: owner.avatarImage || '',
      username: String(owner.username || ''),
      phoneNumber: String(owner.phoneNumber || ''),
      about: String(owner.about || ''),
    };
  }

  function settingsMeta() {
    return data.settingsMeta || {};
  }

  function settingValue(value, fallback = 'N/A') {
    const s = String(value ?? '').trim();
    return s || fallback;
  }

  function boolLabel(value) {
    if (value === true) return 'On';
    if (value === false) return 'Off';
    return 'Not exported';
  }

  function renderSettingsSidebar() {
    const owner = ownerProfile();
    return `<div class="settings-side">
      <h1 class="settings-side-title">Settings</h1>
      <button type="button" class="settings-account-card ${state.settingsSection === 'profile' ? 'active' : ''}" data-settings-section="profile">
        ${renderAvatar(owner)}
        <span class="settings-account-main"><span class="settings-account-title">${esc(owner.title)}</span><span class="settings-account-subtitle">${esc(owner.subtitle)}</span></span>
      </button>
      <nav class="settings-nav" aria-label="Settings sections">
        ${SETTINGS_ITEMS.map(item => `<button type="button" class="settings-nav-item ${state.settingsSection === item[0] ? 'active' : ''}" data-settings-section="${esc(item[0])}"><img class="settings-nav-icon" src="${esc(item[2])}" alt="" aria-hidden="true"><span>${esc(item[1])}</span></button>`).join('')}
      </nav>
    </div>`;
  }

  function renderSettingsRow(title, value = '', subtitle = '') {
    return `<div class="settings-row"><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value">${value}</div></div>`;
  }

  function renderSettingsCheckbox(title, checked, subtitle = '') {
    return `<div class="settings-row settings-checkbox-row"><span class="settings-checkbox ${checked === true ? 'checked' : ''}" aria-hidden="true">${checked === true ? '✓' : ''}</span><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div></div>`;
  }

  function renderSettingsSelect(title, value, subtitle = '') {
    return `<div class="settings-row"><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value"><span class="settings-select-fake"><span>${esc(settingValue(value))}</span><span aria-hidden="true">⌄</span></span></div></div>`;
  }

  function renderSettingsClickableRow(title, value = '', subtitle = '', target = '') {
    return `<button type="button" class="settings-row settings-click-row" ${target ? `data-settings-section="${esc(target)}"` : ''}><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value">${value}</div></button>`;
  }

  function renderSettingsActionRow(title, buttonLabel = 'View', subtitle = '', target = '') {
    return `<div class="settings-row settings-action-row"><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value"><button type="button" class="settings-pill-button" ${target ? `data-settings-section="${esc(target)}"` : ''}>${esc(buttonLabel)}</button></div></div>`;
  }

  function renderSettingsSubPage(title, parentSection, body) {
    return `<div class="settings-main settings-sub-main"><button type="button" class="settings-back" data-settings-section="${esc(parentSection)}" aria-label="Back">${profileSvg('back')}</button><div class="settings-page"><h2 class="settings-page-title">${esc(title)}</h2>${body}</div></div>`;
  }

  function renderSettingsRadio(label, selected) {
    return `<div class="settings-radio-row"><span class="settings-radio ${selected ? 'selected' : ''}" aria-hidden="true"></span><span>${esc(label)}</span></div>`;
  }

  function settingBoolText(value) {
    return value === true ? 'On' : 'Off';
  }

  function settingsAvatarRow(row, extraClass = '') {
    const id = String(row?.id || '');
    const clickable = Boolean(id) && !String(extraClass || '').includes('static-only');
    const tag = clickable ? 'button' : 'div';
    const attrs = clickable ? ` type="button" data-open-chat="${esc(id)}"` : '';
    return `<${tag}${attrs} class="settings-person-row ${extraClass} ${clickable ? 'clickable' : ''}">${renderAvatar(row || {})}<span class="settings-person-title">${esc(row?.title || 'Unknown')}</span></${tag}>`;
  }

  function renderNotificationProfileAvatar(profile, className = 'settings-profile-emoji') {
    return `<span class="${esc(className)}">${esc(profile?.emoji || '🔕')}</span>`;
  }

  function renderSensitiveMetadataSection(meta) {
    const rows = Array.isArray(meta.sensitiveMetadata) ? meta.sensitiveMetadata : [];
    const body = rows.length
      ? rows.map(row => renderSettingsRow(row.key || 'Field', esc(row.value || ''), '')).join('')
      : `<div class="settings-empty-note">No sensitive fields were selected for display.</div>`;
    return `<section class="settings-section"><h3 class="settings-section-title">Sensitive metadata</h3>${body}</section>`;
  }

  function renderSettingsProfile() {
    const owner = ownerProfile();
    const about = owner.about || 'About';
    const username = owner.username || '';
    return `<div class="settings-main">
      <h2 class="settings-profile-title">Profile</h2>
      <div class="settings-profile-hero">${renderAvatar(owner)}</div>
      <section class="settings-profile-block">
        <div class="settings-profile-row"><img src="${PERSON_ICON}" alt="" aria-hidden="true"><span>${esc(owner.title)}</span></div>
        <div class="settings-profile-row"><img src="${iconAsset('pencil.png')}" alt="" aria-hidden="true"><span>${esc(about)}</span></div>
        <p class="settings-profile-note">Your profile and changes to it will be visible to people you message, contacts and groups.</p>
      </section>
      ${username ? `<section class="settings-profile-block"><div class="settings-profile-row"><img src="${iconAsset('username.png')}" alt="" aria-hidden="true"><span>${esc(username)}</span></div><p class="settings-profile-note">Your username isn’t visible on your profile. Only share it with people you trust.</p></section>` : ''}
    </div>`;
  }

  function renderSettingsGeneral() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">General</h2>
      <section class="settings-section">
        <h3 class="settings-section-title">Export metadata</h3>
        ${renderSettingsRow('Backup time', esc(`${settingValue(meta.backupDateText)} ${settingValue(meta.backupTimeText, '')}`.trim()))}
        ${renderSettingsRow('Signal Desktop version', esc(settingValue(meta.currentAppVersion)))}
        ${renderSettingsRow('Chats exported', esc(meta.chatCount ?? 'N/A'))}
        ${renderSettingsRow('Items parsed', esc(meta.messageCount ?? meta.totalLines ?? 'N/A'))}
      </section>
      ${renderSensitiveMetadataSection(meta)}
    </div></div>`;
  }

  function renderSettingsAppearance() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Appearance</h2>
      <section class="settings-section">
        ${renderSettingsSelect('Theme', meta.appTheme)}
        ${renderSettingsRow('Chat color', `<span class="settings-color-preview" title="${esc(settingValue(meta.bubbleColorPreset))}"></span>`, settingValue(meta.bubbleColorPreset))}
      </section>
    </div></div>`;
  }

  function renderSettingsChats() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Chats</h2>
      <section class="settings-section">
        <h3 class="settings-section-title">Chats</h3>
        ${renderSettingsCheckbox('Generate link previews', meta.linkPreviews, 'Retrieve link previews directly from websites for messages you send.')}
        ${renderSettingsCheckbox('Use address book photos', meta.preferContactAvatars, 'Display contact photos from your address book if available.')}
        ${renderSettingsCheckbox('Keep muted chats archived', meta.keepMutedChatsArchived, 'Muted chats that are archived will remain archived when a new message arrives.')}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Chat folders</h3>
        ${renderSettingsActionRow('Add or edit folders', 'Manage', meta.chatFolderSummary || `${Number(meta.chatFolderCount || 0)} folders`, 'chat-folders')}
      </section>
    </div></div>`;
  }

  function renderSettingsChatFoldersPage() {
    const folders = (data.chatFolders || []).filter(f => f && f.id && f.name);
    const rows = folders.map(folder => `<button type="button" class="settings-folder-row" data-settings-section="chat-folder:${esc(folder.id)}"><span class="settings-folder-icon"><img src="${FOLDER_ICON}" alt="" aria-hidden="true"></span><span>${esc(folder.name)}</span></button>`).join('');
    return renderSettingsSubPage('Chat folders', 'chats', `<section class="settings-section settings-folder-section"><p class="settings-page-subtitle">Organize your chats into folders and quickly switch between them on your chat list</p><h3 class="settings-section-title">Folders</h3><div class="settings-folder-list">${rows || '<div class="settings-empty-note">No custom folders were found in this export.</div>'}</div></section>`);
  }

  function folderById(id) {
    return (data.chatFolders || []).find(f => String(f.id || '') === String(id || '')) || null;
  }

  function renderFolderDetailRows(title, rows, emptyText) {
    const body = Array.isArray(rows) && rows.length ? rows.map(row => settingsAvatarRow(row, 'static-only')).join('') : `<div class="settings-empty-note">${esc(emptyText)}</div>`;
    return `<section class="settings-section"><h3 class="settings-section-title">${esc(title)}</h3><div class="settings-person-list">${body}</div></section>`;
  }

  function renderSettingsFolderDetailPage(folderId) {
    const folder = folderById(folderId);
    if (!folder) return renderSettingsChatFoldersPage();
    const title = folder.name || 'Edit folder';
    const body = `<section class="settings-section settings-folder-edit-section"><h3 class="settings-section-title">Folder name</h3><div class="settings-input-fake"><span>${esc(title)}</span></div></section>
      ${renderFolderDetailRows('Included chats', folder.includedChats || [], 'No included chats were exported for this folder.')}
      ${renderFolderDetailRows('Exceptions', folder.excludedChats || [], 'No excluded chats were exported for this folder.')}
      <section class="settings-section">
        ${renderSettingsCheckbox('Only show unread chats', folder.showOnlyUnread === true, 'Only chats with unread messages will be shown in this folder.')}
        ${renderSettingsCheckbox('Include muted chats', folder.showMutedChats === true, '')}
      </section>`;
    return renderSettingsSubPage('Edit folder', 'chat-folders', body);
  }

  function renderNotificationProfile(profile) {
    return `<button type="button" class="settings-profile-item settings-profile-button" data-settings-section="notification-profile:${esc(profile.id || '')}">
      ${renderNotificationProfileAvatar(profile)}
      <span class="settings-row-main"><span class="settings-row-title">${esc(profile.name || 'Notification profile')}</span></span>
    </button>`;
  }

  function renderSettingsNotifications() {
    const meta = settingsMeta();
    const profiles = Array.isArray(meta.notificationProfiles) ? meta.notificationProfiles : [];
    const summary = profiles.length ? meta.notificationProfileSummary || `${profiles.length} profiles` : 'None';
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Notifications</h2>
      <section class="settings-section">
        ${renderSettingsClickableRow('Notification profiles', `<span>${esc(summary)}</span>`, 'Add or edit notification profiles', 'notification-profiles')}
      </section>
    </div></div>`;
  }

  function notificationProfileById(id) {
    return (settingsMeta().notificationProfiles || []).find(p => String(p.id || '') === String(id || '')) || null;
  }

  function renderNotificationProfilesPage() {
    const profiles = Array.isArray(settingsMeta().notificationProfiles) ? settingsMeta().notificationProfiles : [];
    const rows = profiles.map(renderNotificationProfile).join('');
    return renderSettingsSubPage('Notification Profiles', 'notifications', `<section class="settings-section settings-folder-section"><h3 class="settings-section-title">Profiles</h3><div class="settings-profile-list">${rows || '<div class="settings-empty-note">No notification profiles were found in this export.</div>'}</div></section>`);
  }

  function renderNotificationAllowedRows(profile) {
    const members = Array.isArray(profile?.allowedMembers) ? profile.allowedMembers : [];
    const rows = members.map(row => settingsAvatarRow(row)).join('');
    return rows || '<div class="settings-empty-note">No specific people or groups were included.</div>';
  }

  function renderNotificationProfileDetailPage(profileId) {
    const profile = notificationProfileById(profileId);
    if (!profile) return renderNotificationProfilesPage();
    const scheduleLine = profile.scheduleEnabled ? [profile.scheduleStart, profile.scheduleEnd].filter(Boolean).join(' to ') || 'On' : 'Off';
    const dayLine = profile.scheduleEnabled ? (profile.scheduleDays || '') : '';
    const body = `<section class="settings-section notification-profile-hero-row">
        ${renderNotificationProfileAvatar(profile, 'settings-profile-emoji large')}
        <span class="notification-profile-title">${esc(profile.name || 'Notification profile')}</span>
      </section>
      <section class="settings-section"><h3 class="settings-section-title">Allowed notifications</h3><div class="settings-person-list">${renderNotificationAllowedRows(profile)}</div></section>
      <section class="settings-section"><h3 class="settings-section-title">Schedule</h3>${renderSettingsRow(scheduleLine || 'Off', profile.scheduleEnabled ? 'On' : 'Off', dayLine)}</section>
      <section class="settings-section"><h3 class="settings-section-title">Exceptions</h3>${renderSettingsCheckbox('Allow all calls', profile.allowAllCalls === true, '')}${renderSettingsCheckbox('Notify for all mentions', profile.allowAllMentions === true, '')}</section>`;
    return renderSettingsSubPage(profile.name || 'Notification Profile', 'notification-profiles', body);
  }

  function renderSettingsPrivacy() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Privacy</h2>
      <section class="settings-section">
        ${renderSettingsActionRow('Phone Number', 'View', 'Choose who can see your phone number and who can contact you on Signal with it.', 'privacy-phone')}
      </section>
      <section class="settings-section">
        ${renderSettingsActionRow('Blocked', 'View', `${Number(meta.blockedCount || 0)} user${Number(meta.blockedCount || 0) === 1 ? '' : 's'}`, 'privacy-blocked')}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Disappearing messages</h3>
        ${renderSettingsSelect('Default timer for new chats', meta.universalExpireTimerText, `${Number(meta.activeDisappearingChatCount || 0)} chats currently have a disappearing-message timer.`)}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Stories</h3>
        ${renderSettingsRow('Share & View Stories', esc(settingBoolText(meta.storiesEnabled)), '')}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Advanced</h3>
        ${renderSettingsCheckbox('Show status icon', meta.displayBadgesOnProfile, 'Show an icon in message details when they were delivered using sealed sender.')}
      </section>
    </div></div>`;
  }

  function renderPhoneNumberPrivacyPage() {
    const meta = settingsMeta();
    const sharing = String(meta.phoneNumberSharingMode || 'Everyone');
    const discovery = String(meta.phoneNumberDiscoverability || 'Everyone');
    const body = `<section class="settings-section privacy-radio-section"><h3 class="settings-section-title">Who can see my number</h3>${renderSettingsRadio('Everyone', sharing !== 'Nobody')}${renderSettingsRadio('Nobody', sharing === 'Nobody')}<p class="settings-help-text">Your phone number will ${sharing === 'Nobody' ? 'not ' : ''}be visible to ${sharing === 'Nobody' ? 'anyone' : 'everyone'}.</p></section>
      <section class="settings-section privacy-radio-section"><h3 class="settings-section-title">Who can find me by number</h3>${renderSettingsRadio('Everyone', discovery !== 'Nobody')}${renderSettingsRadio('Nobody', discovery === 'Nobody')}<p class="settings-help-text">${discovery === 'Nobody' ? "Nobody will be able to see you're on Signal unless you message them or have an existing chat with them." : 'Anyone with your phone number can find you on Signal.'}</p></section>`;
    return renderSettingsSubPage('Phone Number', 'privacy', body);
  }

  function renderBlockedPrivacyPage() {
    const blocked = Array.isArray(settingsMeta().blockedUsers) ? settingsMeta().blockedUsers : [];
    const rows = blocked.map(row => settingsAvatarRow(row, 'static-only')).join('');
    const body = `<section class="settings-section"><p class="settings-page-subtitle">Blocked users will not be able to call you or send you messages</p></section><section class="settings-section"><h3 class="settings-section-title">Blocked Users</h3><div class="settings-person-list">${rows || '<div class="settings-empty-note">No blocked users were found in this export.</div>'}</div></section>`;
    return renderSettingsSubPage('Blocked', 'privacy', body);
  }

  function renderSettingsDataUsage() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Data usage</h2>
      <section class="settings-section">
        ${renderSettingsSelect('Sent media quality', meta.defaultSentMediaQuality, 'Sending high quality media will use more data.')}
      </section>
    </div></div>`;
  }

  function renderSettingsExport() {
    const zones = supportedTimeZones();
    const current = currentTimeZone();
    const options = zones.map(([tz, label]) => `<option value="${esc(tz)}" ${tz === current ? 'selected' : ''}>${esc(label)}</option>`).join('');
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Export</h2>
      <section class="settings-section">
        <h3 class="settings-section-title">Customize</h3>
        <div class="settings-row"><div class="settings-row-main"><div class="settings-row-title">Display timezone</div><div class="settings-row-subtitle">Changes how timestamps are displayed in this local archive.</div></div><div class="settings-row-value"><select class="settings-select-real" data-setting="export-timezone">${options}</select></div></div>
      </section>
    </div></div>`;
  }

  function renderSettingsMain() {
    const section = state.settingsSection || 'profile';
    if (section === 'general') return renderSettingsGeneral();
    if (section === 'appearance') return renderSettingsAppearance();
    if (section === 'chats') return renderSettingsChats();
    if (section === 'chat-folders') return renderSettingsChatFoldersPage();
    if (section.startsWith('chat-folder:')) return renderSettingsFolderDetailPage(section.slice('chat-folder:'.length));
    if (section === 'notifications') return renderSettingsNotifications();
    if (section === 'notification-profiles') return renderNotificationProfilesPage();
    if (section.startsWith('notification-profile:')) return renderNotificationProfileDetailPage(section.slice('notification-profile:'.length));
    if (section === 'privacy') return renderSettingsPrivacy();
    if (section === 'privacy-phone') return renderPhoneNumberPrivacyPage();
    if (section === 'privacy-blocked') return renderBlockedPrivacyPage();
    if (section === 'data') return renderSettingsDataUsage();
    if (section === 'export') return renderSettingsExport();
    return renderSettingsProfile();
  }

  function render() {
    const isSettings = state.view === 'settings';
    root.innerHTML = `
      <div class="app-shell">
        <nav class="rail">
          ${renderRailButton('chats', 'Chats')}
          ${renderRailButton('calls', 'Calls')}
          <span class="rail-spacer" aria-hidden="true"></span>
          ${renderRailButton('settings', 'Settings')}
        </nav>
        <aside class="sidebar">
          ${isSettings ? renderSettingsSidebar() : `<div class="sidebar-head">
            <div class="sidebar-title">
              <h1>${state.view === 'calls' ? 'Calls' : 'Chats'}</h1>
            </div>
            <input class="search" placeholder="Search" value="${esc(state.search)}" />
            ${renderFolderTabs()}
          </div>
          <div class="chat-list" id="sideList"></div>`}
        </aside>
        <main class="main" id="mainPane"></main>
      </div>`;
    root.querySelectorAll('.rail-btn').forEach(btn => btn.addEventListener('click', () => {
      saveCurrentChatScroll();
      state.view = btn.dataset.view || 'chats';
      if (state.view === 'settings') state.settingsSection = 'profile';
      state.selectedChatId = null;
      sessionStorage.removeItem(storageKey('selectedChatId'));
      render();
    }));
    root.querySelectorAll('[data-settings-section]').forEach(btn => btn.addEventListener('click', () => {
      state.settingsSection = btn.dataset.settingsSection || 'profile';
      render();
    }));
    root.querySelectorAll('[data-setting="export-timezone"]').forEach(select => select.addEventListener('change', event => {
      state.exportTimeZone = event.target.value || 'UTC';
      localStorage.setItem(storageKey('exportTimeZone'), state.exportTimeZone);
      render();
    }));
    const searchInput = root.querySelector('.search');
    if (searchInput) searchInput.addEventListener('input', e => { state.search = e.target.value; renderSideList(); });
    root.querySelectorAll('.folder-tab').forEach(btn => btn.addEventListener('click', () => {
      saveCurrentChatScroll();
      state.selectedFolderId = btn.dataset.folder || 'all';
      sessionStorage.setItem(storageKey('selectedFolderId'), state.selectedFolderId);
      render();
    }));
    renderSideList();
    renderMain();
  }


  function messageStatusLabel(status) {
    return status === 'sent' ? 'Sent' : status === 'delivered' ? 'Delivered' : status === 'read' ? 'Read' : '';
  }

  function renderStatusIcon(status, className) {
    const cleanStatus = String(status || '');
    const icon = MESSAGE_STATUS_ICONS[cleanStatus];
    if (!icon) return '';
    const label = messageStatusLabel(cleanStatus);
    return `<img class="${esc(className)}" src="${icon}" alt="${esc(label)}" title="${esc(label)}">`;
  }

  function renderChatStatus(chat) {
    return renderStatusIcon(chat?.lastStatus || '', 'chat-status-icon');
  }

  function renderChatPreview(chat, snippet, q) {
    if (chat?.blocked) {
      return `<span class="chat-preview-blocked"><img src="${BLOCKED_ICON}" alt="" aria-hidden="true"><span>Blocked</span></span>`;
    }
    return highlight(snippet || chat?.lastPreview || '', q);
  }

  function renderMessageStatus(m) {
    if ((m?.direction || '') !== 'outgoing') return '';
    return renderStatusIcon(m?.sendStatus || '', 'msg-status-icon');
  }

  function renderSideList() {
    if (state.view === 'settings') return;
    const side = document.getElementById('sideList');
    if (!side) return;
    if (state.view === 'calls') {
      const q = norm(state.search);
      const calls = (data.calls || []).filter(c => !q || norm(`${c.title} ${c.text} ${c.date} ${c.callListText}`).includes(q));
      side.innerHTML = calls.length ? `<div class="calls-list">${calls.map(c => {
        const chat = chatById(c.chatId) || c;
        const title = c.title || chat?.title || 'Unknown';
        const dateLabel = displayShortDate(c.ts, c.shortDate || 'N/A');
        const label = c.callSidebarLabel || c.callDisplayLabel || c.callListLabel;
        const meta = [c.callCount > 1 ? `(${c.callCount}) ${label}` : label, dateLabel].filter(Boolean).join(' ‧ ') || c.text || 'Call';
        return `<div class="call-row ${callRowClass(c)}" data-chat="${esc(c.chatId)}">
          ${renderAvatar(chat)}
          <div class="call-row-main"><div class="call-title">${esc(title)}</div><div class="call-meta">${esc(meta)}</div></div>
          ${renderCallIcon(callRowClass(c) !== '')}
        </div>`;
      }).join('')}</div>` : `<div class="empty-list">${esc(noResultsText(state.search))}</div>`;
      side.querySelectorAll('[data-chat]').forEach(row => row.addEventListener('click', () => selectChat(row.dataset.chat)));
      return;
    }
    const q = state.search.trim();
    const pinnedRows = [];
    const chatRows = [];
    for (const chat of data.chats) {
      if (!chatInCurrentFolder(chat)) continue;
      const hit = searchHitsForChat(chat, q);
      if (!hit.match) continue;
      const bucket = chat.pinned ? pinnedRows : chatRows;
      bucket.push({
        chat,
        snippet: hit.snippet,
        titleOverride: hit.titleOverride || '',
        msgId: hit.msgId || '',
        targetTs: Number(hit.targetTs || 0),
      });
    }

    pinnedRows.sort((a, b) => {
      const ao = Number.isFinite(Number(a.chat.pinnedOrder)) ? Number(a.chat.pinnedOrder) : 999;
      const bo = Number.isFinite(Number(b.chat.pinnedOrder)) ? Number(b.chat.pinnedOrder) : 999;
      return ao - bo || String(a.chat.title || '').localeCompare(String(b.chat.title || ''));
    });
    chatRows.sort((a, b) => (Number(b.chat.lastTimestamp || 0) - Number(a.chat.lastTimestamp || 0)) || String(a.chat.title || '').localeCompare(String(b.chat.title || '')));

    const renderChatRow = ({chat, snippet, titleOverride = '', msgId = '', targetTs = 0}) => {
      const visibleTitle = String(titleOverride || '').trim();
      const titleHtml = visibleTitle ? esc(visibleTitle) : renderChatTitle(chat, q);
      const jumpAttrs = msgId || targetTs ? ` data-jump-msg="${esc(msgId || '')}" data-target-ts="${Number(targetTs || 0)}"` : '';
      return `<div class="chat-row ${chat.id === state.selectedChatId ? 'active' : ''}" data-chat="${esc(chat.id)}"${jumpAttrs} title="${esc(chat.contactNote ? `${chat.title}\n${chat.contactNote}` : chat.title)}">
        ${renderAvatar(chat)}
        <div class="chat-mid">
          <div class="chat-top"><div class="chat-title">${titleHtml}</div></div>
          <div class="chat-preview">${renderChatPreview(chat, snippet, q)}</div>
        </div>
        <div class="chat-side-meta"><div class="chat-date">${esc(displayShortDate(chat.lastTimestamp, chat.lastDate || 'N/A'))}</div>${renderChatStatus(chat)}</div>
      </div>`;
    };

    const sections = [];
    if (pinnedRows.length) {
      sections.push(`<div class="chat-section"><div class="chat-section-title">Pinned</div>${pinnedRows.map(renderChatRow).join('')}</div>`);
    }
    if (chatRows.length) {
      sections.push(`<div class="chat-section"><div class="chat-section-title">Chats</div>${chatRows.map(renderChatRow).join('')}</div>`);
    }
    const emptyText = q ? noResultsText(q) : 'No results.';
    side.innerHTML = sections.length ? sections.join('') : `<div class="empty-list">${esc(emptyText)}</div>`;
    side.querySelectorAll('[data-chat]').forEach(row => row.addEventListener('click', () => {
      const chatId = row.dataset.chat || '';
      const msgId = row.getAttribute('data-jump-msg') || '';
      const targetTs = Number(row.getAttribute('data-target-ts') || 0);
      if ((state.search || '').trim() && (msgId || targetTs)) {
        jumpToMessageId(chatId, msgId, targetTs);
      } else {
        selectChat(chatId);
      }
    }));
  }

  function visibleAnchorForPane(pane) {
    if (!pane) return null;
    const paneRect = pane.getBoundingClientRect();
    const items = Array.from(pane.querySelectorAll('.msg-wrap[data-msg]'));
    for (const el of items) {
      const rect = el.getBoundingClientRect();
      if (rect.bottom < paneRect.top + 8) continue;
      if (rect.top > paneRect.bottom - 8) break;
      return {
        msgId: el.getAttribute('data-msg') || '',
        ts: Number(el.getAttribute('data-ts') || 0),
        offsetTop: rect.top - paneRect.top,
      };
    }
    return null;
  }

  function applyVisibleAnchor(pane, anchor) {
    if (!pane || !anchor || !anchor.msgId) return false;
    const target = findMessageElement(pane, anchor.msgId, anchor.ts || 0);
    if (!target) return false;
    const paneRect = pane.getBoundingClientRect();
    const rect = target.getBoundingClientRect();
    const wantedOffset = Number(anchor.offsetTop || 0);
    pane.scrollTop += (rect.top - paneRect.top) - wantedOffset;
    return true;
  }

  function chatScrollSnapshotFromPane(pane) {
    if (!pane) return null;
    const scrollTop = Math.max(0, Number(pane.scrollTop || 0));
    const bottomOffset = Math.max(0, Number(pane.scrollHeight || 0) - Number(pane.clientHeight || 0) - scrollTop);
    return {
      scrollTop,
      bottomOffset,
      atBottom: bottomOffset <= 8,
      scrollHeight: Number(pane.scrollHeight || 0),
      clientHeight: Number(pane.clientHeight || 0),
      anchor: visibleAnchorForPane(pane),
      savedAt: Date.now()
    };
  }

  function saveChatScrollSnapshot(chatId, pane) {
    if (!pane || !chatId) return;
    const snapshot = chatScrollSnapshotFromPane(pane);
    if (!snapshot) return;
    sessionStorage.setItem(storageKey(`scroll:${chatId}`), String(snapshot.scrollTop));
    sessionStorage.setItem(storageKey(`scrollState:${chatId}`), JSON.stringify(snapshot));
  }

  function readChatScrollSnapshot(chatId) {
    if (!chatId) return null;
    try {
      const raw = sessionStorage.getItem(storageKey(`scrollState:${chatId}`));
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && Number.isFinite(Number(parsed.scrollTop))) return parsed;
      }
    } catch (_err) {}
    const oldTop = sessionStorage.getItem(storageKey(`scroll:${chatId}`));
    if (oldTop === null) return null;
    const top = Number(oldTop);
    return Number.isFinite(top) ? {scrollTop: top, bottomOffset: null, atBottom: false, anchor: null} : null;
  }

  function applyChatScrollSnapshot(pane, chatId, snapshot) {
    if (!pane || !chatId) return;
    if (!snapshot) {
      pane.scrollTop = pane.scrollHeight;
      saveChatScrollSnapshot(chatId, pane);
      return;
    }
    if (snapshot.atBottom === true) {
      pane.scrollTop = pane.scrollHeight;
    } else {
      pane.scrollTop = Number(snapshot.scrollTop || 0);
      if (!applyVisibleAnchor(pane, snapshot.anchor)) {
        if (Number.isFinite(Number(snapshot.bottomOffset)) && Math.abs(Number(snapshot.bottomOffset || 0)) <= Math.max(120, pane.clientHeight * 0.35)) {
          pane.scrollTop = Math.max(0, Number(pane.scrollHeight || 0) - Number(pane.clientHeight || 0) - Number(snapshot.bottomOffset || 0));
        }
      }
    }
    saveChatScrollSnapshot(chatId, pane);
  }

  function stabilizeRestoredChatScroll(pane, chatId, snapshot, attempts = 12) {
    if (!pane || !chatId || !snapshot) return;
    let remaining = attempts;
    let userTouched = false;
    let resizeObserver = null;
    const markTouched = () => { userTouched = true; if (resizeObserver) resizeObserver.disconnect(); };
    pane.addEventListener('wheel', markTouched, {passive: true, once: true});
    pane.addEventListener('touchstart', markTouched, {passive: true, once: true});
    pane.addEventListener('pointerdown', markTouched, {passive: true, once: true});
    pane.addEventListener('keydown', markTouched, {passive: true, once: true});
    const step = () => {
      if (!pane.isConnected || userTouched) return;
      applyChatScrollSnapshot(pane, chatId, snapshot);
      updateJumpBottomButton(pane);
      remaining -= 1;
      if (remaining > 0) window.setTimeout(step, remaining > 7 ? 35 : 120);
    };
    if (typeof ResizeObserver === 'function') {
      resizeObserver = new ResizeObserver(() => {
        if (!userTouched && pane.isConnected) requestAnimationFrame(step);
      });
      resizeObserver.observe(pane);
      window.setTimeout(() => { if (resizeObserver) resizeObserver.disconnect(); }, 1800);
    }
    pane.querySelectorAll('img, video, audio').forEach(el => {
      el.addEventListener('load', step, {once: true});
      el.addEventListener('loadedmetadata', step, {once: true});
    });
    requestAnimationFrame(step);
  }

  function saveCurrentChatScroll(chatId = state.selectedChatId) {
    const pane = document.getElementById('messagesPane');
    saveChatScrollSnapshot(chatId, pane);
  }

  function selectChat(id) {
    saveCurrentChatScroll();
    closeProfilePanel();
    closeMessageInfoPanel();
    const wasChatsView = state.view === 'chats';
    state.view = 'chats';
    state.selectedChatId = id;
    state.visibleCounts[id] = state.visibleCounts[id] || maxInitial;
    sessionStorage.setItem(storageKey('selectedChatId'), id);

    if (wasChatsView) {
      document.querySelectorAll('#sideList [data-chat]').forEach(row => {
        row.classList.toggle('active', row.dataset.chat === id);
      });
      renderMain();
      return;
    }

    render();
  }

  function chatItemsHiddenBelowViewport(pane) {
    if (!pane) return 0;
    const paneRect = pane.getBoundingClientRect();
    const items = Array.from(pane.querySelectorAll('.msg-wrap'));
    let hidden = 0;
    for (const item of items) {
      const rect = item.getBoundingClientRect();
      if (rect.bottom > paneRect.bottom + 1) hidden += 1;
    }
    return hidden;
  }

  function updateJumpBottomButton(pane) {
    const btn = document.getElementById('jumpBottom');
    if (!btn || !pane) return;
    btn.hidden = chatItemsHiddenBelowViewport(pane) < 7;
  }

  function setupJumpBottomButton(pane, chatId) {
    const btn = document.getElementById('jumpBottom');
    if (!btn || !pane) return;
    btn.onclick = () => {
      pane.scrollTop = pane.scrollHeight;
      saveChatScrollSnapshot(chatId, pane);
      updateJumpBottomButton(pane);
    };
    requestAnimationFrame(() => updateJumpBottomButton(pane));
  }

  function unregisteredFooterText(chat) {
    const ts = Number(chat?.unregisteredTimestamp || 0);
    if (!ts) return "Signal Desktop does not support messaging non-Signal contacts. This person's Signal account is no longer registered.";
    const date = formatInTimeZone(ts, {month: 'long', day: 'numeric', year: 'numeric'}, 'unknown date');
    const time = formatInTimeZone(ts, {hour: 'numeric', minute: '2-digit'}, 'unknown time');
    return `Signal Desktop does not support messaging non-Signal contacts. This person's Signal account was unregistered on ${date} at ${time}.`;
  }

  function blockedFooterText(chat) {
    const ts = Number(chat?.blockedTimestamp || 0);
    if (!ts) return "This person's Signal account was blocked in this export.";
    const date = formatInTimeZone(ts, {month: 'long', day: 'numeric', year: 'numeric'}, 'unknown date');
    const time = formatInTimeZone(ts, {hour: 'numeric', minute: '2-digit'}, 'unknown time');
    return `This person's Signal account was blocked on ${date} at ${time}.`;
  }

  function renderUnregisteredFooter(chat) {
    if (!chat || chat.isGroup || chat.isNoteToSelf) return '';
    if (chat.blocked) return `<footer class="unregistered-footer"><strong>You blocked this person</strong><span>${esc(blockedFooterText(chat))}</span></footer>`;
    if (chat.registered !== false) return '';
    return `<footer class="unregistered-footer"><strong>This person isn’t using Signal</strong><span>${esc(unregisteredFooterText(chat))}</span></footer>`;
  }

  function bindSettingsContentControls(scope) {
    if (!scope) return;
    scope.querySelectorAll('[data-settings-section]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      state.settingsSection = btn.getAttribute('data-settings-section') || 'profile';
      renderMain();
    }));
    scope.querySelectorAll('[data-setting="export-timezone"]').forEach(select => select.addEventListener('change', event => {
      state.exportTimeZone = event.target.value || 'UTC';
      localStorage.setItem(storageKey('exportTimeZone'), state.exportTimeZone);
      renderMain();
    }));
    scope.querySelectorAll('[data-open-chat]').forEach(el => el.addEventListener('click', event => {
      const targetChat = el.getAttribute('data-open-chat') || '';
      if (!targetChat) return;
      event.preventDefault();
      event.stopPropagation();
      selectChat(targetChat);
    }));
  }


  function paneBottomOffset(pane) {
    if (!pane) return 0;
    return Math.max(0, Number(pane.scrollHeight || 0) - Number(pane.clientHeight || 0) - Number(pane.scrollTop || 0));
  }

  function paneIsNearBottom(pane, threshold = 24) {
    return paneBottomOffset(pane) <= threshold;
  }

  function forceScrollPaneToBottom(pane, chatId, attempts = 8, shouldContinue = null) {
    if (!pane) return;
    let remaining = attempts;
    const canContinue = () => typeof shouldContinue !== 'function' || shouldContinue();
    const step = () => {
      if (!pane.isConnected || !canContinue()) return;
      pane.scrollTop = pane.scrollHeight;
      saveChatScrollSnapshot(chatId, pane);
      updateJumpBottomButton(pane);
      remaining -= 1;
      if (remaining > 0) window.setTimeout(step, remaining > 4 ? 35 : 140);
    };
    requestAnimationFrame(step);
  }

  function keepInitialChatPinnedToBottom(pane, chatId) {
    if (!pane || !chatId) return;
    let stopped = false;
    const stop = () => { stopped = true; };
    ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(type => {
      pane.addEventListener(type, stop, {passive: true, once: true});
    });
    const shouldContinue = () => !stopped && pane.isConnected && paneIsNearBottom(pane, 96);
    const onLoad = () => {
      if (shouldContinue()) forceScrollPaneToBottom(pane, chatId, 4, shouldContinue);
    };
    pane.querySelectorAll('img, video, audio').forEach(el => {
      if (el.tagName === 'IMG' && el.complete) return;
      el.addEventListener('load', onLoad, {once: true});
      el.addEventListener('loadedmetadata', onLoad, {once: true});
    });
    forceScrollPaneToBottom(pane, chatId, 10, shouldContinue);
  }

  function renderMain() {
    const main = document.getElementById('mainPane');
    if (!main) return;
    if (state.view === 'settings') {
      main.innerHTML = renderSettingsMain();
      main.insertAdjacentHTML('beforeend', renderArchiveFooter());
      bindSettingsContentControls(main);
      return;
    }
    if (!state.selectedChatId || !chatById(state.selectedChatId)) {
      main.innerHTML = renderExportOverview();
      main.insertAdjacentHTML('beforeend', renderArchiveFooter());
      return;
    }
    const chat = chatById(state.selectedChatId);
    const messages = messagesFor(chat.id);
    const visible = state.visibleCounts[chat.id] || maxInitial;
    const start = Math.max(0, messages.length - visible);
    const shown = messages.slice(start);
    main.innerHTML = `
      <header class="chat-head">
        <button type="button" class="chat-profile-open" data-action="open-profile" title="View profile">
          ${renderAvatar(chat)}
          <div class="chat-head-main"><div class="chat-head-title-row"><h2>${esc(chat.title)}</h2>${renderNoteToSelfBadge(chat)}</div>${renderChatExpiration(chat)}</div>
        </button>
        ${renderChatActions(chat)}
      </header>
      ${renderPinnedMessageBar(chat)}
      <section class="messages" id="messagesPane">
        ${start > 0 ? `<button class="load-older" id="loadOlder">Load older messages</button>` : ''}
        ${renderMessages(shown)}
      </section>
      ${renderUnregisteredFooter(chat)}
      <button type="button" class="jump-bottom" id="jumpBottom" hidden aria-label="Jump to newest message" title="Jump to newest message">⌄</button>`;
    const pane = document.getElementById('messagesPane');
    const pendingOlder = state.pendingOlderRestore && state.pendingOlderRestore.chatId === chat.id ? state.pendingOlderRestore : null;
    if (pendingOlder) {
      const nextTop = Math.max(0, Number(pendingOlder.beforeTop || 0) + Number(pane.scrollHeight || 0) - Number(pendingOlder.beforeHeight || 0));
      pane.scrollTop = nextTop;
      saveChatScrollSnapshot(chat.id, pane);
      state.pendingOlderRestore = null;
      requestAnimationFrame(() => {
        pane.scrollTop = nextTop;
        saveChatScrollSnapshot(chat.id, pane);
        updateJumpBottomButton(pane);
        updatePinnedMessageBar(chat, pane);
      });
    } else {
      const priorSnapshot = readChatScrollSnapshot(chat.id);
      const hasPriorScroll = priorSnapshot !== null;
      applyChatScrollSnapshot(pane, chat.id, priorSnapshot);
      requestAnimationFrame(() => {
        applyChatScrollSnapshot(pane, chat.id, priorSnapshot);
        updateJumpBottomButton(pane);
        updatePinnedMessageBar(chat, pane);
      });
      const pendingJump = state.pendingJumpToMessage && state.pendingJumpToMessage.chatId === chat.id;
      if (!pendingJump && (!hasPriorScroll || priorSnapshot?.atBottom === true)) {
        keepInitialChatPinnedToBottom(pane, chat.id);
      } else if (!pendingJump) {
        stabilizeRestoredChatScroll(pane, chat.id, priorSnapshot);
      }
    }
    setupJumpBottomButton(pane, chat.id);
    setupPinnedMessageBar(chat, pane);
    pane.addEventListener('scroll', () => {
      saveChatScrollSnapshot(chat.id, pane);
      updateJumpBottomButton(pane);
    });
    const load = document.getElementById('loadOlder');
    if (load) load.addEventListener('click', () => {
      state.pendingOlderRestore = {
        chatId: chat.id,
        beforeHeight: Number(pane.scrollHeight || 0),
        beforeTop: Number(pane.scrollTop || 0),
      };
      state.visibleCounts[chat.id] = Math.min(messages.length, visible + maxInitial);
      renderMain();
    });
    main.querySelectorAll('[data-action="open-profile"], [data-action="chat-settings"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openProfilePanel(chat.id);
    }));
    main.querySelectorAll('[data-action="all-media"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openAllMediaPage(chat.id);
    }));
    main.querySelectorAll('.pin-jump[data-target-ts]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      jumpToMessage(btn.dataset.chat || chat.id, Number(btn.dataset.targetTs || 0));
    }));
    main.querySelectorAll('.quote[data-target-ts]').forEach(quote => quote.addEventListener('click', event => {
      event.preventDefault();
      jumpToMessage(chat.id, Number(quote.dataset.targetTs || 0));
    }));
    main.querySelectorAll('[data-open-chat]').forEach(link => link.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const targetChat = link.getAttribute('data-open-chat') || '';
      if (targetChat) selectChat(targetChat);
    }));
    main.querySelectorAll('[data-description-open]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openDescriptionModal('Group description', btn.getAttribute('data-description') || '');
    }));
    main.querySelectorAll('.media-tile[data-gallery-msg]').forEach(tile => tile.addEventListener('click', event => {
      event.preventDefault();
      openMediaPreview(tile.dataset.galleryChat || chat.id, tile.dataset.galleryMsg || '', Number(tile.dataset.galleryIndex || 0));
    }));
    main.querySelectorAll('[data-action="read-more-message"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      const wrap = btn.closest('.msg-long-text');
      if (!wrap) return;
      const preview = wrap.querySelector('.msg-long-preview');
      const full = wrap.querySelector('.msg-long-full');
      if (preview) preview.hidden = true;
      if (full) full.hidden = false;
      btn.hidden = true;
    }));
    bindMessageActionControls(main);
  }

  function ensureMessageWindowContains(chatId, targetIndex, bufferBefore = 80) {
    const messages = messagesFor(chatId);
    if (targetIndex < 0 || targetIndex >= messages.length) return false;
    const visible = state.visibleCounts[chatId] || maxInitial;
    const firstVisibleIndex = Math.max(0, messages.length - visible);
    const desiredFirstVisible = Math.max(0, targetIndex - bufferBefore);
    const desiredVisible = Math.max(maxInitial, messages.length - desiredFirstVisible);
    if (targetIndex < firstVisibleIndex + Math.min(20, bufferBefore) || visible < desiredVisible) {
      state.visibleCounts[chatId] = Math.min(messages.length, desiredVisible);
      return true;
    }
    return false;
  }

  function findMessageElement(pane, msgId = '', fallbackTs = 0) {
    if (!pane) return null;
    let target = null;
    if (msgId) {
      target = Array.from(pane.querySelectorAll('.msg-wrap[data-msg]')).find(el => el.getAttribute('data-msg') === String(msgId));
    }
    if (!target && fallbackTs) target = pane.querySelector(`[data-ts="${Number(fallbackTs)}"]`);
    return target;
  }

  function scrollMessageElementIntoView(chatId, msgId = '', fallbackTs = 0, attempt = 0) {
    const pane = document.getElementById('messagesPane');
    const target = findMessageElement(pane, msgId, fallbackTs);
    if (!pane || !target) {
      if (attempt < 10) window.setTimeout(() => scrollMessageElementIntoView(chatId, msgId, fallbackTs, attempt + 1), 45 + attempt * 35);
      return;
    }

    const top = Math.max(0, target.offsetTop - Math.max(0, (pane.clientHeight - target.offsetHeight) / 2));
    pane.scrollTop = top;
    saveChatScrollSnapshot(chatId, pane);
    updateJumpBottomButton(pane);
    updatePinnedMessageBar(chatById(chatId), pane);
    if (state.pendingJumpToMessage && state.pendingJumpToMessage.chatId === chatId) state.pendingJumpToMessage = null;

    if (!target.classList.contains('jump-flash')) {
      target.classList.add('jump-flash');
      window.setTimeout(() => target.classList.remove('jump-flash'), 1400);
    }
  }

  function jumpToMessage(chatId, targetTs) {
    if (!chatId || !targetTs) return;
    jumpToMessageId(chatId, '', targetTs);
  }

  function jumpToMessageId(chatId, msgId, fallbackTs = 0) {
    if (!chatId || (!msgId && !fallbackTs)) return;

    if (state.selectedChatId !== chatId) {
      saveCurrentChatScroll();
      state.selectedChatId = chatId;
      sessionStorage.setItem(storageKey('selectedChatId'), chatId);
    }

    const messages = messagesFor(chatId);
    let targetIndex = -1;
    if (msgId) targetIndex = messages.findIndex(m => String(m.id || '') === String(msgId || ''));
    if (targetIndex < 0 && fallbackTs) targetIndex = messages.findIndex(m => Number(m.ts || 0) === Number(fallbackTs));
    if (targetIndex < 0) return;

    state.pendingJumpToMessage = {chatId, msgId: String(msgId || ''), fallbackTs: Number(fallbackTs || 0)};
    const didExpand = ensureMessageWindowContains(chatId, targetIndex, 90);
    const pane = document.getElementById('messagesPane');
    const alreadyRendered = state.selectedChatId === chatId && pane && findMessageElement(pane, msgId, fallbackTs);
    if (didExpand || !alreadyRendered) renderMain();

    requestAnimationFrame(() => scrollMessageElementIntoView(chatId, msgId, fallbackTs));
  }

  const MESSAGE_GROUP_BREAK_SECONDS = 10 * 60;

  function isSpecialMessageKind(kind) {
    return new Set(['pin_message', 'start_chat', 'block_status', 'message_request_accepted', 'safety_verified', 'autodelete', 'group_update', 'group_creation', 'call', 'deleted']).has(kind);
  }

  function sameSpeaker(a, b) {
    if (!a || !b) return false;
    if (a.authorId && b.authorId) return a.authorId === b.authorId;
    return (a.direction || 'directionless') === (b.direction || 'directionless');
  }

  function canGroupMessages(a, b) {
    if (!a || !b) return false;
    if (isSpecialMessageKind(a.kind) || isSpecialMessageKind(b.kind)) return false;
    if ((a.direction || 'directionless') === 'directionless' || (b.direction || 'directionless') === 'directionless') return false;
    if ((a.date || '') !== (b.date || '')) return false;
    if (!sameSpeaker(a, b)) return false;
    const delta = Math.abs((Number(b.ts) || 0) - (Number(a.ts) || 0));
    return delta < MESSAGE_GROUP_BREAK_SECONDS;
  }

  function groupPosition(messages, index) {
    const current = messages[index];
    const joinsPrev = canGroupMessages(messages[index - 1], current);
    const joinsNext = canGroupMessages(current, messages[index + 1]);
    if (joinsPrev && joinsNext) return 'middle';
    if (joinsPrev) return 'end';
    if (joinsNext) return 'start';
    return 'single';
  }

  function shouldShowInlineTime(messages, index) {
    return !canGroupMessages(messages[index], messages[index + 1]);
  }

  function attachmentSrc(a) {
    return String(a?.src || a?.src_root || '').trim();
  }

  function isPreviewableImageAttachment(a) {
    const src = attachmentSrc(a);
    return Boolean(src && !a?.broken && a?.kind === 'image');
  }

  function imageAttachments(atts) {
    return (atts || []).filter(isPreviewableImageAttachment);
  }

  function isPreviewableMediaAttachment(a) {
    const src = attachmentSrc(a);
    return Boolean(src && !a?.broken && (a?.kind === 'image' || a?.kind === 'video'));
  }

  function previewableMediaAttachments(atts) {
    return (atts || []).filter(isPreviewableMediaAttachment);
  }

  function isPreviewableAudioAttachment(a) {
    const src = attachmentSrc(a);
    return Boolean(src && !a?.broken && a?.kind === 'audio');
  }

  function isAttachmentAutoLabel(m) {
    const atts = m?.attachments || [];
    const text = String(m?.text || '').trim().toLowerCase();
    if (!atts.length || !text) return false;
    const expected = `${atts.length} attachment${atts.length === 1 ? '' : 's'}`.toLowerCase();
    return text === expected;
  }

  function displayMessageText(m) {
    return isAttachmentAutoLabel(m) ? '' : String(m?.text || '');
  }

  function messageBodyRanges(m) {
    return Array.isArray(m?.bodyRanges) ? m.bodyRanges : [];
  }

  function normalizeBodyRanges(text, ranges) {
    const max = String(text || '').length;
    return (Array.isArray(ranges) ? ranges : [])
      .map(r => {
        const start = Math.max(0, Math.min(max, Number(r?.start || 0)));
        const length = Math.max(0, Number(r?.length || 0));
        const end = Math.max(start, Math.min(max, start + length));
        const style = String(r?.style || '').toUpperCase();
        return {start, end, style};
      })
      .filter(r => r.end > r.start && ['BOLD', 'ITALIC', 'STRIKETHROUGH', 'SPOILER', 'MONOSPACE'].includes(r.style));
  }

  function wrapFormattedSegment(html, styles) {
    const ordered = ['MONOSPACE', 'STRIKETHROUGH', 'ITALIC', 'BOLD', 'SPOILER'];
    let out = html;
    for (const style of ordered) {
      if (!styles.has(style)) continue;
      if (style === 'BOLD') out = `<strong>${out}</strong>`;
      else if (style === 'ITALIC') out = `<em>${out}</em>`;
      else if (style === 'STRIKETHROUGH') out = `<s>${out}</s>`;
      else if (style === 'MONOSPACE') out = `<code class="msg-mono">${out}</code>`;
      else if (style === 'SPOILER') out = `<span class="msg-spoiler" tabindex="0">${out}</span>`;
    }
    return out;
  }

  function renderFormattedText(text, q, ranges = []) {
    const raw = String(text || '').replace(/\r\n?/g, '\n');
    const normalized = normalizeBodyRanges(raw, ranges);
    if (!normalized.length) return highlight(raw, q);
    const points = new Set([0, raw.length]);
    normalized.forEach(r => { points.add(r.start); points.add(r.end); });
    const sorted = Array.from(points).sort((a, b) => a - b);
    let html = '';
    for (let i = 0; i < sorted.length - 1; i++) {
      const start = sorted[i];
      const end = sorted[i + 1];
      if (end <= start) continue;
      const active = new Set(normalized.filter(r => r.start < end && r.end > start).map(r => r.style));
      html += wrapFormattedSegment(highlight(raw.slice(start, end), q), active);
    }
    return html;
  }

  function shouldCollapseLongMessage(text) {
    const raw = String(text || '').replace(/\r\n?/g, '\n');
    const logicalLines = raw.split('\n').length;
    return logicalLines > 17 || raw.length > 950;
  }

  function renderMessageText(text, q, ranges = []) {
    const formatted = renderFormattedText(text, q, ranges);
    if (!shouldCollapseLongMessage(text)) return `<div class="msg-text">${formatted}</div>`;
    return `<div class="msg-text msg-long-text"><span class="msg-long-preview">${formatted}</span><button type="button" class="msg-read-more" data-action="read-more-message">Read more</button><span class="msg-long-full" hidden>${formatted}</span></div>`;
  }

  function isImageGalleryMessage(m) {
    const atts = m?.attachments || [];
    return Boolean(atts.length && previewableMediaAttachments(atts).length === atts.length && !m?.quote);
  }

  function isImageGalleryOnlyMessage(m) {
    return Boolean(isImageGalleryMessage(m) && !displayMessageText(m).trim());
  }

  function isStickerMessage(m) {
    return String(m?.kind || '') === 'sticker';
  }

  function renderStickerBody(m, showTime) {
    const atts = Array.isArray(m?.attachments) ? m.attachments : [];
    const first = atts.find(a => isPreviewableImageAttachment(a) || isPreviewableMediaAttachment(a));
    const src = attachmentSrc(first || {});
    const emoji = String(m?.stickerEmoji || '').trim();
    const effectiveShowTime = true;
    const timeLabel = displayMessageTime(m);
    const timeHtml = effectiveShowTime && timeLabel ? `<span class="msg-time">${esc(timeLabel)}</span>` : '';
    const statusHtml = timeHtml ? renderMessageStatus(m) : '';
    const metaHtml = timeHtml ? `<div class="sticker-meta"><span class="msg-time-group">${timeHtml}${statusHtml}</span></div>` : '';
    const mediaHtml = src
      ? `<div class="sticker-frame"><img loading="lazy" src="${esc(src)}" alt="${esc(first?.filename || 'Sticker')}"></div>`
      : `<div class="sticker-frame sticker-fallback" title="Sticker embed failed">
          <div class="sticker-fallback-emoji">${esc(emoji || '□')}</div>
          <div class="sticker-fallback-text">Sticker embed failed${emoji ? ` ${esc(emoji)}` : ''}</div>
        </div>`;
    return `${mediaHtml}${metaHtml}${renderReactions(m.reactions || [])}`;
  }

  function renderBubbleBody(m, q, showTime) {
    const displayText = displayMessageText(m);
    const textHtml = displayText ? renderMessageText(displayText, q, messageBodyRanges(m)) : '';
    const quoteHtml = renderQuote(m.quote);
    const attachmentsHtml = renderAttachments(m.attachments || [], m);
    const reactionsHtml = renderReactions(m.reactions || []);
    const hasReactions = Boolean((m.reactions || []).length);
    const wasEdited = Boolean(m?.edited);
    const wasPinned = Boolean(m?.isPinnedTarget);
    const effectiveShowTime = showTime || hasReactions || wasEdited || wasPinned;
    const pinHtml = effectiveShowTime && wasPinned ? `<img class="msg-pin-icon" src="${NEW_PIN_ICON}" alt="Pinned" title="Pinned">` : '';
    const editedHtml = effectiveShowTime && wasEdited ? `<span class="msg-edited">Edited</span>` : '';
    const timeLabel = displayMessageTime(m);
    const timeHtml = effectiveShowTime && timeLabel ? `<span class="msg-time">${esc(timeLabel)}</span>` : '';
    const statusHtml = timeHtml ? renderMessageStatus(m) : '';
    const timeGroupHtml = (timeHtml || editedHtml || pinHtml) ? `<span class="msg-time-group">${pinHtml}${editedHtml}${timeHtml}${statusHtml}</span>` : '';

    if (isImageGalleryMessage(m)) {
      if (displayText) {
        const captionMetaHtml = timeGroupHtml || '';
        return `${attachmentsHtml}<div class="media-caption">${renderMessageText(displayText, q, messageBodyRanges(m))}${captionMetaHtml}</div>${reactionsHtml}`;
      }
      const mediaMetaHtml = timeGroupHtml ? `<div class="media-meta-overlay">${timeGroupHtml}</div>` : '';
      return `${attachmentsHtml}${mediaMetaHtml}${reactionsHtml}`;
    }

    const hasRichContent = Boolean(quoteHtml || attachmentsHtml);
    const prefersInlineTime = effectiveShowTime && timeGroupHtml && !hasRichContent && displayText && !displayText.includes('\\n') && displayText.length <= 38;
    const bodyText = prefersInlineTime ? `<div class="msg-inline">${textHtml}${timeGroupHtml}</div>` : textHtml;
    const metaHtml = effectiveShowTime && timeGroupHtml && !prefersInlineTime ? `<div class="msg-meta">${timeGroupHtml}</div>` : '';
    return `${quoteHtml}${attachmentsHtml}${bodyText}${metaHtml}${reactionsHtml}`;
  }

  function renderMessages(messages) {
    let lastDate = null;
    const q = state.search.trim();
    const out = [];
    for (let i = 0; i < messages.length; i++) {
      const m = messages[i];
      const currentDateLabel = displayMessageDate(m);
      if (currentDateLabel !== lastDate) {
        out.push(`<div class="date-sep">${esc(currentDateLabel || 'N/A')}</div>`);
        lastDate = currentDateLabel;
      }
      if (m.kind === 'profile_change') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'profile_change' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(renderProfileChangeStack(run, q));
        continue;
      }
      if (m.kind === 'pin_message') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'pin_message' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderPinMessageStack(run, q) : renderPinMessage(m, q));
        continue;
      }
      if (m.kind === 'start_chat') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'start_chat' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderStartChatStack(run, q) : renderStartChatMessage(m, q));
        continue;
      }
      if (m.kind === 'block_status') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'block_status' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderBlockStatusStack(run, q) : renderBlockStatusMessage(m, q));
        continue;
      }
      if (m.kind === 'message_request_accepted') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'message_request_accepted' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderMessageRequestAcceptedStack(run, q) : renderMessageRequestAcceptedMessage(m, q));
        continue;
      }
      if (m.kind === 'safety_verified') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'safety_verified' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderSafetyNumberStack(run, q) : renderSafetyNumberMessage(m, q));
        continue;
      }
      if (m.kind === 'autodelete') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'autodelete' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderAutodeleteStack(run, q) : renderAutodeleteMessage(m, q));
        continue;
      }
      if (m.kind === 'group_update') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'group_update' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderGroupUpdateStack(run, q) : renderGroupUpdateMessage(m, q));
        continue;
      }
      if (m.kind === 'group_creation') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'group_creation' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderGroupCreationStack(run, q) : renderGroupCreationMessage(m, q));
        continue;
      }
      if (m.kind === 'call') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'call' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderCallStack(run, q) : renderCallMessage(m, q));
        continue;
      }
      if (m.kind === 'deleted') {
        out.push(renderDeletedMessage(m, q));
        continue;
      }
      if (m.kind === 'sticker') {
        const cls = m.direction || 'directionless';
        const pos = groupPosition(messages, i);
        const gapClass = canGroupMessages(messages[i - 1], m) ? '' : ' group-gap';
        const reactionClass = (m.reactions || []).length ? ' has-reactions' : '';
        out.push(`<div class="msg-wrap ${esc(cls)} sticker-message${gapClass}${reactionClass}" ${msgAttrs(m)}><div class="sticker-shell group-${esc(pos)}">${renderStickerBody(m, shouldShowInlineTime(messages, i))}</div>${renderMessageActions(m)}</div>`);
        continue;
      }
      const cls = m.direction || 'directionless';
      const pos = groupPosition(messages, i);
      const gapClass = canGroupMessages(messages[i - 1], m) ? '' : ' group-gap';
      const reactionClass = (m.reactions || []).length ? ' has-reactions' : '';
      const mediaMessage = isImageGalleryMessage(m);
      const mediaOnly = isImageGalleryOnlyMessage(m);
      const contentClass = mediaMessage ? `media-shell group-${esc(pos)}` : `bubble group-${esc(pos)}`;
      const mediaClass = mediaMessage ? (mediaOnly ? ' media-only' : ' media-card') : '';
      out.push(`<div class="msg-wrap ${esc(cls)}${gapClass}${reactionClass}${mediaClass}" ${msgAttrs(m)}><div class="${contentClass}">${renderBubbleBody(m, q, shouldShowInlineTime(messages, i))}</div>${renderMessageActions(m)}</div>`);
    }
    return out.join('');
  }
  function msgAttrs(m, extra = '') {
    return `data-msg="${esc(m.id || '')}" data-ts="${Number(m.ts) || 0}" data-chat="${esc(m.chatId || '')}"${extra ? ' ' + extra : ''}`;
  }

  function isMessageActionable(m) {
    if (!m || !m.id || !m.chatId) return false;
    if ((m.kind || 'message') !== 'message') return false;
    const hasText = Boolean(displayMessageText(m).trim());
    const hasAttachments = Array.isArray(m.attachments) && m.attachments.length > 0;
    return hasText || hasAttachments;
  }

  function renderMessageActions(m) {
    if (!isMessageActionable(m)) return '';
    return `<div class="message-hover-actions" data-message-actions data-chat="${esc(m.chatId || '')}" data-msg="${esc(m.id || '')}">
      <button type="button" class="message-menu-trigger" data-action="message-menu" aria-label="Message options" title="Message options"><span class="message-menu-dots" aria-hidden="true"><span></span><span></span><span></span></span></button>
      <div class="message-menu" role="menu">
        <button type="button" class="message-menu-item" data-action="copy-message" role="menuitem"><img class="message-menu-icon" src="${CLIPBOARD_ICON}" alt="" aria-hidden="true"><span>Copy text</span></button>
        <button type="button" class="message-menu-item" data-action="message-info" role="menuitem"><img class="message-menu-icon" src="${INFORMATION_ICON}" alt="" aria-hidden="true"><span>Info</span></button>
      </div>
    </div>`;
  }

  function closeMessageMenus(except = null) {
    document.querySelectorAll('.message-hover-actions.open, .message-hover-actions:focus-within').forEach(menu => {
      if (except && menu === except) return;
      menu.classList.remove('open');
      menu.querySelectorAll('button, [tabindex]').forEach(el => {
        try { el.blur?.(); } catch (_) {}
      });
    });
  }

  function messageFromActionElement(el) {
    const carrier = el?.closest?.('[data-message-actions], .msg-wrap[data-msg]');
    const chatId = carrier?.getAttribute('data-chat') || carrier?.closest?.('.msg-wrap')?.getAttribute('data-chat') || state.selectedChatId;
    const msgId = carrier?.getAttribute('data-msg') || carrier?.closest?.('.msg-wrap')?.getAttribute('data-msg');
    if (!chatId || !msgId) return {chat: null, message: null, chatId: '', msgId: ''};
    return {chat: chatById(chatId), message: findMessageById(chatId, msgId), chatId, msgId};
  }

  function messageCopyText(m) {
    if (!m) return '';
    const text = displayMessageText(m).trim();
    const atts = Array.isArray(m.attachments) ? m.attachments : [];
    const fileLike = atts.filter(a => !['image', 'video', 'audio'].includes(String(a?.kind || '').toLowerCase()));
    if (fileLike.length) return fileLike.map(a => String(a?.filename || 'Attachment').trim()).filter(Boolean).join('\n');
    if (text) return text;
    if (atts.length) return atts.map(a => String(a?.filename || 'Attachment').trim()).filter(Boolean).join('\n');
    return String(m.text || m.callListText || m.kind || '').trim();
  }

  async function copyTextToClipboard(text) {
    const value = String(text || '');
    if (!value) return false;
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        return true;
      } catch (_) {}
    }
    const textarea = document.createElement('textarea');
    textarea.value = value;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.left = '-9999px';
    document.body.appendChild(textarea);
    textarea.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    textarea.remove();
    return ok;
  }

  function openAudioAttachment(src) {
    const url = String(src || '').trim();
    if (!url) return;
    const win = window.open(url, '_blank', 'noopener');
    if (win) win.focus?.();
  }

  function bindMessageActionControls(scope) {
    if (!scope) return;
    scope.querySelectorAll('[data-action="message-menu"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const menu = btn.closest('[data-message-actions]');
      if (!menu) return;
      const open = menu.classList.contains('open');
      closeMessageMenus(menu);
      menu.classList.toggle('open', !open);
    }));
    scope.querySelectorAll('[data-action="copy-message"]').forEach(btn => btn.addEventListener('click', async event => {
      event.preventDefault();
      event.stopPropagation();
      const {message} = messageFromActionElement(btn);
      const actions = btn.closest('[data-message-actions]');
      closeMessageMenus();
      if (actions) {
        actions.classList.remove('open');
        actions.querySelectorAll('button, [tabindex]').forEach(el => {
          try { el.blur?.(); } catch (_) {}
        });
      }
      await copyTextToClipboard(messageCopyText(message));
    }));
    scope.querySelectorAll('[data-action="message-info"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const {chatId, msgId} = messageFromActionElement(btn);
      closeMessageMenus();
      openMessageInfoPanel(chatId, msgId);
    }));
    scope.querySelectorAll('[data-action="open-audio"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openAudioAttachment(btn.getAttribute('data-audio-src'));
    }));
    if (!messageGlobalClickBound) {
      document.addEventListener('click', event => {
        if (event.target?.closest?.('[data-message-actions]')) return;
        closeMessageMenus();
      });
      messageGlobalClickBound = true;
    }
  }

  function messageInfoStatusTitle(m) {
    if ((m?.direction || '') === 'incoming') return 'From';
    if (m?.sendStatus === 'read') return 'Read by';
    if (m?.sendStatus === 'delivered') return 'Delivered to';
    return 'Sent to';
  }

  function messageInfoStatusIcons(m) {
    if ((m?.direction || '') !== 'outgoing') return '';
    const status = m?.sendStatus || 'sent';
    const icon = renderStatusIcon(status, '');
    return icon ? icon.replace('class=""', 'class="message-info-status-icon"') : '';
  }

  function messageInfoParticipant(chat, m) {
    if ((m?.direction || '') === 'outgoing' && chat?.isNoteToSelf) {
      const owner = data.ownerProfile || {};
      return {
        title: owner.title || chat.title || 'You',
        subtitle: owner.subtitle || owner.phoneNumber || owner.username || 'Signal account',
        avatar: renderAvatar({
          title: owner.title || chat.title || 'You',
          avatar: owner.avatar || chat.avatar,
          avatarImage: chat.avatarImage,
          avatarBg: owner.avatarBg || chat.avatarBg,
          avatarFg: owner.avatarFg || chat.avatarFg,
        }),
      };
    }
    return {
      title: chat?.title || 'Unknown',
      subtitle: chat?.profileMeta?.phoneNumber || chat?.profileMeta?.username || chat?.profileMeta?.accountType || (chat?.isGroup ? 'Signal group chat' : 'Signal contact'),
      avatar: renderAvatar(chat || {}),
    };
  }

  function messageInfoPrimaryRows(m) {
    const rows = [];
    const dateLabel = displayMessageDate(m);
    const timeLabel = displayMessageTime(m) || 'N/A';
    if ((m?.direction || '') === 'incoming') rows.push(['Received', `${dateLabel || 'N/A'} · ${timeLabel}`]);
    else rows.push(['Sent', `${dateLabel || 'N/A'} · ${timeLabel}`]);
    if (m?.autodeleteDurationMs) rows.push(['Disappears in', `${m.autodeleteDurationMs} ms`]);
    return rows;
  }

  function meaningfulInfoValue(value) {
    const s = String(value ?? '').trim();
    return Boolean(s && s !== '0' && s !== 'false' && s !== '[]' && s !== '{}');
  }

  function fileExtension(filename) {
    const name = String(filename || '').trim();
    const m = name.match(/\.([^.\\/]+)$/);
    return m ? m[1].toUpperCase() : '';
  }

  function mediaProbeAttrs(kind, src, probe) {
    if (!src) return '';
    return `data-media-probe="${esc(probe)}" data-kind="${esc(kind || '')}" data-src="${esc(src)}"`;
  }

  function messageInfoAttachmentRows(m) {
    const atts = Array.isArray(m?.attachments) ? m.attachments : [];
    const rows = [];
    atts.forEach((a, index) => {
      const prefix = atts.length === 1 ? 'Attachment' : `Attachment ${index + 1}`;
      const kind = String(a?.kind || 'file').toLowerCase();
      const src = attachmentSrc(a);
      const ext = fileExtension(a?.filename);
      rows.push([`${prefix} name`, a?.filename || 'Attachment']);
      rows.push([`${prefix} type`, [kind || 'file', ext].filter(Boolean).join(' · ')]);
      rows.push([`${prefix} MIME`, a?.mime || '']);
      rows.push([`${prefix} size`, fileMeta(a, false)]);
      if ((kind === 'image' || kind === 'video') && src && !a?.broken) rows.push([`${prefix} dimensions`, 'Loading…', mediaProbeAttrs(kind, src, 'dimensions')]);
      if ((kind === 'video' || kind === 'audio') && src && !a?.broken) rows.push([`${prefix} duration`, 'Loading…', mediaProbeAttrs(kind, src, 'duration')]);
      rows.push([`${prefix} resolved`, a?.broken ? 'No' : 'Yes']);
    });
    return rows;
  }

  function messageInfoMetadataRows(chat, m) {
    const rows = [];
    const add = (key, value, attrs = '') => {
      if (meaningfulInfoValue(value)) rows.push([key, value, attrs]);
    };
    const reactions = Array.isArray(m?.reactions) && m.reactions.length ? m.reactions.map(r => `${r.emoji || ''}${r.author ? ` by ${r.author}` : ''}`).join(', ') : '';
    const receiptDetails = Array.isArray(m?.sendStatusDetails) && m.sendStatusDetails.length ? JSON.stringify(m.sendStatusDetails) : '';
    const timestampMeta = m?.timestampMeta && Object.keys(m.timestampMeta || {}).length ? JSON.stringify(m.timestampMeta) : '';
    add('Message ID', m?.id);
    add('Chat ID', m?.chatId);
    add('Chat title', chat?.title);
    add('Export line', m?.line);
    if ((m?.kind || 'message') !== 'message') add('Kind', m?.kind);
    add('Direction', m?.direction);
    add('Author ID', m?.authorId);
    add('Author name', m?.authorName);
    add('Send status', m?.sendStatus);
    add('Receipt details', receiptDetails);
    add('Timestamp metadata', timestampMeta);
    add('Unix timestamp', m?.ts);
    add('Date label', displayMessageDate(m));
    add('Time label', displayMessageTime(m));
    if (m?.edited) {
      add('Edited', 'Yes');
      add('Edit target timestamp', m?.editTargetTs);
      add('Edit timestamp', m?.editTimestamp);
    }
    add('Quote target timestamp', m?.quote?.targetTs);
    add('Reactions', reactions);
    if (Array.isArray(m?.attachments) && m.attachments.length) add('Attachment count', m.attachments.length);
    messageInfoAttachmentRows(m).forEach(row => {
      const [key, value, attrs] = row;
      add(key, value, attrs || '');
    });
    return rows;
  }

  function previousEditHistoryEntries(m) {
    const currentText = displayMessageText(m).trim();
    const currentTs = Number(m?.ts || 0);
    const currentEditTs = Number(m?.editTimestamp || 0);
    const entries = Array.isArray(m?.editHistory) ? m.editHistory : [];
    const out = [];
    const seen = new Set();
    entries.forEach((entry, index) => {
      const text = String(entry?.text || '').trim();
      const ts = Number(entry?.ts || 0);
      const attachments = Array.isArray(entry?.attachments) ? entry.attachments : [];
      if (!text && !attachments.length) return;
      if (text === currentText && (ts === currentTs || ts === currentEditTs)) return;
      const key = `${text}\n${ts}`;
      if (seen.has(key)) return;
      seen.add(key);
      out.push({...entry, text, ts, attachments, bodyRanges: messageBodyRanges(entry), _order: index});
    });
    return out.sort((a, b) => (Number(b.ts || 0) - Number(a.ts || 0)) || (Number(b._order || 0) - Number(a._order || 0)));
  }

  function hasEditHistoryButton(m) {
    return Boolean(m?.edited);
  }

  function renderMessageInfoPreview(m) {
    const cls = m?.direction || 'directionless';
    const isMedia = isImageGalleryMessage(m);
    const contentClass = isMedia ? 'media-shell' : 'bubble';
    return `<section class="message-info-preview-section"><div class="message-info-preview-wrap ${esc(cls)}"><div class="${contentClass}">${renderBubbleBody(m, '', true)}</div></div></section>`;
  }

  function renderEditHistoryButton(m) {
    if (!hasEditHistoryButton(m)) return '';
    return `<div class="message-info-edit-action-wrap"><button type="button" class="message-info-edit-action" data-action="view-edit-history"><img src="${EDIT_HISTORY_ICON}" alt="" aria-hidden="true"><span>View edit history</span></button></div>`;
  }

  function renderInfoMetaRows(rows) {
    if (!rows.length) return '<div class="message-info-meta-row"><div class="message-info-meta-key">Metadata</div><div class="message-info-meta-value">No extra metadata</div></div>';
    return rows.map(([key, value, attrs]) => `<div class="message-info-meta-row"><div class="message-info-meta-key">${esc(key)}</div><div class="message-info-meta-value"${attrs ? ` ${attrs}` : ''}>${esc(value)}</div></div>`).join('');
  }

  function renderMessageInfoPanel(chat, m) {
    const title = messageInfoStatusTitle(m);
    const participant = messageInfoParticipant(chat, m);
    const primaryRows = messageInfoPrimaryRows(m);
    const metadataRows = messageInfoMetadataRows(chat, m);
    return `<div class="profile-panel-backdrop" data-message-info-close></div>
      <aside class="profile-panel message-info-panel" role="dialog" aria-modal="true" aria-label="Message info">
        <button type="button" class="profile-back" data-message-info-close aria-label="Back">${profileSvg('back')}</button>
        <div class="profile-panel-scroll">
          ${renderMessageInfoPreview(m)}
          <section class="message-info-status-block">
            ${primaryRows.map(([key, value]) => `<div class="message-info-status-row"><div class="message-info-status-key">${esc(key)}</div><div class="message-info-status-value">${esc(value)}</div></div>`).join('')}
          </section>
          ${renderEditHistoryButton(m)}
          <div class="message-info-receipt-head"><div class="message-info-receipt-title">${esc(title)}</div><div class="message-info-receipt-icons">${messageInfoStatusIcons(m)}</div></div>
          <div class="message-info-person-row">
            ${participant.avatar}
            <div class="message-info-person-main"><div class="message-info-person-title">${esc(participant.title)}</div><div class="message-info-person-subtitle">${esc(participant.subtitle)}</div></div>
            <div class="message-info-person-time">${esc(displayMessageTime(m))}</div>
          </div>
          <section class="message-info-meta-section">
            <h3 class="message-info-meta-heading">Message metadata</h3>
            <div class="message-info-meta-table">${renderInfoMetaRows(metadataRows)}</div>
          </section>
        </div>
      </aside>`;
  }

  function editHistoryBubbleMessage(entry, baseMessage, forceEdited = false) {
    const ts = Number(entry?.ts || 0);
    return {
      ...baseMessage,
      id: `${baseMessage?.id || 'message'}-edit-${ts || Math.random()}`,
      text: String(entry?.text || ''),
      attachments: Array.isArray(entry?.attachments) ? entry.attachments : [],
      bodyRanges: Array.isArray(entry?.bodyRanges) ? entry.bodyRanges : [],
      quote: null,
      reactions: [],
      time: entry?.time || (ts ? formatTimestampTime(ts) : ''),
      date: entry?.date || (ts ? formatTimestampDate(ts) : ''),
      edited: Boolean(forceEdited),
    };
  }

  function formatTimestampTime(ts) {
    return formatInTimeZone(ts, {hour: 'numeric', minute: '2-digit'}, '');
  }

  function formatTimestampDate(ts) {
    return formatInTimeZone(ts, {weekday: 'short', month: 'short', day: 'numeric'}, '');
  }

  function renderEditHistoryModal(m) {
    const history = previousEditHistoryEntries(m);
    const currentTs = Number(m?.editTimestamp || m?.ts || 0);
    const current = editHistoryBubbleMessage({text: displayMessageText(m), bodyRanges: messageBodyRanges(m), attachments: m?.attachments || [], ts: currentTs, time: currentTs ? formatTimestampTime(currentTs) : m?.time, date: currentTs ? formatTimestampDate(currentTs) : m?.date}, m, true);
    const currentClass = isImageGalleryMessage(current) ? 'media-shell' : 'bubble';
    const list = history.length
      ? history.map(entry => {
          const oldMsg = editHistoryBubbleMessage(entry, m, false);
          const cls = isImageGalleryMessage(oldMsg) ? 'media-shell' : 'bubble';
          return `<div class="${cls}">${renderBubbleBody(oldMsg, '', true)}</div>`;
        }).join('')
      : '<div class="edit-history-empty">No previous message body was exported.</div>';
    return `<div class="edit-history-layer" data-edit-history-close>
      <section class="edit-history-card" role="dialog" aria-modal="true" aria-label="Edit history" data-edit-history-card>
        <button type="button" class="edit-history-close" data-edit-history-close aria-label="Close">×</button>
        <div class="edit-history-scroll">
          <div class="edit-history-date">${esc(m?.date || 'Today')}</div>
          <div class="edit-history-preview"><div class="${currentClass}">${renderBubbleBody(current, '', true)}</div></div>
          <div class="edit-history-divider"></div>
          <h3 class="edit-history-title">Edit history</h3>
          <div class="edit-history-list">${list}</div>
        </div>
      </section>
    </div>`;
  }

  function openEditHistoryModal(m) {
    const panel = document.querySelector('#messageInfoPanelLayer .message-info-panel');
    if (!panel || !m) return;
    const existing = panel.querySelector('.edit-history-layer');
    if (existing) existing.remove();
    panel.insertAdjacentHTML('beforeend', renderEditHistoryModal(m));
    const layer = panel.querySelector('.edit-history-layer');
    if (!layer) return;
    layer.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      layer.remove();
    });
    bindMessageActionControls(layer);
  }

  function setupMessageInfoMediaMetadata(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll('[data-media-probe]').forEach(cell => {
      const src = cell.getAttribute('data-src') || '';
      const kind = cell.getAttribute('data-kind') || '';
      const probe = cell.getAttribute('data-media-probe') || '';
      if (!src) return;
      const fail = () => { cell.textContent = 'Unavailable'; };
      if (probe === 'dimensions' && kind === 'image') {
        const img = new Image();
        img.onload = () => { cell.textContent = img.naturalWidth && img.naturalHeight ? `${img.naturalWidth} × ${img.naturalHeight} px` : 'Unavailable'; };
        img.onerror = fail;
        img.src = src;
        return;
      }
      if (probe === 'dimensions' && kind === 'video') {
        const video = document.createElement('video');
        video.preload = 'metadata';
        video.onloadedmetadata = () => { cell.textContent = video.videoWidth && video.videoHeight ? `${video.videoWidth} × ${video.videoHeight} px` : 'Unavailable'; };
        video.onerror = fail;
        video.src = src;
        return;
      }
      if (probe === 'duration' && (kind === 'video' || kind === 'audio')) {
        const media = document.createElement(kind === 'audio' ? 'audio' : 'video');
        media.preload = 'metadata';
        media.onloadedmetadata = () => { cell.textContent = Number.isFinite(media.duration) && media.duration > 0 ? formatDuration(media.duration) : 'Unavailable'; };
        media.onerror = fail;
        media.src = src;
      }
    });
  }

  function closeMessageInfoPanel() {
    const layer = document.getElementById('messageInfoPanelLayer');
    if (!layer) return;
    layer.classList.remove('open');
    if (messageInfoKeydownHandler) {
      document.removeEventListener('keydown', messageInfoKeydownHandler);
      messageInfoKeydownHandler = null;
    }
    window.setTimeout(() => layer.remove(), 360);
  }

  function openMessageInfoPanel(chatId, msgId) {
    const chat = chatById(chatId);
    const message = findMessageById(chatId, msgId);
    const main = document.getElementById('mainPane');
    if (!chat || !message || !main || !isMessageActionable(message)) return;
    closeProfilePanel();
    const existing = document.getElementById('messageInfoPanelLayer');
    if (existing) existing.remove();
    main.insertAdjacentHTML('beforeend', `<div class="profile-panel-layer message-info-layer" id="messageInfoPanelLayer">${renderMessageInfoPanel(chat, message)}</div>`);
    const layer = document.getElementById('messageInfoPanelLayer');
    if (!layer) return;
    layer.querySelectorAll('[data-message-info-close]').forEach(el => el.addEventListener('click', closeMessageInfoPanel));
    layer.querySelectorAll('[data-action="view-edit-history"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openEditHistoryModal(message);
    }));
    bindMessageActionControls(layer);
    setupMessageInfoMediaMetadata(layer);
    messageInfoKeydownHandler = event => {
      if (event.key === 'Escape') {
        const editLayer = layer.querySelector('.edit-history-layer');
        if (editLayer) editLayer.remove();
        else closeMessageInfoPanel();
      }
    };
    document.addEventListener('keydown', messageInfoKeydownHandler);
    requestAnimationFrame(() => layer.classList.add('open'));
  }
  function renderProfileChangeMessage(m, q) {
    const safetyText = m.profileChangeSafetyText || 'Safety Number has changed';
    const nameText = m.profileChangeNameText || `${m.profileChangePreviousName || 'This contact'} changed their profile name${m.profileChangeNewName ? ` to :${m.profileChangeNewName}` : ''}`;
    return `<div class="msg-wrap profile-change event-target" ${msgAttrs(m)}>
      <div class="profile-change-card">
        <div class="event-line profile-change-safety-line"><img class="event-icon" src="${SAFETY_NUMBER_VERIFIED_ICON}" alt="" aria-hidden="true"><span>${highlight(safetyText, q)}</span></div>
        <div class="event-line profile-change-name-line"><img class="event-icon" src="${PERSON_ICON}" alt="" aria-hidden="true"><span>${highlight(nameText, q)}</span></div>
      </div>
      ${renderMessageActions(m)}
    </div>`;
  }
  function renderProfileChangeStack(run, q) {
    const count = run.length * 2;
    return `<details open class="event-stack chat-update-stack">${renderEventStackSummary(MESSAGE_REQUEST_ACCEPTED_ICON, `${count} chat update${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderProfileChangeMessage(m, q)).join('')}</div></details>`;
  }
  function renderPinMessage(m, q) {
    const targetTs = Number(m.pinTargetTs || 0);
    const targetAttrs = targetTs ? `data-target-ts="${targetTs}" data-chat="${esc(m.chatId || '')}"` : 'disabled';
    return `<div class="msg-wrap pin-message event-target" ${msgAttrs(m)}>
      <div class="pin-card">
        <div class="event-line pin-line"><img class="event-icon" src="${NEW_PIN_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You pinned a message', q)}</span></div>
        <button type="button" class="pin-jump" ${targetAttrs}>Go to message</button>
      </div>
      ${renderMessageActions(m)}
    </div>`;
  }
  function renderPinMessageStack(run, q) {
    const count = run.length;
    return `<details class="event-stack pin-stack">${renderEventStackSummary(NEW_PIN_ICON, `${count} pinned message event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderPinMessage(m, q)).join('')}</div></details>`;
  }
  function renderStartChatMessage(m, q) {
    return `<div class="msg-wrap start-chat event-target" ${msgAttrs(m)}><div class="event-line start-chat-line"><img class="event-icon" src="${START_CHAT_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You started this chat', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderStartChatStack(run, q) {
    const count = run.length;
    return `<details class="event-stack start-chat-stack">${renderEventStackSummary(MESSAGE_REQUEST_ACCEPTED_ICON, `${count} start chat event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderStartChatMessage(m, q)).join('')}</div></details>`;
  }
  function renderBlockStatusMessage(m, q) {
    const blocked = Boolean(m.blockStatusBlocked);
    const icon = blocked ? BLOCKED_ICON : UNBLOCKED_ICON;
    const fallback = blocked ? 'You blocked this person' : 'You unblocked this person';
    return `<div class="msg-wrap block-status event-target" ${msgAttrs(m)}><div class="event-line block-status-line"><img class="event-icon" src="${icon}" alt="" aria-hidden="true"><span>${highlight(m.text || fallback, q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderBlockStatusStack(run, q) {
    const count = run.length;
    return `<details class="event-stack block-status-stack">${renderEventStackSummary(BLOCKED_ICON, `${count} block event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderBlockStatusMessage(m, q)).join('')}</div></details>`;
  }
  function renderMessageRequestAcceptedMessage(m, q) {
    return `<div class="msg-wrap message-request event-target" ${msgAttrs(m)}><div class="event-line message-request-line"><img class="event-icon" src="${MESSAGE_REQUEST_ACCEPTED_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You accepted this contact\'s message request', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderMessageRequestAcceptedStack(run, q) {
    const count = run.length;
    return `<details class="event-stack message-request-stack">${renderEventStackSummary(MESSAGE_REQUEST_ACCEPTED_ICON, `${count} message request event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderMessageRequestAcceptedMessage(m, q)).join('')}</div></details>`;
  }
  function renderSafetyNumberMessage(m, q) {
    return `<div class="msg-wrap safety event-target" ${msgAttrs(m)}><div class="event-line safety-line"><img class="event-icon" src="${SAFETY_NUMBER_VERIFIED_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You marked your Safety Number as verified', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderSafetyNumberStack(run, q) {
    const count = run.length;
    return `<details class="event-stack safety-stack">${renderEventStackSummary(SAFETY_NUMBER_VERIFIED_ICON, `${count} safety number event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderSafetyNumberMessage(m, q)).join('')}</div></details>`;
  }
  function renderAutodeleteMessage(m, q) {
    const icon = m.autodeleteEnabled ? AUTODELETE_TIMER_ICONS.on : AUTODELETE_TIMER_ICONS.off;
    return `<div class="msg-wrap autodelete event-target" ${msgAttrs(m)}><div class="event-line autodelete-line"><img class="event-icon" src="${icon}" alt="" aria-hidden="true"><span>${highlight(m.text || 'Disappearing message timer changed', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderAutodeleteStack(run, q) {
    const count = run.length;
    return `<details class="event-stack autodelete-stack">${renderEventStackSummary(AUTODELETE_TIMER_ICONS.on, `${count} disappearing message event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderAutodeleteMessage(m, q)).join('')}</div></details>`;
  }
  function groupUpdateIconSrc(m) {
    const file = String(m?.groupUpdateIcon || '').trim();
    if (!/^[a-z0-9._-]+\.png$/i.test(file)) return GROUP_UPDATE_DEFAULT_ICON;
    return iconAsset(file);
  }
  function groupUpdateLinkedText(m, q) {
    let text = String(m?.text || 'Group update');
    const links = [
      {name: String(m?.groupUpdateActor || '').trim(), chatId: String(m?.groupUpdateActorChatId || '').trim()},
      {name: String(m?.groupUpdateTarget || '').trim(), chatId: String(m?.groupUpdateTargetChatId || '').trim()},
    ].filter(x => x.name && x.chatId && x.name !== 'You' && x.name !== 'you');
    if (!links.length) return highlight(text, q);
    const tokenMap = new Map();
    links.sort((a, b) => b.name.length - a.name.length).forEach((link, index) => {
      const escapedName = link.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const re = new RegExp(`\\b${escapedName}\\b`, 'g');
      text = text.replace(re, match => {
        const token = `__GROUP_LINK_${index}_${tokenMap.size}__`;
        tokenMap.set(token, `<button type="button" class="group-update-contact-link" data-open-chat="${esc(link.chatId)}">${esc(match)}</button>`);
        return token;
      });
    });
    let html = highlight(text, q);
    tokenMap.forEach((value, token) => { html = html.replaceAll(esc(token), value).replaceAll(token, value); });
    return html;
  }

  function renderGroupUpdateMessage(m, q) {
    const desc = String(m.groupUpdateDescription || '').trim();
    const descButton = desc ? `<button type="button" class="group-description-view" data-description-open data-description="${esc(desc)}" title="${esc(desc)}" aria-label="View group description">View</button>` : '';
    return `<div class="msg-wrap group-update event-target" ${msgAttrs(m)}><div class="group-update-card"><div class="event-line group-update-line"><img class="event-icon" src="${groupUpdateIconSrc(m)}" alt="" aria-hidden="true"><span>${groupUpdateLinkedText(m, q)}</span></div>${descButton}</div>${renderMessageActions(m)}</div>`;
  }
  function renderGroupUpdateStack(run, q) {
    const count = run.length;
    return `<details open class="event-stack group-update-stack">${renderEventStackSummary(GROUP_UPDATE_SUMMARY_ICON, `${count} group update${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderGroupUpdateMessage(m, q)).join('')}</div></details>`;
  }
  function renderGroupCreationMessage(m, q) {
    return `<div class="msg-wrap group-creation event-target" ${msgAttrs(m)}><div class="event-line group-creation-line"><span class="event-inline-svg" aria-hidden="true">${profileSvg('group')}</span><span>${highlight(m.text || 'Group created', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderGroupCreationStack(run, q) {
    const count = run.length;
    return `<details class="event-stack group-creation-stack">${renderEventStackSummary(GROUP_UPDATE_SUMMARY_ICON, `${count} group creation event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderGroupCreationMessage(m, q)).join('')}</div></details>`;
  }
  function renderDeletedMessage(m, q) {
    const cls = m.direction || 'directionless';
    const timeLabel = displayMessageTime(m);
    const timeHtml = timeLabel ? `<span class="deleted-time">${esc(timeLabel)}</span>` : '';
    return `<div class="msg-wrap deleted ${esc(cls)} event-target" ${msgAttrs(m)}><div class="deleted-bubble"><img class="deleted-icon" src="${CIRCLED_X_ICON}" alt="" aria-hidden="true"><span class="deleted-text">${highlight(m.text || 'You deleted this message', q)}</span>${timeHtml}</div>${renderMessageActions(m)}</div>`;
  }

  function renderCallMessage(m, q) {
    const tone = m.callAccepted ? 'call-ok' : 'call-failed';
    const icon = m.callAccepted ? PHONE_ICON_HOLLOW : RED_PHONE_ICON_HOLLOW;
    return `<div class="msg-wrap call event-target" ${msgAttrs(m)}><div class="call-line ${tone}"><img class="call-event-icon" src="${icon}" alt="" aria-hidden="true"><span>${highlight(m.text || 'Call', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderCallStack(run, q) {
    const count = run.length;
    return `<details class="call-stack">${renderEventStackSummary(PHONE_ICON_HOLLOW, `${count} call event${count === 1 ? '' : 's'}`)}<div class="call-stack-items">${run.map(m => renderCallMessage(m, q)).join('')}</div></details>`;
  }
  function quotePreview(text) {
    const raw = String(text || '').replace(/\r\n?/g, '\n').trim();
    if (!raw) return { text: '', more: false };
    const lines = raw.split('\n');
    let firstIndex = 0;
    while (firstIndex < lines.length && !lines[firstIndex].trim()) firstIndex += 1;
    const firstLine = (lines[firstIndex] || '').trimEnd();
    const laterText = lines.slice(firstIndex + 1).join('\n').trim();
    const maxChars = 120;
    const tooLong = firstLine.length > maxChars;
    const previewText = tooLong ? firstLine.slice(0, maxChars).trimEnd() : firstLine;
    return { text: previewText, more: Boolean(laterText || tooLong) };
  }

  function renderQuote(q) {
    if (!q) return '';
    const targetTs = Number(q.targetTs || 0);
    const targetAttrs = targetTs ? ` data-target-ts="${targetTs}" title="Go to message"` : '';
    const preview = quotePreview(q.text || '');
    return `<div class="quote"${targetAttrs}>${q.author ? `<div class="quote-author">${esc(q.author)}</div>` : ''}<div class="quote-text">${esc(preview.text)}</div>${preview.more ? '<div class="quote-more">...</div>' : ''}</div>`;
  }
  function renderReactions(reactions) {
    if (!reactions.length) return '';
    return `<div class="reactions" aria-label="Reactions">${reactions.map(r => `<span class="reaction" title="${esc(r.author || '')}">${esc(r.emoji || '')}</span>`).join('')}</div>`;
  }
  function humanFileSize(size) {
    const n = Number(size);
    if (!Number.isFinite(n) || n < 0) return '';
    if (n < 1024) return `${new Intl.NumberFormat().format(Math.round(n))} B`;
    const units = ['kB', 'MB', 'GB', 'TB'];
    let value = n / 1024;
    for (let i = 0; i < units.length; i++) {
      const isLast = i === units.length - 1;
      if (value < 1024 || isLast) {
        const rounded = value >= 10 ? Math.round(value) : Math.round(value * 10) / 10;
        return `${new Intl.NumberFormat(undefined, {maximumFractionDigits: value >= 10 ? 0 : 1}).format(rounded)} ${units[i]}`;
      }
      value /= 1024;
    }
    return '';
  }

  function fileMeta(a, compact = false) {
    const bits = [];
    const size = humanFileSize(a?.size);
    if (compact) {
      if (size) bits.push(size);
      else if (a?.mime) bits.push(a.mime);
    } else {
      if (a?.mime) bits.push(a.mime);
      if (size) bits.push(size);
      if (a?.size != null) bits.push(`${new Intl.NumberFormat().format(Number(a.size) || 0)} bytes`);
    }
    if (a?.broken) bits.push('not resolved');
    return bits.join(' · ');
  }

  function renderImageGallery(imageAtts, allAtts, message) {
    const total = imageAtts.length;
    const visible = imageAtts.slice(0, Math.min(total, 5));
    const countClass = total >= 6 ? 'media-count-more' : `media-count-${Math.min(total, 5)}`;
    const extra = total > 5 ? total - 5 : 0;
    const msgId = String(message?.id || '');
    const chatId = String(message?.chatId || '');
    const hasVideo = imageAtts.some(a => a?.kind === 'video');
    return `<div class="media-gallery ${countClass}${hasVideo ? ' media-has-video' : ''}" data-gallery-total="${total}">${visible.map((a, i) => {
      const src = attachmentSrc(a);
      const overlay = extra && i === 4 ? `<span class="media-more-overlay">+${extra}</span>` : '';
      const isVideo = a?.kind === 'video';
      const inner = isVideo
        ? `<video muted playsinline preload="metadata" src="${esc(src)}"></video><span class="video-play-overlay" aria-hidden="true"></span>`
        : `<img loading="lazy" src="${esc(src)}" alt="${esc(a.filename || `image ${i + 1}`)}">`;
      const label = isVideo ? `Open video ${i + 1} of ${total}` : `Open image ${i + 1} of ${total}`;
      return `<button type="button" class="media-tile ${isVideo ? 'is-video' : 'is-image'}" data-gallery-chat="${esc(chatId)}" data-gallery-msg="${esc(msgId)}" data-gallery-index="${i}" aria-label="${esc(label)}"${attachmentAspectStyle(a)}>${inner}${overlay}</button>`;
    }).join('')}</div>`;
  }

  function renderAudioAttachment(a) {
    const src = attachmentSrc(a);
    const disabled = !src || a?.broken;
    const attrs = disabled ? 'disabled aria-disabled="true"' : `data-action="open-audio" data-audio-src="${esc(src)}"`;
    const title = esc(a?.filename || 'Audio attachment');
    return `<div class="audio-card ${disabled ? 'is-broken' : ''}" title="${title}">
      <button type="button" class="audio-open audio-play" ${attrs} aria-label="Open audio attachment"></button>
      <button type="button" class="audio-open audio-wave" ${attrs} aria-label="Open audio attachment"><img src="${AUDIO_ATTACHMENT_IMAGE}" alt=""></button>
    </div>`;
  }

  function renderFileAttachment(a) {
    const src = attachmentSrc(a);
    if (a?.kind === 'video' && src && !a?.broken) return `<div class="attachment"><video controls preload="metadata" src="${esc(src)}"></video></div>`;
    if (a?.kind === 'audio') return renderAudioAttachment(a);
    const filename = esc(a?.filename || 'Attachment');
    const meta = esc(fileMeta(a, true));
    const inner = `<span class="file-icon-box"><img src="${ATTACHMENT_FILE_ICON}" alt="" aria-hidden="true"></span><span class="file-copy"><span class="file-title">${filename}</span><span class="file-meta">${meta}</span></span>`;
    if (!src || a?.broken) return `<div class="file-card is-broken">${inner}</div>`;
    return `<a class="file-card" href="${esc(src)}" target="_blank" rel="noopener">${inner}</a>`;
  }

  function renderAttachments(atts, message = null) {
    if (!atts.length) return '';
    const media = previewableMediaAttachments(atts);
    const nonMedia = atts.filter(a => !isPreviewableMediaAttachment(a));
    const pieces = [];
    if (media.length) pieces.push(renderImageGallery(media, atts, message || {}));
    pieces.push(...nonMedia.map(renderFileAttachment));
    const galleryClass = media.length && !nonMedia.length ? ' attachment-gallery-wrap' : '';
    return `<div class="attachments${galleryClass}">${pieces.join('')}</div>`;
  }

  function findMessageById(chatId, msgId) {
    const msgs = messagesFor(chatId);
    return msgs.find(m => String(m.id || '') === String(msgId || '')) || null;
  }

  function openMediaPreview(chatId, msgId, startIndex = 0) {
    const msg = findMessageById(chatId, msgId);
    const media = previewableMediaAttachments(msg?.attachments || []);
    if (!media.length) return;
    let index = Math.max(0, Math.min(Number(startIndex) || 0, media.length - 1));

    const existing = document.querySelector('.media-preview-dialog');
    if (existing) existing.remove();

    const dialog = document.createElement('dialog');
    dialog.className = 'media-preview-dialog';
    dialog.innerHTML = `<div class="media-preview-frame">
      <button type="button" class="media-preview-close" aria-label="Close preview">×</button>
      <button type="button" class="media-preview-nav media-preview-prev" aria-label="Previous attachment">‹</button>
      <div class="media-preview-slot"></div>
      <button type="button" class="media-preview-nav media-preview-next" aria-label="Next attachment">›</button>
      <div class="media-preview-thumbs-wrap"><div class="media-preview-thumbs"></div></div>
      <div class="media-preview-caption"></div>
    </div>`;
    document.body.appendChild(dialog);

    const frame = dialog.querySelector('.media-preview-frame');
    const slot = dialog.querySelector('.media-preview-slot');
    const caption = dialog.querySelector('.media-preview-caption');
    const prev = dialog.querySelector('.media-preview-prev');
    const next = dialog.querySelector('.media-preview-next');
    const close = dialog.querySelector('.media-preview-close');
    const thumbsWrap = dialog.querySelector('.media-preview-thumbs-wrap');
    const thumbs = dialog.querySelector('.media-preview-thumbs');

    function renderPreviewAttachment(a) {
      const src = attachmentSrc(a);
      const style = previewAspectStyle(a);
      if (a.kind === 'video') {
        return `<div class="media-preview-content-box"${style}><video class="media-preview-video" controls autoplay playsinline src="${esc(src)}"></video></div>`;
      }
      return `<div class="media-preview-content-box"${style}><img class="media-preview-img" src="${esc(src)}" alt="${esc(a.filename || 'image')}"></div>`;
    }
    function renderPreviewThumb(a, i) {
      const src = attachmentSrc(a);
      const label = a.kind === 'video' ? `Open video ${i + 1} of ${media.length}` : `Open image ${i + 1} of ${media.length}`;
      const inner = a.kind === 'video'
        ? `<video muted preload="metadata" src="${esc(src)}"></video><span class="video-play-overlay small" aria-hidden="true"></span>`
        : `<img loading="lazy" src="${esc(src)}" alt="">`;
      return `<button type="button" class="media-preview-thumb ${a.kind === 'video' ? 'is-video' : ''}" data-preview-index="${i}" aria-label="${esc(label)}">${inner}</button>`;
    }
    function updateThumbs() {
      if (!thumbs || !thumbsWrap) return;
      thumbsWrap.hidden = media.length <= 1;
      if (media.length <= 1) return;
      thumbs.querySelectorAll('.media-preview-thumb').forEach((btn, i) => {
        btn.classList.toggle('is-active', i === index);
        btn.setAttribute('aria-current', i === index ? 'true' : 'false');
      });
      const thumbSize = 46;
      const gap = 8;
      const selectedCenter = (index * (thumbSize + gap)) + (thumbSize / 2);
      thumbs.style.transform = `translateX(calc(50vw - ${selectedCenter}px))`;
    }
    if (thumbs) {
      thumbs.innerHTML = media.map(renderPreviewThumb).join('');
      thumbs.addEventListener('click', event => {
        const btn = event.target.closest('.media-preview-thumb');
        if (!btn) return;
        event.preventDefault();
        event.stopPropagation();
        index = Math.max(0, Math.min(Number(btn.dataset.previewIndex || 0), media.length - 1));
        update();
      });
    }
    function update() {
      const current = media[index];
      slot.innerHTML = renderPreviewAttachment(current);
      caption.textContent = media.length > 1 ? `${index + 1} / ${media.length}${current.filename ? ` · ${current.filename}` : ''}` : (current.filename || 'Attachment');
      prev.hidden = media.length <= 1;
      next.hidden = media.length <= 1;
      updateThumbs();
    }
    function move(delta) {
      index = (index + delta + media.length) % media.length;
      update();
    }

    prev.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); move(-1); });
    next.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); move(1); });
    close.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); dialog.close(); });
    frame.addEventListener('click', event => {
      const interactive = event.target?.closest?.('.media-preview-content-box, .media-preview-close, .media-preview-nav, .media-preview-thumbs, .media-preview-thumb');
      if (!interactive) dialog.close();
    });
    dialog.addEventListener('click', event => {
      if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener('keydown', event => {
      if (event.key === 'ArrowLeft') { event.preventDefault(); move(-1); }
      if (event.key === 'ArrowRight') { event.preventDefault(); move(1); }
    });
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    update();
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
  }

  render();
})();
"""

if __name__ == "__main__":
    raise SystemExit(main())
