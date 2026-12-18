"""Initialize a new local environment; never replace an existing directory."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-dir",type=Path,default=ROOT/".venv")
    parser.add_argument("--cli-only",action="store_true",help="Do not install the optional terminal builder")
    args=parser.parse_args()
    if not (3,11)<=sys.version_info[:2]<(3,15) or sys.platform not in {"linux","win32"}:
        parser.error("CPython 3.11–3.14 on Linux or Windows is required")
    target=args.env_dir.expanduser().absolute()
    if os.path.lexists(target):
        parser.error("Environment path already exists; choose a new directory")
    try:
        target.mkdir(mode=0o700,parents=False,exist_ok=False)
        venv.EnvBuilder(with_pip=True).create(target)
        python=target/("Scripts/python.exe" if os.name=="nt" else "bin/python")
        def pip(*values):
            subprocess.run([str(python),"-I","-m","pip","--isolated","--disable-pip-version-check",*values],
                           cwd=ROOT,check=True)
        locks=["-r",str(ROOT/"requirements-build.lock")]
        if not args.cli_only:
            locks+=["-r",str(ROOT/"requirements-tui.lock")]
        pip("install","--no-input","--index-url","https://pypi.org/simple","--require-hashes",
            "--only-binary=:all:","--force-reinstall",*locks)
        pip("install","--no-input","--no-index","--no-build-isolation","--no-deps",str(ROOT))
        pip("check")
        subprocess.run([str(python),"-I","-m","signal_export_beautifier","--version"],check=True)
        module="signal_export_beautifier" if args.cli_only else "signal_export_beautifier.tui"
        print(f'Initialized. Launch: "{python}" -m {module}')
        return 0
    except (OSError,subprocess.CalledProcessError,ValueError):
        print("Initialization failed. No existing environment was replaced; choose a new path for retry.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
