"""Archive components of Signal Export Beautifier."""
from __future__ import annotations

import datetime as _dt
import html
import json
import shutil
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence

from .application import (
    build_archive_model,
)
from .config import (
    BuildOptions,
)
from .messages import (
    collect_calls,
    message_date_summary,
)
from .models import (
    ParseResult,
)
from .privacy import (
    scrub_sensitive,
)
from .resource_loader import (
    read_resource,
)
from .terminal import (
    TerminalProgress,
    eprint,
    export_html_uri,
    log,
)


def write_jsonl(path: Path, rows: Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def safe_js_json(data: Any) -> str:
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return s.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def write_data_js(path: Path, var_name: str, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"window.{var_name} = {safe_js_json(data)};\n", encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


RESOURCE_IMAGE_MANIFEST = {
    "icons": [
        "accept-message-request.png",
        "all-media.png",
        "audio.png",
        "audio-attachment.png",
        "attachment-file.png",
        "clipboard.png",
        "checkmark.png",
        "circled-x.png",
        "information.png",
        "autodelete-timer-off.png",
        "autodelete-timer-on.png",
        "blocked.png",
        "chat-bubble-hollow.png",
        "chat-bubble-filled.png",
        "gear-hollow.png",
        "gear-filled.png",
        "github.png",
        "folder.png",
        "key.png",
        "appearance.png",
        "notification.png",
        "lock.png",
        "pie-chart.png",
        "go-to-message.png",
        "list.png",
        "link.png",
        "magnifying-glass.png",
        "media.png",
        "megaphone.png",
        "message-check-one-hollow.png",
        "message-check-two-hollow.png",
        "message-check-two-filled.png",
        "minus-person.png",
        "people.png",
        "pin.png",
        "plus-person.png",
        "person.png",
        "signal-connection.png",
        "username.png",
        "notepad.png",
        "file.png",
        "phone-hollow.png",
        "phone-filled.png",
        "phone-hollow-red.png",
        "pencil.png",
        "safety-num-verified.png",
        "sort.png",
        "signal-certified-checkmark.png",
        "signal-chat-logo.png",
        "top-right-arrow.png",
    ],
    "avatars": [
        "note-to-self.png",
        "default-group-a100.png",
        "default-group-a110.png",
        "default-group-a120.png",
        "default-group-a130.png",
        "default-group-a140.png",
        "default-group-a150.png",
        "default-group-a160.png",
        "default-group-a170.png",
        "default-group-a180.png",
        "default-group-a190.png",
        "default-group-a200.png",
        "default-group-a210.png",
    ],
}


def script_resource_images_dir() -> Path:
    return Path(__file__).resolve().parent / "resources" / "images"


def copy_resource_images(output_dir: Path) -> None:
    src_root = script_resource_images_dir()
    dest_root = output_dir / "resources" / "images"

    if dest_root.exists():
        shutil.rmtree(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)

    if not src_root.exists() or not src_root.is_dir():
        for section in RESOURCE_IMAGE_MANIFEST:
            (dest_root / section).mkdir(parents=True, exist_ok=True)
        eprint(f"Resource images folder not found: {src_root}")
        eprint("Expected ./images/icons/*.png and ./images/avatars/*.png beside main.py.")
        return


    for child in src_root.iterdir():
        dest = dest_root / child.name
        if child.is_dir():
            shutil.copytree(child, dest, dirs_exist_ok=True)
        elif child.is_file():
            shutil.copy2(child, dest)

    missing: List[str] = []
    for section, filenames in RESOURCE_IMAGE_MANIFEST.items():
        (dest_root / section).mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            if not (dest_root / section / filename).is_file():
                missing.append(f"{section}/{filename}")
    if missing:
        eprint("Missing UI resource image(s): " + ", ".join(missing))


def style_css_for_image_root(image_root: str) -> str:
    return read_resource("style.css").replace("__RESOURCE_IMAGES__", image_root.rstrip("/"))


def write_archive(parsed: ParseResult, options: BuildOptions, progress: Optional[TerminalProgress] = None) -> None:
    progress = progress or TerminalProgress(enabled=False)
    progress.update(5, "Validating output folder")
    log(f"Preparing output folder: {options.output_dir}")
    if options.output_dir.exists():
        marker = options.output_dir / ".signal-export-beautifier"
        if marker.exists():
            log(f"Removing previous beautified archive: {options.output_dir}")
            shutil.rmtree(options.output_dir)
        else:
            raise FileExistsError(f"Output directory already exists and is not marked as a previous build: {options.output_dir}")
    options.output_dir.mkdir(parents=True, exist_ok=True)
    (options.output_dir / ".signal-export-beautifier").write_text(_dt.datetime.now().isoformat(), encoding="utf-8")

    progress.update(12, "Building archive data model")
    log("Building chat, message, media, folder, calls, and settings models...")
    data, messages_by_chat, debug = build_archive_model(parsed, options)

    progress.update(45, "Copying interface resources")
    log("Copying bundled UI images and icons...")
    copy_resource_images(options.output_dir)

    progress.update(52, "Writing root archive files")
    log("Writing root export.html, CSS, JavaScript, and data payload...")
    write_text(options.output_dir / "export.html", read_resource("root.html"))
    write_text(options.output_dir / "resources" / "css" / "style.css", style_css_for_image_root("../images"))
    write_text(options.output_dir / "resources" / "js" / "app.js", read_resource("app.js"))
    write_data_js(options.output_dir / "resources" / "js" / "data.js", "SIGNAL_EXPORT_DATA", data)

    chat_by_id = {c["id"]: c for c in data["chats"]}
    total_single_exports = len(messages_by_chat)
    log(f"Writing {total_single_exports} standalone chat export page(s)...")
    for single_index, (chat_id, messages) in enumerate(messages_by_chat.items(), start=1):
        chat = chat_by_id.get(chat_id)
        if not chat:
            continue
        slug = chat["slug"]
        single_dir = options.output_dir / "chats" / slug
        single_messages_by_chat = {chat_id: messages}
        single_data = {
            "exportInfo": {**data["exportInfo"], "mode": "single", **message_date_summary(single_messages_by_chat)},
            "chats": [{**chat, "singlePath": "chat-export.html"}],
            "chatFolders": [],
            "ownerProfile": data.get("ownerProfile", {}),
            "settingsMeta": data.get("settingsMeta", {}),
            "messagesByChat": {chat_id: rewrite_attachment_src(messages, "single")},
            "calls": collect_calls([{**chat}], {chat_id: messages}),
        }
        write_text(single_dir / "chat-export.html", read_resource("single.html"))
        write_text(single_dir / "_assets" / "style.css", style_css_for_image_root("../../../resources/images"))
        write_text(single_dir / "_assets" / "app.js", read_resource("app.js"))
        write_data_js(single_dir / "_assets" / "data.js", "SIGNAL_EXPORT_DATA", single_data)
        if total_single_exports:
            step_percent = 55 + int((single_index / total_single_exports) * 30)
            if single_index == 1 or single_index == total_single_exports or single_index % max(1, total_single_exports // 10) == 0:
                progress.update(step_percent, f"Writing chat exports ({single_index}/{total_single_exports})")

    if options.debug:
        progress.update(88, "Writing debug reports")
        log("Writing debug reports with sensitive fields redacted unless explicitly allowed...")
        debug_dir = options.output_dir / "debug"
        write_jsonl(debug_dir / "parse_errors.jsonl", parsed.parse_errors)
        write_jsonl(debug_dir / "unknown_records.jsonl", [scrub_sensitive(x, options.include_sensitive_fields) for x in parsed.unknown_records])
        write_jsonl(debug_dir / "media_failures.jsonl", [scrub_sensitive(x, options.include_sensitive_fields) for x in debug["mediaFailures"]])
        write_text(debug_dir / "schema_keys.json", json.dumps({
            "topLevelCounts": dict(parsed.top_level_counts),
            "chatItemKeyCounts": dict(parsed.chat_item_key_counts),
            "metadataKeys": sorted(parsed.metadata.keys()) if isinstance(parsed.metadata, dict) else [],
        }, indent=2, ensure_ascii=False, default=str))
        write_text(debug_dir / "build_summary.json", json.dumps({
            "inputDir": str(parsed.input_dir),
            "outputDir": str(options.output_dir),
            "generatedAt": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "lines": parsed.total_lines,
            "chats": len(data["chats"]),
            "messages": sum(len(v) for v in messages_by_chat.values()),
            "calls": len(data["calls"]),
            "parseErrors": len(parsed.parse_errors),
            "unknownRecords": len(parsed.unknown_records),
            "mediaIndexed": debug["mediaIndexed"],
            "mediaFailures": len(debug["mediaFailures"]),
            "sensitiveFieldsIncludedInDebug": sorted(options.include_sensitive_fields),
        }, indent=2, ensure_ascii=False, default=str))

    progress.update(100, "Archive ready")
    log(f"Wrote archive: {options.output_dir}")
    log(f"Open in Chromium/Brave: {export_html_uri(options.output_dir)}")


def rewrite_attachment_src(messages: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
    out = json.loads(json.dumps(messages, ensure_ascii=False, default=str))

    def rewrite_one_attachment(a: Dict[str, Any]) -> None:
        if mode == "single":
            a["src"] = a.get("src_single")
        else:
            a["src"] = a.get("src_root")

    for m in out:
        for a in m.get("attachments", []):
            if isinstance(a, dict):
                rewrite_one_attachment(a)
        for entry in m.get("editHistory", []) if isinstance(m.get("editHistory"), list) else []:
            for a in entry.get("attachments", []) if isinstance(entry, dict) and isinstance(entry.get("attachments"), list) else []:
                if isinstance(a, dict):
                    rewrite_one_attachment(a)

    return out
