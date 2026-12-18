"""Measure real offline browser latency on the generated full-size view."""
import math
import time
from playwright.sync_api import sync_playwright


def p95(samples):
    return sorted(samples)[math.ceil(0.95*len(samples))-1]


def measure(view,count):
    if count<10000:
        raise ValueError("latency workload requires at least 10000 messages")
    with sync_playwright() as api:
        for engine in ("chromium","firefox"):
            with getattr(api,engine).launch(headless=True) as browser:
                with browser.new_context(offline=True) as context:
                    page=context.new_page()
                    errors=[]
                    page.on("pageerror",lambda error:errors.append(str(error)))
                    start=time.perf_counter()
                    page.goto((view/"export.html").as_uri())
                    page.wait_for_function("document.querySelectorAll('#messages article.message').length === 100")
                    startup=(time.perf_counter()-start)*1000
                    search,page_times=[],[]
                    max_rows=0
                    # Distinct uncached pages, and exact single-result searches spanning the archive.
                    for n in range(20):
                        target=(count-1)*n//19
                        value=f"Synthetic record {target:09d}"
                        page.locator("#query").fill(value)
                        start=time.perf_counter()
                        page.locator("#apply").evaluate("(button)=>button.click()")
                        page.wait_for_function("(value)=>document.querySelectorAll('#messages article.message').length===1 && document.querySelector('#messages .body')?.textContent===value",arg=value,polling="raf")
                        search.append((time.perf_counter()-start)*1000)
                        page.locator("#clear").evaluate("(button)=>button.click()")
                        page.wait_for_function("document.querySelectorAll('#messages article.message').length===100",polling="raf")
                        index=min(count//100-1,(n*47+3)%(count//100))
                        page.locator("#page").fill(str(index+1))
                        expected=f"Synthetic record {index*100:09d}"
                        start=time.perf_counter()
                        page.locator("#go").evaluate("(button)=>button.click()")
                        page.wait_for_function("(value)=>document.querySelectorAll('#messages article.message').length===100 && document.querySelector('#messages .body')?.textContent===value",arg=expected,polling="raf")
                        page_times.append((time.perf_counter()-start)*1000)
                        max_rows=max(max_rows,page.locator("#messages article.message").count())
                    result={"engine":engine,"version":browser.version,"samples":len(search),
                            "startup_ms":startup,"search_p95_ms":p95(search),
                            "page_p95_ms":p95(page_times),"max_message_rows":max_rows,
                            "page_errors":len(errors)}
                    result["within_limits"]=result["search_p95_ms"]<=1000 and result["page_p95_ms"]<=500 and max_rows<=500 and not errors
                    yield result
