"""Troubleshooting protocol uses fixed categories, never exception payloads."""
from concurrent.futures import ThreadPoolExecutor
import errno
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from signal_export_beautifier.diagnostics import FAILURES, PHASES, failure_code, parse_activity, activity_description, result_lines
from signal_export_beautifier.pathrules import UnsafePathError
from signal_export_beautifier.acquisition import snapshot, map_files, FileActivity, worker_count, parse_workers
from signal_export_beautifier.securefs import SecureRoot, _access_error


class DiagnosticsTests(unittest.TestCase):
    def test_failure_classification_does_not_copy_exception_text(self):
        for error,expected in [
            (OSError(errno.ENOSPC,"SECRET_CANARY"),"disk-full"),
            (PermissionError("SECRET_CANARY"),"permission-denied"),
            (_access_error(PermissionError(errno.EACCES,"SECRET_CANARY"),"safe failure"),"permission-denied"),
            (_access_error(OSError(errno.EBUSY,"SECRET_CANARY"),"safe failure"),"resource-busy"),
            (OSError(errno.EMFILE,"SECRET_CANARY"),"resource-exhausted"),
            (RuntimeError("can\'t start new thread"),"resource-exhausted"),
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

    def test_parallel_map_bounded_order_serial_and_join(self):
        caller=threading.get_ident()
        self.assertEqual(map_files(lambda _:threading.get_ident(),range(8),multithreading=False),[caller]*8)
        barrier=threading.Barrier(2)
        lock=threading.Lock()
        active=peak=0
        def work(i):
            nonlocal active,peak
            with lock:
                active+=1
                peak=max(active,peak)
            try:
                if i<2:
                    barrier.wait(timeout=5)
                return i
            finally:
                with lock:
                    active-=1
        with patch("signal_export_beautifier.acquisition.ThreadPoolExecutor",wraps=ThreadPoolExecutor) as pool:
            self.assertEqual(map_files(work,range(20),multithreading=4),list(range(20)))
            self.assertEqual(pool.call_args.kwargs["max_workers"],4)
            self.assertGreaterEqual(peak,2)
            self.assertLessEqual(peak,4)
            self.assertEqual(active,0)
            def fail(i):
                if i==0:
                    raise OSError("synthetic worker failure")
                return work(i+2)
            with self.assertRaises(OSError):
                map_files(fail,range(20),multithreading=4)
            self.assertEqual(active,0)

    def test_default_and_explicit_worker_counts(self):
        self.assertEqual(worker_count(),8)
        self.assertEqual(worker_count(False),1)
        self.assertEqual(parse_workers("128"),128)
        self.assertEqual(parse_workers("256"),256)
        for value in (0,-1,257,1.5,"128",None):
            with self.subTest(value=value),self.assertRaises(ValueError):
                worker_count(value)
        for value in ("0","257","1.5","bad"):
            with self.assertRaises(ValueError):
                parse_workers(value)
        with patch("signal_export_beautifier.acquisition.ThreadPoolExecutor",wraps=ThreadPoolExecutor) as pool:
            self.assertEqual(map_files(abs,range(-140,0)),list(range(140,0,-1)))
            self.assertEqual(pool.call_args.kwargs["max_workers"],8)
            self.assertEqual(map_files(abs,range(-140,0),multithreading=128),list(range(140,0,-1)))
            self.assertEqual(pool.call_args.kwargs["max_workers"],128)
            pool.reset_mock()
            self.assertEqual(map_files(abs,[-1],multithreading=1),[1])
            pool.assert_not_called()

    def test_thread_safe_progress_and_new_protocol(self):
        events=[]
        counter=FileActivity(lambda *v,force=False:events.append(v),"verify-archive-files",64,64)
        def work(i):
            counter.advance(1)
            counter.finished()
        map_files(work,range(64))
        counter.report(force=True)
        self.assertEqual(events[-1],("verify-archive-files",64,64,64,64))
        self.assertEqual([e[1] for e in events],sorted(e[1] for e in events))
        self.assertEqual([e[3] for e in events],sorted(e[3] for e in events))
        self.assertEqual(parse_activity("Activity: verify-archive-files 64 64 64 64"),events[-1])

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
        profile="\n".join(result_lines("inspect",3,{"status":"inspected","source_profile":{
            "metadata_version":"integer:2","header_version":"SECRET_CANARY","supported":False}}))
        self.assertIn("metadata=integer:2",profile)
        self.assertIn("header=unknown",profile)
        self.assertNotIn("SECRET_CANARY",profile)
        self.assertIn("raw preservation only",profile)
        recovered="\n".join(result_lines("inspect",3,{"status":"inspected","source_profile":{
            "metadata_version":"missing","header_version":"decimal-string:1","supported":False,"recoverable":True},
            "conversation_ids":["PRIVATE_CANARY"]}))
        self.assertIn("Explicit best effort required",recovered)
        self.assertIn("Conversation candidates: 1",recovered)
        self.assertNotIn("raw preservation only",recovered)
        self.assertNotIn("PRIVATE_CANARY",recovered)
        self.assertIn("Verified raw preservation","\n".join(result_lines("build",3,{"status":"valid-incomplete"},"incomplete")))

    def test_resolved_output_path_is_not_logged(self):
        lines="\n".join(result_lines("export",0,{"status":"valid-complete","output_adjusted":True,
                                             "output_path":"PRIVATE_PATH_CANARY"}))
        self.assertIn("existing directory retained",lines)
        self.assertNotIn("PRIVATE_PATH_CANARY",lines)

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
