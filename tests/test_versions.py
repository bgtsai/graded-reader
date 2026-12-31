"""每一份＝語言＋難度：代碼、提示詞、人名表、排程、背景處理、設定。假的模型，不連外面。
python3 tests/test_versions.py；--mutants 逐條改壞（約 1 分鐘）。"""
import http.client
import io
import json
import os
import pathlib
import sys
import tempfile

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import fixtures as fx  # noqa: E402
import test_doubt  # noqa: E402
from graded_reader import doubt, packs, prompts, segment  # noqa: E402
from test_doubt import BAD, check, until  # noqa: E402

PACKS = packs.Packs({"native": "zh-Hant", "languages": ["en"]}, pathlib.Path("/nonexistent"))

ver = lambda kind, pair: prompts.version_of(prompts.default(kind, pair) + prompts.locked(kind, pair))


def units():
    en, zh = PACKS.pair("en"), PACKS.pair("zh-Hant")
    check("原本的幾份不變", en.work == ["A2", "B1", "B2", "C1", "ZH"] and ver("ZH", en) == ver("ZH", prompts.PAIR) and en.slot("ZH") == "en/zh-Hant/ZH" and en.slot("B1") == "en/B1")
    yes, no = ["B1", "ZH", "ZH@B1", "T-ja", "T-ja@N3", "T-fr@A2"], ["N3", "T-en", "T-en@B1", "T-ja@B1", "T-xx", "ZH@N3", "ZH@", "", None, "SENSE"]
    check("做得到哪幾份", all(map(en.can, yes)) and not any(map(en.can, no)), [x for x in yes if not en.can(x)] + [x for x in no if en.can(x)])
    check("中文書可以翻成英文、不能翻成中文", zh.same and zh.can("T-en@A2") and not zh.can("ZH") and not zh.can("ZH@B1"))
    ja = prompts.default("T-ja@N3", en)
    check("指定難度：那種語言的提示詞接上那一級的規則", ja.startswith(prompts.default("T-ja", en)) and "learner of Japanese at level N3" in ja and PACKS.books["ja"].rules["N3"] in ja and "{" not in ja and "English" in ja, ja[-200:])
    check("各級的版本不同", len({ver(k, en) for k in ("T-ja", "T-ja@N3", "T-ja@N4", "ZH", "ZH@B1")}) == 5)
    check("使用者訊息寫翻譯，不是改寫", prompts.messages("T-ja@N3", ["Hi."], en)[1]["content"].startswith("Translate"))
    check("旁邊的難度是同一種語言的", en.near("T-ja@N3") == ["T-ja@N4", "T-ja@N3", "T-ja@N2", "T-ja@N1"] and en.near("ZH") == ["ZH"] and en.near("B1") == en.levels)
    look = doubt.Doubt(None)
    check("漏詞檢查照翻成的那種語言看", fx.LOOK(look, "T-ja@N3", "He left.", "彼は去った。", en.to("T-ja@N3")) == [] and fx.LOOK(look, "T-ja@N3", "He left.", "그는 갔다.", en.to("T-ja@N3")) != [])


