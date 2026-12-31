"""每本書自己的語言：用一種假的語言（三級、名字不同、翻譯照樣是繁體中文）走一遍，跟一本內文一模一樣的英文書放在一起，兩邊不能混。
python3 tests/test_langs.py [引擎…]（--no-pages 只測後端）[--shots 資料夾]；--mutants 逐條改壞。"""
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
from graded_reader import db as dbm, segment  # noqa: E402
from graded_reader.packs import EN, PAIR, Pair  # noqa: E402
from graded_reader.prompts import default  # noqa: E402
import caught
from test_flow import BAD, ENGINES, Case, check, fx  # noqa: E402


def fake(folder, code="eo", levels=("L1", "L2", "L3")):
    d = fx.part("en", "book")
    d.update(code=code, name="Testish", self="Testiŝ", say="eo", level=levels[1])
    d["levels"] = [{"id": x, "rules": f"Rules of {x}."} for x in levels]
    d["detect"] = {**d["detect"], "letters": "latin", "share": 0.1}   # 內文借用英文的：標了 eo 的書要認得出是它
    for k in ("grade", "dictionary"):
        d.pop(k)
    p = folder / "packs" / code
    p.mkdir(parents=True)
    (p / "pack.json").write_text(json.dumps(fx.whole(d, iso3=["epo"])), encoding="utf-8")


