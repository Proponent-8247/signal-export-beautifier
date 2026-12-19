"""Exact module graph; only the optional terminal frontend imports optional libraries."""
import ast
import importlib
from pathlib import Path
import sys
import unittest

import signal_export_beautifier

ROOT=Path(signal_export_beautifier.__file__).parent
EXPECTED_MODULES=[
    "__init__.py",
    "__main__.py",
    "_private_windows.py",
    "_secure_linux.py",
    "_secure_windows.py",
    "acquisition.py",
    "canonical.py",
    "cli.py",
    "derivative.py",
    "derivative_format.py",
    "diagnostics.py",
    "generation.py",
    "inventory_media.py",
    "manifest.py",
    "pathrules.py",
    "private_workspace.py",
    "projection.py",
    "relationships.py",
    "securefs.py",
    "tui.py",
    "verified_media.py",
    "verify_archive.py",
    "verify_derivative.py",
    "version.py"
]
EXPECTED_RESOURCES=["resources/scoped/export.html","resources/scoped/viewer.css","resources/scoped/viewer.js"]


class PackageBoundaryTests(unittest.TestCase):
    def test_exact_product_inventory(self):
        actual=sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts)
        self.assertEqual(actual,sorted(EXPECTED_MODULES+EXPECTED_RESOURCES))

    def test_import_graph_and_standard_library_only(self):
        modules={Path(p).stem for p in EXPECTED_MODULES}
        graph={module:set() for module in modules}
        for name in modules:
            allowed=sys.stdlib_module_names|({"textual","rich"} if name=="tui" else set())
            source=ast.parse((ROOT/(name+".py")).read_text(encoding="utf-8"))
            for node in ast.walk(source):
                if isinstance(node,ast.Import):
                    for item in node.names:
                        self.assertIn(item.name.split(".")[0],allowed)
                elif isinstance(node,ast.ImportFrom):
                    self.assertFalse(any(item.name=="*" for item in node.names))
                    if node.level:
                        self.assertEqual(node.level,1)
                        self.assertIn(node.module,modules)
                        graph[name].add(node.module)
                    else:
                        self.assertIn(node.module.split(".")[0],allowed)
        def visit(name, stack):
            self.assertNotIn(name,stack," -> ".join((*stack,name)))
            for dep in graph[name]:
                visit(dep,(*stack,name))
        for name in graph:
            visit(name,())

    def test_all_modules_import_without_work(self):
        for name in EXPECTED_MODULES:
            importlib.import_module("signal_export_beautifier."+Path(name).stem)