def run(tmp):
    from graded_reader import server as srv
    ctl = tmp / "ctl.json"
    os.environ["FAKE_CTL"] = str(ctl)
    ctl.write_text(json.dumps({"load_s": 0.1}))
    app = srv.App(tmp / "data")
    server = srv.make_server(app)
    srv.serve_in_background(server)
    model = tmp / "fake.gguf"
    model.write_bytes(b"GGUF")
    app.settings.update({"prep": False, "model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(ROOT / "tests/fake_llama.py"), "dwell_ms": 0, "near_levels": 0, "pages_stock": 1})
    book = tmp / "b.epub"
    fx.rich_epub(book)

    def call(method, path, body=None, code=200):
        con = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=15)
        con.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        r = con.getresponse()
        got = json.loads(r.read() or b"null")
        return got if r.status == code else {"status": r.status, **(got or {})}
    try:
        call("POST", "/api/engine/start")
        until(lambda: app.engine.ready)
        number = app.books.add_file(io.BytesIO(book.read_bytes()), book.stat().st_size, "b.epub")
        number = number["id"] if isinstance(number, dict) else number
        pair, text = app.books.pair(number), "Elizabeth walked to the village with Jane. They talked for a long time."
        key = segment.key_of(text, pair.book)
        app.hub.join("p1")
        do = lambda **more: call("PUT", "/api/rewrite/plan", {"level": "B1", "paras": [{"text": text}], "pages": [[0]], "client": "p1", "title": "T", "book_id": number, "show": ["simple", "zh"], **more})
        saved = lambda level: (r := app.db.one("SELECT out FROM rewrite WHERE key=? AND level=?", (key, level))) and json.loads(r["out"])
        got = do(level="T-ja@N3", other="ZH@B1")
        check("左右放日文 N3 與中文 B1：兩份都做、分開存", until(lambda: saved("T-ja@N3") and saved("ZH@B1")) and not saved("B1") and not saved("ZH"), got)
        done = lambda: {r["level"]: r["prompt"] for r in app.db.all("SELECT level, prompt FROM batch WHERE status='ok'")}
        until(lambda: len(done()) == 2)  # 紀錄比句子晚一點點寫
        rows = done()
        check("用的是那一份的提示詞", rows == {k: ver(k, pair) for k in ("T-ja@N3", "ZH@B1")}, rows)
        got = do()
        check("沒有寫 other 就照舊", got["progress"]["show"] == ["B1", "ZH"] and until(lambda: saved("B1") and saved("ZH")), (got, saved("B1"), saved("ZH")))
        check("做不到的擋掉", do(level="T-en").get("status") == 400 and do(other="N3").get("status") == 400)
        # 人名表：照語言分，改一次每一級都換
        app.names._add(number, "Elizabeth", 1)
        for level in ("ZH", "ZH@B1"):
            app.db.run("UPDATE rewrite SET out=? WHERE key=? AND level=?", (json.dumps(["伊莉莎跟珍走到村子。", "她們聊了很久。"], ensure_ascii=False), key, level))
        app.db.run("INSERT OR REPLACE INTO name_said VALUES(?,?,?,?,0,0)", (number, "Elizabeth", "ZH", "伊莉莎"))
        app.names._tables.clear()
        app.prep.texts = lambda n: [(key, text)]
        app.names.set(number, "Elizabeth", "伊麗莎白")
        check("改譯名：指定難度的也一起換", all(saved(k)[0].startswith("伊麗莎白") for k in ("ZH", "ZH@B1")), [saved("ZH"), saved("ZH@B1")])
        # 平常看哪兩份：設定、這本單獨選的、做不到的當成沒選
        look = lambda own=None: app.books.versions(pair, "B1", own)
        check("沒選過：平常的難度與母語翻譯", look() == ("B1", "ZH"))
        check("設定存得進去", call("PUT", "/api/settings", {"versions": {"en": ["", "T-ja@N3"]}}).get("status") is None and look() == ("B1", "T-ja@N3"), look())
        check("這本單獨選的優先、語言包沒有的當成沒選", look(["T-fr@A2", "T-xx@A1"]) == ("T-fr@A2", "T-ja@N3"), look(["T-fr@A2", "T-xx@A1"]))
        check("設定寫錯的擋掉", call("PUT", "/api/settings", {"versions": {"en": ["", "T-ja@B1"]}}).get("status") == 400 and call("PUT", "/api/settings", {"versions": {"en": ["B1"]}}).get("status") == 400)
        app.books.set_state(number, {"versions": ["T-fr@A2", ""], "sides": ["simple", "zh"], "kept": "en"})
        app.settings.update({"mode": "compare"})
        b = next(b for b in app.prep._books() if b["id"] == number)
        check("背景處理照這本的兩份做", app.prep.kinds(b) == ["T-fr@A2", "T-ja@N3"], app.prep.kinds(b))
        check("書架數得到同一種語言的每一級", {"ZH", "T-fr", "T-fr@B1", "T-ja@N1", "B1"} <= set(app.prep.every(b)), app.prep.every(b))
        app.prep.choose(number, "pick", ["ZH@A2", "C1", "A2"])
        check("自己選：由簡到難，別種語言接在後面", app.db.one("SELECT value FROM person_state WHERE book_id=? AND key='prep'", (number,)) and json.loads(app.db.one("SELECT value FROM person_state WHERE book_id=? AND key='prep'", (number,))["value"])["kinds"] == ["A2", "C1", "ZH@A2"])
    finally:
        server.shutdown()
        app.close()


def pages(c):
    """左頁、右頁各直接選語言＋難度；書卡每種語言一條、用那種語言自己的級數。"""
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    app.settings.update({"languages": ["en", "ja", "fr"], "mode": "compare", "sides": {"en": ["simple", "zh"]}, "versions": {}, "levels": {"en": "B1"}, "prep": False})
    a, b = (c.add(fx.epub(c.tmp / f"v{i}.epub", title=t, chapters=[f"The {t} book has its own words in part {n}. The old man walked home and did not stop. " * 8 for n in range(2)])) for i, t in enumerate(("One", "Two")))
    lanes = lambda i: js("""(id) => { const box = document.querySelector(`[data-book="${id}"]`); return [...box.querySelectorAll('.gr-ready .gr-lang')].filter((x) => x.offsetWidth).map((x) => [x.innerText.replace(/\\s+/g, ' ').trim(), [...x.nextElementSibling.querySelectorAll('.gr-rung')].filter((r) => r.offsetWidth).map((r) => (('on' in r.dataset) ? '*' : '') + r.children[1].textContent).join(' ')]); }""", i)  # noqa: E731
    pg.goto(c.base + "/")
    pg.locator(f'[data-book="{b}"] .gr-rung').first.wait_for()
    until(lambda: a in app.prep.status()["detail"] and b in app.prep.status()["detail"])
    ok("平常：書自己的語言一條、中文一條", until(lambda: [x[0] for x in lanes(a)] == ["English", "中文 自動"]), lanes(a))
    pg.get_by_role("button", name="通用設定", exact=True).click()
    pg.locator(".s-usual").first.wait_for()
    names = pg.locator("#s-usual-en-1-lang option").all_inner_texts()
    ok("可以選的語言：原文、改寫、勾選的語言（不含書自己的）", sorted(names) == sorted(["原文", "改寫", "中文", "日本語", "Français", "練單字 English", "練單字 日本語", "練單字 Français"]), names)
    pg.locator("#s-usual-en-2-lang").select_option("T-ja")
    pg.locator("#s-usual-en-2-level").select_option("T-ja@N3")
    ok("右頁選日文 N3", until(lambda: app.settings.get("versions") == {"en": ["", "T-ja@N3"]}), (app.settings.get("versions"), app.settings.get("sides")))
    c.shot("v1_usual")
    pg.locator("#s-usual-en-1-lang").select_option("ZH")
    ok("左頁再選中文：日文照舊", until(lambda: app.settings.get("versions")["en"] == ["ZH", "T-ja@N3"]), app.settings.get("versions"))
    ok("單頁還是改寫", pg.locator("#s-usual-en-0-lang").input_value() == "own")
    app.settings.update({})
    app.settings.update({"mode": "compare"})  # 已經在書架上的不會變，重新抄一次
    pg.keyboard.press("Escape")
    ok("書卡：英文、中文、日文各一條，日文用 N4～N1、圈著 N3", until(lambda: [x[0] for x in lanes(b)] == ["English", "中文 自動", "日本語 自動"] and lanes(b)[2][1] == "N4 *N3 N2 N1"), lanes(b))
    c.shot("v2_card")
    pg.locator(f'[data-book="{b}"] .gr-rung:visible').filter(has_text="N2").click()
    ok("書卡上按 N2：只有這本換", until(lambda: app.books.state(b).get("versions") == ["ZH", "T-ja@N2"]) and app.books.state(a)["versions"] == ["ZH", "T-ja@N3"], app.books.state(b))
    pg.locator(f'[data-book="{b}"] .gr-link:visible').last.click()
    ok("按〔自動〕：不指定難度", until(lambda: app.books.state(b).get("versions") == ["ZH", "T-ja"]), app.books.state(b))
    pg.locator(f'[data-book="{b}"] .gr-rung:visible').filter(has_text="B2").first.click()
    ok("按英文 B2：第 1 份換回改寫", until(lambda: app.books.state(b).get("versions") == ["*", "T-ja"] and app.books.state(b).get("level") == "B2") and app.books.versions(app.books.pair(b), "B2", ["*", "T-ja"]) == ("B2", "T-ja"), app.books.state(b))
    app.engine.start()
    until(lambda: app.engine.ready)

    def top(what):
        pg.mouse.move(300, 300)
        pg.mouse.move(400, 3)
        c.rest(350)
        pg.locator(what).click()
    settled = lambda: c.until("(F.press(null), F.kinds.every((k) => F.pending(k).length === 0))", 15)  # noqa: E731
    c.open(a)
    codes = lambda: js("[F.codes.join(), F.settings.compare_left, F.settings.compare_right].join('|')")  # noqa: E731
    ok("打開：左頁中文、右頁日文 N3", codes() == "ZH,T-ja@N3|simple|zh", codes())
    settled()
    ok("兩頁都排好，字型各照各的語言", js("[...new Set([...F.cmp.doc.querySelectorAll('.gr-zh')].map((x) => x.lang))].sort().join()") == "ja,zh-Hant-TW", js("[...new Set([...F.cmp.doc.querySelectorAll('.gr-zh')].map((x) => x.lang))].join()"))
    ok("〔−〕〔＋〕那一組寫 N3", js("document.querySelector('.read-center .gr-pill').innerText.trim()") == "N3")
    c.shot("v3_read")
    js("F.step(1)")
    ok("〔＋〕：日文換成 N2，只記在這本", until(lambda: app.books.state(a).get("versions") == ["ZH", "T-ja@N2"]) and app.settings.get("versions") == {"en": ["ZH", "T-ja@N3"]}, app.books.state(a))
    top(".read-pages [data-side=left]")
    menu = pg.locator(".read-menu")
    c.shot("v4_menu")
    menu.locator(".read-line").filter(has_text="改寫").get_by_role("button", name="C1", exact=True).click()
    ok("左頁一次選好改寫 C1", until(lambda: codes() == "C1,T-ja@N2|simple|zh") and until(lambda: app.books.state(a).get("versions") == ["C1", "T-ja@N2"] and app.books.state(a).get("alone") == "*"), (codes(), app.books.state(a)))
    settled()
    ok("換了語言：左頁真的換成英文", c.until("![...F.cmp.doc.querySelectorAll('gr-row>gr-cell:first-child .gr-zh')].length") is not False)
    top(".read-pages [data-side=right]")
    menu.locator(".read-line").filter(has_text="改寫").get_by_role("button", name="A2", exact=True).click()
    ok("右頁也可以放改寫：同一種語言兩種難度", until(lambda: codes() == "C1,A2|simple|zh"), codes())
    settled()
    ok("另一份改寫不算譯文", js("[F.foreign('simple'), F.foreign('zh'), F.cmp.doc.querySelectorAll('.gr-zh').length].join()") == "false,false,0")
    js("F.setPage(1, 'ZH@A2')")
    c.rest(100)
    ok("換成別種語言：舊的先拿掉，不會把英文當成中文放著", js("!F.cmp.doc.querySelectorAll('gr-row>gr-cell:last-child .gr-zh').length && F.cmp.doc.querySelectorAll('gr-cell:last-child gr-wait').length > 0"))
    top(".read-pages [data-side=right]")
    menu.get_by_role("menuitemradio", name="Français", exact=True).click()
    js("F.setMode('zh')")
    settled()
    c.until("F.ch.els.some((p) => p.dataset.grSet === 'en')")
    ok("單頁看法文：照法文自己那一組排", js("F.ch.els.filter((p) => p.dataset.grSet).every((p) => p.dataset.grSet === 'fr' && p.querySelector('gr-p').lang === 'fr')"))
    js("F.setAlone('B2')")
    settled()
    ok("單頁選改寫 B2", codes().split("|")[0] == "B2" and js("!F.ch.els.some((p) => p.dataset.grSet)"), codes())
    c.open(a)
    ok("重新打開還在", codes().split("|")[0] == "B2" and js("F.two.join()") == "B2,T-fr", js("F.two.join()"))


MUTANTS = [
    ("graded_reader/packs.py", "import json\n", "import json  # 對照\n", None),
    ("graded_reader/packs.py", " and (not level or level in self.steps(tag))", "", "做得到哪幾份"),
    ("graded_reader/packs.py", "not self.to(kind).same and ", "", "做得到哪幾份"),
    ("graded_reader/prompts.py", '.replace("{BOOK}", pair.book.name) + pair.rules(kind)', '.replace("{BOOK}", pair.book.name)', "接上那一級的規則"),
    ("graded_reader/names.py", "(level=? OR level GLOB ?)", "(level=? OR 0 AND level GLOB ?)", "指定難度的也一起換"),
    ("graded_reader/books.py", 'if x and (x == "*" or pair.can(x))', "if x", "語言包沒有的當成沒選"),
    ("graded_reader/prep.py", "pair.family(one) if mixed(one) or translated(one)", "[one] if mixed(one) or translated(one)", "數得到同一種語言的每一級"),
    ("graded_reader/prep.py", "for k in order if k in kinds", "for k in kinds if k in order", "由簡到難"),
    ("web/two.js", "x === '*' ? level : x; };", "x; };", "測試中斷"),
    ("web/two.js", "usual === SLOTS.indexOf(sides[1 - i]) ? 1 - usual : usual", "usual", "左頁再選中文"),
    ("web/reader/flow.js", "if (tongue) this.clear(kind);", "if (false) this.clear(kind);", "舊的先拿掉"),
    ("web/reader/type.js", "return lang ? baseOf(lang) : this.book;", "return lang ? this.home : this.book;", "照法文自己那一組排"),
    ("web/shelf.js", "else if (v !== 'original' && !codesOf(x)", "else if (false && !codesOf(x)", "按英文 B2"),
    ("graded_reader/rewrite.py", 'self.other = d.get("other") or self.pair.tag', "self.other = self.pair.tag", "兩份都做"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_versions.py", lambda file: ["chromium"] if file.startswith("web/") else ["--no-pages"])))
    units()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        run(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        import test_flow as tf
        import test_position as tp
        if tf.SHOTS:
            tf.SHOTS.mkdir(parents=True, exist_ok=True)
        with tf.sync_playwright() as pw:
            for name in tf.ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = tf.Case(pw, name, pathlib.Path(t))
                    try:
                        pages(c)
                        wrong = [e for e in c.errs if "/api/calibre/books" not in e]  # 沒有選書庫，本來就是 503
                        c.ok("沒有錯誤訊息", not wrong, wrong[:4])
                    except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                        check(f"{name} 測試中斷", False, str(e)[:600])
                    finally:
                        c.close()
        BAD.extend(tp.BAD if tp.BAD is not BAD else [])
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
