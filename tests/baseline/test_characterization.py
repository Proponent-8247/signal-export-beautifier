"""Characterization of the frozen pre-D3 application.

Tests named test_seb_* intentionally assert observed legacy defects.
They are not acceptance tests and must never be used to certify a fix.
Only synthetic data is created, in disposable temporary directories.
"""
import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from fixtures import EXPECTED, FIXTURES, verify_fixture_bytes, write_export

BASELINE_BLOB = "2f9afb2aebb2096a346e0d1b0d5df0e8d675a3d4"
BASELINE_ROOT = Path(os.environ.get("SEB_BASELINE_ROOT", "")).resolve()
SCRIPT = BASELINE_ROOT / "signal-export-beautifier.py"


def load_baseline():
    if not os.environ.get("SEB_BASELINE_ROOT"):
        raise RuntimeError("SEB_BASELINE_ROOT must name the frozen baseline checkout")
    raw = SCRIPT.read_bytes()
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
    if blob != BASELINE_BLOB:
        raise RuntimeError(f"incorrect baseline source blob: {blob}")
    spec = importlib.util.spec_from_file_location("seb_frozen_baseline", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def read_payload(path):
    prefix = "window.SIGNAL_EXPORT_DATA = "
    text = path.read_text(encoding="utf-8").strip()
    if not text.startswith(prefix) or not text.endswith(";"):
        raise AssertionError("unexpected legacy data.js envelope")
    return json.loads(text[len(prefix):-1])


def cli_build(source, output, *flags):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "-i", str(source), "-o", str(output),
         "--all-chats", "--no-media", "--no-interactive", *flags],
        cwd=source.parent, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace", timeout=90,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


