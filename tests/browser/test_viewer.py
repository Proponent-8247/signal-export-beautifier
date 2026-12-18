"""Exercise verified derivatives in actual Chromium and Firefox engines."""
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
        for i in range(300):
            body = f"test {i:03d}"
            if i == 299:
                body += " <script>window.syntheticCanary=1</script>"
            rows.append({"chatItem":{"chatId":"2","authorId":"1",
                         "dateSent":str(1700000000000+i),"outgoing":{},
                         "standardMessage":{"text":{"body":body}}}})
        with (source / "main.jsonl").open("wb") as stream:
            for row in rows:
                stream.write(json.dumps(row,separators=(",",":")).encode()+b"\n")
        archive = cls.base / "archive"
        _, result = build_archive(source, archive)
        chat = result.manifest["namespace"] + ":conversation:2"
        bundle = cls.base / "view"
        export_bundle(archive, bundle, ProjectionPolicy((chat,)))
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
        expect(messages.first.locator(".body")).to_have_text("test 000")
        page.locator("#next").click()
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
        page.locator("#page").fill("3")
        page.locator("#go").click()
        expect(messages.first.locator(".body")).to_have_text("test 200")
        page.locator("#zone").fill("America/Boise")
        page.locator("#apply").click()
        expect(messages.first.locator(".time")).to_contain_text("2023")
        page.locator("#from-date").fill("2024-01-01")
        page.locator("#apply").click()
        expect(messages).to_have_count(0)
        expect(page.locator("#results")).to_contain_text("0 matching messages")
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
