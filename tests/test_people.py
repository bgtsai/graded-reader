"""分人：書架、讀到哪裡、單詞本、複習、設定各自一份；書檔與做好的內容共用；別人在讀什麼看不到。
python3 tests/test_people.py [引擎…] [--no-pages] [--shots 資料夾] [--mutants]。ONLY="檢查名稱|…" 只跑幾條反證。"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import caught
from test_desktop import BAD, ONLY, check, until  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import who  # noqa: E402
from graded_reader.prep import BadChoice  # noqa: E402
from graded_reader.server import App, make_server, serve_in_background  # noqa: E402


def add(app, path):
    with open(path, "rb") as f:
        return app.books.add_file(f, path.stat().st_size, path.name)["id"]


def shelf(app):
    return [b["title"] for b in app.books.shelf()]


def data(tmp):
    """不開伺服器：每一種資料各自算誰的。"""
    app = App(tmp / "d")
    app.settings.update({"setup_done": True, "model_path": str(tmp / "模型檔.gguf"), "llama_path": str(ROOT / "tests/fake_llama.py")})
    a, b = (fx.epub(tmp / f"{n}.epub", title=n, chapters=[f"The {n} river was quiet and long. " * 60]) for n in ("Alpha", "Beta"))
    try:
        one = add(app, a)
        app.books.set_state(one, {"position": {"cfi": "x", "fraction": 0.5}, "level": "C1"})
        app.books.set_bookmark(one, "m", {"cfi": "x"})
        app.settings.update({"levels": {"en": "B2"}, "review_day": 7})
        app.words.add({"word": "river", "sentence": "The river was quiet.", "book_id": one, "title": "Alpha"})
        mei = app.people.add("小美")
        with who.acting(mei):
            check("新的人從空的開始", shelf(app) == [] and app.words.all() == [] and app.review.counts() == {"due": 0, "new": 0} and app.books.last() is None)
            check("設定是預設的，不是別人改過的", app.settings.get("levels") == {} and app.settings.get("review_day") == 40)
            app.settings.update({"review_day": 9})
            two = add(app, b)
            same = add(app, a)
            check("同一個檔只存一份", same == one and len(list((app.place.data / "books").glob("*.epub"))) == 2)
            app.books.seed_all()   # 背景也會抄，先抄好才不會看運氣
            check("同一本書各讀各的", app.books.state(one).keys() <= {"kept", "level", "versions", "sides", "alone"} and app.books.public(one)["position"] is None, app.books.state(one))
            app.books.set_state(one, {"position": {"cfi": "y", "fraction": 0.1}})
            app.books.set_bookmark(one, "n", {"cfi": "y"})
            check("單詞本各自一份：同一個字是兩筆", app.words.add({"word": "river", "sentence": "The river was quiet.", "book_id": one, "title": "Alpha"})["clicks"] == 1 and len(app.words.all()) == 1)
            mine = app.words.all()[0]["id"]
            app.review.grade(mine, 2, "read")
            app.lists.add({"text": "lamp\nriver", "lang": "en", "name": "我的"})
            check("單字表各自一份", len(app.lists.all()) == 1)
        check("第 1 個人的都沒變", shelf(app) == ["Alpha"] and {k: v for k, v in app.books.state(one).items() if k not in ("kept", "versions", "sides", "alone")} == {"position": {"cfi": "x", "fraction": 0.5}, "level": "C1", "bookmarks": {"m": {"cfi": "x"}}} and app.settings.get("review_day") == 7, app.books.state(one))
        check("他的單詞本、單字表看不到別人的", [w["word"] for w in app.words.all()] == ["river"] and app.lists.all() == [] and app.review.states() == {})
        app.words.remove(mine)
        app.words.purge(mine)
        check("拿到別人的編號也改不了", app.review.grade(mine, 0, "read") is None and app.words.detail(mine) == [] and app.words.explain(mine, None) is None and not app.words.restore(mine))
        app.review.know([mine], True)
        with who.acting(mei):
            check("別人動過之後還是原樣", [w["state"] for w in app.words.all()] == ["learning"] and app.settings.get("review_day") == 9, app.words.all())
            app.words.remove(mine)
        app.words.purge(mine)
        with who.acting(mei):
            check("別人清不掉我回收桶裡的", app.words.restore(mine) == 1 and len(app.words.all()) == 1)
            check("共用的設定改了大家都變", app.settings.update({"batch_words": 200}) and True)
        check("共用的設定只有一份", app.settings.get("batch_words") == 200 and app.settings.all()["review_day"] == 7)
        with who.acting(mei):
            app.settings.reset(["review_day"])
            check("恢復預設只動自己的", app.settings.get("review_day") == 40)
        check("別人恢復預設，我的還在", app.settings.get("review_day") == 7)

        import threading
        stop, busy = time.time() + 1.5, []

        def tune():
            with who.acting(mei):
                while time.time() < stop:
                    app.settings.update({"review_day": 9, "levels": {}})
                    app.settings.reset(["review_day"])

        def shelve():
            while time.time() < stop:
                with app.db.tx():
                    app.settings.get("levels")   # 書架那邊存東西的時候常常要問設定
        for fn in (tune, shelve, tune):
            busy.append(threading.Thread(target=fn, daemon=True))
            busy[-1].start()
        for t in busy:
            t.join(8)
        check("一個人改設定、同時有人在存書：不會互相卡住", not any(t.is_alive() for t in busy))
        if BAD:
            os._exit(print("測試中斷", BAD, flush=True) or 1)   # 真的卡住了，連關都關不掉

        # 改書的語言是全家的事：每個人看哪一級各自收好、各自接回來
        with who.acting(mei):
            app.books.set_state(one, {"level": "A2"})
        app.books.speak(one, "fr")
        with who.acting(mei):
            check("書的語言改了，大家一起變", app.books.code_of(one) == "fr" and "level" not in app.books.state(one), app.books.state(one))
        app.books.speak(one, "en")
        with who.acting(mei):
            check("改回來，各自接上原本那一級", app.books.state(one)["level"] == "A2", app.books.state(one))
        check("第 1 個人的也接上", app.books.state(one)["level"] == "C1", app.books.state(one))

        # 回收桶
        file = app.books._file(one)
        with who.acting(mei):
            app.books.remove(one)
            check("各自的回收桶", [r["id"] for r in app.books.removed()] == [one])
            app.books.purge()
            check("別人還在看，清空也不刪書檔", app.books.removed() == [] and file.exists())
        check("第 1 個人的書架不受影響", shelf(app) == ["Alpha"] and app.books.removed() == [])
        app.books.remove(one)
        with who.acting(mei):
            app.books.purge()
        check("清空自己的，不會清到別人的", [r["id"] for r in app.books.removed()] == [one] and file.exists())
        app.books.purge()
        check("沒有人要了才刪書檔", not file.exists() and app.books._file(two).exists())
        add(app, a)
        with who.acting(mei):
            add(app, a)

        # 背景處理
        app.settings.update({"mode": "rewrite"})
        with who.acting(mei):
            app.books.set_state(one, {"level": "A2"})
            app.settings.update({"mode": "rewrite"})
        app.prep.changed()
        both = lambda p: until(lambda: len(app.prep._as(p, app.prep.status)["detail"]) == (1 if p == 1 else 2))
        check("兩個人的書都切好了", both(1) and both(mei), app.prep._as(mei, app.prep.status))
        mei_line = lambda: [b["title"] for b, _ in app.prep._as(mei, app.prep._line)]
        check("排隊只看得到自己的", [b["title"] for b, _ in app.prep._line()] == ["Alpha"] and sorted(mei_line()) == ["Alpha", "Beta"], mei_line())
        app.rewriter.lanes[0].engine.model  # noqa: B018
        turns = []
        for _ in range(4):
            job = app.prep.job(None)
            turns.append(job["plan"].person)
        check("好幾個人都有書要做：輪流", turns in ([1, mei, 1, mei], [mei, 1, mei, 1]), turns)
        first = mei_line()[-1]
        number = next(b["id"] for b in app.prep._books() if b["person"] == mei and b["title"] == first)
        with who.acting(mei):
            app.prep.move(number, 0)
        job = app.prep.job(None)
        check("排到最前面的馬上輪到", (job["plan"].person, job["plan"].book_id) == (mei, number), (job["plan"].person, job["plan"].title))
        check("不影響別人排第幾", all(b["first"] == 0 for b in app.prep._books() if b["person"] == 1))
        app.prep.run_all("stop")
        check("全部暫停只停自己的", app.prep.status()["state"] == "off" and app.prep._as(mei, app.prep.status)["state"] != "off" and app.prep.job(None)["plan"].person == mei)
        app.prep.run_all("start")
        try:
            app.prep.run(two, False)
            check("別人的書不能開始、暫停", False)
        except BadChoice:
            pass
        # 刪掉做好的：別人也在看就不刪
        keys = [k for k, _ in app.prep.sizes(one)]
        app.db.run("INSERT INTO rewrite VALUES(?,'A2','m','p','[\"x\"]',1)", (keys[0],))
        app.prep.drop(one, "A2")
        check("別人也在看這本：刪掉只是自己不再做", app.db.one("SELECT 1 FROM rewrite WHERE key=?", (keys[0],)) is not None)
        app.books.remove(one)
        with who.acting(mei):
            app.prep.drop(one, "A2")
        check("只有自己在看：真的刪", app.db.one("SELECT 1 FROM rewrite WHERE key=?", (keys[0],)) is None)

        # 短文
        app.db.run("INSERT INTO story(at,source,lang,native,level,genre,title,paras,words,model,prompt,translated,read_at,person) VALUES(1,'due','en','zh-Hant','B1','','S','[]','[]','m','p',1,1,?)", (mei,))
        check("短文各自一份", app.story._rows("1") == [] and len(app.prep._as(mei, lambda: app.story._rows("1"))) == 1)
        with who.acting(mei):
            app.story._now = {"source": "due", "lang": ""}
        check("別人在寫短文，不會說成是我的在寫", app.story._now is None)
    finally:
        app.close()
    app = App(tmp / "d")
    try:
        with who.acting(mei):
            check("重開之後都還在", sorted(shelf(app)) == ["Alpha", "Beta"] and app.settings.get("mode") == "rewrite" and len(app.words.all()) == 1)
    finally:
        app.close()


def doors(tmp):
    """真的配對兩台裝置，從網址進來。"""
    from test_lan import ask
    app = App(tmp / "s")
    app.settings.update({"prep": False, "setup_done": True, "model_path": str(tmp / "模型檔.gguf"), "llama_path": str(ROOT / "tests/fake_llama.py")})
    pc = make_server(app, 0)
    serve_in_background(pc)
    here = lambda m, p, body=None: (lambda s, d, h: (s, json.loads(d)))(*ask("127.0.0.1", pc.server_port, m, p, body))
    try:
        app.lan.set(True)
        host, port = app.lan.info()["urls"][0][7:-1].split(":")
        go = lambda *a, **k: ask(host, int(port), *a, **k)
        s, d = here("POST", "/api/people", {"name": "  小  美 "})
        mei = d["id"]
        check("加一個人", s == 200 and [(p["name"], p["admin"]) for p in d["people"]] == [("", True), ("小 美", False)], d)
        check("名字不能空、不能重複", here("POST", "/api/people", {"name": " "})[0] == 400 and here("POST", "/api/people", {"name": "小 美"})[0] == 400 and here("POST", "/api/people", {})[0] == 400)
        codes = {p: here("POST", "/api/lan/invite", {"person": p})[1]["code"] for p in (1, mei)}
        check("配對碼一人一組", codes[1] != codes[mei] and here("POST", "/api/lan/invite", {"person": 99})[0] == 400)
        cookies = {}
        for p in (1, mei):
            s, _, h = go("POST", "/api/pair", {"code": codes[p]})
            cookies[p] = h["Set-Cookie"].split(";")[0].split("=", 1)[1]
        get = lambda p, path: json.loads(go("GET", path, cookie=cookies[p])[1])
        a, b = (fx.epub(tmp / f"{n}.epub", title=n) for n in ("Alpha", "Beta"))
        one = add(app, a)
        with who.acting(mei):
            two = add(app, b)
        check("裝置照配對的人看到各自的書架", [x["title"] for x in get(1, "/api/shelf")["books"]] == ["Alpha"] and [x["title"] for x in get(mei, "/api/shelf")["books"]] == ["Beta"], get(mei, "/api/shelf"))
        closed = [go("GET", f"/api/books/{one}{x}", cookie=cookies[mei])[0] for x in ("", "/cover", "/file.epub", "/names")] + [go("GET", f"/api/reader/book/{one}", cookie=cookies[mei])[0]]
        check("別人的書打不開", closed == [404] * 5 and go("GET", f"/api/books/{two}", cookie=cookies[mei])[0] == 200, closed)
        pages = {p: go("GET", f"/read/{one}", cookie=cookies[p]) for p in (1, mei)}
        check("別人的書：頁面照開，但看不到書名與封面", pages[1][0] == pages[mei][0] == 200 and "Alpha" in pages[1][1] and "/icon/" in pages[1][1] and "Alpha" not in pages[mei][1] and "/icon/" not in pages[mei][1])
        check("沒有這本書也開得出頁面", go("GET", "/read/999", cookie=cookies[1])[0] == 200)
        check("反過來也一樣", here("GET", f"/api/books/{two}")[0] == 404 and here("GET", f"/api/books/{one}")[0] == 200)
        s, d, _ = go("PUT", "/api/settings", {"review_day": 11}, cookie=cookies[mei])
        check("改自己的設定", s == 200 and json.loads(d)["values"]["review_day"] == 11 and app.settings.get("review_day") == 40)
        check("全家的設定不能改", go("PUT", "/api/settings", {"batch_words": 200}, cookie=cookies[mei])[0] == 403 and go("PUT", "/api/settings", {"batch_words": 200}, cookie=cookies[1])[0] == 200)
        check("加人、移除只能在電腦上", go("POST", "/api/people", {"name": "x"}, cookie=cookies[1])[0] == 403 and go("DELETE", f"/api/people/{mei}", cookie=cookies[1])[0] == 403)

        from graded_reader import export
        for n, book in enumerate((one, two)):
            app.db.run("INSERT INTO batch(at,book_id,title,chapter,level,stage,model,engine,prompt,params,source,context,attempts,result,checks,words,seconds,status) VALUES(1,?,?,'','B1','near','m','e','p','{}','[]','\"\"','[]','{}','{}',1,1.0,'ok')", (book, f"T{n}"))
            with who.acting((1, mei)[n]):
                app.db.run("INSERT INTO feedback(at,kind,level,model,prompt,key,note,person) VALUES(1,'redo','B1','m','p','k','',me())")
        check("匯出紀錄只有自己的書", [r["title"] for r in export.batches(app.db)] == ["T0"])

        # 推給頁面的：各聽各的
        q = {}
        for p in (1, mei):
            with who.acting(p):
                q[p] = app.hub.join(f"page{p}")
        lane = app.rewriter.lanes[0]
        app.rewriter._doing(lane, {"person": 1, "what": "near", "book_id": one, "title": "Alpha", "level": "B1"})
        said = {p: [e for e in drain(q[p]) if e["type"] == "doing"] for p in q}
        check("別人在讀什麼不講", said == {1: [{"type": "doing", "doing": {"what": "near", "book_id": one, "title": "Alpha", "level": "B1"}}], mei: [{"type": "doing", "doing": {"what": "other"}}]}, said)
        app.rewriter._doing(lane, {})
        here("PUT", f"/api/books/{one}/state", {"position": {"cfi": "z"}})
        got = {p: [e["type"] for e in drain(q[p]) if e["type"] == "place"] for p in q}
        check("讀到哪裡只告訴自己的頁面", got == {1: ["place"], mei: []}, got)

        s, d = here("PUT", f"/api/people/{mei}", {"name": "美美"})
        check("改名", s == 200 and d["people"][1]["name"] == "美美" and d["people"][1]["devices"] == 1 and here("PUT", "/api/people/1", {"name": "爸爸"})[1]["people"][0]["name"] == "爸爸")
        check("第 1 個人不能移除", here("DELETE", "/api/people/1")[0] == 400)
        s, d = here("DELETE", f"/api/people/{mei}")
        check("移除：他的裝置馬上連不進來，別人的照用", s == 200 and go("GET", "/api/shelf", cookie=cookies[mei])[0] == 401 and go("GET", "/api/shelf", cookie=cookies[1])[0] == 200 and [x["person"] for x in d["devices"]] == [1], d["devices"])
        check("移除的人的書不再處理", mei not in {x["person"] for x in app.prep._books()})
        check("30 天內可以復原", d["people"][1]["until"] and here("POST", f"/api/people/{mei}/restore")[0] == 200 and [x["title"] for x in get(mei, "/api/shelf")["books"]] == ["Beta"])
        here("DELETE", f"/api/people/{mei}")
        app.db.run("UPDATE person SET gone_at=gone_at-31*86400 WHERE id=?", (mei,))
        check("過了 30 天就不能", here("POST", f"/api/people/{mei}/restore")[0] == 400 and len(here("GET", "/api/lan")[1]["people"]) == 1)
    finally:
        pc.shutdown()
        pc.server_close()
        app.close()


CROWD = """
import pathlib, sys, threading, time
sys.path.insert(0, sys.argv[1])
from graded_reader import db
d, end, n = db.Database(pathlib.Path(sys.argv[2])), time.time() + 3, [0, 0]
for i in range(60):
    d.run("INSERT INTO book(source,source_key,title,info,added_at) VALUES('f',?,'t','{}',0)", (str(i),))
