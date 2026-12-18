"""Compare nominal archive outputs across the frozen and migrated CLIs.

This is a development-only equivalence tool. It does not test security,
archival completeness, or conformance of defective legacy behavior.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from fixtures import verify_fixture_bytes, write_export

BASELINE_BLOB = "2f9afb2aebb2096a346e0d1b0d5df0e8d675a3d4"
PAYLOAD_PREFIX = "window.SIGNAL_EXPORT_DATA = "
VOLATILE_EXPORT_FIELDS = ("generatedAt", "generatedDateText")


def assert_frozen_source(script: Path) -> None:
    raw = script.read_bytes()
    identity = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
    if identity != BASELINE_BLOB:
        raise ValueError("wrong baseline source blob")


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def payload_digest(path: Path) -> str:
    text = path.read_text(encoding="utf-8").strip()
    if not text.startswith(PAYLOAD_PREFIX) or not text.endswith(";"):
        raise ValueError("invalid legacy data.js envelope")
    data = json.loads(text[len(PAYLOAD_PREFIX):-1])
    info = data["exportInfo"]
    # Require the fields to exist; their presence is part of the contract.
    for field in VOLATILE_EXPORT_FIELDS:
        if not isinstance(info[field], str):
            raise ValueError(f"invalid volatile field type: {field}")
        info[field] = "<normalized build timestamp>"
    normalized = json.dumps(data, ensure_ascii=False, sort_keys=True,
                            separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def snapshot(root: Path, *, normalize: bool = False) -> dict[str, str]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("snapshot root must be a regular directory")
    result = {}
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError(f"unexpected symlink: {name}")
        if path.is_dir():
            result[name] = "directory"
        elif path.is_file():
            if normalize and name == ".signal-export-beautifier":
                # The legacy marker contains only a build timestamp.
                if not path.read_text(encoding="utf-8").strip():
                    raise ValueError("empty legacy marker")
                result[name] = "legacy-marker"
            elif normalize and (name == "resources/js/data.js" or
                                name.startswith("chats/") and name.endswith("/_assets/data.js")):
                result[name] = payload_digest(path)
            else:
                result[name] = file_digest(path)
        else:
            raise ValueError(f"unexpected nonregular entry: {name}")
    return result


def differences(expected: dict[str, str], actual: dict[str, str]) -> dict[str, list[str]]:
    return {
        "missing": sorted(expected.keys() - actual.keys()),
        "added": sorted(actual.keys() - expected.keys()),
        "changed": sorted(k for k in expected.keys() & actual.keys()
                          if expected[k] != actual[k]),
    }


def run_cli(script: Path, source: Path, destination: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(script.resolve(strict=True)), "-i", str(source),
         "-o", str(destination), "--all-chats", "--no-media",
         "--no-interactive", "--hide-owner"],
        cwd=source.parent, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace", timeout=90,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if result.returncode != 0:
        raise RuntimeError(f"nominal CLI returned {result.returncode}: {result.stderr}")


def compare_nominal(baseline_script: Path, candidate_script: Path) -> dict[str, list[str]]:
    assert_frozen_source(baseline_script)
    verify_fixture_bytes()
    with tempfile.TemporaryDirectory(prefix="seb-equivalence-") as temp:
        root = Path(temp)
        # Independent identical sources prevent a mutation by one CLI from
        # affecting the other CLI's result.
        old_input = write_export(root / "baseline-input")
        new_input = write_export(root / "candidate-input")
        original = snapshot(old_input)
        if original != snapshot(new_input):
            raise AssertionError("nominal input fixtures differ")
        old_output, new_output = root / "baseline-output", root / "candidate-output"
        run_cli(baseline_script, old_input, old_output)
        run_cli(candidate_script, new_input, new_output)
        if original != snapshot(old_input) or original != snapshot(new_input):
            raise AssertionError("a CLI modified its synthetic source")
        return differences(snapshot(old_output, normalize=True),
                           snapshot(new_output, normalize=True))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-script", type=Path, required=True)
    parser.add_argument("--candidate-script", type=Path, required=True)
    args = parser.parse_args()
    result = compare_nominal(args.baseline_script, args.candidate_script)
    print(json.dumps(result, indent=2))
    return int(any(result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
