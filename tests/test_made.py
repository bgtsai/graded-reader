"""做好的改寫與翻譯：拿掉多加的引號（新做的、以前做好的）、逐本逐種刪掉與復原；書架上決定用哪個難度打開。
python3 tests/test_made.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段" 只跑幾個）]"""
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import db as dbm, quotes, segment  # noqa: E402
from graded_reader.packs import EN, ZH_HANT  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402
from test_prep import fx_until  # noqa: E402

# (說明, 原句, 模型寫的, 應該變成)
CASES = [
    ("說話的中間：兩邊都拿掉", "She is not here.", '"She is not here."', "She is not here."),
    ("說話的第一句：收尾的拿掉", "‘You will not be alone.", '"You will not be alone."', '"You will not be alone.'),
    ("說話的最後一句：開頭的拿掉", "I have seen her.’", '"I saw her."', 'I saw her."'),
    ("說到一半，後面有旁白", "I have seen her,’ he said.", '"I saw her," he said.', 'I saw her," he said.'),
    ("旁白在前，話還沒說完", "He turned and said: ‘Come here.", 'He said, "Come here."', 'He said, "Come here.'),
    ("雙引號的書", "“You will not be alone.", "“You are not alone.”", "“You are not alone."),
    ("完整的一句話不動", "‘Come here,’ he said.", '"Come here," he said.', '"Come here," he said.'),
    ("整句都是話不動", "‘Come here.’", '"Come here."', '"Come here."'),
    ("一句拆成兩句，各包一次", "They walked and then they sat.", '"They walked." "Then they sat."', "They walked. Then they sat."),
    ("旁白改成對話：看不出來的不動", "He told her to come.", '"Come here," he said.', '"Come here," he said.'),
    ("句中有引號的字不動", "They called it the ‘Big’ house.", 'They called it the "Big" house.', 'They called it the "Big" house.'),
    ("說話的中間有引號的字", "They called it ‘big’ then.", '"They called it \'big\' then."', "They called it 'big' then."),
    ("結尾是引號的字：不拆它", "The sign said ‘Open’.", 'The sign said "Open."', 'The sign said "Open."'),
    ("撇號不是引號", "’Tis the boys’ house, don’t go.", '"It is the boys\' house. Don\'t go."', "It is the boys' house. Don't go."),
    ("撇號後面接著話：開頭的引號要留", "The boys’ house is big.", '"The boys\' house is big," he said.', '"The boys\' house is big," he said.'),
    ("單引號包的也算", "She is not here.", "‘She is not here.’", "She is not here."),
    ("只多了開頭一個", "She is not here.", '"She is not here.', "She is not here."),
    ("沒有引號不動", "‘You will not be alone.", "You are not alone.", "You are not alone."),
    ("漏句", "‘Hello.", None, None),
    ("只有引號不會變空的", "Yes.", '""', '""'),
]
CHINESE = [
    ("中文：說話的中間", "She is not here.", "「她不在這裡。」", "她不在這裡。"),
    ("中文：第一句", "‘You will not be alone.", "「你不會孤單。」", "「你不會孤單。"),
    ("中文：最後一句", "I have seen her.’", "「我見過她。」", "我見過她。」"),
    ("中文：完整的不動", "‘Come here,’ he said, ‘now.’", "「過來，」他說，「現在。」", "「過來，」他說，「現在。」"),
    ("中文：兩段話不當成一對", "Come here, he said, now.", "「過來，」他說，「現在。」", "「過來，」他說，「現在。」"),
    ("大括號拿掉", "Le proviseur entra.", "{校長}走了進來，轉向{學務主任}。", "校長走了進來，轉向學務主任。"),
    ("大括號是原文就有的不動", "Set {x} here.", "把{x}放這裡。", "把{x}放這裡。"),
    ("中文：裡面還有一層", "She called it ‘big’ then.", "「她說它『大』。」", "她說它『大』。"),
]


