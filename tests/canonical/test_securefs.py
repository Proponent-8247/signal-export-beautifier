import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from signal_export_beautifier.canonical import SourceChangedError
from signal_export_beautifier.securefs import SecureRoot, UnsafePathError, preflight_destination


class SecureSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.source = self.base / "source"
        self.source.mkdir()
        (self.source / "sub").mkdir()
        (self.source / "sub" / "file.bin").write_bytes(b"synthetic-source")
        (self.base / "outside.bin").write_bytes(b"external-canary")

    def test_read_and_handle_relative_enumeration(self):
        with SecureRoot(self.source) as root:
            self.assertEqual(root.listdir(), ("sub",))
            self.assertEqual(root.listdir("sub"), ("file.bin",))
            with root.open_file("sub/file.bin") as stream:
                self.assertEqual(stream.read(), b"synthetic-source")
                self.assertFalse(stream.writable())

    def test_reject_traversal_and_nonportable_names(self):
        with SecureRoot(self.source) as root:
            for name in ("../outside.bin", "/outside.bin", "sub/../../outside.bin",
                         r"sub\file.bin", "C:/outside.bin", "//server/share",
                         "sub//file.bin", "sub/./file.bin", "sub/NUL.txt",
                         "sub/COM1", "sub/file.bin:stream", "sub/file.bin."):
                with self.subTest(name=name), self.assertRaises(UnsafePathError):
                    with root.open_file(name):
                        self.fail("unsafe path opened")
            with self.assertRaises(UnsafePathError):
                with root.open_file("sub"):
                    self.fail("directory opened as file")

    def test_hardlink_rejected(self):
        try:
            os.link(self.base / "outside.bin", self.source / "hard")
        except OSError:
            self.skipTest("filesystem cannot create hardlinks")
        with SecureRoot(self.source) as root, self.assertRaises(UnsafePathError):
            with root.open_file("hard"):
                self.fail("hardlink opened")

    def test_symlink_escape_and_root_alias_rejected(self):
        try:
            (self.source / "link").symlink_to(self.base / "outside.bin")
            (self.base / "alias").symlink_to(self.source, target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with SecureRoot(self.source) as root, self.assertRaises(UnsafePathError):
            with root.open_file("link"):
                self.fail("symlink opened")
        with self.assertRaises(UnsafePathError):
            with SecureRoot(self.base / "alias"):
                self.fail("symlink root accepted")

    @unittest.skipUnless(os.name == "nt", "Windows junction test")
    def test_windows_junction_escape(self):
        target = self.base / "external"
        target.mkdir()
        (target / "canary.bin").write_bytes(b"external-canary")
        junction = self.source / "junction"
        result = subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(junction),
                                 str(target)], capture_output=True, check=False)
        if result.returncode:
            self.skipTest("junction creation unavailable")
        try:
            with SecureRoot(self.source) as root, self.assertRaises(UnsafePathError):
                with root.open_file("junction/canary.bin"):
                    self.fail("junction escape")
        finally:
            junction.rmdir()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO test")
    def test_fifo_rejected_before_read(self):
        os.mkfifo(self.source / "pipe")
        with SecureRoot(self.source) as root, self.assertRaises(UnsafePathError):
            with root.open_file("pipe"):
                self.fail("FIFO opened")

    def test_destination_overlap_both_directions(self):
        with SecureRoot(self.source) as root:
            for destination in (self.source, self.source / "new", self.source / "sub", self.base):
                with self.subTest(destination=destination.name), self.assertRaises(UnsafePathError):
                    preflight_destination(root, destination)
            preflight_destination(root, self.base / "new-output")

    def test_changed_file_detected_or_write_prevented(self):
        target = self.source / "sub" / "file.bin"
        with SecureRoot(self.source) as root:
            try:
                with root.open_file("sub/file.bin") as stream:
                    self.assertEqual(stream.read(), b"synthetic-source")
                    try:
                        target.write_bytes(b"changed")
                    except PermissionError:
                        return  # Windows file handle prohibits write sharing.
                    self.assertNotEqual(target.read_bytes(), b"synthetic-source")
            except SourceChangedError:
                return
            self.fail("mutation not detected")

    def test_rename_replacement_detected_or_prevented(self):
        target = self.source / "sub" / "file.bin"
        with SecureRoot(self.source) as root:
            try:
                with root.open_file("sub/file.bin") as stream:
                    try:
                        target.rename(self.source / "sub" / "moved")
                    except PermissionError:
                        return
                    target.write_bytes(b"external-canary")
                    self.assertEqual(stream.read(), b"synthetic-source")
            except SourceChangedError:
                return
            self.fail("path replacement not detected")
