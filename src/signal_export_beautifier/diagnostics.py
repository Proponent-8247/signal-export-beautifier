"""Fixed, non-sensitive operation phases and failure categories."""
import errno

from .canonical import SourceChangedError
from .manifest import InvalidArchive, UnsupportedArchive
from .pathrules import UnsafePathError

PHASES = {
    "launch-command": "Starting local command",
    "prepare-workspace": "Checking and creating a private working directory",
    "preflight-destination": "Checking destination access and layout before hashing",
    "scan-source": "Reading and hashing source files",
    "copy-source": "Copying and checking unique source objects",
    "index-source": "Reading records and resolving conversations",
    "recheck-source": "Rechecking the original inventory",
    "inventory-frozen": "Source inventory verified",
    "previous-verified": "Previous archive checked",
    "candidate-created": "Private candidate created; copying source data",
    "objects-copied": "Source objects copied; indexing records",
    "records-indexed": "Index complete; writing canonical records",
    "records-written": "Canonical records written; writing manifest",
    "source-reconciled": "Original reconciled; preparing publication",
    "manifest-written": "Manifest written; verifying candidate",
    "candidate-verified": "Candidate verified; checking source before publication",
    "pointer-staged": "Publishing verified archive",
    "reused-verified": "Existing archive reverified",
    "verify-archive-input": "Verifying archive before reading conversations",
    "read-conversations": "Reading conversations and counts",
    "source-verified": "Archive verified; planning projection",
    "projection-planned": "Projection planned; writing derivative",
    "derivative-staged": "Derivative staged; verifying output",
    "derivative-verified": "Derivative verified; publishing output",
    "check-integrity": "Checking archive or derivative integrity",
    "inspect-recovery": "Inspecting recovery candidates",
    "cleanup-workspace": "Removing this session's private working copy",
}

FAILURES = {
    "source-changed": "Source changed during processing. Re-plan from an untouched export.",
    "archive-changed": "Archive generation changed. Reload conversations or rebuild.",
    "unsafe-path": "Path could not be accessed safely. Check local folders, links, names and permissions.",
    "overlap": "Source, archive and destination must be disjoint.",
    "missing-path": "A required file or folder is missing. Check the original export and destination parent.",
    "missing-streams": "The original export must contain metadata.json and main.jsonl.",
    "destination-exists": "Destination already exists. Select a new output folder.",
    "disk-full": "Storage is full or its quota is exhausted. Free space and retry.",
    "permission-denied": "Access denied. Choose a local folder controlled by your account.",
    "private-permissions": "A newly created private entry or automatic cleanup failed its permission check.",
    "destination-parent-permissions": "Destination permits unsafe modification by other accounts. Choose a directory you control.",
    "archive-layout": "Choose an empty folder, a new folder name, or a valid initialized archive; unrelated contents are not adopted.",
    "unsupported-format": "Unsupported archive or application version. Rebuild with the original export.",
    "incomplete": "Strict interpretation refused incomplete data. Review the source before enabling best effort.",
    "verification-failed": "Integrity or scope verification failed. Check the original and rebuild if needed.",
    "no-generation": "No verified archive generation is published. Build an archive first.",
    "invalid-input": "Input or selection was rejected. Check the entered values and selected conversations.",
    "io-error": "A filesystem operation failed. Check available space, permissions and local storage.",
    "unexpected-error": "An unexpected operation error occurred. Review the diagnostic report.",
    "cancelled": "Operation cancelled; no unverified candidate will be promoted.",
    "browse-timeout": "Folder scan timed out. Cancel or retry when the outstanding OS read returns.",
    "browse-busy": "A previous folder read is still running. Use a manual path or retry when it returns.",
    "resource-busy": "A file or archive is locked or busy. Close other users of it and retry.",
    "cleanup-refused": "Working folder contains unexpected or nonprivate entries. Inspect it manually; no automatic removal.",
    "io-timeout": "A filesystem operation timed out. Check local storage.",
    "plan-required": "Plan the exact source and archive paths before building.",
    "selection-required": "Load conversations and select at least one.",
    "original-required": "Provide the original source or explicitly acknowledge detached mode for an existing archive.",
}

