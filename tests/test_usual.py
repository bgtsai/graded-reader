"""通用設定：每種語言看哪一級、對照時左右放什麼；沒單獨改過的書跟著變。舊資料升級不能弄丟使用者選過的。
python3 tests/test_usual.py [引擎…] [--shots 資料夾] [--mutants]。ONLY="程式片段|程式片段" 只跑幾條。"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

import caught
import test_flow as tf
from test_flow import ENGINES, Case, sync_playwright
from test_position import BAD, check
from test_teller import until

import fixtures as fx
from graded_reader import db as dbm

ROOT = pathlib.Path(__file__).resolve().parents[1]


def old_file(tmp):
    """真的從第 16 版的檔案升級：一列都沒有少。"""
    path = tmp / "old16.db"
    old = dbm.Database(path, dbm.MIGRATIONS[:16])
    cols = [r["name"] for r in old.all("PRAGMA table_info(book)") if r["notnull"] and r["dflt_value"] is None and not r["pk"]]
    old.run(f"INSERT INTO book({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [1 if x in ("added_at", "on_shelf") else x for x in cols])
    n = old.one("SELECT id FROM book")["id"]
    for k, v in {"level": "C1", "position": {"cfi": "y"}}.items():
        old.run("INSERT INTO book_state VALUES(?,?,?,1.0)", (n, k, json.dumps(v)))
    old.close()
    new = dbm.Database(path)
    got = {r["key"]: json.loads(r["value"]) for r in new.all("SELECT * FROM book_state")}
    check("第 16 版的檔案升級：位置與難度都在", got == {"level_old": "C1", "position": {"cfi": "y"}} and new.version == len(dbm.MIGRATIONS), got)
    new.close()


def upgrade(c, books):
    """以前加入書架時就記死的難度：跟通用設定一樣的以後跟著變，不一樣的、選過的都留著。"""
    app, ok = c.app, c.ok

    def put(b, **kv):
        for k, v in kv.items():
            app.db.run("INSERT INTO book_state VALUES(?,?,?,1.0)", (b, k, json.dumps(v)))
    app.db.run("DELETE FROM person_state")
    app.settings.update({"levels": {"en": "B2"}})
    same, other, chosen, plain = books
    put(same, level="B2", position={"cfi": "x"})
    put(other, level="C1")
    put(chosen, level="B2", view="rewrite")
    put(plain, level="B1", view="original")
    for one in (s for s in dbm.MIGRATIONS[16].split(";") if s.strip()):
        app.db.run(one)
    app.db.run("INSERT INTO person_state SELECT 1, * FROM book_state")   # 第 18 步
    app.db.run("DELETE FROM book_state")
    app.books.layer()
    st = [app.books.state(b) for b in books]
    ok("跟通用設定一樣的：當成沒改過", "level" not in st[0] and st[0]["position"] == {"cfi": "x"} and st[0]["level_was"] == "B2", st[0])
    ok("不一樣的：留著", st[1].get("level") == "C1", st[1])
    ok("選過的都在", st[2] == {"level": "B2", "view": "rewrite"} and st[3] == {"level": "B1", "view": "original"}, st[2:])
    app.settings.update({"levels": {"en": "A2"}})
    app.books.layer()
    now = {b["id"]: b["level"] for b in app.books.shelf()}
    ok("只看一次：之後改通用設定不會再動到", [now[b] for b in books] == [None, "C1", "B2", "B1"], now)


def pages(c):
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    books = [c.add(fx.epub(c.tmp / f"u{i}.epub", title=t, chapters=[f"The {t} book has its own words in part {n}. " * 12 for n in range(2)])) for i, t in enumerate(("Same", "Other", "Chosen", "Plain"))]
    upgrade(c, books)
    a, b = books[0], books[1]
    app.db.run("DELETE FROM person_state")
    app.settings.update({"levels": {"en": "B1"}, "mode": "compare", "compare_left": "simple", "compare_right": "original", "sides": {}})
    app.prep.changed()
    pg.goto(c.base + "/")
    pg.locator(f'[data-book="{a}"] .gr-rung').first.wait_for()
    on = lambda i: js(fx.CARD, i)["on"]  # noqa: E731
    detail = lambda i: app.prep.status()["detail"].get(i, {})  # noqa: E731
    fx.rung(pg, b, "C1")
    ok("圈別級：只有這本記下來", until(lambda: app.books.state(b).get("level") == "C1") and "level" not in app.books.state(a), app.books.state(b))
    pg.get_by_role("button", name="通用設定", exact=True).click()
    pg.locator(".s-usual").first.wait_for()
    values = lambda: js("[...document.querySelectorAll('.s-usual select')].map((s) => s.value)")  # noqa: E731
    ok("小面板寫出現在的難度與左右", values()[:4] == ["own", "B1", "original", ""], values())
    c.shot("1_usual")
    pg.locator("#s-usual-en-0-level").select_option("A2")
    ok("沒改過的跟著變，單獨改過的不動", until(lambda: on(a) == "A2") and on(b) == "C1", (on(a), on(b)))
    ok("背景處理也跟著", until(lambda: detail(a).get("level") == "A2" and detail(b).get("level") == "C1"), app.prep.status()["detail"])
    pg.locator("#s-usual-en-1-lang").select_option("own")
    ok("右頁選了左頁已經有的：兩邊對調", values()[:4] == ["original", "", "own", "A2"] and until(lambda: app.settings.get("sides") == {"en": ["original", "simple"]}), values())
    pg.locator("#s-usual-en-0-lang").select_option("ZH")
    ok("左頁換成中文", until(lambda: app.settings.get("sides") == {"en": ["zh", "simple"]}) and app.settings.get("compare_left") == "simple", app.settings.get("sides"))
    ok("看得到中文了：背景處理多做中文", until(lambda: set(detail(a)["kinds"]) == {"A2", "ZH"}), detail(a))
    pg.keyboard.press("Escape")
    app.settings.update({"sides": {**app.settings.get("sides"), "fr": ["original", "zh"]}})

    def says(i):
        pg.locator(f'[data-book="{i}"] .gr-trio-set').click()
        pg.locator(".r-set").wait_for()
        return js("document.querySelector('.r-set .gr-tell').parentElement.innerText").replace(" ", "")
    text = says(a)
    ok("沒改過的寫照通用設定，沒有東西要還原", text.split("\n") == ["打開時看A2", "照通用設定"], text)
    pg.keyboard.press("Escape")
    text = says(b)
    ok("改過的寫只有這本", text.startswith("打開時看C1\n只有這本單獨改過"), text)
    c.shot("2_book")
    pg.locator(".r-set .gr-tell+.gr-btn").click()
    ok("按〔改回通用設定〕：跟著通用設定", until(lambda: not {"level", "view"} & app.books.state(b).keys()) and until(lambda: "只有這本" not in js("document.querySelector('.r-set').innerText")), app.books.state(b))
    pg.keyboard.press("Escape")
    ok("書卡上也跟著", until(lambda: on(b) == "A2"), on(b))
    c.open(a)
    got = js("[F.level, F.mode, F.settings.compare_left, F.settings.compare_right].join()")
    ok("打開就照通用設定", got == "A2,compare,zh,simple", got)
    js("F.setSides('zh', 'original')")
    ok("在書裡換左右：改的是這種語言的，別種語言的不動", until(lambda: app.settings.get("sides") == {"en": ["zh", "original"], "fr": ["original", "zh"]}), app.settings.get("sides"))
    js("F.setSides('simple', 'original')")
    js("F.setLevel('B2')")
    ok("在書裡換難度：只記在這本", until(lambda: app.books.state(a).get("level") == "B2") and app.settings.get("levels") == {"en": "A2"}, app.books.state(a))
    bad = [pg.request.put(f"{c.base}/api/settings", data=json.dumps({"sides": {"en": x}}), headers={"Origin": c.base, "Content-Type": "application/json"}).status for x in (["zh", "zh"], ["zh"], ["zh", "nope"], "zh")]
    ok("左右寫錯的不收", bad == [400] * 4 and app.settings.get("sides")["en"] == ["simple", "original"], bad)


MUTANTS = [
    ("web/shelf.js", "const MOST_ROWS = 10;", "const MOST_ROWS = 10 ;", None),
    ("graded_reader/books.py", " and old != self.packs.level(self.packs.books[code])", "", "當成沒改過"),
    ("graded_reader/books.py", '**({"level": old} if keep else {}), ', "", "不一樣的：留著"),
    ("graded_reader/server.py", '    elif d.keys() & {"levels", "versions"}:\n        app.hub.send("packs", what="levels")\n', "", "沒改過的跟著變"),
    ("graded_reader/server.py", "{**now[k], **check(k, d[k])}", "check(k, d[k])", "別種語言的不動"),
    ("graded_reader/server.py", "len(two) != 2 or two[0] == two[1] or ", "", "左右寫錯的不收"),
    ("graded_reader/prep.py", 'sides_of(s, book["pair"].book.code)', '(s["compare_left"], s["compare_right"])', "多做中文"),
    ("web/sides.js", "what === a ? b : a, what", "a, what", "兩邊對調"),
    ("web/read.js", "sidesOf(settings.values, book.pack?.code)", "sidesOf(settings.values, '')", "打開就照通用設定"),
    ("web/ready.js", "follow.hidden = !it.own;", "", "沒有東西要還原"),
    ("web/shelf.js", "now = { level: null, view: null, versions: null };", "now = { level: null };", "按〔改回通用設定〕"),
]

def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests" / "test_usual.py"), ENGINES[0]], capture_output=True, text=True, encoding="utf-8").stdout
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        hit = any(label in x for x in fails) if label else "全部通過" in out
        caught.mark((file, old, new, label), hit)
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", old[:60], "" if hit else fails[:3] or out[-200:], flush=True)
    return missed


if __name__ == "__main__":
    if tf.SHOTS:
        tf.SHOTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        old_file(pathlib.Path(t))
    with sync_playwright() as pw:
        for name in ENGINES:
            begin = time.time()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                c = Case(pw, name, pathlib.Path(t))
                try:
                    pages(c)
                    wrong = [e for e in c.errs if "/api/calibre/books" not in e]  # 沒有選書庫，本來就是 503
                    c.ok("沒有錯誤訊息", not wrong, wrong[:4])
                except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if "--mutants" in sys.argv and not BAD:
        sys.exit(bool(mutate()))
    sys.exit(bool(BAD))
