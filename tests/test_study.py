"""匯出學習資料：單字、句子、書籤挑對了沒、四種檔案的內容、兩個入口。python3 tests/test_study.py [引擎…] [--no-pages] [--shots 資料夾]
--mutants：逐條改壞，確認檢查抓得到。"""
import csv
import io
import json
import pathlib
import re
import sys
import tempfile
import time

import test_doubt
import test_flow as tf
import test_position as tp
import test_words as tw
from test_flow import BAD, check, fx
from graded_reader import server as srv, study, who

DAY = 86400
OLD = "She was \"not\" in a mood,\tto be reasoned <with>."


def seed(app, one, two):
    """兩本書：walk 兩本都查過（第一本先）、child 只有第二本、一個很久以前的字；兩句收藏；四個書籤。"""
    now = time.time()
    click = lambda word, book, title, sentence, at: (app.words.add({"word": word, "surface": word, "sentence": sentence, "shown": sentence, "book_id": book, "title": title, "chapter": "Ch 1", "cfi": "epubcfi(/6/2!/4/2)", "level": ""}),
                                                     app.db.run("UPDATE click SET at=? WHERE id=(SELECT max(id) FROM click)", (at,)))
    click("walk", one, "甲書", "They walk home.", now - 9 * DAY)
    click("walk", two, "乙書", "A long walk, he said.", now - 8 * DAY)
    click("child", two, "乙書", "The child = a girl.", now - 3 * DAY)
    click("fortune", one, "甲書", "A good fortune.", now - 40 * DAY)
    for w, days in (("walk", 9), ("child", 3), ("fortune", 40)):
        app.db.run("UPDATE word SET added_at=? WHERE word=?", (now - days * DAY, w))
    app.saved.add({"text": OLD, "book_id": two, "title": "乙書", "chapter": "Ch 2", "cfi": "epubcfi(/6/4!/4/2)", "level": "B1", "shown": "She did not want to listen.", "zh": "她聽不進去。", "lang": "en"})
    app.saved.add({"text": "=1+1 is two.", "book_id": one, "title": "甲書", "chapter": "", "cfi": "", "zh": "等於二。", "lang": "en"})
    app.db.run("UPDATE saved SET added_at=? WHERE text LIKE '=1%'", (now - 60 * DAY,))
    ms = lambda days: (now - days * DAY) * 1000
    for i, m in enumerate([{"cfi": "epubcfi(/6/10!/4/2)", "fraction": .15, "created": ms(1), "excerpt": "Far *line*.", "note": "再看\n一次"},
                           {"cfi": "epubcfi(/6/4!/4/2)", "fraction": .1, "created": ms(2), "excerpt": "Near line.", "chapter": "Ch 2"},
                           {"cfi": "epubcfi(/6/4!/4/8)", "fraction": .2, "created": ms(50), "name": "只有位置"}, {"cfi": 5}]):
        app.books.set_bookmark(two, f"m{i}", m)


def put(app, path):
    with open(path, "rb") as f:
        got = app.books.add_file(f, path.stat().st_size)
    return got["id"] if isinstance(got, dict) else got


def back(tmp):
    app = srv.App(tmp / "data")
    try:
        one, two = (put(app, fx.rich_epub(tmp / f"{n}.epub", repeat=5 if n == "a" else 6, unique=True)) for n in "ab")
        seed(app, one, two)
        got = study.gather(app)
        json.dumps(got)
        check("書籤照書的順序，壞掉的那一個跳過", [m["fraction"] for m in got["marks"]] == [.1, .2, .15] and {m["book_id"] for m in got["marks"]} == {two}, got["marks"])
        check("時間換成秒", abs(got["marks"][2]["at"] - (time.time() - DAY)) < 60)
        walk = next(w for w in got["words"] if w["word"] == "walk")
        check("單字帶每次查到的句子，新的在前", [c["book_id"] for c in walk["met"]] == [two, one], walk)
        check("句子帶改寫與翻譯", [s["shown"] for s in got["sentences"] if s["book_id"] == two] == ["She did not want to listen."], (one, two, got["sentences"]))
        app.books.remove(two)
        check("從書架移除的書，書籤還在", len(study.gather(app)["marks"]) == 3 and study.gather(app)["books"][two]["on_shelf"] is False)
        with who.acting(app.people.add("二號")):
            other = study.gather(app)
        check("別人的看不到", not other["words"] and not other["sentences"] and not other["marks"], other)
    finally:
        app.close()


