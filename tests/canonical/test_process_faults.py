"""Actual subprocess termination and OS-level lock contention on synthetic data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from signal_export_beautifier.generation import build_archive, verify_current
from signal_export_beautifier.private_workspace import PrivateDirectory
from signal_export_beautifier.generation import open_archive


CHILD = r"""
import os
from pathlib import Path
import sys
from signal_export_beautifier.generation import build_archive
source, archive, stage = sys.argv[1:]
def crash(point):
    if point == stage:
        os._exit(87)
build_archive(Path(source),Path(archive),fault=crash)
"""

LOCK_CHILD = r"""
import sys,time
from pathlib import Path
from signal_export_beautifier.generation import open_archive
with open_archive(Path(sys.argv[1])) as root, root.lock_file("LOCK"):
    print("locked",flush=True)
    time.sleep(120)
"""


class ProcessFaultTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.source=self.base/"source"
        self.source.mkdir()
        (self.source/"metadata.json").write_bytes(b'{"version":1}\n')
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
              {"chat":{"id":"2","recipientId":"1"}},
              {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1000","outgoing":{},
                           "standardMessage":{"text":{"body":"before crash"}}}}]
        self.main=self.source/"main.jsonl"
        self.main.write_bytes(b"".join(json.dumps(r,separators=(",",":")).encode()+b"\n" for r in rows))
        self.archive=self.base/"archive"
        _,self.original=build_archive(self.source,self.archive)
        rows[-1]["chatItem"]["standardMessage"]["text"]["body"]="after crash"
        self.main.write_bytes(b"".join(json.dumps(r,separators=(",",":")).encode()+b"\n" for r in rows))
        self.env=dict(os.environ)
        self.env["PYTHONPATH"]=str(Path(__file__).resolve().parents[2]/"src")

    def test_terminated_process_preserves_pointer_and_releases_lock(self):
        for stage in ("candidate-created","objects-copied","records-written","manifest-written",
                      "candidate-verified","pointer-staged"):
            with self.subTest(stage=stage):
                run=subprocess.run([sys.executable,"-c",CHILD,str(self.source),str(self.archive),stage],
                                   env=self.env,capture_output=True,timeout=45)
                self.assertEqual(run.returncode,87,run.stderr.decode(errors="replace"))
                self.assertEqual(verify_current(self.archive).manifest_sha256,self.original.manifest_sha256)
        _,new=build_archive(self.source,self.archive)
        self.assertEqual(new.status,"valid-complete")
        self.assertNotEqual(new.manifest_sha256,self.original.manifest_sha256)

    def test_concurrent_writer_rejected_then_recovers_after_termination(self):
        child=subprocess.Popen([sys.executable,"-c",LOCK_CHILD,str(self.archive)],
                               env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),"locked")
            contender=subprocess.run([sys.executable,"-c",CHILD,str(self.source),str(self.archive),"no-crash"],
                                     env=self.env,capture_output=True,timeout=45)
            self.assertNotEqual(contender.returncode,0)
            self.assertEqual(verify_current(self.archive).manifest_sha256,self.original.manifest_sha256)
        finally:
            child.kill()
            child.communicate(timeout=10)
        _,result=build_archive(self.source,self.archive)
        self.assertEqual(result.status,"valid-complete")
