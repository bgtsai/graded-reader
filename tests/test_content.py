"""書的語言以內文為準：標錯的、書架上以前加的都照內文；使用者自己選過的不動，做好的一樣都不能少。
python3 tests/test_content.py [引擎…]（--no-pages 只測後端）[--shots 資料夾]；--mutants 逐條改壞。ONLY="程式片段|程式片段" 只跑幾條。"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
from graded_reader import db as dbm, packs, segment  # noqa: E402
import caught
from test_flow import BAD, ENGINES, Case, check, fx  # noqa: E402
from test_tongues import FRENCH, JAPANESE  # noqa: E402

EN_TEXT, FR_TEXT, JA_TEXT = " ".join(fx.ENGLISH), " ".join(FRENCH) * 3, " ".join(JAPANESE) * 3
ZH_TEXT = "從前有一個人住在山上，他每天早上都到河邊去看水。" * 60
# 西班牙文這類：法文的常用字也佔三成多，標了就不能推翻
NEAR = "La noche de invierno el viento movía los árboles y un hombre viejo entró en la casa de su madre, que dormía sola. " * 8
KO_TEXT = "옛날 어느 산골 마을에 가난한 나무꾼이 살고 있었습니다. " * 40   # 沒有包的語言，只看文字認得出來
SERBIAN = "Стари човек је ишао полако према реци и гледао у воду. " * 12


def until(f, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if f():
            return True
        time.sleep(0.03)
    return bool(f())


def guess():
    p = packs.Packs({"native": "zh-Hant"}, pathlib.Path("/nonexistent"))
    for text, tag, want in [
        (EN_TEXT, "en", ""), (EN_TEXT, "en-us", ""), (EN_TEXT, "fr", "en"), (EN_TEXT, "zh", "en"), (EN_TEXT, "de", "en"), (EN_TEXT, "english", "en"), (EN_TEXT, "", "en"), (EN_TEXT, "und", "en"),
        (FR_TEXT, "fre", ""), (FR_TEXT, "en", "fr"), (JA_TEXT, "en", "ja"), (JA_TEXT, "jpn", ""), (JA_TEXT, "zh", "ja"),
        (ZH_TEXT, "en", "zh-Hant"), (ZH_TEXT, "zh-tw", ""), (ZH_TEXT, "zho", ""), (ZH_TEXT, "yue", ""), (ZH_TEXT, "ja", "zh-Hant"),
        (KO_TEXT, "en", "ko"), (KO_TEXT, "kor", ""), (KO_TEXT, "ko", ""), (KO_TEXT, "", ""),
        (NEAR, "es", ""), (NEAR, "", "fr"), (SERBIAN, "en", ""), ("Too short to tell.", "fr", ""), ("Zug um Zug " * 60, "en", ""),
        (EN_TEXT[:3000] + ZH_TEXT[:900], "en", ""), (EN_TEXT[:3000] + ZH_TEXT[:900], "zh", ""),   # 中英對照的書照標的
    ]:
        got = p.guess(text, tag)
        check(f"標 {tag or '（沒標）'}、內文「{text[:8]}…」→ {want or '照標的'}", got == want, got)


def intro(tmp):
    """前面一大篇英文導讀的法文書：不能只看開頭。"""
    from graded_reader.epub import Epub
    p = packs.Packs({"native": "zh-Hant"}, pathlib.Path("/nonexistent"))
    with Epub(fx.epub(tmp / "intro.epub", lang="", chapters=[(EN_TEXT + " ") * (70_000 // len(EN_TEXT) + 1), *[FR_TEXT * 60] * 6])) as b:
        check("開頭是英文導讀的法文書：看整本", b.info(p.guess)["guess"] == "fr")


SEEDED = {"kept", "versions", "sides", "alone"}  # 用什麼打開：更新之後每一本自己抄一份
OLD = [  # (書名, 書檔標的, 內文, 以前記的 info, 每本書的狀態)
    ("Wrong", "en", FRENCH * 2, {"lang": "en", "guess": ""}, {"level": "B2", "view": "rewrite", "position": {"cfi": "x", "fraction": 0.4}, "bookmarks": {"m": {"cfi": "y"}}, "prep": {"mode": "pick", "kinds": ["B2", "ZH"], "paid": True}, "prep_at": "k"}),
    ("Right", "en", fx.ENGLISH, {"lang": "en", "guess": ""}, {"level": "C1", "position": {"cfi": "r"}, "prep": {"mode": "pick", "kinds": ["C1"], "paid": True}}),
    ("Mine", "en", FRENCH * 2, {"lang": "en", "guess": ""}, {"lang": "en", "level": "A2"}),
    ("Hidden", "fr", fx.ENGLISH, {"lang": "fr", "guess": ""}, {"position": {"cfi": "h"}}),
    ("Older", "", fx.ENGLISH, {"lang": "", "english": True}, {"level": "B2"}),
    ("Chinese", "en", [ZH_TEXT], {"lang": "en", "guess": ""}, {"level": "B1"}),
    ("Gone", "en", FRENCH, {"lang": "en", "guess": ""}, {"level": "B2"}),
    ("Broken", "en", FRENCH, {"lang": "en", "guess": ""}, {"level": "B2"}),
]


def old_home(home):
    """這一版以前的資料：真的從檔案開，做好的、單詞本、人名、書籤都有。"""
    (home / "books").mkdir(parents=True)
    main = dbm.Database(home / "graded-reader.db", dbm.MIGRATIONS[:17])
    run = main.run
    for i, (title, tag, chapters, info, state) in enumerate(OLD, 1):
        run("INSERT INTO book(id,source,source_key,title,author,info,file_stamp,added_at) VALUES(?,'file',?,?,'',?,'s',?)", (i, f"k{i}", title, json.dumps({"kind": "text", "words": 900, **info}), i))
        for k, v in state.items():
            run("INSERT INTO book_state VALUES(?,?,?,1.0)", (i, k, json.dumps(v)))
        if title == "Broken":
            (home / f"books/{i}.epub").write_bytes(b"PK broken")
        elif title != "Gone":
            fx.epub(home / f"books/{i}.epub", title=title, lang=tag, chapters=chapters)
    for n in range(40):
        run("INSERT INTO rewrite VALUES(?,?,'m','p',?,1.0)", (f"key{n}", ("B2", "ZH")[n % 2], json.dumps([f"out {n}"])))
    run("INSERT INTO rewrite_bin VALUES('gone','B1','m','p','[]',1.0,?)", (time.time(),))
    run("INSERT INTO word(key,word,ipa,zh,added_at,lang,native) VALUES('walk','walk','','走',1.0,'en','zh-Hant')")
    run("INSERT INTO click(word_id,at,book_id,title,chapter,cfi,surface,sentence,shown,level,zh_key,sense_key) VALUES(1,1.0,1,'Wrong','c','x','walk','They walk.','They walk.','','','')")
    run("INSERT INTO answer VALUES('zh','k','{}','m','p',1.0,'en')")
    run("INSERT INTO name(book_id,name,seen) VALUES(1,'Dupont',3)")
    run("INSERT INTO name_said VALUES(1,'Dupont','ZH','杜邦',1,1.0)")
    main.close()


KEEP = ("rewrite", "rewrite_bin", "word", "click", "answer", "name_said", "review", "feedback", "batch")


def upgrade(tmp):
    from graded_reader import server as srv
    from graded_reader.epub import Epub
    home, reads, real = tmp / "old", [], Epub.info
    old_home(home)
    con = dbm.Database(home / "graded-reader.db")
    was = {t: con.all(f"SELECT * FROM {t}") for t in KEEP}
    books, states, version = con.all("SELECT * FROM book"), con.all("SELECT * FROM person_state"), con.version
    con.close()
    Epub.info = lambda self, g: reads.append(self.title) or real(self, g)
    app = srv.App(home)
    try:
        b = {title: i for i, (title, *_) in enumerate(OLD, 1)}
        code = lambda t: app.books.code_of(b[t])
        own = lambda n: {k: v for k, v in app.books.state(n).items() if k not in SEEDED}
        info = lambda t: json.loads(app.books.get(b[t])["info"])
        check("書架上的都重看過", until(lambda: all(app.books.looked(info(t)) for t in b if t != "Gone")), {t: info(t) for t in b})
        check("標英文、內文法文 → 法文", code("Wrong") == "fr", info("Wrong"))
        check("標對的不變", code("Right") == "en" and info("Right")["guess"] == "", info("Right"))
        check("標法文、內文英文 → 英文", code("Hidden") == "en", info("Hidden"))
        check("使用者自己選過的不動", code("Mine") == "en" and own(b["Mine"]) == {"lang": "en", "level": "A2"}, app.books.state(b["Mine"]))
        check("以前只記了是不是英文的照舊", code("Older") == "en" and app.books.state(b["Older"])["level"] == "B2")
        check("中文書標成英文：不再當英文處理，分在中文", code("Chinese") == "zh-Hant" and app.books.public(b["Chinese"])["speaks"] == "zh-Hant" and app.books.public(b["Chinese"])["tag"] == "zh-Hant", app.books.public(b["Chinese"]))
        check("書檔不在、壞掉的照標的", code("Gone") == "en" and code("Broken") == "en" and own(b["Gone"]) == {"level": "B2"} == own(b["Broken"]))
        check("書檔標的還記著", info("Wrong")["lang"] == "en" and info("Hidden")["lang"] == "fr")
        app.books.seed_all()   # 換了語言，照新的語言重抄（平常是書架清單、背景處理叫的）
        st = app.books.state(b["Wrong"])
        check("位置、書籤、看哪一種都在", all(st[k] == OLD[0][4][k] for k in ("position", "bookmarks", "view", "prep_at")), st)
        check("看英文的那一級收著，不用在法文上", st.get("levels") == {"en": "B2"} and st["level"] == "B1" and st["kept"] == "fr", st)
        check("外部 API 要錢：語言變了的不會自己開始，沒變的照舊", st["prep"] == {"mode": "pick", "kinds": ["B2", "ZH"], "paid": False} and own(b["Right"]) == OLD[1][4], (st["prep"], app.books.state(b["Right"])))
        turned = {b[t] for t in ("Wrong", "Hidden", "Chinese")}
        app.names.close()
        check("做好的改寫、翻譯、單詞本、譯名一列都沒少", {t: app.db.all(f"SELECT * FROM {t}") for t in KEEP} == was, [t for t in KEEP if app.db.all(f"SELECT * FROM {t}") != was[t]])
        now = {r["id"]: r for r in app.db.all("SELECT * FROM book")}
        check("書的其他欄位都沒動", len(now) == len(books) and all({**r, "info": ""} == {**now[r["id"]], "info": ""} for r in books))
        kept = lambda rows: sorted((r["book_id"], r["person"], r["key"], r["value"]) for r in rows if r["book_id"] not in turned and r["key"] not in SEEDED)
        left = kept(app.db.all("SELECT * FROM person_state"))
        check("沒變的書，狀態一個都沒動", kept(states) == left, sorted(set(kept(states)) ^ set(left)))
        check("資料版本沒有變", app.db.version == version)
        app.books.speak(b["Wrong"], "en")
        app.books.seed_all()
        check("使用者改回英文：原本那一級就接上", app.books.state(b["Wrong"])["level"] == "B2" and code("Wrong") == "en")
    finally:
        app.close()
    n = len(reads)
    app = srv.App(home)
    try:
        time.sleep(0.8)
        check("看過的不再讀", len(reads) == n and n >= 6, reads)
        check("再開一次還是一樣", app.books.code_of(b["Hidden"]) == "en" and app.books.state(b["Wrong"])["lang"] == "en")
    finally:
        app.close()
        Epub.info = real


def pages(c):
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    app.settings.update({"languages": ["en", "fr"], "levels": {"en": "B1"}, "mode": "rewrite"})
    app.grades.rest = 0
    en = c.add(fx.epub(c.tmp / "en.epub", title="Emma", lang="fr", chapters=fx.ENGLISH * 6))
    fr = c.add(fx.epub(c.tmp / "fr.epub", title="Bovary", lang="en", chapters=FRENCH))
    zh = c.add(fx.epub(c.tmp / "zh.epub", title="Shan", lang="en", chapters=[ZH_TEXT]))
    app.grades.changed()
    ok("新加入的照內文", [app.books.code_of(b) for b in (en, fr, zh)] == ["en", "fr", "zh-Hant"])
    pg.goto(c.base + "/")
    pg.locator(f'[data-book="{fr}"] .gr-rung').first.wait_for()
    rows = lambda b: [x[1] for x in js(fx.CARD, b)["rows"] if x[1] != "原文"]
    listed = lambda: js("[...document.querySelectorAll('.s-part')[0].querySelectorAll('[data-book]')].map((e) => +e.dataset.book)")
    ok("書卡列那種語言的級數，母語寫的書沒有翻譯", rows(fr)[:-1] == packs.own("book", "fr").levels and "B1" in rows(en) and rows(zh) == packs.own("book", "zh-Hant").levels, (rows(fr), rows(en), rows(zh)))
    ok("照內文是英文的書有原文分級", c.until(f"document.querySelector('[data-book=\"{en}\"] .gr-scale')?.getAttribute('aria-label')?.startsWith('原文約')", 10))
    # 變成以前那樣（只有標的），書架開著時背景看完就跟著變
    for b, tag in ((fr, "en"), (en, "fr")):
        app.db.run("UPDATE book SET info=? WHERE id=?", (json.dumps({"kind": "text", "lang": tag, "guess": "", "words": 900}), b))
    app.db.run("DELETE FROM grade")
    app.grades._have.clear()
    app.grades.changed()
    until(lambda: app.db.one("SELECT 1 FROM grade WHERE key=?", (f"b{en}",)))
    pg.reload()
    pg.locator(f'[data-book="{fr}"] .gr-rung').first.wait_for()
    was = app.settings.get("prep")
    app.settings.update({"prep": True})     # 關著的話本來就什麼都不做，看不出來
    ok("還沒重看：照標的，但不會先開始處理", app.books.code_of(fr) == "en" and fr not in {b["id"] for b in app.prep._wanted(app.prep._books())})
    app.settings.update({"prep": was})
    pg.locator(".s-lang").select_option("fr")
    ok("照標的：篩選法文看到的是標錯的那本", until(lambda: listed() == [en]), listed())
    app.books.changed()
    ok("看完書架自己跟著變", until(lambda: app.books.code_of(fr) == "fr") and until(lambda: listed() == [fr]), listed())
    pg.locator(".s-lang").select_option("")
    ok("分級也重算", c.until(f"document.querySelector('[data-book=\"{en}\"] .gr-scale')?.getAttribute('aria-label')?.startsWith('原文約')", 10))
    c.shot("1_shelf")
    # 背景還沒輪到就打開
    app.db.run("UPDATE book SET info=? WHERE id=?", (json.dumps({"kind": "text", "lang": "en", "guess": "", "words": 900}), zh))
    app.db.run("UPDATE book SET info=? WHERE id=?", (json.dumps({"kind": "text", "lang": "en", "guess": "", "words": 900}), fr))
    c.open(fr)
    ok("打開之前先看過，裡面就是對的", js("[F.pack.code, F.tag].join()") == "fr,fr", js("[F.pack.code, F.tag].join()"))
    pg.goto(f"{c.base}/read/{zh}")
    pg.wait_for_selector("#cwfm-loading", state="detached", timeout=30000)
    ok("中文書照中文排", c.until("window.__gr?.flow?.tag === 'zh-Hant'"))


# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("graded_reader/epub.py", "import html\n", "import html  # 對照\n", None),
    ("graded_reader/packs.py", "SURE = 1.3 ", "SURE = 1.0 ", "標 es"),
    ("graded_reader/packs.py", 'got = "" if said == "" else written(text)', 'got = ""', "標 en、內文「옛날"),
    ("graded_reader/packs.py", "got == SHORT.get(first, first)", "got == first", "標 kor"),
    ("graded_reader/packs.py", 'return info.get("guess") or info.get("lang") or ""', 'return info.get("lang") or info.get("guess") or ""', "→ 法文"),
    ("graded_reader/epub.py", "for i in range(SAMPLE_PIECES))", "for i in range(1))", "看整本"),
    ("graded_reader/books.py", 'self._put(book_id, {"prep": {**state["prep"], "paid": False}})', "pass", "外部 API"),
    ("graded_reader/books.py", "            self._put(book_id, self._levels(book_id, was, state))\n            if state.get", "            pass\n            if state.get", "收著"),
    ("graded_reader/books.py", "if self.looked(old) or", "if False or", "不再讀"),
    ("graded_reader/books.py", "            except BadEpub:\n                new = {}\n", "            except ZeroDivisionError:\n                new = {}\n", "都重看過"),
    ("graded_reader/prep.py", 'if b["looked"] and not', "if not", "不會先開始"),
    ("graded_reader/grade.py", 'was == stamp + self._mark(code)', 'was is not None', "分級也重算"),
    ("graded_reader/server.py", '            self.hub.send("packs", what="books")\n', "", "跟著變"),
    ("graded_reader/books.py", "        self.check(book_id)   # 背景還沒輪到它", "        # 背景還沒輪到它", "打開之前"),
    ("web/read.js", "tag = book.tag", "tag = book.lang || book.info.lang || ''", "中文書照中文排"),
]


def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for n, (file, old, new, label) in caught.left(enumerate(MUTANTS), lambda x: x[1]):
        if n and only and not any(x in old for x in only.split("|")) or n and label is None:
            continue
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, old
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__, ENGINES[0]], env={**os.environ, "GR_ROOT": str(home), "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True, encoding="utf-8")
            fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
            good = r.returncode == 0 if label is None else any(label in x for x in fails)
            caught.mark(MUTANTS[n], good)
            missed += not good
            print(("ok   " if good else "MISS ") + f"{file}  {old[:50]!r} → {[x[:60] for x in fails][:3]}", "" if good else r.stderr[-400:], flush=True)
            if not n and not good:
                return 1
    return missed


def main():
    if "--mutants" in sys.argv:
        sys.exit(mutate())
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        guess()
        intro(t)
        upgrade(t)
        if "--no-pages" not in sys.argv:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                for name in ENGINES:
                    (t / name).mkdir()
                    c = Case(pw, name, t / name)
                    try:
                        pages(c)
                        c.ok("沒有錯誤訊息", not [e for e in c.errs if "calibre/books" not in e and "Load failed" not in e], c.errs[:4])
                    except Exception:
                        c.shot("stopped")
                        raise
                    finally:
                        c.close()
    print(f"{len(BAD)} 項沒過" if BAD else "全部通過")
    sys.exit(bool(BAD))


if __name__ == "__main__":
    main()
