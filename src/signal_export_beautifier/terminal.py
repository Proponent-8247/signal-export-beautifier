"""Terminal components of Signal Export Beautifier."""
from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple
from urllib.parse import urlparse
from urllib.parse import unquote

from .constants import (
    APP_NAME,
    PROJECT_RELEASE,
    PROJECT_REPO,
)


def _stream_supports_color(stream: Any = None) -> bool:
    stream = stream or sys.stdout
    try:
        if not stream.isatty():
            return False
    except Exception:
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return True


def _ansi_wrap(text: str, code: str, stream: Any = None) -> str:
    if not _stream_supports_color(stream):
        return text
    return f"\033[{code}m{text}\033[0m"


_ACTIVE_TERMINAL_PROGRESS: Any = None


def _plain_log(message: str) -> None:
    print(f"{_ansi_wrap('[+]', '1;32')} {message}")


def _plain_eprint(message: str) -> None:
    print(f"{_ansi_wrap('[!]', '1;33', sys.stderr)} {message}", file=sys.stderr)


def log(message: str) -> None:
    progress = globals().get("_ACTIVE_TERMINAL_PROGRESS")
    if progress is not None and getattr(progress, "enabled", False):
        progress.log_line(f"{_ansi_wrap('[+]', '1;32')} {message}")
        return
    _plain_log(message)


def eprint(message: str) -> None:
    progress = globals().get("_ACTIVE_TERMINAL_PROGRESS")
    if progress is not None and getattr(progress, "enabled", False):
        progress.log_line(f"{_ansi_wrap('[!]', '1;33', sys.stderr)} {message}", stream=sys.stderr)
        return
    _plain_eprint(message)



FULL_BANNER = r"""

                   ░░░░  ░░░░░░░  ░░░░
               ░░░░░░░            ░░░░░░░░
               ░░░       ░░░░░░░       ░░░
          ░░░░     ░░░░░░░░░░░░░░░░░░░     ░░░░
         ░░░░   ░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░            ░░░░░░░╗░░╗ ░░░░░░╗ ░░░╗   ░░╗ ░░░░░╗ ░░╗
       ░░░░   ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░          ░░╔════╝░░║░░╔════╝ ░░░░╗  ░░║░░╔══░░╗░░║
            ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░               ░░░░░░░╗░░║░░║  ░░░╗░░╔░░╗ ░░║░░░░░░░║░░║
     ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░        ╚════░░║░░║░░║   ░░║░░║╚░░╗░░║░░╔══░░║░░║
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░       ░░░░░░░║░░║╚░░░░░░╔╝░░║ ╚░░░░║░░║  ░░║░░░░░░░╗
   ░░░░ ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ ░░░░      ╚══════╝╚═╝ ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═╝╚══════╝
  ░░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░░
       ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░          ░░░░░░░╗░░╗  ░░╗░░░░░░╗  ░░░░░░╗ ░░░░░░╗ ░░░░░░░░╗
  ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░     ░░╔════╝╚░░╗░░╔╝░░╔══░░╗░░╔═══░░╗░░╔══░░╗╚══░░╔══╝
 ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░    ░░░░░╗   ╚░░░╔╝ ░░░░░░╔╝░░║   ░░║░░░░░░╔╝   ░░║
 ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░    ░░╔══╝   ░░╔░░╗ ░░╔═══╝ ░░║   ░░║░░╔══░░╗   ░░║
  ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░     ░░░░░░░╗░░╔╝ ░░╗░░║     ╚░░░░░░╔╝░░║  ░░║   ░░║
       ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░          ╚══════╝╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝   ╚═╝
  ░░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░░
   ░░░░ ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ ░░░░      ░░░░░░╗ ░░░░░░░╗ ░░░░░╗ ░░╗   ░░╗░░░░░░░░╗░░╗░░░░░░░╗░░╗░░░░░░░╗░░░░░░╗
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░░       ░░╔══░░╗░░╔════╝░░╔══░░╗░░║   ░░║╚══░░╔══╝░░║░░╔════╝░░║░░╔════╝░░╔══░░╗
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░        ░░░░░░╔╝░░░░░╗  ░░░░░░░║░░║   ░░║   ░░║   ░░║░░░░░╗  ░░║░░░░░╗  ░░░░░░╔╝
    ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ░░           ░░╔══░░╗░░╔══╝  ░░╔══░░║░░║   ░░║   ░░║   ░░║░░╔══╝  ░░║░░╔══╝  ░░╔══░░╗
        ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░          ░░░░░░╔╝░░░░░░░╗░░║  ░░║╚░░░░░░╔╝   ░░║   ░░║░░║     ░░║░░░░░░░╗░░║  ░░║
   ░░░  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   ░░░░            ╚═════╝ ╚══════╝╚═╝  ╚═╝ ╚═════╝    ╚═╝   ╚═╝╚═╝     ╚═╝╚══════╝╚═╝  ╚═╝
  ░░░░ ░░░░░       ░░░░░░░░░░░░░░░░░       ░░░░
  ░░░░       ░░░░       ░░░░░░░░      ░░░░                  Release v1.0.0  [ https://github.com/Tormented/signal-export-beautifier ]
  ░░░░░░░░░  ░░░░░░░░             ░░░░░░░░
    ░░░░         ░░░░  ░░░░░░░░░░ ░░░░


""".strip("\n")


