"""Installed optional builder acceptance; no real private data."""
import asyncio
import io
from hashlib import sha256
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import threading
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from textual.widgets import Button, Checkbox, Input, OptionList, ProgressBar, Select, SelectionList, Static

from signal_export_beautifier.tui import create_app, _local_label, _picker_directory, _picker_existing_folder, main as tui_main, run_cli
from signal_export_beautifier.securefs import SecureRoot
from signal_export_beautifier.pathrules import UnsafePathError
from signal_export_beautifier.generation import build_archive, verify_current
from signal_export_beautifier.manifest import wire
from signal_export_beautifier.verify_derivative import verify_derivative


def fixture(source, *, unknown=False):
    source.mkdir()
    (source/"metadata.json").write_bytes(b'{"version":1}\n')
    rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
          {"recipient":{"id":"2","contact":{"profileGivenName":"[bold]Alpha\u001b[31m"}}},
          {"recipient":{"id":"3","contact":{"profileGivenName":"Beta"}}},
          {"chat":{"id":"10","recipientId":"2"}},
          {"chat":{"id":"20","recipientId":"3"}},
          {"chatItem":{"chatId":"10","authorId":"1","dateSent":"1700000000001","outgoing":{},
                       "standardMessage":{"text":{"body":"selected synthetic body"}}}},
          {"chatItem":{"chatId":"20","authorId":"3","dateSent":"1700000000002","incoming":{},
                       "standardMessage":{"text":{"body":"UNSELECTED_CANARY"}}}}]
    if unknown:
        rows.append({"future":{"value":"UNKNOWN_CANARY"}})
    (source/"main.jsonl").write_bytes(b"".join(json.dumps(row,separators=(",",":")).encode()+b"\n" for row in rows))


class BuilderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.source=self.base/"original source"
        self.archive=self.base/"private archive"
        self.view=self.base/"new view"

    def set_paths(self,app):
        for name,path in (("source",self.source),("archive",self.archive),("view",self.view)):
            app.query_one("#"+name,Input).value=str(path)

    async def press(self,app,pilot,name):
        app.screen.query_one("#"+name,Button).focus()
        await pilot.press("enter")
        await pilot.pause()
        await asyncio.wait_for(app.workers.wait_for_complete(),timeout=60)
        # Textual Button ignores keyboard presses during its 0.2s active effect.
        await pilot.pause(0.25)

    async def open_picker(self, app, pilot, field):
        button=app.query_one("#browse-"+field, Button)
        button.focus()
        await pilot.pause()
        self.assertIs(app.focused,button)
        await pilot.press("enter")
        for _ in range(640):
            await pilot.pause(0.05)
            if getattr(app.screen, "current", None) is not None and not app.screen.loading:
                return app.screen
        self.fail(f"Picker did not open a local folder: screen={type(app.screen).__name__}, "
                  f"loading={getattr(app.screen, 'loading', None)}, focused={getattr(app.focused, 'id', None)}, "
                  f"worker={getattr(getattr(app.screen, 'navigation_worker', None), 'state', None)}")

    async def pick_entry(self, app, pilot, path):
        screen=app.screen
        options=screen.query_one("#picker-entries", OptionList)
        index=next(i for i, (_, child) in enumerate(screen.choices.values()) if child==path)
        options.highlighted=index
        options.focus()
        await pilot.press("enter")
        for _ in range(100):
            await pilot.pause(0.05)
            if app.screen is not screen or (screen.current==path and not screen.loading):
                return
        self.fail("Picker entry was not selected")

    async def test_picker_end_to_end_without_clipboard(self):
        fixture(self.source)
        app=create_app()
        async with app.run_test(size=(110,45)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            for ident in ("source","browse-source","archive","best","plan","build","list",
                          "chats","all","none","view","detached","media","owner","mode","format",
                          "export","verify-archive","verify-view","recover"):
                self.assertTrue(app.query_one("#"+ident).tooltip, ident)
            self.assertGreaterEqual(len(app.query(".note")),7)
            app.query_one("#source", Input).value=str(self.base)
            await self.open_picker(app,pilot,"source")
            await self.pick_entry(app,pilot,self.source)
            await self.pick_entry(app,pilot,self.source/"main.jsonl")
            self.assertEqual(app.query_one("#source", Input).value,str(self.source))
            app.query_one("#archive", Input).value=str(self.base)
            picker=await self.open_picker(app,pilot,"archive")
            self.assertNotIn(self.source/"main.jsonl",[p for _,p in picker.choices.values()])
            name=picker.query_one("#picker-name",Input)
            name.value="../escape"
            await self.press(app,pilot,"picker-new")
            self.assertIs(app.screen,picker)
            name.value=self.source.name.upper()
            await self.press(app,pilot,"picker-new")
            self.assertIs(app.screen,picker)
            await pilot.press("escape")
            await pilot.pause()
            self.assertEqual(app.query_one("#archive",Input).value,str(self.base))
            picker=await self.open_picker(app,pilot,"archive")
            picker.query_one("#picker-name",Input).value=self.archive.name
            await self.press(app,pilot,"picker-new")
            self.assertEqual(app.query_one("#archive",Input).value,str(self.archive))
            # Empty view starts at the original source's parent.
            picker=await self.open_picker(app,pilot,"view")
            self.assertEqual(picker.current,self.base)
            picker.query_one("#picker-name",Input).value=self.view.name
            await self.press(app,pilot,"picker-new")
            self.assertEqual(app.query_one("#view",Input).value,str(self.view))
            self.assertFalse(self.archive.exists())
            self.assertFalse(self.view.exists())
            await self.press(app,pilot,"build")
            self.assertFalse(self.archive.exists())
            await self.press(app,pilot,"plan")
            self.assertIsNotNone(app.plan)
            await self.press(app,pilot,"build")
            self.assertEqual(verify_current(self.archive).status,"valid-complete")
            await self.press(app,pilot,"list")
            await self.press(app,pilot,"all")
            await self.press(app,pilot,"export")
            self.assertEqual(verify_derivative(self.view).status,"valid-complete")
            # Reopen an existing output using the folder choice and verify.
            picker=await self.open_picker(app,pilot,"view")
            self.assertEqual(picker.current,self.view)
            await self.press(app,pilot,"picker-use")
            await self.press(app,pilot,"verify-view")
            self.assertIn("Verified: verify-view",app.status_message)

    async def test_plan_replaces_incompatible_archive_path_not_data(self):
        fixture(self.source)
        generation,_=build_archive(self.source,self.archive)
        pointer_path=self.archive/"CURRENT"
        manifest_path=self.archive/"generations"/generation/"manifest.json"
        manifest=json.loads(manifest_path.read_bytes())
        manifest["application"]="v0.0.0"
        old_manifest=wire(manifest)
        manifest_path.write_bytes(old_manifest)
        pointer=json.loads(pointer_path.read_bytes())
        pointer["manifest_sha256"]=sha256(old_manifest).hexdigest()
        old_pointer=wire(pointer)
        pointer_path.write_bytes(old_pointer)
        # A new export may have changed records and missing local metadata.
        (self.source/"metadata.json").write_bytes(b'{}')
        main=self.source/"main.jsonl"
        main.write_bytes(main.read_bytes().replace(b"selected synthetic body",b"new synthetic body"))
        app=create_app()
        async with app.run_test(size=(110,45)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            self.set_paths(app)
            await self.press(app,pilot,"plan")
            fresh=Path(app.query_one("#archive",Input).value)
            self.assertNotEqual(fresh,self.archive)
            self.assertEqual(fresh.parent,self.archive.parent)
            self.assertFalse(fresh.exists())
            self.assertEqual(app.plan[1],str(fresh))
            self.assertIn("Prior archive retained",app.status_message)
            await self.press(app,pilot,"build")
            self.assertFalse(fresh.exists())
            app.query_one("#best",Checkbox).value=True
            await self.press(app,pilot,"build")
            self.assertEqual(verify_current(fresh).status,"valid-incomplete")
            await self.press(app,pilot,"list")
            await self.press(app,pilot,"all")
            await self.press(app,pilot,"export")
            self.assertEqual(verify_derivative(self.view).status,"valid-incomplete")
        self.assertEqual(pointer_path.read_bytes(),old_pointer)
        self.assertEqual(manifest_path.read_bytes(),old_manifest)

    async def test_role_picker_and_failed_output_keep_selection(self):
        fixture(self.source)
        build_archive(self.source,self.archive)
        self.view.mkdir()
        unrelated=self.view/"keep.txt"
        unrelated.write_bytes(b"keep")
        app=create_app()
        async with app.run_test(size=(110,45)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            self.set_paths(app)
            # A finished-output picker must not accept an archive root.
            app.query_one("#view",Input).value=str(self.archive)
            picker=await self.open_picker(app,pilot,"view")
            await self.press(app,pilot,"picker-use")
            self.assertIs(app.screen,picker)
            self.assertIn("private archive",str(picker.query_one("#picker-error",Static).render()).lower())
            await pilot.press("escape")
            await pilot.pause()
            app.query_one("#view",Input).value=str(self.view)
            await self.press(app,pilot,"list")
            await self.press(app,pilot,"all")
            chats=app.query_one("#chats",SelectionList)
            selected=list(chats.selected)
            self.assertEqual(len(selected),2)
            await self.press(app,pilot,"preflight-view")
            self.assertIn("preflight-passed",app.result_history[0])
            await self.press(app,pilot,"export")
            published=Path(app.query_one("#view",Input).value)
            self.assertEqual(published.parent,self.view)
            self.assertEqual(verify_derivative(published).status,"valid-complete")
            self.assertEqual(chats.selected,selected)
            self.assertEqual(unrelated.read_bytes(),b"keep")
            app.query_one("#view",Input).value=str(self.archive/"new-view")
            await self.press(app,pilot,"preflight-view")
            self.assertIn("overlap",app.result_history[0])
            await self.press(app,pilot,"export")
            self.assertIn("overlap",app.result_history[0])
            self.assertFalse((self.archive/"new-view").exists())
            self.assertEqual(chats.selected,selected)
            app.query_one("#view",Input).value=str(self.base/"finished")
            await self.press(app,pilot,"preflight-view")
            self.assertIn("preflight-passed",app.result_history[0])
            await self.press(app,pilot,"export")
            self.assertEqual(verify_derivative(self.base/"finished").status,"valid-complete")
            self.assertEqual(chats.selected,selected)
            self.assertIsNone(_picker_existing_folder(self.base/"finished","view"))
            self.assertIsNotNone(_picker_existing_folder(self.base/"finished","archive"))
            # Wrong-role verification cannot return success.
            app.query_one("#view",Input).value=str(self.archive)
            await self.press(app,pilot,"verify-view")
            self.assertIn("directory-role",app.result_history[0])

    async def test_expanded_conversation_selection_and_emoji(self):
        fixture(self.source)
        title="\U0001f469\u200d\U0001f4bb \U0001f3f3\ufe0f\u200d\U0001f308"
        raw=(self.source/"main.jsonl").read_bytes().splitlines()
        rows=[json.loads(line) for line in raw]
        rows[2]["recipient"]["contact"]={"profileGivenName":title,"futureField":"synthetic"}
        (self.source/"main.jsonl").write_bytes(b"".join(json.dumps(row).encode()+b"\n" for row in rows))
        build_archive(self.source,self.archive,best_effort=True)
        app=create_app()
        async with app.run_test(size=(100,40)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            app.query_one("#best",Checkbox).value=True
            await pilot.pause()
            self.set_paths(app)
            await self.press(app,pilot,"list")
            chats=app.query_one("#chats",SelectionList)
            self.assertEqual(chats.option_count,2)
            self.assertIn(title,str(chats.get_option_at_index(0).prompt))
            first=chats.get_option_at_index(0).value
            chats.select(first)
            await self.press(app,pilot,"expand-chats")
            expanded=app.screen.query_one("#expanded-chats",SelectionList)
            self.assertGreater(expanded.region.height, chats.region.height)
            self.assertEqual(expanded.selected,[first])
            await self.press(app,pilot,"expanded-all")
            self.assertEqual(len(expanded.selected),2)
            await pilot.press("escape")
            await pilot.pause()
            self.assertEqual(chats.selected,[first])
            await self.press(app,pilot,"expand-chats")
            await self.press(app,pilot,"expanded-none")
            expanded=app.screen.query_one("#expanded-chats",SelectionList)
            expanded.select(first)
            await self.press(app,pilot,"expanded-apply")
            self.assertEqual(chats.selected,[first])
            app.query_one("#format",Select).value="both"
            await self.press(app,pilot,"export")
            self.assertEqual(verify_derivative(self.view).status,"valid-incomplete")
            data=(self.view/"messages.jsonl").read_bytes()
            self.assertIn(b"selected synthetic body",data)
            self.assertNotIn(b"UNSELECTED_CANARY",data)
        self.assertEqual(_local_label(title),title)
        self.assertEqual(_local_label("\u202e\x1b"+title),"  "+title)

    async def test_picker_unsafe_siblings_and_literal_names(self):
        fixture(self.source)
        # NFC validation must still fail closed for an archive inventory.
        (self.base/"e\u0301.txt").write_text("synthetic", encoding="utf-8")
        invisible = self.base/"test\u200bname"
        plain = self.base/"test name"
        invisible.mkdir()
        plain.mkdir()
        with SecureRoot(self.base) as root:
            with self.assertRaises(UnsafePathError):
                root.listdir()
        names = _picker_directory(self.base, True)
        self.assertIn(("folder", self.source), names)
        self.assertIn(("folder", invisible), names)
        self.assertIn(("folder", plain), names)
        app=create_app()
        async with app.run_test(size=(60,20)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            app.query_one("#source", Input).value=str(self.base)
            picker=await self.open_picker(app,pilot,"source")
            options=picker.query_one("#picker-entries",OptionList)
            self.assertGreaterEqual(options.region.height,4)
            prompts=[str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]
            self.assertTrue(any(r"\u200b" in prompt for prompt in prompts),prompts)
            await self.pick_entry(app,pilot,self.source)
            await self.press(app,pilot,"picker-use")
            self.assertEqual(app.query_one("#source",Input).value,str(self.source))

    async def test_picker_cancel_during_slow_listing(self):
        fixture(self.source)
        entered=threading.Event()
        release=threading.Event()
        def slow(path,source):
            entered.set()
            if not release.wait(10):
                raise OSError("synthetic timeout")
            return [("folder", self.source)]
        app=create_app()
        with patch("signal_export_beautifier.tui._picker_directory",side_effect=slow):
            async with app.run_test(size=(80,24)) as pilot:
                app.query_one("#workflow",Select).value="archive"
                await pilot.pause()
                app.query_one("#source",Input).value=str(self.base)
                app.query_one("#browse-source",Button).focus()
                await pilot.press("enter")
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait,5))
                    picker=app.screen
                    self.assertTrue(picker.loading)
                    self.assertTrue(picker.query_one("#picker-use",Button).disabled)
                    self.assertTrue(picker.query_one("#picker-progress",ProgressBar).display)
                    await pilot.pause(0.6)
                    await asyncio.wait_for(pilot.press("escape"),timeout=3)
                    await pilot.pause()
                    self.assertIsNot(app.screen,picker)
                    self.assertEqual(app.query_one("#source",Input).value,str(self.base))
                finally:
                    release.set()
                await pilot.pause()
                self.assertEqual(app.query_one("#source",Input).value,str(self.base))

    async def test_picker_timeout_leaves_navigation_usable(self):
        fixture(self.source)
        release=threading.Event()
        entered=threading.Event()
        events=[]
        def slow(path,source):
            entered.set()
            release.wait(10)
            return []
        app=create_app(trace=events.append)
        with patch("signal_export_beautifier.tui._picker_directory",side_effect=slow), \
                patch("signal_export_beautifier.tui.PICKER_TIMEOUT",0.3):
            async with app.run_test(size=(80,24)) as pilot:
                app.query_one("#source",Input).value=str(self.base)
                app.query_one("#browse-source",Button).focus()
                await pilot.press("enter")
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait,5))
                    picker=app.screen
                    await pilot.pause(0.7)
                    self.assertFalse(picker.loading)
                    self.assertFalse(picker.query_one("#picker-progress",ProgressBar).display)
                    self.assertFalse(picker.query_one("#picker-home",Button).disabled)
                    self.assertIn("picker-failure=browse-timeout",events)
                    # Retry while the first read is outstanding must not start a second OS call.
                    picker.query_one("#picker-home",Button).focus()
                    await pilot.press("enter")
                    await pilot.pause(0.4)
                    self.assertFalse(picker.loading)
                    self.assertIn("picker-failure=browse-busy",events)
                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertIsNot(app.screen,picker)
                finally:
                    release.set()

    async def test_long_stderr_is_drained_without_disclosing_content(self):
        launch=asyncio.create_subprocess_exec
        events=[]
        async def child(*args,**kwargs):
            return await launch(sys.executable,"-I","-c",
                "import sys;sys.stderr.write('SECRET_CANARY'*20000+'\\nProgress: inventory-frozen\\n');print('{}')",**kwargs)
        with patch("signal_export_beautifier.tui.asyncio.create_subprocess_exec",side_effect=child):
            code,result=await asyncio.wait_for(run_cli(["plan"],events.append),timeout=10)
        self.assertEqual((code,result),(0,{}))
        self.assertEqual(events,["inventory-frozen"])

    async def test_invalid_manual_path_is_recoverable(self):
        fixture(self.source)
        app=create_app()
        async with app.run_test(size=(80,24)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            self.set_paths(app)
            app.query_one("#source",Input).value="~seb-no-such-user-9d58f"
            await self.press(app,pilot,"plan")
            self.assertIn("valid local path",app.status_message)
            self.assertFalse(app.busy)
            self.set_paths(app)
            await self.press(app,pilot,"plan")
            self.assertIsNotNone(app.plan)

    async def test_multithreading_toggle_propagates_to_cli(self):
        fixture(self.source)
        events=[]
        app=create_app(trace=events.append)
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            toggle=app.query_one("#multithreading",Checkbox)
            self.assertTrue(toggle.value)
            await self.press(app,pilot,"inspect")
            self.assertIn("multithreading=on",events)
            self.assertIn("io-workers=8",events)
            toggle.value=False
            await self.press(app,pilot,"inspect")
            self.assertIn("multithreading=off",events)
            self.assertIn("io-workers=1",events)
            self.assertIn("0 incomplete",app.result_history[0])

    async def test_numeric_worker_override_propagates_to_subprocess(self):
        fixture(self.source)
        events=[]
        app=create_app(trace=events.append,workers=128)
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            toggle=app.query_one("#multithreading",Checkbox)
            self.assertTrue(toggle.value)
            with patch("signal_export_beautifier.tui.run_cli",wraps=run_cli) as child:
                await self.press(app,pilot,"plan")
                args=child.call_args.args[0]
                self.assertEqual(args[args.index("-mt")+1],"128")
                self.assertNotIn("--no-multithreading",args)
                self.assertIn("io-workers=128",events)
                toggle.value=False
                await self.press(app,pilot,"plan")
                self.assertIn("--no-multithreading",child.call_args.args[0])
                self.assertIn("io-workers=1",events)
        serial=create_app(workers=1)
        async with serial.run_test(size=(100,40)):
            self.assertFalse(serial.query_one("#multithreading",Checkbox).value)

    async def test_inspection_results_persist_across_preflight(self):
        fixture(self.source,unknown=True)
        events=[]
        app=create_app(trace=events.append)
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            await self.press(app,pilot,"inspect")
            self.assertIn("unknown-frame",app.result_history[0])
            self.assertIn("1 incomplete",app.result_history[0])
            self.assertFalse(self.archive.exists())
            self.view.mkdir()
            await self.press(app,pilot,"preflight")
            self.assertIn("preflight-passed",app.result_history[0])
            self.assertIn("existing directory retained",app.result_history[0])
            self.assertEqual(list(self.view.iterdir()),[])
            self.assertIn("unknown-frame","\n".join(app.result_history))
            self.assertIn("unknown-frame",str(app.query_one("#results",Static).render()))
            self.assertNotIn("UNKNOWN_CANARY","\n".join(events))
            self.assertNotIn(str(self.source),"\n".join(events))

    async def test_quick_export_selects_and_cleans_working_copy(self):
        fixture(self.source)
        original=(self.source/"main.jsonl").read_bytes()
        app=create_app()
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            self.assertEqual(app.workflow,"quick")
            self.assertFalse(app.query_one("#archival-controls").display)
            await self.press(app,pilot,"prepare")
            self.assertIsNotNone(app.quick_workspace,app.status_message)
            working=app.quick_workspace.path
            self.assertTrue(working.is_dir())
            self.assertTrue(app.query_one("#workflow",Select).disabled)
            self.assertTrue(app.query_one("#source",Input).disabled)
            self.assertFalse(self.view.exists())
            self.assertFalse(self.archive.exists())
            chats=app.query_one("#chats",SelectionList)
            self.assertEqual(chats.option_count,2)
            self.assertEqual(chats.selected,[])
            await self.press(app,pilot,"export")
            self.assertFalse(self.view.exists())
            await self.press(app,pilot,"all")
            self.assertEqual(len(chats.selected),2)
            await self.press(app,pilot,"none")
            self.assertEqual(chats.selected,[])
            chats.select(chats.get_option_at_index(0).value)
            app.query_one("#format",Select).value="both"
            await self.press(app,pilot,"export")
            self.assertIsNone(app.quick_workspace,app.status_message)
            self.assertFalse(working.exists())
            self.assertEqual(verify_derivative(self.view).status,"valid-complete")
            self.assertIn(b"selected synthetic body",(self.view/"messages.jsonl").read_bytes())
            self.assertNotIn(b"UNSELECTED_CANARY",(self.view/"messages.jsonl").read_bytes())
            self.assertEqual((self.source/"main.jsonl").read_bytes(),original)
            await self.press(app,pilot,"verify-view")
            self.assertIn("Verified: verify-view",app.status_message)

    async def test_quick_export_accepts_existing_parent_and_reports_child(self):
        fixture(self.source)
        self.view.mkdir()
        marker=self.view/"keep.txt"
        marker.write_bytes(b"keep")
        events=[]
        app=create_app(trace=events.append)
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            await self.press(app,pilot,"prepare")
            self.assertIsNotNone(app.quick_workspace,app.status_message)
            working=app.quick_workspace.path
            await self.press(app,pilot,"all")
            await self.press(app,pilot,"export")
            published=Path(app.query_one("#view",Input).value)
            self.assertEqual(published.parent,self.view)
            self.assertEqual(verify_derivative(published).status,"valid-complete")
            self.assertFalse(working.exists())
            self.assertEqual(marker.read_bytes(),b"keep")
            self.assertNotIn(str(published),"\n".join(events))

    async def test_quick_recovers_missing_metadata_only_with_explicit_best_effort(self):
        fixture(self.source)
        (self.source/"metadata.json").write_bytes(b'{}')
        app=create_app()
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            await self.press(app,pilot,"inspect")
            self.assertIn("Conversation candidates: 2",app.result_history[0])
            self.assertIn("missing-metadata-version",app.result_history[0])
            await self.press(app,pilot,"prepare")
            self.assertIsNone(app.quick_workspace)
            app.query_one("#best",Checkbox).value=True
            await self.press(app,pilot,"prepare")
            self.assertIsNotNone(app.quick_workspace,app.status_message)
            self.assertEqual(app.query_one("#chats",SelectionList).option_count,2)
            self.assertTrue(app.listing[2])
            app.query_one("#chats",SelectionList).select(app.query_one("#chats",SelectionList).get_option_at_index(0).value)
            app.query_one("#format",Select).value="both"
            await self.press(app,pilot,"export")
            self.assertEqual(verify_derivative(self.view).status,"valid-incomplete")
            self.assertIsNone(app.quick_workspace)
            self.assertIn(b"selected synthetic body",(self.view/"messages.jsonl").read_bytes())
            self.assertNotIn(b"UNSELECTED_CANARY",(self.view/"messages.jsonl").read_bytes())
            self.assertEqual((self.source/"metadata.json").read_bytes(),b'{}')

    async def test_quick_refuses_overlap_and_incomplete_then_discards(self):
        fixture(self.source,unknown=True)
        app=create_app()
        async with app.run_test(size=(100,40)) as pilot:
            self.set_paths(app)
            app.query_one("#view",Input).value=str(self.source/"unsafe")
            await self.press(app,pilot,"prepare")
            self.assertIsNone(app.quick_workspace)
            self.assertFalse((self.source/"unsafe").exists())
            self.assertFalse(list(self.source.glob("seb-quick-*")))
            app.query_one("#view",Input).value=str(self.view)
            await self.press(app,pilot,"prepare")
            self.assertIsNone(app.quick_workspace,app.status_message)
            self.assertFalse(list(self.base.glob("seb-quick-*")))
            app.query_one("#best",Checkbox).value=True
            await self.press(app,pilot,"prepare")
            self.assertIsNotNone(app.quick_workspace,app.status_message)
            working=app.quick_workspace.path
            self.assertTrue(app.listing[2])
            await self.press(app,pilot,"all")
            app.query_one("#best",Checkbox).value=False
            await self.press(app,pilot,"export")
            self.assertFalse(self.view.exists())
            self.assertTrue(working.exists())
            await self.press(app,pilot,"discard")
            self.assertFalse(working.exists())
            self.assertIsNone(app.quick_workspace)
            self.assertTrue((self.source/"main.jsonl").exists())

    async def test_guided_scope_and_digest_pins(self):
        fixture(self.source)
        original=(self.source/"main.jsonl").read_bytes()
        app=create_app()
        async with app.run_test(size=(120,50)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            self.set_paths(app)
            await self.press(app,pilot,"build")
            self.assertFalse(self.archive.exists())
            await self.press(app,pilot,"plan")
            self.assertIsNotNone(app.plan)
            self.assertFalse(self.archive.exists())
            self.assertFalse(app.query_one("#media",Checkbox).value)
            self.assertFalse(app.query_one("#owner",Checkbox).value)
            self.assertFalse(app.query_one("#best",Checkbox).value)
            await self.press(app,pilot,"build")
            self.assertEqual(verify_current(self.archive).status,"valid-complete")
            await self.press(app,pilot,"list")
            self.assertIsNotNone(app.listing)
            chats=app.query_one("#chats",SelectionList)
            self.assertEqual(chats.option_count,2)
            self.assertEqual(chats.selected,[])
            self.assertEqual(_local_label("[bold]Alpha\u001b[31m"),"[bold]Alpha [31m")
            await self.press(app,pilot,"export")
            self.assertFalse(self.view.exists())
            selected=chats.get_option_at_index(0).value
            self.assertTrue(selected.endswith(":10"))
            chats.select(selected)
            await pilot.pause()
            # A known original path is still guarded if cleared after building.
            app.query_one("#source",Input).value=""
            app.query_one("#view",Input).value=str(self.source/"unsafe-output")
            await self.press(app,pilot,"export")
            self.assertFalse((self.source/"unsafe-output").exists())
            app.query_one("#view",Input).value=str(self.view)
            app.query_one("#format",Select).value="both"
            await self.press(app,pilot,"export")
            self.assertIsNotNone(app.last_export)
            self.assertEqual(verify_derivative(self.view,expected_sha256=app.last_export[1]).status,"valid-complete")
            self.assertIn(b"selected synthetic body",(self.view/"messages.jsonl").read_bytes())
            self.assertNotIn(b"UNSELECTED_CANARY",(self.view/"messages.jsonl").read_bytes())
            await self.press(app,pilot,"verify-view")
            await self.press(app,pilot,"verify-archive")
            await self.press(app,pilot,"recover")
            self.assertEqual((self.source/"main.jsonl").read_bytes(),original)
            self.assertIn("Recovery inspection",app.status_message)
            # An independently published new generation invalidates the selection's pin.
            with (self.source/"main.jsonl").open("ab") as stream:
                stream.write(b"\n")
            build_archive(self.source,self.archive)
            self.assertNotEqual(verify_current(self.archive).manifest_sha256,app.listing[1])
            stale=self.base/"stale-export"
            app.query_one("#view",Input).value=str(stale)
            await self.press(app,pilot,"export")
            self.assertFalse(stale.exists())
            self.assertFalse(app.busy)

    async def test_strict_incomplete_requires_explicit_opt_in(self):
        fixture(self.source,unknown=True)
        app=create_app()
        async with app.run_test(size=(120,50)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            self.set_paths(app)
            await self.press(app,pilot,"plan")
            self.assertTrue(app.plan[3])
            await self.press(app,pilot,"build")
            self.assertFalse(self.archive.exists())
            app.query_one("#best",Checkbox).value=True
            await self.press(app,pilot,"build")
            self.assertEqual(verify_current(self.archive).status,"valid-incomplete",app.status_message)
            await self.press(app,pilot,"list")
            self.assertTrue(app.listing[2])
            await self.press(app,pilot,"all")
            app.query_one("#best",Checkbox).value=False
            await self.press(app,pilot,"export")
            self.assertFalse(self.view.exists())
            app.query_one("#best",Checkbox).value=True
            await self.press(app,pilot,"export")
            self.assertEqual(verify_derivative(self.view).status,"valid-incomplete")

    async def test_large_subset_uses_stdin_and_full_selection_uses_flag(self):
        fixture(self.source)
        app=create_app()
        calls=[]
        async def controlled(args,progress,selection=None):
            calls.append((args,selection))
            if args[0]=="list":
                return 0,{"manifest_sha256":"a"*64,"conversations":[
                    {"id":"b"*64+":conversation:"+str(i),"message_count":1,"label":str(i)}
                    for i in range(600)]}
            return 0,{"manifest_sha256":"c"*64}
        with patch("signal_export_beautifier.tui.run_cli",side_effect=controlled):
            async with app.run_test(size=(120,50)) as pilot:
                app.query_one("#workflow",Select).value="archive"
                await pilot.pause()
                self.set_paths(app)
                await self.press(app,pilot,"list")
                chats=app.query_one("#chats",SelectionList)
                chats.select_all()
                await self.press(app,pilot,"export")
                self.assertIn("--all-chats",calls[-1][0])
                self.assertIsNone(calls[-1][1])
                chats.deselect(chats.get_option_at_index(0).value)
                await self.press(app,pilot,"export")
                self.assertIn("--chat-stdin",calls[-1][0])
                self.assertNotIn("--chat",calls[-1][0])
                self.assertEqual(len(calls[-1][1]),599)
                self.assertLess(sum(len(v)+1 for v in calls[-1][0]),32767)

    async def test_stale_plan_refuses_changed_source(self):
        fixture(self.source)
        app=create_app()
        async with app.run_test(size=(100,40)) as pilot:
            app.query_one("#workflow",Select).value="archive"
            await pilot.pause()
            self.set_paths(app)
            await self.press(app,pilot,"plan")
            with (self.source/"main.jsonl").open("ab") as stream:
                stream.write(b"\n")
            await self.press(app,pilot,"build")
            self.assertFalse(self.archive.exists())
            self.assertFalse(app.busy)

    def test_private_troubleshooting_report(self):
        prefix=self.base/"environment"
        prefix.mkdir(mode=0o700)
        def factory(trace,report_path,troubleshooting,workers):
            self.assertEqual(workers,128)
            self.assertTrue(troubleshooting)
            self.assertIsNotNone(report_path)
            return SimpleNamespace(run=lambda:trace("operation=plan"),return_code=0)
        with patch("sys.prefix",str(prefix)), patch("sys.argv",["tui","-troubleshoot","-mt","128"]), \
                patch("signal_export_beautifier.tui.create_app",side_effect=factory), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(tui_main(),0)
        reports=list(prefix.glob("seb-diagnostics-*/report.log"))
        self.assertEqual(len(reports),1)
        data=reports[0].read_text(encoding="utf-8")
        self.assertIn("operation=plan",data)
        self.assertIn("configured-io-workers=128",data)
        self.assertIn("session-ended",data)
        self.assertNotIn(str(prefix),data)
        self.assertIn(str(reports[0]),output.getvalue())

    async def test_busy_progress_and_quit_gate(self):
        fixture(self.source)
        events=[]
        app=create_app(trace=events.append,troubleshooting=True)
        started=asyncio.Event()
        finish=asyncio.Event()

        async def controlled(args,progress,selection=None):
            self.assertEqual(args[0],"plan")
            progress("inventory-frozen")
            progress("Activity: copy-source 1048576 2097152 1 2")
            started.set()
            await finish.wait()
            return 0,{"source_sha256":"1"*64,"files":2,"bytes":10}

        with patch("signal_export_beautifier.tui.run_cli",side_effect=controlled) as run:
            async with app.run_test(size=(100,40)) as pilot:
                app.query_one("#workflow",Select).value="archive"
                await pilot.pause()
                self.set_paths(app)
                app.query_one("#plan",Button).focus()
                await pilot.press("enter")
                await asyncio.wait_for(started.wait(),timeout=5)
                try:
                    self.assertTrue(app.busy)
                    self.assertTrue(app.query_one("#form").disabled)
                    self.assertEqual(app.status_message,"Progress: inventory-frozen")
                    self.assertTrue(app.query_one("#operation-progress",ProgressBar).display)
                    self.assertIn("elapsed",str(app.query_one("#operation-detail",Static).render()))
                    self.assertIn("phase=inventory-frozen",events)
                    self.assertIn("1.0 MiB / 2.0 MiB",str(app.query_one("#operation-detail",Static).render()))
                    self.assertTrue(any("activity=copy-source bytes=1048576" in event for event in events))
                    app.action_quit()
                    self.assertTrue(app.busy)
                    self.assertIn("quit is disabled",app.status_message)
                    self.assertEqual(run.call_count,1)
                finally:
                    finish.set()
                await asyncio.wait_for(app.workers.wait_for_complete(),timeout=5)
                await pilot.pause()
                self.assertFalse(app.busy)
                self.assertFalse(app.query_one("#form").disabled)
                self.assertIsNotNone(app.plan)
                self.assertFalse(app.query_one("#operation-progress",ProgressBar).display)
                self.assertIn("exit=0",events)
                self.assertNotIn(str(self.source),"\n".join(events))
                self.assertFalse(self.archive.exists())
