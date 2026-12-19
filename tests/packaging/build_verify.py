"""Build and validate reproducible private-release candidates without publishing."""
from __future__ import annotations

import base64
import csv
from datetime import datetime, timezone
from email.parser import BytesParser
from hashlib import sha256
import gzip
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import struct
import zlib
import sys
import tarfile
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "signal_export_beautifier"
sys.path.insert(0,str(ROOT/"tests"/"canonical"))
from test_package_boundary import EXPECTED_MODULES, EXPECTED_RESOURCES

PRODUCT = set(EXPECTED_MODULES+EXPECTED_RESOURCES)
TOP = {"LICENSE","README.md","pyproject.toml","MANIFEST.in",
       "signal-export-beautifier.py","requirements-build.lock","requirements-tui.lock","init_env.py","start.sh","start.cmd"}
EGG = {"PKG-INFO","SOURCES.txt","dependency_links.txt","entry_points.txt","top_level.txt","requires.txt"}
DIST = {"METADATA","WHEEL","RECORD","entry_points.txt","top_level.txt","licenses/LICENSE"}
PROJECT = tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]
VERSION = PROJECT["version"]
EPOCH = int(os.environ["SOURCE_DATE_EPOCH"])


def require(condition,reason):
    if not condition:
        raise AssertionError(reason)


def valid_name(name):
    parts=PurePosixPath(name).parts
    require(bool(parts) and not name.startswith("/") and "\\" not in name and
            all(p not in {".",".."} for p in parts),"unsafe artifact path")


def run(*args,cwd):
    subprocess.run([sys.executable,*args],cwd=cwd,check=True,timeout=180)


def source_copy(path):
    path.mkdir()
    for name in TOP:
        shutil.copyfile(ROOT/name,path/name)
    for name in PRODUCT:
        target=path/"src"/PACKAGE/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/"src"/PACKAGE/name,target)


def normalize_generated(name,data):
    """Only generated build metadata is normalized; product bytes stay exact."""
    value=data.replace(b"\r\n",b"\n")
    if name.endswith("/SOURCES.txt"):
        value=b"\n".join(sorted(value.replace(b"\\",b"/").splitlines()))+b"\n"
    return value


def normalize_wheel(raw,target):
    # Stored ZIP entries avoid compression-library/OS variation. Recompute
    # RECORD after normalizing generated metadata, not product payload.
    with zipfile.ZipFile(raw) as archive:
        names=archive.namelist()
        require(len(names)==len(set(names)),"duplicate raw wheel entry")
        payload={}
        record=None
        for name in names:
            valid_name(name)
            if name.endswith(".dist-info/RECORD"):
                require(record is None,"multiple wheel RECORD files")
                record=name
                continue
            data=archive.read(name)
            if ".dist-info/" in name and not name.endswith("/licenses/LICENSE"):
                data=normalize_generated(name,data)
            payload[name]=data
        require(record is not None,"wheel RECORD missing")
        out=io.StringIO(newline="")
        writer=csv.writer(out,lineterminator="\n")
        for name in sorted(payload):
            data=payload[name]
            digest=base64.urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
            writer.writerow((name,"sha256="+digest,len(data)))
        writer.writerow((record,"",""))
        payload[record]=out.getvalue().encode("utf-8")
        stamp=datetime.fromtimestamp(EPOCH,timezone.utc).timetuple()[:6]
        with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_STORED) as output:
            for name,data in sorted(payload.items()):
                info=zipfile.ZipInfo(name,date_time=stamp)
                info.create_system=3
                info.external_attr=0o100644<<16
                info.compress_type=zipfile.ZIP_STORED
                output.writestr(info,data)


def stored_gzip(data):
    """RFC 1952 container with fixed-size RFC 1951 stored blocks.

    Build-only encoding: independent of the platform's zlib block splitter.
    """
    output=io.BytesIO()
    output.write(b"\x1f\x8b\x08\x00"+struct.pack("<I",EPOCH)+b"\x00\xff")
    for start in range(0,max(1,len(data)),65535):
        chunk=data[start:start+65535]
        output.write(bytes([int(start+len(chunk)==len(data))]))
        output.write(struct.pack("<HH",len(chunk),65535^len(chunk)))
        output.write(chunk)
    output.write(struct.pack("<II",zlib.crc32(data)&0xffffffff,len(data)&0xffffffff))
    encoded=output.getvalue()
    require(gzip.decompress(encoded)==data,"gzip round-trip mismatch")
    return encoded


def normalize_sdist(raw,target):
    """Setuptools' tar metadata is not deterministic; normalize exact members."""
    with tarfile.open(raw,"r:gz") as archive:
        members=archive.getmembers()
        names=[m.name for m in members]
        require(len(names)==len(set(names)),"duplicate sdist member")
        buffer=io.BytesIO()
        with tarfile.open(fileobj=buffer,mode="w",format=tarfile.PAX_FORMAT) as out:
            for m in sorted(members,key=lambda v:v.name):
                valid_name(m.name)
                require(m.isdir() or m.isfile(),"unexpected sdist member type")
                clean=tarfile.TarInfo(m.name)
                clean.type=m.type
                data=archive.extractfile(m).read() if m.isfile() else b""
                leaf="/".join(PurePosixPath(m.name).parts[1:])
                if m.isfile() and (leaf in {"PKG-INFO","setup.cfg"} or ".egg-info/" in leaf):
                    data=normalize_generated(leaf,data)
                clean.size=len(data)
                clean.mode=0o755 if m.isdir() else 0o644
                clean.mtime=EPOCH
                clean.uid=clean.gid=0
                out.addfile(clean,io.BytesIO(data) if m.isfile() else None)
        target.write_bytes(stored_gzip(buffer.getvalue()))


