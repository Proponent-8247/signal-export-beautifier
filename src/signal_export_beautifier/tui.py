"""Optional local Textual builder over the verified, noninteractive CLI."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import unicodedata

from .canonical import SourceChangedError
from .pathrules import portable_component
from .securefs import SecureRoot
from .version import APP_VERSION

PHASES={
    "inventory-frozen","previous-verified","candidate-created","objects-copied",
    "records-indexed","records-written","source-reconciled","manifest-written",
    "candidate-verified","pointer-staged","source-verified","projection-planned",
    "derivative-staged","derivative-verified","reused-verified",
}


def _local_label(value, limit=120):
    # Presentation only; preserve original label bytes in the private archive.
    return "".join(c if c.isprintable() and unicodedata.category(c)!="Cf" else " "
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


async def run_cli(args, progress, selection=None):
    """Use the installed CLI, no shell, no raw output in terminal diagnostics."""
    process=await asyncio.create_subprocess_exec(sys.executable,"-I","-m",
        "signal_export_beautifier",*args,stdin=asyncio.subprocess.PIPE if selection is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
        env={**os.environ,"PYTHONUTF8":"1"})

    async def read_progress():
        while line:=await process.stderr.readline():
            text=line.decode("utf-8","replace").strip()
            if text.startswith("Progress: ") and text[10:] in PHASES:
                progress(text[10:])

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

    try:
        output,_,_=await asyncio.gather(process.stdout.read(),read_progress(),send_selection())
        code=await process.wait()
        return code,json.loads(output) if output.strip() else None
    finally:
        if process.returncode is None:
            process.terminate()
            await process.wait()


def create_app():
    # Keep the CLI and all core imports usable without the optional packages.
    from rich.text import Text
    from textual.app import App, ComposeResult
    from textual.containers import Grid, Horizontal, VerticalScroll
    from textual.screen import ModalScreen
    from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, OptionList, Select, SelectionList, Static
    from textual.widgets.option_list import Option

    class PathPicker(ModalScreen):
        BINDINGS = [("escape", "cancel", "Cancel")]
        CSS = """
        PathPicker { align: center middle; }
        #picker-dialog { width: 94%; height: 92%; padding: 0 1;
                         border: solid $accent; background: $surface; }
        #picker-location { height: auto; }
        #picker-entries { height: 1fr; min-height: 4; }
        #picker-error { height: auto; min-height: 1; color: $warning; }
        .picker-note { height: auto; color: $text-muted; }
        .picker-buttons { height: auto; }
        .picker-buttons Button { width: 1fr; min-width: 0; margin: 0 1 0 0; }
        """
        def __init__(self, initial, source):
            super().__init__()
            self.initial = initial
            self.source = source
            self.current = None
            self.choices = {}
            self.revision = 0
            self.loading = False
            self.closing = False
            self.navigation_worker = None

        def compose(self) -> ComposeResult:
            with VerticalScroll(id="picker-dialog"):
                yield Label("Choose original export" if self.source else "Choose archive or output folder")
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
                    yield Static("Use folder: select current folder. Use new name: choose a new child path (no writes yet).", classes="picker-note", markup=False)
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
            self.query_one("#picker-cancel", Button).focus()
            self.navigation_worker = self.run_worker(
                self.navigation(operation, *args), group="picker", exit_on_error=False)

        async def navigation(self, operation, *args):
            try:
                await operation(*args)
            except (OSError, ValueError, RuntimeError):
                self.show_error("Cannot browse this location safely. Choose another local folder.")
            finally:
                if not self.closing:
                    self.set_loading(False)
                    self.query_one("#picker-entries", OptionList).focus()

        async def open_folder(self, path):
            self.show_error("Reading folder names ...")
            try:
                entries = await asyncio.to_thread(_picker_directory, path, self.source)
            except (OSError, ValueError, SourceChangedError):
                self.show_error("Cannot browse this folder safely. Choose another local folder.")
                return False
            self.show_entries(path, entries)
            self.show_error("")
            return True

        async def open_roots(self):
            roots = await asyncio.to_thread(_picker_roots)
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
            try:
                if self.initial.strip():
                    path = Path(_path(self.initial))
                    if await self.open_folder(path):
                        return
                    if path != path.parent and await self.open_folder(path.parent):
                        if not self.source:
                            self.query_one("#picker-name", Input).value = path.name
                        return
                if await self.open_folder(Path.home()):
                    return
            except (OSError, ValueError, RuntimeError):
                pass
            await self.open_roots()

        def action_cancel(self):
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
                self.closing = True
                self.dismiss(str(path.parent))
            else:
                self.navigate(self.open_folder, path)

        async def open_home(self):
            await self.open_folder(Path.home())

        async def choose_new(self, parent, name):
            try:
                path = await asyncio.to_thread(_picker_new_path, parent, name)
            except (OSError, ValueError, SourceChangedError):
                self.show_error("Enter an unused, valid single folder name in a suitable parent.")
            else:
                self.closing = True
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
                self.closing = True
                self.dismiss(str(self.current))
            elif action == "picker-new" and self.current is not None and not self.source:
                self.navigate(self.choose_new, self.current, self.query_one("#picker-name", Input).value)

    class Builder(App):
        TITLE="Signal Export Beautifier"
        SUB_TITLE=APP_VERSION
        ENABLE_COMMAND_PALETTE=False
        BINDINGS=[("ctrl+q","quit","Quit")]
        CSS="""
        Screen { layout: vertical; }
        #form { height: 1fr; padding: 0 1; }
        .buttons { height: auto; grid-size: 2; grid-columns: 1fr 1fr; grid-rows: 3; grid-gutter: 0 1; }
        .buttons Button { width: 1fr; min-width: 0; margin: 0; }
        Button { min-width: 14; }
        .path-row { height: auto; }
        .note { height: auto; color: $text-muted; }
        .path-row Input { width: 1fr; }
        .path-row Button { width: 12; min-width: 0; margin: 0 0 0 1; }
        #chats { height: 9; border: solid $accent; }
        #status { height: auto; min-height: 3; padding: 0 1; border-top: solid $accent; }
        """
        busy=False
        plan=None
        listing=None
        last_export=None

        def __init__(self):
            super().__init__()
            self.built_sources={}

        def compose(self) -> ComposeResult:
            yield Header()
            with VerticalScroll(id="form"):
                yield Label("1. Original export")
                yield Static("Select the untouched Signal export containing metadata.json and main.jsonl. Browse avoids pasting paths.", classes="note", markup=False)
                with Horizontal(classes="path-row"):
                    yield Input(placeholder="Existing original export directory",id="source")
                    yield Button("Browse",id="browse-source")
                yield Label("Private archive (never share)")
                yield Static("Full preservation copy with sensitive raw data. Choose a separate folder or name a new one.", classes="note", markup=False)
                with Horizontal(classes="path-row"):
                    yield Input(placeholder="Private archive directory",id="archive")
                    yield Button("Browse",id="browse-archive")
                yield Checkbox("Best effort: allow explicitly marked incomplete output",id="best")
                yield Static("Leave off for strict completeness. Enable only after reviewing missing or unsupported records.", classes="note", markup=False)
                with Grid(classes="buttons"):
                    yield Button("Plan (read-only)",id="plan")
                    yield Button("Build private archive",id="build",variant="primary")
                    yield Button("Load conversations",id="list")
                yield Static("Plan: inspect without writing. Build: preserve and verify. Load: list conversations from the archive.", classes="note", markup=False)
                yield Label("2. Select conversations explicitly (labels are private)")
                yield Static("Check only conversations to include. Select all or clear the current selection.", classes="note", markup=False)
                yield SelectionList(id="chats")
                with Grid(classes="buttons"):
                    yield Button("Select all",id="all")
                    yield Button("Clear selection",id="none")
                yield Label("3. New derivative destination")
                yield Static("Separate output for selected conversations; review before sharing. New folder for Export; existing folder for Verify derivative.", classes="note", markup=False)
                with Horizontal(classes="path-row"):
                    yield Input(placeholder="New output directory",id="view")
                    yield Button("Browse",id="browse-view")
                yield Checkbox("Original source unavailable or unknown (detached archive)",id="detached")
                yield Checkbox("Include verified media (may identify people)",id="media")
                yield Checkbox("Show owner label",id="owner")
                yield Static("Detached: only if the original location is unknown/unavailable. Media and owner identity are opt-in; they may reveal identities.", classes="note", markup=False)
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
                    yield Button("Verify archive",id="verify-archive")
                    yield Button("Verify derivative",id="verify-view")
                    yield Button("Inspect recovery",id="recover")
                yield Static("Export: create the selected derivative. Verify: check integrity, not authorship. Recovery: inspect generations without changing them.", classes="note", markup=False)
            yield Static("Ready. Plan does not write; Build and Export require explicit actions.",id="status",markup=False)
            yield Footer()

        def on_mount(self):
            tips = {
                "source": "The original, unmodified Signal export folder.",
                "browse-source": "Browse to the original export folder or select its metadata.json/main.jsonl.",
                "archive": "The private preservation archive; keep it separate and never share it.",
                "browse-archive": "Choose an existing archive or name a new folder under a selected parent.",
                "best": "Allow marked incomplete results instead of strict refusal.",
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
            else:
                self.exit()

        def on_button_pressed(self,event:Button.Pressed):
            if self.busy:
                return
            action=event.button.id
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
                self.push_screen(PathPicker(initial,name=="source"),selected)
                return
            chats=self.query_one("#chats",SelectionList)
            if action=="all":
                chats.select_all()
                return
            if action=="none":
                chats.deselect_all()
                return
            try:
                selection=None
                best=["--best-effort"] if self.checked("best") else []
                archive=self.path("archive") if action!="verify-view" else None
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
                    original=self.built_sources.get(archive)
                    if original is not None and source.strip() and _path(source)!=original:
                        raise ValueError("Keep the original source path used for this build.")
                    if original is not None or source.strip():
                        if self.checked("detached"):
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
                    args=["verify","-i",archive]
                    if self.listing and self.listing[0]==archive:
                        args.extend(["--expect-manifest-sha256",self.listing[1]])
                    state=None
                elif action=="verify-view":
                    view=self.path("view")
                    args=["verify","-i",view]
                    if self.last_export and self.last_export[0]==view:
                        args.extend(["--expect-manifest-sha256",self.last_export[1]])
                    state=None
                elif action=="recover":
                    args=["recover","-i",archive]
                    state=None
                else:
                    return
            except ValueError as error:
                self.status(str(error))
                return
            self.busy=True
            self.query_one("#form").disabled=True
            self.status("Running "+action+" ...")
            self.run_worker(self.perform(action,args,state,selection),exclusive=True,exit_on_error=False)

        async def perform(self,action,args,state,selection=None):
            try:
                code,result=await run_cli(args,lambda phase:self.status("Progress: "+phase),selection)
                if code not in {0,3} or result is None:
                    self.status("Operation refused or failed. Check paths, permissions, selection and integrity. Exit "+str(code)+".")
                    return
                if action=="plan":
                    self.plan=(*state,result["source_sha256"],code==3)
                    self.status(f'Plan ready: {result["files"]} files, {result["bytes"]} bytes. '
                                +("Incomplete interpretation; best effort required." if code==3 else "No writes; review then Build."))
                elif action=="list":
                    self.listing=(state,result["manifest_sha256"],code==3)
                    options=[(Text(f'{_local_label(item.get("label","Unknown"))} ({item["message_count"]} messages) '
                                   f'[{_local_label(item["id"].rsplit(":",1)[-1])}]'),item["id"],False)
                             for item in result["conversations"]]
                    self.query_one("#chats",SelectionList).add_options(options)
                    self.status(f"Loaded {len(options)} conversations. Select explicitly."
                                +(" Archive is incomplete." if code==3 else ""))
                elif action=="recover":
                    candidates=result["candidates"]
                    invalid=sum(row["status"]=="invalid" for row in candidates)
                    self.status(f"Recovery inspection: {len(candidates)} candidates, {invalid} invalid. No changes made.")
                else:
                    if action=="export":
                        self.last_export=(state,result["manifest_sha256"])
                    if action=="build":
                        self.built_sources[state[1]]=state[0]
                        self.plan=None
                    self.status(("INCOMPLETE: " if code==3 else "Verified: ")+action+
                                (". Load conversations next." if action=="build" else "."))
            except (OSError,ValueError,KeyError,TypeError,RuntimeError):
                self.status("Operation failed. No raw diagnostics displayed; use the local CLI to inspect status.")
            finally:
                self.busy=False
                self.query_one("#form").disabled=False

    return Builder()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version=APP_VERSION)
    parser.parse_args()
    try:
        app=create_app()
    except ModuleNotFoundError as error:
        if error.name not in {"textual","rich"}:
            raise
        print("Optional terminal builder not installed. Run python init_env.py (without --cli-only) in a fresh environment.",file=sys.stderr)
        return 2
    app.run()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
