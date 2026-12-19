"""Resolve references against a frozen, verified raw-object inventory."""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Iterator

from .acquisition import map_files, FileActivity
from .canonical import CanonicalRecord, InventoryEntry
from .verified_media import identify_signature, plaintext_digest


def attachments(record: CanonicalRecord) -> Iterator[dict]:
    if record.kind != "chatItem" or record.payload is None:
        return
    pending = [record.payload]
    while pending:
        item = pending.pop()
        yield from item.get("attachments", [])
        quote = item.get("quote")
        if quote:
            for attachment in quote.get("attachments", []):
                if attachment.get("thumbnail") is not None:
                    yield attachment["thumbnail"]
        for preview in item.get("link_previews", []):
            if "image" in preview:
                yield preview["image"]
        pending.extend(reversed(item.get("revisions", [])))


class InventoryMedia:
    """Pure lookup over byte-verified source entries; no filename fallback."""

    def __init__(self, entries: Iterable[InventoryEntry], signatures: dict[str, str]):
        self.candidates = defaultdict(list)
        self.signatures = signatures
        for entry in entries:
            parts = entry.name.split("/")
            if len(parts) == 3 and parts[0] == "files":
                stem = parts[2].split(".", 1)[0]
                if len(stem) == 64 and parts[1] == stem[:2]:
                    self.candidates[stem].append(entry)

    def resolve(self, attachment: dict) -> dict:
        expected = plaintext_digest(attachment.get("plaintext_hash"))
        result = {"attachment_id": attachment["entity_id"], "status": "unresolved",
                  "reason": "no-valid-plaintext-sha256", "expected_sha256": expected,
                  "sha256": None, "size": None, "signature": None, "source_path": None}
        if expected is None:
            return result
        size = attachment.get("declared_size")
        if size is not None and (type(size) is not int or not 0 <= size <= 2**32-1):
            result["reason"] = "invalid-declared-size"
            return result
        candidates = self.candidates.get(expected, [])
        if not candidates:
            result.update(status="absent", reason="digest-object-absent")
        elif len(candidates) != 1:
            result.update(status="ambiguous", reason="multiple-digest-objects")
        else:
            entry = candidates[0]
            if entry.sha256 != expected or size is not None and size != entry.length:
                result.update(status="mismatch", reason="plaintext-hash-or-size-mismatch")
            else:
                result.update(status="resolved", reason="plaintext-sha256-verified",
                              sha256=entry.sha256, size=entry.length,
                              signature=self.signatures.get(entry.sha256), source_path=entry.name)
        return result


def object_signatures(directory, entries: Iterable[InventoryEntry], *, multithreading=True,activity=None) -> dict[str, str]:
    unique={entry.sha256 for entry in entries}
    counter=FileActivity(activity,"signature-objects",file_total=len(unique))
    def signature(digest):
        with directory.read_file(digest) as stream:
            prefix=stream.read(512)
        counter.advance(len(prefix))
        counter.finished()
        return digest,identify_signature(prefix)
    result=dict(map_files(signature,sorted(unique),multithreading=multithreading))
    counter.report(force=True)
    return result
