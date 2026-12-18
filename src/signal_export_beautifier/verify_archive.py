"""Reopen and verify a private generation without trusting its producer."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from itertools import chain, zip_longest
from pathlib import Path
from typing import Any

from .acquisition import stream_digest
from .canonical import CanonicalReader, InventoryEntry, InvalidRecord, RawRecordRef
from .inventory_media import InventoryMedia, attachments
from .manifest import (InvalidArchive, UnsupportedArchive, parse_manifest,
                       read_canonical, read_rows, require, wire)
from .private_workspace import PrivateDirectory
from .relationships import RelationshipIndex
from .verified_media import identify_signature


@dataclass(frozen=True)
class Verification:
    status: str
    reason: str
    manifest_sha256: str | None = None
    manifest: dict[str, Any] | None = None

    @property
    def valid(self) -> bool:
        return self.status in {"valid-complete", "valid-incomplete"}


def _verify_files(generation, manifest, objects):
    require(set(generation.root.listdir()) == {"manifest.json", "canonical.jsonl",
                                                "media.jsonl", "objects"}, "unexpected generation files")
    expected = {e["path"]: e for e in manifest["files"]}
    require(set(objects.root.listdir()) ==
            {name.removeprefix("objects/") for name in expected if name.startswith("objects/")},
            "unexpected object files")
    signatures = {}
    for path, entry in expected.items():
        directory, name = (objects, path.split("/")[1]) if path.startswith("objects/") else (generation, path)
        with directory.read_file(name) as stream:
            if directory is objects:
                signatures[name] = identify_signature(stream.read(512))
                stream.seek(0)
            require(stream_digest(stream) == (entry["length"], entry["sha256"]), "payload digest mismatch")
    return signatures


def _verify_spans(objects, streams, records):
    """Independently consume raw bytes in physical record order."""
    for entry in streams:
        with objects.read_file(entry.sha256) as stream:
            raw_rows = (stream.read(),) if entry.name == "metadata.json" else stream
            offset = 0
            for ordinal, raw in enumerate(raw_rows, start=1):
                record = next(records, None)
                require(record is not None, "missing canonical record")
                ref = RawRecordRef(entry.name, entry.sha256, offset, len(raw), ordinal,
                                   sha256(raw).hexdigest())
                require(record.raw == ref, "raw record span mismatch")
                offset += len(raw)
            require(offset == entry.length, "incomplete raw record coverage")
    require(next(records, None) is None, "unexpected canonical record")


def _verify_records(generation, objects, manifest, streams, source, signatures):
    with generation.read_file("canonical.jsonl") as stream:
        _verify_spans(objects, streams, iter(read_canonical(stream)))
    with objects.read_file(streams[0].sha256) as metadata, objects.read_file(streams[1].sha256) as main:
        reader = CanonicalReader(metadata, main)
        require(reader.namespace == manifest["namespace"], "canonical namespace mismatch")
        index = RelationshipIndex.build(reader.namespace, reader.records())
    media_index = InventoryMedia(source, signatures)
    record_counts, media_counts = Counter(), Counter()
    with objects.read_file(streams[0].sha256) as metadata, objects.read_file(streams[1].sha256) as main, \
            generation.read_file("canonical.jsonl") as actual, generation.read_file("media.jsonl") as media:
        reader = CanonicalReader(metadata, main)
        media_rows = iter(read_rows(media))
        sentinel = object()
        for original, stored in zip_longest(reader.records(), read_canonical(actual), fillvalue=sentinel):
            require(original is not sentinel and stored is not sentinel, "canonical record count mismatch")
            expected = index.resolve(original)
            require(wire(expected) == wire(stored), "canonical semantic mismatch")
            record_counts[stored.disposition] += 1
            for attachment in attachments(expected):
                outcome = media_index.resolve(attachment)
                require(next(media_rows, None) == outcome, "media resolution mismatch")
                media_counts[outcome["status"]] += 1
        require(next(media_rows, None) is None, "unexpected media resolution")
    require(dict(record_counts) == manifest["dispositions"] and
            dict(media_counts) == manifest["media_statuses"], "manifest totals mismatch")


def verify_generation(directory: Path, *, expected_sha256: str | None = None) -> Verification:
    """Full raw/object/semantic verification. Does not establish authorship."""
    try:
        with PrivateDirectory.open(directory) as generation:
            with generation.read_file("manifest.json") as stream:
                raw = stream.read()
            digest = sha256(raw).hexdigest()
            require(expected_sha256 is None or expected_sha256 == digest, "trusted manifest digest mismatch")
            manifest = parse_manifest(raw)
            source = [InventoryEntry(**entry) for entry in manifest["source"]]
            by_name = {e.name: e for e in source}
            streams = [by_name[name] for name in ("metadata.json", "main.jsonl")]
            with generation.subdirectory("objects") as objects:
                signatures = _verify_files(generation, manifest, objects)
                _verify_records(generation, objects, manifest, streams, source, signatures)
            with generation.read_file("manifest.json") as stream:
                require(stream.read() == raw, "manifest changed during verification")
            return Verification("valid-complete" if manifest["complete"] else "valid-incomplete",
                                "verified-private-generation", digest, manifest)
    except UnsupportedArchive:
        return Verification("unsupported", "unsupported-archive-contract")
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return Verification("invalid", "integrity-or-access-check-failed")
