#!/usr/bin/env python3
"""Compatibility entrypoint for a source checkout or installed package."""
from pathlib import Path
import sys


def main() -> int:
    source = Path(__file__).resolve().parent / "src"
    if (source / "signal_export_beautifier").is_dir():
        sys.path.insert(0, str(source))
    from signal_export_beautifier.cli import main as run
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
