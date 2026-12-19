"""Deterministic, synthetic full-path scale benchmark; Linux measurement harness."""
import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import tempfile
import time

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive, verify_current
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.verify_derivative import verify_derivative

MIB = 1024 ** 2


def rss_mib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def row(value):
    return json.dumps(value,separators=(",",":")).encode()+b"\n"


def make_source(path, messages, media_bytes, attachment_every=0):
    path.mkdir()
    (path/"metadata.json").write_bytes(b'{"version":1}\n')
    attachments = []
    if media_bytes:
        files = path/"files"
        files.mkdir()
        # Each attachment respects the source uint32 size field. Distinct
        # deterministic blocks prevent deduplication hiding the workload.
        remaining_total = media_bytes
        number = 0
        while remaining_total:
            size = min(remaining_total, 1024*MIB)
            digest = sha256()
            sample = sha256(f"synthetic-scale-fixture-{number}".encode()).digest() * (MIB // 32)
            temp = files/"temporary"
            with temp.open("wb") as stream:
                remaining = size
                while remaining:
                    data = sample[:min(remaining,MIB)]
                    stream.write(data)
                    digest.update(data)
                    remaining -= len(data)
            hex_digest = digest.hexdigest()
            location = files/hex_digest[:2]
            location.mkdir(exist_ok=True)
            temp.rename(location/(hex_digest+".bin"))
            attachments.append({"pointer":{"locatorInfo":{"size":size,
                                "plaintextHash":base64.b64encode(digest.digest()).decode()}}})
            remaining_total -= size
            number += 1
    attachment_refs=0
    with (path/"main.jsonl").open("wb") as stream:
        header=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
                {"chat":{"id":"2","recipientId":"1"}}]
        if attachment_every:
            header.extend([{"recipient":{"id":"3","contact":{"profileGivenName":"Synthetic peer"}}},
                           {"chat":{"id":"3","recipientId":"3"}}])
        for item in header:stream.write(row(item))
        for i in range(messages):
            chat="3" if attachment_every and i%2 else "2"
            message={"text":{"body":f"Synthetic record {i:09d}"}}
            item={"chatId":chat,"authorId":"1","outgoing":{},
                  "dateSent":str(1700000000000+i),"standardMessage":message}
            if attachments:
                if attachment_every:
                    if i%attachment_every==0:
                        message["attachments"]=[attachments[(i//attachment_every)%len(attachments)]]
                        attachment_refs+=1
                    if i%100==0:
                        item["revisions"]=[{"chatId":chat,"authorId":"1","outgoing":{},
                            "dateSent":str(1699999000000+i),"standardMessage":{
                            "text":{"body":f"Synthetic historical record {i:09d}"},
                            "attachments":[attachments[i%len(attachments)]]}}]
                        attachment_refs+=1
                elif i==0:
                    message["attachments"]=attachments
                    attachment_refs+=len(attachments)
            stream.write(row({"chatItem":item}))
    return attachment_refs,len(attachments)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--messages",type=int,required=True)
    parser.add_argument("--media-bytes",type=int,required=True)
    parser.add_argument("--max-rss-mib",type=int,required=True)
    parser.add_argument("--work-root",type=Path)
    parser.add_argument("--browser",action="store_true",help="Measure offline Chromium/Firefox UI latency")
    parser.add_argument("--attachment-every",type=int,default=0,help="Distribute references across messages and revisions; 0 preserves sparse fixture")
    args=parser.parse_args()
    if args.messages<1 or args.media_bytes<0 or args.max_rss_mib<1 or args.attachment_every<0:
        parser.error("invalid workload")
    if platform.system()!="Linux":
        parser.error("this measurement uses Linux ru_maxrss units")
    root=args.work_root or Path(tempfile.gettempdir())
    root=root.resolve()
    report={"messages":args.messages,"media_bytes":args.media_bytes,"attachment_every":args.attachment_every,
            "rss_limit_mib":args.max_rss_mib,"python":platform.python_version(),
            "platform":platform.platform(),"logical_cpus":os.cpu_count(),
            "available_cpus":len(os.sched_getaffinity(0)),
            "ram_bytes":os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE"),
            "filesystem_free_bytes":shutil.disk_usage(root).free}
    print(json.dumps({"environment":report},sort_keys=True),flush=True)
    with tempfile.TemporaryDirectory(prefix="seb-scale-",dir=root) as name:
        base=Path(name)
        source,archive,view=base/"source",base/"archive",base/"view"
        start=time.monotonic()
        references,unique=make_source(source,args.messages,args.media_bytes,args.attachment_every)
        report.update(attachment_references=references,unique_media_objects=unique)
        report["fixture_seconds"]=time.monotonic()-start
        start=time.monotonic()
        _, result=build_archive(source,archive)
        if result.status!="valid-complete":
            raise AssertionError(result.status)
        report["build_seconds"]=time.monotonic()-start
        report["build_peak_rss_mib"]=rss_mib()
        start=time.monotonic()
        result=verify_current(archive,expected_sha256=result.manifest_sha256)
        if result.status!="valid-complete":
            raise AssertionError(result.status)
        report["verify_seconds"]=time.monotonic()-start
        start=time.monotonic()
        chats=tuple(result.manifest["namespace"]+":conversation:"+n for n in (("2","3") if args.attachment_every else ("2",)))
        derivative=export_bundle(archive,view,ProjectionPolicy(chats,include_media=bool(args.media_bytes)), original_source=source)
        if derivative.status!="valid-complete":
            raise AssertionError(derivative.status)
        report["export_seconds"]=time.monotonic()-start
        start=time.monotonic()
        if verify_derivative(view,expected_sha256=derivative.manifest_sha256).status!="valid-complete":
            raise AssertionError("derivative verification failed")
        report["derivative_verify_seconds"]=time.monotonic()-start
        report["peak_rss_mib"]=rss_mib()
        report["manifest_sha256"]=result.manifest_sha256
        report["derivative_manifest_sha256"]=derivative.manifest_sha256
        report["source_bytes"]=sum(p.stat().st_size for p in source.rglob("*") if p.is_file())
        report["archive_bytes"]=sum(p.stat().st_size for p in archive.rglob("*") if p.is_file())
        report["derivative_bytes"]=sum(p.stat().st_size for p in view.rglob("*") if p.is_file())
        report["build_messages_per_second"]=args.messages/report["build_seconds"]
        report["export_messages_per_second"]=args.messages/report["export_seconds"]
        report["within_rss_limit"]=report["peak_rss_mib"]<=args.max_rss_mib
        print(json.dumps({"result":report},sort_keys=True),flush=True)
        if not report["within_rss_limit"]:
            raise SystemExit("RSS budget exceeded")
        if args.browser:
            from browser_latency import measure
            for result in measure(view,args.messages,references):
                print(json.dumps({"browser_result":result},sort_keys=True),flush=True)
                if not result["within_limits"]:
                    raise SystemExit("browser scale budget exceeded")


if __name__=="__main__":
    main()
