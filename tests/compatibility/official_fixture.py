"""Check exact upstream native-exporter golden fixture, not a hand-built imitation."""
import argparse
from collections import Counter
from hashlib import sha1, sha256
import io
import json
from pathlib import Path
import tempfile

from signal_export_beautifier.canonical import CanonicalReader
from signal_export_beautifier.relationships import RelationshipIndex
from signal_export_beautifier.generation import build_archive, verify_current, IncompleteArchive
from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.projection import ProjectionPolicy

GIT_BLOB="7699ca3074520c1c300f39fbc04660f56cea0b24"
METADATA=b'{"version":1}'


def main(path):
    raw=path.read_bytes()
    assert sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==GIT_BLOB
    physical=raw.splitlines(keepends=True)
    assert len(physical)==12
    original=[json.loads(line) for line in physical]
    reader=CanonicalReader(io.BytesIO(METADATA),io.BytesIO(raw))
    records=list(reader.records())
    assert len(records)==13
    assert Counter(r.kind for r in records)=={
        "metadata":1,"backupInfo":1,"account":1,"recipient":7,"chat":1,"chatItem":2}
    offset=0
    for line,record in zip(physical,records[1:]):
        assert (record.raw.offset,record.raw.length,record.raw.sha256)==(
            offset,len(line),sha256(line).hexdigest())
        offset+=len(line)
    assert offset==len(raw)
    assert all(r.disposition=="interpreted" for r in records),[
        (r.kind,r.disposition,r.diagnostics) for r in records if r.disposition!="interpreted"]
    index=RelationshipIndex.build(reader.namespace,records)
    resolved=[index.resolve(r) for r in records]
    deleted=[r for r in resolved if r.kind=="recipient" and r.payload["variant"]=="deletedContact"]
    assert len(deleted)==1
    assert deleted[0].payload["source_id"]=="7"
    for record,raw_message in zip(resolved[-2:],original[-2:]):
        item=raw_message["chatItem"]
        assert record.payload["body"]==item["standardMessage"]["text"]["body"]
        assert record.payload["sent"]["utc_ms"]==item["dateSent"]
        assert record.payload["received"]["utc_ms"]==item["incoming"]["dateReceived"]
        assert record.payload["quote"]["resolution"]=="unresolved"
    assert resolved[-1].payload["quote"]["author_status"]=="resolved"
    with tempfile.TemporaryDirectory(prefix="seb-official-fixture-") as name:
        root=Path(name).resolve()
        source=root/"source"
        source.mkdir()
        (source/"metadata.json").write_bytes(METADATA)
        (source/"main.jsonl").write_bytes(raw)
        archive=root/"archive"
        try:
            build_archive(source,archive)
        except IncompleteArchive:
            pass
        else:
            raise AssertionError("strict publication accepted missing quote targets")
        generation,result=build_archive(source,archive,best_effort=True)
        assert result.status=="valid-incomplete"
        assert verify_current(archive).status=="valid-incomplete"
        objects=archive/"generations"/generation/"objects"
        assert (objects/sha256(raw).hexdigest()).read_bytes()==raw
        chat=result.manifest["namespace"]+":conversation:1"
        view=root/"view"
        output=export_bundle(archive,view,ProjectionPolicy((chat,),best_effort=True), original_source=source)
        assert output.status=="valid-incomplete"
        messages=[json.loads(line) for line in (view/"messages.jsonl").read_bytes().splitlines()]
        assert len(messages)==2
        assert all(row["quote"]=={"state":"unavailable","target_id":None,"body":None} for row in messages)
    print(json.dumps({"upstream_git_blob":GIT_BLOB,"raw_sha256":sha256(raw).hexdigest(),
                      "physical_records":len(physical),"raw_preservation":"verified",
                      "strict":"refused-unresolved-targets","best_effort":"valid-incomplete"}))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("fixture",type=Path)
    main(parser.parse_args().fixture)
