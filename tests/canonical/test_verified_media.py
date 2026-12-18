import base64
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from signal_export_beautifier.acquisition import snapshot, copy_inventory_file, verify_snapshot
from signal_export_beautifier.canonical import SourceChangedError
from signal_export_beautifier.verified_media import identify_signature, resolve_media
from signal_export_beautifier.securefs import SecureRoot


class VerifiedMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve() / "source"
        self.path.mkdir()
        (self.path / "metadata.json").write_bytes(b'{"version":1}')
        (self.path / "main.jsonl").write_bytes(b'{"version":"1"}\n')
        self.data = b"\x89PNG\r\n\x1a\nsynthetic-signature"
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.directory = self.path / "files" / self.digest[:2]
        self.directory.mkdir(parents=True)
        self.file = self.directory / (self.digest + ".png")
        self.file.write_bytes(self.data)
        self.attachment = {"plaintext_hash": base64.b64encode(bytes.fromhex(self.digest)).decode(),
                           "declared_size": len(self.data), "name": "untrusted-name.html",
                           "mime": "text/html"}

    def test_passive_container_signature_evidence(self):
        self.assertEqual(identify_signature(b"RIFF"+b"\x00"*4+b"WAVE"),"wav")
        self.assertEqual(identify_signature(b"\x1a\x45\xdf\xa3"+b"synthetic"),"ebml")
        self.assertEqual(identify_signature(b"<svg onload='active()'/>"),"unknown")
        self.assertEqual(identify_signature(b"<html><script>active()</script>"),"unknown")
        self.assertEqual(identify_signature(b"%PDF-1.7"),"pdf")

    def test_digest_size_and_copy_verified(self):
        with SecureRoot(self.path) as root:
            sink = io.BytesIO()
            result = resolve_media(root, self.attachment, sink=sink)
            self.assertEqual(result.status, "resolved")
            self.assertEqual(result.observed_sha256, self.digest)
            self.assertEqual(result.signature, "png")
            self.assertTrue(result.copied)
            self.assertEqual(sink.read(), self.data)

    def test_hash_and_size_mismatch_are_terminal(self):
        self.file.write_bytes(b"X" * len(self.data))
        (self.directory / "untrusted-name.html").write_bytes(self.data)
        with SecureRoot(self.path) as root:
            sink = io.BytesIO()
            self.assertEqual(resolve_media(root, self.attachment, sink=sink).status, "mismatch")
            self.assertEqual(sink.getvalue(), b"")
            self.file.write_bytes(self.data)
            altered = dict(self.attachment, declared_size=0)
            self.assertEqual(resolve_media(root, altered, sink=sink).status, "mismatch")

    def test_duplicate_digest_candidates_stay_ambiguous(self):
        (self.directory / (self.digest + ".other")).write_bytes(self.data)
        with SecureRoot(self.path) as root:
            self.assertEqual(resolve_media(root, self.attachment).status, "ambiguous")

    def test_no_media_and_encrypted_digest_do_not_read(self):
        root = Mock()
        self.assertEqual(resolve_media(root, self.attachment, requested=False).status, "not-requested")
        self.assertEqual(resolve_media(root, {"encrypted_digest": self.attachment["plaintext_hash"]}).status,
                         "unresolved")
        root.listdir.assert_not_called()
        root.open_file.assert_not_called()

    def test_filename_size_never_matches(self):
        self.file.unlink()
        (self.directory / "untrusted-name.html").write_bytes(self.data)
        with SecureRoot(self.path) as root:
            self.assertEqual(resolve_media(root, self.attachment).status, "absent")

    def test_symlink_candidate_rejected(self):
        outside = self.path.parent / "outside"
        outside.write_bytes(self.data)
        self.file.unlink()
        try:
            self.file.symlink_to(outside)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with SecureRoot(self.path) as root:
            self.assertEqual(resolve_media(root, self.attachment).status, "rejected-unsafe")

    def test_existing_sink_never_overwritten(self):
        sink = io.BytesIO(b"previous")
        with SecureRoot(self.path) as root, self.assertRaises(ValueError):
            resolve_media(root, self.attachment, sink=sink)
        self.assertEqual(sink.getvalue(), b"previous")

    def test_exact_inventory_and_changed_source(self):
        with SecureRoot(self.path) as root:
            reduced = snapshot(root, include_media=False)
            self.assertEqual(len(reduced.files), 2)
            full = snapshot(root)
            self.assertEqual(len(full.files), 3)
            self.assertNotEqual(full.sha256, reduced.sha256)
            entry = next(e for e in full.files if e.name.startswith("files/"))
            sink = io.BytesIO()
            copy_inventory_file(root, entry, sink)
            self.assertEqual(sink.read(), self.data)
            verify_snapshot(root, full)
            self.file.write_bytes(b"changed")
            with self.assertRaises(SourceChangedError):
                verify_snapshot(root, full)
