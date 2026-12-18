"""Linux kernel-bounded source reads; no lexical-path fallback."""
from __future__ import annotations

import ctypes
import os
import platform
import stat
from pathlib import Path


class _OpenHow(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint64), ("mode", ctypes.c_uint64),
                ("resolve", ctypes.c_uint64)]


_NO_XDEV = 0x01
_NO_MAGICLINKS = 0x02
_NO_SYMLINKS = 0x04
_BENEATH = 0x08


def _openat2(root_fd: int, name: str, *, no_xdev: bool) -> int:
    # The supported Linux x86-64 and aarch64 ABIs use syscall number 437.
    if platform.machine().lower() not in {"x86_64", "amd64", "aarch64", "arm64"}:
        raise OSError("unsupported Linux openat2 ABI")
    how = _OpenHow(os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, 0,
                   _BENEATH | _NO_SYMLINKS | _NO_MAGICLINKS |
                   (_NO_XDEV if no_xdev else 0))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    fd = libc.syscall(ctypes.c_long(437), ctypes.c_int(root_fd),
                      ctypes.c_char_p(os.fsencode(name)), ctypes.byref(how),
                      ctypes.c_size_t(ctypes.sizeof(how)))
    if fd < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))
    return int(fd)


class LinuxHandle:
    def __init__(self, fd: int, directory: bool):
        self.fd = fd
        self.directory = directory
        try:
            info = os.fstat(fd)
            if directory:
                if not stat.S_ISDIR(info.st_mode):
                    raise OSError("not a regular directory")
            elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("not an exclusively linked regular file")
            self.identity = (info.st_dev, info.st_ino)
        except BaseException:
            os.close(fd)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def _read_fd(self) -> int:
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK
        if self.directory:
            flags |= os.O_DIRECTORY
        # Only a trusted kernel-generated descriptor path is used here,
        # after classifying the O_PATH descriptor as regular.
        fd = os.open(f"/proc/self/fd/{self.fd}", flags)
        info = os.fstat(fd)
        if ((info.st_dev, info.st_ino) != self.identity or
                (self.directory and not stat.S_ISDIR(info.st_mode)) or
                (not self.directory and
                 (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
            os.close(fd)
            raise OSError("descriptor identity or file type changed")
        return fd

    def open_file(self):
        if self.directory:
            raise OSError("directory is not a file")
        return os.fdopen(self._read_fd(), "rb")

    def listdir(self) -> list[str]:
        if not self.directory:
            raise OSError("file is not a directory")
        fd = self._read_fd()
        try:
            return os.listdir(fd)
        finally:
            os.close(fd)


class LinuxBackend:
    def __init__(self, root: Path):
        if not root.is_absolute() or ".." in root.parts:
            raise OSError("absolute non-traversing root required")
        self.path = root
        self._anchor = os.open("/", os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
        self.root = None
        try:
            identities = []
            parts = root.parts[1:]
            for index in range(len(parts) + 1):
                with self._absolute(parts[:index]) as handle:
                    identities.append(handle.identity)
            self.root = self._absolute(parts)
            if self.root.identity != identities[-1]:
                raise OSError("source root changed during acquisition")
            self.ancestors = tuple(identities)
        except BaseException:
            self.close()
            raise

    def _absolute(self, parts: tuple[str, ...]) -> LinuxHandle:
        fd = _openat2(self._anchor, "/".join(parts) or ".", no_xdev=False)
        return LinuxHandle(fd, True)

    @property
    def identity(self):
        return self.root.identity

    def verify_root(self):
        with self._absolute(self.path.parts[1:]) as current:
            if current.identity != self.identity:
                raise OSError("source root identity changed")

    def open(self, parts: tuple[str, ...], directory: bool):
        self.verify_root()
        fd = _openat2(self.root.fd, "/".join(parts) or ".", no_xdev=True)
        return LinuxHandle(fd, directory)

    def close(self):
        if self.root is not None:
            self.root.close()
            self.root = None
        if self._anchor >= 0:
            os.close(self._anchor)
            self._anchor = -1
