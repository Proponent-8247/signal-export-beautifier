"""Synthetic before/after characterization of signature metadata validation."""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive
from signal_export_beautifier.manifest import wire
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.verify_derivative import verify_derivative
from signal_export_beautifier.version import APP_VERSION


class SignatureCharacterization(unittest.TestCase):
    def exercise(self, conflict):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve()
            source=root/"source"
            source.mkdir()
            (source/"metadata.json").write_bytes(b'{"version":1}\n')
            data=b"\x89PNG\r\n\x1a\nsynthetic signature only"
            digest=sha256(data).hexdigest()
            media=source/"files"/digest[:2]
            media.mkdir(parents=True)
            (media/(digest+".bin")).write_bytes(data)
            pointer={"pointer":{"locatorInfo":{"size":len(data),
                     "plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}}
            rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
                  {"chat":{"id":"2","recipientId":"1"}},
                  {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000001",
                   "outgoing":{},"standardMessage":{"text":{"body":"synthetic"},
                   "attachments":[pointer,pointer] if conflict else [pointer]}}}]
            (source/"main.jsonl").write_bytes(b"".join(wire(row) for row in rows))
            archive=root/"archive"
            _, result=build_archive(source,archive)
            self.assertEqual(result.status,"valid-complete")
            view=root/"view"
            result=export_bundle(archive,view,ProjectionPolicy(
                (result.manifest["namespace"]+":conversation:2",),include_media=True),formats=("jsonl",))
            self.assertEqual(result.status,"valid-complete")
            path=view/"messages.jsonl"
            messages=[json.loads(line) for line in path.read_bytes().splitlines()]
            self.assertEqual(len(messages[0]["attachments"]),2 if conflict else 1)
            self.assertEqual(messages[0]["attachments"][-1]["blob"]["signature"],"png")
            messages[0]["attachments"][-1]["blob"]["signature"]="jpeg"
            altered=b"".join(wire(row) for row in messages)
            path.write_bytes(altered)
            mp=view/"manifest.json"
            manifest=json.loads(mp.read_bytes())
            for entry in manifest["files"]:
                if entry["path"]=="messages.jsonl":
                    entry.update(length=len(altered),sha256=sha256(altered).hexdigest())
            mp.write_bytes(wire(manifest))
            observed=verify_derivative(view)
            expected="invalid" if os.environ["SEB_EXPECT_REJECTION"]=="1" else "valid-complete"
            print("version",APP_VERSION,"conflict",conflict,"expected",expected,
                  "observed",observed.status,"reason",observed.reason,flush=True)
            self.assertEqual(observed.status,expected)

    def test_false_observed_signature(self):
        self.exercise(False)

    def test_conflicting_signatures_for_same_digest(self):
        self.exercise(True)
