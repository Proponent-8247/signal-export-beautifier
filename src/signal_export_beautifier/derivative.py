"""Portable scoped exporter, with staged publication and exact file inventory."""
from __future__ import annotations

from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .acquisition import stream_digest, map_files, FileActivity
from .canonical import ADAPTER_ID, SCHEMA_VERSION
from .generation import open_archive, _pointer
from .manifest import (InvalidArchive, digest_string, read_canonical, read_rows, require, wire)
from .version import APP_VERSION
from .private_workspace import PrivateDirectory, publish_directory, _check_destination_parent
from .projection import POLICY_VERSION, VIEW_SCHEMA, Projection, ProjectionPolicy
from .securefs import SecureRoot, preflight_destination
from .verify_archive import verify_projection_input
from .verified_media import identify_signature

from .derivative_format import (ASSETS, CHUNK_SIZE, DERIVATIVE_FORMAT, EXPORTERS,
                                asset_bytes, assignment, js_value, search_entry)
from .verify_derivative import verify_derivative


def projection_cache_key(manifest_sha256: str, source_sha256: str,
                         policy: ProjectionPolicy, formats) -> str:
    """Private-only identity for an exact projection; never publish or log.

    A matching key alone cannot authorize reuse: reverify input and output
    bytes and the selected policy. No persisted derivative cache is enabled.
    """
    require(digest_string(manifest_sha256) and digest_string(source_sha256),
            "verified archive digests required")
    formats = tuple(formats)
    require(formats and len(set(formats)) == len(formats)
            and all(f in EXPORTERS for f in formats), "invalid export formats")
    return sha256(wire({
        "application": APP_VERSION, "adapter": ADAPTER_ID, "schema": SCHEMA_VERSION,
        "view_schema": VIEW_SCHEMA, "policy_version": POLICY_VERSION,
        "format": DERIVATIVE_FORMAT, "manifest_sha256": manifest_sha256,
        "source_sha256": source_sha256, "conversations": sorted(policy.conversation_ids),
        "mode": policy.mode, "include_media": policy.include_media,
        "hide_owner": policy.hide_owner, "best_effort": policy.best_effort,
        "redact_literals": sorted(set(policy.redact_literals)),
        "exporters": sorted(EXPORTERS[f] for f in formats),
        "assets": {n: sha256(asset_bytes(n)).hexdigest() for n in ASSETS} if "html" in formats else {},
        "chunk_size": CHUNK_SIZE if "html" in formats else None,
    })).hexdigest()


def _write(stream, data):
    if stream.write(data) != len(data):
        raise OSError("short derivative write")


def _entry(directory, name, prefix=""):
    with directory.read_file(name) as stream:
        size, digest = stream_digest(stream)
    return {"path": prefix + name, "length": size, "sha256": digest}


def _copy_media(objects,stage,blobs,*,multithreading=True,activity=None):
    if not blobs:
        return []
    counter=FileActivity(activity,"copy-media",sum(size for size,_ in blobs.values()),len(blobs))
    with stage.subdirectory("media",create=True) as media:
        def copy(item):
            digest,(size,signature)=item
            name=digest+".bin"
            with objects.read_file(digest) as source, media.create_file(name) as sink:
                require(identify_signature(source.read(512))==signature,"verified blob signature changed")
                source.seek(0)
                require(stream_digest(source,sink=sink,advance=counter.callback)==(size,digest),"verified blob changed")
            entry=_entry(media,name,"media/")
            require((entry["length"],entry["sha256"])==(size,digest),"copied blob changed")
            counter.finished()
            return entry
        result=map_files(copy,sorted(blobs.items()),multithreading=multithreading)
    counter.report(force=True)
    return result


def _emit(stage, objects, projection, formats,*,multithreading=True,activity=None):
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
    entries=map_files(lambda name:_entry(stage,name),output,multithreading=multithreading)
    entries.extend(_copy_media(objects,stage,projection.blobs,multithreading=multithreading,activity=activity))
    manifest = {"format": DERIVATIVE_FORMAT, "application": APP_VERSION, "exporters": [EXPORTERS[f] for f in formats],
                "complete": projection.complete, "summary": projection.header,
                "files": sorted(entries, key=lambda e: e["path"])}
    raw = wire(manifest)
    stage.write_bytes("manifest.json", raw)
    return sha256(raw).hexdigest()


def _reject_source_ancestors(parent):
    """Conservatively refuse destinations beneath recognizable export roots."""
    parent.verify_root()
    for path in (parent.path, *parent.path.parents):
        with SecureRoot(path) as ancestor:
            try:
                metadata = ancestor.entry_type("metadata.json")
                main = ancestor.entry_type("main.jsonl")
            except FileNotFoundError:
                continue
            require(metadata!="file" or main!="file", "destination is inside a recognizable Signal export")
    parent.verify_root()


def output_folder_role(root):
    # Markers classify a location conservatively; they do not establish integrity.
    # Do not discard ambiguous or unsafe marker names as the presentation picker does.
    names={name.casefold() for name in root._verified_names(())}
    if {"metadata.json","main.jsonl"}<=names:
        return "source"
    if {"format","lock","generations"}<=names:
        return "archive"
    if "manifest.json" in names and ("export.html" in names or {"view.json","messages.jsonl"}<=names):
        return "derivative"
    return "ordinary"


def _reject_output_ancestors(parent):
    _reject_source_ancestors(parent)
    for path in (parent.path,*parent.path.parents):
        with SecureRoot(path) as root:
            if output_folder_role(root) in {"archive","derivative"}:
                raise ValueError("destination is inside a recognizable archive or derivative")
    parent.verify_root()