def inspect_sdist(path):
    with tarfile.open(path,"r:gz") as archive:
        entries={}
        roots=set()
        for m in archive.getmembers():
            valid_name(m.name)
            parts=PurePosixPath(m.name).parts
            roots.add(parts[0])
            require(m.isdir() or m.isfile(),"unexpected sdist type")
            if m.isfile():
                name="/".join(parts[1:])
                require(name not in entries,"duplicate sdist file")
                entries[name]=archive.extractfile(m).read()
        require(len(roots)==1,"multiple sdist roots")
        expected=TOP|{"PKG-INFO","setup.cfg"}|{"src/"+PACKAGE+"/"+n for n in PRODUCT}|{
            "src/"+PACKAGE+".egg-info/"+n for n in EGG}
        require(entries.keys()==expected,"sdist file inventory mismatch: "+str(entries.keys()^expected))
        for name in TOP|{"src/"+PACKAGE+"/"+n for n in PRODUCT}:
            require(entries[name]==(ROOT/name).read_bytes(),"sdist payload mismatch: "+name)


def inspect_wheel(path):
    with zipfile.ZipFile(path) as archive:
        names=archive.namelist()
        require(len(names)==len(set(names)),"duplicate wheel member")
        dist=PACKAGE+"-"+VERSION+".dist-info/"
        expected={PACKAGE+"/"+n for n in PRODUCT}|{dist+n for n in DIST}
        require(set(names)==expected,"wheel inventory mismatch: "+str(set(names)^expected))
        for name in names:
            valid_name(name)
        for name in PRODUCT:
            require(archive.read(PACKAGE+"/"+name)==(ROOT/"src"/PACKAGE/name).read_bytes(),"wheel payload mismatch: "+name)
        require(archive.read(dist+"licenses/LICENSE")== (ROOT/"LICENSE").read_bytes(),"license mismatch")
        meta=BytesParser().parsebytes(archive.read(dist+"METADATA"))
        require(meta["Version"]==VERSION and meta["Name"]=="signal-export-beautifier","incorrect metadata")
        require(meta.get_all("Provides-Extra")==["tui"],"unexpected optional dependency group")
        expected={f'{v};extra=="tui"' for v in PROJECT["optional-dependencies"]["tui"]}
        require({v.replace(" ","") for v in meta.get_all("Requires-Dist",[])}==expected,
                "unexpected dependency or missing optional lock metadata")
        require(meta["Requires-Python"]==">=3.11","unexpected Python compatibility metadata")
        require(meta["License-Expression"]=="MIT","unexpected license")
        rows=list(csv.reader(io.StringIO(archive.read(dist+"RECORD").decode("utf-8"))))
        require(len(rows)==len(names) and {r[0] for r in rows}==set(names),"invalid RECORD inventory")
        for name,digest,size in rows:
            if name==dist+"RECORD":
                require(not digest and not size,"self-referential RECORD")
            else:
                data=archive.read(name)
                expected_hash="sha256="+base64.urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
                require(digest==expected_hash and int(size)==len(data),"RECORD mismatch: "+name)


def build_once(base):
    source=base/"source"
    source_copy(source)
    out=base/"dist"
    out.mkdir()
    run("-c","from setuptools.build_meta import build_sdist,build_wheel;build_sdist('dist');build_wheel('dist')",cwd=source)
    wheel,=list((source/"dist").glob("*.whl"))
    sdist,=list((source/"dist").glob("*.tar.gz"))
    target=out/sdist.name
    normalize_sdist(sdist,target)
    normalize_wheel(wheel,out/wheel.name)
    inspect_sdist(target)
    inspect_wheel(out/wheel.name)
    return out


def main():
    with tempfile.TemporaryDirectory(prefix="seb-build-") as name:
        base=Path(name).resolve()
        (base/"first").mkdir()
        (base/"second").mkdir()
        first=build_once(base/"first")
        second=build_once(base/"second")
        output=ROOT/"dist"
        output.mkdir(exist_ok=False)
        for artifact in sorted(first.iterdir()):
            data=artifact.read_bytes()
            require(data==(second/artifact.name).read_bytes(),"nonreproducible artifact: "+artifact.name)
            (output/artifact.name).write_bytes(data)
            print(json.dumps({"artifact":artifact.name,"bytes":len(data),"sha256":sha256(data).hexdigest()},sort_keys=True))
            if artifact.suffix==".whl":
                with zipfile.ZipFile(artifact) as zip_file:
                    print(json.dumps({"wheel_member_hashes":{n:sha256(zip_file.read(n)).hexdigest() for n in sorted(zip_file.namelist())}},sort_keys=True))
        # Rebuild from the normalized sdist, not the checkout.
        sdist,=list(output.glob("*.tar.gz"))
        extracted=base/"from-sdist"
        extracted.mkdir()
        with tarfile.open(sdist,"r:gz") as archive:
            archive.extractall(extracted,filter="data")
        source,=list(extracted.iterdir())
        run("-c","from setuptools.build_meta import build_wheel;build_wheel('dist')",cwd=source)
        rebuilt,=list((source/"dist").glob("*.whl"))
        normalized=base/rebuilt.name
        normalize_wheel(rebuilt,normalized)
        inspect_wheel(normalized)
        require(normalized.read_bytes()==(output/rebuilt.name).read_bytes(),"sdist rebuild differs")
        print("Reproducible wheel and normalized sdist; isolated sdist rebuild identical.")


if __name__=="__main__":
    main()
