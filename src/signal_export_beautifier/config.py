"""Config components of Signal Export Beautifier."""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Optional




@dataclasses.dataclass
class BuildOptions:
    input_dir: Path
    output_dir: Path
    selected_chat_ids: Optional[set[str]]
    copy_media: bool
    debug: bool
    include_sensitive_fields: set[str]
    reveal_owner_details: bool
    max_initial_messages: int = 120
