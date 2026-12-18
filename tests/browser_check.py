"""可选的浏览器验收。显式运行此文件，需安装 Playwright 和 Google Chrome。"""

from threading import Thread

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import app
from local import RUNTIME


def test_browser(isolated):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}"
    errors = []
    RUNTIME.mkdir(exist_ok=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")

            def signup(name, nickname, width):
                page = browser.new_page(viewport={"width": width, "height": 890})
                page.set_default_timeout(6000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on(
                    "response",
                    lambda r: errors.append(r.url) if r.status >= 400 else None,
                )
                page.goto(url + "/account/register")
                page.fill("[name=username]", name)
                page.fill("[name=nickname]", nickname)
                page.fill("[name=password]", "Browser123")
                page.click("main button")
                page.wait_for_url(url + "/")
                assert page.evaluate("document.body.scrollWidth <= innerWidth")
                return page

            a = signup("reader_a", "青禾", 1366)
            a.screenshot(path=RUNTIME / "home.png")
            a.fill("[name=q]", "三体")
            a.click(".search button")
            a.click(".card a")
            a.get_by_text("读过", exact=True).click()
            a.click('[aria-label="5 星"]')
            a.fill("textarea", "从红岸基地往外看，时间的尺度变了。")
            a.get_by_text("发表短评", exact=True).click()
            a.goto(url + "/shelves")
            a.fill("[name=name]", "宇宙漫游")
            a.click("main button")
            a.select_option("[name=book_id]", "6518605")
            a.fill("[name=note]", "从这里出发")
            a.get_by_text("添加图书").click()
            assert "从这里出发" in a.inner_text("main")
            b = signup("reader_b", "山茶", 390)
            b.screenshot(path=RUNTIME / "mobile.png")
            b.goto(url + "/readers")
            b.get_by_role("button", name="关注", exact=True).click()
            b.goto(url + "/feed")
            assert "时间的尺度" in b.inner_text("main")
            b.locator('main a[href="/books/6518605"]').first.click()
            assert b.evaluate("document.body.scrollWidth <= innerWidth")
            b.click('[aria-label="4 星"]')
            b.get_by_text("有用 · 0", exact=True).click()
            assert "取消有用 · 1" in b.inner_text("main")
            a.goto(url + "/books/6518605")
            assert "4.50" in a.inner_text("main") and "有用 · 1" in a.inner_text("main")
            a.screenshot(path=RUNTIME / "detail.png", full_page=True)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