def until(f, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if f():
            return True
        time.sleep(0.03)
    return bool(f())


def old_data(tmp):
    """以前的資料：設定的難度、改過的提示詞、單詞本，升級後一樣用得到。"""
    from graded_reader import server as srv
    home = tmp / "old"
    home.mkdir()
    base = dbm.Database(home / "settings.db", dbm.SETTING_MIGRATIONS)
    base.run("INSERT INTO setting VALUES('level','\"B2\"')")
    base.run("INSERT INTO about VALUES('split','1')")
    base.run("INSERT INTO setting VALUES('prompts',?)", (json.dumps({"B1": {"text": "Mine B1"}, "ZH": {"text": "Mine ZH"}}),))
    base.close()
    main = dbm.Database(home / "graded-reader.db", dbm.MIGRATIONS[:11])
    main.run("INSERT INTO word(key,word,ipa,zh,added_at) VALUES('walk','walk','','走',?)", (time.time(),))
    main.run("INSERT INTO answer VALUES('zh','k','{\"zh\":\"走。\"}','m','p',5)")
    main.close()
    app = srv.App(home)
    try:
        check("以前的難度變成英文書的", app.settings.get("levels") == {"en": "B2"} and app.packs.level(EN) == "B2", app.settings.get("levels"))
        check("以前改過的提示詞照用", app.prompts.text("B1", PAIR) == "Mine B1" and app.prompts.text("ZH", PAIR) == "Mine ZH" and app.prompts.text("A2", PAIR).startswith("You rewrite"), app.settings.get("prompts"))
        check("以前的單字算英文的", app.db.one("SELECT lang, native FROM word") == {"lang": "en", "native": "zh-Hant"} and app.words.answer("zh", "k") == {"zh": "走。"})
        app.words.add({"word": "walk", "sentence": "I walk."})
        check("同一個字接在以前那一筆", app.db.one("SELECT count(*) n FROM word")["n"] == 1)
    finally:
        app.close()


def wrong_pack(tmp):
    """寫壞的包不能讓程式開不起來。"""
    from graded_reader import server as srv
    home = tmp / "wrong"
    fake(home)
    (home / "packs/eo/pack.json").write_text("{", encoding="utf-8")
    (home / "packs/xx").mkdir()
    shutil.copy(ROOT / "packs/en/pack.json", home / "packs/xx/pack.json")
    app = srv.App(home)
    try:
        check("寫壞的不收，其他照用，說得出原因", list(app.packs.all) == [p.name for p in sorted((ROOT / "packs").iterdir())] and "行" in app.packs.wrong["eo"] and "資料夾" in app.packs.wrong["xx"], app.packs.wrong)
    finally:
        app.close()


def two(c):
    """兩本內文一樣的書，一本英文、一本假的語言。"""
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    en = c.add(fx.rich_epub(c.tmp / "en.epub", unique=True))
    raw = c.tmp / "eo.epub"
    fx.rich_epub(raw, unique=True)
    import zipfile
    with zipfile.ZipFile(raw) as a, zipfile.ZipFile(c.tmp / "eo2.epub", "w") as b:
        for i in a.infolist():
            t = a.read(i.filename)
            b.writestr(i, t.replace(b"<dc:language>en</dc:language>", b"<dc:language>eo</dc:language>") if i.filename.endswith(".opf") else t)
    eo = c.add(c.tmp / "eo2.epub")
    pair = app.books.pair(eo)
    ok("認得出各自的語言", app.books.pair(en).book.code == "en" and pair.book.code == "eo" and pair.work == ["L1", "L2", "L3", "ZH"], (app.books.public(eo)["pack"]))
    text = "The same words in both."
    ok("內文一樣、語言不同，身分不同", segment.key_of(text, pair.book) != segment.key_of(text, EN) == segment.key_of(text, EN))
    app.start_engine()
    until(lambda: app.engine.ready)

    c.open(eo)
    ok("用那種語言預設的級數", js("F.level") == "L2" and not js("F.blocked"), js("[F.level, F.blocked]"))
    ok("改寫好了", c.until("S().kind === 'ok'"), js("S()"))
    pg.keyboard.press("Enter")
    ok("換成那一級的改寫", c.until("levels().split(' ').every((x) => x === 'L2')") and js("[...F.outs ? [F.outOf(F.pages[0].find((i) => F.fine(i)))] : []][0][0]").startswith("L2~"), js("levels()"))
    c.shot("1_level")
    js("F.step(1)")
    c.until("F.level === 'L3' && S().kind === 'ok' && S().green", 10)
    pg.keyboard.press("Enter")
    ok("更難：L3", c.until("levels().split(' ').every((x) => x === 'L3')", 10), js("levels()"))
    js("F.step(1)")
    ok("最難的就停住", js("F.level") == "L3" and js("document.querySelector('.read-level > :last-child').getAttribute('aria-disabled')") == "true")
    ok("記在這本書上", until(lambda: app.books.state(eo).get("level") == "L3"))
    ok("提示詞是那種語言的", all("Rules of L" in r["text"] for r in app.db.all("SELECT p.text FROM prompt p JOIN batch b ON b.prompt=p.version WHERE b.level LIKE 'L%'")))
    c.button("中文")
    ok("翻譯照樣是中文，寫對書的語言", c.until("F.mode === 'zh' && S().kind === 'ok'", 10) and "of Testish fiction into Traditional Chinese" in app.db.one("SELECT p.text FROM prompt p JOIN batch b ON b.prompt=p.version WHERE b.level='ZH' ORDER BY b.id DESC LIMIT 1")["text"])

    # 英文那本：什麼都還沒有，級數照舊
    keys = [k for k, _ in app.prep.sizes(en)]
    ok("另一本沒有跟著被當成做好了", not app.rewriter.store.have(keys, "ZH", PAIR) and not set(keys) & {k for k, _ in app.prep.sizes(eo)})
    c.open(en)
    ok("英文書照舊 B1", js("F.level") == "B1" and c.until("S().kind === 'ok'"), js("S()"))

    # 查字、單詞本：同一個拼法是兩個字
    c.open(eo)
    c.until("S().kind === 'ok'")
    look = lambda b: js("([w, b]) => fetch(`/api/dict?w=${w}&book=${b}`).then((r) => r.json())", ["river", b])
    ok("沒有詞典的語言不拿英文詞典", look(en)["entries"] and look(eo)["entries"] == [])
    for b in (en, eo):
        app.words.add({"word": "river", "book_id": b, "sentence": "The river was grey.", "title": "T", "cfi": "x"})
    ok("單詞本分開記", app.db.all("SELECT key, lang, zh<>'' AS known FROM word ORDER BY id") == [{"key": "river", "lang": "en", "known": 1}, {"key": "eo:river", "lang": "eo", "known": 0}], app.db.all("SELECT key, lang, zh FROM word"))
    ok("整句翻譯分開存", app.words.translate("The river was grey.", "", app.rewriter, pair, eo)["zh"] and app.db.one("SELECT count(*) n FROM answer WHERE kind='zh' AND lang='eo'")["n"] >= 1)

    # 提示詞各改各的
    fr = Pair(app.packs.books["fr"], PAIR.native, app.packs.natives, app.packs.books)
    app.prompts.save("B1", PAIR, "Only for English", False)
    ok("英文的 B1 改了，法文的 B1 不動", app.prompts.text("B1", PAIR) == "Only for English" != app.prompts.text("B1", fr))
    app.prompts.save("B1", PAIR, default("B1", PAIR), False)
    app.prompts.save("ZH", pair, "Only for Testish", False)
    ok("改一種語言的提示詞，別種不動", app.prompts.text("ZH", pair) == "Only for Testish" and app.prompts.version("ZH", PAIR) == "d6b4457b73")
    app.prompts.save("ZH", pair, app.prompts.public(pair)["ZH"]["default"], False)
    return en, eo


def everywhere(c, eo):
    """勾選一種語言，該出現的每一處都要有；取消、移除就都不見。頁面開著就跟著變。"""
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    put = lambda codes: js("(l) => fetch('/api/settings', { method: 'PUT', body: JSON.stringify({ languages: l }) })", codes)
    filters = lambda: js("[...document.querySelector('.s-lang').options].map((o) => o.value).join()")
    api = lambda p: pg.request.get(c.base + p).json()
    ok("還沒勾選：篩選、提示詞都沒有它", "eo" not in filters() and "eo" not in api("/api/prompts")["langs"] and "eo" not in [b["code"] for b in api("/api/packs")["books"]], filters())
    # 打開它的書：問要不要加
    pg.get_by_role("button", name="閱讀 " + app.books.public(eo)["title"], exact=True).nth(0 if app.books.shelf()[0]["id"] == eo else 1).click()
    ok("打開沒勾選的語言的書：先問", c.until("/要加入「Testiŝ」嗎/.test(document.querySelector('dialog')?.innerText)", 3))
    with pg.expect_navigation():
        pg.get_by_role("button", name="加入", exact=True).click()
    ok("加入就勾選，書照樣打開", until(lambda: "eo" in app.packs.chosen) and f"/read/{eo}" in pg.url, (app.packs.chosen, pg.url))
    c.until("window.__gr?.flow?.ch?.paras", 15)
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-ready').length === 2")
    ok("勾選了：篩選、提示詞、單詞本、複習都有", "eo" in filters() and "eo" in api("/api/prompts")["langs"] and api("/api/review")["langs"] == ["en", "eo"], filters())
    pg.goto(c.base + "/words")
    c.until("document.querySelectorAll('.w-row').length === 2")
    pg.get_by_label("依語言篩選").select_option("eo")
    ok("單詞本照語言篩選", js("document.querySelectorAll('.w-row').length") == 1)
    pg.goto(c.base + "/review")
    c.until("/還有 2 個/.test(document.body.innerText)")
    pg.get_by_label("依語言篩選").select_option("eo")
    ok("複習照語言篩選", c.until("/還有 1 個/.test(document.body.innerText)", 3))
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-ready').length === 2")
    put(["en"])
    ok("取消勾選：開著的書架馬上少一項", c.until("![...document.querySelector('.s-lang').options].some((o) => o.value === 'eo')", 5), filters())
    put(["en", "eo"])
    c.until("[...document.querySelector('.s-lang').options].some((o) => o.value === 'eo')", 5)
    pg.locator(".s-lang").select_option("eo")
    c.rest(200)
    ok("篩選也管我的書架", js("document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-book').length") == 1)
    ok("沒有分級的語言不留那一列", js("!document.querySelector('.s-part .s-grade')"))


def shelf(c, en, eo):
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    app.settings.update({"prep": True})
    app.prep.changed()
    pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-ready').length === 2")
    rows = lambda b: [x[1] for x in js(fx.CARD, b)["rows"] if x[1] != "原文"]
    ok("書架上各列各的級數", rows(en) == ["A2", "B1", "B2", "C1", "中文"] and rows(eo) == ["L1", "L2", "L3", "中文"], (rows(en), rows(eo)))
    everywhere(c, eo)
    pg.get_by_role("button", name="通用設定", exact=True).click()
    pg.locator(".s-usual").first.wait_for()
    ok("通用設定：每種語言一列，級數用自己的", set(js("[...document.querySelectorAll('.s-usual')].map((r) => [...r.querySelector('select[id$=-level]').options].map((o) => o.text).join(''))")) == {"原文A2B1B2C1", "原文L1L2L3"}, js("document.querySelector('dialog').innerText"))
    pg.locator("#s-usual-eo-0-level").select_option("L1")
    pg.keyboard.press("Escape")
    ok("改了只動那一種", until(lambda: app.settings.get("levels").get("eo") == "L1" and app.settings.get("levels").get("en", "B1") == "B1"), app.settings.get("levels"))
    c.shot("2_shelf")
    ok("背景處理照那本書的級數做", until(lambda: app.prep.status()["detail"].get(eo, {}).get("level") == "L3" and app.prep.status()["detail"][eo]["share"]["L3"][0] > 0, 10), app.prep.status()["detail"].get(eo))
    pg.locator(".s-lang").select_option("")
    # 改語言：做好的都留著，改回來就在
    pg.locator(f'[data-book="{eo}"] .gr-trio-set').click()
    pg.locator("#r-lang").select_option("en")
    ok("把一本改成英文", until(lambda: app.books.public(eo)["pack"]["code"] == "en") and until(lambda: rows(eo) == ["A2", "B1", "B2", "C1", "中文"]), rows(eo))
    ok("以前選的級數不在裡面：照英文的通用設定", app.books.state(eo)["level"] == "B1" and app.books.state(eo)["kept"] == "en" and js(fx.CARD, eo)["on"] == "B1", app.books.state(eo))
    js(f"fetch('/api/books/{eo}/state', {{ method: 'PUT', body: JSON.stringify({{ lang: null }}) }})")
    ok("改回來：以前做好的又在了", until(lambda: app.prep.status()["detail"].get(eo, {}).get("share", {}).get("L3", [0])[0] > 0), app.prep.status()["detail"].get(eo))
    # 在別的地方改了語言、這一頁還不知道：打開對話框不能出錯
    ok("改回來：原本那一級也接上", app.books.state(eo)["level"] == "L3", app.books.state(eo))
    js("document.querySelector('.s-lang').value = ''; document.querySelector('.s-lang').dispatchEvent(new Event('change'))")
    c.rest(300)
    pg.reload()
    c.until("document.querySelectorAll('.gr-ready').length === 2")
    app.books.set_state(eo, {"lang": "en", "level": "L3"})
    ok("記著的級數新的語言沒有：換成那種語言的通用設定", [b["level"] for b in app.books.shelf() if b["id"] == eo] == ["B1"], [b["level"] for b in app.books.shelf()])
    app.prep.changed()
    pg.locator(f'[data-book="{eo}"] .gr-trio-set').click()
    c.rest(600)
    ok("這一頁還不知道換了語言：對話框照樣打得開", not [e for e in c.errs if "calibre/books" not in e] and pg.locator("#r-lang").is_visible(), c.errs[-2:])
    app.books.set_state(eo, {"lang": None})
    app.prep.changed()
    # 提示詞的對話框可以換語言
    s, d = (lambda r: (r.status, r.json()))(pg.request.get(f"{c.base}/api/prompts?lang=eo"))
    ok("提示詞：那種語言有自己的幾種", s == 200 and list(d["prompts"]) == ["L1", "L2", "L3", "ZH", "T-en", "SENSE", "SENTENCE", "STORY", "WHY"] and "Testish" in d["prompts"]["SENSE"]["text"], list(d["prompts"]))
    bad = pg.request.put(f"{c.base}/api/settings", data=json.dumps({"levels": {"eo": "B1"}}), headers={"Origin": c.base, "Content-Type": "application/json"})
    ok("那種語言沒有的級數不收", bad.status == 400)


def english(c, en, eo):
    """母語換成英文：英文書沒有翻譯，別種語言的書照樣翻。"""
    app, js, ok = c.app, c.js, c.ok
    app.books.set_state(eo, {"view": None})
    app.settings.update({"native": "en", "mode": "zh", "single": "zh", "compare_left": "simple", "compare_right": "zh"})
    c.open(en)
    c.until("window.__gr.flow.ch?.paras")
    got = js("(() => { const f = window.__gr.flow; return [f.want, f.settings.compare_right, f.pack.same, [...document.querySelectorAll('#read-pick-0-lang option')].filter((b) => b.textContent === 'English').length]; })()")
    ok("書就是母語寫的：不看翻譯，換成改寫，選單裡英文只有一列", got == ["rewrite", "original", True, 1], got)
    ok("原本的設定不動", app.settings.get("mode") == "zh" and app.settings.get("compare_right") == "zh", app.settings.get("mode"))
    ok("畫面上沒有中文", not js("[...document.querySelectorAll('.gr *,.cwfm-toolbar-top *')].filter((e) => !e.children.length && !e.closest('[data-user]') && !e.textContent.includes('霞鶩文楷')).some((e) => /[\u4e00-\u9fff]/.test(e.textContent.replaceAll('繁體中文', '').replaceAll('日本語', '')))"))  # 語言的名稱一律用自己的寫法
    c.open(eo)
    c.until("window.__gr.flow.zh && document.querySelector('.read-center')")
    got = js("(() => { const f = window.__gr.flow; return [f.want, f.pack.tag, f.pack.same]; })()")
    ok("別種語言的書照樣翻成母語", got[1:] == ["T-en", False] and "natural, fluent English" in app.prompts.text("T-en", app.books.pair(eo)), got)
    ok("母語寫的書不做翻譯", app.books.pair(en).work == app.books.pair(en).levels)
    app.settings.update({"native": "zh-Hant", "mode": "rewrite", "single": "rewrite", "compare_right": "original"})


# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("graded_reader/segment.py", "import hashlib\n", "import hashlib  # 對照\n", None),
    ("graded_reader/segment.py", 'return "" if book.code == "en" else f"{book.code}\\n"', 'return ""', "身分不同"),
    ("graded_reader/words.py", 'key = name.lower() if book.code == "en" else f"{book.code}:{name.lower()}"', "key = name.lower()", "單詞本分開記"),
    ("graded_reader/packs.py", '            return f"{self.book.code}/{kind}"\n', "            return kind\n", "法文的 B1 不動"),
    ("graded_reader/books.py", "return level if code and level in self.packs.books[code].levels else None", "return level", "當成沒單獨改過"),
    ("graded_reader/settings.py", "            if r:\n", "            if False:\n", "以前的難度"),
    ("graded_reader/prompts.py", 'if any("/" not in k for k in old):', "if False:", "以前改過的提示詞"),
    ("graded_reader/packs.py", "                    wrong[f.parent.name] = str(e)", "                    raise", "中斷"),
    ("graded_reader/words.py", 'if not self.dict or pair.book.dictionary != "en":', "if not self.dict:", "不拿英文詞典"),
    ("web/two.js", "if (!two[1]) { const old", "if (false) { const old", "不看翻譯"),
    ("web/reader/chapters.js", "{ keys: rest, level, book_id: this.bookId }", "{ keys: rest, level }", "測試中斷"),
]


def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|")) or m[3] is None]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, old
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(HERE / "test_langs.py"), "chromium"], env={**os.environ, "GR_ROOT": str(home), "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True, encoding="utf-8", timeout=200)
            text = r.stdout + r.stderr
            good = r.returncode == 0 if label is None else any(label in x for x in text.splitlines() if "FAIL" in x) or label == "中斷" and r.returncode
            caught.mark((file, old, new, label), good)
            missed += not good
            print(("抓到 " if label and good else "ok " if good else "沒抓到 ") + old.strip()[:60], flush=True)
            if not good:
                print(text[-900:])
            if label is None and not good:
                return 1
    return missed


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(bool(mutate()))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        old_data(pathlib.Path(t))
        wrong_pack(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    fake(pathlib.Path(t) / "data")
                    c = Case(pw, name, pathlib.Path(t))
                    try:
                        books = two(c)
                        shelf(c, *books)
                        english(c, *books)
                    except Exception as e:  # noqa: BLE001 — 前面找到的問題要印得出來
                        c.ok("測試中斷", False, f"{type(e).__name__}: {str(e)[:500]}")
                    c.ok("沒有錯誤", not [e for e in c.errs if "calibre/books" not in e], c.errs[:3])
                    c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
