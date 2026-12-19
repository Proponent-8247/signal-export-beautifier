"""Exclusive private workspaces; no path-based write fallback."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import ctypes
import os
from pathlib import Path
import shutil
import re
import stat
import sys
from uuid import uuid4

from .pathrules import UnsafePathError, portable_component
from .securefs import SecureRoot


def _private_stat(info, directory, *, restrictive=False):
    if not (stat.S_ISDIR(info.st_mode) if directory else
            stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
        raise UnsafePathError("private entry type not assured")
    if restrictive and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077):
        raise UnsafePathError("private ownership, type or permissions not assured")


def _native(root):
    from ._private_windows import PrivateWindows
    return PrivateWindows(root._backend.api)


def _root_handle(root):
    if sys.platform == "win32":
        return root._backend._handles[-1]
    return root._backend.root.fd


def _check_destination_parent(parent):
    """Refuse an untrusted parent at both staging and publication."""
    parent.verify_root()
    handle = _root_handle(parent)
    if sys.platform == "win32":
        native=_native(parent)
        native.verify_parent(handle)
        native.check_writable_directory(parent._backend._handles,parent.path)
    else:
        info = os.fstat(handle)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o022:
            raise UnsafePathError("destination parent writable by other principals")
        if not os.access(parent.path, os.W_OK | os.X_OK, effective_ids=True):
            raise PermissionError("destination directory not writable")


class PrivateDirectory:
    """A verified directory. Existing permissions are retained; new entries are private."""

    def __init__(self, root: SecureRoot):
        self.root = root
        try:
            self.verify()
        except BaseException:
            root.close()
            raise

    @property
    def path(self):
        return self.root.path

    @classmethod
    def create(cls, parent: SecureRoot, name: str):
        portable_component(name)
        _check_destination_parent(parent)
        parent_handle = _root_handle(parent)
        if sys.platform == "win32":
            identity = _native(parent).create_directory(parent_handle, name)
        else:
            os.mkdir(name, 0o700, dir_fd=parent_handle)
            with parent._open((name,), True) as handle:
                _private_stat(os.fstat(handle.fd), True, restrictive=True)
                identity = handle.identity
        root = SecureRoot(parent.path / name)
        if root.identity != identity:
            root.close()
            raise UnsafePathError("new directory changed during acquisition")
        result = cls(root)
        try:
            result.sync()
            if sys.platform != "win32":
                fd = parent._backend.root._read_fd()
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            return result
        except BaseException:
            result.close()
            raise

    @classmethod
    def open(cls, path: Path):
        return cls(SecureRoot(path))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.root.close()

    def verify(self):
        self.root.verify_root()
        if sys.platform == "win32":
            _native(self.root).verify(_root_handle(self.root), True)
        else:
            _private_stat(os.fstat(_root_handle(self.root)), True)

    def subdirectory(self, name: str, *, create=False):
        self.verify()
        portable_component(name)
        if create:
            return self.create(self.root, name)
        result = self.open(self.path / name)
        try:
            with self.root._open((name,), True) as handle:
                if result.root.identity != handle.identity:
                    raise UnsafePathError("private child directory changed")
            return result
        except BaseException:
            result.close()
            raise

    def _verify_stream(self, stream, *, restrictive=False):
        if sys.platform == "win32":
            return _native(self.root).verify_stream(stream, restrictive=restrictive)
        info = os.fstat(stream.fileno())
        _private_stat(info, False, restrictive=restrictive)
        return info.st_dev, info.st_ino

    @contextmanager
    def create_file(self, name: str, *, shared=False):
        self.verify()
        portable_component(name)
        handle = _root_handle(self.root)
        if sys.platform == "win32":
            stream = _native(self.root).file(handle, name, create=True, shared=shared)
        else:
            fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW |
                         os.O_RDWR | os.O_CLOEXEC, 0o600, dir_fd=handle)
            stream = os.fdopen(fd, "r+b")
        with stream:
            identity = self._verify_stream(stream, restrictive=True)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
            if self._verify_stream(stream, restrictive=True) != identity:
                raise UnsafePathError("private file identity changed")
            self.verify()
        with self.root._open((name,), False) as current:
            if current.identity != identity:
                raise UnsafePathError("created file path identity changed")
        self.sync()

    @contextmanager
    def read_file(self, name: str):
        self.verify()
        portable_component(name)
        with self.root.open_file(name) as stream:
            self._verify_stream(stream)
            yield stream
            self._verify_stream(stream)

    @contextmanager
    def lock_file(self, name: str):
        """An existing one-byte lock, OS-released on process exit."""
        self.verify()
        portable_component(name)
        if sys.platform == "win32":
            stream = _native(self.root).file(_root_handle(self.root), name,
                                             create=False, shared=True)
        else:
            with self.root._open((name,), False) as handle:
                fd = os.open(f"/proc/self/fd/{handle.fd}", os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK)
                info = os.fstat(fd)
                if (info.st_dev, info.st_ino) != handle.identity:
                    os.close(fd)
                    raise UnsafePathError("lock identity changed")
                stream = os.fdopen(fd, "r+b")
        with stream:
            self._verify_stream(stream)
            if os.fstat(stream.fileno()).st_size != 1:
                raise UnsafePathError("invalid lock file")
            stream.seek(0)
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                if sys.platform == "win32":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def write_bytes(self, name: str, data: bytes):
        with self.create_file(name) as stream:
            if stream.write(data) != len(data):
                raise OSError("short private write")

    def rename_file(self, old: str, new: str, *, replace=False):
        self.verify()
        _check_destination_parent(self.root)
        portable_component(old)
        portable_component(new)
        if old.casefold() == new.casefold():
            raise ValueError("distinct names required")
        with self.read_file(old):
            pass
        if replace:
            try:
                with self.read_file(new):
                    pass
            except FileNotFoundError:
                pass
        handle = _root_handle(self.root)
        if sys.platform == "win32":
            _native(self.root).rename(handle, old, new, replace=replace)
        elif replace:
            os.replace(old, new, src_dir_fd=handle, dst_dir_fd=handle)
        else:
            _rename_noreplace(handle, old, new)
        self.sync()
        self.verify()

    def sync(self):
        self.verify()
        if sys.platform != "win32":
            fd = self.root._backend.root._read_fd()
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def _session_entry(parts):
    """Expected directory/file type in a possibly partial Quick build."""
    if parts==("archive",):
        return "directory"
    if not parts or parts[0]!="archive":
        return None
    if len(parts)==2:
        if parts[1]=="generations":
            return "directory"
        if parts[1] in {"FORMAT","LOCK","CURRENT"} or re.fullmatch(r"pending-[0-9a-f]{32}",parts[1]):
            return "file"
    if len(parts)>=3 and parts[1]=="generations" and re.fullmatch(r"[0-9a-f]{32}",parts[2]):
        if len(parts)==3:
            return "directory"
        if len(parts)==4:
            if parts[3]=="objects":
                return "directory"
            if parts[3] in {"canonical.jsonl","media.jsonl","manifest.json"}:
                return "file"
        if len(parts)==5 and parts[3]=="objects" and re.fullmatch(r"[0-9a-f]{64}",parts[4]):
            return "file"
    return None


@dataclass(frozen=True)
class SessionArchive:
    """An exclusively created private working directory, owned by one live session."""
    path: Path
    identity: tuple
    parent_identity: tuple
    source_identity: tuple

    @property
    def archive(self):
        return self.path / "archive"

    @classmethod
    def create(cls, parent: SecureRoot, source: SecureRoot):
        if source.identity in parent.ancestors:
            raise UnsafePathError("working directory overlaps source")
        with PrivateDirectory.create(parent, "seb-quick-" + uuid4().hex) as workspace:
            return cls(workspace.path, workspace.root.identity, parent.identity, source.identity)

    def remove(self):
        """Only the directory acquired by this session, never a recovered path."""
        with SecureRoot(self.path.parent) as parent:
            if parent.identity != self.parent_identity:
                raise UnsafePathError("working parent changed")
            _check_destination_parent(parent)
            with PrivateDirectory.open(self.path) as workspace:
                root = workspace.root
                if sys.platform == "win32":
                    _native(root).verify_private(_root_handle(root), True)
                else:
                    _private_stat(os.fstat(_root_handle(root)), True, restrictive=True)
                if root.identity != self.identity or set(root.listdir()) - {"archive"}:
                    raise UnsafePathError("working directory changed")
                # Refuse unexpected source roots, links, mount crossings and
                # nonregular entries before the constrained recursive removal.
                stack = [None]
                while stack:
                    directory = stack.pop()
                    names = root.listdir(directory)
                    if {"metadata.json", "main.jsonl"} <= set(names):
                        raise UnsafePathError("working directory contains a source export")
                    for name in names:
                        relative = name if directory is None else directory + "/" + name
                        parts=tuple(relative.split("/"))
                        expected=_session_entry(parts)
                        if expected is None or root.entry_type(relative)!=expected:
                            raise UnsafePathError("unexpected working archive entry")
                        is_dir=expected=="directory"
                        with root._open(parts,is_dir) as child:
                            if child.identity==self.source_identity:
                                raise UnsafePathError("working directory contains original source")
                            if sys.platform=="win32":
                                _native(root).verify_private(child.handle,is_dir)
                            else:
                                _private_stat(os.fstat(child.fd),is_dir,restrictive=True)
                        if is_dir:
                            stack.append(relative)
                root.verify_root()
            _check_destination_parent(parent)
            with parent._open((self.path.name,), True) as current:
                if current.identity != self.identity:
                    raise UnsafePathError("working directory identity changed")
            # Linux uses descriptor-relative, symlink-safe rmtree. Windows
            # pins the non-reparse ancestor handles and denies other writers.
            if sys.platform == "win32":
                shutil.rmtree(self.path)
            elif shutil.rmtree.avoids_symlink_attacks:
                shutil.rmtree(self.path.name, dir_fd=_root_handle(parent))
            else:
                raise UnsafePathError("safe recursive removal unavailable")
            parent.verify_root()


def publish_directory(parent: SecureRoot, old: str, new: str, identity) -> None:
    """Publish an exclusively staged private sibling; never replace a target."""
    portable_component(old)
    portable_component(new)
    if old.casefold() == new.casefold():
        raise ValueError("distinct names required")
    _check_destination_parent(parent)
    if new.casefold() in {name.casefold() for name in parent.listdir()}:
        raise FileExistsError("destination already exists")
    with PrivateDirectory.open(parent.path / old) as candidate:
        if candidate.root.identity != identity:
            raise UnsafePathError("staged directory identity changed")
    handle = _root_handle(parent)
    if sys.platform == "win32":
        _native(parent).rename(handle, old, new, replace=False, directory=True,
                               expected_identity=identity)
    else:
        _rename_noreplace(handle, old, new)
        fd = parent._backend.root._read_fd()
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    with PrivateDirectory.open(parent.path / new) as published:
        if published.root.identity != identity:
            raise UnsafePathError("published directory identity changed")


def _rename_noreplace(parent_fd, old, new):
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = libc.renameat2
    except AttributeError:
        raise OSError("atomic no-replace rename unavailable") from None
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(parent_fd, os.fsencode(old), parent_fd, os.fsencode(new), 1):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))
