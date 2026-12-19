"""Versioned derivative format helpers shared by producer and verifier."""
from importlib.resources import files

from .manifest import wire

DERIVATIVE_FORMAT = "signal-export-derivative-v1"
EXPORTERS = {"html": "html-v1", "jsonl": "jsonl-v1"}
ASSETS = ("export.html", "viewer.css", "viewer.js")
CHUNK_SIZE = 256


def asset_bytes(name):
    if name not in ASSETS:
        raise ValueError("unknown viewer asset")
    return files("signal_export_beautifier").joinpath("resources", "scoped", name).read_bytes()


def js_value(value):
    # External JS data only, but avoid embedding markup delimiters as well.
    return wire(value).rstrip(b"\n").replace(b"<", b"\\u003c").replace(
        b">", b"\\u003e").replace(b"&", b"\\u0026")


def assignment(name, value):
    return b"window." + name.encode("ascii") + b" = " + js_value(value) + b";\n"


def _attachment_kind(attachment):
    blob = attachment.get("blob")
    if attachment.get("state") != "resolved" or not blob:
        return "unavailable"
    signature = blob["signature"]
    if signature in {"png","jpeg","gif","webp"}:
        return "img"
    if signature in {"mp3","ogg","wav"}:
        return "audio"
    if signature in {"iso-base-media","ebml"}:
        return "video"
    return "file"


def _record_search(item, labels, *, revision=False):
    values = []
    kinds = set()
    if revision or item["revisions"]:
        kinds.add("revisions")
    if item["attachments"]:
        kinds.add("media")
    if item["reactions"]:
        kinds.add("reactions")
    if "poll" in item:
        kinds.add("polls")
    if "event" in item:
        kinds.add("events")
        if item["event"]["type"] in {"individualCall","groupCall","adHocCall"}:
            kinds.add("calls")
    for v in (item.get("body"), labels.get(item.get("author_id")), item.get("variant")):
        if isinstance(v, str):
            values.append(v)
    quote = item.get("quote")
    if quote and isinstance(quote.get("body"), str):
        values.append(quote["body"])
    for reaction in item["reactions"]:
        if isinstance(reaction["emoji"], str):
            values.append(reaction["emoji"])
        values.append(labels.get(reaction.get("author_id"), ""))
    if "poll" in item:
        values.append(item["poll"]["question"] or "")
        values.extend(v or "" for v in item["poll"]["options"])
        for group in item["poll"]["votes"]:
            values.extend(labels.get(v["recipient_id"], "") for v in group)
    if "event" in item:
        event=item["event"]
        values.extend(event[key] for key in sorted(event) if isinstance(event[key],str))
        values.extend(str(v) for _,v in sorted(event.get("details",{}).items()))
        values.extend(labels.get(a["recipient_id"],"") for a in event.get("participants",[]))
        for update in event.get("updates", []):
            values.append(update["type"])
            values.extend(str(v) for _,v in sorted(update.get("details",{}).items()))
            values.extend(labels.get(a["recipient_id"], "") for a in update["actors"])
    for attachment in item["attachments"]:
        values.append(attachment["label"])
    return {"id":item["id"],"author_id":item["author_id"],"sent":item["sent"]["utc_ms"],
            "kinds":sorted(kinds),"text":"\n".join(values)}


def search_entry(message, chunk, slot, labels):
    # Each filter must match one specific record, never a mixture of parent
    # and revision values. Gallery counts are independently replay-verifiable.
    row = _record_search(message, labels)
    row.update(conversation_id=message["conversation_id"],chunk=chunk,slot=slot,revision_ids=[])
    revisions=[]
    counts={}
    pending=[message]
    while pending:
        item=pending.pop()
        if item is not message:
            row["revision_ids"].append(item["id"])
            revisions.append(_record_search(item,labels,revision=True))
        for attachment in item["attachments"]:
            kind=_attachment_kind(attachment)
            counts[kind]=counts.get(kind,0)+1
        pending.extend(reversed(item["revisions"]))
    if revisions:
        row["revision_search"]=revisions
    if counts:
        row["attachment_counts"]=counts
    return row
