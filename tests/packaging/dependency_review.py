"""Generate dependency SBOM and check exact locked Python versions against OSV.

Network access is restricted to this test-only evidence job. No product input,
user data, package contents, credentials or paths are sent to the database.
"""
from __future__ import annotations

from email.parser import BytesParser
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tomllib
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
import zipfile

ROOT=Path(__file__).resolve().parents[2]
PYPROJECT=tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))
VERSION=PYPROJECT["project"]["version"]
EXPECTED_LICENSES={
    "setuptools":{"MIT"},
    "playwright":{"Apache-2.0","Apache Software License"},
    "greenlet":{"MIT","MIT AND PSF-2.0","MIT AND Python-2.0","MIT OR PSF-2.0","MIT License","Python Software Foundation License"},
    "pyee":{"MIT","MIT License"},
    "typing-extensions":{"PSF-2.0","Python Software Foundation License","PSF License"},
    "textual":{"MIT","MIT License"},
    "rich":{"MIT","MIT License"},
    "markdown-it-py":{"MIT","MIT License"},
    "mdit-py-plugins":{"MIT","MIT License"},
    "mdurl":{"MIT","MIT License"},
    "linkify-it-py":{"MIT","MIT License"},
    "platformdirs":{"MIT","MIT License"},
    "pygments":{"BSD-2-Clause","BSD License"},
}

# Observed and reviewed on the exact hash-locked setuptools wheel. These
# libraries are confined to build infrastructure and are never redistributed
# in the product. A changed vendor version or declaration requires review.
VENDORED_BUILD_LICENSES = {
    ("autocommand","2.2.2"): {"GNU Lesser General Public License v3 (LGPLv3)"},
    ("backports-tarfile","1.2.0"): {"MIT License"},
    ("importlib-metadata","8.7.1"): {"Apache-2.0"},
    ("jaraco-text","4.0.0"): {"MIT License"},
    ("jaraco-context","6.1.0"): {"MIT"},
    ("jaraco-functools","4.4.0"): {"MIT"},
    ("more-itertools","10.8.0"): {"MIT"},
    ("packaging","26.3"): {"Apache-2.0 OR BSD-2-Clause"},
    ("platformdirs","4.4.0"): {"MIT"},
    ("tomli","2.4.0"): {"MIT"},
    ("wheel","0.46.3"): {"MIT"},
    ("zipp","3.23.0"): {"MIT"},
}
VENDORED_PARENT = ("setuptools","84.2.1",
                   "ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2")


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


def parse_metadata(data):
    info=BytesParser().parsebytes(data)
    if not info["Name"] or not info["Version"]:
        raise ValueError("incomplete distribution metadata")
    name=re.sub(r"[-_.]+","-",info["Name"]).lower()
    expression=info.get("License-Expression")
    classifiers=[s.rsplit("::",1)[-1].strip() for s in info.get_all("Classifier",[])
                 if s.startswith("License ::")]
    license_field=info.get("License")
    licenses={expression} if expression else set(classifiers)
    if not licenses and license_field and len(license_field)<200:
        licenses={license_field.strip()}
    return name,info["Version"],sorted(licenses),info.get_all("Requires-Dist",[])


