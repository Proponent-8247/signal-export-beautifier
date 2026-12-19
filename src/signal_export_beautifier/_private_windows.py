"""Native Windows private creation and handle-relative file replacement."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
import os

from ._secure_windows import _UnicodeString, _ObjectAttributes, _IoStatus
from .pathrules import portable_component


class _Acl(C.Structure):
    _fields_ = [("revision", C.c_ubyte), ("reserved", C.c_ubyte),
                ("size", W.USHORT), ("count", W.USHORT), ("reserved2", W.USHORT)]


class _Rename(C.Structure):
    _fields_ = [("replace", C.c_ubyte), ("parent", W.HANDLE),
                ("length", W.ULONG), ("name", W.WCHAR * 1)]


class PrivateWindows:
    def __init__(self, api):
        self.api = api
        self.a = C.WinDLL("advapi32", use_last_error=True)
        api.k.LocalFree.argtypes = [C.c_void_p]
        api.k.LocalFree.restype = C.c_void_p
        api.n.NtSetInformationFile.argtypes = [W.HANDLE, C.POINTER(_IoStatus),
                                               C.c_void_p, W.ULONG, C.c_int]
        api.n.NtSetInformationFile.restype = W.LONG
        self.a.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, C.POINTER(W.HANDLE)]
        self.a.OpenProcessToken.restype = W.BOOL
        self.a.GetTokenInformation.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD,
                                               C.POINTER(W.DWORD)]
        self.a.GetTokenInformation.restype = W.BOOL
        self.a.ConvertSidToStringSidW.argtypes = [C.c_void_p, C.POINTER(W.LPWSTR)]
        self.a.ConvertSidToStringSidW.restype = W.BOOL
        self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            W.LPCWSTR, W.DWORD, C.POINTER(C.c_void_p), C.POINTER(W.DWORD)]
        self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = W.BOOL
        self.a.GetSecurityInfo.argtypes = [W.HANDLE, C.c_int, W.DWORD,
            C.POINTER(C.c_void_p), C.POINTER(C.c_void_p), C.POINTER(C.c_void_p),
            C.POINTER(C.c_void_p), C.POINTER(C.c_void_p)]
        self.a.GetSecurityInfo.restype = W.DWORD
        self.a.GetSecurityDescriptorControl.argtypes = [C.c_void_p, C.POINTER(W.WORD),
                                                        C.POINTER(W.DWORD)]
        self.a.GetSecurityDescriptorControl.restype = W.BOOL
        self.a.GetAce.argtypes = [C.c_void_p, W.DWORD, C.POINTER(C.c_void_p)]
        self.a.GetAce.restype = W.BOOL
        self.a.IsValidSid.argtypes = [C.c_void_p]
        self.a.IsValidSid.restype = W.BOOL
        self.user = self._user()
        self.allowed = {self.user, "S-1-5-18"}

    def _sid(self, sid):
        if not sid or not self.a.IsValidSid(sid):
            raise OSError("invalid security principal")
        result = W.LPWSTR()
        if not self.a.ConvertSidToStringSidW(sid, C.byref(result)):
            raise C.WinError(C.get_last_error())
        try:
            return result.value
        finally:
            self.api.k.LocalFree(C.cast(result, C.c_void_p))

    def _user(self):
        token = W.HANDLE()
        if not self.a.OpenProcessToken(self.api.k.GetCurrentProcess(), 8, C.byref(token)):
            raise C.WinError(C.get_last_error())
        try:
            size = W.DWORD()
            self.a.GetTokenInformation(token, 1, None, 0, C.byref(size))
            if not size.value:
                raise C.WinError(C.get_last_error())
            buffer = C.create_string_buffer(size.value)
            if not self.a.GetTokenInformation(token, 1, buffer, size.value, C.byref(size)):
                raise C.WinError(C.get_last_error())
            return self._sid(C.cast(buffer, C.POINTER(C.c_void_p)).contents.value)
        finally:
            self.api.k.CloseHandle(token)

    @contextmanager
    def _descriptor(self, directory):
        flags = "OICI" if directory else ""
        entries = "".join(f"(A;{flags};FA;;;{sid})" for sid in sorted(self.allowed))
        sd = C.c_void_p()
        if not self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                f"O:{self.user}D:P{entries}", 1, C.byref(sd), None):
            raise C.WinError(C.get_last_error())
        try:
            yield sd
        finally:
            self.api.k.LocalFree(sd)

    def verify(self, handle, directory):
        return self.api.validate(handle, directory)

    def verify_private(self, handle, directory):
        identity = self.verify(handle, directory)
        owner, dacl, sd = C.c_void_p(), C.c_void_p(), C.c_void_p()
        error = self.a.GetSecurityInfo(handle, 1, 5, C.byref(owner), None,
                                       C.byref(dacl), None, C.byref(sd))
        if error:
            raise C.WinError(error)
        try:
            if self._sid(owner) != self.user or not dacl.value:
                raise OSError("private ownership or DACL absent")
            control, revision = W.WORD(), W.DWORD()
            if not self.a.GetSecurityDescriptorControl(sd, C.byref(control), C.byref(revision)):
                raise C.WinError(C.get_last_error())
            if control.value & 0x1004 != 0x1004:
                raise OSError("private DACL not protected")
            acl = C.cast(dacl, C.POINTER(_Acl)).contents
            seen = set()
            for index in range(acl.count):
                ace = C.c_void_p()
                if not self.a.GetAce(dacl, index, C.byref(ace)):
                    raise C.WinError(C.get_last_error())
                raw = C.string_at(ace, 8)
                if raw[0] != 0 or raw[1] != (3 if directory else 0):
                    raise OSError("unexpected ACL entry type or inheritance")
                sid = self._sid(ace.value + 8)
                if sid not in self.allowed or sid in seen or int.from_bytes(raw[4:8], "little") != 0x1f01ff:
                    raise OSError("unexpected ACL principal or rights")
                seen.add(sid)
            if seen != self.allowed:
                raise OSError("private ACL entries missing")
            return identity
        finally:
            self.api.k.LocalFree(sd)

    def verify_parent(self, handle):
        """Conservative DACL check for directory mutation authority.

        User, SYSTEM and built-in Administrators are trusted local principals.
        Inherit-only ACEs do not grant access to this parent; child creation
        supplies its own protected descriptor. Unknown effective ACE types
        fail closed, rather than attempting to interpret conditional ACLs.
        """
        self.api.validate(handle, True)
        owner, dacl, sd = C.c_void_p(), C.c_void_p(), C.c_void_p()
        error = self.a.GetSecurityInfo(handle, 1, 5, C.byref(owner), None,
                                       C.byref(dacl), None, C.byref(sd))
        if error:
            raise C.WinError(error)
        try:
            trusted = self.allowed | {"S-1-5-32-544"}
            if self._sid(owner) not in trusted or not dacl.value:
                raise OSError("destination parent ownership or DACL not assured")
            # OWNER RIGHTS is an alias for the verified object owner, not an
            # independent principal. CPython 3.12+ mkdir(0700) uses this ACE.
            allowed_mutators = trusted | {"S-1-3-4"}
            control, revision = W.WORD(), W.DWORD()
            if not self.a.GetSecurityDescriptorControl(sd,C.byref(control),C.byref(revision)):
                raise C.WinError(C.get_last_error())
            if not control.value & 4:
                raise OSError("destination parent DACL absent")
            acl=C.cast(dacl,C.POINTER(_Acl)).contents
            # Add file/subdirectory, write EA/attributes, delete child,
            # DELETE, WRITE_DAC, WRITE_OWNER, and generic write/all.
            mutation=0x2|0x4|0x10|0x40|0x100|0x10000|0x40000|0x80000|0x40000000|0x10000000
            for index in range(acl.count):
                ace=C.c_void_p()
                if not self.a.GetAce(dacl,index,C.byref(ace)):
                    raise C.WinError(C.get_last_error())
                raw=C.string_at(ace,8)
                if raw[1] & 8:  # INHERIT_ONLY_ACE
                    continue
                if raw[0]==1:  # ACCESS_DENIED_ACE does not grant rights.
                    continue
                if raw[0]!=0:
                    raise OSError("destination parent ACL type unsupported")
                rights=int.from_bytes(raw[4:8],"little")
                if rights & mutation and self._sid(ace.value+8) not in allowed_mutators:
                    raise OSError("destination parent writable by other principals")
        finally:
            self.api.k.LocalFree(sd)

    def check_writable_directory(self, handles, path):
        # Request add-file/add-directory rights using the pinned ancestor.
        # ReOpenFile requires a CreateFile handle; our ancestors use NtCreateFile.
        if len(handles)>1:
            opened=self._open(handles[-2],path.name,directory=True,access=0x001200a7,
                              disposition=1,share=3)
        else:
            opened=self.api.k.CreateFileW(path.anchor,0x001200a7,3,None,3,0x02200000,None)
            if not opened or opened==C.c_void_p(-1).value:
                raise C.WinError(C.get_last_error())
        try:
            if self.verify(opened,True)!=self.verify(handles[-1],True):
                raise OSError("destination directory identity changed")
        finally:
            self.api.k.CloseHandle(opened)

    def _open(self, parent, name, *, directory, access, disposition, share, sd=None):
        portable_component(name)
        encoded = name.encode("utf-16-le")
        buffer = C.create_unicode_buffer(name)
        us = _UnicodeString(len(encoded), len(encoded)+2, C.cast(buffer, W.LPWSTR))
        oa = _ObjectAttributes(C.sizeof(_ObjectAttributes), parent, C.pointer(us),
                               0x40 | 0x1000, sd, None)
        handle, ios = W.HANDLE(), _IoStatus()
        options = 0x00200000 | 0x20 | (1 if directory else 0x40)
        status = self.api.n.NtCreateFile(C.byref(handle), access, C.byref(oa), C.byref(ios),
            None, 0x10 if directory else 0x80, share, disposition, options, None, 0)
        if status < 0:
            raise C.WinError(self.api.n.RtlNtStatusToDosError(status))
        try:
            self.verify(handle.value, directory)
            return handle.value
        except BaseException:
            self.api.k.CloseHandle(handle)
            raise

    def create_directory(self, parent, name):
        with self._descriptor(True) as sd:
            handle = self._open(parent, name, directory=True, access=0x001200a7,
                                disposition=2, share=3, sd=sd)
        try:
            return self.verify_private(handle, True)
        finally:
            self.api.k.CloseHandle(handle)

    def file(self, parent, name, *, create, shared=False):
        import msvcrt
        if create:
            with self._descriptor(False) as sd:
                handle = self._open(parent, name, directory=False, access=0x0012019f,
                                    disposition=2, share=3 if shared else 1, sd=sd)
        else:
            handle = self._open(parent, name, directory=False, access=0x0012019f,
                                disposition=1, share=3 if shared else 1)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except BaseException:
            self.api.k.CloseHandle(handle)
            raise
        return os.fdopen(fd, "r+b")

    def verify_stream(self, stream, *, restrictive=False):
        import msvcrt
        verify = self.verify_private if restrictive else self.verify
        return verify(msvcrt.get_osfhandle(stream.fileno()), False)

    def rename(self, parent, old, new, *, replace, directory=False, expected_identity=None):
        portable_component(new)
        handle = self._open(parent, old, directory=directory, access=0x00130080,
                            disposition=1, share=3)
        try:
            if expected_identity is not None and self.verify(handle,directory)!=expected_identity:
                raise OSError("publication source identity changed")
            encoded = new.encode("utf-16-le")
            offset = _Rename.name.offset
            buffer = C.create_string_buffer(max(C.sizeof(_Rename), offset+len(encoded)))
            info = _Rename.from_buffer(buffer)
            info.replace = int(replace)
            info.parent = parent
            info.length = len(encoded)
            C.memmove(C.addressof(buffer)+offset, encoded, len(encoded))
            ios = _IoStatus()
            status = self.api.n.NtSetInformationFile(handle, C.byref(ios), buffer,
                                                     len(buffer), 10)
            if status < 0:
                raise C.WinError(self.api.n.RtlNtStatusToDosError(status))
        finally:
            self.api.k.CloseHandle(handle)
