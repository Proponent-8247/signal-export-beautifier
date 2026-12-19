import os
from pathlib import Path
import tempfile
import subprocess
import unittest

from signal_export_beautifier.securefs import SecureRoot, UnsafePathError
from signal_export_beautifier.private_workspace import PrivateDirectory, SessionArchive, publish_directory


class PrivateWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()

    def test_session_archive_only_removes_its_owned_workspace(self):
        source=self.base/"source"
        source.mkdir()
        (source/"main.jsonl").write_bytes(b"untouched")
        with SecureRoot(self.base) as parent, SecureRoot(source) as original:
            session=SessionArchive.create(parent,original)
        with PrivateDirectory.open(session.path) as workspace:
            with workspace.subdirectory("archive",create=True) as archive:
                archive.write_bytes("LOCK",b"0")
                archive.write_bytes("foreign",b"keep")
            workspace.write_bytes("unrelated",b"keep")
        with self.assertRaises(OSError):
            session.remove()
        self.assertEqual((session.path/"unrelated").read_bytes(),b"keep")
        (session.path/"unrelated").unlink()
        with self.assertRaises(OSError):
            session.remove()
        self.assertEqual((session.archive/"foreign").read_bytes(),b"keep")
        (session.archive/"foreign").unlink()
        moved=session.path.with_name("moved-session")
        session.path.rename(moved)
        with SecureRoot(self.base) as parent:
            with PrivateDirectory.create(parent,session.path.name) as replacement:
                replacement.write_bytes("unrelated",b"keep")
        with self.assertRaises(OSError):
            session.remove()
        self.assertEqual((session.path/"unrelated").read_bytes(),b"keep")
        (session.path/"unrelated").unlink()
        session.path.rmdir()
        moved.rename(session.path)
        session.remove()
        self.assertFalse(session.path.exists())
        self.assertEqual((source/"main.jsonl").read_bytes(),b"untouched")

    def test_private_exclusive_files_and_nested_directory(self):
        with SecureRoot(self.base) as parent, PrivateDirectory.create(parent, "private") as directory:
            directory.write_bytes("record", b"private synthetic bytes")
            with directory.read_file("record") as stream:
                self.assertEqual(stream.read(), b"private synthetic bytes")
            with self.assertRaises(OSError):
                directory.write_bytes("record", b"must not overwrite")
            with directory.subdirectory("objects", create=True) as objects:
                objects.write_bytes("digest", b"blob")
                with objects.read_file("digest") as stream:
                    self.assertEqual(stream.read(), b"blob")
            if os.name != "nt":
                self.assertEqual(directory.path.stat().st_mode & 0o777, 0o700)
                self.assertEqual((directory.path / "record").stat().st_mode & 0o777, 0o600)

    def test_existing_ordinary_directory_and_file_permissions_unchanged(self):
        path=self.base/"ordinary"
        path.mkdir(mode=0o755)
        record=path/"record"
        record.write_bytes(b"existing synthetic bytes")
        if os.name!="nt":
            path.chmod(0o755)
            record.chmod(0o644)
            before=(path.stat().st_mode,record.stat().st_mode)
        else:
            before=subprocess.check_output(["icacls",str(path)])
        with PrivateDirectory.open(path) as directory:
            with directory.read_file("record") as stream:
                self.assertEqual(stream.read(),b"existing synthetic bytes")
        if os.name!="nt":
            self.assertEqual((path.stat().st_mode,record.stat().st_mode),before)
        else:
            self.assertEqual(subprocess.check_output(["icacls",str(path)]),before)

    def test_atomic_pointer_and_no_overwrite(self):
        with SecureRoot(self.base) as parent, PrivateDirectory.create(parent, "private") as directory:
            directory.write_bytes("old", b"old pointer")
            directory.write_bytes("candidate", b"new pointer")
            with self.assertRaises(OSError):
                directory.rename_file("candidate", "old")
            with directory.read_file("old") as stream:
                self.assertEqual(stream.read(), b"old pointer")
            directory.rename_file("candidate", "old", replace=True)
            with directory.read_file("old") as stream:
                self.assertEqual(stream.read(), b"new pointer")

    def test_lock_contention_and_reuse(self):
        with SecureRoot(self.base) as parent, PrivateDirectory.create(parent, "private") as directory:
            directory.write_bytes("LOCK", b"0")
            with directory.lock_file("LOCK"):
                with self.assertRaises(OSError):
                    with directory.lock_file("LOCK"):
                        self.fail("second lock acquired")
            with directory.lock_file("LOCK"):
                pass

    def test_unsafe_leaf_rejected(self):
        with SecureRoot(self.base) as parent, PrivateDirectory.create(parent, "private") as directory:
            for name in ("../outside", "a/b", "NUL", "x:alternate"):
                with self.assertRaises(UnsafePathError):
                    directory.write_bytes(name, b"canary")
            self.assertFalse((self.base / "outside").exists())


    def test_publish_directory_without_replacing_destination(self):
        with SecureRoot(self.base) as parent:
            with PrivateDirectory.create(parent, "stage") as stage:
                stage.write_bytes("record", b"synthetic")
                identity = stage.root.identity
            with PrivateDirectory.create(parent, "existing"):
                pass
            with self.assertRaises(FileExistsError):
                publish_directory(parent, "stage", "existing", identity)
            publish_directory(parent, "stage", "published", identity)
            self.assertFalse((self.base / "stage").exists())
            self.assertEqual((self.base / "published" / "record").read_bytes(), b"synthetic")

    def test_mutable_parent_refuses_creation_and_publication(self):
        with SecureRoot(self.base) as parent:
            with PrivateDirectory.create(parent, "stage") as stage:
                stage.write_bytes("record", b"synthetic")
                identity = stage.root.identity
            if os.name == "nt":
                subprocess.run(["icacls", str(self.base), "/grant", "*S-1-1-0:(M)"],
                               check=True, capture_output=True)
            else:
                self.base.chmod(0o777)
            try:
                with self.assertRaises(OSError):
                    PrivateDirectory.create(parent, "forbidden")
                with self.assertRaises(OSError):
                    publish_directory(parent, "stage", "forbidden", identity)
                self.assertFalse((self.base / "forbidden").exists())
                self.assertEqual((self.base / "stage" / "record").read_bytes(), b"synthetic")
            finally:
                if os.name == "nt":
                    subprocess.run(["icacls", str(self.base), "/remove:g", "*S-1-1-0"],
                                   check=True, capture_output=True)
                else:
                    self.base.chmod(0o700)
            with self.assertRaises(OSError):
                publish_directory(parent, "stage", "wrong", (0, 0))
            self.assertFalse((self.base / "wrong").exists())
            publish_directory(parent, "stage", "published", identity)
            self.assertEqual((self.base / "published" / "record").read_bytes(), b"synthetic")

    def test_owner_rights_alias_on_protected_parent(self):
        # CPython's Windows mkdir(0700) creates an OWNER RIGHTS ACE on
        # supported versions. A verified trusted owner is not a stranger.
        own = self.base / "owner-controlled"
        own.mkdir(mode=0o700)
        with SecureRoot(own) as parent:
            with PrivateDirectory.create(parent, "private") as private:
                private.write_bytes("record", b"synthetic")
                self.assertEqual((private.path / "record").read_bytes(), b"synthetic")
