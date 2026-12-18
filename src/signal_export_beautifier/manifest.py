"""Strict canonical manifest and JSONL wire grammar."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import re
from typing import Any, BinaryIO, Iterator

from .acquisition import inventory_digest
from .canonical import (ADAPTER_ID, SCHEMA_VERSION, CanonicalRecord, InventoryEntry,
                        RawRecordRef, canonical_json, decode_json)
from .pathrules import relative_parts
from .version import APP_VERSION

FORMAT = "signal-export-private-v1"
FORMAT_BYTES = (FORMAT + "\n").encode("ascii")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
HEX32 = re.compile(r"[0-9a-f]{32}\Z")
DISPOSITIONS = {"interpreted", "blank", "unsupported", "retained-unknown", "malformed", "duplicate"}
MEDIA_STATES = {"resolved", "unresolved", "absent", "ambiguous", "mismatch", "rejected-unsafe", "error"}


class InvalidArchive(ValueError):
    """Malformed or inconsistent private artifact."""


class UnsupportedArchive(InvalidArchive):
    """Unknown archive format or adapter/schema version."""


def require(value: Any, reason: str):
    if not value:
        raise InvalidArchive(reason)


def keys(value: Any, expected: set[str]):
    require(isinstance(value, dict) and value.keys() == expected, "unexpected object fields")


def digest_string(value: Any) -> bool:
    return isinstance(value, str) and HEX64.fullmatch(value) is not None


def nonnegative(value: Any) -> bool:
    return type(value) is int and value >= 0


def wire(value: Any) -> bytes:
    return canonical_json(value).encode("ascii") + b"\n"


def parse_wire(raw: bytes) -> Any:
    value = decode_json(raw)
    require(wire(value) == raw, "noncanonical JSON encoding")
    return value


def read_rows(stream: BinaryIO) -> Iterator[Any]:
    for raw in stream:
        yield parse_wire(raw)


def read_canonical(stream: BinaryIO) -> Iterator[CanonicalRecord]:
    for row in read_rows(stream):
        keys(row, {"schema", "namespace", "id", "kind", "raw", "disposition",
                   "diagnostics", "source", "payload"})
        keys(row["raw"], {"file", "file_sha256", "offset", "length", "ordinal", "sha256"})
        require(isinstance(row["diagnostics"], list) and all(
            isinstance(x, str) for x in row["diagnostics"]), "invalid diagnostics")
        yield CanonicalRecord(row["schema"], row["namespace"], row["id"], row["kind"],
                              RawRecordRef(**row["raw"]), row["disposition"],
                              tuple(row["diagnostics"]), row["source"], row["payload"])


def _inventory(rows: Any, *, field: str) -> tuple[InventoryEntry, ...]:
    require(isinstance(rows, list), "invalid inventory")
    entries = []
    prefixes: dict[tuple[str, ...], tuple[str, ...]] = {}
    files = set()
    for row in rows:
        keys(row, {field, "length", "sha256"})
        name = row[field]
        require(isinstance(name, str), "invalid inventory path")
        parts = relative_parts(name)
        for i in range(1, len(parts)+1):
            prefix = parts[:i]
            folded = tuple(p.casefold() for p in prefix)
            require(prefixes.setdefault(folded, prefix) == prefix, "case-colliding inventory")
        require(name not in files, "duplicate inventory path")
        files.add(name)
        require(nonnegative(row["length"]) and digest_string(row["sha256"]), "invalid inventory metadata")
        entries.append(InventoryEntry(name, row["length"], row["sha256"]))
    require([e.name for e in entries] == sorted(files), "unsorted inventory")
    for name in files:
        parts = name.split("/")
        require(not any("/".join(parts[:i]) in files for i in range(1,len(parts))),
                "file-directory inventory conflict")
    return tuple(entries)


def counts(value: Any, allowed: set[str], total: int):
    require(isinstance(value, dict) and value.keys() <= allowed and
            all(type(n) is int and n > 0 for n in value.values()) and
            sum(value.values()) == total, "invalid disposition totals")


def preservation_cache_key(source_sha256: str) -> str:
    require(digest_string(source_sha256), "invalid source digest")
    return sha256(wire({"application": APP_VERSION, "adapter": ADAPTER_ID,
                        "schema": SCHEMA_VERSION, "format": FORMAT,
                        "source_sha256": source_sha256})).hexdigest()


def parse_manifest(raw: bytes) -> dict[str, Any]:
    manifest = parse_wire(raw)
    require(isinstance(manifest, dict), "manifest must be object")
    if (manifest.get("format"), manifest.get("adapter"), manifest.get("schema")) != (
            FORMAT, ADAPTER_ID, SCHEMA_VERSION):
        raise UnsupportedArchive("unsupported archive contract")
    keys(manifest, {"format", "adapter", "schema", "application", "cache_key", "source", "source_sha256",
                    "namespace", "files", "record_count", "dispositions",
                    "media_count", "media_statuses", "complete"})
    source = _inventory(manifest["source"], field="name")
    files = _inventory(manifest["files"], field="path")
    source_by_name = {e.name: e for e in source}
    require({"metadata.json", "main.jsonl"} <= source_by_name.keys(), "required raw streams absent")
    require(manifest["source_sha256"] == inventory_digest(source), "source inventory hash mismatch")
    if manifest["application"] != APP_VERSION:
        raise UnsupportedArchive("unsupported application version")
    require(manifest["cache_key"] == preservation_cache_key(manifest["source_sha256"]), "invalid preservation cache key")
    streams = [source_by_name[n] for n in ("metadata.json", "main.jsonl")]
    namespace = sha256("".join(f"{e.name}\t{e.length}\t{e.sha256}\n" for e in streams)
                       .encode("ascii")).hexdigest()
    require(manifest["namespace"] == namespace, "namespace mismatch")
    objects = {}
    for e in source:
        require(objects.setdefault(e.sha256, e.length) == e.length, "conflicting source object lengths")
    file_map = {e.name: e for e in files}
    require(file_map.keys() == {"canonical.jsonl", "media.jsonl"} |
            {"objects/" + digest for digest in objects}, "invalid manifest inventory closure")
    for digest, length in objects.items():
        e = file_map["objects/" + digest]
        require((e.sha256, e.length) == (digest, length), "object metadata mismatch")
    require(nonnegative(manifest["record_count"]) and manifest["record_count"] >= 1 and
            nonnegative(manifest["media_count"]), "invalid totals")
    counts(manifest["dispositions"], DISPOSITIONS, manifest["record_count"])
    counts(manifest["media_statuses"], MEDIA_STATES, manifest["media_count"])
    require(type(manifest["complete"]) is bool, "invalid completeness")
    expected_complete = (manifest["dispositions"].keys() <= {"interpreted", "blank"}
                         and manifest["media_statuses"].keys() <= {"resolved"})
    require(manifest["complete"] == expected_complete, "false completeness declaration")
    return manifest


def parse_pointer(raw: bytes) -> dict[str, str]:
    pointer = parse_wire(raw)
    keys(pointer, {"generation", "manifest_sha256"})
    require(isinstance(pointer["generation"], str) and HEX32.fullmatch(pointer["generation"])
            and digest_string(pointer["manifest_sha256"]), "invalid generation pointer")
    return pointer


def make_manifest(source, namespace, files, records: Counter, media: Counter) -> dict[str, Any]:
    result = {"format": FORMAT, "adapter": ADAPTER_ID, "schema": SCHEMA_VERSION,
              "application": APP_VERSION, "cache_key": preservation_cache_key(source.sha256),
              "source": [{"name": e.name, "length": e.length, "sha256": e.sha256}
                         for e in source.files],
              "source_sha256": source.sha256, "namespace": namespace,
              "files": [{"path": e.name, "length": e.length, "sha256": e.sha256}
                        for e in sorted(files, key=lambda entry: entry.name)],
              "record_count": sum(records.values()), "dispositions": dict(records),
              "media_count": sum(media.values()), "media_statuses": dict(media),
              "complete": records.keys() <= {"interpreted", "blank"} and
                          media.keys() <= {"resolved"}}
    parse_manifest(wire(result))
    return result
