"""Verified Desktop v1 media resolution. No heuristic filename/size fallback."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, BinaryIO

from .acquisition import stream_digest
from .canonical import SourceChangedError
from .securefs import SecureRoot, UnsafePathError


@dataclass(frozen=True)
class MediaResolution:
    status: str
    reason: str
    expected_sha256: str | None = None
    observed_sha256: str | None = None
    observed_size: int | None = None
    signature: str | None = None
    source_path: str | None = None
    copied: bool = False


def plaintext_digest(value: Any) -> str | None:
    """The protobuf JSON profile emits canonical base64 for bytes fields."""
    if not isinstance(value, str):
        return None
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        return None
    if len(raw) != 32 or base64.b64encode(raw).decode("ascii") != value:
        return None
    return raw.hex()


def identify_signature(prefix: bytes) -> str:
    """Bounded signature evidence only; not a claim of safe decodable MIME."""
    if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if prefix.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if prefix.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if prefix.startswith(b"RIFF") and prefix[8:12] == b"WEBP":
        return "webp"
    if prefix.startswith(b"RIFF") and prefix[8:12] == b"WAVE":
        return "wav"
    if prefix.startswith(b"\x1a\x45\xdf\xa3"):
        return "ebml"
    if prefix.startswith(b"%PDF-"):
        return "pdf"
    if prefix.startswith(b"OggS"):
        return "ogg"
    if prefix.startswith(b"ID3"):
        return "mp3"
    if prefix[4:8] == b"ftyp":
        return "iso-base-media"
    return "unknown"


def _empty_sink(sink: BinaryIO) -> None:
    if not sink.writable() or not sink.readable() or not sink.seekable():
        raise ValueError("exclusive read/write staging sink required")
    sink.seek(0, 2)
    if sink.tell() != 0:
        raise ValueError("nonempty staging sink")
    sink.seek(0)


def _discard(sink: BinaryIO | None) -> None:
    if sink is not None:
        sink.seek(0)
        sink.truncate(0)
        sink.flush()


def resolve_media(root: SecureRoot, attachment: dict[str, Any], *,
                  sink: BinaryIO | None = None, requested: bool = True) -> MediaResolution:
    """Verify the pinned hash-addressed layout and optionally copy to staging.

    The sink is an exclusive private staging capability, never a final blob
    path. Only a successful result permits a caller to commit the blob.
    """
    if not requested:
        return MediaResolution("not-requested", "media-excluded-by-policy")
    digest = plaintext_digest(attachment.get("plaintext_hash"))
    if digest is None:
        return MediaResolution("unresolved", "no-valid-plaintext-sha256")
    declared = attachment.get("declared_size")
    if declared is not None and (type(declared) is not int or not 0 <= declared <= 2**32-1):
        return MediaResolution("unresolved", "invalid-declared-size", digest)
    if sink is not None:
        _empty_sink(sink)
    directory = f"files/{digest[:2]}"
    try:
        names = root.listdir(directory)
    except FileNotFoundError:
        return MediaResolution("absent", "digest-directory-absent", digest)
    except UnsafePathError:
        return MediaResolution("rejected-unsafe", "unsafe-digest-directory", digest)
    candidates = [name for name in names if name == digest or name.startswith(digest + ".")]
    if not candidates:
        return MediaResolution("absent", "digest-object-absent", digest)
    if len(candidates) != 1:
        return MediaResolution("ambiguous", "multiple-digest-objects", digest)
    relative = directory + "/" + candidates[0]
    try:
        actual = sha256()
        size = 0
        prefix = b""
        with root.open_file(relative) as source:
            while block := source.read(1024 * 1024):
                prefix += block[:max(0, 512-len(prefix))]
                actual.update(block)
                size += len(block)
                if sink is not None and sink.write(block) != len(block):
                    raise OSError("short staged media write")
        observed = actual.hexdigest()
        signature = identify_signature(prefix)
        if observed != digest or declared is not None and declared != size:
            _discard(sink)
            return MediaResolution("mismatch", "plaintext-hash-or-size-mismatch",
                                   digest, observed, size, signature, relative)
        # A competing newly added candidate invalidates uniqueness.
        names_after = root.listdir(directory)
        if [name for name in names_after if name == digest or name.startswith(digest + ".")] != candidates:
            _discard(sink)
            return MediaResolution("ambiguous", "digest-candidates-changed", digest)
        if sink is not None:
            sink.flush()
            sink.seek(0)
            if stream_digest(sink) != (size, digest):
                _discard(sink)
                return MediaResolution("error", "staged-copy-verification-failed", digest)
            sink.seek(0)
        return MediaResolution("resolved", "plaintext-sha256-verified", digest,
                               observed, size, signature, relative, sink is not None)
    except UnsafePathError:
        _discard(sink)
        return MediaResolution("rejected-unsafe", "unsafe-media-object", digest)
    except (OSError, SourceChangedError):
        _discard(sink)
        return MediaResolution("error", "media-read-or-copy-failed", digest)