def units():
    for level, rows in (("B1", CASES), ("ZH", CHINESE)):
        for label, source, out, want in rows:
            got = quotes.fix(level, source, out, EN, ZH_HANT)
            check(label, got == want, got)
            check(f"{label}：再做一次不會再變", quotes.fix(level, source, got, EN, ZH_HANT) == got, quotes.fix(level, source, got, EN, ZH_HANT))
    # 以前做好的：升級時整理，升級前先備份
    with tempfile.TemporaryDirectory() as t:
        path = pathlib.Path(t) / "graded-reader.db"
        old = dbm.Database(path, dbm.MIGRATIONS[:9])
        text = "‘One came. Two came. Three came.’"
        key, sents = segment.key_of(text, EN), segment.sentences(text, EN)
        out = {"B1": ['"One."', '"Two."', '"Three."'], "ZH": ["「一。」", "「二。」", None]}
        for level, rows in out.items():
            old.run("INSERT INTO rewrite VALUES(?,?,?,?,?,?)", (key, level, "m", "p", dbm.dumps(rows), 5))
        old.run("INSERT INTO rewrite VALUES('lost','B1','m','p',?,5)", (dbm.dumps(['"Two."']),))
        old.run("INSERT INTO batch(at,title,chapter,level,stage,model,engine,prompt,params,source,context,attempts,result,checks,words,seconds,status) VALUES(1,'','','B1','now','m','','p','{}',?,'','[]','[]','{}',1,1,'ok')",
                (dbm.dumps([[key, i, s] for i, s in enumerate(sents)]),))
        old.close()
        new = dbm.Database(path)
        got = {(r["key"], r["level"]): (json.loads(r["out"]), r["at"]) for r in new.all("SELECT * FROM rewrite")}
        check("以前做好的也整理", got[key, "B1"] == (['"One.', "Two.", 'Three."'], 5) and got[key, "ZH"] == (["「一。", "二。", None], 5), got)
        check("找不到原句的不動", got["lost", "B1"][0] == ['"Two."'], got)
        copy = list((path.parent / "backups").glob("*.db"))
        con = sqlite3.connect(copy[0]) if copy else None
        check("升級前的那一份留著", con and '\\"Two.\\"' in con.execute("SELECT out FROM rewrite WHERE level='B1' AND key=?", (key,)).fetchone()[0])
        if con:
            con.close()
        new.close()
        old = dbm.Database(path.with_name("x.db"), dbm.MIGRATIONS[:10])
        old.close()

        def broken(con):
            con.execute("INSERT INTO setting VALUES('half','1')")
            raise RuntimeError
        try:
            dbm.Database(path.with_name("x.db"), [*dbm.MIGRATIONS[:10], broken])
        except RuntimeError:
            pass
        old = dbm.Database(path.with_name("x.db"), dbm.MIGRATIONS[:10])
        check("整理到一半失敗：整個退回", old.version == 10 and not old.one("SELECT * FROM setting WHERE key='half'"))
        old.close()