def metadata(path):
    with zipfile.ZipFile(path) as wheel:
        names=[name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
        top=[n for n in names if len(PurePosixPath(n).parts)==2]
        if len(top)!=1 or len(names)!=len(set(names)):
            raise ValueError("wheel root metadata ambiguous")
        nested=[]
        for name in sorted(set(names)-set(top)):
            data=wheel.read(name)
            nested.append((name,sha256(data).hexdigest(),parse_metadata(data)))
        return parse_metadata(wheel.read(top[0])),nested


def request_json(url,body=None):
    request=Request(url,data=None if body is None else json.dumps(body).encode(),
                    headers={"Content-Type":"application/json","User-Agent":"SEB-CI-dependency-review"})
    with urlopen(request,timeout=60) as response:
        return json.load(response)


def collect_locks():
    locks={}
    for scope,filename in (("build","requirements-build.lock"),("test","requirements-browser.lock"),("optional-ui","requirements-tui.lock")):
        for name,(version,hashes) in locked(ROOT/filename).items():
            if name in locks:
                previous,previous_hashes,previous_scope=locks[name]
                if (version,hashes)!=(previous,previous_hashes):
                    raise ValueError("conflicting dependency locks")
                scope_value=previous_scope+","+scope
            else:
                scope_value=scope
            locks[name]=(version,hashes,scope_value)
    optional=PYPROJECT["project"].get("optional-dependencies",{})
    tui_lock=locked(ROOT/"requirements-tui.lock")
    if (PYPROJECT["project"]["dependencies"] or set(optional)!={"tui"} or
            set(optional["tui"])!={f"{name}=={version}" for name,(version,_) in tui_lock.items()}):
        raise ValueError("core/optional dependency policy changed")
    return locks


def locked_wheels(release, hashes):
    """Select every approved wheel hash, independent of the runner platform."""
    selected={}
    for item in release["urls"]:
        digest=item["digests"]["sha256"]
        if digest not in hashes:
            continue
        name=item["filename"]
        url=urlsplit(item["url"])
        if (item["packagetype"]!="bdist_wheel" or item.get("yanked") or
                not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",name) or
                url.scheme!="https" or url.netloc!="files.pythonhosted.org" or
                url.path.rsplit("/",1)[-1]!=name or digest in selected):
            raise ValueError("invalid locked wheel release entry")
        selected[digest]=(name,item["url"])
    if set(selected)!=hashes or len({name for name,_ in selected.values()})!=len(hashes):
        raise ValueError("missing or ambiguous locked wheel")
    return selected


def acquire_all(wheel_dir, locks):
    wheel_dir.mkdir(exist_ok=False)
    for name,(version,hashes,_) in sorted(locks.items()):
        release=request_json(f"https://pypi.org/pypi/{name}/{version}/json")
        for digest,(filename,url) in sorted(locked_wheels(release,hashes).items()):
            with urlopen(url,timeout=120) as response:
                if urlsplit(response.geturl()).netloc!="files.pythonhosted.org":
                    raise ValueError("unexpected wheel download origin")
                data=response.read()
            if sha256(data).hexdigest()!=digest:
                raise ValueError("locked wheel digest mismatch")
            with (wheel_dir/filename).open("xb") as stream:
                stream.write(data)


def review_wheels(wheel_dir, locks):
    components=[]
    observed=set()
    review=[]
    queries=set()
    dependencies=[]
    for path in sorted(wheel_dir.glob("*.whl")):
        digest=sha256(path.read_bytes()).hexdigest()
        if digest not in {h for _,hashes,_ in locks.values() for h in hashes}:
            raise ValueError("dependency wheel not in exact lock")
        (name,version,licenses,requirements),nested=metadata(path)
        expected,hashes,scope=locks[name]
        if version!=expected or digest not in hashes or (name,digest) in observed:
            raise ValueError("dependency wheel not in exact lock")
        observed.add((name,digest))
        queries.add((name,version))
        if not licenses or not set(licenses)<=EXPECTED_LICENSES.get(name,set()):
            review.append({"name":name,"wheel":path.name,"sha256":digest,"licenses":licenses,"reason":"unreviewed-license-metadata"})
        parent=f"pkg:pypi/{name}@{version}#wheel/{digest}"
        components.append({"type":"library","bom-ref":parent,
                           "name":name,"version":version,"purl":f"pkg:pypi/{name}@{version}",
                           "scope":"optional" if "optional-ui" in scope else "excluded","hashes":[{"alg":"SHA-256","content":digest}],
                           "licenses":[{"license":{"name":v}} for v in licenses],
                           "properties":[{"name":"seb:dependency-role","value":scope},
                                         {"name":"seb:wheel-filename","value":path.name},
                                         {"name":"seb:requires-dist","value":json.dumps(requirements)}]})
        refs=[]
        for location,metadata_hash,(vn,vv,vl,vr) in nested:
            ref=f"{parent}#vendored/{location}"
            refs.append(ref)
            queries.add((vn,vv))
            allowed=(VENDORED_BUILD_LICENSES.get((vn,vv),set())
                     if (name,version,digest)==VENDORED_PARENT and scope=="build" else set())
            if not vl or not set(vl)<=allowed:
                review.append({"name":vn,"version":vv,"parent":parent,
                               "licenses":vl,"reason":"unreviewed-vendored-license-metadata"})
            components.append({"type":"library","bom-ref":ref,"name":vn,"version":vv,
                               "purl":f"pkg:pypi/{vn}@{vv}","scope":"excluded",
                               "licenses":[{"license":{"name":v}} for v in vl],
                               "properties":[{"name":"seb:dependency-role","value":"vendored-"+scope},
                                             {"name":"seb:parent-wheel-sha256","value":digest},
                                             {"name":"seb:metadata-sha256","value":metadata_hash},
                                             {"name":"seb:requires-dist","value":json.dumps(vr)}]})
            dependencies.append({"ref":ref,"dependsOn":[]})
        dependencies.append({"ref":parent,"dependsOn":refs})
    expected={(name,h) for name,(_,hashes,_) in locks.items() for h in hashes}
    if observed!=expected:
        raise ValueError("incomplete dependency wheel inventory")
    return components, dependencies, queries, review


def main():
    wheel_dir=Path(sys.argv[1])
    output=Path(sys.argv[2])
    output.mkdir(exist_ok=True)
    locks=collect_locks()
    if sys.argv[3:]==["--download"]:
        acquire_all(wheel_dir,locks)
    elif sys.argv[3:]:
        raise ValueError("unexpected arguments")
    components,dependencies,queries,review=review_wheels(wheel_dir,locks)
    app={"type":"application","bom-ref":f"pkg:pypi/signal-export-beautifier@{VERSION}",
         "name":"signal-export-beautifier","version":VERSION,
         "purl":f"pkg:pypi/signal-export-beautifier@{VERSION}",
         "licenses":[{"license":{"id":"MIT"}}]}
    bom={"bomFormat":"CycloneDX","specVersion":"1.6","version":1,
         "metadata":{"component":app,"properties":[{"name":"seb:runtime-dependencies","value":"core:none; tui:optional"}]},
         "components":components,"dependencies":[{"ref":app["bom-ref"],"dependsOn":sorted(c["bom-ref"] for c in components if c.get("scope")=="optional")}]+dependencies}
    (output/"sbom.cdx.json").write_text(json.dumps(bom,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"sbom":bom},sort_keys=True),flush=True)
    versions=sorted(queries)
    response=request_json("https://api.osv.dev/v1/querybatch",{"queries":[
        {"version":version,"package":{"name":name,"ecosystem":"PyPI"}} for name,version in versions]})
    results=response.get("results")
    if not isinstance(results,list) or len(results)!=len(versions):
        raise ValueError("incomplete vulnerability database response")
    findings=[]
    for (name,version),result in zip(versions,results):
        for item in result.get("vulns",[]):
            findings.append({"package":name,"version":version,"id":item["id"]})
    report={"queried_versions":[{"name":n,"version":v} for n,v in versions],
            "database":"OSV PyPI exact-version query","findings":findings,"license_review":review,
            "scope":"every hash-locked Python build/test/optional UI wheel (all platforms) and nested vendored distributions with metadata; core runtime dependency set empty",
            "wheel_count":sum(len(hashes) for _,hashes,_ in locks.values()),
            "limitations":["Browser binaries and runner toolchain are external test infrastructure.",
                           "GitHub Actions pins are reviewed separately; this is not a source-code vulnerability scan.",
                           "Metadata-based license review covers locked build/test and optional UI wheels. Dependencies are installed separately, not bundled in the product; LGPL autocommand is build-only."]}
    (output/"dependency-review.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps({"dependency_review":report},sort_keys=True),flush=True)
    if findings or review:
        raise SystemExit("dependency findings require review")


if __name__=="__main__":
    main()
