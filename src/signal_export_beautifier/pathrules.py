"""Portable path component validation shared by filesystem backends."""
from __future__ import annotations
import re
import unicodedata

_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])\Z",
                       re.IGNORECASE)


class UnsafePathError(OSError):
    """Unsafe path or inability to establish the required containment."""


def portable_component(name: str) -> str:
    if (not isinstance(name, str) or not name or name in {".", ".."}
            or name[-1] in " ." or any(ord(c) < 32 or c in '\\/:*?"<>|' for c in name)
            or _RESERVED.fullmatch(name.split(".", 1)[0])
            or unicodedata.normalize("NFC", name) != name):
        raise UnsafePathError("unsafe portable path component")
    try:
        if len(name.encode("utf-8")) > 255 or len(name.encode("utf-16-le")) > 510:
            raise UnsafePathError("path component too long")
    except UnicodeError:
        raise UnsafePathError("invalid path Unicode") from None
    return name


def relative_parts(name: str) -> tuple[str, ...]:
    if not isinstance(name, str) or len(name) > 4096:
        raise UnsafePathError("invalid relative path")
    return tuple(portable_component(part) for part in name.split("/"))


