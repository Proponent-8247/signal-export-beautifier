"""Strict derivative file, scope, and data-index verification without executing JS."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
import re

from .acquisition import stream_digest, map_files, FileActivity
from .canonical import decode_json
from .derivative_format import (ASSETS, CHUNK_SIZE, DERIVATIVE_FORMAT, EXPORTERS,
                         asset_bytes, assignment, js_value, search_entry)
from .version import APP_VERSION
from .manifest import (InvalidArchive, UnsupportedArchive, digest_string, keys, nonnegative,
                       parse_wire, read_rows, require, wire)
from .private_workspace import PrivateDirectory
from .projection import (PRIVATE_PROFILE_FIELDS, PRIVATE_CHAT_FIELDS, GROUP_DETAIL_FIELDS,
                         EVENT_DETAIL_FIELDS, PRIVATE_EVENT_DETAIL_FIELDS, KNOWN_VARIANTS, EVENT_TYPES)
from .verify_archive import Verification
from .verified_media import identify_signature

_ID = {kind: re.compile(kind + r"-[1-9][0-9]*\Z")
       for kind in ("chat", "message", "recipient")}
_HEADER = {"schema","policy","mode","complete","conversation_count","message_count",
           "media_included","owner_hidden","literal_redaction","warnings","notices"}
_MESSAGE = {"id","conversation_id","author_id","sent","direction","variant","body","body_ranges",
            "reactions","attachments","revisions","quote"}
_OPTIONAL = {"interpretation","received","server_sent","poll","event","delivery","audit","body_completeness","pin_details"}
_STATES = {"known","missing","invalid","ambiguous"}


def _string(value):
    return isinstance(value, str)


def _id(value, kind):
    return isinstance(value, str) and _ID[kind].fullmatch(value) is not None


def _time(value):
    keys(value, {"status","utc_ms"})
    require(value["status"] in _STATES, "invalid projected time status")
    if value["status"] == "known":
        require(isinstance(value["utc_ms"], str) and
                re.fullmatch(r"(0|[1-9][0-9]{0,19})", value["utc_ms"]) and
                int(value["utc_ms"]) <= 2**64-1, "invalid projected timestamp")
    else:
        require(value["utc_ms"] is None, "unknown time has a value")


def _details(value, allowed):
    require(isinstance(value,dict) and value.keys()<=allowed and
            all(type(v) in (str,int,bool) for v in value.values()),"invalid scoped details")


def _meta(meta, summary):
    keys(meta, {"header","conversations","recipients"})
    header = meta["header"]
    keys(header, _HEADER)
    require(header == summary and header["schema"] == "v1.0.0" and header["policy"] == "v1.0.0"
            and header["mode"] in {"share","private-viewer"}, "invalid derivative header")
    require(all(type(header[k]) is bool for k in ("complete","media_included","owner_hidden","literal_redaction")),
            "invalid policy flag")
    require(not (header["literal_redaction"] and header["media_included"]), "incompatible redaction/media")
    require(isinstance(header["warnings"],list) and isinstance(header["notices"],list) and
            all(_string(v) for v in header["warnings"] + header["notices"]) and
            header["complete"] == (not header["warnings"]), "invalid warning status")
    require(isinstance(meta["conversations"],list) and isinstance(meta["recipients"],list), "invalid scoped metadata")
    recipients, chats = {}, {}
    memberships=[]
    private=header["mode"]=="private-viewer"
    for r in meta["recipients"]:
        expected={"id","label","kind"}
        if private:
            expected.add("profile")
            if r.get("kind")=="group":expected.add("members")
        keys(r,expected)
        require(_id(r["id"],"recipient") and r["id"] not in recipients and _string(r["label"]) and
                r["kind"] in {"contact","self","group","callLink","releaseNotes","deletedContact","unknown"}, "invalid recipient")
        recipients[r["id"]] = r["label"]
        if private:
            _details(r["profile"],PRIVATE_PROFILE_FIELDS.get(r["kind"],set()))
            if "members" in r:
                require(isinstance(r["members"],list),"invalid group membership")
                memberships.extend(r["members"])
    for member in memberships:
        keys(member,{"state","recipient_id","recipient_status","inviter_id","inviter_status",
                     "role","joined_at_version","label","label_emoji","timestamp_ms"})
        require(member["state"] in {"member","invited","pending-approval","banned"} and
                member["role"] in {None,"UNKNOWN","DEFAULT","ADMINISTRATOR"} and
                (member["joined_at_version"] is None or nonnegative(member["joined_at_version"])) and
                all(member[k] is None or _string(member[k]) for k in ("label","label_emoji")),"invalid member fields")
        for prefix in ("recipient","inviter"):
            state,ref=member[prefix+"_status"],member[prefix+"_id"]
            require(state in {"resolved","unresolved","ambiguous","not-exported"} and
                    (ref in recipients if state=="resolved" else ref is None),"invalid member identity reference")
        ts=member["timestamp_ms"]
        if ts is not None:_time({"status":"known","utc_ms":ts})
    for c in meta["conversations"]:
        keys(c, {"id","recipient_id","title","message_count"}|({"settings"} if private else set()))
        if private:_details(c["settings"],PRIVATE_CHAT_FIELDS)
        require(_id(c["id"],"chat") and c["id"] not in chats and
                c["recipient_id"] in recipients and _string(c["title"]) and
                nonnegative(c["message_count"]), "invalid conversation")
        chats[c["id"]] = c["message_count"]
    require(nonnegative(header["conversation_count"]) and nonnegative(header["message_count"]) and
            len(chats) == header["conversation_count"] and sum(chats.values()) == header["message_count"],
            "invalid view counts")
    return chats, recipients


def _message(row, chat, recipients, ids, refs, blobs, header, *, nested=False, parent_audit=None, revision_path=()):
    require(isinstance(row,dict) and _MESSAGE <= row.keys() <= _MESSAGE | _OPTIONAL,
            "unexpected projected message fields")
    require(_id(row["id"],"message") and row["id"] not in ids and row["conversation_id"] == chat,
            "duplicate or out-of-scope message")
    ids.add(row["id"])
    require(row["author_id"] is None or row["author_id"] in recipients, "unknown projected author")
    _time(row["sent"])
    require(row["direction"] in {None,"incoming","outgoing","directionless"} and
            row["variant"] in KNOWN_VARIANTS|{"unsupported"} and (row["body"] is None or _string(row["body"])), "invalid message")
    if row["variant"]=="adHocCall":
        require(not nested and row["author_id"] is None and row["direction"] is None
                and row["body"] is None and not any(row[k] for k in ("body_ranges","reactions","attachments","revisions","quote"))
                and isinstance(row.get("event"),dict) and row["event"].get("type")=="adHocCall"
                and row["event"].get("started")==row["sent"], "invalid standalone call record")
    for key in ("received","server_sent"):
        if key in row:
            require(header["mode"] == "private-viewer", "private timestamp in share")
            _time(row[key])
    if header["mode"]=="private-viewer":
        audit=row.get("audit")
        keys(audit,{"source_kind","record_ordinal","raw_offset","raw_length","diagnostics","revision_path"})
        require(audit["source_kind"]==("adHocCall" if row["variant"]=="adHocCall" else "chatItem")
                and all(nonnegative(audit[k]) for k in ("record_ordinal","raw_offset","raw_length"))
                and audit["record_ordinal"]>0 and audit["revision_path"]==list(revision_path)
                and isinstance(audit["diagnostics"],list)
                and all(_string(x) and re.fullmatch(r"[a-z0-9-]+",x) for x in audit["diagnostics"]),
                "invalid private audit details")
        if parent_audit is not None:
            require(all(audit[k]==parent_audit[k] for k in audit if k!="revision_path"),"revision audit span mismatch")
    else:
        require("audit" not in row,"private audit details in share")
    require((nested and "interpretation" not in row) or
            (not nested and row.get("interpretation") in {"complete","incomplete"}), "invalid interpretation")
    if header["complete"]:
        require(nested or row["interpretation"]=="complete", "complete derivative contains incomplete message")
        require(row["author_id"] is not None or row["variant"]=="adHocCall", "complete derivative contains unresolved author")
        require(row["variant"]!="unsupported" and row["sent"]["status"]=="known", "complete derivative contains unsupported message or timestamp")
        require(not row.get("audit",{}).get("diagnostics"),"complete derivative contains source diagnostics")
    for key in ("body_ranges","reactions","attachments","revisions"):
        require(isinstance(row[key], list), "invalid message array")
    if "pin_details" in row:
        pin=row["pin_details"];keys(pin,{"pinned","expires","never_expires"})
        _time(pin["pinned"]);_time(pin["expires"])
        require(pin["never_expires"] is None or type(pin["never_expires"]) is bool,"invalid pin expiration")
        require(pin["never_expires"] is None or pin["expires"]["status"]=="missing","conflicting pin expiry")
        require(not header["complete"] or pin["pinned"]["status"]=="known","complete derivative contains invalid pin time")
    for r in row["body_ranges"]:
        keys(r,{"start","length","style"})
        require(nonnegative(r["start"]) and nonnegative(r["length"]) and
                r["style"] in {"BOLD","ITALIC","SPOILER","STRIKETHROUGH","MONOSPACE"}, "invalid body range")
    for r in row["reactions"]:
        keys(r,{"emoji","author_id","sent"})
        require((r["emoji"] is None or _string(r["emoji"])) and
                (r["author_id"] is None or r["author_id"] in recipients),"invalid reaction")
        _time(r["sent"])
        require(not header["complete"] or r["author_id"] is not None, "complete derivative contains unresolved reaction author")
    for a in row["attachments"]:
        keys(a,{"label","state","blob"})
        require(_string(a["label"]) and a["state"] in {"resolved","unavailable","not-requested"},
                "invalid attachment")
        require((a["state"]!="not-requested") == header["media_included"], "attachment contradicts media policy")
        require(not header["complete"] or a["state"]!="unavailable", "complete derivative contains unavailable media")
        if a["state"] == "resolved":
            require(header["media_included"], "media not opted in")
            b=a["blob"]; keys(b,{"sha256","size","signature"})
            require(digest_string(b["sha256"]) and nonnegative(b["size"]) and
                    b["signature"] in {"png","jpeg","gif","webp","pdf","ogg","mp3","iso-base-media","wav","ebml","unknown"},
                    "invalid blob metadata")
            metadata = (b["size"], b["signature"])
            require(blobs.setdefault(b["sha256"],metadata)==metadata, "conflicting blob metadata")
        else:
            require(a["blob"] is None, "unresolved blob reference")
    q=row["quote"]
    if q is not None:
        require(isinstance(q,dict),"invalid quote")
        if q.get("state")=="resolved":
            keys(q,{"state","target_id","author_id","body","sent"})
            require(_id(q["target_id"],"message") and (q["author_id"] is None or q["author_id"] in recipients)
                    and (q["body"] is None or _string(q["body"])), "invalid quote reference")
            refs.add(q["target_id"]); _time(q["sent"])
        else:
            keys(q,{"state","target_id","body"})
            require(q=={"state":"unavailable","target_id":None,"body":None},"unavailable quote exposes content")
    if "poll" in row:
        p=row["poll"];keys(p,{"question","options","votes","has_ended","allow_multiple"})
        require((p["question"] is None or _string(p["question"])) and isinstance(p["options"],list)
                and all(v is None or _string(v) for v in p["options"]) and
                all(p[k] is None or type(p[k]) is bool for k in ("has_ended","allow_multiple")), "invalid poll")
        require(isinstance(p["votes"],list) and len(p["votes"])==len(p["options"]), "invalid poll vote groups")
        for group in p["votes"]:
            require(isinstance(group,list),"invalid poll votes")
            for vote in group:
                keys(vote,{"recipient_id","count"})
                require(vote["recipient_id"] is None or vote["recipient_id"] in recipients,"unknown poll voter")
                require(vote["count"] is None or (nonnegative(vote["count"]) and vote["count"]<=2**32-1),"invalid vote count")
                require(not header["complete"] or (vote["recipient_id"] is not None and vote["count"] is not None),"complete derivative contains unresolved poll vote")
    if "body_completeness" in row:
        require(row["body_completeness"] in {"full-long-text","long-text-unavailable"},"invalid body completeness")
        if row["body_completeness"]=="full-long-text":
            require(_string(row["body"]),"full long text must be a string")
        else:
            require(not header["complete"],"complete derivative contains unavailable long text")
    if "event" in row:
        e=row["event"]
        require(isinstance(e,dict) and {"type"} <= e.keys() <= {"type","started","ended","direction","state","call_type","simple_type","duration_ms","updates","target_id","target_status","details","participants"}
                and e["type"] in EVENT_TYPES|{"unsupported"}, "invalid event")
        require(not header["complete"] or e["type"]!="unsupported","complete derivative contains unsupported event")
        for k in ("started","ended"):
            if k in e:_time(e[k])
        for k in ("direction","state","call_type","simple_type"):
            if k in e:require(_string(e[k]),"invalid event field")
        if "duration_ms" in e:
            require(_string(e["duration_ms"]) and re.fullmatch(r"(0|[1-9][0-9]{0,19})",e["duration_ms"])
                    and int(e["duration_ms"])<=2**64-1,"invalid event duration")
        if e["type"] in {"pinMessage","pollTerminate"}:
            require({"target_id","target_status"} <= e.keys() and e["target_status"] in {"resolved","unavailable"},
                    "invalid event target status")
            if e["target_status"] == "resolved":
                require(_string(e["target_id"]), "invalid event target")
                refs.add(e["target_id"])
            else:
                require(e["target_id"] is None, "unavailable event target must not be exposed")
        else:
            require(not {"target_id","target_status"}.intersection(e), "unexpected event target")
        if "details" in e:
            allowed = EVENT_DETAIL_FIELDS.get(e["type"],set())
            if header["mode"]=="private-viewer":allowed = allowed | PRIVATE_EVENT_DETAIL_FIELDS.get(e["type"],set())
            _details(e["details"],allowed)
        if "participants" in e:
            require(isinstance(e["participants"],list),"invalid event participants")
            for actor in e["participants"]:
                keys(actor,{"role","recipient_id"})
                require(actor["role"] in {"ringer","started_by","admin"} and
                        (actor["recipient_id"] is None or actor["recipient_id"] in recipients),"invalid event participant")
        if "updates" in e:
            require(e["type"]=="groupChange" and isinstance(e["updates"],list),"invalid group updates")
            for update in e["updates"]:
                keys(update,{"type","actors","details"})
                require(update["type"] in GROUP_DETAIL_FIELDS|{"unsupported":set()},"invalid group update type")
                require(not header["complete"] or update["type"]!="unsupported","complete derivative contains unsupported group event")
                _details(update["details"],GROUP_DETAIL_FIELDS.get(update["type"],set()))
                require(_string(update["type"]) and isinstance(update["actors"],list),"invalid group update")
                for actor in update["actors"]:
                    keys(actor,{"role","recipient_id"})
                    require(_string(actor["role"]) and (actor["recipient_id"] is None or
                            actor["recipient_id"] in recipients),"invalid group actor")
    if "delivery" in row:
        require(isinstance(row["delivery"],list), "invalid delivery list")
        for d in row["delivery"]:
            keys(d,{"recipient_id","time","state"})
            require(d["recipient_id"] is None or d["recipient_id"] in recipients,"invalid delivery reference")
            require(d["state"] in {None,"pending","sent","delivered","read","viewed","skipped","failed"},"invalid delivery state")
            _time(d["time"])
    previous_index=-1
    for index,revision in enumerate(row["revisions"]):
        child_path=revision_path+(index,)
        if header["mode"]=="private-viewer":
            path=revision.get("audit",{}).get("revision_path")
            require(isinstance(path,list) and len(path)==len(revision_path)+1 and
                    path[:-1]==list(revision_path) and nonnegative(path[-1]) and
                    path[-1]>previous_index,"invalid source revision path")
            previous_index=path[-1];child_path=tuple(path)
        _message(revision,chat,recipients,ids,refs,blobs,header,nested=True,
                 parent_audit=row.get("audit"),revision_path=child_path)


def _read(directory,name):
    with directory.read_file(name) as stream:
        return stream.read()


def _assignment(directory,name,variable):
    raw=_read(directory,name); prefix=b"window."+variable.encode("ascii")+b" = "
    require(raw.startswith(prefix) and raw.endswith(b";\n"),"invalid data script envelope")
    value=decode_json(raw[len(prefix):-2])
    require(assignment(variable,value)==raw,"noncanonical data script")
    return value


def _search_rows(stream):
    require(stream.readline()==b"window.SEB_SEARCH = [\n","invalid search envelope")
    for line in stream:
        if line==b"];\n":
            require(stream.read(1)==b"","trailing search script content")
            return
        require(line.endswith(b",\n"),"invalid search row")
        row=decode_json(line[:-2])
        require(js_value(row)+b",\n"==line,"noncanonical search row")
        yield row
    raise ValueError("unterminated search index")


def verify_derivative(path: Path, *, expected_sha256=None,multithreading=True,activity=None) -> Verification:
    try:
        with PrivateDirectory.open(path) as root:
            raw=_read(root,"manifest.json"); digest=sha256(raw).hexdigest()
            require(expected_sha256 is None or digest==expected_sha256,"trusted derivative hash mismatch")
            manifest=parse_wire(raw)
            if not isinstance(manifest,dict) or manifest.get("format")!=DERIVATIVE_FORMAT:
                raise UnsupportedArchive("unsupported derivative")
            keys(manifest,{"format","application","exporters","complete","summary","files"})
            if manifest["application"] != APP_VERSION:
                raise UnsupportedArchive("unsupported application version")
            formats=manifest["exporters"]
            require(isinstance(formats,list) and formats and formats==sorted(set(formats)) and
                    set(formats)<=set(EXPORTERS.values()),"invalid exporter versions")
            html="html-v1" in formats; jsonl="jsonl-v1" in formats
            require(isinstance(manifest["files"],list),"invalid derivative inventory")
            inventory={}
            for entry in manifest["files"]:
                keys(entry,{"path","length","sha256"})
                name=entry["path"]
                require(_string(name) and name not in inventory and nonnegative(entry["length"])
                        and digest_string(entry["sha256"]),"invalid derivative file entry")
                require(name in {"view.json","messages.jsonl","data.js","search.js",*ASSETS}
                        or re.fullmatch(r"chunk-(0|[1-9][0-9]*)\.js",name)
                        or re.fullmatch(r"media/[0-9a-f]{64}\.bin",name),"unexpected derivative path")
                inventory[name]=entry
            require(list(inventory)==sorted(inventory),"unsorted derivative inventory")
            with ExitStack() as stack:
                has_media=any(n.startswith("media/") for n in inventory)
                expected_root={n for n in inventory if "/" not in n}|{"manifest.json"}
                if has_media:expected_root.add("media")
                require(set(root.root.listdir())==expected_root,"unexpected derivative directory entry")
                media=stack.enter_context(root.subdirectory("media")) if has_media else None
                if media:
                    require(set(media.root.listdir())=={n.split("/")[1] for n in inventory if n.startswith("media/")},
                            "unexpected derivative media")
                counter=FileActivity(activity,"verify-derivative-files",sum(entry["length"] for entry in inventory.values()),len(inventory))
                def verify_file(item):
                    name,entry=item
                    directory,leaf=(media,name.split("/")[1]) if name.startswith("media/") else (root,name)
                    signature=None
                    with directory.read_file(leaf) as stream:
                        if name.startswith("media/"):
                            signature=identify_signature(stream.read(512))
                            stream.seek(0)
                        require(stream_digest(stream,advance=counter.callback)==(entry["length"],entry["sha256"]),"derivative payload hash mismatch")
                    counter.finished()
                    return name,signature
                signatures={name:signature for name,signature in map_files(verify_file,inventory.items(),multithreading=multithreading)
                            if signature is not None}
                counter.report(force=True)
                expected=set()
                meta=parse_wire(_read(root,"view.json")) if jsonl else None
                if jsonl:expected.update(("view.json","messages.jsonl"))
                chunks=0
                if html:
                    data=_assignment(root,"data.js","SEB_VIEW")
                    keys(data,{"header","conversations","recipients","chunk_count"})
                    chunks=data.pop("chunk_count")
                    require(nonnegative(chunks),"invalid chunk count")
                    if meta is not None:require(meta==data,"cross-format metadata mismatch")
                    meta=data
                    expected.update(("data.js","search.js",*ASSETS))
                    for name in ASSETS:require(_read(root,name)==asset_bytes(name),"viewer asset mismatch")
                chats,recipients=_meta(meta,manifest["summary"])
                header=meta["header"]
                require(type(manifest["complete"]) is bool and manifest["complete"]==header["complete"],"completeness mismatch")
                ids,refs,blobs=set(),set(),{}
                totals=Counter()
                json_rows=iter(read_rows(stack.enter_context(root.read_file("messages.jsonl")))) if jsonl else None
                def validate(row):
                    require(isinstance(row,dict) and row.get("conversation_id") in chats,"message outside scope")
                    chat=row["conversation_id"]
                    _message(row,chat,recipients,ids,refs,blobs,header)
                    totals[chat]+=1
                if html:
                    require(chunks==(header["message_count"]+CHUNK_SIZE-1)//CHUNK_SIZE,"chunk count mismatch")
                    search=iter(_search_rows(stack.enter_context(root.read_file("search.js"))))
                    for number in range(chunks):
                        name=f"chunk-{number}.js";expected.add(name)
                        block=_assignment(root,name,"SEB_CHUNK");keys(block,{"number","messages"})
                        require(block["number"]==number and isinstance(block["messages"],list)
                                and len(block["messages"])==min(CHUNK_SIZE,header["message_count"]-number*CHUNK_SIZE),
                                "invalid message chunk")
                        for slot,row in enumerate(block["messages"]):
                            validate(row)
                            require(next(search,None)==search_entry(row,number,slot,recipients),"search index mismatch")
                            if json_rows is not None:require(next(json_rows,None)==row,"cross-format message mismatch")
                    require(next(search,None) is None,"extra search rows")
                elif json_rows is not None:
                    for row in json_rows:validate(row)
                if json_rows is not None:require(next(json_rows,None) is None,"extra JSONL records")
                require(all(totals[chat]==count for chat,count in chats.items()) and refs<=ids,"scope totals or quote closure mismatch")
                for blob,(size,signature) in blobs.items():
                    name=f"media/{blob}.bin";expected.add(name)
                    require(name in inventory and inventory[name]["sha256"]==blob and inventory[name]["length"]==size,
                            "missing referenced media")
                    require(signatures[name]==signature,"referenced media signature mismatch")
                require(expected==set(inventory),"derivative inventory closure mismatch")
            require(_read(root,"manifest.json")==raw,"manifest changed")
            return Verification("valid-complete" if header["complete"] else "valid-incomplete","verified-scoped-derivative",digest,manifest)
    except UnsupportedArchive:
        return Verification("unsupported","unsupported-derivative")
    except InvalidArchive as exc:
        return Verification("invalid", "derivative-integrity-or-scope-check-failed: "+str(exc))
    except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
        return Verification("invalid","derivative-integrity-or-scope-check-failed")
