"""Verified unchanged-input reuse, invalidation and clean rebuild equivalence."""
import json
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from signal_export_beautifier.derivative import projection_cache_key
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.generation import build_archive, verify_current
from signal_export_beautifier.manifest import InvalidArchive, preservation_cache_key


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "metadata.json").write_bytes(b'{"version":1}\n')
        self.rows = [
            {"version":"1"},
            {"recipient":{"id":"1","self":{}}},
            {"chat":{"id":"2","recipientId":"1"}},
            {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1000",
                         "outgoing":{},"standardMessage":{"text":{"body":"synthetic"}}}},
        ]
        self.write()
        self.archive = self.root / "archive"

    def write(self):
        (self.source / "main.jsonl").write_bytes(b"".join(
            json.dumps(r,separators=(",",":")).encode()+b"\n" for r in self.rows))

    def test_verified_reuse_and_clean_equivalence(self):
        original, result = build_archive(self.source,self.archive)
        reused, cached = build_archive(self.source,self.archive,reuse_verified=True)
        self.assertEqual(original,reused)
        self.assertEqual(result.manifest_sha256,cached.manifest_sha256)
        clean, rebuilt = build_archive(self.source,self.root/"clean")
        self.assertEqual(cached.manifest_sha256,rebuilt.manifest_sha256)
        self.assertEqual(cached.manifest["cache_key"],
                         preservation_cache_key(cached.manifest["source_sha256"]))
        self.assertEqual(len(list((self.archive/"generations").iterdir())),1)

    def test_change_and_deletion_invalidate(self):
        extra = self.source/"extra.bin"
        extra.write_bytes(b"test-only")
        original, _ = build_archive(self.source,self.archive)
        extra.unlink()
        after_delete, _ = build_archive(self.source,self.archive,reuse_verified=True)
        self.assertNotEqual(original,after_delete)
        self.rows[-1]["chatItem"]["standardMessage"]["text"]["body"]="changed"
        self.write()
        changed, _ = build_archive(self.source,self.archive,reuse_verified=True)
        self.assertNotEqual(changed,after_delete)

    def test_corrupt_cache_refused(self):
        generation, _ = build_archive(self.source,self.archive)
        path = self.archive/"generations"/generation/"canonical.jsonl"
        path.write_bytes(path.read_bytes()+b"{}\n")
        with self.assertRaises(InvalidArchive):
            build_archive(self.source,self.archive,reuse_verified=True)
        self.assertFalse(verify_current(self.archive).valid)

    def test_projection_cache_identity_binds_scope_and_policy(self):
        policy = ProjectionPolicy(("b", "a"))
        key = lambda p=policy, m="0"*64, s="1"*64, f=("html","jsonl"): projection_cache_key(m,s,p,f)
        baseline = key()
        self.assertEqual(baseline, key(replace(policy,conversation_ids=("a","b")),f=("jsonl","html")))
        for changed in (
            replace(policy,conversation_ids=("a",)),
            replace(policy,mode="private-viewer"),
            replace(policy,include_media=True),
            replace(policy,hide_owner=False),
            replace(policy,redact_literals=("synthetic literal",)),
            replace(policy,best_effort=True),
        ):
            self.assertNotEqual(baseline,key(changed))
        self.assertNotEqual(baseline,key(m="2"*64))
        self.assertNotEqual(baseline,key(s="2"*64))
        self.assertNotEqual(baseline,key(f=("jsonl",)))
        redacted = replace(policy,redact_literals=("x","xx"))
        self.assertEqual(key(redacted),key(replace(redacted,redact_literals=("xx","x","x"))))
        with self.assertRaises(InvalidArchive):
            key(m="invalid")
