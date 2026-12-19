"""Optional local Textual builder over the verified, noninteractive CLI."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from .acquisition import DEFAULT_WORKERS, parse_workers, worker_count
from .canonical import SourceChangedError
from .derivative import _reject_source_ancestors, resolve_output_destination
from .generation import resolve_archive_destination
from .diagnostics import FAILURES, PHASES, failure_code, parse_activity, activity_description, result_lines
from .pathrules import portable_component
from .private_workspace import PrivateDirectory, SessionArchive
from .securefs import SecureRoot, preflight_destination
from .version import APP_VERSION


def _local_label(value, limit=120):
    # Presentation only; preserve original label bytes in the private archive.
    # Joiners and emoji tag sequences are meaningful text, unlike terminal/bidi controls.
    return "".join(c if c.isprintable() or c in "\u200c\u200d" or 0xe0020<=ord(c)<=0xe007f else " "
                   for c in str(value))[:limit]


def _path(value):
    if not value.strip():
        raise ValueError("Enter the required path.")
    try:
        path = Path(value)
        if value.startswith("~") and path.parts[0] != "~":
            raise ValueError("Named home paths are not supported.")
        return str(path.expanduser().absolute())
    except (OSError, RuntimeError, ValueError):
        raise ValueError("Enter a valid local path; home folder expansion failed.") from None


PICKER_TIMEOUT=30


def _picker_roots():
    if os.name != "nt":
        return [Path("/")]
    import ctypes
    drive_type = ctypes.WinDLL("kernel32").GetDriveTypeW
    drive_type.argtypes = [ctypes.c_wchar_p]
    drive_type.restype = ctypes.c_uint
    return [Path(letter + ":\\") for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            if drive_type(letter + ":\\") in (2, 3)]


def _picker_directory(path, source):
    """List one local directory through the existing read-only capability."""
    entries = []
    with SecureRoot(path) as root:
        names = root.browse_names()
        for name in names:
            child = path / name
            try:
                # Acquire each folder as a new root so local mount points work.
                with SecureRoot(child):
                    entries.append(("folder", child))
            except OSError:
                if source and name in {"metadata.json", "main.jsonl"}:
                    try:
                        if root.entry_type(name) == "file":
                            entries.append(("source file", child))
                    except OSError:
                        pass
        root.verify_root()
    return sorted(entries, key=lambda item: (item[0], item[1].name.casefold()))


def _picker_new_path(parent, name):
    portable_component(name)
    with SecureRoot(parent) as root:
        if name.casefold() in {entry.casefold() for entry in root.listdir()}:
            raise ValueError("That name already exists. Choose another name or browse the existing folder.")
    return parent / name


def _picker_existing_folder(path,role):
    """Classify folder roles without adopting or modifying existing directories."""
    with SecureRoot(path) as root:
        names=set(root.listdir())
        original={"metadata.json","main.jsonl"}<=names
        archive={"FORMAT","LOCK","generations"}<=names
        derivative="manifest.json" in names and ("export.html" in names or {"view.json","messages.jsonl"}<=names)
        root.verify_root()
    if role=="source" and original and not archive and not derivative:
        return None
    if role=="archive" and (not names or archive and not original and not derivative):
        return None
    if role=="view" and not original and not archive:
        return None
    if role=="view":
        return "Choose an output folder, not the original Signal export or private archive."
    if role=="archive":
        return "Choose a new or empty private archive folder, or an initialized archive. Not the original or finished output."
    return "Choose the original Signal export containing metadata.json and main.jsonl."


def _plan_archive_path(source, archive):
    with SecureRoot(Path(source)) as root:
        return str(resolve_archive_destination(root, Path(archive)))


def _prepare_workspace(source,view):
    with SecureRoot(source) as original:
        destination=resolve_output_destination(original,view)
        with SecureRoot(destination.parent) as parent:
            return SessionArchive.create(parent,original)


async def run_cli(args, progress, selection=None):
    """Use the installed CLI, no shell, no raw output in terminal diagnostics."""
    args=list(args)
    for flag in ("--progress","--troubleshoot"):
        if flag not in args:
            args.append(flag)
    process=await asyncio.create_subprocess_exec(sys.executable,"-I","-m",
        "signal_export_beautifier",*args,stdin=asyncio.subprocess.PIPE if selection is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
        env={**os.environ,"PYTHONUTF8":"1"})

    async def read_progress():
        pending=b""
        callback_error=None
        # Drain arbitrary stderr, but accept only short protocol lines.
        def deliver(line):
            nonlocal callback_error
            if callback_error is not None:
                return
            try:
                text=line.decode("ascii").strip()
            except UnicodeError:
                return
            try:
                if text.startswith("Progress: ") and text[10:] in PHASES:
                    progress(text[10:])
                elif text.startswith("Diagnostic: ") and text[12:] in FAILURES:
                    progress("diagnostic:"+text[12:])
                elif parse_activity(text) is not None:
                    progress(text)
            except Exception as error:
                callback_error=error
        while chunk:=await process.stderr.read(4096):
            parts=chunk.split(b"\n")
            for index,part in enumerate(parts):
                if pending is not None:
                    pending=pending+part if len(pending)+len(part)<=512 else None
                if index<len(parts)-1:
                    if pending is not None:
                        deliver(pending)
                    pending=b""
        if pending:
            deliver(pending)
        if callback_error is not None:
            raise RuntimeError("Progress display failed") from None

    async def send_selection():
        if selection is None:
            return
        try:
            process.stdin.write(json.dumps(selection,ensure_ascii=True).encode("ascii"))
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.stdin.close()

    io=asyncio.gather(process.stdout.read(),read_progress(),send_selection(),return_exceptions=True)
    try:
        results=await asyncio.shield(io)
        code=await process.wait()
        for result in results:
            if isinstance(result,BaseException):
                raise result
        output=results[0]
        return code,json.loads(output) if output.strip() else None
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
        # Keep draining pipes while reaping; a cancelled wait must not strand a child.
        await asyncio.shield(io)
        await process.wait()


def create_app(trace=None, report_path=None, troubleshooting=False, workers=DEFAULT_WORKERS):
    workers=worker_count(workers)
    # Keep the CLI and all core imports usable without the optional packages.
    from rich.text import Text
    from textual.app import App, ComposeResult
    from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
    from textual.screen import ModalScreen
    from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, OptionList, ProgressBar, Select, SelectionList, Static
    from textual.widgets.option_list import Option

    trace=trace or (lambda _: None)
    browse_task=None

    def consume_read(task):
        if not task.cancelled():
            task.exception()

    async def browse_io(operation,*args):
        nonlocal browse_task
        if browse_task is not None and not browse_task.done():
            raise RuntimeError("previous picker read is still running")
        browse_task=asyncio.create_task(asyncio.to_thread(operation,*args))
        browse_task.add_done_callback(consume_read)
        # One outstanding OS read across all modals, even after cancellation.
        return await asyncio.wait_for(asyncio.shield(browse_task),PICKER_TIMEOUT)

    class PathPicker(ModalScreen):
        BINDINGS = [("escape", "cancel", "Cancel")]
        CSS = """
        PathPicker { align: center middle; }
        #picker-dialog { width: 94%; height: 92%; padding: 0 1;
                         border: solid $accent; background: $surface; }
        #picker-location { height: auto; }
        #picker-entries { height: 1fr; min-height: 4; }
        #picker-error { height: auto; min-height: 1; color: $warning; }
        #picker-progress { height: 1; display: none; }
        .picker-note { height: auto; color: $text-muted; }
        .picker-buttons { height: auto; }
        .picker-buttons Button { width: 1fr; min-width: 0; margin: 0 1 0 0; }
        """
        def __init__(self, initial, role):
            super().__init__()
            self.initial = initial
            self.role = role
            self.source = role=="source"
            self.current = None
            self.choices = {}
            self.revision = 0
            self.loading = False
            self.closing = False
            self.navigation_worker = None

        def compose(self) -> ComposeResult:
            with VerticalScroll(id="picker-dialog"):
                yield Label({"source":"Choose original Signal export (read only)",
                             "archive":"Choose reusable private archive (never share)",
                             "view":"Choose finished HTML/JSONL output"}[self.role])
                yield Static("", id="picker-location", markup=False)
                with Horizontal(classes="picker-buttons"):
                    yield Button("Up", id="picker-up")
                    yield Button("Home", id="picker-home")
                    yield Button("Drives" if os.name == "nt" else "Root", id="picker-roots")
                yield Static("Enter/click to open. Up: parent. Home/Drives/Root: starting locations. Unsafe entries omitted.", classes="picker-note", markup=False)
                yield OptionList(id="picker-entries")
                if self.source:
                    yield Static("Use folder or choose metadata.json / main.jsonl to select its parent. Cancel leaves the path unchanged.", classes="picker-note", markup=False)
                else:
                    yield Input(placeholder="New folder name (optional)", id="picker-name")
                    yield Static("Use folder: export into a new child, or select an existing viewer to verify or create a sibling version. Use new name: choose an exact new path." if self.role=="view" else
                                 "Use folder: select an empty or initialized private archive. Use new name: choose a new child path. No writes yet.",
                                 classes="picker-note", markup=False)
                yield ProgressBar(total=None,show_percentage=False,show_eta=False,id="picker-progress")
                yield Static("", id="picker-error", markup=False)
                with Horizontal(classes="picker-buttons"):
                    yield Button("Use folder", id="picker-use", variant="primary")
                    if not self.source:
                        yield Button("Use new name", id="picker-new")
                    yield Button("Cancel", id="picker-cancel")

        def show_error(self, message):
            self.query_one("#picker-error", Static).update(message)

        def show_entries(self, path, entries):
            self.current = path
            self.revision += 1
            self.choices = {f"{self.revision}-{i}": entry for i, entry in enumerate(entries)}
            options = self.query_one("#picker-entries", OptionList)
            options.clear_options()
            options.add_options([
                Option(Text(kind + ": " + repr(child.name or child.anchor)), id=key)
                for key, (kind, child) in self.choices.items()
            ])
            self.query_one("#picker-location", Static).update(
                Text(repr(str(path)) if path is not None else "Local drives"))

        def set_loading(self, loading):
            self.loading = loading
            self.query_one("#picker-progress",ProgressBar).display=loading
            for button in self.query(Button):
                button.disabled = button.id != "picker-cancel" and (
                    loading or (self.current is None and
                                button.id in {"picker-up", "picker-use", "picker-new"}))
            self.query_one("#picker-entries", OptionList).disabled = loading
            if not self.source:
                self.query_one("#picker-name", Input).disabled = loading

        def navigate(self, operation, *args):
            if self.loading or self.closing:
                return
            self.set_loading(True)
            trace("picker-start")
            self.query_one("#picker-cancel", Button).focus()
            self.navigation_worker = self.run_worker(
                self.navigation(operation, *args), group="picker", exit_on_error=False)

        async def navigation(self, operation, *args):
            try:
                await operation(*args)
            except Exception as error:
                code="browse-timeout" if isinstance(error,TimeoutError) else failure_code(error)
                trace("picker-failure="+code)
                self.show_error(FAILURES[code])
            finally:
                if not self.closing:
                    trace("picker-finished")
                    self.set_loading(False)
                    self.query_one("#picker-entries", OptionList).focus()

        async def open_folder(self, path):
            self.show_error("Reading folder names ...")
            trace("picker-read-start")
            try:
                entries = await browse_io(_picker_directory,path,self.source)
            except TimeoutError:
                raise
            except (OSError, ValueError, SourceChangedError) as error:
                code=failure_code(error)
                trace("picker-failure="+code)
                self.show_error(FAILURES[code])
                return False
            self.show_entries(path, entries)
            trace("picker-read-finished")
            self.show_error("")
            return True

        async def open_roots(self):
            roots = await browse_io(_picker_roots)
            if os.name != "nt":
                await self.open_folder(roots[0])
            else:
                self.show_entries(None, [("drive", root) for root in roots])
                self.show_error("Choose a local drive." if roots else "No supported local drives.")

        def on_mount(self):
            tips = {
                "picker-up": "Browse the parent folder.",
                "picker-home": "Browse your home folder.",
                "picker-roots": "Choose a local drive or browse the filesystem root.",
                "picker-entries": "Enter or click to open folders or select an original export file.",
                "picker-use": "Use this existing folder; do not create or modify anything.",
                "picker-cancel": "Close the picker without changing the current path.",
            }
            if not self.source:
                tips["picker-name"] = "Type a single unused folder name, not a full path."
                tips["picker-new"] = "Select a new child folder path; Build or Export creates it later."
            for ident, tip in tips.items():
                self.query_one("#"+ident).tooltip = tip
            self.navigate(self.initialize)

        async def initialize(self):
            if self.initial.strip():
                path=Path(_path(self.initial))
                if await self.open_folder(path):
                    return
                if path!=path.parent and await self.open_folder(path.parent):
                    if not self.source:
                        self.query_one("#picker-name",Input).value=path.name
                    return
                self.show_error("Cannot browse the entered path. Choose Home or Drives/Root.")
                return
            home=await browse_io(Path.home)
            if not await self.open_folder(home):
                await self.open_roots()

        def action_cancel(self):
            trace("picker-cancelled")
            self.closing = True
            if self.navigation_worker is not None:
                self.navigation_worker.cancel()
            self.dismiss(None)

        def on_option_list_option_selected(self, event: OptionList.OptionSelected):
            event.stop()
            if self.loading or self.closing:
                return
            entry = self.choices.get(event.option_id)
            if entry is None:
                return
            kind, path = entry
            if kind == "source file":
                self.navigate(self.choose_existing,path.parent)
            else:
                self.navigate(self.open_folder, path)

        async def open_home(self):
            await self.open_folder(await browse_io(Path.home))

        async def choose_new(self, parent, name):
            try:
                path = await browse_io(_picker_new_path,parent,name)
            except TimeoutError:
                raise
            except (OSError, ValueError, SourceChangedError):
                self.show_error("Enter an unused, valid single folder name in a suitable parent.")
            else:
                self.closing = True
                trace("picker-selected-new-path")
                self.dismiss(str(path))

        async def choose_existing(self,path):
            error=await browse_io(_picker_existing_folder,path,self.role)
            if error:
                self.show_error(error)
                trace("picker-role-refused")
                return
            self.closing=True
            trace("picker-selected-folder")
            self.dismiss(str(path))

        def on_button_pressed(self, event: Button.Pressed):
            event.stop()
            action = event.button.id
            if action == "picker-cancel":
                self.action_cancel()
            elif self.loading or self.closing:
                return
            elif action == "picker-home":
                self.navigate(self.open_home)
            elif action == "picker-roots":
                self.navigate(self.open_roots)
            elif action == "picker-up" and self.current is not None:
                if self.current == self.current.parent:
                    self.navigate(self.open_roots)
                else:
                    self.navigate(self.open_folder, self.current.parent)
            elif action == "picker-use" and self.current is not None:
                self.navigate(self.choose_existing,self.current)
            elif action == "picker-new" and self.current is not None and not self.source:
                self.navigate(self.choose_new, self.current, self.query_one("#picker-name", Input).value)

    class ConversationPicker(ModalScreen):
        BINDINGS=[("escape","cancel","Cancel")]
        CSS="""
        ConversationPicker { align: center middle; }
        #conversation-dialog { width: 96%; height: 94%; padding: 0 1;
                               border: solid $accent; background: $surface; }
        #expanded-chats { height: 1fr; min-height: 4; }
        #conversation-count { height: auto; }
        .conversation-actions { height: auto; }
        .conversation-actions Button { width: 1fr; min-width: 0; }
        """
        def __init__(self,options):
            super().__init__()
            self.options=options

        def compose(self) -> ComposeResult:
            with Vertical(id="conversation-dialog"):
                yield Label("Select conversations (private titles)")
                yield Static("Space or click to toggle. Apply keeps selections; Cancel leaves them unchanged.",markup=False)
                yield SelectionList(*self.options,id="expanded-chats")
                yield Static("",id="conversation-count",markup=False)
                with Horizontal(classes="conversation-actions"):
                    yield Button("Select all",id="expanded-all")
                    yield Button("Clear",id="expanded-none")
                    yield Button("Apply",id="expanded-apply",variant="primary")
                    yield Button("Cancel",id="expanded-cancel")

        def update_count(self):
            chats=self.query_one("#expanded-chats",SelectionList)
            self.query_one("#conversation-count",Static).update(f"{len(chats.selected):,} of {chats.option_count:,} selected")

        def on_mount(self):
            self.update_count()
            self.query_one("#expanded-chats",SelectionList).focus()

        def on_selection_list_selected_changed(self,event:SelectionList.SelectedChanged):
            if self.is_mounted:
                self.update_count()

        def action_cancel(self):
            self.dismiss(None)

        def on_button_pressed(self,event:Button.Pressed):
            event.stop()
            chats=self.query_one("#expanded-chats",SelectionList)
            action=event.button.id
            if action=="expanded-all":
                chats.select_all()
            elif action=="expanded-none":
                chats.deselect_all()
            elif action=="expanded-apply":
                self.dismiss(tuple(chats.selected))
            elif action=="expanded-cancel":
                self.action_cancel()

    class Builder(App):
        TITLE="Signal Export Beautifier"
        SUB_TITLE=APP_VERSION
        ENABLE_COMMAND_PALETTE=False
        BINDINGS=[("ctrl+q","quit","Quit")]
        CSS="""
        Screen { layout: vertical; }
        #form { height: 1fr; padding: 0 1; }
        #archival-controls, #quick-controls { height: auto; }
        #quick-location { height: auto; }
        .buttons { height: auto; grid-size: 2; grid-columns: 1fr 1fr; grid-rows: 3; grid-gutter: 0 1; }
        .buttons Button { width: 1fr; min-width: 0; margin: 0; }
        Button { min-width: 14; }
        .path-row { height: auto; }
        .note { height: auto; color: $text-muted; }
        .path-row Input { width: 1fr; }
        .path-row Button { width: 12; min-width: 0; margin: 0 0 0 1; }
        #chats { height: 9; border: solid $accent; }
        #status { height: auto; min-height: 3; padding: 0 1; border-top: solid $accent; }
        #result-panel { height: 25%; min-height: 3; max-height: 12; border-top: solid $accent; padding: 0 1; }
        #results { height: auto; }
        #operation-progress { height: 1; display: none; }
        #operation-detail { height: auto; display: none; padding: 0 1; }
        #troubleshoot-note { height: auto; max-height: 2; padding: 0 1; }
        """
        busy=False
        plan=None
        listing=None
        last_export=None

        def __init__(self):
            super().__init__()
            self.built_sources={}
            self.workflow="quick"
            self.quick_workspace=None
            self.quick_paths=None
            self.operation_started=None
            self.operation_name=""
            self.operation_phase="launch-command"
            self.operation_step=""
            self.activity_text=""
            self.activity_counters=None
            self.activity_started=None
            self.result_history=[]
            self.last_failure=None
            self.last_heartbeat=0

        def compose(self) -> ComposeResult:
            yield Header()
            with VerticalScroll(id="form"):
                yield Label("Workflow")
                yield Select([("Quick export (temporary working archive)","quick"),
                              ("Archival export (keep a reusable private archive)","archive")],
                             value="quick",allow_blank=False,id="workflow")
                yield Static("Quick: keep only the finished export after normal cleanup. Archival: retain all original data in a reusable private archive.", classes="note", markup=False)
                yield Label("1. Original export")
                yield Static("Select the untouched Signal export containing metadata.json and main.jsonl. Browse avoids pasting paths.", classes="note", markup=False)
                with Horizontal(classes="path-row"):
                    yield Input(placeholder="Existing original export directory",id="source")
                    yield Button("Browse",id="browse-source")
                with Grid(classes="buttons"):
                    yield Button("Inspect source (fast)",id="inspect")
                    yield Button("Check working path (read-only)",id="preflight")
                yield Static("Inspect counts records without hashing media. Check working path checks the private archive in Archival mode or finished output in Quick mode.", classes="note", markup=False)
                yield Checkbox(f"Multithreading (up to {workers} I/O workers)",value=workers>1,
                               disabled=workers==1,id="multithreading")
                yield Static("Default: 8. Launch with -mt N (1-256) to set the limit. Turn off for serial processing or slower/shared disks.",classes="note",markup=False)
                yield Checkbox("Best effort: allow explicitly marked incomplete output",id="best")
                yield Static("Leave off for strict completeness. Enable only after reviewing missing or unsupported records.", classes="note", markup=False)
                with Vertical(id="archival-controls"):
                    yield Label("2. Private archive - reusable raw preservation (never share)")
                    yield Static("Reusable full-fidelity working archive: exact source bytes, normalized records, metadata, attachments and integrity hashes. Not the finished HTML/JSONL. Choose a new or empty folder, or a valid existing archive. Existing permissions are retained; use a trusted location. Retain for repeated exports.", classes="note", markup=False)
                    with Horizontal(classes="path-row"):
                        yield Input(placeholder="Private archive directory",id="archive")
                        yield Button("Browse",id="browse-archive")
                    with Grid(classes="buttons"):
                        yield Button("Plan (read-only)",id="plan")
                        yield Button("Build private archive",id="build",variant="primary")
                        yield Button("Load conversations",id="list")
                    yield Static("Plan: inspect without writing. An incompatible prior archive receives a fresh sibling path. Build: preserve and verify. Load: list conversations from the archive.", classes="note", markup=False)
                    yield Checkbox("Original source unavailable or unknown (detached archive)",id="detached")
                    yield Static("Detached: only if the original location is unknown/unavailable.", classes="note", markup=False)
                    with Grid(classes="buttons"):
                        yield Button("Verify archive",id="verify-archive")
                        yield Button("Inspect recovery",id="recover")
                yield Label("Finished HTML/JSONL output - separate directory")
                yield Static("Choose an existing folder to create a new export inside it, or a new exact path. Existing finished viewers get a new sibling version; Verify uses the selected viewer. Original and archive folders are refused.",classes="note",markup=False)
                with Horizontal(classes="path-row"):
                    yield Input(placeholder="New finished viewer folder (not private archive)",id="view")
                    yield Button("Browse",id="browse-view")
                yield Button("Check new output path (read-only)",id="preflight-view")
                with Vertical(id="quick-controls"):
                    yield Static("Prepare verifies and copies the full source into a private working folder beside the output, then loads chats. Allow space for the full source plus output. The working folder is removed after export, discard or normal quit; an interruption can leave it behind.", classes="note", markup=False)
                    with Grid(classes="buttons"):
                        yield Button("Prepare & load chats",id="prepare",variant="primary")
                        yield Button("Discard working copy",id="discard",disabled=True)
                    yield Static("",id="quick-location",markup=False)
                yield Label("Select conversations (labels are private)")
                yield Static("Check only conversations to include. Open the large selection dialog for a longer list.", classes="note", markup=False)
                yield SelectionList(id="chats")
                with Grid(classes="buttons"):
                    yield Button("Select all",id="all")
                    yield Button("Clear selection",id="none")
                    yield Button("Open conversation selector",id="expand-chats")
                yield Checkbox("Include verified media (may identify people)",id="media")
                yield Checkbox("Show owner label",id="owner")
                yield Static("Media and owner identity are opt-in; they may reveal identities.", classes="note", markup=False)
                yield Label("Privacy mode")
                yield Select([("Scoped share","share"),("Private viewer (sensitive details)","private-viewer")],
                             value="share",allow_blank=False,id="mode")
                yield Static("Scoped share: minimal selected data. Private viewer: extra profile, membership and audit details; keep private.", classes="note", markup=False)
                yield Label("Output format")
                yield Select([("HTML","html"),("JSONL","jsonl"),("HTML and JSONL","both")],
                             value="html",allow_blank=False,id="format")
                yield Static("HTML: offline interactive viewer. JSONL: machine-readable messages. Both: create both formats.", classes="note", markup=False)
                with Grid(classes="buttons"):
                    yield Button("Export selected",id="export",variant="primary")
                    yield Button("Verify derivative",id="verify-view")
                yield Static("Export: create the selected derivative. Verify: check integrity, not authorship. Recovery (archival mode): inspect generations without changing them.", classes="note", markup=False)
            with VerticalScroll(id="result-panel"):
                yield Static("Operation results (scroll to review): no operations yet.",id="results",markup=False)
            if troubleshooting:
                yield Static("Troubleshooting on. Report: "+(repr(str(report_path)) if report_path else "unavailable; use startup diagnostics."),id="troubleshoot-note",markup=False)
            yield Static("",id="operation-detail",markup=False)
            yield ProgressBar(total=None,show_percentage=False,show_eta=False,id="operation-progress")
            yield Static("Ready. Quick: choose source and output, then Prepare. Archival: Plan first.",id="status",markup=False)
            yield Footer()

        def on_mount(self):
            tips = {
                "workflow": "Quick removes its private working copy; archival retains a reusable full copy.",
                "inspect": "Read the original record streams and count incomplete reasons; do not scan attachments.",
                "preflight": "Check the current archive or output destination without hashing or writing.",
                "preflight-view": "Check a new finished-output path against the original and selected archive without hashing or writing.",
                "expand-chats": "Open a large conversation picker. Apply confirms selections; Cancel preserves them.",
                "prepare": "Plan, build and verify a private working archive, then load conversations.",
                "discard": "Remove only the working archive created by this session; never delete source or output.",
                "source": "The original, unmodified Signal export folder.",
                "browse-source": "Browse to the original export folder or select its metadata.json/main.jsonl.",
                "archive": "Full source preservation and reusable processing data, not HTML/JSONL. Never share it.",
                "browse-archive": "Choose an existing archive or name a new folder under a selected parent.",
                "best": "Allow marked incomplete results instead of strict refusal.",
                "multithreading": "Parallel hashing, copying and file verification; turn off to compare performance or troubleshoot.",
                "plan": "Inspect and pin the source inventory without writing.",
                "build": "Preserve the exact source and verify a new archive generation.",
                "list": "Verify the archive and load its conversation list.",
                "chats": "Choose which conversations the derivative may contain.",
                "all": "Select all listed conversations.",
                "none": "Deselect all conversations.",
                "view": "New derivative directory for export, existing directory for verification.",
                "browse-view": "Select a derivative folder or name a new one.",
                "detached": "Only for archives whose original source is unavailable or unknown.",
                "media": "Include verified attachments; they can contain identifying information.",
                "owner": "Include the archive owner's display label.",
                "mode": "Choose minimal scoped sharing or sensitive private-viewer metadata.",
                "format": "HTML for offline browsing; JSONL for processing; both for both.",
                "export": "Create a verified scoped derivative in a new directory.",
                "verify-archive": "Check the private archive's integrity and completeness.",
                "verify-view": "Check the derivative's file inventory, hashes and scope.",
                "recover": "Inspect archive generations without promoting, deleting or modifying them.",
            }
            for ident, tip in tips.items():
                self.query_one("#"+ident).tooltip = tip
            self.update_workflow()
            self.set_interval(0.5,self.refresh_progress)
            trace("builder-ready")
            trace(f"terminal={self.size.width}x{self.size.height}")

        def refresh_progress(self):
            # The idle timer must not query the main screen during a modal.
            if not self.busy or self.operation_started is None:
                return
            detail=self.query_one("#operation-detail",Static)
            bar=self.query_one("#operation-progress",ProgressBar)
            detail.display=bar.display=True
            now=monotonic()
            seconds=int(now-self.operation_started)
            if self.activity_counters is not None and self.activity_started is not None:
                self.activity_text=" | "+activity_description(self.activity_counters,now-self.activity_started)
            detail.update(Text(f"{self.operation_name} {self.operation_step} | {PHASES[self.operation_phase]} | {seconds//60}:{seconds%60:02d} elapsed"+self.activity_text))
            if seconds>=self.last_heartbeat+15:
                self.last_heartbeat=seconds
                trace(f"heartbeat={self.operation_phase} elapsed={seconds}s")

        def progress(self,event):
            if event in PHASES:
                self.operation_phase=event
                self.activity_text=""
                self.activity_counters=None
                self.activity_started=None
                trace("phase="+event)
                self.status("Progress: "+event)
                self.refresh_progress()
            elif event.startswith("diagnostic:") and event[11:] in FAILURES:
                self.last_failure=event[11:]
                trace("failure="+self.last_failure)
            else:
                counters=parse_activity(event)
                if counters is not None:
                    phase,done,total,files,file_total=counters
                    if self.activity_counters is None or self.activity_counters[0]!=phase or done<self.activity_counters[1]:
                        self.activity_started=monotonic()
                    self.activity_counters=counters
                    self.operation_phase=phase
                    trace("activity="+phase+f" bytes={done} total_bytes={total} files={files} total_files={file_total}")
                    self.refresh_progress()

        def failure(self,error):
            self.last_failure=failure_code(error)
            trace("failure="+self.last_failure)

        def explain_failure(self,default):
            return default+(" "+FAILURES[self.last_failure] if self.last_failure else "")

        def remember_result(self,command,code,result,failure=None):
            lines=result_lines(command,code,result,failure)
            self.result_history.insert(0,"\n".join(lines))
            del self.result_history[16:]
            self.query_one("#results",Static).update(Text("Operation results (latest first; scroll to review)\n\n"+"\n\n".join(self.result_history)))
            for line in lines:
                trace("result="+line)

        async def execute_cli(self,args,selection=None):
            self.last_failure=None
            args=list(args)
            enabled=self.checked("multithreading") and workers>1
            args.extend(["-mt",str(workers)])
            if not enabled:
                args.append("--no-multithreading")
            trace("command="+args[0])
            trace("multithreading="+("on" if enabled else "off"))
            trace("io-workers="+str(workers if enabled else 1))
            self.progress("launch-command")
            code,result=await run_cli(args,self.progress,selection)
            trace("exit="+str(code))
            if (code not in {0,3} or result is None) and self.last_failure is None:
                self.last_failure="unexpected-error"
                trace("failure="+self.last_failure)
            self.remember_result(args[0],code,result,self.last_failure)
            return code,result

        def update_workflow(self):
            quick=self.workflow=="quick"
            active=self.quick_workspace is not None
            self.query_one("#quick-controls").display=quick
            self.query_one("#archival-controls").display=not quick
            self.query_one("#workflow",Select).disabled=active
            self.query_one("#prepare",Button).disabled=active
            self.query_one("#discard",Button).disabled=not active
            for ident in ("source","view","browse-source","browse-view"):
                self.query_one("#"+ident).disabled=active
            self.query_one("#quick-location",Static).update(
                Text("Private working folder: "+repr(str(self.quick_workspace.path))) if active else "")

        def on_select_changed(self,event:Select.Changed):
            if event.select.id!="workflow" or event.value not in {"quick","archive"} or event.value==self.workflow:
                return
            if self.busy or self.quick_workspace is not None:
                self.query_one("#workflow",Select).value=self.workflow
                return
            self.workflow=event.value
            trace("workflow="+self.workflow)
            self.plan=None
            self.listing=None
            self.query_one("#chats",SelectionList).clear_options()
            self.update_workflow()
            self.status("Quick: choose source and output, then Prepare." if self.workflow=="quick" else "Archival: choose a private archive; Plan before building.")

        def status(self,message):
            self.status_message=message
            self.query_one("#status",Static).update(message)

        def path(self,name):
            return _path(self.query_one("#"+name,Input).value)

        def checked(self,name):
            return self.query_one("#"+name,Checkbox).value

        def action_quit(self):
            if self.busy:
                self.status("An operation is running; ordinary quit is disabled until it finishes.")
            elif self.quick_workspace is not None:
                self.start_operation("quit",None,None)
            else:
                self.exit()

        def start_operation(self,action,args,state,selection=None):
            self.busy=True
            self.last_failure=None
            self.operation_started=monotonic()
            self.last_heartbeat=0
            self.operation_name=action
            self.operation_step=""
            self.activity_text=""
            self.activity_counters=None
            self.activity_started=None
            self.operation_phase="launch-command"
            trace("operation="+action)
            self.refresh_progress()
            self.query_one("#form").disabled=True
            self.status("Running "+action+" ...")
            self.run_worker(self.perform(action,args,state,selection),exclusive=True,exit_on_error=False)

        def on_button_pressed(self,event:Button.Pressed):
            if self.busy:
                return
            action=event.button.id
            if action in {"inspect","preflight","preflight-view"}:
                try:
                    args=["inspect" if action=="inspect" else "preflight","-i",self.path("source")]
                    if action!="inspect":
                        check_archive=action=="preflight" and self.workflow=="archive"
                        args+=["-o",self.path("archive" if check_archive else "view")]
                        if check_archive:
                            args.append("--archive")
                        elif self.workflow=="archive" and self.query_one("#archive",Input).value.strip():
                            args.extend(["--archive-path",self.path("archive")])
                except ValueError as error:
                    self.failure(error)
                    self.remember_result(action,1,None,self.last_failure)
                    self.status(str(error))
                    return
                self.start_operation(action,args,None)
                return
            if action=="prepare":
                if self.workflow!="quick" or self.quick_workspace is not None:
                    return
                try:
                    paths=(self.path("source"),self.path("view"))
                except ValueError as error:
                    self.failure(error)
                    self.remember_result(action,1,None,self.last_failure)
                    self.status(str(error))
                    return
                self.start_operation("prepare",None,paths)
                return
            if action=="discard":
                if self.workflow=="quick" and self.quick_workspace is not None:
                    self.start_operation("discard",None,None)
                return
            if action in {"browse-source","browse-archive","browse-view"}:
                name=action.removeprefix("browse-")
                field=self.query_one("#"+name,Input)
                def selected(path):
                    if path is not None:
                        field.value=path
                initial=field.value
                if not initial.strip() and name!="source":
                    source=self.query_one("#source",Input).value
                    if source.strip():
                        try:
                            initial=str(Path(_path(source)).parent)
                        except (OSError, ValueError, RuntimeError):
                            pass
                self.push_screen(PathPicker(initial,name),selected)
                return
            chats=self.query_one("#chats",SelectionList)
            if action=="expand-chats":
                if not chats.option_count:
                    self.status("Load conversations before opening the selector.")
                    return
                selected=set(chats.selected)
                options=[(option.prompt,option.value,option.value in selected)
                         for option in (chats.get_option_at_index(i) for i in range(chats.option_count))]
                def apply(values):
                    if values is not None:
                        chats.deselect_all()
                        for value in values:
                            chats.select(value)
                        self.status(f"{len(values):,} of {chats.option_count:,} conversations selected.")
                self.push_screen(ConversationPicker(options),apply)
                return
            if action=="all":
                chats.select_all()
                return
            if action=="none":
                chats.deselect_all()
                return
            try:
                selection=None
                best=["--best-effort"] if self.checked("best") else []
                archive=None
                if action!="verify-view":
                    if self.workflow=="quick":
                        if action!="export" or self.quick_workspace is None:
                            raise ValueError("Prepare and load conversations first.")
                        if self.quick_paths!=(self.path("source"),self.path("view")):
                            raise ValueError("Discard the working archive before changing paths.")
                        archive=str(self.quick_workspace.archive)
                    else:
                        archive=self.path("archive")
                if action in {"plan","build"}:
                    source=self.path("source")
                    paths=(source,archive)
                    if action=="plan":
                        self.plan=None
                        args=["plan","-i",source,"-o",archive]
                        state=paths
                    else:
                        if self.plan is None or self.plan[:2]!=paths:
                            raise ValueError("Plan these exact source and archive paths first.")
                        if self.plan[3] and not best:
                            raise ValueError("Plan is incomplete; explicitly enable best effort or correct the source.")
                        self.listing=None
                        chats.clear_options()
                        args=["build","-i",source,"-o",archive,"--expect-source-sha256",self.plan[2],"--progress",*best]
                        state=paths
                elif action=="list":
                    self.listing=None
                    chats.clear_options()
                    args=["list","-i",archive,"--labels"]
                    state=archive
                elif action=="export":
                    view=self.path("view")
                    if self.listing is None or self.listing[0]!=archive:
                        raise ValueError("Load conversations from this archive first.")
                    if self.listing[2] and not best:
                        raise ValueError("Archive is incomplete; explicit best effort is required.")
                    if not chats.selected:
                        raise ValueError("Select at least one conversation.")
                    args=["export","-i",archive,"-o",view,"--expect-manifest-sha256",self.listing[1],
                          "--format",str(self.query_one("#format",Select).value),
                          "--mode",str(self.query_one("#mode",Select).value),"--progress",*best]
                    if len(chats.selected)==chats.option_count:
                        args.append("--all-chats")
                    else:
                        args.append("--chat-stdin")
                        selection=list(chats.selected)
                    source=self.query_one("#source",Input).value
                    original=self.quick_paths[0] if self.workflow=="quick" else self.built_sources.get(archive)
                    if original is not None and source.strip() and _path(source)!=original:
                        raise ValueError("Keep the original source path used for this build.")
                    if original is not None or source.strip():
                        if self.workflow=="archive" and self.checked("detached"):
                            raise ValueError("Do not select detached mode when the original source is known.")
                        args.extend(["--original-source",original or _path(source)])
                    elif self.checked("detached"):
                        args.append("--detached-source")
                    else:
                        raise ValueError("Supply the original export path or explicitly select detached mode.")
                    if self.checked("media"):
                        args.append("--include-media")
                    if self.checked("owner"):
                        args.append("--show-owner")
                    self.last_export=None
                    state=view
                elif action=="verify-archive":
                    args=["verify","-i",archive,"--kind","archive"]
                    if self.listing and self.listing[0]==archive:
                        args.extend(["--expect-manifest-sha256",self.listing[1]])
                    state=None
                elif action=="verify-view":
                    view=self.path("view")
                    args=["verify","-i",view,"--kind","derivative"]
                    if self.last_export and self.last_export[0]==view:
                        args.extend(["--expect-manifest-sha256",self.last_export[1]])
                    state=None
                elif action=="recover":
                    args=["recover","-i",archive]
                    state=None
                else:
                    return
            except ValueError as error:
                self.failure(error)
                self.remember_result(action,1,None,self.last_failure)
                self.status(str(error))
                return
            self.start_operation(action,args,state,selection)

        def load_listing(self,result,archive,code):
            options=[(Text(f'{_local_label(item.get("label","Unknown"))} ({item["message_count"]} messages) '
                           f'[{_local_label(item["id"].rsplit(":",1)[-1])}]'),item["id"],False)
                     for item in result["conversations"]]
            self.query_one("#chats",SelectionList).add_options(options)
            self.listing=(archive,result["manifest_sha256"],code==3)
            if not options:
                self.status("No interpreted conversations available. See Results; raw preservation does not imply readable messages.")
                return
            self.status(f"Loaded {len(options)} conversations. Select explicitly."
                        +(" Archive is incomplete." if code==3 else ""))

        async def cleanup_quick(self):
            if self.quick_workspace is None:
                return True
            self.listing=None
            self.query_one("#chats",SelectionList).clear_options()
            self.progress("cleanup-workspace")
            try:
                await asyncio.to_thread(self.quick_workspace.remove)
            except (OSError, ValueError, RuntimeError) as error:
                self.failure(error)
                self.remember_result("cleanup",1,None,self.last_failure)
                self.status(self.explain_failure("Working copy cleanup refused or failed. Private files may remain at the displayed location."))
                return False
            self.quick_workspace=None
            self.quick_paths=None
            self.remember_result("cleanup",0,None)
            return True

        async def prepare_quick(self,paths):
            self.listing=None
            self.query_one("#chats",SelectionList).clear_options()
            source,view=map(Path,paths)
            best=["--best-effort"] if self.checked("best") else []
            self.operation_step="(step 1/3: plan)"
            self.progress("prepare-workspace")
            self.quick_workspace=await asyncio.to_thread(_prepare_workspace,source,view)
            self.quick_paths=paths
            self.update_workflow()
            archive=str(self.quick_workspace.archive)
            code,result=await self.execute_cli(["plan","-i",str(source),"-o",archive])
            if result is None or code not in {0,3} or (code==3 and not best):
                raise ValueError("Plan refused or incomplete; review source and best-effort option.")
            profile=result.get("source_profile") or {}
            if profile.get("supported") is False and not (best and profile.get("recoverable") is True):
                raise ValueError("Unsupported source profile; Quick cannot produce interpreted conversations.")
            self.operation_step="(step 2/3: build)"
            code,built=await self.execute_cli(["build","-i",str(source),"-o",archive,
                                     "--expect-source-sha256",result["source_sha256"],"--progress",*best])
            if built is None or code not in {0,3} or built.get("status") not in {"valid-complete","valid-incomplete"}:
                raise ValueError("Working archive build refused; review source, space and best-effort option.")
            self.operation_step="(step 3/3: load chats)"
            code,listed=await self.execute_cli(["list","-i",archive,"--labels",
                                      "--expect-manifest-sha256",built["manifest_sha256"]])
            if listed is None or code not in {0,3}:
                raise ValueError("Working archive failed conversation loading.")
            self.load_listing(listed,archive,code)

        async def perform(self,action,args,state,selection=None):
            try:
                if action=="prepare":
                    try:
                        await self.prepare_quick(state)
                    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as error:
                        if self.last_failure is None:
                            self.failure(error)
                        if await self.cleanup_quick():
                            self.remember_result("prepare",3 if self.last_failure=="incomplete" else 1,None,self.last_failure)
                            self.status(self.explain_failure("Prepare refused or failed. No output published."))
                    return
                if action in {"discard","quit"}:
                    if await self.cleanup_quick():
                        self.status("Working copy removed. Original and output were not changed.")
                        if action=="quit":
                            self.exit()
                    return
                adjusted_archive=False
                if action=="plan":
                    resolved=await asyncio.to_thread(_plan_archive_path,*state)
                    if resolved!=state[1]:
                        adjusted_archive=True
                        state=(state[0],resolved)
                        args=["plan","-i",state[0],"-o",resolved]
                code,result=await self.execute_cli(args,selection)
                if code not in {0,3} or result is None:
                    self.status(self.explain_failure("Operation refused or failed. Exit "+str(code)+"."))
                    return
                if result.get("status")=="refused-incomplete":
                    self.status("Strict build refused incomplete records or media; see Results. No generation published.")
                    return
                if action=="inspect":
                    self.status("Inspection complete; see Results for counts and reasons. No media hashed.")
                elif action in {"preflight","preflight-view"}:
                    if result.get("output_adjusted"):
                        self.status("Output folder accepted. Export will choose a new child or sibling; no files written.")
                    else:
                        self.status("New finished-output path passed; no files written." if action=="preflight-view" else
                                    "Working destination preflight passed; no files written.")
                elif action=="plan":
                    if adjusted_archive:
                        self.query_one("#archive",Input).value=state[1]
                        self.listing=None
                        self.query_one("#chats",SelectionList).clear_options()
                    self.plan=(*state,result["source_sha256"],code==3)
                    self.status(("Prior archive retained; new archive path shown above. " if adjusted_archive else "")
                                + f'Plan ready: {result["files"]} files, {result["bytes"]} bytes. '
                                +("Incomplete interpretation; enable Best effort before Build." if code==3 else "No writes; review then Build."))
                elif action=="list":
                    self.load_listing(result,state,code)
                elif action=="recover":
                    candidates=result["candidates"]
                    invalid=sum(row["status"]=="invalid" for row in candidates)
                    self.status(f"Recovery inspection: {len(candidates)} candidates, {invalid} invalid. No changes made.")
                else:
                    if action=="export":
                        published=result["output_path"]
                        self.last_export=(published,result["manifest_sha256"])
                        if self.workflow=="quick":
                            removed=await self.cleanup_quick()
                            self.query_one("#view",Input).value=published
                            self.status(("INCOMPLETE: " if code==3 else "Verified: ")+"export. Actual output path shown above. "+
                                        ("Working copy removed." if removed else "Cleanup failed; private files remain at the displayed location."))
                            return
                        self.query_one("#view",Input).value=published
                        self.status(("INCOMPLETE: " if code==3 else "Verified: ")+"export. Actual output path shown above.")
                        return
                    if action=="build":
                        self.built_sources[state[1]]=state[0]
                        self.plan=None
                    self.status(("INCOMPLETE: " if code==3 else "Verified: ")+action+
                                (". Load conversations next." if action=="build" else "."))
            except (OSError,ValueError,KeyError,TypeError,RuntimeError) as error:
                self.failure(error)
                self.remember_result(action,1,None,self.last_failure)
                self.status(self.explain_failure("Operation failed."))
            finally:
                trace("operation-finished="+action)
                self.busy=False
                self.query_one("#operation-detail",Static).display=False
                self.query_one("#operation-progress",ProgressBar).display=False
                self.query_one("#form").disabled=False
                self.update_workflow()

    return Builder()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version=APP_VERSION)
    parser.add_argument("-troubleshoot","--troubleshoot",action="store_true",
                        help="Save a private, non-sensitive diagnostic report in the local environment")
    parser.add_argument("-mt","--workers",type=parse_workers,default=DEFAULT_WORKERS,metavar="N",
                        help="Maximum I/O workers, 1-256 (default 8; 1 is serial)")
    args=parser.parse_args()
    report_path=None
    report_failed=False
    stream=None
    with ExitStack() as resources:
        if args.troubleshoot:
            try:
                if sys.prefix==sys.base_prefix:
                    raise ValueError("local initialized environment required")
                with SecureRoot(Path(sys.prefix)) as parent:
                    _reject_source_ancestors(parent)
                    directory=resources.enter_context(PrivateDirectory.create(parent,"seb-diagnostics-"+uuid4().hex))
                stream=resources.enter_context(directory.create_file("report.log"))
                report_path=directory.path/"report.log"
            except (OSError,ValueError,RuntimeError):
                resources.close()
                stream=None
                print("Diagnostic report could not be created in the local environment.",file=sys.stderr)
        def trace(event):
            nonlocal report_failed
            if stream is not None and not report_failed:
                try:
                    stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")
                    stream.write((stamp+" "+event+"\n").encode("utf-8"))
                    stream.flush()
                except OSError:
                    report_failed=True
        if args.troubleshoot:
            trace("application="+APP_VERSION)
            trace("configured-io-workers="+str(args.workers))
            trace(f"python={sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} platform={sys.platform}")
        try:
            app=create_app(trace=trace,report_path=report_path,troubleshooting=args.troubleshoot,workers=args.workers)
        except ModuleNotFoundError as error:
            if error.name not in {"textual","rich"}:
                raise
            trace("builder-import-failed")
            print("Optional terminal builder not installed. Run python init_env.py (without --cli-only) in a fresh environment.",file=sys.stderr)
            return 2
        try:
            app.run()
            code=getattr(app,"return_code",None) or 0
            trace("builder-exit="+str(code))
        finally:
            trace("session-ended")
            if report_path is not None:
                try:
                    resources.close()
                except (OSError,ValueError,RuntimeError):
                    report_failed=True
                print("Diagnostic report"+(" (may be incomplete)" if report_failed else "")+": "+str(report_path))
    return code


if __name__=="__main__":
    raise SystemExit(main())