def steps(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    until = fx_until
    talk = "“I have been to the house by the river. Nobody was there at all. The door was open and the room was cold.” He sat down by the fire and looked at the wall. "
    a = c.add(fx.epub(c.tmp / "a.epub", title="First", chapters=[f"{talk}That was part {n} of the long story. " for n in range(12)]))
    b = c.add(fx.epub(c.tmp / "b.epub", title="Second", chapters=[f"The second book has its own words in part {n}. " * 8 for n in range(8)]))
    app.settings.update({"batch_words": 100, "levels": {"en": "B1"}, "mode": "compare", "compare_left": "zh", "compare_right": "simple"})
    c.ctl(delay=0, wrap=True)
    app.engine.start()
    until(lambda: app.engine.ready, 15)
    app.set_prep(True)
    ok("兩本都準備好", until(lambda: app.prep.status()["state"] == "done", 60), app.prep.status())
    d = lambda i=a: app.prep.status()["detail"][i]
    have = lambda kind, i=a: d(i)["share"][kind][0]
    rows = lambda level: app.db.one("SELECT count(*) n FROM rewrite WHERE level=?", (level,))["n"]
    key, first = next((r["key"], json.loads(r["out"])) for r in app.db.all("SELECT key, out FROM rewrite WHERE level='B1'") if "river" in r["out"])
    ok("新做的存檔前就整理好", first[0][0] == '"' and first[0][-1] != '"' and '"' not in first[1] and first[2][-1] == '"' and first[2][0] != '"' and '"' not in first[3], first)
    zh = json.loads(app.db.one("SELECT out FROM rewrite WHERE level='ZH' AND key=?", (key,))["out"])
    ok("新翻的中文也是", zh[:4] == ["「第1句。", "第2句。", "第3句。」", "第4句。"], zh)

    # ---- 刪掉做好的 ----
    total, others = have("B1"), have("B1", b)
    pg.goto(c.base + "/")
    c.until("/✓/.test(document.querySelector('.gr-ready')?.innerText)", 5)
    pg.locator(f"[data-book='{a}'] .gr-trio-set").click()
    top = pg.locator("dialog").last
    drop, back = (lambda k: top.get_by_role("button", name=f"刪掉做好的{k}", exact=True)), (lambda k: top.get_by_role("button", name=f"復原刪掉的{k}", exact=True))
    drop("改寫 B1").wait_for()
    app.prep.run(a, False)  # 假的模型一下就做好幾段，先停著才看得到「還沒做」
    app.prep.choose(a, "pick", ["A2", "B1", "ZH"])
    ok("沒有做好的：刪除鈕停用，寫原因", c.until("[...document.querySelectorAll('.r-drop')].some((x) => x.getAttribute('aria-label') === '刪掉做好的改寫 A2')", 5) and drop("改寫 A2").get_attribute("aria-disabled") == "true" and "沒有做好" in drop("改寫 A2").get_attribute("title"), (js("[...document.querySelectorAll('.r-drop')].map((x) => [x.getAttribute('aria-label'), x.getAttribute('aria-disabled'), x.title])"), app.prep.status()["detail"][a]["kinds"]))
    app.prep.run(a, True)
    app.prep.choose(a, "auto", [])
    c.shot("1_before")
    drop("改寫 B1").focus()
    pg.keyboard.press("Enter")
    ok("刪掉這本的這一種", until(lambda: have("B1") == 0, 5), d())
    ok("別的種類、別本書都還在", have("ZH") == d()["share"]["ZH"][1] and have("B1", b) == others, (d(), d(b)))
    ok("不會馬上又重做：改成自己選，只剩中文", d()["mode"] == "pick" and d()["kinds"] == ["ZH"], d())
    c.rest(700)
    ok("過一下還是沒有重做", have("B1") == 0)
    ok("寫明可以復原，按鈕換成復原", back("改寫 B1").is_visible() and not drop("改寫 B1").count() and "已刪掉，30 天內可以復原" in top.inner_text(), top.inner_text())
    ok("〔另存〕也跟著少一種", c.until("![...document.querySelectorAll('.r-kind option')].some((o) => o.value === 'B1')", 5))
    ok("鍵盤的位置沒有不見", js("document.activeElement.getAttribute('aria-label')") == "復原刪掉的改寫 B1", js("document.activeElement.outerHTML.slice(0, 200)"))
    c.shot("2_dropped")
    pg.reload()
    c.until("document.querySelector('.gr-trio-set')", 5)
    c.rest(500)
    pg.locator(f"[data-book='{a}'] .gr-trio-set").click()
    back("改寫 B1").wait_for()
    ok("關掉再打開還能復原", back("改寫 B1").is_visible() and not drop("改寫 B1").count())
    # 刪掉之後又做了一點新的：變回刪掉，不管開關有沒有開；刪了新的，連舊的一起可以復原
    c.ctl(delay=0.25, wrap=True)
    app.prep.choose(a, "pick", ["B1", "ZH"])
    until(lambda: have("B1") > 0, 20)
    app.prep.choose(a, "pick", ["ZH"])
    until(lambda: not app.rewriter._running, 5)
    c.ctl(delay=0, wrap=True)
    ok("刪掉後又做了一點：開關關著也刪得掉", 0 < have("B1") < total and c.until("!document.querySelector('.r-drop[aria-label=\"刪掉做好的改寫 B1\"]').hidden", 5) and drop("改寫 B1").get_attribute("aria-disabled") == "false" and not back("改寫 B1").count(), (have("B1"), top.inner_text()))
    c.shot("3_new")
    drop("改寫 B1").click()
    ok("新做的那一點刪掉後，又可以復原", until(lambda: have("B1") == 0 and back("改寫 B1").is_visible(), 5), d())
    back("改寫 B1").click()
    ok("復原：全部回來", until(lambda: have("B1") == total and not d()["gone"], 5), d())
    ok("復原後不多也不少", app.db.one("SELECT count(*) n FROM rewrite_bin")["n"] == 0)
    drop("中文翻譯").click()
    until(lambda: have("ZH") == 0, 5)
    back("中文翻譯").click()
    ok("同一次打開裡復原：原本的選擇也回來", until(lambda: have("ZH") > 0 and d()["mode"] == "off" or d()["kinds"] == ["ZH"], 5), d())

    # ---- 做到一半就刪 ----
    c.ctl(delay=0.25, wrap=True)
    app.prep.choose(b, "pick", ["C1"])
    ok("C1 做到一半", until(lambda: 0 < have("C1", b) < d(b)["share"]["C1"][1] and app.rewriter._running, 20), d(b))
    app.prep.drop(b, "C1")
    ok("做到一半的刪掉、停下來", until(lambda: not app.rewriter._running, 5) and have("C1", b) == 0 and rows("C1") == 0 and d(b)["mode"] == "off", (d(b), rows("C1")))
    c.rest(900)
    ok("手上那一批不會又存回來", rows("C1") == 0 and not [k for k in app.rewriter._partial if k[1] == "C1"], rows("C1"))
    before = d(b)["gone"]["C1"]
    c.ctl(delay=0, wrap=True)
    app.prep.choose(b, "pick", ["C1"])
    until(lambda: have("C1", b) == d(b)["share"]["C1"][1], 20)
    kept = {r["key"]: r["at"] for r in app.db.all("SELECT key, at FROM rewrite WHERE level='C1'")}
    app.prep.drop(b, "C1", back=True)
    ok("重做之後再復原：留新的", before > 0 and {r["key"]: r["at"] for r in app.db.all("SELECT key, at FROM rewrite WHERE level='C1'")} == kept)

    # ---- 放滿 30 天 ----
    app.prep.drop(b, "C1")
    app.db.run("UPDATE rewrite_bin SET gone_at=gone_at-31*86400")
    from graded_reader.rewrite import Store
    Store(app.db, app.prompts)
    ok("放滿 30 天真的刪掉", app.db.one("SELECT count(*) n FROM rewrite_bin")["n"] == 0)
    bad = pg.request.delete(f"{c.base}/api/books/{a}/made/Z9", headers={"Origin": c.base})
    ok("沒有的種類：說清楚", bad.status == 400 and bad.json()["message"], bad.status)


def entering(c):
    """在書架上決定用哪個難度打開：每本自己的、預設的、原文；跟這台裝置平常看的模式怎麼配。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    until = fx_until
    app.set_prep(False)
    a = c.add(fx.rich_epub(c.tmp / "e1.epub", unique=True, short=True))
    b = c.add(fx.epub(c.tmp / "e2.epub", title="Other", chapters=[f"The other book has its own words in part {n}. " * 8 for n in range(3)]))
    dutch = c.add(fx.epub(c.tmp / "e3.epub", title="Dutch", lang="nl", chapters=["Dit is een heel ander boek met andere woorden erin. " * 20]))
    app.settings.update({"mode": "rewrite", "levels": {"en": "B1"}})
    pg.goto(c.base + "/")
    pg.locator(f'[data-book="{a}"] .gr-rung').first.wait_for()
    card = lambda i: js(fx.CARD, i)
    pick = lambda i, name: fx.rung(pg, i, name)
    state = lambda i=a: app.books.state(i)
    ok("沒單獨改過：圈起來的是通用設定那一級", "view" not in state() and card(a)["on"] == "B1" and {"A2", "B1", "B2", "C1"} <= {x[1] for x in card(a)["rows"]} and not pg.locator(f"[data-book='{dutch}'] .gr-rung").count(), card(a))
    pick(a, "A2")
    ok("只改這一本", until(lambda: state().get("level") == "A2", 3) and card(a)["on"] == "A2" and state(b)["level"] == "B1" and app.settings.get("levels").get("en", "B1") == "B1", state())
    app.settings.update({"levels": {"en": "C1"}})
    app.prep.changed()
    until(lambda: app.prep.status()["detail"].get(b, {}).get("level") == "C1", 5)
    ok("改通用設定：沒改過的跟著變，單獨改過的不動", app.prep.status()["detail"][b]["level"] == "C1" and app.prep.status()["detail"][a]["level"] == "A2", app.prep.status()["detail"])
    c.shot("3_enter")
    c.open(a)
    ok("打開就是選的難度", js("[F.level, F.mode].join()") == "A2,rewrite", js("[F.level, F.mode].join()"))
    c.open(b)
    ok("沒選過的用通用設定的難度打開", js("[F.level, F.mode].join()") == "C1,rewrite", js("[F.level, F.mode].join()"))
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-rung').length > 3")
    pick(a, "原文")
    ok("選原文", until(lambda: state().get("view") == "original", 3) and card(a)["on"] == "原文" and state()["level"] == "A2", state())
    ok("看原文的書自動時不改寫", until(lambda: "A2" not in app.prep.status()["detail"][a]["kinds"], 5), app.prep.status()["detail"][a])
    c.open(a)
    ok("打開就是原文，別本不受影響", js("F.mode") == "original" and app.settings.get("mode") == "rewrite")
    c.button("改寫")
    ok("在書裡換成改寫：記住", until(lambda: state().get("view") == "rewrite", 3), state())
    app.settings.update({"mode": "original"})
    c.open(a)
    ok("平常看原文，選了難度的那本照樣看改寫", js("[F.level, F.mode].join()") == "A2,rewrite", js("[F.level, F.mode].join()"))
    app.settings.update({"mode": "compare", "compare_left": "zh", "compare_right": "simple"})
    app.books.set_state(a, {"view": "original"})
    c.open(a)
    ok("對照時：放改寫的那一頁改放原文，中文照樣在", js("[F.mode, F.settings.compare_left, F.settings.compare_right].join()") == "compare,zh,original" and app.settings.get("compare_right") == "simple", js("[F.mode, F.settings.compare_left, F.settings.compare_right].join()"))
    app.settings.update({"compare_left": "original"})
    c.open(a)
    ok("對照是原文和改寫：只剩原文就用單頁", js("F.mode") == "original", js("F.mode"))
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-rung').length > 3")
    pick(a, "B1")
    ok("選回難度：照選的", until(lambda: state().get("view") == "rewrite" and state()["level"] == "B1", 3), state())
    bad = pg.request.put(f"{c.base}/api/books/{a}/state", data=json.dumps({"level": "Z9"}), headers={"Origin": c.base, "Content-Type": "application/json"})
    ok("沒有的難度不存", bad.status == 400 and state()["level"] == "B1", bad.status)
    app.books.set_state(a, {"view": None})
    app.prep.run(a, True)
    app.books.set_state(a, {"view": "original", "prep": None})
    app.prep.run(a, True)
    ok("看原文的書按〔開始〕：真的會準備", until(lambda: app.prep.status()["detail"][a]["kinds"] == ["B1"], 4),  # 背景那一圈剛好在中間看，會先拿到舊的
        app.prep.status()["detail"][a])
    app.set_prep(False)



# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("quotes.py", "import json\n", "import json  # 對照\n", None),
    ("quotes.py", "if before.isalnum() and not opened:", "if False:", "開頭的引號要留"),
    ("quotes.py", "if not quotes.join.search(source):", "if False:", "各包一次"),
    ("quotes.py", "return tidy_other(source, out, book.quotes, native.quotes) if translated(level) else tidy(source, out, book.quotes)", "return tidy(source, out, book.quotes)", "中文：說話的中間"),
    ("quotes.py", "whole = first and close == len(out) - 1", "whole = first and last", "兩段話不當成一對"),
    ("db.py", "    quotes.repair,\n", "    'SELECT 1',\n", "以前做好的也整理"),
    ("quotes.py", 'if out and "{" in out and "{" not in source:', "if False:", "大括號"),
    ("rewrite.py", "quotes.fix(level, s, part.get(j), plan.pair.book, plan.pair.to(level).native)", "part.get(j)", "新做的存檔前就整理好"),
    ("web/ready.js", "const gone = !have && !!it.gone?.[r.kind];", "const gone = (it.gone?.[r.kind] ?? 0) > have;", "開關關著也刪得掉"),
    ("prep.py", "if not back and kind in self.kinds(b):", "if False:", "不會馬上又重做"),
    # r["dropped"] 防的是「刪掉的那一刻剛好有一句正在收」，時間太短造不出來，沒有反證
    ("rewrite.py", "INSERT OR IGNORE INTO rewrite SELECT key,level,model,prompt,out,at FROM rewrite_bin WHERE person IS NULL", "INSERT OR REPLACE INTO rewrite SELECT key,level,model,prompt,out,at FROM rewrite_bin WHERE person IS NULL", "留新的"),
    ("prep.py", 'if self.plain(book) or book["view"] == "original":', "if self.plain(book):", "自動時不改寫"),
    ("prep.py", "        elif not self.kinds(b):", "        elif False:", "真的會準備"),
    ("rewrite.py", 'db.run("DELETE FROM rewrite_bin WHERE gone_at<?"', 'db.run("SELECT ?"', "放滿 30 天"),
]


def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file if "/" in file else home / "graded_reader" / file
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests" / "test_made.py"), ENGINES[0]], capture_output=True, text=True, encoding="utf-8").stdout
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        hit = any(label in x for x in fails) if label else "全部通過" in out
        caught.mark((file, old, new, label), hit)
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", old[:60], "" if hit else fails[:3] or out[-200:], flush=True)
    return missed


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    units()
    with sync_playwright() as pw:
        for name in ENGINES:
            begin = time.time()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                c = Case(pw, name, pathlib.Path(t))
                try:
                    steps(c)
                    entering(c)
                    c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e and "Load failed" not in e], c.errs[:4])
                except Exception as e:  # noqa: BLE001
                    c.shot("stopped")
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if "--mutants" in sys.argv and not BAD:
        sys.exit(bool(mutate()))
    sys.exit(bool(BAD))
