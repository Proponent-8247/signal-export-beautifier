"""Fixed, non-sensitive operation phases and failure categories."""
import errno
import re

from .canonical import SourceChangedError
from .manifest import InvalidArchive, UnsupportedArchive
from .pathrules import UnsafePathError

PHASES = {
    "launch-command": "Starting local command",
    "prepare-workspace": "Checking and creating a private working directory",
    "preflight-destination": "Checking destination access and layout before hashing",
    "scan-source": "Reading and hashing source files",
    "copy-source": "Copying and checking unique source objects",
    "signature-objects": "Reading verified object signatures",
    "verify-archive-files": "Hashing and checking archive files",
    "copy-media": "Copying and checking selected media",
    "verify-derivative-files": "Hashing and checking derivative files",
    "index-source": "Reading records and resolving conversations",
    "recheck-source": "Rechecking the original inventory",
    "inventory-frozen": "Source inventory verified",
    "previous-verified": "Previous archive checked",
    "candidate-created": "Private candidate created; copying source data",
    "objects-copied": "Source objects copied; indexing records",
    "records-indexed": "Index complete; writing canonical records",
    "records-written": "Canonical records written; writing manifest",
    "source-reconciled": "Final original-source reconciliation before publication",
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
    "destination-exists": "Finished output already exists. Browse to its parent and use a new name. Keep existing folders unchanged.",
    "directory-role": "Wrong directory role. Select the private archive for archive verification or the finished HTML/JSONL folder for viewer verification.",
    "disk-full": "Storage is full or its quota is exhausted. Free space and retry.",
    "permission-denied": "Access denied. Choose a local folder controlled by your account.",
    "private-permissions": "A newly created private entry or automatic cleanup failed its permission check.",
    "destination-parent-permissions": "Destination permits unsafe modification by other accounts. Choose a directory you control.",
    "archive-layout": "Choose an empty folder, a new folder name, or a valid initialized archive; unrelated contents are not adopted.",
    "unsupported-format": "Unsupported archive or application version. Plan with the original export to select a fresh archive; CLI builds require a new archive path.",
    "incomplete": "Some records or media are incomplete. Strict publication requires complete interpretation.",
    "verification-failed": "Integrity or scope verification failed. Check the original and rebuild if needed.",
    "no-generation": "No verified archive generation is published. Build an archive first.",
    "invalid-input": "Input or selection was rejected. Check the entered values and selected conversations.",
    "io-error": "A filesystem operation failed. Check available space, permissions and local storage.",
    "unexpected-error": "An unexpected operation error occurred. Review the diagnostic report.",
    "cancelled": "Operation cancelled; no unverified candidate will be promoted.",
    "browse-timeout": "Folder scan timed out. Cancel or retry when the outstanding OS read returns.",
    "browse-busy": "A previous folder read is still running. Use a manual path or retry when it returns.",
    "resource-busy": "A file or archive is locked or busy. Close other users of it and retry.",
    "resource-exhausted": "The OS could not allocate file handles, memory or threads. Retry with a lower -mt count or serial I/O.",
    "cleanup-refused": "Working folder contains unexpected or nonprivate entries. Inspect it manually; no automatic removal.",
    "io-timeout": "A filesystem operation timed out. Check local storage.",
    "plan-required": "Plan the exact source and archive paths before building.",
    "selection-required": "Load conversations and select at least one.",
    "original-required": "Provide the original source or explicitly acknowledge detached mode for an existing archive.",
}

