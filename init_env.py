"""Initialize or launch a local environment without replacing existing directories."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tomllib
import venv

ROOT=Path(__file__).resolve().parent
MARKER=".seb-environment.json"


def configuration(cli_only):
    names=["pyproject.toml","requirements-build.lock","init_env.py"]
    if not cli_only:
        names.append("requirements-tui.lock")
    names.extend(p.relative_to(ROOT).as_posix() for p in
                 (ROOT/"src"/"signal_export_beautifier").rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts and p.suffix in {".py",".js",".html",".css"})
    fingerprint=sha256()
    for name in sorted(names):
        fingerprint.update(name.encode("utf-8")+b"\0"+sha256((ROOT/name).read_bytes()).digest())
    project=tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]
    expected={project["name"]:project["version"]}
    for name in ("requirements-build.lock",) if cli_only else ("requirements-build.lock","requirements-tui.lock"):
        for line in (ROOT/name).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                package,version=line.split()[0].split("==",1)
                expected[package]=version
    return {"fingerprint":fingerprint.hexdigest(),"cli_only":cli_only,"versions":expected}


def existing_environment(target,config):
    info=target.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
        raise ValueError("Not an ordinary environment directory")
    marker=target/MARKER
    if not (target/"pyvenv.cfg").is_file() or marker.is_symlink() or not marker.is_file():
        raise ValueError("Unrecognized environment")
    if json.loads(marker.read_text(encoding="utf-8"))!=config:
        raise ValueError("Environment does not match current source and dependency locks")


def check_installed(python,config):
    # Local metadata only; no network or dependency resolution on a normal launch.
    code=("import importlib.metadata as m,json,sys;"
          "expected=json.loads(sys.argv[1]);"
          "assert sys.prefix!=sys.base_prefix;"
          "assert all(m.version(k)==v for k,v in expected.items()),'installed versions differ'")
    subprocess.run([str(python),"-I","-c",code,json.dumps(config["versions"])],check=True)
    if not config["cli_only"]:
        subprocess.run([str(python),"-I","-c","from signal_export_beautifier.tui import create_app; create_app()"],check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-dir",type=Path,default=ROOT/".venv")
    parser.add_argument("--cli-only",action="store_true",help="Initialize the core CLI only")
    parser.add_argument("--launch",action="store_true",help="Initialize if needed, then start the terminal builder")
    parser.add_argument("--check",action="store_true",help="With --launch, validate the environment and print the builder version without opening the TUI")
    args=parser.parse_args()
    if args.launch and args.cli_only or args.check and not args.launch:
        parser.error("--launch requires the builder environment; --check requires --launch")
    if sys.implementation.name!="cpython" or not (3,11)<=sys.version_info[:2]<(3,15) or sys.platform not in {"linux","win32"}:
        parser.error("CPython 3.11–3.14 on Linux or Windows is required")
    target=args.env_dir.expanduser().absolute()
    python=target/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    try:
        config=configuration(args.cli_only)
        if os.path.lexists(target):
            if not args.launch:
                parser.error("Environment path already exists; choose a new directory")
            try:
                existing_environment(target,config)
                check_installed(python,config)
            except (OSError,ValueError,subprocess.CalledProcessError):
                print("Existing environment is unrecognized, stale or incomplete. Choose a fresh --env-dir; no changes made.",file=sys.stderr)
                return 1
            print("Using initialized local environment.",flush=True)
        else:
            print("Initializing local environment (first run may need network access).",flush=True)
            target.mkdir(mode=0o700,parents=False,exist_ok=False)
            venv.EnvBuilder(with_pip=True).create(target)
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
            check_installed(python,config)
            subprocess.run([str(python),"-I","-m","signal_export_beautifier","--version"],check=True)
            with (target/MARKER).open("x",encoding="utf-8") as stream:
                json.dump(config,stream,sort_keys=True)
        if args.launch:
            return subprocess.call([str(python),"-I","-m","signal_export_beautifier.tui",
                                    *(["--version"] if args.check else [])])
        module="signal_export_beautifier" if args.cli_only else "signal_export_beautifier.tui"
        print(f'Initialized. Launch: "{python}" -m {module}')
        return 0
    except (OSError,subprocess.CalledProcessError,ValueError):
        print("Initialization failed. No existing environment was replaced; choose a new path for retry.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
