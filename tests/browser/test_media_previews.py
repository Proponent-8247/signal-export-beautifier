"""Native passive previews from verified local bytes, never source-controlled markup."""
import base64
import functools
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
import wave
import zlib

from playwright.sync_api import sync_playwright, expect

from signal_export_beautifier.derivative import export_bundle
from signal_export_beautifier.generation import build_archive
from signal_export_beautifier.projection import ProjectionPolicy


def png():
    def chunk(kind, data):
        body=kind+data
        return struct.pack(">I",len(data))+body+struct.pack(">I",zlib.crc32(body))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))
            +chunk(b"IDAT",zlib.compress(b"\x00\x00\x00\xff"))+chunk(b"IEND",b""))


def wav():
    result=io.BytesIO()
    with wave.open(result,"wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x00\x00"*8000)
    return result.getvalue()


# Synthetic 16x16, two-frame VP8 clip, generated from a solid color.
WEBM=base64.b64decode("GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAHwEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHGTbuMU6uEElTDZ1OsggETTbuMU6uEHFO7a1OsggHa7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmoCrXsYMPQkBNgIRMYXZmV0GETGF2ZkSJiECPQAAAAAAAFlSua8iuAQAAAAAAAD/XgQFzxYgAAAAAAAAAAZyBACK1nIN1bmSIgQCGhVZfVlA4g4EBI+ODhB3NZQDgkLCBELqBEJqBAlWwhFW5gQESVMNn0HNzzWPAi2PFiAAAAAAAAAABZ8iYRaOHRU5DT0RFUkSHi0xhdmMgbGlidnB4Z8ihRaOIRFVSQVRJT05Eh5MwMDowMDowMS4wMDAwMDAwMDAAH0O2de3ngQCjvYEAAICwAgCdASoQABAAAEcIhYWImYSIAgICdaoD+AIM/fsA/v9NEv/8SqfxKp/Eqn/xKp/9GH8MP4Yf3hCjqYEB9ACxAQAFEKwAGAAwP/QMAO8A/vJmr/1wH5wH5wH8y3geH4eH4boAHFO7a5G7j7OBALeK94EB8YIBaPCBAw==")


class MediaPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        base=Path(temp.name).resolve()
        source=base/"source"
        source.mkdir()
        (source/"metadata.json").write_bytes(b'{"version":1}\n')
        cls.payloads=[
            png(),wav(),WEBM,
            b"<html><script>window.previewCanary=1</script></html>",
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="window.previewCanary=2"></svg>',
            b"%PDF-1.7\nsynthetic inert test",
            b"\x89PNG\r\n\x1a\n<html><script>window.previewCanary=3</script></html>",
        ]
        pointers=[]
        for data in cls.payloads:
            digest=sha256(data).hexdigest()
            path=source/"files"/digest[:2]
            path.mkdir(parents=True,exist_ok=True)
            # Untrusted source extension and MIME deliberately disagree with most bytes.
            (path/(digest+".html")).write_bytes(data)
            pointers.append({"pointer":{"fileName":"misleading.html","contentType":"image/png",
                "locatorInfo":{"size":len(data),"plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}})
        rows=[{"version":"1"},{"recipient":{"id":"1","self":{}}},
              {"chat":{"id":"2","recipientId":"1"}},
              {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000001","outgoing":{},
                 "standardMessage":{"text":{"body":"synthetic previews"},"attachments":pointers}}},
              {"chatItem":{"chatId":"2","authorId":"1","dateSent":"1700000000002","outgoing":{},
                 "standardMessage":{"text":{"body":"other message"}}}}]
        (source/"main.jsonl").write_bytes(b"".join(json.dumps(row,separators=(",",":")).encode()+b"\n" for row in rows))
        archive=base/"archive"
        _, result=build_archive(source,archive)
        cls.view=base/"view"
        result=export_bundle(archive,cls.view,ProjectionPolicy(
            (result.manifest["namespace"]+":conversation:2",),include_media=True))
        if result.status!="valid-complete":
            raise AssertionError(result.status)
        if len(list((cls.view/"media").iterdir()))!=len(cls.payloads):
            raise AssertionError("Expected exactly one stored file per unique blob")
        for data in cls.payloads:
            if (cls.view/"media"/(sha256(data).hexdigest()+".bin")).read_bytes()!=data:
                raise AssertionError("Original attachment bytes changed")
        cls.api=sync_playwright().start()
        cls.addClassCleanup(cls.api.stop)
        engine=os.environ.get("SEB_BROWSER","chromium")
        if engine not in ("chromium","firefox"):
            raise ValueError("Unsupported engine")
        cls.browser=getattr(cls.api,engine).launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def exercise(self,url,offline):
        context=self.browser.new_context(offline=offline)
        self.addCleanup(context.close)
        page=context.new_page()
        errors, requests=[],[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("request",lambda request:requests.append(request.url))
        page.goto(url)
        card=page.locator("article.message").first
        expect(card.locator("a[download]")).to_have_count(7,timeout=15000)
        expect(card.locator(".media-preview img,.media-preview audio,.media-preview video")).to_have_count(0)
        self.assertFalse(any("/media/" in request for request in requests))
        for i in (4,5,6):
            expect(card.get_by_role("button",name=f"Preview Attachment {i}",exact=True)).to_have_count(0)
        def open_preview(i):
            card.get_by_role("button",name=f"Preview Attachment {i}",exact=True).click()
        open_preview(1)
        expect(card.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
        open_preview(2)
        expect(card.locator("img")).to_have_count(0)
        audio=card.locator("audio")
        expect(audio).to_have_js_property("duration",1,timeout=15000)
        expect(audio).to_have_js_property("paused",True)
        expect(audio).to_have_js_property("controls",True)
        open_preview(3)
        expect(card.locator("audio")).to_have_count(0)
        video=card.locator("video")
        expect(video).to_have_js_property("videoWidth",16,timeout=15000)
        expect(video).to_have_js_property("paused",True)
        expect(video).to_have_js_property("controls",True)
        card.get_by_role("button",name="Close preview",exact=True).click()
        expect(card.locator("video")).to_have_count(0)
        open_preview(7)
        expect(card.get_by_text("Inline preview unavailable; download the original attachment.")).to_be_visible(timeout=15000)
        expect(card.locator("img,audio,video,iframe,object,embed,script")).to_have_count(0)
        self.assertIsNone(page.evaluate("window.previewCanary ?? null"))
        with page.expect_download(timeout=15000) as captured:
            card.locator("a[download]").nth(3).click()
        self.assertEqual(captured.value.path().read_bytes(),self.payloads[3])
        self.assertEqual(page.url,url)
        open_preview(1)
        expect(card.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
        page.locator("#query").fill("other message")
        page.locator("#apply").click()
        expect(page.locator("article.message")).to_have_count(1)
        expect(page.locator("article.message .body")).to_have_text("other message")
        expect(page.locator(".media-preview img,.media-preview audio,.media-preview video")).to_have_count(0)
        self.assertEqual(errors,[])
        prefix=url.rsplit("/",1)[0]+"/"
        self.assertTrue(all(request.startswith(prefix) for request in requests),requests)
        context.close()

    def test_offline_file(self):
        self.exercise((self.view/"export.html").as_uri(),True)

    def test_localhost(self):
        handler=functools.partial(SimpleHTTPRequestHandler,directory=str(self.view))
        with ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.exercise(f"http://127.0.0.1:{server.server_port}/export.html",False)
            finally:
                server.shutdown()
                thread.join(timeout=5)
