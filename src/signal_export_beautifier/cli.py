"""Public command-line interface for verified preservation and scoped exports."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
import sys
from time import monotonic

from .acquisition import snapshot, DEFAULT_WORKERS, parse_workers, worker_count
from .canonical import CanonicalReader, canonical_json
from .derivative import export_bundle, resolve_output_destination
from .diagnostics import failure_code
from .generation import (IncompleteArchive, build_archive, inspect_recovery, open_archive,
                         promote_generation, quarantine_generation, verify_current, _pointer, preflight_archive_destination)
from .manifest import read_canonical, require
from .private_workspace import PrivateDirectory
from .projection import IncompleteProjection, ProjectionPolicy, _name, call_link_conversation, conversation_sort_key
from .relationships import RelationshipIndex
from .securefs import SecureRoot, preflight_destination
from .verify_archive import verify_projection_input
from .verify_derivative import verify_derivative

from .version import APP_VERSION
EXIT = {"valid-complete": 0, "invalid": 1, "valid-incomplete": 3, "unsupported": 4}


def _path(value):
    # Match the builder's explicit current-user shorthand; no guessed profile path.
    try:
        if not value.strip():
            raise ValueError
        path=Path(value)
        if value.startswith("~") and path.parts[0]!="~":
            raise ValueError
        return path.expanduser().absolute()
    except (OSError,RuntimeError,ValueError):
        raise argparse.ArgumentTypeError("enter a valid local path; only current-user ~ shorthand is supported") from None


def _print(value):
    print(canonical_json(value))


def _progress(enabled):
    # Stage names are fixed internal labels, never paths, identities or text.
    def report(stage):
        if enabled:
            print("Progress: " + stage, file=sys.stderr, flush=True)
    return report


def _activity(enabled):
    if not enabled:
        return None
    last=0.0
    def report(phase,done,total,files,file_total,*,force=False):
        nonlocal last
        now=monotonic()
        if force or now-last>=1:
            print(f"Activity: {phase} {done} {total} {files} {file_total}",file=sys.stderr,flush=True)
            last=now
    return report


def _status(result, diagnostic=lambda _: None, **fields):
    if result.status == "invalid":
        diagnostic("verification-failed")
    elif result.status == "unsupported":
        diagnostic("unsupported-format")
    elif result.status == "valid-incomplete":
        diagnostic("incomplete")
    _print({"status": result.status, "reason": result.reason,
            "manifest_sha256": result.manifest_sha256, **fields})
    return EXIT.get(result.status, 1)


def _source_report(source, destination=None, *, full=False, progress=lambda _: None, activity=None,multithreading=True):
    with SecureRoot(source) as root:
        if destination is not None:
            progress("preflight-destination")
            preflight_archive_destination(root, destination)
        progress("scan-source")
        inv = snapshot(root, include_media=full, activity=activity,multithreading=multithreading)
        progress("index-source")
        with root.open_file("metadata.json") as metadata, root.open_file("main.jsonl") as main:
            reader = CanonicalReader(metadata, main)
            index = RelationshipIndex.build(reader.namespace, reader.records())
            namespace = reader.namespace
        counts, reasons = Counter(), Counter()
        chats = []
        with root.open_file("metadata.json") as metadata, root.open_file("main.jsonl") as main:
            reader = CanonicalReader(metadata, main)
            require(namespace == reader.namespace, "source changed during inspection")
            for record in reader.records():
                item = index.resolve(record)
                counts[item.disposition] += 1
                if item.disposition not in {"interpreted","blank"}:
                    reasons.update(item.diagnostics or ("unclassified-incomplete",))
                if item.kind == "chat" and item.payload and item.payload.get("entity_id"):
                    chats.append(item.payload["entity_id"])
        progress("recheck-source")
        require(snapshot(root, include_media=full, activity=activity, phase="recheck-source", expected=inv,multithreading=multithreading) == inv, "source changed during inspection")
        return {"status":"planned" if destination else "inspected",
                "source_sha256":inv.sha256,"full_source_inventory":full,
                "files":len(inv.files),"bytes":sum(e.length for e in inv.files),
                "namespace":namespace,"dispositions":dict(counts),"incomplete_reasons":dict(reasons),
                "incomplete_records":sum(v for k,v in counts.items() if k not in {"interpreted","blank"}),
                "source_profile":reader.profile,
                "conversation_ids":sorted(set(chats),key=conversation_sort_key),
                "interpretation_complete_before_media":counts.keys() <= {"interpreted","blank"}}


def _archive_chats(path, *, expected=None, labels=False, progress=lambda _: None,multithreading=True,activity=None):
    progress("verify-archive-input")
    with open_archive(path) as root, root.lock_file("LOCK"):
        pointer = _pointer(root)
        require(pointer is not None, "no published generation")
        require(expected is None or pointer["manifest_sha256"] == expected, "archive changed")
        generation = root.path/"generations"/pointer["generation"]
        result = verify_projection_input(generation,expected_sha256=pointer["manifest_sha256"],multithreading=multithreading,activity=activity)
        if result.status == "unsupported":
            from .manifest import UnsupportedArchive
            raise UnsupportedArchive("unsupported archive contract")
        require(result.valid,"private archive failed verification")
        progress("read-conversations")
        counts,reasons=Counter(),Counter()
        chats={}
        profiles={}
        with PrivateDirectory.open(generation) as private:
            with private.read_file("canonical.jsonl") as stream:
                for record in read_canonical(stream):
                    if record.disposition not in {"interpreted","blank"}:
                        reasons.update(record.diagnostics or ("unclassified-incomplete",))
                    if not record.payload:
                        continue
                    if record.kind=="chat":
                        key=record.payload.get("entity_id")
                        if key:
                            require(key not in chats,"ambiguous conversation identity")
                            chats[key]=record.payload.get("recipient_ref") if record.payload.get("recipient_status")=="resolved" else None
                    elif record.kind=="recipient":
                        key=record.payload.get("entity_id")
                        variant=record.payload.get("variant")
                        if variant=="callLink" and key and record.payload.get("identity_status")=="resolved":
                            link=call_link_conversation(record.namespace,record.payload["source_id"])
                            require(link not in chats,"ambiguous call link")
                            chats[link]=key
                        # Incomplete ancillary fields do not invalidate a unique typed profile label.
                        if labels and key and record.payload.get("identity_status")=="resolved":
                            require(key not in profiles,"ambiguous recipient identity")
                            profiles[key]=(variant,record.payload.get("profile"))
                    elif record.kind=="adHocCall" and record.payload.get("recipient_status")=="resolved":
                        counts[call_link_conversation(record.namespace,record.payload["recipient_id"])]+=1
                    elif record.kind=="chatItem":
                        counts[record.payload.get("conversation_ref")]+=1
        entries=[]
        for key in sorted(chats,key=conversation_sort_key):
            item={"id":key,"message_count":counts[key]}
            if labels:
                variant,profile=profiles.get(chats[key],(None,None))
                item["label"]=_name(profile,variant,{},True)
            entries.append(item)
        return result,entries,dict(reasons)


def _redactions(path):
    if path is None:
        return ()
    with SecureRoot(path.parent) as root, root.open_file(path.name) as stream:
        return tuple(line for line in stream.read().decode("utf-8").splitlines() if line)


def build_arg_parser():
    parser=argparse.ArgumentParser(description="Private Signal preservation and verified scoped derivatives")
    parser.add_argument("--version",action="version",version=APP_VERSION)
    commands=parser.add_subparsers(dest="command",required=True)
    def command(name, description):
        p=commands.add_parser(name,help=description,description=description)
        p.add_argument("--no-interactive",action="store_true",help="All commands are noninteractive")
        p.add_argument("--progress",action="store_true",help="Emit non-sensitive phase progress to stderr")
        p.add_argument("--multithreading",action=argparse.BooleanOptionalAction,default=True,
                       help="Parallel independent file I/O (default on; --no-multithreading forces serial even with -mt)")
        p.add_argument("-mt","--workers",type=parse_workers,default=DEFAULT_WORKERS,metavar="N",
                       help="Maximum I/O workers, 1-256 (default 8; 1 is serial)")
        p.add_argument("-troubleshoot","--troubleshoot",action="store_true",help="Emit fixed, non-sensitive diagnostic categories to stderr")
        return p
    def source(p):
        p.add_argument("-i","--input",required=True,type=_path)
    def output(p):
        p.add_argument("-o","--output",required=True,type=_path)
    def best(p):
        p.add_argument("--best-effort",action="store_true",help="Explicitly allow incomplete interpretation (exit 3)")
    def expected(p):
        p.add_argument("--expect-manifest-sha256",help="Trusted externally recorded manifest digest")
    p=command("inspect","Read metadata and JSONL through secure handles; no media scan")
    source(p)
    p=command("plan","Freeze full source inventory and check destination without writing")
    source(p);output(p)
    p=command("preflight","Check destination paths and directory layout without hashing or writing")
    source(p);output(p)
    role=p.add_mutually_exclusive_group()
    role.add_argument("--archive",action="store_true",help="Check an archive destination instead of a new derivative")
    role.add_argument("--archive-path",type=_path,help="Also protect this existing or planned private archive against new-output overlap")
    p=command("build","Publish a private generation, preserving all raw source bytes")
    source(p);output(p);best(p)
    p.add_argument("--expect-source-sha256",help="Require the full source digest from plan before writing")
    p.add_argument("--reuse-verified",action="store_true",help="Reuse an unchanged fully reverified generation")
    p=command("list","List stable private conversation IDs and counts")
    source(p);expected(p)
    p.add_argument("--labels",action="store_true",help="Include private display labels in local output")
    p=command("export","Publish a new portable scoped derivative")
    source(p);output(p);best(p);expected(p)
    guard=p.add_mutually_exclusive_group(required=True)
    guard.add_argument("--original-source",type=_path,help="Original export directory protected against destination overlap")
    guard.add_argument("--detached-source",action="store_true",help="Explicitly acknowledge original source path is unavailable or unknown")
    selection=p.add_mutually_exclusive_group(required=True)
    selection.add_argument("--chat",action="append",help="Stable ID from list; repeat to select multiple")
    selection.add_argument("--chat-stdin",action="store_true",help="Read an explicit JSON array of stable IDs from redirected stdin")
    selection.add_argument("--all-chats",action="store_true",help="Explicitly select every interpreted conversation")
    media=p.add_mutually_exclusive_group()
    media.add_argument("--include-media",action="store_true",help="Include verified downloads and supported inline media previews")
    media.add_argument("--no-media",action="store_true",help="Exclude all media (default)")
    owner=p.add_mutually_exclusive_group()
    owner.add_argument("--hide-owner",action="store_true",help="Use generic owner label (default)")
    owner.add_argument("--show-owner",action="store_true",help="Allow exported owner display label")
    p.add_argument("--mode",choices=("share","private-viewer"),default="share")
    p.add_argument("--format",choices=("html","jsonl","both"),default="html")
    p.add_argument("--redact-file",type=_path,help="UTF-8 file, one case-sensitive literal per line; incompatible with media")
    p=command("verify","Verify a private archive or portable derivative")
    source(p);expected(p)
    p.add_argument("--kind",choices=("archive","derivative"),help="Require this directory role instead of auto-detection")
    p=command("recover","Inspect candidates or explicitly promote a pinned candidate")
    source(p);best(p)
    action=p.add_mutually_exclusive_group()
    action.add_argument("--generation",help="Generation ID to promote")
    action.add_argument("--quarantine-generation",help="Isolate invalid non-current staging; never delete bytes")
    p.add_argument("--expect-current-manifest-sha256",help="Verified CURRENT digest required for quarantine")
    expected(p)
    return parser


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in {"-i","--input","-o","--output","--all-chats","--no-media",
                             "--hide-owner","--debug","--no-interactive"}:
        print("Legacy one-step rendering is disabled. Use build -i SOURCE -o PRIVATE, then "
              "list -i PRIVATE and export -i PRIVATE -o NEW_VIEW --chat ID. "
              "No legacy directory is replaced.",file=sys.stderr)
        return 2
    parser=build_arg_parser()
    args=parser.parse_args(argv)
    progress=_progress(args.progress)
    activity=_activity(args.progress)
    build_summary={}
    io_options={"multithreading":worker_count(args.workers if args.multithreading else False),"activity":activity}
    def diagnostic(code):
        if args.troubleshoot:
            print("Diagnostic: "+code,file=sys.stderr,flush=True)
    try:
        if args.command not in {"inspect"}:
            print("Notice: existing filesystem permissions are retained; keep sensitive data in a trusted location.",file=sys.stderr)
        if args.command=="preflight":
            progress("preflight-destination")
            with SecureRoot(args.input) as root:
                require(root.entry_type("metadata.json")=="file" and root.entry_type("main.jsonl")=="file","required source streams missing")
                if args.archive:
                    preflight_archive_destination(root,args.output)
                else:
                    destination=resolve_output_destination(root,args.output)
                    if args.archive_path is not None:
                        preflight_destination(root,args.archive_path)
                        try:
                            archive=SecureRoot(args.archive_path)
                        except FileNotFoundError:
                            # Two nonexistent leaves in the same directory must not alias.
                            with SecureRoot(args.archive_path.parent) as parent, SecureRoot(destination.parent) as output_parent:
                                if (parent.identity==output_parent.identity and
                                        args.archive_path.name.casefold()==destination.name.casefold()):
                                    raise ValueError("source and destination overlap")
                        else:
                            with archive:
                                preflight_destination(archive,destination)
            _print({"status":"preflight-passed",**({} if args.archive else
                    {"output_path":str(destination),"output_adjusted":destination!=args.output})})
            return 0
        if args.command in {"inspect","plan"}:
            report=_source_report(args.input,getattr(args,"output",None),full=args.command=="plan",progress=progress,**io_options)
            _print(report)
            if not report["interpretation_complete_before_media"]:
                diagnostic("incomplete")
            return 0 if report["interpretation_complete_before_media"] else 3
        if args.command=="build":
            generation,result=build_archive(args.input,args.output,best_effort=args.best_effort,
                                            expected_source_sha256=args.expect_source_sha256, reuse_verified=args.reuse_verified,
                                            fault=progress,summary=build_summary,**io_options)
            _print({"generation":generation,"status":result.status,"manifest_sha256":result.manifest_sha256,**build_summary})
            if result.status=="valid-incomplete":
                diagnostic("incomplete")
            return EXIT[result.status]
        if args.command=="list":
            result,chats,reasons=_archive_chats(args.input,expected=args.expect_manifest_sha256,labels=args.labels,progress=progress,**io_options)
            _print({"status":result.status,"manifest_sha256":result.manifest_sha256,
                    "verification_coverage":result.coverage,"conversations":chats,
                    "dispositions":result.manifest["dispositions"],"incomplete_reasons":reasons,
                    "media_statuses":result.manifest["media_statuses"]})
            if result.status=="valid-incomplete":
                diagnostic("incomplete")
            return EXIT[result.status]
        if args.command=="export":
            progress("preflight-destination")
            with SecureRoot(args.input) as root:
                destination=resolve_output_destination(root,args.output)
            if args.original_source is not None:
                with SecureRoot(args.original_source) as original:
                    preflight_destination(original,destination)
            result,chats,_=_archive_chats(args.input,expected=args.expect_manifest_sha256,progress=progress,**io_options)
            if args.chat_stdin:
                require(not sys.stdin.isatty(), "redirected JSON selection required")
                selected=json.loads(sys.stdin.read())
                require(isinstance(selected,list) and all(isinstance(v,str) for v in selected),
                        "JSON array of conversation IDs required")
                selection=tuple(selected)
            else:
                selection=tuple(v["id"] for v in chats) if args.all_chats else tuple(args.chat)
            policy=ProjectionPolicy(selection,mode=args.mode,include_media=args.include_media,
                                    hide_owner=not args.show_owner,redact_literals=_redactions(args.redact_file),
                                    best_effort=args.best_effort)
            formats=("html","jsonl") if args.format=="both" else (args.format,)
            return _status(export_bundle(args.input,destination,policy,formats=formats,
                                         expected_manifest_sha256=result.manifest_sha256, fault=progress,
                                         original_source=args.original_source, detached_source=args.detached_source,**io_options),diagnostic,
                           output_path=str(destination),output_adjusted=destination!=args.output)
        if args.command=="verify":
            progress("check-integrity")
            with SecureRoot(args.input) as root:
                private="FORMAT" in root.listdir()
            if args.kind is not None and (args.kind=="archive")!=private:
                raise ValueError("selected folder has the wrong directory role")
            verify=verify_current if private else verify_derivative
            return _status(verify(args.input,expected_sha256=args.expect_manifest_sha256,**io_options),diagnostic)
        if args.command=="recover":
            progress("inspect-recovery")
            if args.quarantine_generation:
                if not args.expect_current_manifest_sha256 or args.expect_manifest_sha256 or args.best_effort:
                    parser.error("quarantine requires --expect-current-manifest-sha256 only")
                _print(quarantine_generation(args.input,args.quarantine_generation,args.expect_current_manifest_sha256,**io_options))
                return 0
            if args.expect_current_manifest_sha256:
                parser.error("a current digest requires --quarantine-generation")
            if args.generation:
                if not args.expect_manifest_sha256:
                    parser.error("--generation requires --expect-manifest-sha256")
                return _status(promote_generation(args.input,args.generation,
                               args.expect_manifest_sha256,best_effort=args.best_effort,**io_options),diagnostic)
            if args.expect_manifest_sha256:
                parser.error("an expected recovery digest requires --generation")
            _print({"candidates":inspect_recovery(args.input,**io_options)})
            return 0
    except (IncompleteArchive,IncompleteProjection):
        diagnostic("incomplete")
        if args.command=="build" and build_summary:
            _print({"status":"refused-incomplete",**build_summary})
        print("Strict operation refused incomplete interpretation; use --best-effort only after review.",file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        diagnostic("cancelled")
        print("Cancelled. No unverified candidate will be promoted.",file=sys.stderr)
        return 130
    except (OSError,ValueError,RuntimeError,TypeError,KeyError,OverflowError) as error:
        diagnostic(failure_code(error))
        print("Operation failed: access, compatibility, scope or integrity check. "
              "Check local paths, permissions, selected IDs, and verification status.",file=sys.stderr)
        return 1
    return 1
