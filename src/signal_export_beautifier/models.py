"""Models components of Signal Export Beautifier."""
from __future__ import annotations

import dataclasses
from collections import Counter
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional




@dataclasses.dataclass
class ParseResult:
    input_dir: Path
    metadata: Dict[str, Any]
    version_records: List[Any]
    account: Optional[Dict[str, Any]]
    recipients: Dict[str, Dict[str, Any]]
    sticker_packs: Dict[str, Dict[str, Any]]
    chats: Dict[str, Dict[str, Any]]
    chat_folders: Dict[str, Dict[str, Any]]
    notification_profiles: List[Dict[str, Any]]
    global_settings: Dict[str, Any]
    chat_items_by_chat_id: Dict[str, List[Dict[str, Any]]]
    unknown_records: List[Dict[str, Any]]
    parse_errors: List[Dict[str, Any]]
    top_level_counts: Counter
    chat_item_key_counts: Counter
    total_lines: int


@dataclasses.dataclass
class MediaFile:
    path: Path
    rel_from_input: str
    size: int
    ext: str
    mime: str
    sha256_hex: str
    sha256_b64: str
    sha256_b64url: str


@dataclasses.dataclass
class MediaIndexes:
    files: List[MediaFile]
    by_rel: Dict[str, MediaFile]
    by_name: Dict[str, List[MediaFile]]
    by_size: Dict[int, List[MediaFile]]
    by_hash: Dict[str, MediaFile]


@dataclasses.dataclass
class AttachmentOut:
    id: str
    filename: str
    mime: str
    size: Optional[int]
    kind: str
    src_root: Optional[str]
    src_single: Optional[str]
    broken: bool
    debug_reason: Optional[str] = None
