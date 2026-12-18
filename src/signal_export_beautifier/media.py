"""Media components of Signal Export Beautifier."""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import mimetypes
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from .common import (
    clean_text,
    find_all_dicts_with_keys,
    find_chat_id,
    find_first_key,
    looks_like_hash_or_path,
    safe_filename,
    short_hash_text,
    value_as_int,
)
from .constants import (
    DIRECT_PATH_KEYS,
    FILENAME_KEYS,
    HASH_KEYS,
    MEDIA_AUDIO_EXT,
    MEDIA_IMAGE_EXT,
    MEDIA_VIDEO_EXT,
    MIME_KEYS,
    SIZE_KEYS,
)
from .models import (
    AttachmentOut,
    MediaFile,
    MediaIndexes,
)
from .terminal import (
    eprint,
)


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