SMALL_BANNER = r"""
░░░░░░░╗░░╗ ░░░░░░╗ ░░░╗   ░░╗ ░░░░░╗ ░░╗
░░╔════╝░░║░░╔════╝ ░░░░╗  ░░║░░╔══░░╗░░║
░░░░░░░╗░░║░░║  ░░░╗░░╔░░╗ ░░║░░░░░░░║░░║
╚════░░║░░║░░║   ░░║░░║╚░░╗░░║░░╔══░░║░░║
░░░░░░░║░░║╚░░░░░░╔╝░░║ ╚░░░░║░░║  ░░║░░░░░░░╗
╚══════╝╚═╝ ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═╝╚══════╝

░░░░░░░╗░░╗  ░░╗░░░░░░╗  ░░░░░░╗ ░░░░░░╗ ░░░░░░░░╗
░░╔════╝╚░░╗░░╔╝░░╔══░░╗░░╔═══░░╗░░╔══░░╗╚══░░╔══╝
░░░░░╗   ╚░░░╔╝ ░░░░░░╔╝░░║   ░░║░░░░░░╔╝   ░░║
░░╔══╝   ░░╔░░╗ ░░╔═══╝ ░░║   ░░║░░╔══░░╗   ░░║
░░░░░░░╗░░╔╝ ░░╗░░║     ╚░░░░░░╔╝░░║  ░░║   ░░║
╚══════╝╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝   ╚═╝

░░░░░░╗ ░░░░░░░╗ ░░░░░╗ ░░╗   ░░╗░░░░░░░░╗░░╗░░░░░░░╗░░╗░░░░░░░╗░░░░░░╗
░░╔══░░╗░░╔════╝░░╔══░░╗░░║   ░░║╚══░░╔══╝░░║░░╔════╝░░║░░╔════╝░░╔══░░╗
░░░░░░╔╝░░░░░╗  ░░░░░░░║░░║   ░░║   ░░║   ░░║░░░░░╗  ░░║░░░░░╗  ░░░░░░╔╝
░░╔══░░╗░░╔══╝  ░░╔══░░║░░║   ░░║   ░░║   ░░║░░╔══╝  ░░║░░╔══╝  ░░╔══░░╗
░░░░░░╔╝░░░░░░░╗░░║  ░░║╚░░░░░░╔╝   ░░║   ░░║░░║     ░░║░░░░░░░╗░░║  ░░║
╚═════╝ ╚══════╝╚═╝  ╚═╝ ╚═════╝    ╚═╝   ╚═╝╚═╝     ╚═╝╚══════╝╚═╝  ╚═╝

Release v1.0.0 [ https://github.com/Tormented/signal-export-beautifier ]
""".strip("\n")

FULL_BANNER_MIN_WIDTH = 132
FULL_BANNER_MIN_HEIGHT = 32
SMALL_BANNER_MIN_WIDTH = 72
SMALL_BANNER_MIN_HEIGHT = 28
BANNER_ROW_DELAY_SECONDS = 0.05

