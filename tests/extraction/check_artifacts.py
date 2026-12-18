"""Inspect wheel and sdist inventory, then test the installed CLI in isolation."""
from argparse import ArgumentParser
import hashlib
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "baseline"))
from fixtures import write_export
from compare_nominal import snapshot, differences, run_cli, assert_frozen_source

PACKAGE = "signal_export_beautifier"
FORBIDDEN = {"tests", ".github", "RECOVERY_JOURNAL", "AGENT_RECOVERY_JOURNAL",
             "__pycache__", ".git", "docs"}


def inspect_artifacts(wheel, sdist):
    expected = {p.relative_to(ROOT / "src").as_posix(): p.read_bytes()
                for p in (ROOT / "src" / PACKAGE).rglob("*")
                if p.is_file() and p.suffix in {".py", ".html", ".css", ".js", ".png"}}
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise AssertionError("duplicate wheel member")
        for name in names:
            parts = PurePosixPath(name).parts
            if FORBIDDEN.intersection(parts) or not parts or ".." in parts:
                raise AssertionError(f"unexpected wheel path: {name}")
            if not (name in expected or parts[0].endswith(".dist-info")):
                raise AssertionError(f"unexpected wheel member: {name}")
        actual = {name for name in names if name.startswith(PACKAGE + "/")}
        if actual != expected.keys():
            raise AssertionError(f"wheel inventory mismatch: {actual ^ expected.keys()}")
        for name, data in expected.items():
            if archive.read(name) != data:
                raise AssertionError(f"wheel payload mismatch: {name}")
        if not any(n.endswith(".dist-info/licenses/LICENSE") for n in names):
            raise AssertionError("wheel license missing")
    with tarfile.open(sdist, "r:gz") as archive:
        names = archive.getnames()
        roots = {PurePosixPath(name).parts[0] for name in names}
        if len(roots) != 1:
            raise AssertionError("multiple sdist roots")
        root = next(iter(roots))
        allowed_root = {"LICENSE", "README.md", "pyproject.toml", "MANIFEST.in",
                        "signal-export-beautifier.py", "PKG-INFO", "setup.cfg",
                        "requirements-build.lock", "requirements-interactive.lock"}
        for member in archive.getmembers():
            parts = PurePosixPath(member.name).parts[1:]
            if FORBIDDEN.intersection(parts) or ".." in parts or member.issym() or member.islnk():
                raise AssertionError(f"unexpected sdist path: {member.name}")
            if member.isfile():
                name = "/".join(parts)
                if (name not in allowed_root and not
                        (name.startswith("src/") and
                         (name[4:] in expected or parts[1].endswith(".egg-info")))):
                    raise AssertionError(f"unexpected sdist member: {name}")
        for name, data in expected.items():
            stream = archive.extractfile(f"{root}/src/{name}")
            if stream is None or stream.read() != data:
                raise AssertionError(f"sdist payload mismatch: {name}")
    print("wheel and sdist payload inventory verified")
    print("wheel SHA-256:", hashlib.sha256(wheel.read_bytes()).hexdigest())
    print("sdist SHA-256:", hashlib.sha256(sdist.read_bytes()).hexdigest())


def installed_smoke():
    import signal_export_beautifier
    if Path(signal_export_beautifier.__file__).is_relative_to(ROOT / "src"):
        raise AssertionError("loaded checkout rather than installed package")
    baseline = Path(os.environ["SEB_BASELINE_ROOT"]) / "signal-export-beautifier.py"
    assert_frozen_source(baseline)
    with tempfile.TemporaryDirectory(prefix="seb-installed-") as temp:
        root = Path(temp)
        source = write_export(root / "source")
        source_hashes = snapshot(source)
        expected = root / "baseline"
        output = root / "installed"
        run_cli(baseline, source, expected)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        subprocess.run([sys.executable, "-I", "-m", PACKAGE, "--help"],
                       cwd=root, env=env, stdin=subprocess.DEVNULL,
                       check=True, timeout=30)
        subprocess.run([sys.executable, "-I", "-m", PACKAGE, "-i", str(source),
                        "-o", str(output), "--all-chats", "--no-media",
                        "--no-interactive", "--hide-owner"],
                       cwd=root, env=env, stdin=subprocess.DEVNULL, check=True, timeout=90)
        delta = differences(snapshot(expected, normalize=True), snapshot(output, normalize=True))
        if any(delta.values()) or snapshot(source) != source_hashes:
            raise AssertionError(f"installed output/source mismatch: {delta}")
        executable = Path(sys.executable).parent / (
            "signal-export-beautifier.exe" if os.name == "nt" else "signal-export-beautifier")
        subprocess.run([str(executable), "--help"], cwd=root, env=env, check=True, timeout=30)
    print("installed CLI and nominal equivalence verified")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args()
    if args.installed:
        installed_smoke()
    elif args.dist:
        wheels, sdists = list(args.dist.glob("*.whl")), list(args.dist.glob("*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            raise AssertionError("expected exactly one wheel and sdist")
        inspect_artifacts(wheels[0], sdists[0])
    else:
        parser.error("choose --dist or --installed")
