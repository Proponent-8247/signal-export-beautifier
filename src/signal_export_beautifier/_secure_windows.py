"""Windows NT handle-relative source reads, with no reparse traversal.

DLL loading and all filesystem access occur only when acquiring a capability.
"""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import struct


class _UnicodeString(C.Structure):
    _fields_ = [("Length", W.USHORT), ("MaximumLength", W.USHORT),
                ("Buffer", W.LPWSTR)]


class _ObjectAttributes(C.Structure):
    _fields_ = [("Length", W.ULONG), ("RootDirectory", W.HANDLE),
                ("ObjectName", C.POINTER(_UnicodeString)), ("Attributes", W.ULONG),
                ("SecurityDescriptor", C.c_void_p), ("SecurityQualityOfService", C.c_void_p)]


class _IoStatus(C.Structure):
    _fields_ = [("Status", C.c_void_p), ("Information", C.c_size_t)]


class _IdInfo(C.Structure):
    _fields_ = [("VolumeSerialNumber", C.c_uint64), ("FileId", C.c_ubyte * 16)]


class _AttributeInfo(C.Structure):
    _fields_ = [("FileAttributes", W.DWORD), ("ReparseTag", W.DWORD)]


class _BasicHandleInfo(C.Structure):
    _fields_ = [("attributes", W.DWORD), ("creation", W.FILETIME),
                ("access", W.FILETIME), ("write", W.FILETIME),
                ("volume", W.DWORD), ("size_high", W.DWORD), ("size_low", W.DWORD),
                ("links", W.DWORD), ("index_high", W.DWORD), ("index_low", W.DWORD)]


class _DirectoryInfo(C.Structure):
    _fields_ = [("NextEntryOffset", W.DWORD), ("FileIndex", W.DWORD),
                ("CreationTime", C.c_int64), ("LastAccessTime", C.c_int64),
                ("LastWriteTime", C.c_int64), ("ChangeTime", C.c_int64),
                ("EndOfFile", C.c_int64), ("AllocationSize", C.c_int64),
                ("FileAttributes", W.DWORD), ("FileNameLength", W.DWORD),
                ("EaSize", W.DWORD), ("ShortNameLength", C.c_byte),
                ("ShortName", W.WCHAR * 12), ("FileId", C.c_int64),
                ("FileName", W.WCHAR * 1)]


