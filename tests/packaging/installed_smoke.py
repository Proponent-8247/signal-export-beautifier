"""Installed CLI verification, isolated from the source checkout and network."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import signal_export_beautifier
from signal_export_beautifier.version import APP_VERSION


def main():
    checkout=Path(__file__).resolve().parents[2]
    assert not Path(signal_export_beautifier.__file__).is_relative_to(checkout/"src")
    with tempfile.TemporaryDirectory(prefix="seb-installed-") as name:
        root=Path(name).resolve()
        source=root/"source"
        source.mkdir()
        (source/"metadata.json").write_bytes(b'{"version":1}\n')
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
              {"chat":{"id":"2","recipientId":"1"}},
              {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1000","outgoing":{},
                           "standardMessage":{"text":{"body":"installed synthetic message"}}}}]
        (source/"main.jsonl").write_bytes(b"".join(json.dumps(r,separators=(",",":")).encode()+b"\n" for r in rows))
        before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
        env={**os.environ,"PYTHONUTF8":"1","PYTHONPATH":""}
        executable=Path(sys.executable).parent/("signal-export-beautifier.exe" if os.name=="nt" else "signal-export-beautifier")
        for prefix in ([sys.executable,"-I","-m","signal_export_beautifier"],[str(executable)]):
            version=subprocess.check_output([*prefix,"--version"],cwd=root,env=env,text=True).strip()
            assert version==APP_VERSION
        def run(*args):
            result=subprocess.run([str(executable),*map(str,args)],cwd=root,env=env,
                                  capture_output=True,text=True,timeout=90,check=True)
            return json.loads(result.stdout)
        archive=root/"archive"
        view=root/"view"
        plan=run("plan","-i",source,"-o",archive)
        assert not archive.exists()
        built=run("build","-i",source,"-o",archive,"--expect-source-sha256",plan["source_sha256"])
        assert built["status"]=="valid-complete"
        listed=run("list","-i",archive)
        exported=run("export","-i",archive,"-o",view,"--chat",listed["conversations"][0]["id"],"--format","both","--original-source",source)
        assert exported["status"]=="valid-complete"
        assert run("verify","-i",view,"--expect-manifest-sha256",exported["manifest_sha256"])["status"]=="valid-complete"
        assert (view/"export.html").is_file()
        assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    print("Installed isolated CLI end-to-end passed")


if __name__=="__main__":
    main()
