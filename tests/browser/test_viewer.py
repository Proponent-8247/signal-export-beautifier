"""Exercise verified derivatives in actual Chromium and Firefox engines."""
import functools
import base64
from datetime import datetime, timezone
from hashlib import sha256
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


class OfflineViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name).resolve()
        source = cls.base / "source"
        source.mkdir()
        (source / "metadata.json").write_bytes(b'{"version":1}\r\n')
        rows = [
            {"version":"1"},
            {"recipient":{"id":"1","self":{}}},
            {"chat":{"id":"2","recipientId":"1"}},
        ]
        old_stamp=str(int(datetime(2022,1,1,0,30,tzinfo=timezone.utc).timestamp()*1000))
        dst_stamps=[str(int(datetime(2023,11,5,h,30,tzinfo=timezone.utc).timestamp()*1000)) for h in (7,8)]
        active=b"<html><script>window.attachmentCanary=1</script></html>"
        cls.active_attachment=active
        digest=sha256(active).hexdigest()
        media=source/"files"/digest[:2]
        media.mkdir(parents=True)
        (media/(digest+".html")).write_bytes(active)
        def revision(stamp,body):
            return {"chatId":"2","authorId":"1","dateSent":str(stamp),"outgoing":{},
                    "standardMessage":{"text":{"body":body}}}
        for i in range(300):
            body = f"test {i:03d}"
            if i == 299:
                body += " <script>window.syntheticCanary=1</script>"
            record={"chatId":"2","authorId":"1","dateSent":str(1700000000000+i),
                    "outgoing":{},"standardMessage":{"text":{"body":body}}}
            if i in (1,2,3):
                record["dateSent"]=[old_stamp,*dst_stamps][i-1]
            if i==0:
                record["revisions"]=[revision(1609459200000,"different-day revision needle")]
            if i==10:
                record["revisions"]=[{"chatId":"2","authorId":"1","dateSent":"1699999999000","outgoing":{},
                    "standardMessage":{"text":{"body":"old revision target"}}}]
            if i==11:
                record["revisions"]=[revision(1699999990000+j,f"history revision {j:03d}")
                                     for j in range(650)]
                record["revisions"][-1]["revisions"]=[revision(1699999989000,"late nested revision")]
            if i==12:
                record["revisions"]=[revision(1699999970000+j,f"second history {j:03d}")
                                     for j in range(201)]
            if i==200:
                record["standardMessage"]["quote"]={"authorId":"1","targetSentTimestamp":"1699999999000"}
            if i==201:
                record["standardMessage"]["quote"]={"authorId":"1","targetSentTimestamp":"1699999989000"}
            if i==20:
                del record["standardMessage"]
                record["updateMessage"]={"individualCall":{"type":"VIDEO_CALL","direction":"OUTGOING",
                    "state":"ACCEPTED","startedCallTimestamp":record["dateSent"]}}
            if i==21:
                del record["standardMessage"]
                record["updateMessage"]={"pinMessage":{"targetSentTimestamp":"1699999999000","authorId":"1"}}
            if i==30:
                record["standardMessage"]["attachments"]=[{"pointer":{"fileName":"danger.html",
                    "contentType":"text/html","locatorInfo":{"size":len(active),
                    "plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}}]
            rows.append({"chatItem":record})
        with (source / "main.jsonl").open("wb") as stream:
            for row in rows:
                stream.write(json.dumps(row,separators=(",",":")).encode()+b"\n")
        archive = cls.base / "archive"
        _, result = build_archive(source, archive)
        chat = result.manifest["namespace"] + ":conversation:2"
        bundle = cls.base / "view"
        export_bundle(archive, bundle, ProjectionPolicy((chat,),include_media=True), original_source=source)
        cls.bundle = cls.base / "moved-view"
        bundle.rename(cls.bundle)
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        engine = os.environ.get("SEB_BROWSER", "chromium")
        if engine not in ("chromium", "firefox"):
            raise ValueError("Unsupported test engine")
        cls.browser = getattr(cls.playwright, engine).launch(headless=True)
        cls.addClassCleanup(cls.browser.close)
        print("Browser:", engine, cls.browser.version)

    def exercise(self, url, *, offline):
        context = self.browser.new_context(offline=offline)
        self.addCleanup(context.close)
        page = context.new_page()
        errors, requests = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: requests.append(req.url))
        page.goto(url)
        messages = page.locator("#messages article.message")
        expect(messages).to_have_count(100, timeout=15000)
        expect(page.locator("#results")).to_contain_text("300 matching messages")
        expect(messages.first.locator(".body")).to_have_text("test 001")
        # Large histories remain fully accessible without unbounded message DOM.
        first=messages.nth(11)
        second=messages.nth(12)
        first.get_by_text("Revision history",exact=True).click()
        expect(first.locator(".revision")).to_have_count(100)
        expect(page.locator("#messages article.message, #messages .revision")).to_have_count(200)
        first.get_by_role("button",name="Next revisions").click()
        expect(first.locator(".revision").first.locator(".body")).to_have_text("history revision 100")
        first.get_by_role("button",name="Previous revisions").click()
        expect(first.locator(".revision").first.locator(".body")).to_have_text("history revision 000")
        second.get_by_text("Revision history",exact=True).click()
        expect(first.locator(".revision")).to_have_count(0)
        expect(second.locator(".revision")).to_have_count(100)
        expect(page.locator("#messages article.message, #messages .revision")).to_have_count(200)
        page.locator("#next").click()
        expect(page.locator("#messages .revision")).to_have_count(0)
        expect(messages.first.locator(".body")).to_have_text("test 100")
        page.locator("#next").click()
        expect(messages.last.locator(".body")).to_contain_text("test 299")
        expect(messages).to_have_count(100)
        expect(page.locator("#messages script")).to_have_count(0)
        self.assertIsNone(page.evaluate("window.syntheticCanary ?? null"))
        page.locator("#query").fill("test 299")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        expect(messages.first.locator(".body")).to_contain_text("<script>window.syntheticCanary=1</script>")
        expect(page.locator("#results")).to_contain_text("1 matching messages")
        page.locator("#clear").click()
        expect(messages).to_have_count(100)
        page.locator("#newest").click()
        expect(messages.first.locator(".body")).to_have_text("test 200")
        expect(messages.last.locator(".body")).to_contain_text("test 299")
        page.locator("#show-profiles").click()
        page.locator("#show-messages").click()
        expect(messages.first.locator(".body")).to_have_text("test 200")
        expect(page.locator("#results")).to_contain_text("Page 3 of 3")
        page.locator("#zone").fill("America/Boise")
        page.locator("#apply").click()
        expect(messages.first.locator(".time")).to_contain_text("2021")
        page.locator("#from-date").fill("2024-01-01")
        page.locator("#apply").click()
        expect(messages).to_have_count(0)
        expect(page.locator("#results")).to_contain_text("0 matching messages")
        page.locator("#clear").click()
        page.locator("#kind").select_option("calls")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        expect(messages.first).to_contain_text("VIDEO_CALL")
        page.locator("#kind").select_option("media")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        link=messages.first.locator("a[download]")
        expect(link).to_have_count(1)
        self.assertTrue(link.get_attribute("href").endswith(".bin"))
        expect(messages.first.locator("iframe,object,embed,img,script")).to_have_count(0)
        self.assertIsNone(page.evaluate("window.attachmentCanary ?? null"))
        # Exercise the actual user-triggered download, not only DOM inspection.
        with page.expect_download(timeout=15000) as downloaded:
            link.click()
        download=downloaded.value
        self.assertTrue(download.suggested_filename.endswith(".bin"))
        self.assertEqual(download.path().read_bytes(),self.active_attachment)
        self.assertEqual(page.url,url)
        self.assertIsNone(page.evaluate("window.attachmentCanary ?? null"))
        page.locator("#clear").click()
        page.locator("#kind").select_option("events")
        page.locator("#apply").click()
        expect(messages).to_have_count(2)
        messages.filter(has_text="pinMessage").get_by_role("button",name="Jump to event target").click()
        expect(page.locator(".revision.highlight")).to_contain_text("old revision target")
        page.locator("#clear").click()
        page.locator("#query").fill("test 200")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        messages.first.get_by_role("button",name="Jump to quoted message").click()
        expect(page.locator(".revision.highlight")).to_contain_text("old revision target")
        page.locator("#clear").click()
        page.locator("#query").fill("test 201")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        messages.first.get_by_role("button",name="Jump to quoted message").click()
        expect(page.locator(".revision.highlight")).to_contain_text("late nested revision")
        expect(page.locator(".revision.highlight")).to_contain_text("depth 2")
        expect(page.locator("#messages .revision")).to_have_count(51)
        expect(page.locator("#messages article.message, #messages .revision")).to_have_count(151)
        page.locator("#clear").click()
        page.locator("#query").fill("different-day revision needle")
        page.locator("#from-date").fill("2023-11-14")
        page.locator("#to-date").fill("2023-11-14")
        page.locator("#apply").click()
        expect(messages).to_have_count(0)
        page.locator("#from-date").fill("2020-12-31")
        page.locator("#to-date").fill("2020-12-31")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        messages.first.get_by_role("button",name="Show matching revision",exact=False).click()
        expect(page.locator(".revision.highlight")).to_contain_text("different-day revision needle")
        page.locator("#clear").click()
        page.locator("#from-date").fill("2021-12-31")
        page.locator("#to-date").fill("2021-12-31")
        page.locator("#apply").click()
        expect(messages).to_have_count(1)
        expect(messages.first.locator(".time")).to_contain_text("2021")
        page.locator("#from-date").fill("2023-11-05")
        page.locator("#to-date").fill("2023-11-05")
        page.locator("#apply").click()
        expect(messages).to_have_count(2)
        stamps=messages.locator(".time").all_text_contents()
        self.assertTrue(all("01:30" in v for v in stamps),stamps)
        self.assertNotEqual(stamps[0],stamps[1])
        self.assertEqual(errors, [])
        prefix = url.rsplit("/", 1)[0] + "/"
        # Firefox does not emit request events for local file:// loads.
        # Rendering all three pages proves those chunks actually loaded.
        if not offline:
            self.assertTrue(requests)
        self.assertTrue(all(req.startswith(prefix) for req in requests), requests)
        context.close()

    def test_moved_file_uri_without_network(self):
        self.exercise((self.bundle / "export.html").as_uri(), offline=True)

    def test_localhost_delivery(self):
        handler = functools.partial(SimpleHTTPRequestHandler, directory=str(self.bundle))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.exercise(f"http://127.0.0.1:{server.server_port}/export.html", offline=False)
            finally:
                server.shutdown()
                thread.join(timeout=5)
