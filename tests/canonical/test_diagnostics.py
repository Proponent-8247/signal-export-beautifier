"""Troubleshooting protocol uses fixed categories, never exception payloads."""
import errno
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from signal_export_beautifier.diagnostics import FAILURES, PHASES, failure_code
from signal_export_beautifier.pathrules import UnsafePathError


class DiagnosticsTests(unittest.TestCase):
    def test_failure_classification_does_not_copy_exception_text(self):
        for error,expected in [
            (OSError(errno.ENOSPC,"SECRET_CANARY"),"disk-full"),
            (PermissionError("SECRET_CANARY"),"permission-denied"),
            (UnsafePathError("destination is inside source"),"overlap"),
            (ValueError("SECRET_CANARY"),"invalid-input"),
        ]:
            self.assertEqual(failure_code(error),expected)
            self.assertNotIn("SECRET_CANARY",FAILURES[expected])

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