# Exact internal reasons only; never copy arbitrary exception text into a report.
_REASONS = {
    "selected folder has the wrong directory role": "directory-role",
    "destination is inside source": "overlap",
    "source and destination overlap": "overlap",
    "destination overlaps source": "overlap",
    "archive overlaps source": "overlap",
    "derivative overlaps source archive": "overlap",
    "derivative overlaps original source": "overlap",
    "destination is inside a recognizable Signal export": "overlap",
    "destination is inside a recognizable archive or derivative": "overlap",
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
    "current generation is invalid": "verification-failed",
    "not a private v1 archive root": "archive-layout",
    "invalid archive directory layout": "archive-layout",
    "unexpected archive-root entry": "archive-layout",
    "destination parent DACL absent": "destination-parent-permissions",
    "destination parent ACL type unsupported": "destination-parent-permissions",
    "Quick export needs a new output folder.": "destination-exists",
    "previous picker read is still running": "browse-busy",
    "can\'t start new thread": "resource-exhausted",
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
        if error.errno in {errno.EMFILE,errno.ENFILE,errno.ENOMEM} or winerror in {4,8,14,1450,1816}:
            return "resource-exhausted"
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
    if len(parts)!=6 or parts[0]!="Activity:" or parts[1] not in {"scan-source","recheck-source","copy-source","signature-objects","verify-archive-files","copy-media","verify-derivative-files"}:
        return None
    if any(len(value)>20 or (value!="-1" and (not value.isascii() or not value.isdecimal()))
           for value in parts[2:]):
        return None
    done,total,files,file_total=map(int,parts[2:])
    if done<0 or files<0 or (total!=-1 and done>total) or (file_total!=-1 and files>file_total):
        return None
    return parts[1],done,total,files,file_total

def activity_description(counters, elapsed):
    """Phase-local measured rate and estimated byte work, never overall ETA."""
    phase,done,total,files,file_total=counters
    size=f"{done/1048576:,.1f} MiB"
    if total>=0:
        size+=f" / {total/1048576:,.1f} MiB"
    count=f"{files:,}" if file_total<0 else f"{files:,}/{file_total:,}"
    text=f"{size}; {count} "+("objects checked" if phase in {"copy-source","signature-objects"} else "files read")
    if elapsed>=0.25 and done>0:
        rate=done/elapsed
        text+=f" | {rate/1048576:,.1f} MiB/s avg"
        if total>=0:
            remaining=int(max(0,total-done)/rate)
            text+=f" | phase byte ETA ~{remaining//60}:{remaining%60:02d}"
    return text


_REASON_HELP={
    "unknown-frame":"Record type not recognized by this adapter",
    "uninterpreted-frame":"Recognized record type not yet interpreted",
    "uninterpreted-fields":"Record contains unsupported fields",
    "unsupported-enum-value":"Record uses a value not supported by the adapter",
    "unsupported-source-profile":"Metadata or backup header format unsupported",
    "missing-metadata-version":"Local metadata has no version; stream interpretation is incomplete even if individual records validate",
    "unsupported-header-or-metadata-fields":"Metadata/header contains unsupported fields",
    "duplicate-native-id":"Duplicate source record identity",
    "unclassified-incomplete":"Incomplete record has no specific diagnostic",
}


def result_lines(command,code,result,failure=None):
    """Allowlisted result fields: never include source values, names, IDs or paths."""
    lines=[f"{command}: exit {code}"]
    if failure in FAILURES:
        lines.append(f"{failure}: {FAILURES[failure]}")
    if not isinstance(result,dict):
        return lines
    status=result.get("status")
    if status in {"planned","inspected","preflight-passed","valid-complete","valid-incomplete","refused-incomplete","invalid","unsupported"}:
        lines[0]+=f" | {status}"
    if result.get("output_adjusted") is True:
        lines.append("New child or sibling output selected; existing directory retained.")
    if status=="valid-incomplete":
        lines.append("Verified raw preservation; interpretation incomplete." if command=="build" else
                     "Verified incomplete output; some content is not interpreted.")
    if status=="refused-incomplete":
        lines.append("Strict publication refused; no new generation published.")
    profile=result.get("source_profile")
    if isinstance(profile,dict):
        def safe_version(value):
            if isinstance(value,str) and (value in {"invalid-object","missing","integer:out-of-range","other-string",
                    "boolean","null","noninteger-number","non-scalar"} or re.fullmatch(r"(?:integer|decimal-string):[0-9]{1,3}",value)):
                return value
            return "unknown"
        lines.append("Source profile: metadata="+safe_version(profile.get("metadata_version"))+
                     "; header="+safe_version(profile.get("header_version"))+
                     " (expected integer:1 / decimal-string:1)")
        if profile.get("recoverable") is True:
            lines.append("Local metadata version absent. Version-1 stream records are checked individually; strict publication refused. Explicit best effort required.")
        elif profile.get("supported") is False:
            lines.append("Unsupported source profile: raw preservation only; best effort cannot interpret its conversations.")
    if type(result.get("files")) is int and type(result.get("bytes")) is int:
        lines.append(f"Inventory: {result['files']:,} files; {result['bytes']/1048576:,.1f} MiB")
    def counts(key):
        value=result.get(key,{})
        if not isinstance(value,dict):
            return {}
        return {k:v for k,v in value.items() if isinstance(k,str) and 0<len(k)<=96 and
                k.isascii() and all(ch.islower() or ch.isdigit() or ch=="-" for ch in k) and
                type(v) is int and v>=0}
    dispositions=counts("dispositions")
    if dispositions:
        incomplete=sum(v for k,v in dispositions.items() if k not in {"interpreted","blank"})
        lines.append(f"Records: {sum(dispositions.values()):,} total; {incomplete:,} incomplete")
        lines.append("Dispositions: "+", ".join(f"{k}={v:,}" for k,v in sorted(dispositions.items())))
    reasons=counts("incomplete_reasons")
    if reasons:
        lines.append("Reasons (a record may have multiple):")
        for key,count in sorted(reasons.items(),key=lambda item:(-item[1],item[0])):
            lines.append(f"  {count:,} {key}: "+_REASON_HELP.get(key,key.replace("-"," ")))
    media=counts("media_statuses")
    if media:
        unresolved=sum(v for k,v in media.items() if k!="resolved")
        lines.append(f"Media: {sum(media.values()):,} total; {unresolved:,} unresolved")
        lines.append("Media statuses: "+", ".join(f"{k}={v:,}" for k,v in sorted(media.items())))
    elif command in {"inspect","plan"}:
        lines.append("Media attachment resolution is checked during build, not inspection.")
    if isinstance(result.get("conversation_ids"),list):
        lines.append(f"Conversation candidates: {len(result['conversation_ids']):,}")
    if isinstance(result.get("conversations"),list):
        lines.append(f"Conversations: {len(result['conversations']):,}")
    if isinstance(result.get("candidates"),list):
        lines.append(f"Recovery candidates: {len(result['candidates']):,}")
    return lines