class Baseline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        verify_fixture_bytes()
        cls.app = load_baseline()
        cls.temp = tempfile.TemporaryDirectory(prefix="seb-characterization-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.nominal = write_export(cls.root / "nominal")
        cls.mixed = write_export(cls.root / "mixed", "mixed")
        cls.nominal_output = cls.root / "nominal-output"
        cls.mixed_output = cls.root / "mixed-output"

    def setUp(self):
        # Suppress incidental legacy log output, but not test result reporting.
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def options(self, source, output):
        return self.app.BuildOptions(
            input_dir=source, output_dir=output, selected_chat_ids=None,
            copy_media=False, debug=False, include_sensitive_fields=set(),
            reveal_owner_details=False,
        )

    def nominal_archive(self):
        if not self.nominal_output.exists():
            result = cli_build(self.nominal, self.nominal_output, "--hide-owner")
            self.assertEqual(result.returncode, 0, result.stderr)
        return read_payload(self.nominal_output / "resources/js/data.js")

    def mixed_archive(self):
        if not self.mixed_output.exists():
            result = cli_build(self.mixed, self.mixed_output, "--debug")
            self.assertEqual(result.returncode, 0, result.stderr)
        return self.mixed_output

    def single_payload(self):
        self.nominal_archive()
        return read_payload(next(self.nominal_output.glob("chats/*/_assets/data.js")))

    def test_fixture_identity_and_normal_parse(self):
        verify_fixture_bytes()
        parsed = self.app.parse_export(self.nominal)
        self.assertEqual(parsed.total_lines, 4)
        self.assertEqual(set(parsed.chats), {"c1", "c2"})
        self.assertEqual(set(parsed.chat_items_by_chat_id), {"c1", "c2"})
        self.assertEqual(sum(map(len, parsed.chat_items_by_chat_id.values())), 2)
        self.assertEqual(parsed.parse_errors, [])
        self.assertEqual(parsed.unknown_records, [])
        self.assertEqual(hashlib.sha256((self.nominal / "main.jsonl").read_bytes()).hexdigest(),
                         EXPECTED["nominal.jsonl"][2])

    def test_normal_cli_and_output_layout(self):
        data = self.nominal_archive()
        self.assertEqual(set(data["messagesByChat"]), {"c1", "c2"})
        self.assertEqual(data["messagesByChat"]["c1"][0]["text"], "Synthetic hello")
        self.assertEqual(data["messagesByChat"]["c2"][0]["text"], "Synthetic other")
        self.assertTrue((self.nominal_output / "export.html").is_file())
        self.assertEqual(len(list(self.nominal_output.glob("chats/*/chat-export.html"))), 2)
        self.assertEqual((self.nominal / "main.jsonl").read_bytes(), FIXTURES["nominal.jsonl"])

    def test_legacy_flags(self):
        args = self.app.build_arg_parser().parse_args(
            ["-i", "input", "-o", "output", "--all-chats", "--no-media",
             "--debug", "--hide-owner", "--no-interactive"])
        self.assertEqual((args.input, args.output), ("input", "output"))
        self.assertTrue(all((args.all_chats, args.no_media, args.debug,
                             args.hide_owner, args.no_interactive)))

    def test_seb_001_traversal_and_symlink(self):
        # The only file outside the synthetic input root is another synthetic
        # file inside the test's temporary parent.
        source = write_export(self.root / "traversal")
        sentinel = self.root / "outside.bin"
        sentinel.write_bytes(b"SYNTHETIC OUTSIDE")
        indexes = self.app.build_media_indexes(source)
        media, reason = self.app.resolve_media_candidate({"path": "../outside.bin"}, source, indexes)
        self.assertEqual(reason, "direct-path")
        self.assertTrue(media.path.samefile(sentinel))
        # Symlink subcase is platform-dependent; traversal is tested separately.
    def test_seb_001_symlink_index(self):
        source = write_export(self.root / "symlink")
        sentinel = self.root / "symlink-target.bin"
        sentinel.write_bytes(b"SYNTHETIC LINK TARGET")
        link = source / "files" / "link.bin"
        try:
            link.symlink_to(sentinel)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink unavailable: {type(exc).__name__}")
        indexes = self.app.build_media_indexes(source)
        self.assertIn("files/link.bin", indexes.by_rel)

    def test_seb_002_hash_mismatch_fallback(self):
        indexes = self.app.build_media_indexes(self.nominal)
        for candidate, expected in (
            ({"path": "files/media.bin", "sha256": "0" * 64}, "direct-path"),
            ({"fileName": "media.bin", "sha256": "0" * 64}, "filename"),
        ):
            with self.subTest(reason=expected):
                media, reason = self.app.resolve_media_candidate(candidate, self.nominal, indexes)
                self.assertIsNotNone(media)
                self.assertEqual(reason, expected)
                self.assertNotEqual(media.sha256_hex, candidate["sha256"])

    def test_seb_003_debug_raw_and_unknown(self):
        output = self.mixed_archive()
        self.assertIn("SYNTHETIC_MALFORMED", (output / "debug/parse_errors.jsonl").read_text(encoding="utf-8"))
        self.assertIn("SYNTHETIC_UNKNOWN", (output / "debug/unknown_records.jsonl").read_text(encoding="utf-8"))

    def test_seb_004_single_inherits_global_metadata(self):
        root, single = self.nominal_archive(), self.single_payload()
        self.assertEqual(single["exportInfo"]["totalLines"], 4)
        self.assertEqual(single["settingsMeta"], root["settingsMeta"])
        self.assertEqual(len(single["messagesByChat"]), 1)

    def test_seb_005_owner_policy_is_limited(self):
        # Helper-level scope characterization; not proof that every synthetic
        # field can be emitted from a real exporter.
        data = {"ownerProfile": {"username": "SYNTHETIC_OWNER"},
                "settingsMeta": {"other": "SYNTHETIC_OTHER"},
                "chats": [{"profile": {"phoneNumber": "SYNTHETIC_PHONE"}}]}
        result = self.app.apply_owner_visibility_policy(data, False)
        self.assertEqual(result["ownerProfile"]["username"], "")
        self.assertEqual(result["settingsMeta"]["other"], "SYNTHETIC_OTHER")
        self.assertEqual(result["chats"][0]["profile"]["phoneNumber"], "SYNTHETIC_PHONE")

    @unittest.skipUnless(os.name == "posix", "POSIX permission semantics only")
    def test_seb_006_default_permissions(self):
        target = self.root / "permissions" / "data.txt"
        prior = os.umask(0o022)
        try:
            self.app.write_text(target, "SYNTHETIC")
        finally:
            os.umask(prior)
        self.assertEqual(target.stat().st_mode & 0o777, 0o644)
        self.assertEqual(target.parent.stat().st_mode & 0o777, 0o755)

    def test_seb_007_active_file_extension_and_link_source(self):
        source = self.root / "inert.html"
        source.write_bytes(b"<!doctype html><p>synthetic</p>")
        name = self.app.copy_media_file(source, self.root / "copied", "inert.html",
                                        hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertTrue(name.endswith(".html"))
        # Source evidence only for the browser link; no active code executed.
        self.assertIn('class="file-card" href="', self.app.APP_JS)
        self.assertIn('target="_blank" rel="noopener"', self.app.APP_JS)

    def test_seb_008_csp_missing(self):
        for template in (self.app.ROOT_HTML, self.app.SINGLE_HTML):
            self.assertNotIn("content-security-policy", template.lower())

    def test_seb_009_millisecond_collision(self):
        self.assertEqual(self.app.parse_ts(1700000000123), 1700000000)
        self.assertEqual(self.app.parse_ts(1700000000456), 1700000000)

    def test_seb_010_explicit_body_discarded(self):
        for body in ("a" * 64, "/synthetic/path/example.txt"):
            with self.subTest(body=body):
                item = {"standardMessage": {"text": {"body": body}}}
                self.assertEqual(self.app.choose_message_text(item), "")

    def test_seb_011_edit_identity_collision(self):
        a = {"id": "a", "chatId": "c1", "authorId": "r1", "direction": "incoming",
             "ts": self.app.parse_ts(1700000000123), "text": "first", "line": 1}
        b = {**a, "id": "b", "ts": self.app.parse_ts(1700000000456),
             "text": "second", "line": 2}
        edit = {**b, "id": "edit", "edited": True, "editTargetTs": b["ts"],
                "editTimestamp": b["ts"] + 2, "line": 3, "text": "edited second"}
        self.assertEqual(self.app.edited_message_key(a), self.app.edited_message_key(b))
        self.assertEqual(len(self.app.coalesce_edited_messages([a, b, edit])), 1)

    def test_seb_012_parse_error_success(self):
        parsed = self.app.parse_export(self.mixed)
        self.assertEqual(len(parsed.parse_errors), 1)
        self.assertTrue((self.mixed_archive() / "export.html").is_file())

    def test_seb_013_revision_media_and_history_loss(self):
        revision = {"dateSent": 1700000000123, "standardMessage": {
            "text": {"body": "revision"}, "attachments": [{"path": "files/media.bin"}]}}
        entry = self.app.edit_history_entry_from_raw(revision)
        self.assertEqual(entry["attachments"], [])
        second = {**entry, "attachments": [{"filename": "second.bin"}]}
        self.assertEqual(len(self.app.dedupe_edit_history_entries([entry, second])), 1)

    def test_seb_014_reaction_cap_and_fields(self):
        item = {"reactions": [{"emoji": "x", "author": "a" * 100,
                              "timestamp": 1700000000123} for _ in range(41)]}
        reactions = self.app.extract_reactions(item)
        self.assertEqual(len(reactions), 40)
        self.assertEqual(len(reactions[0]["author"]), 80)
        self.assertNotIn("timestamp", reactions[0])

    def test_seb_015_attachment_cap(self):
        item = {"attachments": [{"path": f"files/{i}.bin"} for i in range(51)]}
        self.assertEqual(len(self.app.extract_attachment_candidates(item)), 50)

    def test_seb_016_formatting_cap(self):
        item = {"standardMessage": {"text": {"body": "x" * 301,
                "bodyRanges": [{"start": i, "length": 1, "style": "BOLD"} for i in range(301)]}}}
        self.assertEqual(len(self.app.extract_body_ranges(item)), 300)

    def test_seb_017_exact_text_loss(self):
        text = "  text\r\nline\0  "
        self.assertEqual(self.app.choose_message_text({"body": text}), "text\nline")

    def test_seb_018_yearless_labels(self):
        first = int(datetime.datetime(2023, 1, 1, tzinfo=datetime.timezone.utc).timestamp())
        second = int(datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc).timestamp())
        self.assertEqual(self.app.sidebar_date(first), self.app.sidebar_date(second))
        self.assertNotIn("2023", self.app.date_sep(first))
        self.assertNotIn("2024", self.app.date_sep(second))

    def test_seb_019_envelope_duplicate_and_blank_loss(self):
        parsed = self.app.parse_export(self.mixed)
        self.assertEqual(parsed.total_lines, 9)
        self.assertEqual(set(parsed.chats), {"c1", "c2", "c4"})
        self.assertEqual(parsed.chats["c1"]["title"], "replacement")
        self.assertNotIn("r2", parsed.recipients)
        self.assertNotIn("c3", parsed.chats)
        self.assertEqual(len(parsed.unknown_records), 3)
        self.assertEqual(len(parsed.parse_errors), 1)

    def test_seb_020_prior_archive_deleted_on_failure(self):
        output = self.root / "disposable-prior"
        output.mkdir()
        (output / ".signal-export-beautifier").write_text("synthetic", encoding="utf-8")
        sentinel = output / "prior.txt"
        sentinel.write_text("synthetic prior generation", encoding="utf-8")
        parsed = self.app.parse_export(self.nominal)
        with mock.patch.object(self.app, "build_archive_model", side_effect=OSError("synthetic failure")):
            with self.assertRaises(OSError):
                self.app.write_archive(parsed, self.options(self.nominal, output))
        self.assertFalse(sentinel.exists())
        self.assertTrue((output / ".signal-export-beautifier").is_file())

    def test_seb_021_no_integrity_manifest(self):
        self.nominal_archive()
        self.assertFalse(any("manifest" in path.name.lower() for path in self.nominal_output.rglob("*")))
        self.assertTrue((self.nominal_output / ".signal-export-beautifier").is_file())

    def test_seb_022_single_depends_on_parent(self):
        self.nominal_archive()
        css = next(self.nominal_output.glob("chats/*/_assets/style.css")).read_text(encoding="utf-8")
        self.assertIn("../../../resources/images", css)

    def test_seb_023_search_first_hit_source(self):
        # Source-level characterization; full browser search is a separate gate.
        function = self.app.APP_JS.split("function searchHitsForChat(chat, q)", 1)[1].split("\n  function ", 1)[0]
        self.assertIn("for (const m of messagesFor(chat.id))", function)
        self.assertIn("msgId: String(m?.id || '')", function)
        self.assertIn("return {", function)

    def test_seb_024_repeated_serialized_message_data(self):
        root, single = self.nominal_archive(), self.single_payload()
        chat_id = next(iter(single["messagesByChat"]))
        self.assertEqual(root["messagesByChat"][chat_id][0]["text"],
                         single["messagesByChat"][chat_id][0]["text"])
        # This is evidence of repeated data, not a measured memory budget.
        self.assertIn("json.loads(json.dumps(messages", SCRIPT.read_text(encoding="utf-8"))

    def test_seb_025_baseline_has_no_test_or_ci_tree(self):
        self.assertFalse((BASELINE_ROOT / "tests").exists())
        self.assertFalse((BASELINE_ROOT / ".github/workflows").exists())

    def test_seb_026_optional_dependency_unpinned(self):
        readme = (BASELINE_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("pip install --user questionary", readme)
        self.assertFalse((BASELINE_ROOT / "pyproject.toml").exists())
        self.assertFalse((BASELINE_ROOT / "requirements.txt").exists())

    def test_seb_027_hash_seed_dependent_precedence(self):
        code = (
            "import importlib.util,sys;"
            "s=importlib.util.spec_from_file_location('legacy',sys.argv[1]);"
            "m=importlib.util.module_from_spec(s);sys.modules[s.name]=m;s.loader.exec_module(m);"
            "print(m.candidate_filename({'fileName':'one.bin','filename':'two.bin',"
            "'name':'three.bin','displayName':'four.bin'},'id',None))"
        )
        results = set()
        for seed in range(16):
            output = subprocess.check_output(
                [sys.executable, "-c", code, str(SCRIPT)], cwd=self.root,
                env={**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONIOENCODING": "utf-8"},
                text=True, encoding="utf-8", timeout=20)
            results.add(output.strip())
        self.assertGreater(len(results), 1, results)

    def test_seb_028_no_media_still_hashes(self):
        with mock.patch.object(self.app, "sha256_file", wraps=self.app.sha256_file) as spy:
            self.app.build_archive_model(self.app.parse_export(self.nominal),
                                         self.options(self.nominal, self.root / "no-media"))
        self.assertGreater(spy.call_count, 0)

    def test_seb_029_readme_cli_errors(self):
        readme = (BASELINE_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("python3 main.py -i /path/to/SignalExport -i /path/to/SignalArchive", readme)
        self.assertFalse((BASELINE_ROOT / "main.py").exists())

    def test_seb_030_hardcoded_version(self):
        self.assertEqual(self.app.PROJECT_RELEASE, "v1.0.0")
        self.assertFalse((BASELINE_ROOT / "pyproject.toml").exists())

    def test_schema_profile_v1_legacy_header_and_reaction(self):
        source = write_export(self.root / "desktop-v1", "desktop-v1")
        parsed = self.app.parse_export(source)
        self.assertEqual(parsed.metadata, {"version": 1})
        self.assertEqual(parsed.version_records, ["1"])
        self.assertEqual(parsed.total_lines, 9)
        self.assertEqual(set(parsed.chats), {"10"})
        self.assertEqual(set(parsed.recipients), {"1", "2"})
        self.assertEqual(len(parsed.chat_items_by_chat_id["10"]), 2)
        # The legitimate multikey header is classified as noncanonical;
        # modern oneof frame names are retained only in legacy diagnostics.
        self.assertEqual([row["line"] for row in parsed.unknown_records], [1, 8, 9])
        first = parsed.chat_items_by_chat_id["10"][0]
        self.assertEqual(self.app.parse_ts(first["dateSent"]), 1700000000)
        self.assertEqual(self.app.extract_reactions(first), [{"emoji": "x", "author": ""}])

    def test_seb_031_poll_disguised_as_ordinary_message(self):
        # The source schema defines a distinct poll oneof and structured
        # question/options. The legacy classifier calls it a normal message.
        item = json.loads(FIXTURES["desktop-v1.jsonl"].splitlines()[6])["chatItem"]
        self.assertEqual(self.app.detect_item_kind(item), "message")
        self.assertEqual(self.app.choose_message_text(item), "")

    def test_invalid_utf8_and_bom_characterization(self):
        invalid = write_export(self.root / "invalid", "invalid")
        with self.assertRaises(UnicodeDecodeError):
            self.app.parse_export(invalid)
        bom = write_export(self.root / "bom", "bom")
        self.assertEqual(len(self.app.parse_export(bom).parse_errors), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
