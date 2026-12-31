"""通用設定：每種語言單頁、左頁、右頁看什麼；只在加入書架那一刻抄給書，之後不影響。舊資料升級不能弄丟使用者選過的。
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
    seed, app.books.seed_all = app.books.seed_all, lambda: None  # 真的更新時，資料庫先升級、比過才開始抄；這裡程式開著，先擋住背景
    app.db.run("DELETE FROM person_state")
    app.settings.update({"levels": {"en": "B2"}})
    same, other, chosen, plain = books
    put(same, level="B2", position={"cfi": "x"})
    put(other, level="C1")
    put(chosen, level="B2", view="rewrite")
    put(plain, level="B1", view="original")
    for one in (s for s in dbm.MIGRATIONS[16].split(";") if s.strip()):
        app.db.run(one)
    app.db.run("DELETE FROM person_state")  # 背景可能又抄了一次
    app.db.run("INSERT OR REPLACE INTO person_state SELECT 1, * FROM book_state")   # 第 18 步
    app.db.run("DELETE FROM book_state")
    app.books.layer()
    st = [app.books.state(b) for b in books]
    ok("跟通用設定一樣的：當成沒改過", "level" not in st[0] and st[0]["position"] == {"cfi": "x"} and st[0]["level_was"] == "B2", st[0])
    ok("不一樣的：留著", st[1].get("level") == "C1", st[1])
    ok("選過的都在", {k: st[2][k] for k in ("level", "view")} == {"level": "B2", "view": "rewrite"} and {k: st[3][k] for k in ("level", "view")} == {"level": "B1", "view": "original"}, st[2:])
    app.books.seed_all = seed
    app.books.seed_all()
    c.plainly({"levels": {"en": "A2"}})
    app.books.layer()
    now = {b["id"]: b["level"] for b in app.books.shelf()}
    ok("更新時就固定下來：之後改通用設定不會再動到", [now[b] for b in books] == ["B2", "C1", "B2", "B1"], now)


def old_views(c, books):
    """更新前打開時看到什麼，更新後就固定成什麼：單頁看哪一種、左右、第 2 份、這台裝置自己選過的。"""
    app, ok = c.app, c.ok
    app.db.run("DELETE FROM person_state")
    c.plainly({"levels": {"en": "B1"}, "mode": "zh", "single": "zh", "sides": {"en": ["zh", "original"]}, "versions": {"en": ["", "T-ja@N3"]}, "alone": {}})
    ipad = app.db.run("INSERT INTO device(hash,name,added_at,seen_at,person) VALUES('old','iPad',1,1,1)")
    for k, v in {"mode": "rewrite", "single": "rewrite", "sides": {"en": ["simple", "original"]}}.items():
        app.db.run("INSERT INTO device_setting(device_id,key,value) VALUES(?,?,?)", (ipad, k, json.dumps(v)))
    same, seen, mine, plain = books
    app.books.set_state(seen, {"view": "original"})
    app.books.set_state(mine, {"versions": ["", "T-fr"], "level": "C1"})
    app.books.seed_everyone()
    st = {n: app.books.state(n) for n in books}
    ok("更新：平常看翻譯的，單頁照樣看那一份翻譯", st[same]["alone"] == "T-ja@N3" and st[same]["versions"] == ["*", "T-ja@N3"] and st[same]["sides"] == ["zh", "original"], st[same])
    ok("更新：在書架上選過看原文的，單頁是原文", st[seen]["alone"] == "original", st[seen])
    ok("更新：這本自己選過的難度與翻譯都留著", st[mine]["level"] == "C1" and st[mine]["versions"] == ["*", "T-fr"] and st[mine]["alone"] == "T-fr", st[mine])
    on = lambda d: next(b for b in app.books.shelf(d) if b["id"] == same)  # noqa: E731
    ok("更新：平板自己選過的，在平板上照舊", (on(ipad)["alone"], on(ipad)["sides"]) == ("*", ["simple", "original"]) and on(None)["alone"] == "T-ja@N3", (on(ipad), on(None)))
    c.plainly({"levels": {"en": "A2"}, "mode": "rewrite", "single": "rewrite", "versions": {}, "sides": {}})
    app.books.seed_everyone()
    ok("之後改通用設定，更新前就有的書都不變", {n: app.books.state(n) for n in books} == st, app.books.state(same))
    app.books.open_with(same, {"alone": "original"})
    ok("這本改過一次之後，平板跟電腦一樣；沒改到的左右照舊", on(ipad)["alone"] == on(None)["alone"] == "original" and on(ipad)["sides"] == ["simple", "original"], (on(ipad), on(None)))
    app.db.run("DELETE FROM device_setting WHERE device_id=?", (ipad,))
    app.db.run("DELETE FROM device WHERE id=?", (ipad,))


def pages(c):
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    books = [c.add(fx.epub(c.tmp / f"u{i}.epub", title=t, chapters=[f"The {t} book has its own words in part {n}. " * 12 for n in range(2)])) for i, t in enumerate(("Same", "Other", "Chosen", "Plain"))]
    upgrade(c, books)
    old_views(c, books)
    a, b = books[0], books[1]
    app.db.run("DELETE FROM person_state")
    app.settings.update({"levels": {"en": "B1"}, "mode": "compare", "compare_left": "simple", "compare_right": "original", "sides": {}})
    app.prep.changed()
    pg.goto(c.base + "/")
    pg.locator(f'[data-book="{a}"] .gr-rung').first.wait_for()
    on = lambda i: js(fx.CARD, i)["on"]  # noqa: E731
    detail = lambda i: app.prep.status()["detail"].get(i, {})  # noqa: E731
    state = lambda i: {k: v for k, v in app.books.state(i).items() if k in ("level", "versions", "sides", "alone", "view", "kept")}  # noqa: E731
    app.settings.update = c.plainly  # 從這裡開始是真的：改通用設定，已經在書架上的書不動
    FIRST = {"level": "B1", "versions": ["*", "ZH"], "sides": ["simple", "original"], "alone": "*", "kept": "en"}
    ok("加入書架：自己抄好一份通用設定", state(a) == FIRST, state(a))
    fx.rung(pg, b, "C1")
    ok("圈別級：只有這本改了", until(lambda: state(b)["level"] == "C1") and state(a) == FIRST, (state(a), state(b)))
    pg.get_by_role("button", name="通用設定", exact=True).click()
    pg.locator(".s-usual").first.wait_for()
    values = lambda: js("[...document.querySelectorAll('.s-usual select')].map((s) => s.value)")  # noqa: E731
    names = js("[...document.querySelectorAll('.s-usual')].map((x) => x.previousSibling.textContent)")
    ok("每種語言一組，寫明是打開哪種語言的書", names[0] == "打開「English」的書時" and all(n.startswith("打開「") for n in names), names)
    ok("單頁、左頁、右頁三列都寫出現在的", values()[:6] == ["own", "B1", "own", "B1", "own", "original"], values())
    c.shot("1_usual")
    pg.locator("#s-usual-en-0-level").select_option("A2")
    ok("單頁換一級：左頁不跟著", until(lambda: app.settings.get("levels").get("en") == "A2") and values()[:4] == ["own", "A2", "own", "B1"] and app.settings.get("versions")["en"] == ["B1", ""], (values(), app.settings.get("versions")))
    pg.locator("#s-usual-en-2-lang").select_option("ZH")
    ok("右頁換成中文", until(lambda: app.settings.get("sides").get("en") == ["simple", "zh"]) and app.settings.get("compare_right") == "original", app.settings.get("sides"))
    pg.locator("#s-usual-en-1-lang").select_option("ZH")
    ok("左頁選了右頁已經有的：兩邊對調", until(lambda: app.settings.get("sides").get("en") == ["zh", "simple"]) and values()[2:6] == ["ZH", "ZH", "own", "B1"], values())
    pg.locator("#s-usual-en-2-lang").select_option("ZH")
    ok("右頁選左頁有的也是對調", until(lambda: app.settings.get("sides").get("en") == ["simple", "zh"]), app.settings.get("sides"))
    pg.locator("#s-usual-en-1-lang").select_option("ZH")
    until(lambda: app.settings.get("sides").get("en") == ["zh", "simple"])
    pg.locator("#s-usual-en-0-level").select_option("original")
    ok("單頁也可以放原文", until(lambda: app.settings.get("alone").get("en") == "original"), app.settings.get("alone"))
    c.rest(400)
    ok("書架上的書一本都沒變", state(a) == FIRST and on(a) == "B1" and on(b) == "C1" and detail(a)["kinds"] == ["B1"], (state(a), on(a), on(b), detail(a)))
    pg.keyboard.press("Escape")
    new = c.add(fx.epub(c.tmp / "new.epub", title="Newer", chapters=["A new book comes after the change. " * 12]))
    app.books.seed_all()
    ok("之後加入的書照新的", state(new) == {"level": "B1", "versions": ["*", "ZH"], "sides": ["zh", "simple"], "alone": "original", "kept": "en"}, state(new))
    app.settings.update({"sides": {**app.settings.get("sides"), "fr": ["original", "zh"]}})

    # ---- 打開、關掉語言：通用設定當場跟著變 ----
    pg.reload()
    pg.locator(f'[data-book="{a}"] .gr-rung').first.wait_for()
    pg.get_by_role("button", name="通用設定", exact=True).click()
    pg.locator(".s-usual").first.wait_for()
    groups = lambda: js("[...document.querySelectorAll('.s-usual')].map((x) => x.previousSibling.textContent.replace(/^打開「|」的書時$/g, ''))")  # noqa: E731
    side = lambda name: pg.locator("dialog").get_by_role("button", name=name, exact=True).click()  # noqa: E731
    before = groups()
    side("語言")
    pg.get_by_role("switch", name="使用Français", exact=True).click()
    side("通用設定")
    ok("打開 Français：通用設定不用關掉就看得到", until(lambda: "Français" in groups()) and len(groups()) == len(before) + 1, groups())
    ok("「語言」只管開關，沒有級數可以選", not js("[...document.querySelectorAll('.gr-sides-pane')].some((p) => p.querySelector('.gr-item select'))"))
    side("語言")
    pg.get_by_role("switch", name="使用Français", exact=True).click()
    side("通用設定")
    ok("關掉也當場不見", until(lambda: groups() == before), groups())
    pg.locator("#s-usual-en-2-lang").select_option("more:")
    ok("〔其他語言〕：列出還沒打開的，馬上可以接著選", until(lambda: "日本語" in js("document.querySelector('.gr-menu')?.innerText ?? ''")) and "English" not in js("document.querySelector('.gr-menu').innerText"), js("document.querySelector('.gr-menu')?.innerText"))
    pg.locator(".gr-menu-item", has_text="日本語").click()
    ok("選了就打開那種語言，也放進右頁", until(lambda: "ja" in app.settings.get("languages") and app.settings.get("versions").get("en", ["", ""])[0] == "T-ja"), (app.settings.get("languages"), app.settings.get("versions"), app.settings.get("sides")))
    ok("那種語言的書也多一組", until(lambda: "日本語" in groups()), groups())
    ok("重畫之後選的還在", until(lambda: values()[4] == "T-ja"), values())
    pg.keyboard.press("Escape")

    # ---- 要處理什麼 ----
    def box(i):
        pg.locator(f'[data-book="{i}"] .gr-trio-set').click()
        pg.locator(".r-set").wait_for()
        return js("document.querySelector('.r-set').innerText")
    text = box(b)
    same = pg.get_by_role("button", name="套用通用設定", exact=True)
    ok("跟通用設定不一樣：寫出來，有〔套用通用設定〕", "跟通用設定不一樣" in text and same.is_visible(), text)
    c.shot("2_book")
    was = state(a)
    same.click()
    ok("套用：這本換成現在的通用設定，別本不動", until(lambda: state(b).get("alone") == "original" and state(b)["versions"][0] == "T-ja") and state(a) == was and until(lambda: not same.is_visible()), (state(b), state(a)))
    # 上面三列換了：先做好的那幾種跟著換，做好的不刪
    kinds = lambda i: detail(i).get("kinds")  # noqa: E731
    app.prep.choose(b, "pick", ["B1", "C1"])
    until(lambda: kinds(b) == ["B1", "C1"])
    pg.keyboard.press("Escape")
    app.books.set_state(b, {"level": "B1", "versions": ["*", "ZH"], "sides": ["simple", "zh"], "alone": "*"})
    pg.reload()
    pg.locator(f'[data-book="{b}"] .gr-trio-set').wait_for()
    box(b)
    pg.locator("#r-view-2-lang").select_option("T-ja")
    ok("要處理什麼：右頁換成別種語言，那一種跟著打開，另外加的留著", until(lambda: set(kinds(b)) == {"B1", "C1", "T-ja"}) and state(b)["versions"] == ["*", "T-ja"], (kinds(b), state(b)))
    ok("左頁照樣寫 B1", pg.locator("#r-view-1-level").input_value() == "B1", js("[...document.querySelectorAll('dialog[open] .gr-which select')].map((x) => x.value)"))
    pg.locator("#r-view-2-lang").select_option("own")
    ok("右頁換回英文：左頁已經是 B1，停在原文、不對調，不再看的關掉", until(lambda: set(kinds(b)) == {"B1", "C1"}) and pg.locator("#r-view-2-level").input_value() == "original" and state(b)["sides"] == ["simple", "original"], (kinds(b), state(b)))
    ok("加了新的一種也列出來", js("[...document.querySelectorAll('.r-list li')].filter((e) => e.checkVisibility()).map((e) => e.querySelector('.gr-item div div').firstChild.textContent)") == ["改寫 B1", "改寫 C1"], js("document.querySelector('.r-list').innerText"))
    pg.keyboard.press("Escape")
    c.open(a)
    got = js("[F.level, F.mode, F.settings.compare_left, F.settings.compare_right].join()")
    ok("打開照這本自己的", got == "B1,compare,simple,original", got)
    usual = app.settings.get("sides")
    js("F.setSides('original', 'simple')")
    ok("在書裡換左右：只改這一本，通用設定不動", until(lambda: state(a)["sides"] == ["original", "simple"]) and app.settings.get("sides") == usual, (state(a), app.settings.get("sides")))
    js("F.setLevel('B2')")
    ok("在書裡換難度：左右與單頁同一級的一起換，只記在這本", until(lambda: state(a)["level"] == "B2" and state(a)["alone"] == "*" and state(a)["versions"][0] == "*") and app.settings.get("levels")["en"] != "B2", (state(a), app.settings.get("levels")))
    bad = [pg.request.put(f"{c.base}/api/settings", data=json.dumps({"sides": {"en": x}}), headers={"Origin": c.base, "Content-Type": "application/json"}).status for x in (["zh", "zh"], ["zh"], ["zh", "nope"], "zh")]
    ok("左右寫錯的不收", bad == [400] * 4 and app.settings.get("sides") == usual, bad)


MUTANTS = [
    ("web/shelf.js", "const MOST_ROWS = 10;", "const MOST_ROWS = 10 ;", None),
    ("web/two.js", "(i && codesOf(now)[3 - i] === level ? 'original' : level)", "level", "停在原文"),
    ("web/two.js", "x === '*' ? level : x; };", "x; };", "左頁照樣寫 B1"),
    ("graded_reader/books.py", " and old != self.packs.level(self.packs.books[code])", "", "當成沒改過"),
    ("graded_reader/books.py", '**({"level": old} if keep else {}), ', "", "不一樣的：留著"),
    ("graded_reader/books.py", "if code and (not r[\"kept\"] or json.loads(r[\"kept\"]) != code):", "if False:", "更新時就固定下來"),
    ("graded_reader/server.py", " and two[0] != two[1]", "", "左右寫錯的不收"),
    ("web/two.js", "const next = i ? { ...now, ...put(now, i - 1, code) } : { ...now, alone: code }", "const next = { ...now, ...put(now, Math.max(0, i - 1), code), alone: i ? now.alone : code }", "左頁不跟著"),
    ("web/sides.js", "what === a ? b : a, what", "a, what", "右頁選左頁有的也是對調"),
    ("web/program.js", "opens?.again(); langs", "langs", "不用關掉就看得到"),
    ("web/two.js", "lang.dispatchEvent(new CustomEvent('gr:open', { bubbles: true }));", "", "馬上可以接著選"),
    ("web/ready.js", "follow.hidden = same;", "", "套用"),
    ("web/reader/flow.js", "code, true));\n    } else (", "code));\n    } else (", "在書裡換難度"),
    ("graded_reader/books.py", 'if k.split("@")[0] in changes and "@" in k', "if False", "這本改過一次之後"),
    ("graded_reader/books.py", "for k, x in theirs.items() if x != out[k]", "for k, x in theirs.items() if False", "更新：平板自己選過的"),
    ("web/ready.js", "views.set(three()); moved(was, code);", "views.set(three());", "要處理什麼：右頁換成別種語言"),
    ("web/ready.js", "left = [...picked].filter((k) => codes.includes(k) || !was.includes(k))", "left = [...picked]", "右頁換回英文"),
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
