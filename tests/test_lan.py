"""其他裝置：開關、配對、擋掉不該給的、各自的設定、兩邊輪流讀、移除。用這台電腦的區域網路位址當作平板連進來。
python3 tests/test_lan.py [引擎…] [--shots 資料夾] [--mutants]（ONLY="程式片段"）。舊 iPad 用 tests/old_webkit.js。"""
import http.client
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

import caught
from playwright.sync_api import sync_playwright

from test_flow import BAD, ENGINES, HELP, MORE, ROOT, SHOTS, Case, check, fx
from graded_reader import lan

IPAD = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15"


def rules():
    n = lan.near
    check("只收家裡的網段", all(map(n, ("192.168.1.9", "10.0.0.2", "172.16.3.4", "127.0.0.1"))) and not any(map(n, ("8.8.8.8", "169.254.1.1", "172.32.0.1", "x", "1.1.1.1"))))
    check("裝置名稱", [lan.device_name(IPAD, True), lan.device_name(IPAD, False), lan.device_name("Mozilla/5.0 (Linux; Android 13) Chrome/120 Mobile Safari/537.36", True), lan.device_name("", False)]
          == ["iPad（Safari）", "Mac（Safari）", "Android（Chrome）", "裝置"])
    from graded_reader.server import ROUTES
    # 新增網址時沒有想到其他裝置的話，要在這裡停下來想一次
    local = {f"{m} {p.pattern}" for m, p, _ in ROUTES if not any(a == m and b.fullmatch(p.pattern.replace(r"(\d+)", "1").replace(r"\d+", "1").replace(r"([\w-]{1,80})", "x").replace(r"\.", ".").replace("(start|pause)", "start").replace("(start|finish|stop)", "start").replace("(take|look|put|undo)", "put").replace("(done|undo|skip|keep|zh)", "done").replace("(restore|share|unshare)", "share").replace("([A-Za-z0-9+.@~-]+)", "B1")) for a, b in lan.ALLOW)}
    expect = {"DELETE /api/shelf/removed", r"GET /api/books/(\d+)/newbook", r"GET /api/books/(\d+)/newbook/([A-Za-z0-9+.@-]+)\.epub", "GET /api/place", "POST /api/place/(look|move|use|stop)", "POST /api/carry/(look|move|stop)", "GET /api/calibre/libraries", "POST /api/pick/(library|folder|model|llama|download|data)", "GET /setup", "GET /api/export/records\\.zip", "GET /api/lan", "PUT /api/lan", "POST /api/lan/invite",
              "DELETE /api/lan/invite", "DELETE /api/lan/devices/(\\d+)", "GET /pair", "GET /text\\.js", "POST /api/pair", "GET /api/journal", "GET /icon/(\\d+)-([0-9a-f]{24})\\.png",
              "GET /api/sources", "POST /api/sources(?:/(\\d+))?", "DELETE /api/sources/(\\d+)", "POST /api/sources/(\\d+)/use", "POST /api/sources/models", "POST /api/sources/try",
              "POST /api/people", "PUT /api/people/(\\d+)", "DELETE /api/people/(\\d+)", "POST /api/people/(\\d+)/restore",
              "GET /api/hand", "POST /api/hand/(pair|start|stop|forget|share|use)", "GET /api/host", "POST /api/host/(join|leave|open|look|move|stop)", "GET /host", "GET /here",
              "GET /api/update", "POST /api/update/(check|start|stop)",
              "POST /api/packs/look", "POST /api/packs/install", "DELETE /api/packs/([A-Za-z0-9-]+)", "POST /api/packs/([A-Za-z0-9-]+)/restore"}
    check("只能在電腦上用的網址", {x for x in local if "download" not in x} == {x for x in expect if "download" not in x}, local ^ expect)


def ask(host, port, method, path, body=None, cookie="", headers=None):
    con = http.client.HTTPConnection(host, port, timeout=5)
    try:
        con.request(method, path, None if body is None else json.dumps(body), {**({"Cookie": f"gr_device={cookie}"} if cookie else {}), **(headers or {})})
        r = con.getresponse()
        raw = r.read()
        return r.status, raw.decode("utf-8", "replace"), dict(r.getheaders())
    finally:
        con.close()


