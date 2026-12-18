"""Execute both sides of each characterization in isolated Python processes."""
import os
from pathlib import Path
import subprocess
import sys

CASES=(
    ("before-scope","test_revision_scope_characterization.py","0"),
    ("candidate","test_revision_scope_characterization.py","1"),
    ("before-dom","test_revision_dom_characterization.py","0"),
    ("candidate","test_revision_dom_characterization.py","1"),
)

def main():
    failed=False
    for checkout,test,repaired in CASES:
        env=dict(os.environ,PYTHONPATH=str(Path(checkout,"src").resolve()),
                 SEB_EXPECT_REPAIRED=repaired)
        print("Characterization checkout:",checkout,"test:",test,"repaired:",repaired,flush=True)
        result=subprocess.run([sys.executable,"-m","unittest","discover",
                               "-s","tests/supplemental","-p",test,"-v"],env=env)
        failed |= result.returncode != 0
    return int(failed)

if __name__=="__main__":
    sys.exit(main())
