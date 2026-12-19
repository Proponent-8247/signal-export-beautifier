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
        # Attachment references in nested revisions, another selected conversation,
        # and an unselected conversation in a later chunk. Repeated blobs remain
        # distinct references but occupy a single stored object.
        rows[-1]["chatItem"]["revisions"]=[{
            "chatId":"2","authorId":"1","dateSent":"1699999999000","outgoing":{},
            "standardMessage":{"text":{"body":"older revision"}},
            "revisions":[{
                "chatId":"2","authorId":"1","dateSent":"1699999998000","outgoing":{},
                "standardMessage":{"text":{"body":"nested gallery revision"},
                                   "attachments":[pointers[0]]*505}}]}]
        for i in range(260):
            rows.append({"chatItem":{"chatId":"2","authorId":"1","dateSent":str(1700000000003+i),
                "outgoing":{},"standardMessage":{"text":{"body":f"gallery filler {i}"}}}})
        private=b"UNSELECTED_GALLERY_CANARY"
        digest=sha256(private).hexdigest()
        hidden=source/"files"/digest[:2]
        hidden.mkdir(parents=True,exist_ok=True)
        (hidden/(digest+".bin")).write_bytes(private)
        rows.extend([
            {"recipient":{"id":"3","contact":{"profileGivenName":"Scoped Other"}}},
            {"recipient":{"id":"4","contact":{"profileGivenName":"UNSELECTED_GALLERY_CANARY"}}},
            {"chat":{"id":"3","recipientId":"3"}},
            {"chat":{"id":"4","recipientId":"4"}},
            {"chatItem":{"chatId":"3","authorId":"3","dateSent":"1700000001000","incoming":{},
                "standardMessage":{"text":{"body":"second scoped conversation"},"attachments":[pointers[1]]}}},
            {"chatItem":{"chatId":"4","authorId":"4","dateSent":"1700000001001","incoming":{},
                "standardMessage":{"text":{"body":"UNSELECTED_GALLERY_CANARY"},"attachments":[
                    {"pointer":{"locatorInfo":{"size":len(private),
                        "plaintextHash":base64.b64encode(bytes.fromhex(digest)).decode()}}}]}}},
        ])
        (source/"main.jsonl").write_bytes(b"".join(json.dumps(row,separators=(",",":")).encode()+b"\n" for row in rows))
        archive=base/"archive"
        _, result=build_archive(source,archive)
        cls.view=base/"view"
        selected=tuple(result.manifest["namespace"]+":conversation:"+v for v in ("2","3"))
        cls.no_media=base/"without-media"
        assert export_bundle(archive,cls.no_media,ProjectionPolicy(selected), original_source=source).status=="valid-complete"
        result=export_bundle(archive,cls.view,ProjectionPolicy(selected,include_media=True), original_source=source)
        if result.status!="valid-complete":
            raise AssertionError(result.status)
        if len(list((cls.view/"media").iterdir()))!=len(cls.payloads):
            raise AssertionError("Expected exactly one stored file per unique blob")
        for data in cls.payloads:
            if (cls.view/"media"/(sha256(data).hexdigest()+".bin")).read_bytes()!=data:
                raise AssertionError("Original attachment bytes changed")
        assert not (cls.view/"media"/(digest+".bin")).exists()
        assert not (cls.no_media/"media").exists()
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
        page.locator("#auto-media").uncheck()
        card=page.locator("article.message").first
        expect(card.locator("a[download]")).to_have_count(7,timeout=15000)
        expect(card.locator(".media-preview img,.media-preview audio,.media-preview video")).to_have_count(0)
        expect(page.locator(".auto-media img,.auto-media video,.auto-media audio")).to_have_count(0)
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

    def exercise_gallery(self,url,offline):
        context=self.browser.new_context(offline=offline)
        self.addCleanup(context.close)
        page=context.new_page()
        errors,requests=[],[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("request",lambda request:requests.append(request.url))
        page.goto(url)
        page.locator("#auto-media").uncheck()
        expect(page.locator("#messages article.message").first).to_be_visible(timeout=15000)
        page.locator("#query").fill("nonexistent gallery search")
        page.locator("#apply").click()
        expect(page.locator("#messages article.message")).to_have_count(0)
        page.locator("#show-attachments").click()
        cards=page.locator("#attachments .attachment-card")
        expect(page.locator("#message-panel")).to_be_hidden()
        expect(page.locator("#attachment-results")).to_contain_text("513 matching attachments",timeout=15000)
        expect(cards).to_have_count(100)
        expect(cards.locator("a[download]")).to_have_count(100)
        expect(page.locator("#attachments img,#attachments video,#attachments audio")).to_have_count(0)
        expect(page.locator(".auto-media img,.auto-media video,.auto-media audio")).to_have_count(0)
        expect(page.locator("body")).not_to_contain_text("UNSELECTED_GALLERY_CANARY")
        cards.first.get_by_role("button",name="Preview Attachment 1",exact=True).click()
        expect(cards.first.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
        cards.nth(1).get_by_role("button",name="Preview Attachment 2",exact=True).click()
        expect(cards.first.locator("img")).to_have_count(0)
        expect(cards.nth(1).locator("audio")).to_have_js_property("paused",True)
        sizes=page.locator("#attachment-page-size")
        expect(sizes).to_have_value("100")
        self.assertEqual(sizes.locator("option").all_text_contents(),["25","50","100","250","500"])
        page.locator("#attachment-next").click()
        expect(cards).to_have_count(100)
        expect(page.locator("#attachment-results")).to_contain_text("Showing 101–200 of 513")
        sizes.select_option("25")
        expect(cards).to_have_count(25)
        expect(page.locator("#attachment-results")).to_contain_text("Page 5 of 21")
        expect(page.locator("#attachment-results")).to_contain_text("Showing 101–125 of 513")
        expect(page.locator("#attachments img,#attachments video,#attachments audio")).to_have_count(0)
        page.locator("#attachment-previous").click()
        expect(page.locator("#attachment-results")).to_contain_text("Showing 76–100 of 513")
        page.locator("#attachment-next").click()
        expect(page.locator("#attachment-results")).to_contain_text("Showing 101–125 of 513")
        page.locator("#attachment-page").fill("21")
        page.locator("#attachment-go").click()
        expect(cards).to_have_count(13)
        expect(page.locator("#attachment-results")).to_contain_text("Showing 501–513 of 513")
        expect(page.locator("#attachment-next")).to_be_disabled()
        page.locator("#attachment-page").fill("22")
        page.locator("#attachment-go").click()
        expect(cards).to_have_count(13)
        expect(page.locator("#attachment-results")).to_contain_text("Page 21 of 21")
        sizes.select_option("500")
        expect(cards).to_have_count(13)
        expect(page.locator("#attachment-results")).to_contain_text("Page 2 of 2")
        page.locator("#attachment-previous").click()
        expect(cards).to_have_count(500)
        expect(cards.locator("a[download]")).to_have_count(500)
        expect(page.locator("#attachment-previous")).to_be_disabled()
        expect(page.locator("#attachments img,#attachments video,#attachments audio")).to_have_count(0)
        page.locator("#attachment-next").click()
        expect(cards).to_have_count(13)
        expect(page.locator("#attachments img,#attachments video,#attachments audio")).to_have_count(0)
        expect(cards.last).to_contain_text("Scoped Other")
        expect(cards.first).to_contain_text("From revision history")
        cards.first.get_by_role("button",name="Jump to message").click()
        expect(page.locator("#attachment-panel")).to_be_hidden()
        revision=page.locator(".revision.highlight")
        expect(revision).to_contain_text("nested gallery revision")
        section=revision.locator(".collection").first
        expect(section.locator("summary")).to_have_text("Attachments (505)")
        section.locator("summary").click()
        expect(section.locator("a[download]")).to_have_count(16)
        section.get_by_role("button",name="Next attachments").click()
        expect(section.locator("a[download]")).to_have_count(16)
        section.locator("summary").click()
        expect(section.locator("a[download]")).to_have_count(0)
        page.locator("#show-attachments").click()
        expect(page.locator("#attachment-results")).to_contain_text("512 matching attachments")
        expect(sizes).to_have_value("500")
        sizes.select_option("50")
        expect(cards).to_have_count(50)
        expect(page.locator("#attachment-results")).to_contain_text("Page 1 of 11")
        sizes.select_option("250")
        expect(cards).to_have_count(250)
        page.locator("#conversation").select_option("")
        expect(page.locator("#attachment-results")).to_contain_text("513 matching attachments")
        expect(sizes).to_have_value("250")
        expect(cards).to_have_count(250)
        sizes.select_option("100")
        expect(cards).to_have_count(100)
        for kind,count in (("img",507),("audio",2),("video",1),("file",3),("unavailable",0)):
            page.locator("#attachment-type").select_option(kind)
            expect(page.locator("#attachment-results")).to_contain_text(f"{count} matching attachments")
            expect(cards).to_have_count(min(100,count))
            if kind=="img":
                sizes.select_option("25")
                expect(cards).to_have_count(25)
                cards.last.locator("button[data-preview]").click()
                expect(cards.last.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
                cards.last.get_by_role("button",name="Actual size").click()
                expect(cards.last.locator("img")).to_have_class("actual-size")
                cards.last.get_by_role("button",name="Next image").click()
                expect(page.locator("#attachment-results")).to_contain_text("Showing 26–50 of 507")
                expect(cards.first.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
                cards.first.get_by_role("button",name="Previous image").click()
                expect(page.locator("#attachment-results")).to_contain_text("Showing 1–25 of 507")
                expect(cards.last.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
                sizes.select_option("100")
                expect(cards).to_have_count(100)
                page.locator("#attachment-next").click()
                expect(page.locator("#attachment-results")).to_contain_text("Showing 101–200 of 507")
                sizes.select_option("50")
                expect(cards).to_have_count(50)
                expect(page.locator("#attachment-type")).to_have_value("img")
                expect(page.locator("#attachment-results")).to_contain_text("Showing 101–150 of 507")
                sizes.select_option("100")
                expect(cards).to_have_count(100)
                expect(page.locator("#attachment-results")).to_contain_text("Showing 101–200 of 507")
            if kind=="unavailable":
                expect(page.locator("#attachment-results")).to_contain_text("Showing 0–0 of 0")
                sizes.select_option("25")
                expect(cards).to_have_count(0)
                expect(page.locator("#attachment-next")).to_be_disabled()
                sizes.select_option("100")
            if kind=="file":
                expect(cards.locator("iframe,object,embed,img,script,audio,video")).to_have_count(0)
                expect(cards.get_by_role("button",name="Preview",exact=False)).to_have_count(0)
                with page.expect_download(timeout=15000) as captured:
                    cards.first.locator("a[download]").click()
                self.assertEqual(captured.value.path().read_bytes(),self.payloads[3])
        page.locator("#attachment-type").select_option("")
        expect(cards).to_have_count(100)
        cards.first.get_by_role("button",name="Preview Attachment 1",exact=True).click()
        expect(cards.first.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
        page.locator("#show-messages").click()
        expect(page.locator("#attachments .attachment-card")).to_have_count(0)
        expect(page.locator("#messages article.message")).to_have_count(100)
        self.assertIsNone(page.evaluate("window.previewCanary ?? null"))
        self.assertEqual(errors,[])
        prefix=url.rsplit("/",1)[0]+"/"
        self.assertTrue(all(request.startswith(prefix) for request in requests),requests)
        context.close()

    def test_gallery_file(self):
        self.exercise_gallery((self.view/"export.html").as_uri(),True)

    def test_gallery_localhost(self):
        handler=functools.partial(SimpleHTTPRequestHandler,directory=str(self.view))
        with ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.exercise_gallery(f"http://127.0.0.1:{server.server_port}/export.html",False)
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_automatic_viewport_media_and_release(self):
        context=self.browser.new_context(offline=True,viewport={"width":1280,"height":900})
        self.addCleanup(context.close)
        page=context.new_page()
        errors=[]
        requests=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("request",lambda request:requests.append(request.url))
        url=(self.view/"export.html").as_uri()
        page.goto(url)
        expect(page.locator("#auto-media")).to_be_checked()
        first=page.locator("#messages .auto-media[data-tag=img]").first
        first.scroll_into_view_if_needed()
        expect(first.locator("img")).to_have_js_property("naturalWidth",1,timeout=15000)
        page.locator("#show-attachments").click()
        expect(page.locator("#messages .auto-media")).to_have_count(0)
        page.locator("#attachment-type").select_option("img")
        page.locator("#attachment-page-size").select_option("500")
        cards=page.locator("#attachments .attachment-card")
        expect(cards).to_have_count(500,timeout=15000)
        cards.first.scroll_into_view_if_needed()
        expect(cards.first.locator(".auto-media img")).to_have_js_property("naturalWidth",1,timeout=15000)
        self.assertLessEqual(page.locator(".auto-media img,.auto-media video,.auto-media audio").count(),12)
        cards.nth(490).scroll_into_view_if_needed()
        expect(cards.nth(490).locator(".auto-media img")).to_have_js_property("naturalWidth",1,timeout=15000)
        expect(cards.first.locator(".auto-media img")).to_have_count(0,timeout=15000)
        self.assertLessEqual(page.locator(".auto-media img,.auto-media video,.auto-media audio").count(),12)
        page.locator("#auto-media").uncheck()
        expect(page.locator(".auto-media img,.auto-media video,.auto-media audio")).to_have_count(0)
        cards.nth(490).get_by_role("button",name="Preview Attachment 1",exact=True).click()
        expect(cards.nth(490).locator(".media-preview img")).to_have_js_property("naturalWidth",1,timeout=15000)
        page.locator("#auto-media").check()
        page.locator("#show-files").click()
        expect(page.locator("#attachments .attachment-card")).to_have_count(3,timeout=15000)
        expect(page.locator(".auto-media img,.auto-media video,.auto-media audio,.media-preview img")).to_have_count(0)
        expect(page.locator("#attachments iframe,#attachments object,#attachments embed,#attachments script")).to_have_count(0)
        self.assertIsNone(page.evaluate("window.previewCanary ?? null"))
        self.assertEqual(errors,[])
        self.assertTrue(all(request.startswith(url.rsplit("/",1)[0]+"/") for request in requests),requests)

    def test_gallery_excluded_media(self):
        context=self.browser.new_context(offline=True)
        self.addCleanup(context.close)
        page=context.new_page()
        page.goto((self.no_media/"export.html").as_uri())
        page.locator("#show-attachments").click()
        expect(page.locator("#attachment-notice")).to_contain_text("Media was not included")
        expect(page.locator("#attachment-results")).to_contain_text("513 matching attachments")
        cards=page.locator("#attachments .attachment-card")
        expect(cards).to_have_count(100)
        expect(cards.first).to_contain_text("not-requested")
        expect(cards.locator("a[download]")).to_have_count(0)
        expect(cards.get_by_role("button",name="Preview",exact=False)).to_have_count(0)
        page.locator("#attachment-type").select_option("unavailable")
        expect(page.locator("#attachment-results")).to_contain_text("513 matching attachments")
        page.locator("#attachment-page-size").select_option("500")
        expect(cards).to_have_count(500)
        expect(cards.locator("a[download]")).to_have_count(0)
        page.locator("#attachment-next").click()
        expect(cards).to_have_count(13)
        expect(cards.locator("a[download]")).to_have_count(0)
        expect(page.locator("#attachment-next")).to_be_disabled()
        expect(page.locator("#attachment-results")).to_contain_text("Showing 501–513 of 513")
        context.close()
