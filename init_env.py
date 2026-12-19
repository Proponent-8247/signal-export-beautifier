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
    return {"fingerprint":fingerprint.hexdigest(),"cli_only":cli_only,"versions":expected,
            "python":[sys.implementation.name,*sys.version_info[:2],sys.platform]}


def existing_environment(target,config):
    info=target.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
        raise ValueError("Not an ordinary environment directory")
    marker=target/MARKER
    if not (target/"pyvenv.cfg").is_file() or marker.is_symlink() or not marker.is_file():
        raise ValueError("Unrecognized environment")
    recorded=json.loads(marker.read_text(encoding="utf-8"))
    if isinstance(recorded,dict) and recorded.get("python")!=config["python"]:
        raise ValueError("Environment Python selection differs")
    if recorded!=config:
        raise ValueError("Environment does not match current source and dependency locks")


def check_installed(python,config,stage=lambda _: None):
    # Local metadata only; no network or dependency resolution on a normal launch.
    code=("import importlib.metadata as m,json,sys;"
          "config=json.loads(sys.argv[1]);"
          "assert sys.prefix!=sys.base_prefix;"
          "assert [sys.implementation.name,*sys.version_info[:2],sys.platform]==config['python'],'interpreter differs';"
          "assert all(m.version(k)==v for k,v in config['versions'].items()),'installed versions differ'")
    stage("check-installed-versions")
    subprocess.run([str(python),"-I","-c",code,json.dumps(config)],check=True)
    if not config["cli_only"]:
        stage("check-builder-import")
        subprocess.run([str(python),"-I","-c","from signal_export_beautifier.tui import create_app; create_app()"],check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-dir",type=Path,default=ROOT/".venv")
    parser.add_argument("--cli-only",action="store_true",help="Initialize the core CLI only")
    parser.add_argument("--launch",action="store_true",help="Initialize if needed, then start the terminal builder")
    parser.add_argument("--check",action="store_true",help="With --launch, validate the environment and print the builder version without opening the TUI")
    parser.add_argument("-troubleshoot","--troubleshoot",action="store_true",help="Show startup diagnostics and save a private builder diagnostic report")
    parser.add_argument("-mt","--workers",type=int,metavar="N",
                        help="With --launch, set maximum I/O workers, 1-256 (default 8)")
    args=parser.parse_args()
    # Validate before installing anything; the installed builder repeats this range check.
    if args.workers is not None and (not args.launch or not 1<=args.workers<=256):
        parser.error("-mt/--workers requires --launch and an integer from 1 to 256")
    if args.launch and args.cli_only or args.check and not args.launch:
        parser.error("--launch requires the builder environment; --check requires --launch")
    if sys.implementation.name!="cpython" or sys.version_info[:2]<(3,11) or sys.platform not in {"linux","win32"}:
        parser.error("CPython 3.11 or newer on Linux or Windows is required")
    current_stage="startup"
    def stage(name):
        nonlocal current_stage
        current_stage=name
        print("Startup: "+name,flush=True)
    def failure(error):
        if args.troubleshoot:
            known={
                "Not an ordinary environment directory":"not-ordinary-directory",
                "Unrecognized environment":"unrecognized-environment",
                "Environment Python selection differs":"interpreter-mismatch",
                "Environment does not match current source and dependency locks":"stale-environment",
            }
            reason=known.get(error.args[0],"") if error.args and isinstance(error.args[0],str) else ""
            if not reason:
                reason=("subprocess-failed" if isinstance(error,subprocess.CalledProcessError)
                        else "permission-denied" if isinstance(error,PermissionError)
                        else "filesystem-error" if isinstance(error,OSError)
                        else "invalid-environment")
            print("Diagnostic: startup-stage="+current_stage+" reason="+reason,file=sys.stderr,flush=True)
    if args.troubleshoot:
        print(f"Diagnostic: CPython {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} platform={sys.platform}",flush=True)
    try:
        stage("validate-environment-path")
        target=args.env_dir.expanduser().absolute()
        python=target/("Scripts/python.exe" if os.name=="nt" else "bin/python")
        stage("check-source-and-locks")
        config=configuration(args.cli_only)
        if args.troubleshoot:
            print("Diagnostic: application="+config["versions"]["signal-export-beautifier"],flush=True)
        if os.path.lexists(target):
            if not args.launch:
                parser.error("Environment path already exists; choose a new directory")
            try:
                stage("validate-existing-environment")
                existing_environment(target,config)
                check_installed(python,config,stage)
            except (OSError,ValueError,subprocess.CalledProcessError) as error:
                failure(error)
                print("Existing environment is unrecognized, stale or incomplete. Choose a fresh --env-dir; no changes made.",file=sys.stderr)
                return 1
            print("Using initialized local environment.",flush=True)
        else:
            print("Initializing local environment (first run may need network access).",flush=True)
            stage("create-local-venv")
            target.mkdir(mode=0o700,parents=False,exist_ok=False)
            venv.EnvBuilder(with_pip=True).create(target)
            def pip(*values):
                subprocess.run([str(python),"-I","-m","pip","--isolated","--disable-pip-version-check",*values],
                               cwd=ROOT,check=True)
            locks=["-r",str(ROOT/"requirements-build.lock")]
            if not args.cli_only:
                locks+=["-r",str(ROOT/"requirements-tui.lock")]
            stage("install-locked-dependencies")
            pip("install","--no-input","--index-url","https://pypi.org/simple","--require-hashes",
                "--only-binary=:all:","--force-reinstall",*locks)
            stage("install-local-application")
            pip("install","--no-input","--no-index","--no-build-isolation","--no-deps",str(ROOT))
            stage("check-dependencies")
            pip("check")
            check_installed(python,config,stage)
            subprocess.run([str(python),"-I","-m","signal_export_beautifier","--version"],check=True)
            with (target/MARKER).open("x",encoding="utf-8") as stream:
                json.dump(config,stream,sort_keys=True)
        if args.launch:
            stage("launch-builder" if not args.check else "check-builder-version")
            worker_args=["-mt",str(args.workers)] if args.workers is not None else []
            if args.troubleshoot:
                print("Diagnostic: configured-io-workers="+str(args.workers if args.workers is not None else 8),flush=True)
            code=subprocess.call([str(python),"-I","-m","signal_export_beautifier.tui",*worker_args,
                                  *(["--version"] if args.check else ["--troubleshoot"] if args.troubleshoot else [])])
            if args.troubleshoot:
                print("Diagnostic: builder-exit="+str(code),flush=True)
            return code
        module="signal_export_beautifier" if args.cli_only else "signal_export_beautifier.tui"
        print(f'Initialized. Launch: "{python}" -m {module}')
        return 0
    except (OSError,subprocess.CalledProcessError,ValueError,RuntimeError) as error:
        failure(error)
        print("Initialization failed. No existing environment was replaced; choose a new path for retry.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
