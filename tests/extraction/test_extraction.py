"""Verify the first mechanical migration against the immutable legacy source."""
import ast
import builtins
import os
from pathlib import Path
import subprocess
import symtable
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "signal_export_beautifier"
sys.path.insert(0, str(ROOT / "tests" / "baseline"))
from compare_nominal import assert_frozen_source, compare_nominal

BASELINE = Path(os.environ["SEB_BASELINE_ROOT"]) / "signal-export-beautifier.py"
RESOURCE_MAP = {"ROOT_HTML": "root.html", "SINGLE_HTML": "single.html",
                "STYLE_CSS": "style.css", "APP_JS": "app.js"}
# Intentional mechanical adaptation only: lazy resource and optional UI lookup.
ADAPTED = {"script_resource_images_dir", "style_css_for_image_root",
           "write_archive", "choose_options"}


def definitions(tree):
    return {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}


def module_trees():
    return {p.stem: ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for p in PACKAGE.glob("*.py")}


class Extraction(unittest.TestCase):
    def test_every_original_definition_retained(self):
        assert_frozen_source(BASELINE)
        original = definitions(ast.parse(BASELINE.read_text(encoding="utf-8")))
        moved = {}
        for module, tree in module_trees().items():
            for name, node in definitions(tree).items():
                self.assertNotIn(name, moved, f"duplicate definition: {module}.{name}")
                moved[name] = node
        self.assertFalse(set(original) - set(moved), "missing legacy definitions")
        for name, node in original.items():
            if name not in ADAPTED:
                self.assertEqual(ast.dump(node), ast.dump(moved[name]), name)

    def test_resources_equal_literal_values(self):
        tree = ast.parse(BASELINE.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id in RESOURCE_MAP:
                    expected = ast.literal_eval(node.value)
                    if target.id == "APP_JS":
                        # Independently reassemble the numbered source fragments.
                        fragments = sorted((PACKAGE / "resources" / "viewer").glob("*.js"))
                        self.assertEqual(len(fragments), 11)
                        actual = "".join(p.read_text(encoding="utf-8") for p in fragments)
                    else:
                        actual = (PACKAGE / "resources" / RESOURCE_MAP[target.id]).read_text(encoding="utf-8")
                    self.assertEqual(expected, actual, target.id)
        old = BASELINE.parent / "images"
        new = PACKAGE / "resources" / "images"
        expected = {p.relative_to(old).as_posix(): p.read_bytes() for p in old.rglob("*.png")}
        actual = {p.relative_to(new).as_posix(): p.read_bytes() for p in new.rglob("*.png")}
        self.assertEqual(len(expected), 63)
        self.assertEqual(expected.keys(), actual.keys())
        for name in expected:
            self.assertEqual(expected[name], actual[name], name)

    def test_explicit_import_graph_has_no_cycles(self):
        trees = module_trees()
        edges = {name: set() for name in trees}
        for name, tree in trees.items():
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse(any(a.name == "*" for a in node.names), name)
                    if node.level:
                        self.assertEqual(node.level, 1)
                        self.assertIn(node.module, trees)
                        edges[name].add(node.module)
        def visit(name, stack):
            self.assertNotIn(name, stack, " -> ".join((*stack, name)))
            for dep in edges[name]:
                visit(dep, (*stack, name))
        for name in edges:
            visit(name, ())
        for name in ("constants", "models", "config", "common", "messages", "recipients"):
            self.assertFalse(edges[name] & {"archive", "application", "cli", "terminal"}, name)

    def test_no_unbound_global_references(self):
        special = set(dir(builtins)) | {"__file__", "__name__", "__package__",
                                      "__spec__", "__loader__", "__cached__", "__doc__"}
        # CPython 3.14+ emits a synthetic conditional-annotation bookkeeping name.
        if sys.version_info >= (3, 14):
            special.add("__conditional_annotations__")
        for path in PACKAGE.glob("*.py"):
            table = symtable.symtable(path.read_text(encoding="utf-8"), str(path), "exec")
            defined = {s.get_name() for s in table.get_symbols()
                       if s.is_assigned() or s.is_imported() or s.is_namespace()}
            def check(t):
                for symbol in t.get_symbols():
                    if symbol.is_global() and symbol.is_referenced():
                        self.assertIn(symbol.get_name(), defined | special,
                                      f"{path.name}:{t.get_name()}")
                for child in t.get_children():
                    check(child)
            check(table)

    def test_import_all_modules_without_optional_ui(self):
        code = ("import importlib, pathlib, sys;"
                "sys.path.insert(0,sys.argv[1]);"
                "p=pathlib.Path(sys.argv[1])/'signal_export_beautifier';"
                "[importlib.import_module('signal_export_beautifier.'+f.stem) "
                "for f in p.glob('*.py') if f.stem!='__main__'];"
                "assert 'questionary' not in sys.modules")
        result = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT / "src")],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_source_checkout_nominal_equivalence(self):
        self.assertEqual(compare_nominal(BASELINE, ROOT / "signal-export-beautifier.py"),
                         {"missing": [], "added": [], "changed": []})
