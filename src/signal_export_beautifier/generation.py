"""Non-destructive private archive publication and explicit recovery."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .acquisition import copy_inventory_file, snapshot, stream_digest, verify_snapshot, map_files, FileActivity
from .canonical import CanonicalReader, InventoryEntry
from .inventory_media import InventoryMedia, attachments, object_signatures
from .manifest import (FORMAT_BYTES, HEX32, InvalidArchive, UnsupportedArchive, digest_string, make_manifest,
                       parse_manifest, parse_pointer, preservation_cache_key, require, wire)
from .private_workspace import PrivateDirectory, publish_directory, _check_destination_parent
from .relationships import RelationshipIndex
from .securefs import SecureRoot, preflight_destination
from .verify_archive import Verification, verify_generation


class IncompleteArchive(InvalidArchive):
    """Strict publication refused a raw-preserved but incomplete candidate."""


def _nothing(stage):
    pass


def _write(stream, data):
    if stream.write(data) != len(data):
        raise OSError("short archive write")


def _read(directory, name):
    with directory.read_file(name) as stream:
        return stream.read()


def _pointer(root):
    try:
        return parse_pointer(_read(root, "CURRENT"))
    except FileNotFoundError:
        return None


def _check_layout(root):
    names = set(root.root.listdir())
    require({"FORMAT", "LOCK", "generations"} <= names, "invalid archive directory layout")
    with root.read_file("FORMAT") as stream:
        require(stream.read(len(FORMAT_BYTES)+1) == FORMAT_BYTES, "not a private v1 archive root")
    for name in names - {"FORMAT", "LOCK", "generations", "CURRENT"}:
        require(name.startswith("pending-") and HEX32.fullmatch(name[8:]), "unexpected archive-root entry")
    with root.subdirectory("generations"):
        pass


def preflight_archive_destination(source, destination):
    """Read-only preflight; actual creation and publication repeat checks."""
    require(source.entry_type("metadata.json")=="file" and source.entry_type("main.jsonl")=="file",
            "required source streams missing")
    preflight_destination(source,destination)
    with SecureRoot(destination.parent) as parent:
        _check_destination_parent(parent)
        try:
            with PrivateDirectory.open(destination) as root:
                _check_destination_parent(root.root)
                if root.root.listdir():
                    _check_layout(root)
                    # Only mutation preflight needs an unlocked one-byte LOCK.
                    with root.read_file("LOCK") as stream:
                        require(len(stream.read(2)) == 1, "invalid archive directory layout")
                    pointer=_pointer(root)
                    if pointer is not None:
                        with root.subdirectory("generations") as generations, generations.subdirectory(pointer["generation"]) as current:
                            require(set(current.root.listdir())=={"manifest.json","canonical.jsonl","media.jsonl","objects"},
                                    "invalid archive directory layout")
                            raw = _read(current, "manifest.json")
                            require(sha256(raw).hexdigest() == pointer["manifest_sha256"],
                                    "trusted manifest digest mismatch")
                            parse_manifest(raw)
        except FileNotFoundError:
            # Missing leaf is permitted, but not a missing entry in an existing archive.
            if destination.name.casefold() in {name.casefold() for name in parent.listdir()}:
                raise InvalidArchive("invalid archive directory layout") from None


def resolve_archive_destination(source, destination):
    """Plan a fresh sibling only for a recognized incompatible archive."""
    destination = Path(destination)
    try:
        preflight_archive_destination(source, destination)
    except UnsupportedArchive:
        destination = destination.parent / ("signal-archive-" + uuid4().hex)
        preflight_archive_destination(source, destination)
    return destination


@contextmanager
def open_archive(destination: Path, *, create=False, parent: SecureRoot | None = None):
    destination = Path(destination)
    if create:
        require(parent is not None and destination.parent == parent.path, "verified parent required")
    try:
        root = PrivateDirectory.open(destination)
    except FileNotFoundError:
        if not create:
            raise
        root = PrivateDirectory.create(parent, destination.name)
    with root:
        if create:
            _check_destination_parent(parent)
            _check_destination_parent(root.root)
            if not root.root.listdir():
                # Explicitly selected empty folder; exclusive entries, no ACL changes.
                root.write_bytes("LOCK", b"0")
                with root.subdirectory("generations", create=True):
                    pass
                root.write_bytes("FORMAT", FORMAT_BYTES)
        _check_layout(root)
        yield root


def _verified_pointer(root, *, multithreading=True, activity=None):
    pointer = _pointer(root)
    if pointer is None:
        return None
    result = verify_generation(root.path / "generations" / pointer["generation"],
                               expected_sha256=pointer["manifest_sha256"],multithreading=multithreading,activity=activity)
    if result.status == "unsupported":
        raise UnsupportedArchive("unsupported archive contract")
    require(result.valid, "current generation is invalid")
    return pointer


def _publish(root, generation, digest, fault):
    pointer = {"generation": generation, "manifest_sha256": digest}
    pending = "pending-" + uuid4().hex
    root.write_bytes(pending, wire(pointer))
    fault("pointer-staged")
    root.rename_file(pending, "CURRENT", replace=True)
    # Only return after rereading the published pointer.
    require(_pointer(root) == pointer, "published pointer did not verify")
    return pointer


def _emit_generation(source, inventory, generation, fault, activity=None, summary=None, *, multithreading=True):
    by_name = {e.name: e for e in inventory.files}
    unique = {}
    for entry in inventory.files:
        require(unique.setdefault(entry.sha256, entry).length == entry.length,
                "conflicting raw object sizes")
    counter=FileActivity(activity,"copy-source",sum(entry.length for entry in unique.values()),len(unique))
    with generation.subdirectory("objects", create=True) as objects:
        def copy(item):
            digest,entry=item
            with objects.create_file(digest) as sink:
                copy_inventory_file(source,entry,sink,advance=counter.callback)
            counter.finished()
            return InventoryEntry("objects/"+digest,entry.length,digest)
        files=map_files(copy,sorted(unique.items()),multithreading=multithreading)
        counter.report(force=True)
        fault("objects-copied")
        signatures=object_signatures(objects,unique.values(),multithreading=multithreading,activity=activity)
        media_index = InventoryMedia(inventory.files, signatures)
        metadata = by_name["metadata.json"].sha256
        main = by_name["main.jsonl"].sha256
        with objects.read_file(metadata) as m, objects.read_file(main) as n:
            reader = CanonicalReader(m, n)
            index = RelationshipIndex.build(reader.namespace, reader.records())
            namespace = reader.namespace
        fault("records-indexed")
        record_counts, media_counts, reasons = Counter(), Counter(), Counter()
        with objects.read_file(metadata) as m, objects.read_file(main) as n, \
                generation.create_file("canonical.jsonl") as records, \
                generation.create_file("media.jsonl") as media:
            reader = CanonicalReader(m, n)
            for record in reader.records():
                resolved = index.resolve(record)
                _write(records, wire(resolved))
                record_counts[resolved.disposition] += 1
                if resolved.disposition not in {"interpreted","blank"}:
                    reasons.update(resolved.diagnostics or ("unclassified-incomplete",))
                for attachment in attachments(resolved):
                    result = media_index.resolve(attachment)
                    _write(media, wire(result))
                    media_counts[result["status"]] += 1
        for name in ("canonical.jsonl", "media.jsonl"):
            with generation.read_file(name) as stream:
                length, digest = stream_digest(stream)
            files.append(InventoryEntry(name, length, digest))
    fault("records-written")
    manifest = make_manifest(inventory, namespace, files, record_counts, media_counts)
    raw = wire(manifest)
    generation.write_bytes("manifest.json", raw)
    fault("manifest-written")
    if summary is not None:
        summary.update(dispositions=dict(record_counts), incomplete_reasons=dict(reasons), media_statuses=dict(media_counts),source_profile=reader.profile)
    return sha256(raw).hexdigest()


def build_archive(source_path: Path, destination: Path, *, best_effort=False, fault=None,
                  expected_source_sha256=None, reuse_verified=False, activity=None, summary=None, multithreading=True):
    """Build and verify a new generation; never modify previous generations.

    The fault hook is an internal test seam. Any prepublication exception
    leaves a previous CURRENT untouched; unreferenced candidates are retained.
    """
    fault = fault or _nothing
    source_path, destination = Path(source_path), Path(destination)
    with SecureRoot(source_path) as source:
        fault("preflight-destination")
        preflight_archive_destination(source, destination)
        inventory = snapshot(source, activity=activity,multithreading=multithreading)
        require(expected_source_sha256 is None or expected_source_sha256 == inventory.sha256,
                "planned source inventory changed")
        fault("inventory-frozen")
        with SecureRoot(destination.parent) as parent:
            require(source.identity not in parent.ancestors, "destination overlaps source")
            with open_archive(destination, create=True, parent=parent) as root:
                require(root.root.identity not in source.ancestors and
                        source.identity not in root.root.ancestors, "archive overlaps source")
                with root.lock_file("LOCK"):
                    previous = _pointer(root)
                    if previous is not None:
                        current = verify_generation(root.path / "generations" / previous["generation"],
                                                    expected_sha256=previous["manifest_sha256"],multithreading=multithreading,activity=activity)
                        if current.status == "unsupported":
                            raise UnsupportedArchive("unsupported archive contract")
                        require(current.valid, "current generation is invalid")
                    fault("previous-verified")
                    if reuse_verified and previous is not None and current.manifest["cache_key"] == preservation_cache_key(inventory.sha256):
                        if summary is not None:
                            summary.update(dispositions=current.manifest["dispositions"],media_statuses=current.manifest["media_statuses"])
                        if current.status != "valid-complete" and not best_effort:
                            raise IncompleteArchive("strict reuse refused incomplete interpretation")
                        verify_snapshot(source, inventory, activity=activity,multithreading=multithreading)
                        preflight_destination(source, destination)
                        root.verify()
                        require(_pointer(root) == previous, "current pointer changed during reuse")
                        return previous["generation"], current
                    generation_id = uuid4().hex
                    with root.subdirectory("generations") as generations, \
                            generations.subdirectory(generation_id, create=True) as generation:
                        fault("candidate-created")
                        digest = _emit_generation(source, inventory, generation, fault, activity, summary,multithreading=multithreading)
                        path = generation.path
                    result = verify_generation(path, expected_sha256=digest,multithreading=multithreading,activity=activity)
                    require(result.valid, "candidate failed integrity verification")
                    fault("candidate-verified")
                    # Keep the historical fault seam before the final source check.
                    fault("source-reconciled")
                    verify_snapshot(source, inventory, activity=activity,multithreading=multithreading)
                    if result.status != "valid-complete" and not best_effort:
                        raise IncompleteArchive("strict publication refused incomplete interpretation")
                    preflight_destination(source, destination)
                    root.verify()
                    _publish(root, generation_id, digest, fault)
                    return generation_id, result


def verify_current(destination: Path, *, expected_sha256=None,multithreading=True,activity=None) -> Verification:
    try:
        with open_archive(destination) as root:
            pointer = _pointer(root)
            require(pointer is not None, "no published generation")
            require(expected_sha256 is None or expected_sha256 == pointer["manifest_sha256"],
                    "trusted manifest digest mismatch")
            result = verify_generation(root.path / "generations" / pointer["generation"],
                                       expected_sha256=pointer["manifest_sha256"],multithreading=multithreading,activity=activity)
            require(_pointer(root) == pointer, "current pointer changed during verification")
            return result
    except (OSError, ValueError, RuntimeError):
        return Verification("invalid", "current-generation-check-failed")


def inspect_recovery(destination: Path, *, multithreading=True,activity=None):
    """Classify candidates; never auto-promote or remove them."""
    with open_archive(destination) as root, root.lock_file("LOCK"):
        try:
            current = _pointer(root)
        except (ValueError, OSError):
            current = None
        results = []
        with root.subdirectory("generations") as generations:
            for name in generations.root.listdir():
                if name.startswith("quarantine-") and HEX32.fullmatch(name[11:]):
                    with generations.subdirectory(name):
                        pass
                    results.append({"generation":name[11:],"status":"quarantined",
                                    "manifest_sha256":None,"current":False})
                    continue
                require(HEX32.fullmatch(name), "unexpected generation name")
                result = verify_generation(generations.path / name,multithreading=multithreading,activity=activity)
                results.append({"generation": name, "status": result.status,
                                "manifest_sha256": result.manifest_sha256,
                                "current": current is not None and current["generation"] == name and
                                           current["manifest_sha256"] == result.manifest_sha256})
        return results


def promote_generation(destination: Path, generation: str, expected_sha256: str, *,
                       best_effort=False,multithreading=True,activity=None):
    """Explicit recovery, with a caller-pinned candidate digest."""
    require(isinstance(generation, str) and HEX32.fullmatch(generation) and
            digest_string(expected_sha256), "valid generation and digest required")
    with open_archive(destination) as root, root.lock_file("LOCK"):
        result = verify_generation(root.path / "generations" / generation,
                                   expected_sha256=expected_sha256,multithreading=multithreading,activity=activity)
        require(result.valid, "recovery candidate is invalid")
        if result.status != "valid-complete" and not best_effort:
            raise IncompleteArchive("incomplete recovery candidate requires explicit best effort")
        _publish(root, generation, expected_sha256, _nothing)
        return result



def quarantine_generation(destination: Path, generation: str, expected_current_sha256: str, *, multithreading=True,activity=None):
    """Explicitly isolate an invalid, non-current staging generation.

    Does not recursively delete anything, reclaim space, or adopt unknown
    directories. Valid/incomplete/unsupported generations are retained in place.
    """
    require(isinstance(generation,str) and HEX32.fullmatch(generation)
            and digest_string(expected_current_sha256), "valid pinned recovery selection required")
    with open_archive(destination) as root, root.lock_file("LOCK"):
        pointer = _verified_pointer(root,multithreading=multithreading,activity=activity)
        require(pointer is not None and pointer["manifest_sha256"]==expected_current_sha256,
                "verified current generation changed")
        require(pointer["generation"]!=generation, "cannot quarantine current generation")
        with root.subdirectory("generations") as generations:
            with generations.subdirectory(generation) as candidate:
                identity = candidate.root.identity
                result = verify_generation(candidate.path,multithreading=multithreading,activity=activity)
                require(result.status=="invalid", "only invalid candidates may be quarantined")
            require(_pointer(root)==pointer, "current pointer changed")
            name = "quarantine-"+generation
            publish_directory(generations.root,generation,name,identity)
        require(_pointer(root)==pointer, "current pointer changed")
        return {"generation":generation,"status":"quarantined","removed_bytes":0}
