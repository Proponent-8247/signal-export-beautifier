"""Portable scoped exporter, with staged publication and exact file inventory."""
from __future__ import annotations

from contextlib import ExitStack
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

from .acquisition import stream_digest
from .generation import open_archive, _pointer
from .manifest import (InvalidArchive, read_canonical, read_rows, require, wire)
from .private_workspace import PrivateDirectory, publish_directory
from .projection import Projection, ProjectionPolicy
from .securefs import SecureRoot, preflight_destination
from .verify_archive import verify_generation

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
    pending = [message]
    while pending:
        item = pending.pop()
        for v in (item.get("body"), labels.get(item.get("author_id")), item.get("variant")):
            if isinstance(v, str):
                values.append(v)
        quote = item.get("quote")
        if quote and isinstance(quote.get("body"), str):
            values.append(quote["body"])
        for reaction in item["reactions"]:
            values.append(reaction["emoji"])
            values.append(labels.get(reaction.get("author_id"), ""))
        if "poll" in item:
            values.append(item["poll"]["question"] or "")
            values.extend(v or "" for v in item["poll"]["options"])
        if "event" in item:
            values.extend(v for v in item["event"].values() if isinstance(v, str))
        for attachment in item["attachments"]:
            values.append(attachment["label"])
        pending.extend(reversed(item["revisions"]))
    return {"id": message["id"], "conversation_id": message["conversation_id"],
            "author_id": message["author_id"], "sent": message["sent"]["utc_ms"],
            "chunk": chunk, "slot": slot, "text": "\n".join(values)}


def _write(stream, data):
    if stream.write(data) != len(data):
        raise OSError("short derivative write")


def _entry(directory, name, prefix=""):
    with directory.read_file(name) as stream:
        size, digest = stream_digest(stream)
    return {"path": prefix + name, "length": size, "sha256": digest}


def _copy_media(objects, stage, blobs):
    result = []
    if not blobs:
        return result
    with stage.subdirectory("media", create=True) as media:
        for digest, (size, signature) in sorted(blobs.items()):
            name = digest + ".bin"
            with objects.read_file(digest) as source, media.create_file(name) as sink:
                require(stream_digest(source, sink=sink) == (size, digest), "verified blob changed")
            entry = _entry(media, name, "media/")
            require((entry["length"], entry["sha256"]) == (size, digest), "copied blob changed")
            result.append(entry)
    return result


def _emit(stage, objects, projection, formats):
    meta = {"header": projection.header, "conversations": projection.conversations,
            "recipients": projection.recipients}
    labels = {r["id"]: r["label"] for r in meta["recipients"]}
    output = []
    chunk_number = 0
    chunk = []
    count = 0
    with ExitStack() as stack:
        jsonl = stack.enter_context(stage.create_file("messages.jsonl")) if "jsonl" in formats else None
        search = stack.enter_context(stage.create_file("search.js")) if "html" in formats else None
        if search is not None:
            _write(search, b"window.SEB_SEARCH = [\n")
        for message in projection.messages():
            if jsonl is not None:
                _write(jsonl, wire(message))
            if search is not None:
                _write(search, js_value(search_entry(message, chunk_number, len(chunk), labels)) + b",\n")
                chunk.append(message)
                if len(chunk) == CHUNK_SIZE:
                    name = f"chunk-{chunk_number}.js"
                    stage.write_bytes(name, assignment("SEB_CHUNK", {"number": chunk_number, "messages": chunk}))
                    output.append(name)
                    chunk = []
                    chunk_number += 1
            count += 1
        if search is not None:
            if chunk:
                name = f"chunk-{chunk_number}.js"
                stage.write_bytes(name, assignment("SEB_CHUNK", {"number": chunk_number, "messages": chunk}))
                output.append(name)
                chunk_number += 1
            _write(search, b"];\n")
    require(count == meta["header"]["message_count"], "projection count changed")
    if "jsonl" in formats:
        stage.write_bytes("view.json", wire(meta))
        output.extend(("view.json", "messages.jsonl"))
    if "html" in formats:
        stage.write_bytes("data.js", assignment("SEB_VIEW", {**meta, "chunk_count": chunk_number}))
        output.extend(("data.js", "search.js"))
        for name in ASSETS:
            stage.write_bytes(name, asset_bytes(name))
            output.append(name)
    entries = [_entry(stage, name) for name in output]
    entries.extend(_copy_media(objects, stage, projection.blobs))
    manifest = {"format": DERIVATIVE_FORMAT, "exporters": [EXPORTERS[f] for f in formats],
                "complete": projection.complete, "summary": projection.header,
                "files": sorted(entries, key=lambda e: e["path"])}
    raw = wire(manifest)
    stage.write_bytes("manifest.json", raw)
    return sha256(raw).hexdigest()


def export_bundle(archive: Path, destination: Path, policy: ProjectionPolicy, *,
                  formats=("html", "jsonl"), fault=None):
    """Stage and verify a new scoped directory. Existing targets are refused."""
    from .verify_derivative import verify_derivative
    archive, destination = Path(archive), Path(destination)
    if not formats or any(f not in EXPORTERS for f in formats) or len(set(formats)) != len(formats):
        raise ValueError("choose supported unique exporter formats")
    formats = tuple(sorted(formats))
    fault = fault or (lambda _: None)
    with open_archive(archive) as root, root.lock_file("LOCK"):
        preflight_destination(root.root, destination)
        pointer = _pointer(root)
        require(pointer is not None, "archive has no published generation")
        generation_path = root.path / "generations" / pointer["generation"]
        result = verify_generation(generation_path, expected_sha256=pointer["manifest_sha256"])
        require(result.valid, "source archive failed verification")
        with PrivateDirectory.open(generation_path) as generation, generation.subdirectory("objects") as objects:
            def records():
                with generation.read_file("canonical.jsonl") as stream:
                    yield from read_canonical(stream)
            media = {}
            if policy.include_media:
                with generation.read_file("media.jsonl") as stream:
                    for row in read_rows(stream):
                        require(row["attachment_id"] not in media, "duplicate media reference")
                        media[row["attachment_id"]] = row
            projection = Projection(records, policy, source_complete=result.status == "valid-complete",
                                    media=media)
            with SecureRoot(destination.parent) as parent:
                require(root.root.identity not in parent.ancestors, "derivative overlaps source archive")
                if destination.name.casefold() in {name.casefold() for name in parent.listdir()}:
                    raise FileExistsError("derivative destination exists")
                name = "pending-export-" + uuid4().hex
                with PrivateDirectory.create(parent, name) as stage:
                    digest = _emit(stage, objects, projection, formats)
                    identity = stage.root.identity
                    stage_path = stage.path
                fault("derivative-staged")
                checked = verify_derivative(stage_path, expected_sha256=digest)
                require(checked.valid, "derivative failed verification")
                require(_pointer(root) == pointer, "source generation changed")
                # Reverify the pinned private artifact after projection and copies.
                require(verify_generation(generation_path,
                                          expected_sha256=pointer["manifest_sha256"]).valid,
                        "source generation changed during export")
                preflight_destination(root.root, destination)
                fault("derivative-verified")
                publish_directory(parent, name, destination.name, identity)
                return checked