ANSI_RESET = "\033[0m"
ANSI_RED = "\033[31m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_LIGHT_YELLOW = "\033[93m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_CURSOR_HOME = "\033[H"
ANSI_CLEAR_LINE = "\033[2K"
ANSI_CLEAR_SCREEN = "\033[2J\033[H"


def enable_windows_ansi() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def terminal_size() -> Tuple[int, int]:
    try:
        size = os.get_terminal_size(sys.__stdout__.fileno())
    except Exception:
        size = shutil.get_terminal_size(fallback=(80, 24))
    return int(size.columns or 80), int(size.lines or 24)


def terminal_supports_color() -> bool:
    if not sys.stdout.isatty():
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return True


def colorize_terminal_dimension(value: int, minimum: int) -> str:
    if not terminal_supports_color():
        return str(value)
    color = ANSI_GREEN if value >= minimum else ANSI_RED
    return f"{color}{value}{ANSI_RESET}"


def clear_terminal() -> None:
    if sys.stdout.isatty():
        print(ANSI_CLEAR_SCREEN, end="", flush=True)
    else:
        print("\n" * 3, end="")


def print_terminal_too_small(width: int, height: int) -> None:
    clear_terminal()
    print("Terminal size too small:")
    print(f"Width = {colorize_terminal_dimension(width, SMALL_BANNER_MIN_WIDTH)}  Height = {colorize_terminal_dimension(height, SMALL_BANNER_MIN_HEIGHT)}")
    print()
    print("Minimum dimensions:")
    print(f"Width = {SMALL_BANNER_MIN_WIDTH}  Height = {SMALL_BANNER_MIN_HEIGHT}")
    print()
    print(f"{ANSI_DIM if terminal_supports_color() else ''}Resize the terminal to continue. Press Ctrl+C to cancel.{ANSI_RESET if terminal_supports_color() else ''}", flush=True)


def wait_for_usable_terminal_size() -> Tuple[int, int]:
    last_size: Optional[Tuple[int, int]] = None
    while True:
        width, height = terminal_size()
        if width >= SMALL_BANNER_MIN_WIDTH and height >= SMALL_BANNER_MIN_HEIGHT:
            return width, height
        current = (width, height)
        if current != last_size:
            print_terminal_too_small(width, height)
            last_size = current
        time.sleep(0.15)


def selected_banner_for_terminal(width: int, height: int) -> str:
    if width >= FULL_BANNER_MIN_WIDTH and height >= FULL_BANNER_MIN_HEIGHT:
        return FULL_BANNER
    return SMALL_BANNER


def banner_lines(banner: str) -> List[str]:
    lines = banner.splitlines() if banner else []
    return lines or [APP_NAME]


def print_banner_line_by_line(lines: Sequence[str]) -> None:
    for line in lines:
        print(line, flush=True)
        time.sleep(BANNER_ROW_DELAY_SECONDS)


def erase_banner_line_by_line(lines: Sequence[str]) -> None:
    if sys.stdout.isatty():
        print(ANSI_CURSOR_HOME, end="", flush=True)
        for _line in lines:
            print(ANSI_CLEAR_LINE, end="\n", flush=True)
            time.sleep(BANNER_ROW_DELAY_SECONDS)
        clear_terminal()
    else:
        print("\n" * 2, end="")
    time.sleep(1.0)


def run_terminal_intro() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return
    enable_windows_ansi()
    width, height = wait_for_usable_terminal_size()
    chosen = selected_banner_for_terminal(width, height)
    lines = banner_lines(chosen)
    clear_terminal()
    print_banner_line_by_line(lines)
    print()
    input("Press Enter to continue")
    erase_banner_line_by_line(lines)


def should_show_terminal_intro(args: argparse.Namespace) -> bool:
    if args.no_interactive:
        return False
    if args.input or args.output or args.all_chats or args.no_media or args.debug:
        return False
    return True


def print_interactive_prompt_header() -> None:
    if not sys.stdout.isatty():
        return
    print()


def normalize_user_path_text(raw: str) -> str:
    text = str(raw or "").strip()
    if text.startswith("file://"):
        try:
            parsed = urlparse(text)
            if parsed.scheme == "file":
                text = unquote(parsed.path or "")
                if os.name == "nt" and re.match(r"^/[A-Za-z]:/", text):
                    text = text[1:]
        except Exception:
            pass
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text


def questionary_style() -> Any:
    if not questionary:
        return None
    try:
        return questionary.Style([
            ("qmark", "fg:#5fafff bold"),
            ("question", "bold"),
            ("answer", "fg:#7ee787 bold"),
            ("pointer", "fg:#5fafff bold"),
            ("highlighted", "fg:#5fafff bold"),
            ("selected", "fg:#7ee787"),
            ("separator", "fg:#6a737d"),
            ("instruction", "fg:#8b949e"),
            ("text", ""),
            ("disabled", "fg:#6a737d italic"),
        ])
    except Exception:
        return None


QUESTIONARY_QMARK = "[?]"
QUESTIONARY_STYLE = None
questionary = None
_questionary_loaded = False


def load_questionary() -> Any:
    """Load the optional terminal library only during an interactive invocation."""
    global questionary, QUESTIONARY_STYLE, _questionary_loaded
    if not _questionary_loaded:
        try:
            import questionary as optional_questionary
        except Exception:
            optional_questionary = None
        questionary = optional_questionary
        QUESTIONARY_STYLE = questionary_style()
        _questionary_loaded = True
    return questionary


def questionary_kwargs() -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {"qmark": QUESTIONARY_QMARK}
    if QUESTIONARY_STYLE is not None:
        kwargs["style"] = QUESTIONARY_STYLE
    return kwargs


def make_choice(title: str, value: Optional[str] = None, checked: bool = False) -> Any:
    if questionary and hasattr(questionary, "Choice"):
        return questionary.Choice(title=title, value=value if value is not None else title, checked=checked)
    return value if value is not None else title


def debug_reports_explanation() -> None:
    warning = (
        "Debug reports are extra JSONL/JSON files that help diagnose parsing, media resolution, "
        "unknown export records, and schema weirdness. If you choose to write debug reports, the next prompt "
        "lets you select whether any sensitive metadata should be preserved inside the beautified export and "
        "debug files. Proceed with caution: fields such as svrPin, profileKey, identityKey, masterKey, entropy, "
        "key, and localKey can reveal sensitive information and should only be reflected in an export when you "
        "are certain nobody else will see it. If you plan to send a single-chat export to someone else, include "
        "only what you know is needed, or include none at all."
    )
    print()
    print(_ansi_wrap("[!] Debug report warning", "1;33"))
    print(warning)
    print()
    if sys.stdin.isatty():
        input("Press Enter to choose an option")


def prompt_yes_no_select(message: str, yes_title: str, no_title: str, default_yes: bool) -> bool:
    choices = [yes_title, no_title]
    default = yes_title if default_yes else no_title
    answer = prompt_select(message, choices, default=default)
    return str(answer).startswith("Yes")

def prompt_text(message: str, default: str = "") -> str:
    if questionary:
        ans = questionary.text(message, default=default, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return str(ans)
    if default:
        raw = input(f"{message} [{default}]: ").strip()
        return raw or default
    return input(f"{message}: ").strip()


def prompt_confirm(message: str, default: bool = True) -> bool:
    if questionary:
        ans = questionary.confirm(message, default=default, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return bool(ans)
    suffix = "Y/n" if default else "y/N"
    raw = input(f"{message} [{suffix}]: ").strip().lower()
    if not raw:
        return default
    return raw.startswith("y")


def prompt_select(message: str, choices: Sequence[str], default: Optional[str] = None) -> str:
    if questionary:
        ans = questionary.select(message, choices=list(choices), default=default or (choices[0] if choices else None), **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return str(ans)
    print(message)
    for i, choice in enumerate(choices, start=1):
        print(f"  {i}. {choice}")
    while True:
        raw = input("Select number: ").strip()
        try:
            return choices[int(raw) - 1]
        except Exception:
            print("Invalid selection.")


def prompt_checkbox(message: str, choices: Sequence[str], default: Optional[Sequence[str]] = None) -> List[str]:
    default_set = {str(x) for x in (default or [])}
    normalized_choices = [str(choice) for choice in choices]

    if questionary:
        q_choices = []
        for choice in normalized_choices:
            if hasattr(questionary, "Choice"):
                q_choices.append(questionary.Choice(title=choice, value=choice, checked=choice in default_set))
            else:
                q_choices.append(choice)
        ans = questionary.checkbox(message, choices=q_choices, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return [str(x) for x in ans]

    print(message)
    for i, choice in enumerate(normalized_choices, start=1):
        mark = "*" if choice in default_set else " "
        print(f"  {i}. [{mark}] {choice}")
    raw = input("Comma-separated numbers, blank for default: ").strip()
    if not raw:
        return list(default_set)
    selected: List[str] = []
    for part in raw.split(","):
        try:
            selected.append(normalized_choices[int(part.strip()) - 1])
        except Exception:
            pass
    return selected


def prompt_filepath(message: str, default: str = "") -> str:
    if questionary:
        ans = questionary.path(message, default=default, **questionary_kwargs()).ask()
        if ans is None:
            raise KeyboardInterrupt
        return str(ans)
    return prompt_text(message, default)


class TerminalProgress:
    def __init__(self, enabled: bool = True, width: int = 34) -> None:
        self.enabled = bool(enabled and sys.stdout.isatty())
        self.width = max(10, width)
        self.percent = -1
        self.label = ""
        self._drawn = False
        self._closed = False
        if self.enabled:
            globals()["_ACTIVE_TERMINAL_PROGRESS"] = self

    def _line(self) -> str:
        percent = max(0, min(100, int(self.percent if self.percent >= 0 else 0)))
        filled = int(self.width * (percent / 100.0))
        bar = "█" * filled + "░" * (self.width - filled)
        return f"{_ansi_wrap('[+]', '1;32')} [{bar}] {percent:3d}% {self.label}".rstrip()

    def _clear_current_line(self) -> None:
        if not self.enabled or not self._drawn:
            return
        sys.stdout.write("\r\033[2K")
        sys.stdout.flush()
        self._drawn = False

    def _draw(self) -> None:
        if not self.enabled or self._closed:
            return
        sys.stdout.write("\r\033[2K" + self._line())
        sys.stdout.flush()
        self._drawn = True

    def log_line(self, line: str, stream: Any = None) -> None:
        if not self.enabled or self._closed:
            print(line, file=stream or sys.stdout)
            return
        self._clear_current_line()
        print(line, file=stream or sys.stdout, flush=True)
        self._draw()

    def update(self, percent: int, label: str = "") -> None:
        percent = max(0, min(100, int(percent)))
        if percent < self.percent:
            percent = self.percent
        self.percent = percent
        self.label = str(label or "")
        if not self.enabled:
            if label:
                _plain_log(label)
            return
        self._draw()

    def finish(self, clear: bool = False) -> None:
        if not self.enabled:
            return
        self._clear_current_line()
        if not clear:
            print(self._line(), flush=True)
        self._closed = True
        if globals().get("_ACTIVE_TERMINAL_PROGRESS") is self:
            globals()["_ACTIVE_TERMINAL_PROGRESS"] = None

def export_html_uri(output_dir: Path) -> str:
    html_path = (output_dir / "export.html").resolve()
    try:
        return html_path.as_uri()
    except Exception:
        return str(html_path)


def print_final_success(output_dir: Path) -> None:
    if sys.stdout.isatty():
        clear_terminal()
    html_path_text = export_html_uri(output_dir)
    warning_title = "[!] PRIVACY WARNING:"
    warning_body = (
        "Signal does not permanently store your messages on its servers by default. By creating a copy of your chat export, "
        "you increase the risk that your private messages could be compromised and viewed by anyone who gains access to your "
        "device, backups, cloud storage, or any other locations where these files containing your chats are stored. It is HIGHLY "
        "recommended to treat chat archives as highly sensitive data, and to keep your raw export, as well as your beautified "
        "export, stored somewhere safe and encrypted!"
    )
    if terminal_supports_color():
        print(f"{ANSI_BOLD}{ANSI_YELLOW}[!]{ANSI_RESET} Your Signal export is now beautified! You can open it in a chromium-based browser:")
        print(html_path_text)
        print()
        print(f"{ANSI_GREEN}[+]{ANSI_RESET} Export created using https://github.com/{PROJECT_REPO} | Release {PROJECT_RELEASE}")
        print("\n")
        print(f"{ANSI_BOLD}{ANSI_YELLOW}{warning_title}{ANSI_RESET}")
        print(f"{ANSI_LIGHT_YELLOW}{warning_body}{ANSI_RESET}")
    else:
        print("[!] Your Signal export is now beautified! You can open it in a chromium-based browser:")
        print(html_path_text)
        print()
        print(f"[+] Export created using https://github.com/{PROJECT_REPO} | Release {PROJECT_RELEASE}")
        print("\n")
        print(warning_title)
        print(warning_body)
