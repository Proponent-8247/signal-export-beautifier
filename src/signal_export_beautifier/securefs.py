"""Read-only source capability, independent of canonical and rendering code."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from pathlib import Path
import os
import sys

from .canonical import SourceChangedError

from .pathrules import UnsafePathError, portable_component, relative_parts

def _access_error(error,message):
    safe=UnsafePathError(message)
    safe.errno=error.errno
    safe.winerror=getattr(error,"winerror",None)
    return safe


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
            raise _access_error(exc,"cannot securely acquire root") from None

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
        except OSError as error:
            raise _access_error(error,"cannot securely open source entry") from None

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

    def _verified_names(self, parts) -> tuple[str, ...]:
        with self._open(parts, True) as handle:
            names = handle.listdir()
            self.verify_root()
            with self._open(parts, True) as current:
                if current.identity != handle.identity:
                    raise SourceChangedError("source directory identity changed")
            return tuple(sorted(names))

    def listdir(self, name: str | None = None) -> tuple[str, ...]:
        names = self._verified_names(() if name is None else relative_parts(name))
        normalized: set[str] = set()
        for entry in names:
            portable_component(entry)
            folded = entry.casefold()
            if folded in normalized:
                raise UnsafePathError("case-colliding directory entries")
            normalized.add(folded)
        return names

    def browse_names(self) -> tuple[str, ...]:
        """Presentation only: omit unsafe/ambiguous siblings, never inventory data."""
        names = self._verified_names(())
        counts = Counter(name.casefold() for name in names)
        safe = []
        for name in names:
            try:
                portable_component(name)
            except UnsafePathError:
                continue
            if counts[name.casefold()] == 1:
                safe.append(name)
        return tuple(safe)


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
