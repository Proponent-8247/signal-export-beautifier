"""Troubleshooting protocol uses fixed categories, never exception payloads."""
import errno
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from signal_export_beautifier.diagnostics import FAILURES, PHASES, failure_code, parse_activity, activity_description, result_lines
from signal_export_beautifier.pathrules import UnsafePathError
from signal_export_beautifier.acquisition import snapshot
from signal_export_beautifier.securefs import SecureRoot, _access_error


class DiagnosticsTests(unittest.TestCase):
    def test_failure_classification_does_not_copy_exception_text(self):
        for error,expected in [
            (OSError(errno.ENOSPC,"SECRET_CANARY"),"disk-full"),
            (PermissionError("SECRET_CANARY"),"permission-denied"),
            (_access_error(PermissionError(errno.EACCES,"SECRET_CANARY"),"safe failure"),"permission-denied"),
            (_access_error(OSError(errno.EBUSY,"SECRET_CANARY"),"safe failure"),"resource-busy"),
            (UnsafePathError("destination is inside source"),"overlap"),
            (ValueError("SECRET_CANARY"),"invalid-input"),
        ]:
            self.assertEqual(failure_code(error),expected)
            self.assertNotIn("SECRET_CANARY",FAILURES[expected])

    def test_measured_activity_and_protocol(self):
        with tempfile.TemporaryDirectory() as name:
            path=Path(name).resolve()
            (path/"metadata.json").write_bytes(b"123")
            (path/"main.jsonl").write_bytes(b"456789")
            events=[]
            def activity(*values,force=False):
                events.append(values)
            with SecureRoot(path) as root:
                inventory=snapshot(root,activity=activity)
            self.assertEqual(sum(entry.length for entry in inventory.files),9)
            self.assertEqual(events[-1],("scan-source",9,-1,2,-1))
            with SecureRoot(path) as root:
                snapshot(root,activity=activity,phase="recheck-source",expected=inventory)
            self.assertEqual(events[-1],("recheck-source",9,9,2,2))
            self.assertEqual(parse_activity("Activity: copy-source 9 9 2 2"),("copy-source",9,9,2,2))
            for value in ("Activity: copy-source 99 9 2 2","Activity: scan-source -1 -1 0 -1",
                          "Activity: scan-source SECRET_CANARY -1 0 -1","Activity: invalid 0 0 0 0"):
                self.assertIsNone(parse_activity(value))

    def test_phase_rate_eta_and_result_privacy(self):
        text=activity_description(("copy-source",2*1048576,8*1048576,1,4),2)
        self.assertIn("1.0 MiB/s",text)
        self.assertIn("ETA ~0:06",text)
        self.assertNotIn("ETA",activity_description(("scan-source",1048576,-1,1,-1),1))
        lines="\n".join(result_lines("plan",3,{"status":"planned","dispositions":{"interpreted":4,"retained-unknown":1},
            "incomplete_reasons":{"unknown-frame":1},"namespace":"SECRET_CANARY","conversation_ids":["SECRET_CANARY"]}))
        self.assertIn("1 incomplete",lines)
        self.assertIn("unknown-frame",lines)
        self.assertNotIn("SECRET_CANARY",lines)

    def test_named_home_rejected_without_traceback_or_path(self):
        run=subprocess.run([sys.executable,"-m","signal_export_beautifier","inspect",
                            "-i","~SECRET_CANARY","-troubleshoot"],capture_output=True,text=True)
        self.assertEqual(run.returncode,2)
        self.assertIn("valid local path",run.stderr)
        self.assertNotIn("Traceback",run.stderr)
        self.assertNotIn("SECRET_CANARY",run.stderr)

    def test_cli_diagnostic_protocol(self):
        with tempfile.TemporaryDirectory() as name:
            missing=Path(name).resolve()/"SECRET_CANARY"
            run=subprocess.run([sys.executable,"-m","signal_export_beautifier","inspect",
                                "-i",str(missing),"--progress","-troubleshoot"],
                               capture_output=True,text=True)
            self.assertNotEqual(run.returncode,0)
            self.assertIn("Diagnostic: missing-path",run.stderr)
            self.assertNotIn("SECRET_CANARY",run.stderr)
            self.assertEqual(run.stdout,"")
            for line in run.stderr.splitlines():
                if line.startswith("Progress: "):
                    self.assertIn(line[10:],PHASES)
