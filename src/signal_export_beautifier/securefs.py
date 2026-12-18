"""Read-only source capability, independent of canonical and rendering code."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import os
import re
import sys
import unicodedata

from .canonical import SourceChangedError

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


def _stat_key(stream):
    info = os.fstat(stream.fileno())
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_nlink)


class SecureRoot:
    """Acquire a local source root and issue verified read-only handles."""

    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.is_absolute():
            raise UnsafePathError("absolute source root required")
        self._backend = None
        try:
            if sys.platform.startswith("linux"):
                from ._secure_linux import LinuxBackend
                self._backend = LinuxBackend(self.path)
            elif sys.platform == "win32":
                from ._secure_windows import WindowsBackend
                self._backend = WindowsBackend(self.path)
            else:
                raise OSError("unsupported secure filesystem platform")
        except OSError as exc:
            if isinstance(exc, FileNotFoundError):
                raise
            raise UnsafePathError("cannot securely acquire root") from None

    @property
    def identity(self):
        return self._backend.identity

    @property
    def ancestors(self):
        return self._backend.ancestors

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self._backend is not None:
            self._backend.close()
            self._backend = None

    def _open(self, parts, directory):
        if self._backend is None:
            raise RuntimeError("source capability closed")
        try:
            return self._backend.open(parts, directory)
        except FileNotFoundError:
            raise
        except OSError:
            raise UnsafePathError("cannot securely open source entry") from None

    def verify_root(self):
        try:
            self._backend.verify_root()
        except OSError:
            raise SourceChangedError("source root changed or unavailable") from None

    @contextmanager
    def open_file(self, name: str):
        parts = relative_parts(name)
        with self._open(parts, False) as handle, handle.open_file() as stream:
            before = _stat_key(stream)
            yield stream
            if _stat_key(stream) != before:
                raise SourceChangedError("source file changed during read")
            self.verify_root()
            try:
                with self._open(parts, False) as current:
                    if current.identity != handle.identity:
                        raise SourceChangedError("source path identity changed")
            except (FileNotFoundError, UnsafePathError):
                raise SourceChangedError("source path changed during read") from None

    def entry_type(self, name: str) -> str:
        parts = relative_parts(name)
        try:
            with self._open(parts, True):
                return "directory"
        except UnsafePathError:
            with self._open(parts, False):
                return "file"

    def listdir(self, name: str | None = None) -> tuple[str, ...]:
        parts = () if name is None else relative_parts(name)
        with self._open(parts, True) as handle:
            names = handle.listdir()
            normalized: set[str] = set()
            for entry in names:
                portable_component(entry)
                folded = entry.casefold()
                if folded in normalized:
                    raise UnsafePathError("case-colliding directory entries")
                normalized.add(folded)
            self.verify_root()
            with self._open(parts, True) as current:
                if current.identity != handle.identity:
                    raise SourceChangedError("source directory identity changed")
            return tuple(sorted(names))


def preflight_destination(source: SecureRoot, destination: Path) -> None:
    """Check overlap before writes; not a writable publication capability.

    Require an existing securely acquired parent. Publication must retain a
    destination capability and repeat these checks before a transaction.
    """
    destination = Path(destination)
    if not destination.is_absolute() or destination == destination.parent:
        raise UnsafePathError("absolute non-root destination required")
    portable_component(destination.name)
    with SecureRoot(destination.parent) as parent:
        if source.identity in parent.ancestors:
            raise UnsafePathError("destination is inside source")
        try:
            with SecureRoot(destination) as existing:
                if (existing.identity in source.ancestors
                        or source.identity in existing.ancestors):
                    raise UnsafePathError("source and destination overlap")
        except FileNotFoundError:
            # A nonexisting leaf is acceptable only if absent from the opened
            # parent's actual directory listing (including case aliases).
            if destination.name.casefold() in {n.casefold() for n in parent.listdir()}:
                raise UnsafePathError("destination leaf cannot be securely resolved")
    source.verify_root()
