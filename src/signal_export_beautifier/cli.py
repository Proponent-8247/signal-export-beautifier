"""Cli components of Signal Export Beautifier."""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
import traceback
from pathlib import Path
from typing import Dict
from typing import List
from typing import Optional

from .archive import (
    write_archive,
)
from .config import (
    BuildOptions,
)
from .constants import (
    SENSITIVE_FIELDS,
    SENSITIVE_PATH_HINTS,
)
from .importers import (
    parse_export,
)
from .recipients import (
    build_recipient_lookup,
    display_name_from_recipient,
    own_match_values,
    resolve_chat_recipient,
)
from .terminal import (
    TerminalProgress,
    debug_reports_explanation,
    eprint,
    load_questionary,
    log,
    normalize_user_path_text,
    print_final_success,
    print_interactive_prompt_header,
    prompt_checkbox,
    prompt_filepath,
    prompt_select,
    prompt_yes_no_select,
    run_terminal_intro,
    should_show_terminal_intro,
)


def choose_options(args: argparse.Namespace) -> BuildOptions:
    questionary = load_questionary() if not (args.input and args.no_interactive) else None
    if not questionary and not args.input:
        raise RuntimeError("questionary is not installed. See the README for the locked optional interactive dependencies")

    if not (args.input and args.no_interactive):
        print_interactive_prompt_header()

    input_raw = args.input or prompt_filepath("Paste the Signal export folder path (contains main.jsonl):")
    input_dir = Path(normalize_user_path_text(input_raw)).expanduser().resolve()
    if not input_dir.exists() or not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")
    if not (input_dir / "main.jsonl").is_file():
        raise FileNotFoundError(f"Missing main.jsonl in Signal export folder: {input_dir}")

    log(f"Using Signal export folder: {input_dir}")
    log("Reading metadata.json and main.jsonl...")
    parsed = parse_export(input_dir)
    total_items = sum(len(v) for v in parsed.chat_items_by_chat_id.values())
    log(f"Parsed {parsed.total_lines} JSONL lines, {len(parsed.chats)} chats, {total_items} chatItems, {len(parsed.parse_errors)} parse errors.")

    if args.output:
        output_raw = args.output
    elif args.input and args.no_interactive:
        output_raw = str(input_dir.parent / f"signal-export-{_dt.datetime.now().strftime('%Y-%m-%d')}")
    else:
        output_raw = ""
        while not normalize_user_path_text(output_raw):
            output_raw = prompt_filepath("Where should the beautified archive be saved to?", default="")
    output_dir = Path(normalize_user_path_text(output_raw)).expanduser().resolve()

    strict_output_path = bool(args.input and args.no_interactive and args.output)
    marker = output_dir / ".signal-export-beautifier"
    if output_dir.exists() and output_dir.is_dir() and not marker.exists() and not strict_output_path:
        nested_name = f"signal-export-{_dt.datetime.now().strftime('%Y-%m-%d-%H%M%S')}"
        nested_output_dir = output_dir / nested_name
        log(f"Output folder exists, so a new archive folder will be created inside it: {nested_output_dir}")
        output_dir = nested_output_dir
    log(f"Archive output folder: {output_dir}")

    copy_media = not args.no_media
    debug = bool(args.debug)
    reveal_owner_details = not bool(getattr(args, "hide_owner", False))

    include_sensitive_fields: set[str] = set()

    if not (args.input and args.no_interactive):
        copy_media = prompt_yes_no_select(
            "Copy all media into generated archive?",
            "Yes (Default)",
            "No",
            default_yes=True,
        )

        while True:
            debug_answer = prompt_select(
                "Write debug reports?",
                ["Yes", "No (Default)", "What does this mean?"],
                default="No (Default)",
            )
            if debug_answer == "What does this mean?":
                debug_reports_explanation()
                continue
            debug = debug_answer == "Yes"
            break

        if debug:
            sensitive_choices = sorted(SENSITIVE_FIELDS | SENSITIVE_PATH_HINTS)
            include_sensitive_fields = set(prompt_checkbox(
                "Select sensitive metadata fields to include",
                sensitive_choices,
                default=[],
            ))
            if include_sensitive_fields:
                log("Sensitive metadata selected for export/debug: " + ", ".join(sorted(include_sensitive_fields)))
            else:
                log("No sensitive metadata fields selected for export/debug.")

    selected_chat_ids: Optional[set[str]] = None
    all_ids = sorted(set(parsed.chats.keys()) | set(parsed.chat_items_by_chat_id.keys()))
    recipient_lookup = build_recipient_lookup(parsed.recipients)
    own_values = own_match_values(parsed.account, parsed.recipients)
    if args.all_chats or (args.input and args.no_interactive):
        selected_chat_ids = None
    else:
        mode = prompt_select(
            "Which chats should be included in the archive?",
            ["All chats (Default)", "Choose chats"],
            default="All chats (Default)",
        )
        if mode == "Choose chats":
            labels: List[str] = []
            label_to_id: Dict[str, str] = {}
            for cid in all_ids:
                chat = parsed.chats.get(cid, {"id": cid})
                raw_items = parsed.chat_items_by_chat_id.get(cid, [])
                _rec_id, recipient = resolve_chat_recipient(
                    chat_id=cid,
                    chat=chat,
                    recipient_lookup=recipient_lookup,
                    raw_items=raw_items,
                    own_values=own_values,
                )
                title = display_name_from_recipient(recipient, chat, fallback=f"Chat {cid}")
                count = len(raw_items)
                label = f"{title} ({count}) [{cid}]"
                labels.append(label)
                label_to_id[label] = cid
            picked = prompt_checkbox("Select chats to include", labels, default=labels)
            selected_chat_ids = {label_to_id[x] for x in picked if x in label_to_id}
            log(f"Selected {len(selected_chat_ids)} chat(s) for export.")
        else:
            log("Selected all chats for export.")

    if not (args.input and args.no_interactive):
        reveal_owner_details = prompt_yes_no_select(
            "Do you want to reveal the Signal account owner username, display name, and desktop version in the archive?",
            "Yes (Preferred if you want to see owner account details)",
            "No (Preferred if keeping owner hidden inside the export is ideal)",
            default_yes=True,
        )

    log("Media copy: " + ("enabled" if copy_media else "disabled"))
    log("Debug reports: " + ("enabled" if debug else "disabled"))
    log("Owner account details: " + ("visible" if reveal_owner_details else "hidden"))

    options = BuildOptions(
        input_dir=input_dir,
        output_dir=output_dir,
        selected_chat_ids=selected_chat_ids,
        copy_media=copy_media,
        debug=debug,
        include_sensitive_fields=include_sensitive_fields,
        reveal_owner_details=reveal_owner_details,
    )
    options._parsed = parsed
    return options

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build a static Signal-like HTML archive from a Signal export folder.")
    p.add_argument("--input", "-i", help="Signal export folder containing metadata.json/main.jsonl/files/.")
    p.add_argument("--output", "-o", help="Output archive folder.")
    p.add_argument("--all-chats", action="store_true", help="Include all chats without prompting for chat selection.")
    p.add_argument("--no-media", action="store_true", help="Do not copy media; render attachments as metadata cards.")
    p.add_argument("--debug", action="store_true", help="Write debug reports.")
    p.add_argument("--hide-owner", action="store_true", help="Hide Signal account owner details and desktop version in the generated archive.")
    p.add_argument("--no-interactive", action="store_true", help="Run from CLI flags only where possible.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    progress: Optional[TerminalProgress] = None
    try:
        if should_show_terminal_intro(args):
            run_terminal_intro()
        options = choose_options(args)
        parsed = getattr(options, "_parsed", None)
        if parsed is None:
            parsed = parse_export(options.input_dir)
        if options.output_dir.exists():
            marker = options.output_dir / ".signal-export-beautifier"
            if marker.exists():
                log(f"Previous beautified archive detected and will be replaced: {options.output_dir}")
            else:
                raise FileExistsError(f"Output folder exists and is not a previous build: {options.output_dir}")
        progress = TerminalProgress(enabled=not args.no_interactive)
        progress.update(1, "Starting export build")
        write_archive(parsed, options, progress)
        progress.finish(clear=True)
        print_final_success(options.output_dir)
        return 0
    except KeyboardInterrupt:
        if progress is not None:
            progress.finish(clear=True)
        eprint("Cancelled.")
        return 130
    except Exception as exc:
        if progress is not None:
            progress.finish(clear=True)
        eprint(str(exc))
        if "--debug-trace" in sys.argv:
            traceback.print_exc()
        return 1
