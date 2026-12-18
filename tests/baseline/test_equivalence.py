"""Tests for the nominal equivalence tool itself."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from compare_nominal import compare_nominal, differences, snapshot


class Equivalence(unittest.TestCase):
    def test_frozen_baseline_self_comparison(self):
        script = Path(os.environ["SEB_BASELINE_ROOT"]) / "signal-export-beautifier.py"
        self.assertEqual(compare_nominal(script, script),
                         {"missing": [], "added": [], "changed": []})

    def test_only_documented_volatile_fields_are_normalized(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b = root / "a", root / "b"
            for p, timestamp, text in ((a, "time-a", "same"), (b, "time-b", "same")):
                (p / "resources/js").mkdir(parents=True)
                (p / ".signal-export-beautifier").write_text(timestamp, encoding="utf-8")
                data = {"exportInfo": {"generatedAt": timestamp, "generatedDateText": timestamp},
                        "messagesByChat": {"c1": [{"text": text}]}}
                (p / "resources/js/data.js").write_text(
                    "window.SIGNAL_EXPORT_DATA = " + json.dumps(data) + ";",
                    encoding="utf-8")
            self.assertEqual(snapshot(a, normalize=True), snapshot(b, normalize=True))
            data["messagesByChat"]["c1"][0]["text"] = "changed"
            (b / "resources/js/data.js").write_text(
                "window.SIGNAL_EXPORT_DATA = " + json.dumps(data) + ";",
                encoding="utf-8")
            self.assertEqual(differences(snapshot(a, normalize=True), snapshot(b, normalize=True)),
                             {"missing": [], "added": [], "changed": ["resources/js/data.js"]})

    def test_added_missing_and_changed_are_distinct(self):
        self.assertEqual(differences({"a": "1", "b": "2"}, {"b": "3", "c": "4"}),
                         {"missing": ["a"], "added": ["c"], "changed": ["b"]})
