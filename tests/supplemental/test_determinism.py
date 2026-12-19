"""Check exact synthetic generation/derivative bytes across process hash seeds."""
import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path.cwd()/"tests"/"canonical"))
from test_generation import fixture, row


def inventory(root):
    return {p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def call(seed,*args):
    proc=subprocess.run([sys.executable,"-m","signal_export_beautifier",*map(str,args)],
        env={**os.environ,"PYTHONHASHSEED":str(seed),"PYTHONUTF8":"1"},
        capture_output=True,text=True,encoding="utf-8",timeout=60)
    assert proc.returncode==0,(args[0],proc.returncode,proc.stderr)
    return json.loads(proc.stdout)


def main():
    with tempfile.TemporaryDirectory() as name:
        base=Path(name).resolve()
        source=base/"source"
        fixture(source)
        events=[
            {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000002",
                "directionless":{},"updateMessage":{"individualCall":{"type":2,"state":3,"direction":1,
                "startedCallTimestamp":"1700000000002"}}}},
            {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000003","outgoing":{},
                "poll":{"question":"Synthetic poll","options":[
                    {"option":"Yes","votes":[{"voterId":"1","voteCount":2}]},{"option":"No"}]}}}
        ]
        with (source/"main.jsonl").open("ab") as stream:
            for event in events:
                stream.write(row(event))
        original=inventory(source)
        outputs=[]
        for seed in (1,2,123):
            archive=base/f"archive-{seed}"
            derivative=base/f"view-{seed}"
            built=call(seed,"build","-i",source,"-o",archive)
            exported=call(seed,"export","-i",archive,"-o",derivative,"--all-chats","--format","both","--include-media")
            assert built["status"]==exported["status"]=="valid-complete"
            call(seed,"verify","-i",archive,"--expect-manifest-sha256",built["manifest_sha256"])
            call(seed,"verify","-i",derivative,"--expect-manifest-sha256",exported["manifest_sha256"])
            # Generation UUID and CURRENT pointer are intentionally variable.
            generation=inventory(archive/"generations"/built["generation"])
            view=inventory(derivative)
            outputs.append({"generation":generation,"derivative":view})
            print(json.dumps({"seed":seed,"manifest_sha256":built["manifest_sha256"],
                "derivative_sha256":exported["manifest_sha256"],
                "generation_files":len(generation),"derivative_files":len(view),
                "inventory_sha256":sha256(json.dumps(outputs[-1],sort_keys=True).encode()).hexdigest()},
                sort_keys=True),flush=True)
        assert outputs[0]==outputs[1]==outputs[2]
        assert inventory(source)==original
        print("Byte-identical generation and derivative under three Python hash seeds")


if __name__=="__main__":
    main()
