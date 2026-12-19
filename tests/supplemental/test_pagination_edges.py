"""Supplemental implementer checks; exact candidate assets are not modified."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path.cwd() / "tests" / "browser"))
from test_media_previews import MediaPreviewTests
from playwright.sync_api import expect


class PaginationEdges(MediaPreviewTests):
    def test_pending_changes_and_invalid_size(self):
        with self.browser.new_context(offline=True) as context:
            page=context.new_page()
            errors=[]
            page.on("pageerror",lambda error:errors.append(str(error)))
            page.goto((self.view/"export.html").as_uri())
            expect(page.locator("#messages article.message")).to_have_count(100)
            cards=page.locator("#attachments .attachment-card")
            status=page.locator("#attachment-results")
            size=page.locator("#attachment-page-size")
            # All events occur within one JS turn, before asynchronous chunk scans resume.
            page.evaluate("""() => {
                const by=id=>document.getElementById(id);
                const change=(id,value)=>{
                    by(id).value=value;
                    by(id).dispatchEvent(new Event("change",{bubbles:true}));
                };
                by("show-attachments").click();
                if(!by("attachment-results").textContent.includes("Indexing"))
                    throw Error("expected pending scan");
                change("attachment-page-size","500");
                change("attachment-type","img");
                change("attachment-page-size","25");
            }""")
            expect(status).to_contain_text("507 matching attachments")
            expect(status).to_contain_text("Showing 1–25 of 507")
            expect(size).to_have_value("25")
            expect(cards).to_have_count(25)
            for value in ("0","-1","1000","1.5","Infinity","all",""):
                size.evaluate("""(select,value)=>{
                    const option=document.createElement("option");
                    option.value=value;option.textContent=value;
                    select.append(option);
                    select.value=value;
                    select.dispatchEvent(new Event("change",{bubbles:true}));
                    option.remove();
                }""",value)
                expect(size).to_have_value("25")
                expect(cards).to_have_count(25)
                expect(status).to_contain_text("Showing 1–25 of 507")
            cards.first.get_by_role("button",name="Preview Attachment 1",exact=True).click()
            expect(cards.first.locator("img")).to_have_js_property("naturalWidth",1)
            # Rapid consecutive renders must commit only the latest page.
            page.evaluate("""() => {
                const select=document.getElementById("attachment-page-size");
                for(const value of ["500","250","50"]){
                    select.value=value;
                    select.dispatchEvent(new Event("change",{bubbles:true}));
                }
            }""")
            expect(size).to_have_value("50")
            expect(cards).to_have_count(50)
            expect(status).to_contain_text("Showing 1–50 of 507")
            expect(page.locator("#attachments img,#attachments video,#attachments audio")).to_have_count(0)
            expect(page.locator("#attachment-type")).to_have_value("img")
            page.evaluate("""() => {
                document.getElementById("show-attachments").click();
                document.getElementById("show-messages").click();
            }""")
            expect(page.locator("#messages article.message")).to_have_count(100)
            expect(page.locator("#attachment-panel")).to_be_hidden()
            expect(cards).to_have_count(0)
            page.locator("#show-attachments").click()
            expect(status).to_contain_text("507 matching attachments")
            expect(cards).to_have_count(50)
            expect(page.locator("#messages article.message")).to_have_count(0)
            self.assertEqual(errors,[])
            print("Invalid limits refused; in-flight scan/render/view changes and preview cleanup passed")


if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([
        PaginationEdges("test_pending_changes_and_invalid_size")]))
    raise SystemExit(not result.wasSuccessful())
