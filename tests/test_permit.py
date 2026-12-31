"""誰可以用誰的電腦與外部 API、花費記在誰那裡、誰能啟動與暫停模型：python3 tests/test_permit.py [引擎…] [--no-pages] [--shots 資料夾] [--mutants]
排程用假的模型（test_lanes.py），兩台電腦之間真的用網路連（test_helpers.py）。ONLY="檢查名稱|…" 只跑幾條反證。"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
import fixtures as fx  # noqa: E402
import test_lanes as lanes  # noqa: E402
from graded_reader import segment, who  # noqa: E402
from graded_reader.rewrite import NotReady  # noqa: E402
from graded_reader.server import make_server, serve_in_background  # noqa: E402
from graded_reader.sources import BadSource  # noqa: E402
from test_lanes import BAD, EN, Call, app_of, book, check, plan, rows, sentence, until  # noqa: E402

ONLY = os.environ.get("ONLY", "")
KEY = "sk-test-0123456789abcdef"
API = {"name": "雲端", "url": "https://api.example.com/v1", "model": "big", "key": KEY, "price_in": 1000, "price_out": 1000}


class Bill(Call):
    """要錢的：做完、中斷都記一筆，跟 remote.py 一樣。"""
    def __init__(self, engine, messages, note):
        super().__init__(engine, messages)
        self.note, self.usage = note or {}, {}

    def tokens(self):
        return 500, 500, True

    def stream(self):
        try:
            yield from super().stream()
        finally:
            self.engine.app.sources.spend(self.engine, self)


class Paid(lanes.Engine):
    outside = True

    def __init__(self, app, number, delay=0.01):
        super().__init__(app, "api", delay)
        self.app, self.id = app, number

    def call(self, messages, max_tokens, note=None):
        return Bill(self, messages, note)


def say(p, c=0, n=6):
    """第 p 段開始的幾段。"""
    return [" ".join(sentence(c, p + i, s) for s in range(3)) for i in range(n)]


def look(app, texts, person, **more):
    """這個人翻到這裡。"""
    with who.acting(person):
        app.rewriter.set_plan(plan(texts, f"page{person}", **more), person)


def made(app, texts, **more):
    have = {r["key"] for r in rows(app)}
    return [segment.key_of(t, EN) in have for t in texts]


def asks(app, person):
    with who.acting(person):
        try:
            return str(app.rewriter.ask([{"role": "user", "content": "what"}], timeout=3))
        except NotReady as e:
            return f"不行：{e}"


def now(app, person):
    return app.engine_now(person)


def local(tmp):
    """主機自己的模型：可以只給主人用。"""
    app, (a,), _ = app_of(tmp / "local", "one")
    try:
        mei = app.people.add("小美")
        pages = {p: app.hub.join(f"page{p}") for p in (1,)}
        with who.acting(mei):
            pages[mei] = app.hub.join(f"page{mei}")
        app.local = app.engine = a
        a.outside = False
        mine, yours = say(0), say(8, 1)
        look(app, yours, mei)
        check("平常：全家都能用", until(lambda: all(made(app, yours[:3]))) and asks(app, mei) == "one" and now(app, mei)["state"] == "ready")
        app.settings.update({"share_model": False})
        app.permits_changed()
        told = {p: [e for e in drain(q) if e["type"] == "engine"][-1:] for p, q in pages.items()}
        check("關掉的那一刻，各自的頁面收到各自的", [told[p][0]["state"] if told[p] else None for p in (1, mei)] == ["ready", "stopped"], told)
        a.calls.clear()
        yours, mine = say(0, 2), say(0, 3)
        look(app, yours, mei)
        look(app, mine, 1)
        check("只給自己：主人照用", until(lambda: all(made(app, mine[:3]))) and asks(app, 1) == "one" and now(app, 1)["state"] == "ready")
        time.sleep(0.2)
        check("別人眼前的頁不做", not any(made(app, yours)), made(app, yours))
        begin = time.monotonic()
        said = asks(app, mei)
        check("別人查字：馬上說不行，不會等到逾時", said.startswith("不行") and time.monotonic() - begin < 1, (said, time.monotonic() - begin))
        s = now(app, mei)
        check("別人看到的是不能用，寫出原因", s["state"] == "stopped" and "主人" in s["message"] and s["run"] is False and now(app, 1)["run"] is True, s)
        n, _ = book(app, tmp, "Alpha", chapters=1, paras=2)
        with who.acting(mei):
            m, _ = book(app, tmp, "Bravo", chapters=1, paras=2)
            app.settings.update({"mode": "rewrite", "prep": True})
        app.settings.update({"prep": True})
        app.prep.changed()
        until(lambda: app.prep.status()["state"] == "done")
        state = app.prep._as(mei, app.prep.status)
        check("背景處理也只做主人的", app.prep.status()["state"] == "done" and state["state"] == "wait" and state["books"] == {m: 0}, (app.prep.status()["state"], state["state"], state["books"]))
        app.settings.update({"share_model": True})
        app.permits_changed()
        check("再打開就接著做", until(lambda: app.prep._as(mei, app.prep.status)["state"] == "done"), app.prep._as(mei, app.prep.status))
    finally:
        app.close()


def private(tmp):
    """別人的電腦只給他自己：不做別人的，也不會被別人打斷。"""
    app, (a, b), (_, lane) = app_of(tmp / "private", "one", "two")
    try:
        mei = app.people.add("小美")
        app.rewriter.may = lambda engine, person: engine is a and person == 1 or engine is b and person == mei
        mine, yours = say(0), say(8, 1)
        a.delay = b.delay = 0.03
        look(app, yours, mei)
        look(app, mine, 1)
        until(lambda: all(made(app, mine + yours)), 20)
        by = {r["key"]: r["model"] for r in rows(app)}
        check("各做各的主人的", {by.get(segment.key_of(t, EN)) for t in mine} == {"one"} and {by.get(segment.key_of(t, EN)) for t in yours} == {"two"}, by)
        a.state = "off"
        check("主人的模型停了：不會跑去用別人的", asks(app, 1).startswith("不行"), asks(app, 1))
        a.state = "ready"
        # 他的電腦正在替他寫，別人查字、翻頁都不該讓它停
        a.delay, b.delay = 0.01, 0.15
        with who.acting(mei):   # 背景處理是最先被請讓開的
            book(app, tmp, "Delta", chapters=2)
            app.settings.update({"mode": "rewrite", "prep": True})
        app.prep.changed()
        until(lambda: lane.running and lane.call)
        a.delay = 0.1
        look(app, [" ".join(sentence(5, 2, s) for s in range(8))], 1)
        until(lambda: app.rewriter.lanes[0].running and lane.call and time.monotonic() - lane.call.begin < 0.3)
        call = lane.call
        got = asks(app, 1)
        check("查字請自己的那台讓，不會打斷別人的", got == "one" and not call.cancelled, (got, call.cancelled))
        # 反過來：空著的那台不能替我做，我自己那台還是要讓
        with who.acting(mei):
            app.settings.update({"prep": False})
        app.prep.changed()
        until(lambda: not any(x.running for x in app.rewriter.lanes), 10)
        n, _ = book(app, tmp, "Echo", chapters=2)
        app.settings.update({"prep": True})
        app.prep.changed()
        until(lambda: app.rewriter.lanes[0].running and app.rewriter.lanes[0].running["stage"] == "book" and app.rewriter.lanes[0].call)
        t = time.monotonic()
        page = [" ".join(sentence(6, 3, s) for s in range(2))]
        a.delay = 0.3
        until(lambda: app.rewriter.lanes[0].call and not app.rewriter.lanes[0].call.cancelled and app.rewriter.lanes[0].call.text_in.count("[") > 3)
        before = len(cuts(app))
        look(app, page, 1)
        until(lambda: made(app, page) == [True], 8)
        check("空著的是別人的電腦：背景處理還是要讓路", len(cuts(app)) > before, (cuts(app), time.monotonic() - t))
        a.delay = 0.1
        look(app, [" ".join(sentence(7, 4, s) for s in range(8))], 1)
        until(lambda: app.rewriter.lanes[0].call and app.rewriter.lanes[0].running)
        check("空著的別人的電腦不會來接我的查字", asks(app, 1) == "one" and not lane.taken)
    finally:
        app.close()


def cuts(app):
    return [r["reason"] for r in app.db.all("SELECT reason FROM batch WHERE status='interrupted'")]


def idle(tmp):
    """閒著時補單詞本的中文：只補能用這台的人的。"""
    app, (a, b), (_, lane) = app_of(tmp / "idle", "one", "two")
    try:
        mei = app.people.add("小美")
        a.state = "off"
        app.rewriter.may = lambda engine, person: person == mei
        time.sleep(0.3)      # 背景那一圈可能剛照舊的問完「能替誰做」：慢的電腦會用舊的名單
        with who.acting(1):
            app.words.add({"word": "river", "sentence": "The river was quiet.", "title": "Alpha"})
        with who.acting(mei):
            app.words.add({"word": "lamp", "sentence": "The lamp was bright.", "title": "Bravo"})
        app.rewriter.wake()
        until(lambda: any("lamp" in c.text_in for c in b.calls))
        time.sleep(0.2)
        sent = "".join(c.text_in for c in b.calls)
        check("閒著時只替能用的人補", "The lamp was bright." in sent and "The river was quiet." not in sent, sent[:300])
        q = {}
        for p in (1, mei):
            with who.acting(p):
                q[p] = app.hub.join(f"p{p}")
        b.delay = 0.05
        asks(app, mei)
        said = {p: [e["doing"].get("what") for e in drain(q[p]) if e["type"] == "doing" and e["doing"]] for p in q}
        check("查字算在查的那個人身上，別人只知道在忙", "ask" in said[mei] and "ask" not in said[1] and "other" in said[1], said)
    finally:
        app.close()


def money(tmp):
    """外部 API：預設只給自己；開放要設每人每月上限；花費記在用的人身上。"""
    app, (a,), _ = app_of(tmp / "money", "one")
    try:
        mei, bo = app.people.add("小美"), app.people.add("阿寶")
        number = app.sources.save(API)
        e = app.engine = Paid(app, number)
        app.rewriter.use(e)
        until(lambda: app.rewriter.engine is e)
        check("預設只給自己", app.may_use(e, 1) and not app.may_use(e, mei))
        yours = say(0)
        look(app, yours, mei)
        said = asks(app, mei)
        time.sleep(0.2)
        check("沒開放：別人的頁不送、查字也不送", said.startswith("不行") and not e.calls and not any(made(app, yours)), (said, len(e.calls)))
        check("寫出原因", "沒有開放" in now(app, mei)["message"], now(app, mei))

        def wrong(**d):
            try:
                app.sources.save(d, number)
            except BadSource as x:
                return str(x)
            return ""
        check("開放一定要設每人每月上限", "上限" in wrong(share=True), wrong(share=True))
        check("沒填價格就算不出花了多少，不能開放", "價格" in wrong(share=True, share_cap=5, price_in=None), wrong(share=True, share_cap=5, price_in=None))
        check("share 要是 true 或 false", wrong(share="yes", share_cap=5) != "")
        app.sources.save({"share": True, "share_cap": 2.5}, number)   # 一次 1000 個 token＝1 塊
        app.permits_changed()
        check("開放之後別人可以用", app.may_use(e, mei) and asks(app, mei) == "api", now(app, mei))
        until(lambda: app.db.one("SELECT 1 FROM usage WHERE kind='B1'"))
        mine = {r["person"]: r["n"] for r in app.db.all("SELECT person, count(*) n FROM usage GROUP BY person")}
        check("花費記在用的人身上", mine.get(mei, 0) >= 2 and 1 not in mine, mine)
        kinds = {r["kind"] for r in app.db.all("SELECT kind FROM usage WHERE person=?", (mei,))}
        check("查字、改寫都記", {"ask", "B1"} <= kinds, kinds)
        until(lambda: not app.may_use(e, mei))
        spent = len([c for c in e.calls])
        look(app, say(0, 5), mei)
        time.sleep(0.3)
        check("到了上限就停，只停他一個", len(e.calls) == spent and asks(app, mei).startswith("不行") and app.may_use(e, bo) and asks(app, 1) == "api" and asks(app, bo) == "api", (len(e.calls), spent))
        check("到了上限會說", "額度" in now(app, mei)["message"] and now(app, bo)["state"] == "ready", now(app, mei))
        d = next(s for s in app.sources.public() if s["id"] == number)
        check("主人看得到每個人這個月花了多少", {p["person"]: p["cost"] >= 1 for p in d["people"]} == {1: True, mei: True, bo: True} and d["share"] is True and d["share_cap"] == 2.5, d)
        app.db.run("UPDATE usage SET at=at-40*86400 WHERE person=?", (mei,))
        app.sources.forget()
        check("下個月重新計算", app.may_use(e, mei))
        # 別人的書：能用 API 時要親手選了才做；不能用時跟用電腦的模型一樣
        with who.acting(mei):
            n, _ = book(app, tmp, "Alpha", chapters=1, paras=2)
            app.settings.update({"mode": "rewrite"})
        app.prep.changed()
        until(lambda: app.prep._as(mei, app.prep.status)["detail"].get(n))
        check("用 API：沒有選過的書不做", app.prep._as(mei, app.prep.status)["detail"][n]["mode"] == "off")
        app.sources.save({"share": False}, number)
        app.permits_changed()
        until(lambda: app.prep._as(mei, app.prep.status)["detail"][n]["mode"] == "auto")
        check("不能用 API 的人：書照排，等別的模型來做", app.prep._as(mei, app.prep.status)["detail"][n]["kinds"] == ["B1"] and app.prep._as(mei, app.prep.status)["state"] == "wait", app.prep._as(mei, app.prep.status))
        spent = len(e.calls)
        lane = app.rewriter.join(a)
        a.state = "ready"
        app.rewriter.wake()
        check("別台來幫忙：做他的書，不花 API 的錢", until(lambda: app.prep._as(mei, app.prep.status)["state"] == "done") and len(e.calls) == spent and {r["model"] for r in rows(app, "level='B1'")} >= {"one"}, (len(e.calls), spent))
        check("查字也用別台的", asks(app, mei) == "one" and len(e.calls) == spent)
        app.rewriter.leave(lane)
        keep = app.sources.row(number)
        app.sources.save({"name": "改名"}, number)
        check("只改名稱，其他照舊", app.sources.row(number)["share_cap"] == keep["share_cap"] and app.sources.row(number)["price_in"] == 1000)
    finally:
        app.close()


def helper(tmp):
    """來幫忙的電腦：給全家，或只給自己。"""
    from test_helpers import join, two, url
    host, mine, guest, b = two(tmp, own="none")
    try:
        mei = host.people.add("小美")
        guest.hand.pair(url(host), host.lan.invite(mei)["code"])
        until(lambda: any(h.ready for h in host.helpers.all()))
        h = host.helpers.all()[0]
        check("預設給全家用，知道是誰的電腦", h.share is True and h.person == mei and host.may_use(h, 1))
        check("主人：主機的模型停著，用小美的", asks(host, 1) == "B")
        guest.hand.share(False)
        check("改成只給自己：主機馬上知道", until(lambda: not host.may_use(h, 1)) and host.may_use(h, mei) and asks(host, mei) == "B")
        check("別人不能用了", asks(host, 1).startswith("不行") and now(host, 1)["state"] == "stopped" and now(host, mei)["state"] == "ready", (now(host, 1), now(host, mei)))
        check("不給用的電腦，不讓別人的頁面看到", now(host, 1)["helpers"] == [] and len(now(host, mei)["helpers"]) == 1)
        check("這台自己記得", guest.hand.snapshot()["share"] is False and guest.settings.get("helping")["share"] is False)
        guest.hand.stop()
        until(lambda: not host.helpers.all())
        guest.hand.start()
        until(lambda: any(x.ready for x in host.helpers.all()))
        h = host.helpers.all()[0]
        check("重新連上還是只給自己", h.share is False and not host.may_use(h, 1))
        r = host.db.one("SELECT share FROM helper WHERE device_id=?", (h.device,))
        check("主機也記著", r and r["share"] == 0, r)
        # 舊版的電腦不會說 share：照主機記得的
        host.helpers.state(h, {"ready": True})
        check("沒說就照原本的", h.share is False)
        guest.hand.share(True)
        check("再給全家", until(lambda: host.may_use(h, 1)) and asks(host, 1) == "B")
    finally:
        guest.close()
        host.close()


def doors(tmp):
    """從網址進來：啟動、暫停、要花錢的事。"""
    from test_lan import ask
    app, (a,), _ = app_of(tmp / "doors", "one")
    pc = make_server(app, 0)
    serve_in_background(pc)
    here = lambda m, p, body=None: (lambda s, d, h: (s, json.loads(d)))(*ask("127.0.0.1", pc.server_port, m, p, body))
    try:
        mei = app.people.add("小美")
        app.lan.set(True)
        host, port = app.lan.info()["urls"][0][7:-1].split(":")
        tokens = {p: app.lan.pair("", app.lan.invite(p)["code"], "", False)[0] for p in (1, mei)}
        go = lambda p, m, path, body=None: (lambda s, d, h: (s, json.loads(d)))(*ask(host, int(port), m, path, body, cookie=tokens[p]))
        did = []
        app.start_engine, a.pause = lambda: did.append("start"), lambda: did.append("pause")
        app.engine = a
        s = [go(mei, "POST", f"/api/engine/{x}")[0] for x in ("start", "pause")]
        check("別人不能啟動、暫停主機的模型", s == [403, 403] and did == [], (s, did))
        s = [go(1, "POST", f"/api/engine/{x}")[0] for x in ("start", "pause")] + [here("POST", f"/api/engine/{x}")[0] for x in ("start", "pause")]
        check("主人的平板、主機上都可以", s == [200] * 4 and did == ["start", "pause"] * 2, (s, did))
        number = app.sources.save(API)
        e = app.engine = Paid(app, number)
        app.rewriter.use(e)
        until(lambda: app.rewriter.engine is e)
        with who.acting(mei):
            n, _ = book(app, tmp, "Alpha", chapters=1, paras=2)
        m, _ = book(app, tmp, "Bravo", chapters=1, paras=2)
        pick = {"mode": "pick", "kinds": ["B1"]}
        check("主人的平板：要花錢的事還是只能在電腦上決定", go(1, "PUT", f"/api/books/{m}/prep", pick)[0] == 403)
        check("不能用 API 的人：選要處理什麼不算花錢", go(mei, "PUT", f"/api/books/{n}/prep", pick)[0] == 200)
        with who.acting(mei):
            check("記成不是付錢的", app.books.state(n)["prep"]["paid"] is False)
        s, d = here("POST", f"/api/sources/{number}", {"share": True, "share_cap": 3})
        check("在主機上開放", s == 200 and d["sources"][0]["share"] is True and app.may_use(e, mei), d)
        check("別人用開放的額度：在自己的平板上決定", go(mei, "PUT", f"/api/books/{n}/prep", pick)[0] == 200 and app.prep._as(mei, lambda: app.books.state(n))["prep"]["paid"] is True)
        check("別人看不到金鑰與來源", go(mei, "GET", "/api/sources")[0] == 403 and go(1, "GET", "/api/sources")[0] == 403)
        s, d = here("PUT", "/api/settings", {"share_model": False})
        check("主機上可以關", s == 200 and d["values"]["share_model"] is False and go(mei, "PUT", "/api/settings", {"share_model": True})[0] == 403)
        s, d = here("GET", "/api/lan")
        check("清單上知道是誰的裝置", s == 200 and {x["person"] for x in d["devices"]} == {1, mei})
        check("借模型：給誰用只能在那台電腦上改", here("POST", "/api/hand/share", {"share": False})[1]["share"] is False and here("POST", "/api/hand/share", {"share": 1})[0] == 400 and go(1, "POST", "/api/hand/share", {"share": True})[0] == 403)
    finally:
        pc.shutdown()
        pc.server_close()
        app.close()


RETRY = "[...[...document.querySelectorAll('button')].find((b) => /^重新(改寫|翻譯)$/.test(b.textContent)).parentElement.children].find((b) => b.textContent === '重試').hidden"


def pages(c):
    """〔設定〕裡開放給家裡的人；不能用的人看到什麼。"""
    app, ok, pg, js = c.app, c.ok, c.pg, c.js
    number = app.sources.save({**API, "price_in": None, "price_out": None})
    n = c.add(fx.epub(c.tmp / "a.epub", title="Alpha", chapters=["The river was quiet and long. " * 40]))

    def model():
        pg.goto(c.base + "/")
        c.until("document.querySelectorAll('.gr-book').length === 1", 5)
        pg.get_by_role("button", name="設定", exact=True).click()
        c.tab("model")
        c.until("document.querySelector('.m-list')", 5)
    model()
    switch = pg.get_by_role("switch", name="家裡其他人也能用")
    ok("只有一個人：不問給不給別人用", switch.count() == 0 and "給家裡的人" not in pg.locator("dialog[open]").last.inner_text())
    mei = app.people.add("小美")
    model()
    ok("有別人：這台電腦的模型預設大家都能用", switch.count() == 1 and switch.get_attribute("aria-checked") == "true", switch.count())
    switch.click()
    ok("關掉就只給自己", until(lambda: app.settings.get("share_model") is False))
    pg.get_by_role("button", name="編輯 雲端").click()
    box = pg.locator("dialog[open]").last
    share, most = box.get_by_role("switch", name="家裡其他人也能用"), pg.locator("#m-share_cap")
    ok("外部 API 預設不給，還沒打開不問上限", share.get_attribute("aria-checked") == "false" and not most.is_visible())
    share.click()
    save = lambda: box.get_by_role("button", name="儲存", exact=True).click()
    save()
    ok("沒填上限：說原因", until(lambda: "每人每月的上限" in box.inner_text()), box.inner_text()[-200:])
    most.fill("5")
    save()
    ok("沒填價格：說原因", until(lambda: "先填價格" in box.inner_text()), box.inner_text()[-200:])
    c.shot("share_edit")
    pg.locator("#m-price_in").fill("1")
    pg.locator("#m-price_out").fill("4")
    save()
    ok("存好了", until(lambda: app.sources.row(number)["share"]) and app.sources.row(number)["share_cap"] == 5, app.sources.row(number))
    app.db.run("INSERT INTO usage(at,source_id,model,kind,words,tok_in,tok_out,exact,cost,person) VALUES(?,?,'m','B1',1,1000,500,1,1.25,?)", (time.time(), number, mei))
    app.use_source(number)
    model()
    c.until("document.querySelector('.m-out') && !document.querySelector('.m-out').hidden", 5)
    text = pg.locator(".m-out").inner_text()
    ok("看得到每個人這個月花了多少", "小美這個月用了" in text and "1.25" in text and "我這個月用了" in text and "沒有用" in text, text)
    c.shot("share_spent")
    app.use_source(0)
    # 不能用的人：不叫他按啟動
    said = js("""import('/web/prep.js').then((m) => m.modelState({ state: 'stopped', message: '不給', closed: true, run: false }, {}, { state: 'off', books: {} }).text)""")
    ok("書架上寫不能使用，不是沒有啟動", said == "不能使用", said)
    pg.route("**/api/events*", lambda r: r.abort())
    c.open(n)
    c.until("__gr.flow.told", 10)   # 翻頁的回應也帶著模型狀態，晚到會蓋掉下面放的
    js("() => { __gr.flow.engine = { state: 'stopped', message: '主機的模型現在只給它的主人用。', closed: true, run: false }; __gr.flow.update(); }")
    ok("閱讀頁不給〔重試〕，寫出原因", js(RETRY) is True and "只給它的主人用" in js("document.body.innerText + [...document.querySelectorAll('*')].map((e) => e.children.length ? '' : e.textContent).join()"))
    js("() => { __gr.flow.engine = { state: 'stopped', message: '模型沒有啟動', run: true }; __gr.flow.update(); }")
    ok("主人自己的照樣有", js(RETRY) is False)


def browsers():
    import test_flow as tf
    from test_position import BAD as MORE
    if tf.SHOTS:
        tf.SHOTS.mkdir(parents=True, exist_ok=True)
    with tf.sync_playwright() as pw:
        for name in tf.ENGINES:
            begin = time.time()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                c = tf.Case(pw, name, pathlib.Path(t))
                try:
                    pages(c)
                    wrong = [e for e in c.errs if not any(x in e for x in ("/api/calibre/books", "/api/sources", "/api/events"))]   # 沒有選書庫、沒填的欄位、測試自己切斷的
                    c.ok("沒有錯誤訊息", not wrong, wrong[:4])
                except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    if MORE is not BAD:
        BAD.extend(MORE)


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


PARTS = (local, private, idle, money, helper, doors)
MUTANTS = [
    ("", "", "", ""),   # 對照：什麼都沒改壞，要全部通過
    ("server.py", 'return "" if person == who.FIRST or self.settings.get("share_model") else', 'return "" if True else', "別人眼前的頁不做"),
    ("server.py", 'return "" if engine.share or engine.person == person else', 'return "" if True else', "別人不能用了"),
    ("server.py", 'self.hub.send("engine", person=person, **self.engine_now(person))', 'self.hub.send("engine", person=person, **self.engine_now(1))', "關掉的那一刻，各自的頁面收到各自的"),
    ("server.py", "    if who.me() != who.FIRST:  # 停了全家", "    if False:  # 停了全家", "別人不能啟動、暫停主機的模型"),
    ("server.py", "    if not req.admin and who.me() == who.FIRST and app.rewriter.costs() and d.get", "    if False and d.get", "主人的平板：要花錢的事還是只能在電腦上決定"),
    ("server.py", "helpers = [h.snapshot() for h in self.helpers.all() if self.may_use(h, person)]", "helpers = [h.snapshot() for h in self.helpers.all()]", "不給用的電腦，不讓別人的頁面看到"),
    ("rewrite.py", "job = self._pick(x.plan, lane) if self.serves(lane, x.plan.person) else None", "job = self._pick(x.plan, lane)", "別人眼前的頁不做"),
    ("rewrite.py", "mine = [a for a in self._asks if self.serves(lane, a.person)]", "mine = list(self._asks)", "空著的別人的電腦不會來接我的查字"),
    ("rewrite.py", "return any(lane.source.ready and self.may(lane.source, person) for lane in self.lanes)", "return any(lane.source.ready for lane in self.lanes)", "別人查字：馬上說不行，不會等到逾時"),
    ("rewrite.py", "lanes = [lane for lane in self.lanes if self.serves(lane, person)]", "lanes = self.lanes", "查字請自己的那台讓，不會打斷別人的"),
    ("rewrite.py", "return any(x.free and self._front(x) for x in self.lanes if x is not lane)", "return any(x.free for x in self.lanes if x is not lane)", "空著的是別人的電腦：背景處理還是要讓路"),
    ("rewrite.py", "[p for p in who.everyone(self.db) if self.may(lane.engine, p)]", "who.everyone(self.db)", "閒著時只替能用的人補"),
    ("rewrite.py", "what = _errand(a.note, a.on_done, a.person)", "what = _errand(a.note, a.on_done, who.me())", "查字算在查的那個人身上，別人只知道在忙"),
    ("rewrite.py", '"words": count, "person": job["plan"].person}', '"words": count}', "花費記在用的人身上"),
    ("prep.py", 'if not lane or self.rewriter.serves(lane, b["person"]) and (not lane.engine.outside or b["choice"].get("paid"))', "if True", "別台來幫忙：做他的書，不花 API 的錢"),
    ("prep.py", 'if self.rewriter.costs(book["person"]) and not c.get("paid"):', 'if self.rewriter.source.outside and not c.get("paid"):', "不能用 API 的人：書照排，等別的模型來做"),
    ("sources.py", 'if r and person != r["person"]:', 'if r and person != r["person"] and r["share"]:', "預設只給自己"),
    ("sources.py", '>= r["share_cap"]:', ">= 1e9:", "到了上限就停，只停他一個"),
    ("sources.py", 'WHERE source_id=? AND person=? AND at>=?", (number, person, month))["c"]', 'WHERE source_id=? AND person>=? AND at>=?", (number, 0, month))["c"]', "到了上限就停，只停他一個"),
    ("sources.py", 'if out["share"] and out["share_cap"] is None:', "if False:", "開放一定要設每人每月上限"),
    ("sources.py", 'if out["share"] and (out["price_in"] is None or', "if False and (True or", "沒填價格就算不出花了多少，不能開放"),
    ("helpers.py", "if isinstance(share, bool) and share != h.share and not h.outside:", "if False:", "改成只給自己：主機馬上知道"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            root = pathlib.Path(t)
            shutil.copytree(ROOT / "graded_reader", root / "graded_reader", ignore=shutil.ignore_patterns("__pycache__"))
            for d in ("packs", "web", "ui", "build"):
                os.symlink(ROOT / d, root / d)
            if old:
                p = root / "graded_reader" / file
                s = p.read_text(encoding="utf-8")
                assert s.count(old) == 1, (file, old, s.count(old))
                p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__, "--no-pages"], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, encoding="utf-8", timeout=400)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return (want in fails) if old else r.returncode == 0, want or "對照", fails, r.stderr[-300:]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(caught.marking(one), caught.left([m for m in MUTANTS if not ONLY or not m[1] or any(x in m[3] for x in ONLY.split("|"))])))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        for part in PARTS:
            try:
                part(pathlib.Path(t).resolve())
            except Exception as e:  # noqa: BLE001 — 一組壞了，其他的照樣要知道
                __import__("traceback").print_exc()
                check(f"{part.__name__} 沒有丟例外", False, e)
    if "--no-pages" not in sys.argv:
        browsers()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
