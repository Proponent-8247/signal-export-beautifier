"""A no-media derivative never opens unrequested private raw objects."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive, verify_current
from signal_export_beautifier.private_workspace import PrivateDirectory
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.manifest import InvalidArchive
from test_generation import fixture


class ProjectionVerificationTests(unittest.TestCase):
    def test_no_media_verifies_scope_without_reading_media_bytes(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve()
            source=root/"source"
            digest=fixture(source)
            archive=root/"archive"
            generation,built=build_archive(source,archive)
            target=archive/"generations"/generation/"objects"/digest
            target.write_bytes(b"tampered unrequested media")
            self.assertEqual(verify_current(archive).status,"invalid")
            original=PrivateDirectory.read_file
            opened=[]
            @contextmanager
            def guarded(directory,name):
                if directory.path.name=="objects":
                    opened.append(name)
                    if name==digest:
                        raise AssertionError("no-media derivative opened media bytes")
                with original(directory,name) as stream:
                    yield stream
            chat=built.manifest["namespace"]+":conversation:2"
            with patch.object(PrivateDirectory,"read_file",guarded):
                result=export_bundle(archive,root/"view",ProjectionPolicy((chat,)), original_source=source)
            self.assertTrue(opened)
            self.assertNotIn(digest,opened)
            self.assertEqual(result.status,"valid-complete")
            self.assertFalse((root/"view"/"media").exists())
            self.assertTrue(any("not reverified" in s for s in result.manifest["summary"]["notices"]))
            with self.assertRaises(InvalidArchive):
                export_bundle(archive,root/"media-view",ProjectionPolicy((chat,),include_media=True), original_source=source)
            self.assertFalse((root/"media-view").exists())

    def test_modified_canonical_records_still_rejected_without_media(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve()
            source=root/"source"
            fixture(source)
            archive=root/"archive"
            generation,built=build_archive(source,archive)
            canonical=archive/"generations"/generation/"canonical.jsonl"
            canonical.write_bytes(canonical.read_bytes()+b"{}\n")
            chat=built.manifest["namespace"]+":conversation:2"
            with self.assertRaises(InvalidArchive):
                export_bundle(archive,root/"view",ProjectionPolicy((chat,)), original_source=source)
            self.assertFalse((root/"view").exists())