def look():
    while time.time() < end:
        d.all("SELECT count(*) FROM my_book a, my_book b WHERE a.id<b.id AND me()=1")   # 一次查詢裡叫很多次 me()，才撞得到
        n[0] += 1
def ask():
    while time.time() < end:
        d.version
        n[1] += 1
all_ = [threading.Thread(target=f, daemon=True) for f in (look, ask)]
[t.start() for t in all_]
[t.join() for t in all_]
print("done", *n)
"""


def crowded(tmp):
    """好幾條執行緒同時用資料庫：查詢中會回頭叫 me()，沒握著鎖就去碰連線的話兩邊互相等，整個程式都不動（介面自檢因此卡住過三次）。
    卡住時連這支測試自己也救不了自己，所以另外開一個行程。"""
    try:
        said = subprocess.run([sys.executable, "-c", CROWD, str(ROOT), str(tmp / "crowd.db")], capture_output=True, text=True, encoding="utf-8", timeout=30).stdout
    except subprocess.TimeoutExpired:
        said = "卡住了"
    check("好幾個人同時用資料庫不會卡住", said.startswith("done"), said)


def pages(c):
    """〔其他裝置〕裡的「家裡的人」：真的按。"""
    app, ok, pg, js = c.app, c.ok, c.pg, c.js
    c.add(fx.epub(c.tmp / "a.epub", title="Alpha"))
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-book').length === 1", 5)
    pg.get_by_role("button", name="其他裝置").click()
    box = pg.locator("dialog[open]")
    ok("沒打開之前不出現家裡的人", "家裡的人" not in box.inner_text(), box.inner_text())
    pg.get_by_role("switch", name="讓其他裝置連進來").click()
    pg.locator(".l-code").wait_for()
    ok("一個人時不問是誰的裝置", pg.locator("#l-whose").count() == 0 and "管理者" in box.inner_text())
    press = lambda name, n=0: box.get_by_role("button", name=name, exact=True).nth(n).click()
    field = box.get_by_role("textbox", name="名字")
    press("加入")
    ok("沒寫名字：說原因", until(lambda: "要有名字" in box.inner_text()))
    field.fill("小美")
    field.press("Enter")
    pg.locator("#l-whose").wait_for()
    ok("加了就出現，欄位清空、錯誤也清掉", "小美" in box.inner_text() and field.input_value() == "" and "要有名字" not in box.inner_text())
    mei = app.people.list()[1]["id"]
    code = js("document.querySelector('.l-code').textContent")
    pg.locator("#l-whose").select_option(str(mei))
    ok("換成他的配對碼", until(lambda: js("document.querySelector('.l-code').textContent") not in ("", code)) and app.lan._invites[mei]["code"] == js("document.querySelector('.l-code').textContent"))
    field.fill("還沒打完")
    app.lan.pair("", app.lan._invites[mei]["code"], "iPad Safari", True)
    ok("配對好：寫是誰的裝置、幾台", until(lambda: "小美，剛剛用過" in box.inner_text() and "1 台裝置" in box.inner_text()), box.inner_text())
    ok("別的地方更新時，正在打的字還在、游標也在", field.input_value() == "還沒打完" and field.evaluate("e => e === document.activeElement"))
    press("改名", 1)
    edit = box.get_by_role("textbox", name="名字").first
    ok("改名：直接在那一列打", edit.input_value() == "小美" and edit.evaluate("e => e === document.activeElement"))
    edit.press("Escape")
    ok("Esc 只收起那一列", box.is_visible() and box.get_by_role("textbox", name="名字").count() == 1)
    press("改名", 1)
    box.get_by_role("textbox", name="名字").first.fill("美美")
    press("儲存")
    ok("改好了", until(lambda: app.people.list()[1]["name"] == "美美" and "美美，剛剛" in box.inner_text()), box.inner_text())
    press("移除")
    ok("移除：可以復原，他的裝置不列了", until(lambda: "東西還留著 30 天" in box.inner_text() and "配對過的裝置" not in box.inner_text() and pg.locator("#l-whose").count() == 0), box.inner_text())
    press("復原")
    ok("復原", until(lambda: "1 台裝置" in box.inner_text()) and app.people.here(mei))
    c.shot("people")
    said = js("import('/web/prep.js').then((m) => JSON.stringify(m.modelState({ state: 'ready' }, { what: 'other' }, { state: 'off', books: {} }).rows))")
    ok("模型在忙別人的：只說是家裡其他人的", "家裡其他人的" in said, said)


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
                    wrong = [e for e in c.errs if "/api/calibre/books" not in e and "/api/people" not in e]  # 沒有選書庫、沒寫名字，本來就會回錯誤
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


MUTANTS = [
    ("db.py", "        with self._lock:\n            return self._con.execute(\"PRAGMA user_version\")", "        if True:\n            return self._con.execute(\"PRAGMA user_version\")", "好幾個人同時用資料庫不會卡住"),
    ("db.py", "", "", ""),  # 對照：什麼都沒改壞，要全部通過
    ("db.py", "CREATE TEMP VIEW my_word AS SELECT * FROM word WHERE person=me();", "CREATE TEMP VIEW my_word AS SELECT * FROM word;", "新的人從空的開始"),
    ("db.py", "CREATE TEMP VIEW my_list AS SELECT * FROM wordlist WHERE person=me();", "CREATE TEMP VIEW my_list AS SELECT * FROM wordlist;", "他的單詞本、單字表看不到別人的"),
    ("db.py", "CREATE TEMP VIEW my_story AS SELECT * FROM story WHERE person=me();", "CREATE TEMP VIEW my_story AS SELECT * FROM story;", "短文各自一份"),
    ("db.py", "FROM person_state WHERE person=me()\n", "FROM person_state WHERE 1\n", "同一本書各讀各的"),
    ("words.py", 'return key if who.me() == who.FIRST else f"{who.me()}|{key}"', "return key", "單詞本各自一份：同一個字是兩筆"),
    ("words.py", "DELETE FROM word WHERE id=? AND person=me() AND", "DELETE FROM word WHERE id=? AND", "別人清不掉我回收桶裡的"),
    ("words.py", "UPDATE word SET removed_at=? WHERE id=? AND person=me() AND", "UPDATE word SET removed_at=? WHERE id=? AND", "別人動過之後還是原樣"),
    ("settings.py", "return who.me() != who.FIRST and key in PERSONAL", "return False", "別人恢復預設，我的還在"),
    ("settings.py", 'rows = [r for r in rows if r["key"] not in PERSONAL] + ', "rows = rows + ", "設定是預設的，不是別人改過的"),
    ("books.py", "            for state in self._everyone(book_id):\n                self._put(book_id, self._levels(book_id, was, state))\n", "            self._put(book_id, self._levels(book_id, was, self.state(book_id)))\n", "書的語言改了，大家一起變"),
    ("settings.py", "        for tx, keys in self._split(changes):\n            with tx():\n                for k in keys:", "        for keys in [list(changes)]:\n            with self.db.tx():\n                for k in keys:", "一個人改設定、同時有人在存書：不會互相卡住"),
    ("books.py", 'if not self.db.one("SELECT 1 FROM person_book WHERE book_id=? AND person<>?', 'if True or not self.db.one("SELECT 1 FROM person_book WHERE book_id=? AND person<>?', "別人還在看，清空也不刪書檔"),
    ("books.py", "self._purge(0, who.me())", "self._purge(0)", "清空自己的，不會清到別人的"),
    ("prep.py", "self._turn.get(x[0][\"person\"], 0)", "0", "好幾個人都有書要做：輪流"),
    ("prep.py", '(x[0]["person"] != first, ', "(0, ", "排到最前面的馬上輪到"),
    ("prep.py", "self._wanted(self._list) if b[\"person\"] == me], set(self._now.values())", "self._wanted(self._list)], set(self._now.values())", "排隊只看得到自己的"),
    ("prep.py", "others = not back and self.db.one(", "others = False and self.db.one(", "別人也在看這本：刪掉只是自己不再做"),
    ("story.py", "self._each.get(who.me(), {})", "next(iter(self._each.values()), {})", "別人在寫短文，不會說成是我的在寫"),
    ("lan.py", 'self._owner[device] = r["person"] if r else who.FIRST', "self._owner[device] = who.FIRST", "裝置照配對的人看到各自的書架"),
    ("lan.py", "ours = SHARED if who.me() == who.FIRST else SHARED & PERSONAL", "ours = SHARED", "全家的設定不能改"),
    ("lan.py", "            self._cache, self._owner = {}, {}\n            here", "            here", "移除：他的裝置馬上連不進來，別人的照用"),
    ("server.py", "if mine and not self.app.books.mine(int(mine[1])):", "if False:", "別人的書打不開"),
    ("server.py", 'app.hub.send("place", person=who.me(), ', 'app.hub.send("place", ', "讀到哪裡只告訴自己的頁面"),
    ("rewrite.py", 'if doing and doing["person"] not in (None, person):', "if False:", "別人在讀什麼不講"),
    ("server.py", " if app.books.mine(int(book_id)) else None", "", "別人的書：頁面照開，但看不到書名與封面"),
    ("export.py", " AND {OURS}", "", "匯出紀錄只有自己的書"),
    ("who.py", "WHERE gone_at IS NULL ORDER BY id", "ORDER BY id", "移除的人的書不再處理"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            shutil.copytree(ROOT / "graded_reader", root / "graded_reader", ignore=shutil.ignore_patterns("__pycache__"))
            for d in ("packs", "web", "ui", "build"):
                os.symlink(ROOT / d, root / d)
            if old:
                p = root / "graded_reader" / file
                s = p.read_text(encoding="utf-8")
                assert s.count(old) == 1, (file, old, s.count(old))
                p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__, "--no-pages"], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, encoding="utf-8", timeout=300)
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
    os.environ["CALIBRE_CONFIG_DIRECTORY"] = os.devnull
    if "--mutants" not in sys.argv:
        with tempfile.TemporaryDirectory() as t:
            try:
                data(pathlib.Path(t).resolve())
                doors(pathlib.Path(t).resolve())
                crowded(pathlib.Path(t).resolve())
                if "--no-pages" not in sys.argv:
                    browsers()
            except BaseException:
                print(f"測試中斷；已找到 {BAD}")
                raise
        print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
        sys.exit(bool(BAD))
    sys.exit(not mutants())
