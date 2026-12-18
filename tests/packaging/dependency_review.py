"""Generate dependency SBOM and check exact locked Python versions against OSV.

Network access is restricted to this test-only evidence job. No product input,
user data, package contents, credentials or paths are sent to the database.
"""
from __future__ import annotations

from collections import defaultdict
from email.parser import BytesParser
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tomllib
from urllib.request import Request,urlopen
import zipfile

ROOT=Path(__file__).resolve().parents[2]
PYPROJECT=tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))
VERSION=PYPROJECT["project"]["version"]
EXPECTED_LICENSES={
    "setuptools":{"MIT"},
    "playwright":{"Apache-2.0","Apache Software License"},
    "greenlet":{"MIT","MIT AND PSF-2.0","MIT OR PSF-2.0","MIT License","Python Software Foundation License"},
    "pyee":{"MIT","MIT License"},
    "typing-extensions":{"PSF-2.0","Python Software Foundation License","PSF License"},
}


def locked(path):
    result={}
    for line in path.read_text(encoding="utf-8").replace("\\\n"," ").splitlines():
        line=line.strip()
        if not line or line.startswith("#"):
            continue
        match=re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)\s+((?:\s*--hash=sha256:[0-9a-f]{64})+)",line)
        if not match:
            raise ValueError("invalid or unlocked dependency")
        name,version,hashes=match.groups()
        normalized=re.sub(r"[-_.]+","-",name).lower()
        if normalized in result:
            raise ValueError("duplicate dependency lock")
        result[normalized]=(version,set(re.findall(r"sha256:([0-9a-f]{64})",hashes)))
    return result


def metadata(path):
    with zipfile.ZipFile(path) as wheel:
        names=[name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
        if len(names)!=1:
            raise ValueError("wheel metadata ambiguous")
        info=BytesParser().parsebytes(wheel.read(names[0]))
        name=re.sub(r"[-_.]+","-",info["Name"]).lower()
        version=info["Version"]
        expression=info.get("License-Expression")
        classifiers=[s.rsplit("::",1)[-1].strip() for s in info.get_all("Classifier",[])
                     if s.startswith("License ::")]
        license_field=info.get("License")
        licenses={expression} if expression else set(classifiers)
        if not licenses and license_field and len(license_field)<200:
            licenses={license_field.strip()}
        return name,version,sorted(licenses),info.get_all("Requires-Dist",[])


def request_json(url,body=None):
    request=Request(url,data=None if body is None else json.dumps(body).encode(),
                    headers={"Content-Type":"application/json","User-Agent":"SEB-CI-dependency-review"})
    with urlopen(request,timeout=60) as response:
        return json.load(response)


def main():
    wheel_dir=Path(sys.argv[1])
    output=Path(sys.argv[2])
    output.mkdir(exist_ok=True)
    locks={}
    for scope,filename in (("build","requirements-build.lock"),("test","requirements-browser.lock")):
        for name,(version,hashes) in locked(ROOT/filename).items():
            if name in locks:
                raise ValueError("dependency present in multiple scopes")
            locks[name]=(version,hashes,scope)
    if PYPROJECT["project"]["dependencies"] or PYPROJECT["project"].get("optional-dependencies"):
        raise ValueError("runtime dependency policy changed")
    components=[]
    observed=set()
    review=[]
    for path in sorted(wheel_dir.glob("*.whl")):
        name,version,licenses,requirements=metadata(path)
        expected,hashes,scope=locks[name]
        digest=sha256(path.read_bytes()).hexdigest()
        if version!=expected or digest not in hashes or name in observed:
            raise ValueError("dependency wheel not in exact lock")
        observed.add(name)
        if not licenses or not set(licenses)<=EXPECTED_LICENSES.get(name,set()):
            review.append({"name":name,"licenses":licenses,"reason":"unreviewed-license-metadata"})
        components.append({"type":"library","bom-ref":f"pkg:pypi/{name}@{version}",
                           "name":name,"version":version,"purl":f"pkg:pypi/{name}@{version}",
                           "scope":"excluded","hashes":[{"alg":"SHA-256","content":digest}],
                           "licenses":[{"license":{"name":v}} for v in licenses],
                           "properties":[{"name":"seb:dependency-role","value":scope},
                                         {"name":"seb:requires-dist","value":json.dumps(requirements)}]})
    if observed!=locks.keys():
        raise ValueError("incomplete dependency wheel inventory")
    app={"type":"application","bom-ref":f"pkg:pypi/signal-export-beautifier@{VERSION}",
         "name":"signal-export-beautifier","version":VERSION,
         "purl":f"pkg:pypi/signal-export-beautifier@{VERSION}",
         "licenses":[{"license":{"id":"MIT"}}]}
    bom={"bomFormat":"CycloneDX","specVersion":"1.6","version":1,
         "metadata":{"component":app,"properties":[{"name":"seb:runtime-dependencies","value":"none"}]},
         "components":components,"dependencies":[{"ref":app["bom-ref"],"dependsOn":[]}]}
    (output/"sbom.cdx.json").write_text(json.dumps(bom,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"sbom":bom},sort_keys=True),flush=True)
    names=sorted(locks)
    response=request_json("https://api.osv.dev/v1/querybatch",{"queries":[
        {"version":locks[name][0],"package":{"name":name,"ecosystem":"PyPI"}} for name in names]})
    results=response.get("results")
    if not isinstance(results,list) or len(results)!=len(names):
        raise ValueError("incomplete vulnerability database response")
    findings=[]
    for name,result in zip(names,results):
        for item in result.get("vulns",[]):
            findings.append({"package":name,"version":locks[name][0],"id":item["id"]})
    report={"database":"OSV PyPI exact-version query","findings":findings,"license_review":review,
            "scope":"locked Python build/test wheels; runtime dependency set empty",
            "limitations":["Browser binaries and runner toolchain are external test infrastructure.",
                           "GitHub Actions pins are reviewed separately; this is not a source-code vulnerability scan."]}
    (output/"dependency-review.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps({"dependency_review":report},sort_keys=True),flush=True)
    if findings or review:
        raise SystemExit("dependency findings require review")


if __name__=="__main__":
    main()
