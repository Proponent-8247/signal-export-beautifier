import base64
import errno
from contextlib import contextmanager
from unittest.mock import patch
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
import tempfile
import unittest

from signal_export_beautifier.generation import (build_archive, inspect_recovery,
    promote_generation, quarantine_generation, verify_current, IncompleteArchive)
from signal_export_beautifier.manifest import parse_manifest, parse_pointer, wire
from signal_export_beautifier.verify_archive import verify_generation
from signal_export_beautifier.private_workspace import PrivateDirectory


def row(value):
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"


def fixture(directory, *, missing=False, unknown=False):
    directory.mkdir()
    (directory / "metadata.json").write_bytes(b'{"version":1}\r\n')
    data = b"\x89PNG\r\n\x1a\nsynthetic"
    digest = sha256(data).hexdigest()
    location = directory / "files" / digest[:2]
    location.mkdir(parents=True)
    if not missing:
        (location / (digest + ".png")).write_bytes(data)
        (directory / "duplicate.bin").write_bytes(data)
    rows = [{"version":"1"}, {"recipient":{"id":"1","self":{}}},
            {"chat":{"id":"2","recipientId":"1"}},
            {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000001",
                         "outgoing":{},"standardMessage":{"text":{"body":"synthetic"},
                         "attachments":[{"pointer":{"locatorInfo":{"size":len(data),
                             "plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}}]}}}]
    if unknown:
        rows.append({"future":{"secret":"synthetic unknown"}})
    (directory / "main.jsonl").write_bytes(b"".join(row(item) for item in rows))
    return digest


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.source = self.base / "source"
        self.destination = self.base / "archive"

    def test_build_deduplicate_and_verify(self):
        digest = fixture(self.source)
        generation, result = build_archive(self.source, self.destination)
        self.assertEqual(result.status, "valid-complete")
        self.assertEqual(verify_current(self.destination).status, "valid-complete")
        self.assertEqual(result.manifest["media_statuses"], {"resolved":1})
        objects = self.destination / "generations" / generation / "objects"
        self.assertEqual(len(list(objects.iterdir())), 3)
        self.assertEqual(sha256((objects / digest).read_bytes()).hexdigest(), digest)
        self.assertEqual(verify_current(self.destination, expected_sha256="0"*64).status, "invalid")

    def test_serial_parallel_archive_equivalence_and_worker_failure(self):
        fixture(self.source)
        for number in range(19):
            (self.source/f"blob-{number}.bin").write_bytes(bytes([number])*8192)
        serial=self.base/"serial"
        a,one=build_archive(self.source,serial,multithreading=False)
        b,two=build_archive(self.source,self.destination,multithreading=True)
        self.assertEqual(one.status,"valid-complete")
        self.assertEqual(one.manifest_sha256,two.manifest_sha256)
        self.assertEqual(verify_current(self.destination,multithreading=False).manifest_sha256,two.manifest_sha256)
        previous=(self.destination/"CURRENT").read_bytes()
        from signal_export_beautifier.generation import copy_inventory_file
        def fail(source,entry,sink,**kwargs):
            if entry.name=="blob-3.bin":
                raise OSError("synthetic worker failure")
            return copy_inventory_file(source,entry,sink,**kwargs)
        with patch("signal_export_beautifier.generation.copy_inventory_file",side_effect=fail):
            with self.assertRaises(OSError):
                build_archive(self.source,self.destination,multithreading=True)
        self.assertEqual((self.destination/"CURRENT").read_bytes(),previous)
        self.assertEqual(verify_current(self.destination).status,"valid-complete")

    def test_empty_existing_archive_accepts_ordinary_permissions(self):
        fixture(self.source)
        self.destination.mkdir(mode=0o755)
        if os.name!="nt":
            self.destination.chmod(0o755)
            before=self.destination.stat().st_mode
        else:
            before=subprocess.check_output(["icacls",str(self.destination)])
        _,result=build_archive(self.source,self.destination)
        self.assertEqual(result.status,"valid-complete")
        self.assertEqual(verify_current(self.destination).status,"valid-complete")
        after=self.destination.stat().st_mode if os.name!="nt" else subprocess.check_output(["icacls",str(self.destination)])
        self.assertEqual(before,after)

    def test_bad_archive_layout_refused_before_hashing(self):
        fixture(self.source)
        self.destination.mkdir()
        unrelated=self.destination/"unrelated"
        unrelated.write_bytes(b"keep")
        with patch("signal_export_beautifier.generation.snapshot",side_effect=AssertionError("must not hash")):
            with self.assertRaises((OSError,ValueError)):
                build_archive(self.source,self.destination)
        self.assertEqual(unrelated.read_bytes(),b"keep")

    def test_build_has_single_final_full_reconciliation(self):
        fixture(self.source)
        phases=[]
        from signal_export_beautifier.generation import verify_snapshot
        with patch("signal_export_beautifier.generation.verify_snapshot",wraps=verify_snapshot) as check:
            _,result=build_archive(self.source,self.destination,fault=phases.append)
        self.assertEqual(result.status,"valid-complete")
        self.assertEqual(check.call_count,1)
        self.assertLess(phases.index("candidate-verified"),phases.index("source-reconciled"))
        self.assertLess(phases.index("source-reconciled"),phases.index("pointer-staged"))

    def test_source_mutation_at_reconciliation_hook_refused(self):
        fixture(self.source)
        original=(self.source/"main.jsonl").read_bytes()
        def fault(stage):
            if stage=="source-reconciled":
                (self.source/"main.jsonl").write_bytes(original+b"\n")
        with self.assertRaises((OSError,ValueError,RuntimeError)):
            build_archive(self.source,self.destination,fault=fault)
        self.assertFalse((self.destination/"CURRENT").exists())

    def test_strict_refusal_and_explicit_best_effort(self):
        fixture(self.source, missing=True, unknown=True)
        with self.assertRaises(IncompleteArchive):
            build_archive(self.source, self.destination)
        self.assertFalse((self.destination / "CURRENT").exists())
        candidates = inspect_recovery(self.destination)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["status"], "valid-incomplete")
        with self.assertRaises(IncompleteArchive):
            promote_generation(self.destination, candidates[0]["generation"],
                               candidates[0]["manifest_sha256"])
        promote_generation(self.destination, candidates[0]["generation"],
                           candidates[0]["manifest_sha256"], best_effort=True)
        self.assertEqual(verify_current(self.destination).status, "valid-incomplete")

    def test_fault_at_each_prepublication_stage_preserves_current(self):
        fixture(self.source)
        first, _ = build_archive(self.source, self.destination)
        original = (self.destination / "CURRENT").read_bytes()
        stages = ("inventory-frozen", "previous-verified", "candidate-created",
                  "objects-copied", "records-indexed", "records-written", "source-reconciled",
                  "manifest-written", "candidate-verified", "pointer-staged")
        for stage in stages:
            def fault(point):
                if point == stage:
                    raise OSError("synthetic interruption")
            with self.subTest(stage=stage), self.assertRaises(OSError):
                build_archive(self.source, self.destination, fault=fault)
            self.assertEqual((self.destination / "CURRENT").read_bytes(), original)
            self.assertEqual(verify_current(self.destination).status, "valid-complete")
        next_id, _ = build_archive(self.source, self.destination)
        self.assertNotEqual(next_id, first)
        self.assertTrue((self.destination / "generations" / first).exists())

    def test_tamper_missing_extra_and_forged_mapping(self):
        fixture(self.source)
        generation, result = build_archive(self.source, self.destination)
        root = self.destination / "generations" / generation
        original = (root / "canonical.jsonl").read_bytes()
        (root / "canonical.jsonl").write_bytes(original + b"{}\n")
        self.assertEqual(verify_current(self.destination).status, "invalid")
        (root / "canonical.jsonl").write_bytes(original)
        extra = root / "unexpected"
        extra.write_bytes(b"extra")
        self.assertEqual(verify_current(self.destination).status, "invalid")
        extra.unlink()
        rows = original.splitlines()
        first = json.loads(rows[0])
        first["raw"]["offset"] = 1
        forged = wire(first) + b"\n".join(rows[1:]) + b"\n"
        (root / "canonical.jsonl").write_bytes(forged)
        manifest = result.manifest
        for entry in manifest["files"]:
            if entry["path"] == "canonical.jsonl":
                entry.update(length=len(forged), sha256=sha256(forged).hexdigest())
        (root / "manifest.json").write_bytes(wire(manifest))
        self.assertEqual(verify_generation(root).status, "invalid")

    def test_source_mutation_and_overlap_rejected(self):
        fixture(self.source)
        with self.assertRaises(OSError):
            build_archive(self.source, self.source / "bad")
        def fault(point):
            if point == "candidate-verified":
                (self.source / "main.jsonl").write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            build_archive(self.source, self.destination, fault=fault)
        self.assertFalse((self.destination / "CURRENT").exists())


    def test_write_fsync_and_rename_faults_preserve_previous(self):
        fixture(self.source)
        first, original = build_archive(self.source, self.destination)
        pointer = (self.destination / "CURRENT").read_bytes()
        original_file = PrivateDirectory.create_file
        original_rename = PrivateDirectory.rename_file
        original_sync = PrivateDirectory.sync

        for target, number in (("canonical.jsonl", errno.ENOSPC),
                               ("manifest.json", errno.EACCES),
                               ("pending", errno.ENOSPC)):
            @contextmanager
            def create_fault(directory, name, **kwargs):
                if name == target or target == "pending" and name.startswith("pending-"):
                    with original_file(directory, name, **kwargs) as stream:
                        stream.write(b"partial")
                        raise OSError(number, "synthetic write failure")
                else:
                    with original_file(directory, name, **kwargs) as stream:
                        yield stream
                    return
                yield
            with self.subTest(target=target), patch.object(PrivateDirectory,"create_file",create_fault):
                with self.assertRaises(OSError):
                    build_archive(self.source,self.destination)
            self.assertEqual((self.destination/"CURRENT").read_bytes(),pointer)
            self.assertEqual(verify_current(self.destination).manifest_sha256,original.manifest_sha256)

        def rename_fault(directory,old,new,**kwargs):
            if new=="CURRENT":
                raise OSError(errno.EACCES,"synthetic rename failure")
            return original_rename(directory,old,new,**kwargs)

        with patch.object(PrivateDirectory,"rename_file",rename_fault):
            with self.assertRaises(OSError):
                build_archive(self.source,self.destination)
        self.assertEqual((self.destination/"CURRENT").read_bytes(),pointer)

        def sync_fault(directory):
            if directory.path.parent.name=="generations":
                raise OSError(errno.EIO,"synthetic generation flush failure")
            return original_sync(directory)
        with patch.object(PrivateDirectory,"sync",sync_fault):
            with self.assertRaises(OSError):
                build_archive(self.source,self.destination)
        self.assertEqual((self.destination/"CURRENT").read_bytes(),pointer)

        before=inspect_recovery(self.destination)
        self.assertEqual(before,inspect_recovery(self.destination))
        self.assertEqual(verify_current(self.destination).manifest_sha256,original.manifest_sha256)
        self.assertTrue((self.destination/"generations"/first).is_dir())
        self.assertEqual(build_archive(self.source,self.destination)[1].status,"valid-complete")


    def test_explicit_quarantine_is_non_destructive_and_pinned(self):
        fixture(self.source)
        original, result = build_archive(self.source,self.destination)
        def fault(stage):
            if stage=="candidate-created":
                raise OSError("synthetic staging interruption")
        with self.assertRaises(OSError):
            build_archive(self.source,self.destination,fault=fault)
        candidates=inspect_recovery(self.destination)
        invalid=[c for c in candidates if c["status"]=="invalid"]
        self.assertEqual(len(invalid),1)
        identifier=invalid[0]["generation"]
        with self.assertRaises(ValueError):
            quarantine_generation(self.destination,identifier,"0"*64)
        with self.assertRaises(ValueError):
            quarantine_generation(self.destination,original,result.manifest_sha256)
        output=quarantine_generation(self.destination,identifier,result.manifest_sha256)
        self.assertEqual(output["removed_bytes"],0)
        self.assertTrue((self.destination/"generations"/("quarantine-"+identifier)).is_dir())
        self.assertFalse((self.destination/"generations"/identifier).exists())
        self.assertEqual(verify_current(self.destination).manifest_sha256,result.manifest_sha256)
        self.assertEqual(inspect_recovery(self.destination),inspect_recovery(self.destination))
        self.assertIn("quarantined",{c["status"] for c in inspect_recovery(self.destination)})
        self.assertEqual(build_archive(self.source,self.destination)[1].status,"valid-complete")
