"""Run supplemental checks against the pinned candidate without modifying it."""
import os
from pathlib import Path
import subprocess
import sys

root=Path.cwd()
scripts=root/"tests"/"supplemental"
candidate=root/"candidate"
env={**os.environ,"PYTHONPATH":str(candidate/"src")}
subprocess.run([sys.executable,str(scripts/"test_pagination_edges.py")],
               cwd=candidate,env=env,check=True)
if os.environ.get("SEB_BROWSER")=="chromium":
    subprocess.run([sys.executable,str(scripts/"test_determinism.py")],
                   cwd=candidate,env=env,check=True)