def pages(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    one, two = (c.add(fx.rich_epub(c.tmp / f"{n}.epub", repeat=5 if n == "a" else 6, unique=True)) for n in "ab")
    app.settings.update({"mode": "original", "auto_add": False})
    for b, t in ((one, "甲書"), (two, "乙書")):
        app.db.run("UPDATE book SET title=? WHERE id=?", (t, b))
    seed(app, one, two)
    pg.goto(c.base + "/words")
    c.until("document.querySelectorAll('.w-row').length === 3", 5)
    D = "document.querySelector('dialog[open]')"
    picks = f"[...{D}.querySelectorAll('.gr-picks button')].map((b) => b.textContent + (b.getAttribute('aria-pressed') === 'true' ? '*' : ''))"
    press = lambda name: pg.locator("dialog[open]").get_by_role("button", name=re.compile(name)).first.click()
    pg.get_by_role("button", name="匯出", exact=True).click()
    ok("從單詞本打開：單字、句子先勾，寫幾個", c.until(f"{picks}.join() === '單字 3*,句子 2*,書籤 3'", 5), js(picks))
    c.shot("1_dialog")
    pick = lambda label, value: pg.locator(f'dialog[open] select[aria-label="{label}"]').select_option(value)
    pick("哪段時間", "30")
    ok("只看最近 30 天：數字跟著變", js(picks) == ["單字 2*", "句子 1*", "書籤 2"], js(picks))
    pick("哪些書", f"b{one}")
    ok("只看一本：兩本都查過的字也算", js(picks) == ["單字 1*", "句子 0*", "書籤 0"], js(picks))
    press("單字")
    ok("沒有東西就不能匯出，寫原因", js(f"[...{D}.querySelectorAll('.gr-acts button')].map((b) => b.getAttribute('aria-disabled') + b.title)[0]").startswith("true選的這些沒有東西"))
    press("單字")
    pick("哪些書", "")
    pick("哪段時間", "0")
    press("書籤")

    def take(fmt):
        if not js(f"!!{D}"):
            pg.get_by_role("button", name="匯出", exact=True).click()
            c.until(f"{picks}[0] === '單字 3*'", 5)
            press("書籤")
        pick("格式", fmt)
        with pg.expect_download() as d:
            pg.locator("dialog[open] .gr-acts button").first.click()
        path = c.tmp / f"out.{fmt}"
        d.value.save_as(path)
        return d.value.suggested_filename, path

    name, page = take("html")
    ok("檔名寫是什麼、哪一天", re.fullmatch(r"學習資料 \d{4}-\d\d-\d\d\.html", name), name)
    ok("匯出完視窗關掉", not js(f"!!{D}"))
    table = list(csv.reader(io.StringIO(take("csv")[1].read_bytes().decode("utf-8-sig"))))
    ok("表格：一列一筆、每列一樣多欄", len(table) == 9 and {len(r) for r in table} == {13}, table)
    ok("引號、Tab 照原樣", any(r[2] == re.sub(r"\s+", " ", OLD) for r in table), [r[2] for r in table])
    ok("= 開頭的不會變成算式", any(r[2] == " =1+1 is two." for r in table) and not any(x[:1] in ("=", "+", "@") for r in table for x in r))
    ok("表格的第一個位元組是 BOM", (c.tmp / "out.csv").read_bytes()[:3] == b"\xef\xbb\xbf")
    md = take("md")[1].read_text(encoding="utf-8")
    ok("Markdown：一本書一段，字標粗、符號不會變格式", md.count("\n## ") == 2 and "A long **walk**" not in md and "They **walk** home." in md and "Far \\*line\\*." in md, md)
    ok("書籤有回到書裡的連結", f"/read/{two}#cfi=epubcfi" in md)
    lines = take("anki")[1].read_text(encoding="utf-8").splitlines()
    cards = [x.split("\t") for x in lines if not x.startswith("#")]
    ok("Anki：四欄、每張卡片的身分不同", lines[0] == "#separator:tab" and {len(x) for x in cards} == {4} and len({x[0] for x in cards}) == len(cards) == 6, cards)
    ok("Anki：HTML 換過、句子裡的字標粗、書籤的筆記換行", any("&#60;with&#62;" in x[1] for x in cards) and any("They <b>walk</b> home." in x[1] for x in cards) and any(x[2] == "再看<br>一次" for x in cards), cards)
    ok("Anki：一本書一副牌", {x[3] for x in cards} == {"甲書", "乙書"})

    # ---- 匯出的網頁 ----
    out = c.ctx.new_page()
    out.goto(page.as_uri())
    ok("網頁：兩本、三種都有", sorted(out.locator("h2").all_text_contents()) == sorted(["甲書", "乙書"]) and out.locator("h3").count() == 5, out.locator("h3").all_text_contents())
    ok("左邊沒有意思，右邊才有", "她聽不進去" in " ".join(out.locator(".c").all_text_contents()) and "她聽不進去" not in " ".join(out.locator(".l").all_text_contents()))
    ok("書裡的標籤只是字", "reasoned <with>." in out.locator("main").inner_text() and out.locator("with").count() == 0)
    if tf.SHOTS:
        out.screenshot(path=str(tf.SHOTS / f"{c.name}_2_page.png"), full_page=True)
    seen = "() => [...document.querySelectorAll('.c>*')].filter((e) => getComputedStyle(e).visibility === 'visible').length"
    all_ = out.evaluate(seen)
    out.locator(".hide").click()
    ok("〔遮住右邊〕：右邊全部看不到，左邊還在", all_ > 0 and out.evaluate(seen) == 0 and out.locator(".w").first.is_visible() and out.locator(".hide").inner_text() == "全部顯示", out.evaluate(seen))
    out.locator(".c").first.click()
    ok("點一格只看那一格", 0 < out.evaluate(seen) < all_)
    out.locator(".hide").click()
    ok("再按一次全部看得到", out.evaluate(seen) == all_)
    out.emulate_media(media="print")
    ok("列印時沒有那顆按鈕", not out.locator(".hide").is_visible())
    out.close()

    # ---- 視窗半寬：上面那一排不能疊在一起 ----
    for wide in (600, 700, 800, 1000):
        pg.set_viewport_size({"width": wide, "height": 700})
        c.rest(150)
        hit = js("(() => { const b = [...document.querySelectorAll('.w-head>.gr-cells:first-child>*')].filter((e) => e.offsetWidth).map((e) => [e, e.getBoundingClientRect()]); return b.flatMap(([e, r], i) => b.slice(i + 1).filter(([, q]) => r.left < q.right - 1 && q.left < r.right - 1 && r.top < q.bottom - 1 && q.top < r.bottom - 1).map(([f]) => e.textContent + '／' + f.textContent)); })()")
        ok(f"{wide} 寬：單詞本上面那一排沒有疊到", hit == [], hit)
    pg.set_viewport_size({"width": 1100, "height": 800})

    # ---- 從書裡 ----
    c.open(two)
    js("document.querySelector('.cwfm-toolbar-top button[aria-label=\"目錄\"]').click()")
    c.rest(500)
    pg.locator(".cwfm-toc-filter>:last-child").click()
    ok("書裡的目錄打開同一個視窗：這一本、先勾書籤", c.until(f"{picks}.join() === '單字 2,句子 1,書籤 3*'", 5) and js(f"{D}.querySelector('select').value") == f"b{two}", js(picks))
    c.shot("3_reader")
    with pg.expect_download() as d:
        pg.locator("dialog[open] .gr-acts button").first.click()
    ok("檔名是書名", d.value.suggested_filename == "乙書 - 學習資料.html", d.value.suggested_filename)


MUTANTS = [
    ("graded_reader/study.py", "import json\n", "import json  # 對照\n", None),
    ("graded_reader/study.py", "int(n[1]) if n else 0, ", "", "照書的順序"),
    ("graded_reader/study.py", "num[\"created\"] / 1000", "num[\"created\"]", "換成秒"),
    ("graded_reader/study.py", "FROM my_state", "FROM person_state", "別人的看不到"),
    ("web/export.js", "late = (x) => !days ||", "late = (x) => true ||", "30 天"),
    ("web/export.js", "book && w.met.some((c) => c.key === book) ? book : ", "", "先勾書籤"),
    ("web/export.js", "/^[=+\\-@\\t\\r]/.test(s)", "false", "算式"),
    ("web/export.js", "`\\ufeff${rows", "`${rows", "BOM"),
    ("web/export.js", ".replace(/([\\\\`*_[\\]<>#|])/g, '\\\\$1')", "", "不會變格式"),
    ("web/export.js", "`&#${c.charCodeAt(0)};`", "c", "只是字"),
    ("web/export.js", ".replace(/\\r?\\n/g, '<br>')", "", "Anki"),
    ("web/export.js", ".hide{display:none}", "", "列印時"),
    ("web/export.js", ".off .c:not(.see)>*{visibility:hidden}", "", "遮住右邊"),
    ("web/export.js", "if (book) books.value = `b${book.id}`;", "", "這一本"),
    ("web/words.js", "openExport({ what: ['words', 'sentences'] })", "openExport({ what: ['words'] })", "先勾"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_study.py", lambda file: ["chromium"] if file.startswith("web/") else ["--no-pages"])))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        back(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        with tf.sync_playwright() as pw:
            for name in tf.ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = tf.Case(pw, name, pathlib.Path(t))
                    try:
                        pages(c)
                        c.ok("沒有錯誤訊息", not c.errs, c.errs[:5])
                    except Exception as e:  # noqa: BLE001
                        c.shot("stopped")
                        c.ok("測試中斷", False, (str(e)[:500], c.errs[-4:]))
                    finally:
                        c.close()
        BAD.extend(tp.BAD if tp.BAD is not BAD else [])
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