def resolve_output_destination(source,destination):
    """Existing folders are parents; existing viewers receive a new sibling."""
    destination=Path(destination)
    try:
        existing=SecureRoot(destination)
    except FileNotFoundError:
        preflight_new_destination(source,destination)
        return destination
    with existing:
        role=output_folder_role(existing)
        if role in {"source","archive"}:
            raise ValueError("source and destination overlap")
        parent=destination.parent if role=="derivative" else destination
        # An existing viewer must never gain extra unmanifested files.
        candidate=parent/("signal-view-"+uuid4().hex)
        preflight_new_destination(source,candidate)
        existing.verify_root()
        return candidate


def preflight_new_destination(source, destination):
    preflight_destination(source,destination)
    with SecureRoot(destination.parent) as parent:
        _reject_output_ancestors(parent)
        _check_destination_parent(parent)
        if destination.name.casefold() in {name.casefold() for name in parent.listdir()}:
            raise FileExistsError("derivative destination exists")


def export_bundle(archive: Path, destination: Path, policy: ProjectionPolicy, *,
                  formats=("html", "jsonl"), fault=None, expected_manifest_sha256=None,
                  original_source=None, detached_source=False,multithreading=True,activity=None):
    """Stage and verify a new scoped directory. Existing targets are refused."""
    require(type(detached_source) is bool and (original_source is not None) != detached_source,
            "supply original source or explicitly acknowledge detached source")
    archive, destination = Path(archive), Path(destination)
    if not formats or any(f not in EXPORTERS for f in formats) or len(set(formats)) != len(formats):
        raise ValueError("choose supported unique exporter formats")
    formats = tuple(sorted(formats))
    fault = fault or (lambda _: None)
    with ExitStack() as guards, open_archive(archive) as root, root.lock_file("LOCK"):
        original=guards.enter_context(SecureRoot(Path(original_source))) if original_source is not None else None
        fault("preflight-destination")
        preflight_new_destination(root.root, destination)
        if original is not None:
            require(original.entry_type("metadata.json")=="file" and original.entry_type("main.jsonl")=="file",
                    "original source streams required")
            preflight_destination(original, destination)
        pointer = _pointer(root)
        require(pointer is not None, "archive has no published generation")
        require(expected_manifest_sha256 is None or pointer["manifest_sha256"] == expected_manifest_sha256,
                "selected archive generation changed")
        generation_path = root.path / "generations" / pointer["generation"]
        result = verify_projection_input(generation_path, expected_sha256=pointer["manifest_sha256"],multithreading=multithreading,activity=activity)
        require(result.valid, "source archive failed verification")
        private_key = projection_cache_key(pointer["manifest_sha256"], result.manifest["source_sha256"], policy, formats)
        fault("source-verified")
        with PrivateDirectory.open(generation_path) as generation, generation.subdirectory("objects") as objects:
            def records():
                with generation.read_file("canonical.jsonl") as stream:
                    yield from read_canonical(stream)
            media = {}
            # Long text is message content, not an optional binary-media disclosure.
            with generation.read_file("media.jsonl") as stream:
                for row in read_rows(stream):
                    if policy.include_media or row["attachment_id"].endswith(":long-text:0"):
                        require(row["attachment_id"] not in media, "duplicate media reference")
                        media[row["attachment_id"]] = row
            def load_long_text(value):
                # Do not silently truncate huge untrusted text objects. Signal's
                # pinned Desktop adapter uses a 128 KiB inline body limit.
                if value["size"] > 16 * 1024 * 1024:
                    return None
                with objects.read_file(value["sha256"]) as stream:
                    raw=stream.read(value["size"]+1)
                    require(len(raw)==value["size"] and sha256(raw).hexdigest()==value["sha256"],
                            "verified long-text object changed")
                    require(not stream.read(1),"long-text object grew")
                try:
                    return raw.decode("utf-8")
                except UnicodeDecodeError:
                    return None
            projection = Projection(records, policy, source_complete=result.status == "valid-complete",
                                    media=media, source_verification="records-and-selected-media",
                                    long_text_loader=load_long_text)
            fault("projection-planned")
            with SecureRoot(destination.parent) as parent:
                _reject_output_ancestors(parent)
                require(root.root.identity not in parent.ancestors, "derivative overlaps source archive")
                if original is not None:
                    original.verify_root()
                    require(original.identity not in parent.ancestors,"derivative overlaps original source")
                if destination.name.casefold() in {name.casefold() for name in parent.listdir()}:
                    raise FileExistsError("derivative destination exists")
                name = "pending-export-" + uuid4().hex
                with PrivateDirectory.create(parent, name) as stage:
                    digest = _emit(stage, objects, projection, formats,multithreading=multithreading,activity=activity)
                    identity = stage.root.identity
                    stage_path = stage.path
                fault("derivative-staged")
                checked = verify_derivative(stage_path, expected_sha256=digest,multithreading=multithreading,activity=activity)
                require(checked.valid, "derivative failed verification: "+checked.reason)
                require(_pointer(root) == pointer, "source generation changed")
                # Reverify the pinned private artifact after projection and copies.
                rechecked = verify_projection_input(generation_path, expected_sha256=pointer["manifest_sha256"],multithreading=multithreading,activity=activity)
                require(rechecked.valid, "source generation changed during export")
                require(projection_cache_key(pointer["manifest_sha256"], rechecked.manifest["source_sha256"], policy, formats)
                        == private_key, "projection identity changed during export")
                preflight_destination(root.root, destination)
                fault("derivative-verified")
                if original is not None:
                    preflight_destination(original,destination)
                _reject_output_ancestors(parent)
                publish_directory(parent, name, destination.name, identity)
                return checked
