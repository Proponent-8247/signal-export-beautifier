"""Stream and reconcile the exact source file inventory through verified handles."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
from threading import Lock
from typing import BinaryIO, Iterable, Iterator

from .canonical import InventoryEntry, SourceChangedError
from .securefs import SecureRoot


@dataclass(frozen=True)
class SourceInventory:
    files: tuple[InventoryEntry, ...]
    sha256: str


DEFAULT_WORKERS = 8
MAX_WORKERS = 256


def worker_count(multithreading=True):
    """True selects the default, False serial I/O, an integer an explicit limit."""
    if multithreading is True:
        return DEFAULT_WORKERS
    if multithreading is False:
        return 1
    if type(multithreading) is not int or not 1 <= multithreading <= MAX_WORKERS:
        raise ValueError("worker count must be an integer from 1 to 256")
    return multithreading


def parse_workers(value):
    return worker_count(int(value))


def map_files(function, items, *, multithreading=True):
    """Ordered results, bounded pending work; join workers before handles close."""
    workers=worker_count(multithreading)
    if workers==1:
        return [function(item) for item in items]
    items=iter(items)
    result=[]
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix="seb-io") as pool:
        # Enumerate each batch on the caller, not through a shared directory cursor.
        while batch:=list(islice(items,workers*2)):
            result.extend(pool.map(function,batch))
    return result


class FileActivity:
    """Serialize progress updates from independent file workers."""
    def __init__(self,activity,phase,total=-1,file_total=-1):
        self.activity=activity
        self.phase=phase
        self.total=total
        self.file_total=file_total
        self.done=self.files=0
        self.lock=Lock()
        self.report(force=True)

    def report(self,*,force=False):
        if self.activity is not None:
            self.activity(self.phase,self.done,self.total if self.done<=self.total else -1,
                          self.files,self.file_total if self.files<=self.file_total else -1,force=force)

    def advance(self,count):
        with self.lock:
            self.done+=count
            self.report()

    def finished(self):
        with self.lock:
            self.files+=1
            self.report()

    @property
    def callback(self):
        return self.advance if self.activity is not None else None


def inventory_digest(entries: Iterable[InventoryEntry]) -> str:
    digest = sha256()
    for entry in sorted(entries, key=lambda item: item.name):
        digest.update(f"{entry.name}\t{entry.length}\t{entry.sha256}\n".encode("utf-8"))
    return digest.hexdigest()


def stream_digest(stream: BinaryIO, sink: BinaryIO | None = None, *, advance=None) -> tuple[int, str]:
    size = 0
    digest = sha256()
    while block := stream.read(1024 * 1024):
        if sink is not None and sink.write(block) != len(block):
            raise OSError("short staged write")
        digest.update(block)
        size += len(block)
        if advance is not None:
            advance(len(block))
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


def snapshot(root: SecureRoot, *, include_media: bool = True, activity=None, phase="scan-source", expected=None,
             multithreading=True) -> SourceInventory:
    # Inspection/no-media planning can use only the two source streams.
    names = iter_source_files(root) if include_media else iter(("metadata.json", "main.jsonl"))
    total=sum(entry.length for entry in expected.files) if expected is not None else -1
    file_total=len(expected.files) if expected is not None else -1
    counter=FileActivity(activity,phase,total,file_total)

    def read(name):
        with root.open_file(name) as stream:
            size,digest=stream_digest(stream,advance=counter.callback)
        counter.finished()
        return InventoryEntry(name,size,digest)

    workers=worker_count(multithreading)
    entries=map_files(read,names,multithreading=workers if include_media else 1)
    counter.report(force=True)
    entries.sort(key=lambda entry: entry.name)
    if not {"metadata.json", "main.jsonl"}.issubset({entry.name for entry in entries}):
        raise ValueError("required source streams missing")
    root.verify_root()
    return SourceInventory(tuple(entries), inventory_digest(entries))


def copy_inventory_file(root: SecureRoot, entry: InventoryEntry, sink: BinaryIO, *, advance=None) -> None:
    """Copy to an exclusive caller-owned staging sink and verify its bytes."""
    if not sink.readable() or not sink.writable() or not sink.seekable():
        raise ValueError("readable writable seekable private staging sink required")
    sink.seek(0, 2)
    if sink.tell() != 0:
        raise ValueError("nonempty staging sink")
    sink.seek(0)
    with root.open_file(entry.name) as source:
        observed = stream_digest(source, sink, advance=advance)
    sink.flush()
    if observed != (entry.length, entry.sha256):
        raise SourceChangedError("source file no longer matches inventory")
    sink.seek(0)
    if stream_digest(sink) != observed:
        raise OSError("staged copy verification failed")
    sink.seek(0)


def verify_snapshot(root: SecureRoot, expected: SourceInventory, *, activity=None, multithreading=True) -> None:
    if snapshot(root, activity=activity, phase="recheck-source", expected=expected, multithreading=multithreading) != expected:
        raise SourceChangedError("source inventory changed")
