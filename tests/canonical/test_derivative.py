import json
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
import unittest

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.verify_derivative import verify_derivative
from signal_export_beautifier.manifest import wire
from test_generation import fixture, row


class DerivativeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.source=self.base/"source"
        self.archive=self.base/"archive"
        self.destination=self.base/"view"
        self.blob=fixture(self.source)
        with (self.source/"main.jsonl").open("ab") as f:
            for item in [
                {"recipient":{"id":"9","contact":{"username":"UNRELATED_PRIVATE_CANARY"}}},
                {"chat":{"id":"10","recipientId":"9"}},
                {"chatItem":{"chatId":"10","authorId":"9","dateSent":"1700000000002",
                             "incoming":{},"standardMessage":{"text":{"body":"UNRELATED_MESSAGE_CANARY"}}}},
                {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000003",
                             "outgoing":{},"standardMessage":{"text":{"body":"<script>alert(1)</script>"}}}},
            ]:
                f.write(row(item))
        _, self.result=build_archive(self.source,self.archive)
        self.chat=self.result.manifest["namespace"]+":conversation:2"

    def test_serial_parallel_derivative_equivalence(self):
        policy=ProjectionPolicy((self.chat,),include_media=True)
        serial=self.base/"serial"
        one=export_bundle(self.archive,serial,policy,original_source=self.source,multithreading=False)
        two=export_bundle(self.archive,self.destination,policy,original_source=self.source,multithreading=True)
        self.assertEqual(one.status,"valid-complete")
        self.assertEqual(one.manifest_sha256,two.manifest_sha256)
        self.assertEqual(verify_derivative(self.destination,multithreading=False).manifest_sha256,two.manifest_sha256)

    def test_scoped_both_formats_media_closure_and_move(self):
        policy=ProjectionPolicy((self.chat,), include_media=True)
        result=export_bundle(self.archive,self.destination,policy, original_source=self.source)
        self.assertEqual(result.status,"valid-complete")
        self.assertEqual(result.manifest["summary"]["message_count"],2)
        for p in self.destination.rglob("*"):
            if p.is_file():
                data=p.read_bytes()
                self.assertNotIn(b"UNRELATED_PRIVATE_CANARY",data)
                self.assertNotIn(b"UNRELATED_MESSAGE_CANARY",data)
                self.assertNotIn(self.result.manifest["namespace"].encode(),data)
        messages=[json.loads(x) for x in (self.destination/"messages.jsonl").read_bytes().splitlines()]
        self.assertEqual(messages[-1]["body"],"<script>alert(1)</script>")
        self.assertNotIn(b"<script>alert(1)</script>",(self.destination/"chunk-0.js").read_bytes())
        self.assertEqual(list((self.destination/"media").iterdir())[0].name,self.blob+".bin")
        moved=self.base/"moved"
        self.destination.rename(moved)
        self.assertEqual(verify_derivative(moved,expected_sha256=result.manifest_sha256).status,"valid-complete")
        self.assertEqual(verify_derivative(moved,expected_sha256="0"*64).status,"invalid")

    def test_redaction_html_only_and_refuse_overwrite(self):
        policy=ProjectionPolicy((self.chat,),redact_literals=("synthetic",))
        result=export_bundle(self.archive,self.destination,policy,formats=("html",), original_source=self.source)
        self.assertEqual(result.status,"valid-complete")
        self.assertFalse((self.destination/"media").exists())
        self.assertFalse((self.destination/"messages.jsonl").exists())
        self.assertIn(b"[redacted]",(self.destination/"chunk-0.js").read_bytes())
        self.assertNotIn(b"synthetic",(self.destination/"search.js").read_bytes())
        with self.assertRaises(FileExistsError):
            export_bundle(self.archive,self.destination,policy, original_source=self.source)
        self.assertEqual(verify_derivative(self.destination).status,"valid-complete")

    def test_jsonl_only_and_tamper(self):
        result=export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,)),formats=("jsonl",), original_source=self.source)
        self.assertEqual(result.status,"valid-complete")
        self.assertFalse((self.destination/"export.html").exists())
        (self.destination/"messages.jsonl").write_bytes(b"{}\n")
        self.assertEqual(verify_derivative(self.destination).status,"invalid")

    def test_rehashed_derivative_with_false_media_signature_is_invalid(self):
        result=export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,),include_media=True),
                             formats=("jsonl",), original_source=self.source)
        self.assertEqual(result.status,"valid-complete")
        path=self.destination/"messages.jsonl"
        messages=[json.loads(line) for line in path.read_bytes().splitlines()]
        blob=messages[0]["attachments"][0]["blob"]
        self.assertEqual(blob["signature"],"png")
        blob["signature"]="jpeg"
        altered=b"".join(wire(message) for message in messages)
        path.write_bytes(altered)
        manifest_path=self.destination/"manifest.json"
        manifest=json.loads(manifest_path.read_bytes())
        for entry in manifest["files"]:
            if entry["path"]=="messages.jsonl":
                entry.update(length=len(altered),sha256=sha256(altered).hexdigest())
        manifest_path.write_bytes(wire(manifest))
        result=verify_derivative(self.destination)
        self.assertEqual(result.status,"invalid")
        self.assertIn("referenced media signature mismatch",result.reason)

    def test_rehashed_complete_derivative_cannot_claim_incomplete_message(self):
        export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,)),formats=("jsonl",), original_source=self.source)
        path=self.destination/"messages.jsonl"
        rows=[json.loads(line) for line in path.read_bytes().splitlines()]
        rows[0]["interpretation"]="incomplete"
        altered=b"".join(wire(row) for row in rows)
        path.write_bytes(altered)
        manifest_path=self.destination/"manifest.json"
        manifest=json.loads(manifest_path.read_bytes())
        for entry in manifest["files"]:
            if entry["path"]=="messages.jsonl":
                entry.update(length=len(altered),sha256=sha256(altered).hexdigest())
        manifest_path.write_bytes(wire(manifest))
        result=verify_derivative(self.destination)
        self.assertEqual(result.status,"invalid")
        self.assertIn("complete derivative contains incomplete message",result.reason)

    def test_rehashed_complete_derivative_cannot_claim_unrequested_media_available(self):
        export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,)),formats=("jsonl",), original_source=self.source)
        path=self.destination/"messages.jsonl"
        rows=[json.loads(line) for line in path.read_bytes().splitlines()]
        rows[0]["attachments"][0]["state"]="unavailable"
        altered=b"".join(wire(row) for row in rows)
        path.write_bytes(altered)
        manifest_path=self.destination/"manifest.json"
        manifest=json.loads(manifest_path.read_bytes())
        for entry in manifest["files"]:
            if entry["path"]=="messages.jsonl":
                entry.update(length=len(altered),sha256=sha256(altered).hexdigest())
        manifest_path.write_bytes(wire(manifest))
        result=verify_derivative(self.destination)
        self.assertEqual(result.status,"invalid")
        self.assertIn("attachment contradicts media policy",result.reason)

    def test_source_guard_required_and_detached_cannot_write_into_original(self):
        policy=ProjectionPolicy((self.chat,))
        before={p.relative_to(self.source).as_posix() for p in self.source.rglob("*")}
        with self.assertRaises(ValueError):
            export_bundle(self.archive,self.destination,policy)
        with self.assertRaises(ValueError):
            export_bundle(self.archive,self.destination,policy,original_source=self.source,detached_source=True)
        nested=self.source/"nested"
        nested.mkdir()
        before.add("nested")
        with self.assertRaises(ValueError):
            export_bundle(self.archive,nested/"new-view",policy,detached_source=True)
        other=self.base/"other"
        fixture(other)
        with self.assertRaises(ValueError):
            export_bundle(self.archive,nested/"new-view",policy,original_source=other)
        self.assertEqual({p.relative_to(self.source).as_posix() for p in self.source.rglob("*")},before)
        self.assertFalse(self.destination.exists())
        self.assertEqual(export_bundle(self.archive,self.destination,policy,detached_source=True).status,"valid-complete")

    def test_fault_no_publication(self):
        def fault(stage):
            if stage=="derivative-verified":raise OSError("synthetic failure")
        with self.assertRaises(OSError):
            export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,)),fault=fault, original_source=self.source)
        self.assertFalse(self.destination.exists())

    def test_private_viewer_audit_is_verified_and_share_excludes_it(self):
        result=export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,),mode="private-viewer"),
                             original_source=self.source)
        self.assertEqual(result.status,"valid-complete")
        rows=[json.loads(line) for line in (self.destination/"messages.jsonl").read_bytes().splitlines()]
        self.assertTrue(all("audit" in row for row in rows))
        self.assertEqual(verify_derivative(self.destination).status,"valid-complete")

    def test_verified_long_text_is_content_even_without_media_opt_in(self):
        import base64
        raw="Full long body with SECRET_TEXT and 😀".encode("utf-8")
        digest=sha256(raw).hexdigest()
        folder=self.source/"files"/digest[:2];folder.mkdir(parents=True,exist_ok=True)
        (folder/digest).write_bytes(raw)
        item={"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000004","outgoing":{},
              "standardMessage":{"text":{"body":"Full long","bodyRanges":[{"start":0,"length":4,"style":"BOLD"}]},
              "longText":{"locatorInfo":{"plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode(),"size":len(raw)}}}}}
        with (self.source/"main.jsonl").open("ab") as stream:stream.write(row(item))
        archive=self.base/"long-archive"
        _,result=build_archive(self.source,archive)
        chat=result.manifest["namespace"]+":conversation:2"
        exported=export_bundle(archive,self.destination,ProjectionPolicy((chat,)),original_source=self.source)
        self.assertEqual(exported.status,"valid-complete")
        rows=[json.loads(line) for line in (self.destination/"messages.jsonl").read_bytes().splitlines()]
        self.assertEqual(rows[-1]["body"],raw.decode())
        self.assertEqual(rows[-1]["body_completeness"],"full-long-text")
        self.assertEqual(rows[-1]["body_ranges"],[{"start":0,"length":4,"style":"BOLD"}])
        self.assertFalse((self.destination/"media").exists())
        redacted=self.base/"redacted"
        export_bundle(archive,redacted,ProjectionPolicy((chat,),redact_literals=("SECRET_TEXT",)),original_source=self.source)
        self.assertNotIn(b"SECRET_TEXT",(redacted/"messages.jsonl").read_bytes())
        self.assertNotIn(b"SECRET_TEXT",(redacted/"search.js").read_bytes())

    def test_long_text_missing_or_invalid_is_explicitly_incomplete(self):
        import base64
        from signal_export_beautifier.projection import IncompleteProjection
        for invalid in (False,True):
            with self.subTest(invalid=invalid):
                source=self.base/("invalid-text" if invalid else "missing-text")
                shutil.copytree(self.source,source)
                raw=b"\xff\xfe"
                digest=sha256(raw).hexdigest()
                if invalid:
                    folder=source/"files"/digest[:2];folder.mkdir(parents=True,exist_ok=True)
                    (folder/digest).write_bytes(raw)
                with (source/"main.jsonl").open("ab") as stream:
                    stream.write(row({"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000004","outgoing":{},
                        "standardMessage":{"text":{"body":"Inline fallback"},
                        "longText":{"locatorInfo":{"plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode(),"size":len(raw)}}}}}))
                archive=self.base/("invalid-archive" if invalid else "missing-archive")
                _,result=build_archive(source,archive,best_effort=True)
                chat=result.manifest["namespace"]+":conversation:2"
                destination=self.base/("invalid-view" if invalid else "missing-view")
                with self.assertRaises(IncompleteProjection):
                    export_bundle(archive,destination,ProjectionPolicy((chat,)),original_source=source)
                self.assertFalse(destination.exists())
                export=export_bundle(archive,destination,ProjectionPolicy((chat,),best_effort=True),original_source=source)
                self.assertEqual(export.status,"valid-incomplete")
                messages=[json.loads(line) for line in (destination/"messages.jsonl").read_bytes().splitlines()]
                self.assertEqual(messages[-1]["body"],"Inline fallback")
                self.assertEqual(messages[-1]["body_completeness"],"long-text-unavailable")
                self.assertFalse((destination/"media").exists())
                self.assertEqual(verify_derivative(destination).status,"valid-incomplete")

    def test_private_revision_path_preserves_source_position(self):
        def revision(chat,body,sent):
            return {"chatId":chat,"authorId":"1","dateSent":sent,"outgoing":{},
                    "standardMessage":{"text":{"body":body}}}
        root=revision("2","Parent","1700000000010")
        root["revisions"]=[revision("10","UNRELATED_REVISION","1700000000008"),
                           revision("2","Selected revision","1700000000009")]
        root["pinDetails"]={"pinnedAtTimestamp":"1700000000011","pinNeverExpires":True}
        with (self.source/"main.jsonl").open("ab") as stream:stream.write(row({"chatItem":root}))
        archive=self.base/"revision-archive"
        _,result=build_archive(self.source,archive,best_effort=True)
        chat=result.manifest["namespace"]+":conversation:2"
        exported=export_bundle(archive,self.destination,ProjectionPolicy((chat,),mode="private-viewer",best_effort=True),original_source=self.source)
        self.assertEqual(exported.status,"valid-incomplete")
        messages=[json.loads(line) for line in (self.destination/"messages.jsonl").read_bytes().splitlines()]
        self.assertEqual(len(messages[-1]["revisions"]),1)
        self.assertEqual(messages[-1]["revisions"][0]["audit"]["revision_path"],[1])
        self.assertTrue(messages[-1]["pin_details"]["never_expires"])
        self.assertNotIn(b"UNRELATED_REVISION",(self.destination/"messages.jsonl").read_bytes())

    def test_rehashed_html_complete_derivative_rejects_incomplete_row(self):
        from signal_export_beautifier.derivative_format import assignment
        result=export_bundle(self.archive,self.destination,ProjectionPolicy((self.chat,)),formats=("html",),original_source=self.source)
        path=self.destination/"chunk-0.js"
        raw=path.read_bytes();prefix=b"window.SEB_CHUNK = "
        self.assertTrue(raw.startswith(prefix))
        block=json.loads(raw[len(prefix):-2]);block["messages"][0]["interpretation"]="incomplete"
        altered=assignment("SEB_CHUNK",block);path.write_bytes(altered)
        manifest_path=self.destination/"manifest.json";manifest=json.loads(manifest_path.read_bytes())
        for entry in manifest["files"]:
            if entry["path"]==path.name:entry.update(length=len(altered),sha256=sha256(altered).hexdigest())
        manifest_path.write_bytes(wire(manifest))
        self.assertEqual(verify_derivative(self.destination,expected_sha256=result.manifest_sha256).status,"invalid")
        verdict=verify_derivative(self.destination)
        self.assertEqual(verdict.status,"invalid")
        self.assertIn("complete derivative contains incomplete message",verdict.reason)