class _API:
    def __init__(self):
        self.k = C.WinDLL("kernel32", use_last_error=True)
        self.n = C.WinDLL("ntdll")
        self.k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p,
                                      W.DWORD, W.DWORD, W.HANDLE]
        self.k.CreateFileW.restype = W.HANDLE
        self.k.CloseHandle.argtypes = [W.HANDLE]
        self.k.CloseHandle.restype = W.BOOL
        self.k.GetDriveTypeW.argtypes = [W.LPCWSTR]
        self.k.GetDriveTypeW.restype = W.UINT
        self.k.GetFileType.argtypes = [W.HANDLE]
        self.k.GetFileType.restype = W.DWORD
        self.k.GetFileInformationByHandleEx.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
        self.k.GetFileInformationByHandleEx.restype = W.BOOL
        self.k.GetFileInformationByHandle.argtypes = [W.HANDLE, C.POINTER(_BasicHandleInfo)]
        self.k.GetFileInformationByHandle.restype = W.BOOL
        self.k.GetCurrentProcess.argtypes = []
        self.k.GetCurrentProcess.restype = W.HANDLE
        self.k.DuplicateHandle.argtypes = [W.HANDLE, W.HANDLE, W.HANDLE, C.POINTER(W.HANDLE),
                                          W.DWORD, W.BOOL, W.DWORD]
        self.k.DuplicateHandle.restype = W.BOOL
        self.n.NtCreateFile.argtypes = [C.POINTER(W.HANDLE), W.ULONG,
                                       C.POINTER(_ObjectAttributes), C.POINTER(_IoStatus),
                                       C.c_void_p, W.ULONG, W.ULONG, W.ULONG, W.ULONG,
                                       C.c_void_p, W.ULONG]
        self.n.NtCreateFile.restype = W.LONG
        self.n.RtlNtStatusToDosError.argtypes = [W.LONG]
        self.n.RtlNtStatusToDosError.restype = W.ULONG

    def root(self, drive: str):
        if self.k.GetDriveTypeW(drive) not in (2, 3):
            raise OSError("source must be on a supported local drive")
        # Backup semantics allows a directory handle. No delete sharing.
        handle = self.k.CreateFileW(drive, 0x001000a1, 3, None, 3,
                                    0x02000000 | 0x00200000, None)
        if handle in (None, C.c_void_p(-1).value):
            raise C.WinError(C.get_last_error())
        return handle

    def relative(self, parent, name: str, directory: bool):
        encoded = name.encode("utf-16-le")
        if not encoded or len(encoded) > 65532:
            raise OSError("invalid NT component length")
        buffer = C.create_unicode_buffer(name)
        us = _UnicodeString(len(encoded), len(encoded) + 2, C.cast(buffer, W.LPWSTR))
        # OBJ_CASE_INSENSITIVE | OBJ_DONT_REPARSE. Open reparse point itself;
        # never resolve it, and separately reject the returned attributes.
        oa = _ObjectAttributes(C.sizeof(_ObjectAttributes), parent, C.pointer(us),
                               0x40 | 0x1000, None, None)
        handle = W.HANDLE()
        ios = _IoStatus()
        options = 0x00200000 | 0x20 | (0x1 if directory else 0x40)
        access = 0x001000a1 if directory else 0x00100089
        status = self.n.NtCreateFile(C.byref(handle), access, C.byref(oa), C.byref(ios),
                                     None, 0, 3 if directory else 1, 1, options, None, 0)
        if status < 0:
            raise C.WinError(self.n.RtlNtStatusToDosError(status))
        return handle.value

    def validate(self, handle, directory: bool):
        attributes = _AttributeInfo()
        if not self.k.GetFileInformationByHandleEx(handle, 9, C.byref(attributes),
                                                    C.sizeof(attributes)):
            raise C.WinError(C.get_last_error())
        # Reparse, device and offline placeholders are rejected.
        flags = attributes.FileAttributes
        if flags & (0x400 | 0x40 | 0x1000) or bool(flags & 0x10) != directory:
            raise OSError("unsafe file attributes")
        if self.k.GetFileType(handle) != 1:
            raise OSError("not a disk file")
        if not directory:
            basic = _BasicHandleInfo()
            if not self.k.GetFileInformationByHandle(handle, C.byref(basic)):
                raise C.WinError(C.get_last_error())
            if basic.links != 1:
                raise OSError("hard-linked file")
        identity = _IdInfo()
        if not self.k.GetFileInformationByHandleEx(handle, 18, C.byref(identity),
                                                    C.sizeof(identity)):
            raise C.WinError(C.get_last_error())
        return (identity.VolumeSerialNumber, bytes(identity.FileId))

    def duplicate(self, handle):
        process = self.k.GetCurrentProcess()
        duplicate = W.HANDLE()
        if not self.k.DuplicateHandle(process, handle, process, C.byref(duplicate),
                                      0, False, 2):
            raise C.WinError(C.get_last_error())
        return duplicate.value

    def duplicate_fd(self, handle):
        import msvcrt
        duplicate = self.duplicate(handle)
        try:
            return msvcrt.open_osfhandle(duplicate, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            self.k.CloseHandle(duplicate)
            raise

    def listdir(self, handle):
        # FileIdBothDirectoryRestartInfo / FileIdBothDirectoryInfo enumerate
        # the opened directory handle, not a subsequently resolved path.
        result = []
        buffer = C.create_string_buffer(65536)
        restart = True
        while True:
            info_class = 11 if restart else 10
            restart = False
            if not self.k.GetFileInformationByHandleEx(handle, info_class, buffer, len(buffer)):
                error = C.get_last_error()
                if error == 18:  # ERROR_NO_MORE_FILES
                    return result
                raise C.WinError(error)
            offset = 0
            name_offset = _DirectoryInfo.FileName.offset
            while True:
                if offset + name_offset > len(buffer):
                    raise OSError("invalid directory record")
                next_offset = struct.unpack_from("<I", buffer, offset)[0]
                name_len = struct.unpack_from("<I", buffer,
                                              offset + _DirectoryInfo.FileNameLength.offset)[0]
                start = offset + name_offset
                end = start + name_len
                if name_len % 2 or end > len(buffer) or (next_offset and end > offset + next_offset):
                    raise OSError("invalid directory name length")
                name = buffer.raw[start:end].decode("utf-16-le", errors="strict")
                if name not in (".", ".."):
                    result.append(name)
                if not next_offset:
                    break
                if next_offset < name_offset or offset + next_offset >= len(buffer):
                    raise OSError("invalid directory record offset")
                offset += next_offset


class WindowsHandle:
    def __init__(self, api, handles, directory):
        self.api = api
        self.handles = handles
        self.directory = directory
        self.identity = api.validate(handles[-1], directory)

    @property
    def handle(self):
        return self.handles[-1]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        while self.handles:
            self.api.k.CloseHandle(self.handles.pop())

    def open_file(self):
        if self.directory:
            raise OSError("directory is not a file")
        return os.fdopen(self.api.duplicate_fd(self.handle), "rb")

    def listdir(self):
        if not self.directory:
            raise OSError("file is not a directory")
        return self.api.listdir(self.handle)


class WindowsBackend:
    def __init__(self, root: Path):
        from .pathrules import portable_component
        if (not root.is_absolute() or len(root.drive) != 2 or root.drive[1] != ":"
                or ".." in root.parts):
            raise OSError("absolute local drive root required")
        self.path = root
        self.api = _API()
        self._handles = []
        try:
            handle = self.api.root(root.anchor)
            self._handles.append(handle)
            identities = [self.api.validate(handle, True)]
            for name in root.parts[1:]:
                portable_component(name)
                handle = self.api.relative(handle, name, True)
                self._handles.append(handle)
                identities.append(self.api.validate(handle, True))
            self.ancestors = tuple(identities)
        except BaseException:
            self.close()
            raise

    @property
    def identity(self):
        return self.ancestors[-1]

    def verify_root(self):
        # Reacquire the root path, compare actual file identity (including
        # drive aliases), and retain the originally pinned handles.
        current = WindowsBackend(self.path)
        try:
            if current.identity != self.identity:
                raise OSError("source root identity changed")
        finally:
            current.close()

    def open(self, parts, directory):
        self.verify_root()
        handles = []
        parent = self._handles[-1]
        try:
            if not parts:
                if not directory:
                    raise OSError("root is not a file")
                # Duplicate the acquired directory handle. NT relative opens
                # do not use the Win32 "." path normalization convention.
                handles.append(self.api.duplicate(parent))
                return WindowsHandle(self.api, handles, True)
            for index, name in enumerate(parts):
                is_dir = index < len(parts)-1 or directory
                parent = self.api.relative(parent, name, is_dir)
                handles.append(parent)
                self.api.validate(parent, is_dir)
            return WindowsHandle(self.api, handles, directory)
        except BaseException:
            while handles:
                self.api.k.CloseHandle(handles.pop())
            raise

    def close(self):
        while self._handles:
            self.api.k.CloseHandle(self._handles.pop())
