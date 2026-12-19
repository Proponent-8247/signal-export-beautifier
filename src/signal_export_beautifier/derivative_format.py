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


def search_entry(message, chunk, slot, labels):
    values = []
    revision_ids = []
    kinds = set()
    pending = [message]
    while pending:
        item = pending.pop()
        if item is not message:
            revision_ids.append(item["id"])
            kinds.add("revisions")
        if item["attachments"]:
            kinds.add("media")
        if item["reactions"]:
            kinds.add("reactions")
        if "poll" in item:
            kinds.add("polls")
        if "event" in item:
            kinds.add("events")
            if item["event"]["type"] in {"individualCall", "groupCall", "adHocCall"}:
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
            # Canonical JSON sorts mapping keys; producer and replay must index identically.
            values.extend(item["event"][key] for key in sorted(item["event"])
                          if isinstance(item["event"][key], str))
            values.extend(str(v) for _,v in sorted(item["event"].get("details",{}).items()))
            values.extend(labels.get(a["recipient_id"],"") for a in item["event"].get("participants",[]))
            for update in item["event"].get("updates", []):
                values.append(update["type"])
                values.extend(str(v) for _,v in sorted(update.get("details",{}).items()))
                values.extend(labels.get(a["recipient_id"], "") for a in update["actors"])
        for attachment in item["attachments"]:
            values.append(attachment["label"])
        pending.extend(reversed(item["revisions"]))
    return {"id": message["id"], "conversation_id": message["conversation_id"],
            "author_id": message["author_id"], "sent": message["sent"]["utc_ms"],
            "chunk": chunk, "slot": slot, "revision_ids": revision_ids, "kinds": sorted(kinds),
            "text": "\n".join(values)}