# Exact internal reasons only; never copy arbitrary exception text into a report.
_REASONS = {
    "destination is inside source": "overlap",
    "source and destination overlap": "overlap",
    "destination overlaps source": "overlap",
    "archive overlaps source": "overlap",
    "derivative overlaps source archive": "overlap",
    "derivative overlaps original source": "overlap",
    "destination is inside a recognizable Signal export": "overlap",
    "working directory overlaps source": "overlap",
    "required source streams missing": "missing-streams",
    "original source streams required": "missing-streams",
    "destination parent writable by other principals": "destination-parent-permissions",
    "destination parent ownership or DACL not assured": "destination-parent-permissions",
    "private ownership, type or permissions not assured": "private-permissions",
    "private ownership or DACL absent": "private-permissions",
    "private DACL not protected": "private-permissions",
    "planned source inventory changed": "source-changed",
    "source changed during inspection": "source-changed",
    "archive changed": "archive-changed",
    "selected archive generation changed": "archive-changed",
    "trusted manifest digest mismatch": "verification-failed",
    "no published generation": "no-generation",
    "archive has no published generation": "no-generation",
    "private archive failed verification": "verification-failed",
    "source archive failed verification": "verification-failed",
    "candidate failed integrity verification": "verification-failed",
    "not a private v1 archive root": "archive-layout",
    "invalid archive directory layout": "archive-layout",
    "unexpected archive-root entry": "archive-layout",
    "destination parent DACL absent": "destination-parent-permissions",
    "destination parent ACL type unsupported": "destination-parent-permissions",
    "Quick export needs a new output folder.": "destination-exists",
    "previous picker read is still running": "browse-busy",
    "unexpected working archive entry": "cleanup-refused",
    "Plan these exact source and archive paths first.": "plan-required",
    "Select at least one conversation.": "selection-required",
    "Load conversations from this archive first.": "selection-required",
    "Prepare and load conversations first.": "selection-required",
    "Supply the original export path or explicitly select detached mode.": "original-required",
    "Archive is incomplete; explicit best effort is required.": "incomplete",
    "Plan is incomplete; explicitly enable best effort or correct the source.": "incomplete",
}

def failure_code(error):
    if isinstance(error, SourceChangedError):
        return "source-changed"
    if isinstance(error, UnsupportedArchive):
        return "unsupported-format"
    if isinstance(error, TimeoutError):
        return "io-timeout"
    if isinstance(error, OSError):
        winerror=getattr(error,"winerror",None)
        if error.errno in {errno.ENOSPC,getattr(errno,"EDQUOT",-1)} or winerror in {39,112}:
            return "disk-full"
        if error.errno in {errno.EBUSY,errno.EAGAIN} or winerror in {32,33}:
            return "resource-busy"
        if error.errno in {errno.EACCES,errno.EPERM} or winerror==5:
            return "permission-denied"
    if error.args and isinstance(error.args[0], str) and error.args[0] in _REASONS:
        return _REASONS[error.args[0]]
    if isinstance(error, UnsafePathError):
        return "unsafe-path"
    if isinstance(error, FileNotFoundError):
        return "missing-path"
    if isinstance(error, FileExistsError):
        return "destination-exists"
    if isinstance(error, PermissionError):
        return "permission-denied"
    if isinstance(error, OSError):
        return "io-error"
    if isinstance(error, InvalidArchive):
        return "verification-failed"
    if isinstance(error, ValueError):
        return "invalid-input"
    return "unexpected-error"


def parse_activity(line):
    """Accept only the fixed phase and bounded decimal counters, not arbitrary stderr."""
    parts=line.split()
    if len(parts)!=6 or parts[0]!="Activity:" or parts[1] not in {"scan-source","recheck-source","copy-source"}:
        return None
    if any(len(value)>20 or (value!="-1" and (not value.isascii() or not value.isdecimal()))
           for value in parts[2:]):
        return None
    done,total,files,file_total=map(int,parts[2:])
    if done<0 or files<0 or (total!=-1 and done>total) or (file_total!=-1 and files>file_total):
        return None
    return parts[1],done,total,files,file_total
