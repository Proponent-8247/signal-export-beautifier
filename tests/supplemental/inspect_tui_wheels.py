"""Report candidate wheel metadata and hashes without installing or importing wheels."""
import json
from hashlib import sha256
from pathlib import Path
from email.parser import BytesParser
import sys
import zipfile
for path in sorted(Path(sys.argv[1]).glob("*.whl")):
    with zipfile.ZipFile(path) as wheel:
        name, = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA") and n.count("/")==1]
        info=BytesParser().parsebytes(wheel.read(name))
        print(json.dumps({"wheel":path.name,"sha256":sha256(path.read_bytes()).hexdigest(),
            "name":info["Name"],"version":info["Version"],"requires_python":info["Requires-Python"],
            "license_expression":info["License-Expression"],"license":str(info["License"])[:180],
            "classifiers":[v for v in info.get_all("Classifier",[]) if v.startswith("License ::")],
            "requires":info.get_all("Requires-Dist",[])},sort_keys=True),flush=True)
