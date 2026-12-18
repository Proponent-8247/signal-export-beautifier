"""Stream and reconcile the exact source file inventory through verified handles."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import BinaryIO, Iterable, Iterator

from .canonical import InventoryEntry, SourceChangedError
from .securefs import SecureRoot


@dataclass(frozen=True)
class SourceInventory:
    files: tuple[InventoryEntry, ...]
    sha256: str


def inventory_digest(entries: Iterable[InventoryEntry]) -> str:
    digest = sha256()
    for entry in sorted(entries, key=lambda item: item.name):
        digest.update(f"{entry.name}\t{entry.length}\t{entry.sha256}\n".encode("utf-8"))
    return digest.hexdigest()


def stream_digest(stream: BinaryIO, sink: BinaryIO | None = None) -> tuple[int, str]:
    size = 0
    digest = sha256()
    while block := stream.read(1024 * 1024):
        if sink is not None and sink.write(block) != len(block):
            raise OSError("short staged write")
        digest.update(block)
        size += len(block)
    return size, digest.hexdigest()


def iter_source_files(root: SecureRoot) -> Iterator[str]:
    """Deterministic inventory; unsafe entries stop rather than vanish."""
    stack = list(reversed(root.listdir()))
    while stack:
        name = stack.pop()
        if root.entry_type(name) == "directory":
            stack.extend(name + "/" + child for child in reversed(root.listdir(name)))
        else:
            yield name


def snapshot(root: SecureRoot, *, include_media: bool = True) -> SourceInventory:
    # Inspection/no-media planning can use only the two source streams.
    # Private preservation must call this with include_media=True.
    names = iter_source_files(root) if include_media else iter(("metadata.json", "main.jsonl"))
    entries = []
    for name in names:
        with root.open_file(name) as stream:
            size, digest = stream_digest(stream)
        entries.append(InventoryEntry(name, size, digest))
    entries.sort(key=lambda entry: entry.name)
    if not {"metadata.json", "main.jsonl"}.issubset({entry.name for entry in entries}):
        raise ValueError("required source streams missing")
    root.verify_root()
    return SourceInventory(tuple(entries), inventory_digest(entries))


def copy_inventory_file(root: SecureRoot, entry: InventoryEntry, sink: BinaryIO) -> None:
    """Copy to an exclusive caller-owned staging sink and verify its bytes."""
    if not sink.readable() or not sink.writable() or not sink.seekable():
        raise ValueError("readable writable seekable private staging sink required")
    sink.seek(0, 2)
    if sink.tell() != 0:
        raise ValueError("nonempty staging sink")
    sink.seek(0)
    with root.open_file(entry.name) as source:
        observed = stream_digest(source, sink)
    sink.flush()
    if observed != (entry.length, entry.sha256):
        raise SourceChangedError("source file no longer matches inventory")
    sink.seek(0)
    if stream_digest(sink) != observed:
        raise OSError("staged copy verification failed")
    sink.seek(0)


def verify_snapshot(root: SecureRoot, expected: SourceInventory) -> None:
    if snapshot(root) != expected:
        raise SourceChangedError("source inventory changed")