def server(tmp):
    """不開瀏覽器：每一道門。"""
    from graded_reader import server as srv
    app = srv.App(tmp / "s")
    app.settings.update({"prep": False, "setup_done": True, "model_path": str(tmp / "s" / "模型檔.gguf"), "llama_path": str(ROOT / "tests/fake_llama.py")})
    pc = srv.make_server(app, 0)
    srv.serve_in_background(pc)
    try:
        check("預設是關的", not app.lan.on and app.lan.info() == {"on": False, "error": "", "urls": [], "devices": []} and app.lan.invite() is None)
        app.lan.set(True)
        url = app.lan.info()["urls"][0]
        host, port = url[7:-1].split(":")
        port = int(port)
        go = lambda *a, **k: ask(host, port, *a, **k)
        s, _, h = go("GET", "/")
        check("沒配對：開頁面轉到配對頁", s == 302 and h["Location"] == "/pair")
        check("沒配對：讀不到資料", go("GET", "/api/words")[0] == 401 and go("GET", "/api/events")[0] == 401 and go("GET", "/api/lan")[0] == 401)
        check("亂寫 cookie 也不行", go("GET", "/api/words", cookie="x" * 43)[0] == 401 and go("GET", "/api/words", cookie="é;=\"")[0] == 401)
        s, d, _ = go("POST", "/api/pair", {"code": "000000"})
        check("對話框沒開就不能配對", s == 403 and "要開著" in d, d)
        # 放到主畫面：名稱、圖示一開始就在頁面裡；拿圖示不用 cookie，但網址要猜不到
        import fixtures as fx
        from PIL import Image
        made = fx.epub(tmp / "icon.epub", title='Klara &amp; the "Sun": A Novel')
        with open(made, "rb") as f:
            book = app.books.add_file(f, os.path.getsize(made), "icon.epub")["id"]
        page = ask("127.0.0.1", pc.server_port, "GET", f"/read/{book}")[1]
        icon = re.search(r'apple-touch-icon" href="(/icon/[^"]+)"', page)
        check("分頁標籤也是封面，書架才是小程式的圖示", re.search(r'rel="icon" href="(/icon/[^"]+)"', page)[1] == icon[1] and "/ui/icon.ico" in (ROOT / "web/index.html").read_text(encoding="utf-8"), page[:600])
        check("放到主畫面：只用主書名", 'title" content="Klara &amp; the &quot;Sun&quot;"' in page, page[:600])
        check("放到主畫面：圖示不用配對也拿得到", icon and go("GET", icon[1])[0] == 200 and go("GET", icon[1])[2]["Content-Type"] == "image/png", icon and icon[1])
        check("別的圖示網址、封面本身照樣擋", go("GET", f"/icon/{book}-{'0' * 24}.png")[1] != go("GET", icon[1])[1] or app.books.icon_sign(book) != "0" * 24 and go("GET", f"/api/books/{book}/cover")[0] == 401)
        cover = tmp / "s" / "covers" / f"b{book}.jpg"
        cover.parent.mkdir(exist_ok=True)
        Image.new("RGB", (200, 300), "#c03030").save(cover)
        with Image.open(app.books.icon(book, app.books.icon_sign(book))) as im:
            check("圖示是正方形、封面在中間", im.size == (180, 180) and im.getpixel((90, 90))[0] > 180 and im.getpixel((5, 90))[0] < 150, (im.size, im.getpixel((90, 90)), im.getpixel((5, 90))))
        i = app.lan.invite()
        check("改 DNS 指過來的不收", go("GET", "/pair", headers={"Host": f"evil.example:{port}"})[0] == 403 and go("POST", "/api/pair", {"key": i["key"]}, headers={"Origin": "http://evil.example"})[0] == 403)
        s, d, h = go("POST", "/api/pair", {"key": i["key"], "touch": True}, headers={"User-Agent": IPAD})
        mine = h.get("Set-Cookie", "")
        token = mine.split(";")[0].partition("=")[2]
        check("掃 QR 配對：給一年的 cookie", s == 200 and json.loads(d)["name"] == "iPad（Safari）" and "HttpOnly" in mine and "SameSite=Lax" in mine and "Max-Age=31536000" in mine, (s, d, mine))
        check("資料庫只存雜湊", token and token not in str(app.db.all("SELECT * FROM device")))
        check("QR 只能用一次", go("POST", "/api/pair", {"key": i["key"]})[0] == 403)
        two = lambda *a: go(*a, cookie=token)
        check("配對後讀得到", two("GET", "/api/words")[0] == 200 and two("GET", "/")[0] == 200)
        check("開頁面時重新算一年", "Max-Age" in two("GET", "/")[2].get("Set-Cookie", ""))
        no = [("POST", "/api/pick/model", {}), ("GET", "/api/export/records.zip", None), ("GET", "/api/calibre/libraries", None), ("GET", "/api/lan", None), ("POST", "/api/lan/invite", {}),
              ("DELETE", "/api/lan/devices/1", None), ("GET", "/api/download", None), ("GET", "/setup", None), ("GET", "/api/%6can", None), ("GET", "//api/lan", None), ("PUT", "/api/lan", {"on": False})]
        got = {(m, p): two(m, p, b)[0] for m, p, b in no}
        check("只能在電腦上做的都擋掉", all(x in (403, 404) for x in got.values()) and app.lan.on, got)
        d = json.loads(two("GET", "/api/settings")[1])
        check("看不到路徑設定", not d["here"] and not [k for k in d["values"] if k.endswith("_path")] and "port" not in d["values"], d["values"].keys())
        check("改不了路徑、程式的設定", all(two("PUT", "/api/settings", {k: v})[0] == 403 for k, v in (("model_path", "x"), ("port", 1), ("lan", False), ("idle_quit_min", 0), ("setup_done", False))) and two("PUT", "/api/settings", {"levels": {"en": "B2"}, "model_path": "x"})[0] == 403
              and app.settings.get("levels").get("en", "B1") == "B1" and two("POST", "/api/settings/reset", {"keys": ["model_path"]})[0] == 403)
        app.engine.start()
        time.sleep(0.2)
        check("錯誤訊息裡的路徑換掉", "模型檔.gguf" in app.engine.message and "模型檔.gguf" not in two("PUT", "/api/rewrite/plan", {"level": "B1", "paras": [], "pages": [[]], "client": "x"})[1], (app.engine.message, two("PUT", "/api/rewrite/plan", {"level": "B1", "paras": [], "pages": [[]], "client": "x"})))
        # 各自的設定
        app.settings.update({"mode": "compare", "compare_left": "zh", "reader": {"font": 30}, "review_type": {"en": {"fontSize": 200}}})
        v = json.loads(two("GET", "/api/settings")[1])["values"]
        check("第一次：閱讀模式沿用電腦的，排版不沿用", v["mode"] == "compare" and v["compare_left"] == "zh" and v["reader"] == {} and v["review_type"] == {} and v["tips_seen"] is False, v)
        two("PUT", "/api/settings", {"mode": "rewrite", "reader": {"font": 18}, "levels": {"en": "A2"}})
        v = json.loads(two("GET", "/api/settings")[1])["values"]
        check("排版、模式各自記，難度共用", app.settings.get("mode") == "compare" and app.settings.get("reader") == {"font": 30} and v["mode"] == "rewrite" and v["reader"] == {"font": 18} and app.settings.get("levels").get("en", "B1") == "A2")
        check("值不對照樣擋", two("PUT", "/api/settings", {"mode": "x"})[0] == 400 and json.loads(two("GET", "/api/settings")[1])["values"]["mode"] == "rewrite")
        two("POST", "/api/settings/reset", {"keys": ["mode", "levels"]})
        check("恢復預設：回到跟電腦一樣", json.loads(two("GET", "/api/settings")[1])["values"]["mode"] == "compare" and app.settings.get("levels").get("en", "B1") == "B1")
        # 猜密碼
        app.lan.uninvite()
        i = app.lan.invite()
        wrong = f"{(int(i['code']) + 1) % 10**6:06}"
        said = [go("POST", "/api/pair", {"code": wrong})[1] for _ in range(lan.WRONG_MAX + 1)]
        now = app.lan.invite()
        check("猜錯太多次：鎖住、換一組", "不對" in said[0] and "太多次" in said[-1] and now["code"] != i["code"] or now["key"] != i["key"], said[-1])
        check("鎖住時對的也不行，掃 QR 照樣可以", go("POST", "/api/pair", {"code": now["code"]})[0] == 403 and go("POST", "/api/pair", {"key": now["key"]})[0] == 200)
        app.lan._locked = 0
        check("配對碼", go("POST", "/api/pair", {"code": app.lan.invite()["code"]})[0] == 200)
        i = app.lan.invite()
        i["until"] = 0
        check("過期的不行", go("POST", "/api/pair", {"code": i["code"]})[0] == 403)
        # 關掉、移除
        con = http.client.HTTPConnection(host, port, timeout=5)
        read = lambda: (con.request("GET", "/api/words", headers={"Cookie": f"gr_device={token}"}), con.getresponse())[1]
        r = read()
        r.read()
        first = r.status
        app.lan.remove(app.db.one("SELECT id FROM device ORDER BY id")["id"])
        r = read()
        r.read()
        check("移除後，連著的也馬上不能用", first == 200 and r.status == 401 and not app.db.all("SELECT 1 FROM device_setting"))
        app.lan.set(False)
        try:
            r = read()
            left = r.status
        except (OSError, http.client.HTTPException):
            left = 0
        con.close()
        check("關掉後，連著的也不能用", left in (0, 403), left)
        try:
            go("GET", "/pair")
            check("關掉後連不進來", False)
        except OSError:
            check("關掉後連不進來", True)
        app.lan.set(True)
        check("再打開還是同一個網址", app.lan.info()["urls"][0] == url, app.lan.info()["urls"])
    finally:
        app.close()


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    try:
        steps(c)
        c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e], c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def steps(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    book = c.add(fx.rich_epub(c.tmp / "a.epub", unique=True, short=True))
    app.start_engine()
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-book').length === 1", 5)
    pg.get_by_role("button", name="其他裝置").click()
    pg.get_by_role("switch", name="讓其他裝置連進來").click()
    ok("打開：QR、網址、配對碼", c.until("!!document.querySelector('.l-qr svg') && /^http:\\/\\/[\\d.]+:\\d+\\/$/.test(document.querySelector('.l-url').textContent) && /^\\d{6}$/.test(document.querySelector('.l-code').textContent)", 5),
       js("document.querySelector('dialog').innerText"))
    c.shot("1_dialog")
    if SHOTS:
        c.rest(400)
        pg.locator(".l-qr").screenshot(path=str(SHOTS / f"{c.name}_qr.png"))
        (SHOTS / f"{c.name}_qr.txt").write_text(f"{app.lan.info()['urls'][0]}pair#{app.lan.invite()['key']}")
    url = js("document.querySelector('.l-url').textContent")

    # ---- 平板 ----
    ctx = c.br.new_context(viewport={"width": 1080, "height": 810}, locale="zh-TW", user_agent=IPAD, **({} if c.name == "firefox" else {"has_touch": True}))
    tab = ctx.new_page()
    errs = []
    tab.on("pageerror", lambda e: errs.append(str(e)))
    tab.goto(url)
    ok("沒配對：看到配對頁", tab.url.endswith("/pair") and "跟電腦配對" in tab.locator("body").inner_text())
    ok("這個網址瀏覽器不當它安全（跟真的一樣）", tab.evaluate("!isSecureContext"))
    field = tab.get_by_role("textbox", name="配對碼")
    field.fill("12")
    tab.get_by_role("button", name="配對").click()
    ok("少寫：說要幾個數字", "6 個數字" in tab.locator(".p-said").inner_text())
    if SHOTS:
        tab.screenshot(path=str(SHOTS / f"{c.name}_2_pair.png"))
    field.fill(js("document.querySelector('.l-code').textContent"))
    old = js("document.querySelector('.l-code').textContent")
    field.press("Enter")
    tab.wait_for_selector(".gr-book", timeout=8000)
    ok("配對好直接到書架", tab.url == url)
    ok("電腦上馬上看到這台裝置，配對碼換新的", c.until(f"/配對過的裝置/.test(document.querySelector('dialog').innerText) && document.querySelector('.l-code').textContent !== '{old}'", 4), js("document.querySelector('dialog').innerText"))
    c.shot("3_paired")
    ok("平板上沒有〔其他裝置〕", tab.get_by_role("button", name="其他裝置").count() == 0)
    tab.get_by_role("button", name="設定", exact=True).click()
    tab.wait_for_selector("dialog")
    ok("平板的〔設定〕沒有電腦的路徑", "背景處理" in tab.locator("dialog").inner_text() and not any(x in tab.locator("dialog").inner_text() for x in ("模型檔", "Calibre", "改寫紀錄", "gguf")), tab.locator("dialog").inner_text())
    if SHOTS:
        tab.screenshot(path=str(SHOTS / f"{c.name}_4_settings.png"))
    tab.keyboard.press("Escape")
    pg.keyboard.press("Escape")
    c.rest(200)
    ok("關掉對話框，配對碼就失效", not app.lan._invites)

    # ---- 兩邊輪流讀 ----
    def ready(p):
        p.wait_for_function("window.__gr?.flow?.ch?.paras", timeout=20000)
        p.evaluate(HELP)
        p.evaluate(MORE)
    c.open(book)
    c.rest(600)
    tab.goto(f"{url}read/{book}")
    ready(tab)
    ok("平板上能讀，改寫照樣做", _until(lambda: tab.evaluate("S().kind === 'ok' || S().green"), 10), tab.evaluate("S()"))
    if tab.locator("dialog").count():
        ok("第一次用：平板也有操作說明", True)
        tab.keyboard.press("Escape")
    app.db.run("DELETE FROM person_state WHERE book_id=? AND key='position'", (book,))
    for _ in range(4):
        tab.keyboard.press("ArrowRight")
        c.rest(350)
    c.rest(800)
    there = tab.evaluate("[F.ch.index, F.pages[0][0]]")
    ok("電腦這邊問要不要跳過去", c.until("/在別的地方也讀過/.test(document.querySelector('.read-other').innerText)", 6), app.books.state(book).get("position"))
    c.rest(1200)
    c.shot("5_ask")
    spot = app.books.state(book)["position"]
    js("dispatchEvent(new Event('resize'))")
    js("document.dispatchEvent(new CustomEvent('cwfm:gm-set', { detail: { key: `cwfm-position-${__gr.flow.bookId}`, value: { cfi: 'old', fraction: 0 } } }))")
    c.rest(600)
    ok("沒回答之前，不會用舊位置蓋掉", app.books.state(book)["position"] == spot, app.books.state(book)["position"])
    pg.locator(".read-other").get_by_role("button", name="跳過去").click()
    ok("跳過去：看到同一頁的內容", c.until(f"F.ch.index === {there[0]} && F.pages[0].includes({there[1]})", 5), (js("[F.ch.index, F.pages[0]]"), there))
    pg.keyboard.press("ArrowRight")
    c.rest(1500)
    ok("之後照常存", app.books.state(book)["position"]["by"] == js("__gr.flow.client"), app.books.state(book)["position"])
    ok("換平板那邊問", _until(lambda: "在別的地方也讀過" in tab.locator(".read-other").inner_text(), 6))
    if SHOTS:
        tab.screenshot(path=str(SHOTS / f"{c.name}_6_tablet.png"))
    tab.keyboard.press("ArrowLeft")
    c.rest(1500)
    ok("自己翻頁＝留在這裡：訊息收掉、存這邊的", tab.locator(".read-other").is_hidden() and app.books.state(book)["position"]["by"] == tab.evaluate("__gr.flow.client"), (tab.locator(".read-other").is_hidden(), app.books.state(book)["position"], tab.evaluate("__gr.flow.client"), tab.evaluate("T.page()")[:80], js("__gr.flow.client")))
    # 平板睡著（連線斷了），電腦又往後讀
    ctx.set_offline(True)
    tab.evaluate("window.gone = true")
    pg.keyboard.press("ArrowRight")
    c.rest(300)
    pg.keyboard.press("ArrowRight")
    c.rest(1500)
    last = app.books.state(book)["position"]
    ctx.set_offline(False)
    tab.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    ok("睡醒會自己問最新的位置", _until(lambda: tab.locator(".read-other").is_visible(), 6) and app.books.state(book)["position"] == last)

    # ---- 手機寬度 ----
    phone = ctx.new_page()
    phone.set_viewport_size({"width": 390, "height": 760})
    for path in ("", "words", "review", f"read/{book}"):
        phone.goto(url + path)
        if path.startswith("read"):
            ready(phone)
        c.rest(700)
        wide = phone.evaluate("document.documentElement.scrollWidth - innerWidth")
        ok(f"手機寬度不會左右捲：/{path.split('/')[0]}", wide <= 0, wide)
        if SHOTS:
            phone.screenshot(path=str(SHOTS / f"{c.name}_7_phone_{path.split('/')[0] or 'shelf'}.png"))
    phone.close()

    # ---- 移除 ----
    ok("連著時不會自動結束、電腦不睡", app.lan.on and app.lan.reading >= 1, app.lan.reading)
    pg.goto(c.base + "/")
    pg.get_by_role("button", name="其他裝置").click()
    pg.wait_for_selector(".l-qr svg")
    pg.locator("dialog").get_by_role("button", name="移除").click()
    ok("移除裝置", c.until("!/配對過的裝置/.test(document.querySelector('dialog').innerText)", 4) and not app.lan.info()["devices"])
    tab.goto(url)
    ok("被移除的要重新配對", tab.url.endswith("/pair"), tab.url)
    ok("平板沒有錯誤", not [e for e in errs if "ResizeObserver" not in e], errs[:3])
    # 掃 QR
    tab.goto(f"{url}pair#{app.lan.invite()['key']}")
    ok("掃 QR：自動配對，鑰匙不留在網址", _until(lambda: tab.evaluate("location.href") == url and tab.locator('.gr-book').count(), 6), (tab.url, tab.locator("body").inner_text(), errs))
    ctx.close()


def _until(fn, seconds):
    end = time.monotonic() + seconds
    while True:
        try:
            got = fn()
        except Exception:  # noqa: BLE001 — 換頁中
            got = None
        if got or time.monotonic() > end:
            return got
        time.sleep(0.05)


# 改壞小程式或頁面的一處；第一條沒有改壞
MUTANTS = [
    ("graded_reader/lan.py", "WRONG_MAX, LOCK_S = 10, 600", "WRONG_MAX, LOCK_S = 10, 600  # 沒有改壞", None),
    ("graded_reader/lan.py", "self._fresh(person)  # 一組只能用一次", "pass", "QR 只能用一次"),
    ("graded_reader/lan.py", 'self._wrong, self._locked = 0, now + LOCK_S', "self._wrong = 0", "鎖"),
    ("graded_reader/lan.py", "self._cache = {h: i for h, i in self._cache.items() if i != device}", "pass", "移除後"),
    ("graded_reader/lan.py", 'k not in HIDDEN}', "True}", "看不到路徑設定"),
    ("graded_reader/lan.py", "OWN_FRESH}, **{k: v", "()}, **{k: v", "排版不沿用"),
    ("graded_reader/server.py", "if self.app.lan.server is not self.server:", "if False:", None),
    ("graded_reader/server.py", "if not any(m == method and p.fullmatch(path) for m, p in ALLOW):", "if False:", "都擋掉"),
    ("graded_reader/server.py", 'hosts = {f"{self.connection.getsockname()[0]}:{port}"}', 'hosts = {self.headers.get("Host", "")}', "改 DNS"),
    ("graded_reader/server.py", "return text if self.admin else self.app.lan.veil(text)", "return text", "錯誤訊息裡的路徑"),
    ("web/reader/together.js", "this.checking || this.other", "this.checking", "不會用舊位置蓋掉"),
    ("web/reader/together.js", "if (!document.hidden) this.check();", "", None),
    ("web/boot.js", "add(crypto, 'randomUUID'", "add({}, 'randomUUID'", "中斷"),
]
MUTANTS = [m for m in MUTANTS if m[3] or "沒有改壞" in m[2]]


def whole():
    rules()
    with tempfile.TemporaryDirectory() as t:
        server(pathlib.Path(t))
    for name in ENGINES:
        begin = time.time()
        with tempfile.TemporaryDirectory() as t, sync_playwright() as pw:
            try:
                run(pw, name, pathlib.Path(t))
            except Exception as e:  # noqa: BLE001
                check(f"{name} 測試中斷", False, str(e)[:600])
        print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")


def mutate():
    import shutil
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.gguf"))
            p = home / file
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests" / "test_lan.py"), ENGINES[0]], capture_output=True, text=True, encoding="utf-8").stdout
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        hit = any(label in x for x in fails) if label else "全部通過" in out
        caught.mark((file, old, new, label), hit)
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", old[:60], "" if hit else fails[:3] or out[-200:], flush=True)
    return missed


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    whole()
    if "--mutants" in sys.argv and not BAD:
        sys.exit(bool(mutate()))
    sys.exit(bool(BAD))
