"""Common components of Signal Export Beautifier."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple
from urllib.parse import urlparse

from .constants import (
    MEDIA_AUDIO_EXT,
    MEDIA_IMAGE_EXT,
    MEDIA_VIDEO_EXT,
    TEXT_KEYS,
    TIMESTAMP_KEYS,
)


def as_str_id(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (str, int)):
        return str(value)
    return None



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
