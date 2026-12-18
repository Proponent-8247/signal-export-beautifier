"""Exact-candidate Linux environment checks using only bounded synthetic data."""
import base64
from contextlib import contextmanager
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive, inspect_recovery, verify_current
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.verify_archive import verify_generation


def cli(*args, expected=0):
    result=subprocess.run([sys.executable,"-m","signal_export_beautifier",*map(str,args)],
                          capture_output=True,text=True,timeout=90)
    print("CLI",args[0],"exit",result.returncode,flush=True)
    assert result.returncode==expected,(args[0],result.returncode,result.stderr)
    if expected:
        assert not result.stdout.strip(),result.stdout
        return None
    return json.loads(result.stdout)


def inventory(path):
    return {str(p.relative_to(path)):sha256(p.read_bytes()).hexdigest()
            for p in path.rglob("*") if p.is_file()}


def source_rows(source, data=None):
    message={"text":{"body":"isolated synthetic message"}}
    if data is not None:
        digest=sha256(data).hexdigest()
        media=source/"files"/digest[:2]
        media.mkdir(parents=True)
        (media/(digest+".bin")).write_bytes(data)
        message["attachments"]=[{"pointer":{"locatorInfo":{"size":len(data),
            "plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}}]
    rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
          {"chat":{"id":"2","recipientId":"1"}},
          {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000001",
                       "outgoing":{},"standardMessage":message}}]
    (source/"main.jsonl").write_bytes(b"".join(
        json.dumps(row,separators=(",",":")).encode()+b"\n" for row in rows))


@contextmanager
def fill(capped):
    reserve=capped/"test-space-reservation"
    stat=os.statvfs(capped)
    available=stat.f_bavail*stat.f_frsize
    assert available>2*1024**2,available
    try:
        with reserve.open("xb") as stream:
            os.posix_fallocate(stream.fileno(),0,available-512*1024)
        stat=os.statvfs(capped)
        free=stat.f_bavail*stat.f_frsize
        assert 0<=free<=512*1024,free
        print("Free test filesystem bytes before operation:",free,flush=True)
        yield
    finally:
        reserve.unlink(missing_ok=True)


def expect_enospc(operation):
    try:
        operation()
    except OSError as error:
        print("Actual filesystem exception errno:",error.errno,flush=True)
        assert error.errno==errno.ENOSPC,repr(error)
    else:
        raise AssertionError("Expected real ENOSPC")


def main():
    capped=Path(sys.argv[1]).resolve()
    assert os.geteuid()!=0
    assert os.readlink("/proc/self/ns/net")!=sys.argv[2]
    assert {name for _,name in socket.if_nameindex()}=={"lo"}
    for family,address in ((socket.AF_INET,("192.0.2.1",443)),
                           (socket.AF_INET6,("2001:db8::1",443,0,0))):
        try:
            with socket.socket(family,socket.SOCK_STREAM) as conn:
                conn.settimeout(2)
                conn.connect(address)
        except OSError as error:
            assert error.errno in {errno.ENETUNREACH,errno.EHOSTUNREACH,
                                   errno.EAFNOSUPPORT,errno.EPROTONOSUPPORT} or (
                    family==socket.AF_INET6 and error.errno==errno.EADDRNOTAVAIL),repr(error)
            print("Isolated IP connection denied:",family,error.errno,flush=True)
        else:
            raise AssertionError("Unexpected network connectivity")
    assert os.path.ismount(capped)
    stat=os.statvfs(capped)
    assert stat.f_blocks*stat.f_frsize==32*1024**2
    assert capped.stat().st_uid==os.geteuid()
    print("Unprivileged disconnected namespace, 32 MiB disposable tmpfs",flush=True)
    with tempfile.TemporaryDirectory(dir=capped.parent) as name:
        root=Path(name)
        source=root/"source"
        source.mkdir()
        (source/"metadata.json").write_bytes(b'{"version":1}\n')
        source_rows(source)
        first_source=inventory(source)
        archive=capped/"archive"
        cli("inspect","-i",source)
        plan=cli("plan","-i",source,"-o",archive)
        first=cli("build","-i",source,"-o",archive,"--expect-source-sha256",plan["source_sha256"])
        assert first["status"]=="valid-complete"
        first_digest=first["manifest_sha256"]
        pointer=(archive/"CURRENT").read_bytes()
        listing=cli("list","-i",archive)
        chat=listing["conversations"][0]["id"]
        initial_view=root/"offline-view"
        initial=cli("export","-i",archive,"-o",initial_view,"--chat",chat,"--format","both")
        assert cli("verify","-i",initial_view,"--expect-manifest-sha256",initial["manifest_sha256"])["status"]=="valid-complete"
        assert cli("verify","-i",archive,"--expect-manifest-sha256",first_digest)["status"]=="valid-complete"
        cli("recover","-i",archive)
        assert inventory(source)==first_source
        print("Offline CLI inspect/plan/build/list/export/verify/recover passed",flush=True)

        data=sha256(b"synthetic limited-filesystem fixture").digest()*(4*1024**2//32)
        source_rows(source,data)
        second_source=inventory(source)
        with fill(capped):
            expect_enospc(lambda: build_archive(source,archive))
            cli("build","-i",source,"-o",archive,expected=1)
            assert (archive/"CURRENT").read_bytes()==pointer
            assert verify_current(archive,expected_sha256=first_digest).status=="valid-complete"
        recovered=inspect_recovery(archive)
        assert recovered==inspect_recovery(archive)
        assert any(not row["current"] and row["status"]=="invalid" for row in recovered)
        assert inventory(source)==second_source
        second=cli("build","-i",source,"-o",archive)
        assert second["status"]=="valid-complete"
        assert second["manifest_sha256"]!=first_digest
        assert verify_generation(archive/"generations"/first["generation"],
                                 expected_sha256=first_digest).status=="valid-complete"
        second_pointer=(archive/"CURRENT").read_bytes()
        print("Actual rebuild ENOSPC: original pointer and data preserved; retry passed",flush=True)

        chat=cli("list","-i",archive)["conversations"][0]["id"]
        view=capped/"view"
        with fill(capped):
            expect_enospc(lambda: export_bundle(archive,view,ProjectionPolicy((chat,),include_media=True)))
            cli("export","-i",archive,"-o",view,"--chat",chat,"--include-media",expected=1)
            assert not view.exists()
            assert (archive/"CURRENT").read_bytes()==second_pointer
            assert verify_current(archive,expected_sha256=second["manifest_sha256"]).status=="valid-complete"
        final=cli("export","-i",archive,"-o",view,"--chat",chat,"--format","both","--include-media")
        assert cli("verify","-i",view,"--expect-manifest-sha256",final["manifest_sha256"])["status"]=="valid-complete"
        assert (view/"media"/(sha256(data).hexdigest()+".bin")).read_bytes()==data
        assert inventory(source)==second_source
        print("Actual derivative ENOSPC: no final publication; verified retry and unchanged original bytes",flush=True)


if __name__=="__main__":
    main()
