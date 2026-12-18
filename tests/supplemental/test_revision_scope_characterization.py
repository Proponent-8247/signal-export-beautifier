"""A nested revision must never import unselected conversation bytes."""
import base64
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from signal_export_beautifier.canonical import CanonicalReader
from signal_export_beautifier.generation import build_archive
from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.projection import ProjectionPolicy, IncompleteProjection
from signal_export_beautifier.relationships import RelationshipIndex
from signal_export_beautifier.manifest import read_canonical


def row(value):
    return json.dumps(value,separators=(",",":")).encode()+b"\n"


class RevisionScopeTests(unittest.TestCase):
    repaired = os.environ["SEB_EXPECT_REPAIRED"] == "1"
    def test_private_retains_conflicting_revision_but_share_excludes_entire_subtree(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name).resolve()
            source=root/"source"
            source.mkdir()
            (source/"metadata.json").write_bytes(b'{"version":1}\n')
            blob=b"SCOPE_UNRELATED_MEDIA_CANARY"
            digest=sha256(blob).hexdigest()
            media=source/"files"/digest[:2]
            media.mkdir(parents=True)
            (media/(digest+".bin")).write_bytes(blob)
            revision={"chatId":"9","authorId":"3","dateSent":"1000","incoming":{},
                      "standardMessage":{"text":{"body":"SCOPE_UNRELATED_REVISION_CANARY"},
                          "attachments":[{"pointer":{"locatorInfo":{"size":len(blob),
                              "plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}}]}}
            parent={"chatId":"2","authorId":"1","dateSent":"2000","outgoing":{},
                    "standardMessage":{"text":{"body":"selected parent"}},
                    "revisions":[revision]}
            rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
                  {"recipient":{"id":"3","contact":{"username":"SCOPE_UNRELATED_PROFILE_CANARY"}}},
                  {"chat":{"id":"2","recipientId":"1"}},{"chat":{"id":"9","recipientId":"3"}},
                  {"chatItem":parent}]
            main=b"".join(row(item) for item in rows)
            (source/"main.jsonl").write_bytes(main)
            reader=CanonicalReader(io.BytesIO(b'{"version":1}\n'),io.BytesIO(main))
            records=list(reader.records())
            if self.repaired:
                self.assertIn("revision-context-conflict",records[-1].diagnostics)
                self.assertEqual(records[-1].payload["revisions"][0]["revision_context_status"],"conflict")
            self.assertEqual(records[-1].payload["revisions"][0]["body"],"SCOPE_UNRELATED_REVISION_CANARY")
            archive=root/"archive"
            generation,result=build_archive(source,archive,best_effort=True)
            print("SEB-032 private status:",result.status,flush=True)
            if self.repaired:
                self.assertEqual(result.status,"valid-incomplete")
            self.assertEqual(result.manifest["media_statuses"],{"resolved":1})
            chat=result.manifest["namespace"]+":conversation:2"
            if self.repaired:
                with self.assertRaises(IncompleteProjection):
                    export_bundle(archive,root/"strict",ProjectionPolicy((chat,),include_media=True))
            view=root/"view"
            exported=export_bundle(archive,view,ProjectionPolicy((chat,),include_media=True,best_effort=True))
            payloads=[file.read_bytes() for file in view.rglob("*") if file.is_file()]
            leaks={token.decode(): any(token in value for value in payloads)
                   for token in (b"SCOPE_UNRELATED_REVISION_CANARY", b"SCOPE_UNRELATED_PROFILE_CANARY",
                                 b"SCOPE_UNRELATED_MEDIA_CANARY")}
            print("SEB-032 derivative status:",exported.status,"scope leaks:",leaks,flush=True)
            if self.repaired:
                self.assertEqual(exported.status,"valid-incomplete")
                self.assertIn("revision-context-conflict",exported.manifest["summary"]["warnings"])
                self.assertFalse((view/"media").exists())
                self.assertFalse(any(leaks.values()))
                self.assertEqual(json.loads((view/"messages.jsonl").read_bytes())["revisions"],[])
            else:
                self.assertTrue(all(leaks.values()))

    def test_conflicting_revision_is_not_a_quote_target(self):
        revision={"chatId":"9","authorId":"3","dateSent":"1000","incoming":{},
                  "standardMessage":{"text":{"body":"invalid revision"}}}
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
              {"recipient":{"id":"3","contact":{}}},{"chat":{"id":"2","recipientId":"1"}},
              {"chat":{"id":"9","recipientId":"3"}},
              {"chatItem":{"chatId":"2","authorId":"1","dateSent":"2000","outgoing":{},
                           "standardMessage":{"text":{"body":"parent"}},"revisions":[revision]}},
              {"chatItem":{"chatId":"9","authorId":"3","dateSent":"3000","incoming":{},
                           "standardMessage":{"text":{"body":"quote"},
                                              "quote":{"authorId":"3","targetSentTimestamp":"1000"}}}}]
        reader=CanonicalReader(io.BytesIO(b'{"version":1}\n'),io.BytesIO(b"".join(row(v) for v in rows)))
        records=list(reader.records())
        index=RelationshipIndex.build(reader.namespace,records)
        quote=index.resolve(records[-1]).payload["quote"]
        print("SEB-032 quote resolution:",quote["resolution"],flush=True)
        self.assertEqual(quote["resolution"],"unresolved" if self.repaired else "resolved")
        if self.repaired:
            self.assertIsNone(quote["target_ref"])
        else:
            self.assertIsNotNone(quote["target_ref"])
