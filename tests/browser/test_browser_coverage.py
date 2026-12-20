"""Generated-derivative multi-chat, accessibility and appearance acceptance checks."""
import base64
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from playwright.sync_api import sync_playwright, expect

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive
from signal_export_beautifier.projection import ProjectionPolicy
from signal_export_beautifier.verify_derivative import verify_derivative


class CoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        source = base / "source"
        source.mkdir()
        (source / "metadata.json").write_bytes(b'{"version":1}\n')
        rows = [
            {"version":"1"},
            {"recipient":{"id":"1","self":{}}},
            {"recipient":{"id":"2","contact":{"profileGivenName":"Synthetic Alpha"}}},
            {"recipient":{"id":"3","contact":{"profileGivenName":"Synthetic Beta"}}},
            {"recipient":{"id":"4","contact":{"profileGivenName":"UNSELECTED_PERSON_CANARY"}}},
            {"chat":{"id":"10","recipientId":"2"}},
            {"chat":{"id":"20","recipientId":"3"}},
            {"chat":{"id":"30","recipientId":"4"}},
        ]
        messages = []
        def add(chat, author, count, day=1699920000000, react=True):
            for _ in range(count):
                n = len(messages)
                body = {"text":{"body":f"shared needle {n:03d}"}}
                if react:
                    body["reactions"] = [{"emoji":"+", "authorId":author,
                                          "sentTimestamp":str(day+n+100000)}]
                messages.append({"chatId":chat,"authorId":author,"dateSent":str(day+n),
                                 "outgoing" if author=="1" else "incoming":{},
                                 "standardMessage":body})
        add("10","1",125)
        add("10","2",25)
        add("10","1",10,day=1700006400000)
        add("10","1",10,react=False)
        add("20","1",140)
        add("20","3",40)
        messages[0]["standardMessage"]["text"]["bodyRanges"]=[
            {"start":0,"length":6,"style":1},{"start":0,"length":6,"style":"ITALIC"},
            {"start":7,"length":6,"style":4},{"start":14,"length":3,"style":5},
            {"start":14,"length":3,"style":3}]
        messages[-1]["dateSent"]="invalid"
        messages[4]["revisions"] = [{"chatId":"10","authorId":"1","dateSent":"1699919999000",
            "outgoing":{},"standardMessage":{"text":{"body":"old revision target"}}}]
        messages[129]["standardMessage"]["text"]["body"] = "jump target 129"
        messages[129]["standardMessage"]["quote"] = {
            "authorId":"1","targetSentTimestamp":"1699919999000"}
        rows.extend({"chatItem":m} for m in messages)
        rows.append({"chatItem":{"chatId":"30","authorId":"4","dateSent":"1700010000000",
            "incoming":{},"standardMessage":{"text":{"body":"shared needle UNSELECTED_BODY_CANARY"}}}})
        rows.append({"future":{"value":"PRIVATE_UNKNOWN_CANARY"}})
        with (source / "main.jsonl").open("wb") as stream:
            for row in rows:
                stream.write(json.dumps(row,separators=(",",":")).encode()+b"\n")
        archive = base / "archive"
        _, result = build_archive(source,archive,best_effort=True)
        if result.status != "valid-incomplete":
            raise AssertionError(result.status)
        namespace = result.manifest["namespace"]
        cls.bundle = base / "view"
        result = export_bundle(archive,cls.bundle,ProjectionPolicy(
            (namespace+":conversation:10",namespace+":conversation:20"),best_effort=True), original_source=source)
        if result.status != "valid-incomplete" or result.manifest["summary"]["message_count"] != 350:
            raise AssertionError(result.status)
        if verify_derivative(cls.bundle,expected_sha256=result.manifest_sha256).status != "valid-incomplete":
            raise AssertionError("Incomplete derivative must remain verifiable")
        for p in cls.bundle.rglob("*"):
            if p.is_file():
                for token in (b"UNSELECTED_PERSON_CANARY",b"UNSELECTED_BODY_CANARY",b"PRIVATE_UNKNOWN_CANARY"):
                    if token in p.read_bytes():
                        raise AssertionError("Unselected source material in derivative")
        cls.private = base / "private"
        private_result=export_bundle(archive,cls.private,ProjectionPolicy(
            (namespace+":conversation:10",),mode="private-viewer",best_effort=True),original_source=source)
        if verify_derivative(cls.private,expected_sha256=private_result.manifest_sha256).status!="valid-incomplete":
            raise AssertionError("Private viewer failed verification")
        cls.api = sync_playwright().start()
        cls.addClassCleanup(cls.api.stop)
        engine = os.environ["SEB_BROWSER"]
        if engine not in ("chromium","firefox"):
            raise ValueError("Unsupported test engine")
        cls.browser = getattr(cls.api,engine).launch(headless=True)
        cls.addClassCleanup(cls.browser.close)
        print("Browser:", engine, cls.browser.version, flush=True)

    def exercise(self,url,offline):
        context = self.browser.new_context(offline=offline,color_scheme="light",
                                           viewport={"width":1280,"height":800})
        self.addCleanup(context.close)
        page = context.new_page()
        errors, requests = [], []
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("request",lambda request:requests.append(request.url))
        page.goto(url)
        rows = page.locator("#messages article.message")
        expect(rows).to_have_count(100,timeout=15000)
        expect(page.locator("#results")).to_contain_text("350 matching messages")
        expect(rows.first.locator(".format-bold.format-italic")).to_have_text("shared")
        expect(rows.first.locator(".format-strikethrough")).to_have_text("needle")
        spoiler=rows.first.locator(".format-monospace.format-spoiler")
        expect(spoiler).to_have_text("000")
        expect(spoiler).to_have_css("color","rgba(0, 0, 0, 0)")
        page.locator("#conceal-spoilers").uncheck()
        expect(spoiler).not_to_have_css("color","rgba(0, 0, 0, 0)")
        page.locator("#conceal-spoilers").check()
        rows.first.get_by_text("Message information",exact=True).click()
        expect(rows.first.locator(".message-info")).to_contain_text("Sent (UTC milliseconds)")
        rows.first.get_by_text("Message information",exact=True).click()
        expect(page.locator("#notice")).to_contain_text("Incomplete interpretation.")
        expect(page.locator("#notice")).to_contain_text("This view is not anonymized.")
        expect(page.locator("#conversation option")).to_have_count(3)
        expect(page.locator("#conversation-list .chat-row")).to_have_count(3)
        expect(page.locator("#conversation option").nth(1)).to_contain_text("Synthetic Alpha [chat-1]")
        page.locator("#conversation-search").fill("chat-2")
        expect(page.locator("#conversation-list .chat-row")).to_have_count(1)
        expect(page.locator("#conversation-list .chat-row").first).to_contain_text("Synthetic Beta [chat-2]")
        page.locator("#conversation-search").fill("Alpha")
        expect(page.locator("#conversation-list .chat-row")).to_have_count(1)
        row=page.locator("#conversation-list .chat-row").first
        expect(row).to_contain_text("170 messages")
        row.click()
        expect(page.locator("#chat-title")).to_have_text("Synthetic Alpha [chat-1]")
        expect(row).to_have_attribute("aria-current","true")
        page.locator("#conversation-search").clear()
        page.locator("#show-messages").focus()
        for target in ("show-attachments","show-calls","show-files","show-profiles","zone","query"):
            page.keyboard.press("Tab")
            expect(page.locator("#"+target)).to_be_focused()
        page.keyboard.type("shared needle")
        page.keyboard.press("Enter")
        expect(page.locator("#results")).to_contain_text("169 matching messages")
        page.keyboard.press("Tab")
        expect(page.locator("#sender")).to_be_focused()
        page.locator("#sender").select_option(label="You")
        page.locator("#kind").select_option("reactions")
        page.locator("#from-date").fill("2023-11-14")
        page.locator("#to-date").fill("2023-11-14")
        page.locator("#apply").click()
        expect(page.locator("#results")).to_contain_text("125 matching messages")
        expect(rows).to_have_count(100)
        expect(rows.first.locator(".body")).to_have_text("shared needle 000")
        self.assertEqual(rows.locator("p.body").all_text_contents(),
                         [f"shared needle {n:03d}" for n in range(100)])
        page.locator("#next").focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(25)
        expect(page.locator("#results")).to_contain_text("Page 2 of 2")
        self.assertEqual(rows.locator("p.body").all_text_contents(),
                         [f"shared needle {n:03d}" for n in range(100,125)])
        self.assertEqual(set(rows.locator(".sender").all_text_contents()),{"You"})
        page.locator("#previous").focus()
        page.keyboard.press("Space")
        expect(rows).to_have_count(100)
        expect(rows.first.locator(".body")).to_have_text("shared needle 000")
        page.locator("#clear").click()
        page.locator("#query").fill("jump target 129")
        page.locator("#query").press("Enter")
        expect(rows).to_have_count(1)
        expect(rows.first.locator(".body")).to_have_text("jump target 129")
        jump = rows.first.get_by_role("button",name="Jump to quoted message")
        jump.focus()
        page.keyboard.press("Enter")
        revision = page.locator(".revision.highlight")
        expect(revision).to_have_count(1)
        expect(revision).to_be_focused()
        expect(revision.locator(".body")).to_have_text("old revision target")
        page.locator("#conversation").select_option(label="Synthetic Beta (180)")
        page.locator("#query").fill("shared needle 349")
        page.locator("#apply").click()
        expect(rows).to_have_count(1)
        expect(rows.first.locator(".time")).to_have_text("Invalid source timestamp")
        page.locator("#show-calls").click()
        expect(page.locator("#kind")).to_have_value("calls")
        expect(page.locator("#show-calls")).to_have_attribute("aria-pressed","true")
        page.locator("#show-files").click()
        expect(page.locator("#attachment-type")).to_have_value("file")
        expect(page.locator("#show-files")).to_have_attribute("aria-pressed","true")
        page.locator("#show-messages").click()
        expect(page.locator("#kind")).to_have_value("")
        for scheme, color in (("light","rgb(255, 255, 255)"),("dark","rgb(21, 25, 31)")):
            page.locator("#appearance").select_option(scheme)
            expect(page.locator("body")).to_have_css("background-color",color)
            page.locator("#appearance").select_option("system")
            page.emulate_media(color_scheme=scheme)
            expect(page.locator("body")).to_have_css("background-color",color)
        page.set_viewport_size({"width":1280,"height":800})
        expect(page.locator("#conversation-pane")).to_have_css("overflow-y","auto")
        expect(page.locator("#conversation-list")).to_have_css("overflow-y","auto")
        for width, display in ((1280,"grid"),(700,"block"),(390,"block"),(320,"block")):
            page.set_viewport_size({"width":width,"height":800})
            expect(page.locator(".layout")).to_have_css("display",display)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),width)
        self.assertEqual(errors,[])
        prefix = url.rsplit("/",1)[0]+"/"
        if not offline:
            self.assertTrue(requests)
        self.assertTrue(all(request.startswith(prefix) for request in requests),requests)
        print("PASS: 125 exact matches across two pages, combined filters, keyboard/focus,"
              " exact revision jump, incomplete banner, light/dark and responsive widths,"
              " scoped canaries absent",flush=True)
        context.close()

    def test_file_uri(self):
        self.exercise((self.bundle/"export.html").as_uri(),True)

    def test_localhost(self):
        handler = functools.partial(SimpleHTTPRequestHandler,directory=str(self.bundle))
        with ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
            thread = threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.exercise(f"http://127.0.0.1:{server.server_port}/export.html",False)
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_private_profiles_and_audit(self):
        context=self.browser.new_context(offline=True)
        self.addCleanup(context.close)
        page=context.new_page()
        errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto((self.private/"export.html").as_uri())
        page.locator("#messages article.message").first.get_by_text("Message information",exact=True).click()
        expect(page.locator(".message-info").first).to_contain_text("Raw byte offset")
        expect(page.locator(".message-info").first).to_contain_text("Source record ordinal")
        page.locator("#show-profiles").click()
        expect(page.locator("#profile-panel")).to_be_visible()
        expect(page.locator("#profile-content")).to_contain_text("Synthetic Alpha")
        expect(page.locator("#profile-content")).to_contain_text("profileGivenName")
        expect(page.locator("#profile-content")).not_to_contain_text("UNSELECTED_PERSON_CANARY")
        self.assertEqual(errors,[])

    def test_dense_membership_and_message_details_are_paged(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve();source=base/"source";source.mkdir()
        (source/"metadata.json").write_bytes(b'{"version":1}\n')
        people=list(range(10,210))
        aci={n:base64.b64encode(n.to_bytes(16,"big")).decode() for n in people}
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}}]
        rows.extend({"recipient":{"id":str(n),"contact":{"aci":aci[n],"profileGivenName":f"Member {n:03d}"}}} for n in people)
        rows.extend([{"recipient":{"id":"2","group":{"masterKey":"PRIVATE_GROUP_KEY_CANARY","snapshot":{
            "title":{"title":"Dense group"},"members":[{"userId":aci[n],"role":2 if n==10 else 1} for n in people[:-3]],
            "membersPendingProfileKey":[{"member":{"userId":aci[207],"role":1},"addedByUserId":aci[10],"timestamp":"1"}],
            "membersPendingAdminApproval":[{"userId":aci[208],"timestamp":"2"}],
            "membersBanned":[{"userId":aci[209],"timestamp":"3"}]}}}},{"chat":{"id":"3","recipientId":"2"}}])
        def item(stamp,content,outgoing=None):
            return {"chatItem":{"chatId":"3","authorId":"1","dateSent":str(stamp),
                    "outgoing":outgoing or {},**content}}
        reactions=[{"emoji":"👍","authorId":str(n),"sentTimestamp":str(n+1000)} for n in people]
        delivery=[{"recipientId":str(n),"timestamp":str(n+2000),"sent":{"sealedSender":False}} for n in people]
        rows.append(item(1700000000000,{"standardMessage":{"text":{"body":"Dense message"},"reactions":reactions}},{"sendStatus":delivery}))
        options=[{"option":f"Option {n:03d}","votes":[{"voterId":str(v),"voteCount":1} for v in people] if n==0 else []} for n in range(40)]
        rows.append(item(1700000000001,{"poll":{"question":"Dense poll","options":options,"allowMultiple":True}}))
        rows.append(item(1700000000002,{"updateMessage":{"groupChange":{"updates":[{"groupNameUpdate":{"updaterAci":aci[10],"newGroupName":"Renamed dense group"}}]}}}))
        with (source/"main.jsonl").open("wb") as stream:
            for row in rows:stream.write(json.dumps(row,separators=(",",":")).encode()+b"\n")
        archive=base/"archive";_,result=build_archive(source,archive)
        destination=base/"view"
        export=export_bundle(archive,destination,ProjectionPolicy((result.manifest["namespace"]+":conversation:3",),mode="private-viewer"),original_source=source)
        self.assertEqual(export.status,"valid-complete")
        self.assertEqual(verify_derivative(destination).status,"valid-complete")
        for path in destination.rglob("*"):
            if path.is_file():self.assertNotIn(b"PRIVATE_GROUP_KEY_CANARY",path.read_bytes())
        context=self.browser.new_context(offline=True);self.addCleanup(context.close)
        page=context.new_page();errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto((destination/"export.html").as_uri())
        messages=page.locator("#messages article.message");expect(messages).to_have_count(3)
        expect(messages.nth(2)).to_contain_text("Renamed dense group")
        first=messages.first
        expect(first.locator(".reaction")).to_have_count(0)
        first.get_by_text("Reactions (200)",exact=True).click()
        expect(first.locator(".reaction")).to_have_count(16)
        first.get_by_role("button",name="Next reactions",exact=True).click()
        expect(first.locator(".reaction").first).to_contain_text("Member 026")
        first.get_by_text("Delivery details (200)",exact=True).click()
        expect(first.get_by_role("navigation",name="Delivery details pages")).to_contain_text("1–16 of 200")
        first.get_by_role("button",name="Next delivery details",exact=True).click()
        expect(first.get_by_role("navigation",name="Delivery details pages")).to_contain_text("17–32 of 200")
        poll=messages.nth(1);poll.get_by_text("Poll options (40)",exact=True).click()
        expect(poll.locator(".poll-option")).to_have_count(16)
        poll.get_by_text("Votes (200)",exact=True).click()
        expect(poll.get_by_role("navigation",name="Votes pages")).to_contain_text("1–16 of 200")
        poll.get_by_role("button",name="Next votes",exact=True).click()
        expect(poll.get_by_role("navigation",name="Votes pages")).to_contain_text("17–32 of 200")
        self.assertLess(page.locator("#messages *").count(),1000)
        page.locator("#show-profiles").click()
        expect(page.locator("#profile-content")).to_contain_text("Group membership (200)")
        page.get_by_text("Membership entries (200)",exact=True).click()
        members=page.locator(".member-card");expect(members).to_have_count(16)
        expect(members.first).to_contain_text("ADMINISTRATOR")
        for _ in range(12):page.get_by_role("button",name="Next membership entries",exact=True).click()
        expect(members).to_have_count(8)
        expect(members.nth(5)).to_contain_text("invited")
        expect(members.nth(6)).to_contain_text("pending-approval")
        expect(members.nth(7)).to_contain_text("banned")
        self.assertEqual(errors,[])
