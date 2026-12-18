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
        export_bundle(archive, bundle, ProjectionPolicy((chat,),include_media=True))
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
        repaired = os.environ["SEB_EXPECT_REPAIRED"] == "1"
        context = self.browser.new_context(offline=offline)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        messages = page.locator("#messages article.message")
        expect(messages).to_have_count(100, timeout=15000)
        first = messages.nth(11)
        expect(first.locator(".body").first).to_have_text("test 011")
        first.locator("details summary").first.click()
        all_rows = page.locator("#messages article.message, #messages .revision")
        count = 200 if repaired else 750
        expect(all_rows).to_have_count(count, timeout=15000)
        print("SEB-034 combined message/revision rows when opened:",all_rows.count(),flush=True)
        first.locator("details summary").first.click()
        closed_count = 100 if repaired else 750
        expect(all_rows).to_have_count(closed_count, timeout=15000)
        print("SEB-034 rows after close:",all_rows.count(),flush=True)
        self.assertEqual(errors, [])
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
