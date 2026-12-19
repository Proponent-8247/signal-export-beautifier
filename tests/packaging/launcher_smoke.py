"""Exercise actual platform launcher, repeat use and fail-closed environment guards."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

ROOT=Path(__file__).resolve().parents[2]
VERSION=tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def start(target,env=None,troubleshoot=False,workers=None):
    prefix=["cmd.exe","/d","/c","start.cmd"] if os.name=="nt" else ["sh","start.sh"]
    # Relative wrapper path is safe even if the checkout is under a directory with spaces.
    return subprocess.run([*prefix,"--env-dir",str(target),"--check",*(["-troubleshoot"] if troubleshoot else []),
                           *(["-mt",str(workers)] if workers is not None else [])],cwd=ROOT,
                          capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=240,env=env)


def require(result,success):
    if (result.returncode==0)!=success:
        raise AssertionError(result.stdout+"\n"+result.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",type=Path)
    parser.add_argument("--expect-refusal",action="store_true")
    args=parser.parse_args()
    target=args.target.resolve()
    marker=target/".seb-environment.json"
    if args.expect_refusal:
        original=marker.read_bytes()
        result=start(target)
        require(result,False)
        assert marker.read_bytes()==original
        assert "no changes made" in result.stderr
        print("CLI-only environment refused unchanged")
        return
    result=start(target)
    require(result,True)
    assert "Initializing local environment" in result.stdout
    assert "v"+VERSION in result.stdout
    original=marker.read_bytes()
    result=start(target)
    require(result,True)
    assert "Using initialized local environment" in result.stdout
    assert "Initializing local environment" not in result.stdout
    assert "v"+VERSION in result.stdout
    assert marker.read_bytes()==original
    result=start(target,troubleshoot=True)
    require(result,True)
    assert "Diagnostic: CPython " in result.stdout
    assert "Startup: check-builder-import" in result.stdout
    assert "Diagnostic: builder-exit=0" in result.stdout
    assert "Diagnostic: configured-io-workers=8" in result.stdout
    assert marker.read_bytes()==original
    result=start(target,troubleshoot=True,workers=128)
    require(result,True)
    assert "Diagnostic: configured-io-workers=128" in result.stdout
    assert "v"+VERSION in result.stdout
    assert marker.read_bytes()==original
    for value in (0,-1,257,"bad"):
        unused=target.with_name(target.name+"-invalid-workers")
        require(start(unused,workers=value),False)
        assert not unused.exists()
    # Reject broken imports even when distribution metadata and marker survive.
    py=target/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    actual=subprocess.check_output([str(py),"-I","-c","import sys; print('.'.join(map(str,sys.version_info[:2])))"],text=True).strip()
    expected=".".join(map(str,sys.version_info[:2]))
    assert actual==expected, f"Launcher selected Python {actual}, expected {expected}"
    print(f"Launcher initialized with CPython {actual}")
    module=Path(subprocess.check_output([str(py),"-I","-c","import textual;print(textual.__path__[0])"],text=True).strip())
    renamed=module.with_name("textual-disabled")
    module.rename(renamed)
    try:
        require(start(target),False)
        assert marker.read_bytes()==original
    finally:
        renamed.rename(module)
    require(start(target,env={**os.environ,"SEB_PYTHON":str(py)}),True)
    require(start(target,env={**os.environ,"SEB_PYTHON":str(target/"nonexistent-python")}),False)
    if os.name!="nt":
        with tempfile.TemporaryDirectory(prefix="seb conflicting interpreters ") as name:
            directory=Path(name)
            unsupported=directory/"python3"
            unsupported.write_text("#!/bin/sh\nexit 1\n",encoding="utf-8")
            unsupported.chmod(0o700)
            (directory/"python").symlink_to(py)
            env={**os.environ,"PATH":str(directory)+os.pathsep+os.environ["PATH"]}
            env.pop("SEB_PYTHON",None)
            require(start(target,env=env),True)
            assert marker.read_bytes()==original
    wrong_python=json.loads(original)
    wrong_python["python"][2]=99
    altered=json.dumps(wrong_python).encode("utf-8")
    try:
        marker.write_bytes(altered)
        result=start(target,troubleshoot=True)
        require(result,False)
        assert "reason=interpreter-mismatch" in result.stderr
        assert marker.read_bytes()==altered
    finally:
        marker.write_bytes(original)
    stale=json.loads(original)
    stale["fingerprint"]="0"*64
    altered=json.dumps(stale).encode("utf-8")
    try:
        marker.write_bytes(altered)
        result=start(target,troubleshoot=True)
        require(result,False)
        assert "reason=stale-environment" in result.stderr
        assert marker.read_bytes()==altered
        assert "no changes made" in result.stderr
    finally:
        marker.write_bytes(original)
    with tempfile.TemporaryDirectory(prefix="seb launcher ") as name:
        unknown=Path(name)
        sentinel=unknown/"keep.txt"
        sentinel.write_bytes(b"do not replace")
        result=start(unknown)
        require(result,False)
        assert set(p.name for p in unknown.iterdir())=={"keep.txt"}
        assert sentinel.read_bytes()==b"do not replace"
    print("Platform launcher first initialization, reuse, stale/unrecognized refusal passed")


if __name__=="__main__":
    main()
