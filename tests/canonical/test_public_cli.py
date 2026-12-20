import contextlib
import io
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from signal_export_beautifier.cli import main
from signal_export_beautifier.manifest import wire
from test_generation import fixture


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.source=self.base/"source"
        self.archive=self.base/"archive"
        self.view=self.base/"view"

    def call(self,*args):
        stdout,stderr=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(stdout),contextlib.redirect_stderr(stderr):
            status=main([str(v) for v in args])
        return status,json.loads(stdout.getvalue()) if stdout.getvalue() else None,stderr.getvalue()

    def test_numeric_conversation_order_and_scoped_ids(self):
        fixture(self.source)
        ids=["1","6","25","61","100","1000","9007199254740992","9007199254740993","18446744073709551615"]
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}}]
        for index,ident in enumerate(reversed(ids),start=2):
            rows.extend([{"recipient":{"id":str(index),"contact":{"profileGivenName":"Contact "+str(index)}}},
                         {"chat":{"id":ident,"recipientId":str(index)}},
                         {"chatItem":{"chatId":ident,"authorId":"1","dateSent":str(index),
                                      "outgoing":{},"standardMessage":{"text":{"body":"Synthetic message"}}}}])
        (self.source/"main.jsonl").write_bytes(b"".join(wire(row) for row in rows))
        code,inspection,_=self.call("inspect","-i",self.source)
        self.assertEqual(code,0)
        self.assertEqual([key.rsplit(":",1)[-1] for key in inspection["conversation_ids"]],ids)
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive)[0],0)
        code,listing,_=self.call("list","-i",self.archive,"--labels")
        self.assertEqual(code,0)
        self.assertEqual([row["id"].rsplit(":",1)[-1] for row in listing["conversations"]],ids)
        self.assertEqual(self.call("export","-i",self.archive,"-o",self.view,"--all-chats",
                                   "--original-source",self.source,"--format","both")[0],0)
        raw=(self.view/"view.json").read_text(encoding="utf-8")
        meta=json.loads(raw)
        self.assertEqual([(c["id"],c["title"]) for c in meta["conversations"]],
                         [(f"chat-{i+1}",row["label"]) for i,row in enumerate(listing["conversations"])])
        self.assertNotIn(inspection["namespace"],raw)
        self.assertNotIn(ids[-1],raw)
        self.assertEqual(self.call("verify","-i",self.view)[0],0)

    def test_worker_count_cli_propagates_full_scan_and_recheck(self):
        fixture(self.source)
        from signal_export_beautifier.acquisition import map_files
        with patch("signal_export_beautifier.acquisition.map_files",wraps=map_files) as pool:
            for switches,expected in (([],8),(["-mt","128"],128),(["--workers","16"],16),
                                      (["-mt","128","--no-multithreading"],1),(["-mt","1"],1)):
                pool.reset_mock()
                code,_,_=self.call("plan","-i",self.source,"-o",self.archive,*switches)
                self.assertEqual(code,0)
                self.assertEqual([call.kwargs["multithreading"] for call in pool.call_args_list],[expected,expected])
            for value in ("0","-1","257","1.5","bad"):
                pool.reset_mock()
                with self.assertRaises(SystemExit) as error:
                    self.call("plan","-i",self.source,"-o",self.archive,"-mt",value)
                self.assertEqual(error.exception.code,2)
                pool.assert_not_called()
        self.assertFalse(self.archive.exists())

    def test_serial_cli_and_unsupported_source_profile(self):
        fixture(self.source)
        (self.source/"metadata.json").write_bytes(b'{"version":"2"}')
        code,report,_=self.call("inspect","-i",self.source,"--no-multithreading")
        self.assertEqual(code,3)
        self.assertEqual(report["source_profile"],{"metadata_version":"decimal-string:2","header_version":"decimal-string:1","supported":False})
        self.assertEqual(report["conversation_ids"],[])
        self.assertFalse(self.archive.exists())

    def test_missing_metadata_version_end_to_end_best_effort(self):
        fixture(self.source)
        metadata=self.source/"metadata.json"
        metadata.write_bytes(b'{"other":"PRIVATE_METADATA_CANARY"}')
        source_before=(metadata.read_bytes(),(self.source/"main.jsonl").read_bytes())
        code,report,_=self.call("inspect","-i",self.source)
        self.assertEqual(code,3)
        self.assertTrue(report["source_profile"]["recoverable"])
        self.assertEqual(report["incomplete_reasons"],{"missing-metadata-version":1})
        self.assertEqual(report["incomplete_records"],1)
        self.assertEqual(len(report["conversation_ids"]),1)
        code,strict,_=self.call("build","-i",self.source,"-o",self.archive)
        self.assertEqual(code,3)
        self.assertEqual(strict["status"],"refused-incomplete")
        self.assertFalse((self.archive/"CURRENT").exists())
        code,built,_=self.call("build","-i",self.source,"-o",self.archive,"--best-effort")
        self.assertEqual(code,3)
        self.assertEqual(built["status"],"valid-incomplete")
        self.assertEqual(self.call("verify","-i",self.archive)[0],3)
        code,listed,_=self.call("list","-i",self.archive)
        self.assertEqual(code,3)
        self.assertEqual(len(listed["conversations"]),1)
        self.assertEqual(self.call("export","-i",self.archive,"-o",self.view,"--all-chats",
                                   "--original-source",self.source)[0],3)
        self.assertFalse(self.view.exists())
        code,exported,_=self.call("export","-i",self.archive,"-o",self.view,"--all-chats",
                                  "--original-source",self.source,"--format","both","--best-effort")
        self.assertEqual(code,3)
        self.assertEqual(exported["status"],"valid-incomplete")
        self.assertEqual(self.call("verify","-i",self.view)[0],3)
        data=(self.view/"messages.jsonl").read_bytes()
        self.assertIn(b"synthetic",data)
        self.assertNotIn(b"PRIVATE_METADATA_CANARY",data)
        self.assertEqual((metadata.read_bytes(),(self.source/"main.jsonl").read_bytes()),source_before)

    def test_end_to_end_noninteractive(self):
        fixture(self.source)
        status,plan,_=self.call("plan","-i",self.source,"-o",self.archive)
        self.assertEqual(status,0)
        self.assertFalse(self.archive.exists())
        status,built,_=self.call("build","-i",self.source,"-o",self.archive,
                                 "--expect-source-sha256",plan["source_sha256"])
        self.assertEqual(status,0)
        status,listed,_=self.call("list","-i",self.archive)
        self.assertEqual(status,0)
        status,exported,_=self.call("export","-i",self.archive,"-o",self.view,
                                     "--chat",listed["conversations"][0]["id"],"--format","both","--original-source",self.source)
        self.assertEqual(status,0)
        self.assertEqual(self.call("verify","-i",self.view,"--expect-manifest-sha256",
                                    exported["manifest_sha256"])[0],0)
        self.assertEqual(self.call("verify","-i",self.archive)[0],0)
        self.assertEqual(self.call("recover","-i",self.archive)[0],0)
        code,version,_=self.call("export","-i",self.archive,"-o",self.view,"--all-chats","--original-source",self.source)
        self.assertEqual(code,0)
        sibling=Path(version["output_path"])
        self.assertEqual(sibling.parent,self.view.parent)
        self.assertNotEqual(sibling,self.view)
        self.assertTrue(version["output_adjusted"])
        self.assertEqual(self.call("verify","-i",self.view,"--expect-manifest-sha256",exported["manifest_sha256"])[0],0)
        self.assertEqual(self.call("verify","-i",sibling)[0],0)

    def test_preflight_and_plan_refuse_invalid_layout_before_snapshot(self):
        fixture(self.source)
        self.archive.mkdir()
        with patch("signal_export_beautifier.cli.snapshot",side_effect=AssertionError("must not hash")):
            self.assertEqual(self.call("preflight","-i",self.source,"-o",self.archive,"--archive")[0],0)
            (self.archive/"unrelated").write_bytes(b"keep")
            code,_,stderr=self.call("plan","-i",self.source,"-o",self.archive,"--troubleshoot")
            self.assertEqual(code,1)
            self.assertIn("Diagnostic: archive-layout",stderr)
            self.view.mkdir()
            code,planned,_=self.call("preflight","-i",self.source,"-o",self.view,"--troubleshoot")
            self.assertEqual(code,0)
            self.assertEqual(Path(planned["output_path"]).parent,self.view)
            self.assertTrue(planned["output_adjusted"])
            self.assertEqual(list(self.view.iterdir()),[])
        self.assertEqual((self.archive/"unrelated").read_bytes(),b"keep")

    def test_incompatible_archive_refused_before_source_hashing(self):
        fixture(self.source)
        code,built,_=self.call("build","-i",self.source,"-o",self.archive)
        self.assertEqual(code,0)
        pointer_path=self.archive/"CURRENT"
        pointer=json.loads(pointer_path.read_bytes())
        manifest_path=self.archive/"generations"/built["generation"]/"manifest.json"
        manifest=json.loads(manifest_path.read_bytes())
        manifest["application"]="v0.0.0"
        raw=wire(manifest)
        manifest_path.write_bytes(raw)
        pointer["manifest_sha256"]=sha256(raw).hexdigest()
        pointer_path.write_bytes(wire(pointer))
        old_pointer=pointer_path.read_bytes()
        with patch("signal_export_beautifier.cli.snapshot",side_effect=AssertionError("must not hash")), \
                patch("signal_export_beautifier.generation.snapshot",side_effect=AssertionError("must not hash")):
            for command,flags in (("preflight",["--archive"]),("plan",[]),("build",[])):
                code,_,stderr=self.call(command,"-i",self.source,"-o",self.archive,"--troubleshoot",*flags)
                self.assertEqual(code,1)
                self.assertIn("Diagnostic: unsupported-format",stderr)
            manifest_path.write_bytes(raw+b" ")
            code,_,stderr=self.call("plan","-i",self.source,"-o",self.archive,"--troubleshoot")
            self.assertEqual(code,1)
            self.assertIn("Diagnostic: verification-failed",stderr)
        self.assertEqual(pointer_path.read_bytes(),old_pointer)

    def test_existing_output_parent_and_prior_view_are_preserved(self):
        fixture(self.source)
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive)[0],0)
        self.view.mkdir()
        marker=self.view/"keep.txt"
        marker.write_bytes(b"unrelated")
        before=self.view.stat().st_mode
        code,output,_=self.call("export","-i",self.archive,"-o",self.view,"--all-chats","--original-source",self.source)
        self.assertEqual(code,0)
        first=Path(output["output_path"])
        self.assertEqual(first.parent,self.view)
        self.assertTrue(output["output_adjusted"])
        self.assertEqual(marker.read_bytes(),b"unrelated")
        self.assertEqual(self.view.stat().st_mode,before)
        manifest=(first/"manifest.json").read_bytes()
        code,next_version,_=self.call("export","-i",self.archive,"-o",first,"--all-chats","--original-source",self.source)
        self.assertEqual(code,0)
        second=Path(next_version["output_path"])
        self.assertEqual(second.parent,self.view)
        self.assertNotEqual(first,second)
        self.assertEqual((first/"manifest.json").read_bytes(),manifest)
        self.assertEqual(self.call("verify","-i",first,"--expect-manifest-sha256",output["manifest_sha256"])[0],0)
        self.assertEqual(self.call("verify","-i",second)[0],0)
        for protected in (self.source,self.archive,first/"nested"):
            code,_,stderr=self.call("preflight","-i",self.source,"-o",protected,"--archive-path",self.archive,"-troubleshoot")
            self.assertEqual(code,1)
            self.assertIn("Diagnostic: overlap",stderr)
        self.assertFalse((first/"nested").exists())
        self.assertEqual(marker.read_bytes(),b"unrelated")

    def test_output_preflight_rejects_archive_overlap_and_verification_role(self):
        fixture(self.source)
        with patch("signal_export_beautifier.cli.snapshot",side_effect=AssertionError("must not hash")):
            self.assertEqual(self.call("preflight","-i",self.source,"-o",self.view,"--archive-path",self.archive)[0],0)
            code,_,stderr=self.call("preflight","-i",self.source,"-o",self.archive,"--archive-path",self.archive,"-troubleshoot")
            self.assertEqual(code,1)
            self.assertIn("Diagnostic: overlap",stderr)
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive)[0],0)
        target=self.archive/"new-view"
        code,_,stderr=self.call("preflight","-i",self.source,"-o",target,"--archive-path",self.archive,"-troubleshoot")
        self.assertEqual(code,1)
        self.assertIn("Diagnostic: overlap",stderr)
        self.assertFalse(target.exists())
        for kind in ("html","jsonl"):
            view=self.base/kind
            self.assertEqual(self.call("export","-i",self.archive,"-o",view,"--all-chats","--original-source",self.source,"--format",kind)[0],0)
            self.assertEqual(self.call("verify","-i",view,"--kind","derivative")[0],0)
            code,_,stderr=self.call("verify","-i",view,"--kind","archive","-troubleshoot")
            self.assertEqual(code,1)
            self.assertIn("Diagnostic: directory-role",stderr)
        self.assertEqual(self.call("verify","-i",self.archive,"--kind","archive")[0],0)
        self.assertEqual(self.call("verify","-i",self.archive,"--kind","derivative")[0],1)

    def test_incomplete_exit_and_no_legacy_overwrite(self):
        fixture(self.source,unknown=True)
        code,inspection,_=self.call("inspect","-i",self.source)
        self.assertEqual(code,3)
        self.assertEqual(inspection["incomplete_records"],1)
        self.assertEqual(inspection["dispositions"]["retained-unknown"],1)
        self.assertEqual(inspection["incomplete_reasons"]["unknown-frame"],1)
        code,refused,_=self.call("build","-i",self.source,"-o",self.archive)
        self.assertEqual(code,3)
        self.assertEqual(refused["status"],"refused-incomplete")
        self.assertEqual(refused["incomplete_reasons"]["unknown-frame"],1)
        self.assertFalse((self.archive/"CURRENT").exists())
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive,"--best-effort")[0],3)
        self.assertEqual(self.call("verify","-i",self.archive)[0],3)
        self.view.mkdir()
        (self.view/".signal-export-beautifier").write_text("old")
        self.assertEqual(self.call("-i",self.source,"-o",self.view,"--all-chats")[0],2)
        self.assertTrue((self.view/".signal-export-beautifier").exists())

    def test_plan_change_refuses_before_writes(self):
        fixture(self.source)
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive,
                                   "--expect-source-sha256","0"*64)[0],1)
        self.assertFalse(self.archive.exists())

    def test_progress_keeps_json_stdout_and_does_not_disclose_paths(self):
        fixture(self.source)
        status,built,progress=self.call("build","-i",self.source,"-o",self.archive,"--progress")
        self.assertEqual(status,0)
        self.assertIn("Progress: inventory-frozen",progress)
        self.assertIn("Progress: candidate-verified",progress)
        self.assertNotIn(str(self.base),progress)
        status,exported,progress=self.call("export","-i",self.archive,"-o",self.view,
                                           "--all-chats","--progress","--original-source",self.source)
        self.assertEqual(status,0)
        self.assertIn("Progress: source-verified",progress)
        self.assertIn("Progress: derivative-verified",progress)
        self.assertNotIn(str(self.base),progress)
        self.assertEqual(exported["status"],"valid-complete")

    def test_private_labels_are_explicit_and_original_source_guard(self):
        fixture(self.source)
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive)[0],0)
        _,plain,_=self.call("list","-i",self.archive)
        self.assertNotIn("label",plain["conversations"][0])
        _,named,_=self.call("list","-i",self.archive,"--labels")
        self.assertEqual(named["conversations"][0]["label"],"You")
        target=self.source/"new-output"
        self.assertEqual(self.call("export","-i",self.archive,"-o",target,"--all-chats",
                                   "--original-source",self.source)[0],1)
        self.assertFalse(target.exists())
        self.assertEqual(self.call("export","-i",self.archive,"-o",self.view,"--all-chats",
                                   "--original-source",self.source)[0],0)

    def test_explicit_guard_and_json_stdin_selection(self):
        fixture(self.source)
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive)[0],0)
        _,listed,_=self.call("list","-i",self.archive)
        chat=listed["conversations"][0]["id"]
        with self.assertRaises(SystemExit) as refused:
            self.call("export","-i",self.archive,"-o",self.view,"--all-chats")
        self.assertEqual(refused.exception.code,2)
        with patch("sys.stdin",io.StringIO(json.dumps([chat,chat]))):
            self.assertEqual(self.call("export","-i",self.archive,"-o",self.view,"--chat-stdin",
                                       "--original-source",self.source)[0],1)
        self.assertFalse(self.view.exists())
        with patch("sys.stdin",io.StringIO(json.dumps([chat]))):
            self.assertEqual(self.call("export","-i",self.archive,"-o",self.view,"--chat-stdin",
                                       "--original-source",self.source)[0],0)

    def test_standalone_call_listing_and_both_derivatives(self):
        self.source.mkdir()
        (self.source/"metadata.json").write_bytes(b'{"version":1}')
        rows=[{"version":"1"},{"recipient":{"id":"5","callLink":{"name":"Synthetic room","rootKey":"PRIVATE_KEY_CANARY"}}},
              {"adHocCall":{"callId":"1","recipientId":"5","state":"GENERIC","callTimestamp":"123"}}]
        (self.source/"main.jsonl").write_text("".join(json.dumps(row)+"\n" for row in rows),encoding="utf-8")
        self.assertEqual(self.call("build","-i",self.source,"-o",self.archive)[0],0)
        _,listed,_=self.call("list","-i",self.archive,"--labels")
        self.assertEqual(len(listed["conversations"]),1)
        self.assertTrue(listed["conversations"][0]["id"].endswith(":call-link:5"))
        self.assertEqual(listed["conversations"][0]["label"],"Synthetic room")
        self.assertEqual(self.call("export","-i",self.archive,"-o",self.view,"--all-chats",
                                   "--original-source",self.source,"--format","both")[0],0)
        row=json.loads((self.view/"messages.jsonl").read_bytes())
        self.assertEqual(row["event"]["type"],"adHocCall")
        self.assertIsNone(row["author_id"])
        for path in self.view.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"PRIVATE_KEY_CANARY",path.read_bytes())
