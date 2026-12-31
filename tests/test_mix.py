"""練單字：看得懂的文字裡換進要學的字。代碼、哪些字是哪一級、核對、排程、頁面。假的模型，不連外面。
python3 tests/test_mix.py [瀏覽器…]；--no-pages 只測後端；--mutants 逐條改壞。"""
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
import test_flow as tf  # noqa: E402
import test_position as tp  # noqa: E402
from graded_reader import mix, packs, prompts, segment  # noqa: E402
from test_flow import SHOTS  # noqa: E402
from test_doubt import BAD, check, until  # noqa: E402

PACKS = packs.Packs({"native": "zh-Hant", "languages": ["en"]}, pathlib.Path("/nonexistent"))
CHINESE = "他們沿著河走了很久，看見一片遼闊的草原。老人小心地打開木箱，裡面只有一封舊信。村子裡的人都說，那是他父親留下來的東西，誰也不准碰。"


def units(dictionary):
    en, zh = PACKS.pair("en"), PACKS.pair("zh-Hant")
    yes, no = ["ZH~en@B2", "ZH~ja@N3", "ZH~fr@A2"], ["~en@B2", "ZH~zh-Hant@B1", "ZH~en@N3", "ZH~xx@B1", "T-ja~en@B2", "ZH~en", "ZH@B1~en@B2"]
    check("英文書：換在母語的翻譯上", all(map(en.can, yes)) and not any(map(en.can, no)), [x for x in yes if not en.can(x)] + [x for x in no if en.can(x)])
    check("母語的書：直接換在書上", zh.can("~en@B2") and zh.can("~ja@N3") and not zh.can("ZH~en@B2") and not zh.can("~zh-Hant@B1"))
    check("翻譯要先有", (en.needs("ZH~en@B2"), zh.needs("~en@B2"), en.needs("ZH")) == ("ZH", "", ""))
    check("換難度是同一種語言的每一級", en.near("ZH~ja@N3") == [f"ZH~ja@{x}" for x in ("N4", "N3", "N2", "N1")] == en.family("ZH~ja@N3"))
    check("算翻譯還是改寫看換在哪裡", packs.translated("ZH~en@B2") and not packs.translated("~en@B2") and packs.aim("ZH~en@B2") == ("ZH", ""))
    text = prompts.default("ZH~en@B2", en)
    check("提示詞填好語言與級數", "{" not in text and "reads Traditional Chinese easily and is learning English" in text and "level B2" in text, text[:200])
    m = mix.Mix(dictionary, None)
    book = PACKS.books["en"]
    check("英文照分級表", m.fits("vast", book, "B1") and not m.fits("vast", book, "B2") and not m.fits("walk", book, "B1"), [m.fits("vast", book, x) for x in book.levels])
    ja = PACKS.books["ja"]
    check("別的語言照常用排名", [m.fits("草原", ja, x) for x in ja.levels].count(True) <= 1 and m.fits("行く", ja, "N4") and not m.fits("行く", ja, "N1"), [m.fits("草原", ja, x) for x in ja.levels])
    sent = "看見一片遼闊的草原"
    look = lambda answer, kind="~en@B1", pair=zh, hints=(), said=(), used=None, s=sent: m.check(answer, s, s, kind, pair, list(hints), set(said), {} if used is None else used)
    check("收得進來", look("遼闊 = vast") == "遼闊=vast", look("遼闊 = vast"))
    check("不在句子裡、切到一半、只有一個字的不收", look("沙漠 = desert; 闊的 = vast; 片 = piece") == "", look("沙漠 = desert; 闊的 = vast; 片 = piece"))
    check("不是這一級的不收", look("遼闊 = big; 草原 = grassland") in ("", "草原=grassland") and look("遼闊 = big") == "")
    check("人名不收", look("遼闊 = vast", said=["遼闊"]) == "")
    check("同一個詞整本用同一個字", look("遼闊 = extensive", used={"遼闊": "vast"}) == "遼闊=vast")
    check("原文那一句用的字優先", look("遼闊 = extensive", used={"遼闊": "vast"}, hints=["extensive"]) == ("遼闊=extensive" if m.fits("extensive", book, "B1") else ""))
    check("一句裡同一個詞只收一次、存得回來", mix.parse(look("遼闊 = vast; 遼闊 = vast")) == [("遼闊", "vast")])
    check("寫一減號、寫了別的：當成沒有", look("-") == "" and look("這句沒有適合的詞") == "")
    got = m.hints("~en@B1", zh, [sent], [sent])
    check("母語的書：從詞典倒過來查，給模型挑", {"vast", "plain"} & set(got[0]), got)
    got = m.hints("ZH~en@B1", en, ["Harry saw a vast plain."], ["哈利看見一片遼闊的平原。"])
    check("英文書：建議原文那一句用的字，不含人名", "vast" in got[0] and "harry" not in got[0], got)


def run(tmp):
    from graded_reader import server as srv
    ctl = tmp / "ctl.json"
    os.environ["FAKE_CTL"] = str(ctl)
    ctl.write_text(json.dumps({"load_s": 0.1, "mix": {"這是第1句": "vast", "遼闊": "vast", "木箱": "chest"}}))
    app = srv.App(tmp / "data")
    server = srv.make_server(app)
    srv.serve_in_background(server)
    model = tmp / "fake.gguf"
    model.write_bytes(b"GGUF")
    app.settings.update({"prep": False, "model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(ROOT / "tests/fake_llama.py"), "dwell_ms": 0, "near_levels": 0, "pages_stock": 1})
    units(app.dict)

    def call(method, path, body=None, code=200):
        con = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=15)
        con.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        r = con.getresponse()
        got = json.loads(r.read() or b"null")
        return got if r.status == code else {"status": r.status, **(got or {})}

    def put(name, **more):
        path = fx.epub(tmp / name, **more)
        got = app.books.add_file(io.BytesIO(path.read_bytes()), path.stat().st_size, name)
        return got["id"] if isinstance(got, dict) else got
    try:
        call("POST", "/api/engine/start")
        until(lambda: app.engine.ready)
        en, zh = put("en.epub", title="E"), put("zh.epub", title="C", lang="zh-Hant", chapters=[f"<p>{CHINESE}</p>" * 3])
        text = "Elizabeth saw a vast plain near the village. They talked for a long time that day."
        app.hub.join("p1")
        do = lambda book, t, **more: call("PUT", "/api/rewrite/plan", {"paras": [{"text": t}], "pages": [[0]], "client": "p1", "title": "T", "book_id": book, "show": ["simple"], **more})
        saved = lambda t, book, level: (r := app.db.one("SELECT out FROM rewrite WHERE key=? AND level=?", (segment.key_of(t, app.books.pair(book).book), level))) and json.loads(r["out"])
        order = lambda: [r["level"] for r in app.db.all("SELECT level FROM batch WHERE status='ok' ORDER BY id")]
        got = do(en, text, level="ZH~en@B1")
        check("英文書：先翻譯，再挑字", until(lambda: saved(text, en, "ZH~en@B1") is not None) and until(lambda: len(order()) == 2) and order() == ["ZH", "ZH~en@B1"], (got, order()))
        check("沒有可以換的句子存成空的，不重送", saved(text, en, "ZH~en@B1") == ["", ""] or saved(text, en, "ZH~en@B1")[1] == "", saved(text, en, "ZH~en@B1"))
        log = [json.loads(x) for x in pathlib.Path(f"{ctl}.log").read_text(encoding="utf-8").splitlines()]
        asked = [x["picking"] for x in log if x.get("picking")]
        check("送給模型的是翻譯，附原文那一句用到的字", len(asked) == 1 and "[1] " in asked[0] and "suggestions: vast" in asked[0] and "Elizabeth saw" not in asked[0], asked)
        do(zh, CHINESE, level="~en@B1")
        check("中文書：直接換在書上", until(lambda: saved(CHINESE, zh, "~en@B1") is not None) and any("遼闊=vast" in x for x in saved(CHINESE, zh, "~en@B1")), saved(CHINESE, zh, "~en@B1"))
        check("這本用過的記著", app.rewriter.mix.used(zh, "~en@B1", list).get("遼闊") == "vast")
        app.rewriter.mix._used.clear()
        app.prep.sizes = lambda n: [(segment.key_of(CHINESE, app.books.pair(zh).book), 60)]
        check("重開之後從存檔找回來", app.rewriter.mix.used(zh, "~en@B1", lambda: [k for k, _ in app.prep.sizes(zh)]).get("遼闊") == "vast")
        app.books.set_state(en, {"versions": ["ZH~en@B1", ""], "alone": "ZH~en@B1"})
        app.settings.update({"mode": "rewrite", "sides": {"en": ["simple", "original"]}})
        b = next(b for b in app.prep._books() if b["id"] == en)
        check("背景處理：翻譯排在前面", app.prep.kinds(b) == ["ZH", "ZH~en@B1"], app.prep.kinds(b))
        check("書架數得到", "ZH~en@B1" in app.prep.every(b), app.prep.every(b))
        check("不能存成 EPUB、提示詞頁沒有它", call("GET", f"/api/books/{en}/newbook/ZH~en@B1").get("status") in (400, 404) and "ZH~en@B1" not in call("GET", "/api/prompts")["prompts"])
        call("POST", "/api/words", {"word": "vast", "book_id": en, "title": "E", "chapter": "", "cfi": "", "sentence": text, "shown": "", "level": ""})
        words = call("GET", "/api/mix/words?lang=en")
        check("剛收進單詞本的先換", words["first"] == ["vast"] and words["known"] == [], words)
        call("POST", "/api/words", {"word": "chest", "tongue": "en", "book_id": zh, "title": "C", "chapter": "", "cfi": "", "sentence": "打開 chest ，", "shown": "", "level": ""})
        got = app.db.one("SELECT lang, zh FROM word WHERE key='chest'")
        check("中文書裡換進去的英文字：收進單詞本算英文", got and got["lang"] == "en" and got["zh"], got and dict(got))
        check("比例有範圍", call("PUT", "/api/settings", {"mix_ratio": 21}).get("status") == 400 and call("PUT", "/api/settings", {"mix_ratio": 20}).get("status") is None)
    finally:
        server.shutdown()
        app.close()


def pages(c):
    """閱讀頁：從選單選練單字，換進去的字、比例、底線、卡片。"""
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    app.settings.update({"languages": ["en"], "mode": "zh", "single": "zh", "versions": {}, "prep": False, "mix_ratio": 20})
    c.ctl(load_s=0.1, mix={"遼闊": "vast", "木箱": "chest", "草原": "plain", "中文字": "vast"})
    app.start_engine()
    en = c.add(fx.epub(c.tmp / "en.epub", title="E", chapters=["The old man saw a vast plain. He walked home slowly and did not stop. " * 6] * 2))
    zh = c.add(fx.epub(c.tmp / "zh.epub", title="C", lang="zh-Hant", chapters=[CHINESE * 3] * 2))
    mixes = "[...T.doc().querySelectorAll('gr-mix')].map((e) => [e.textContent, e.dataset.from])"
    c.open(en)

    def settle(want):
        """亮綠圈就按，直到整頁換上。剛選了別種的那一下，狀態還是上一種的「已經換好」，不能只看它。"""
        until(lambda: js("S().green") and pg.keyboard.press("Enter") or js(f"S().kind === 'ok' && !S().green && ({want})"), 20)
    c.until("T.doc().querySelector('.gr-zh') || S().green", 20)
    settle("T.doc().querySelector('.gr-zh')")
    ok("還沒選：沒有換字", js(mixes) == [], js(mixes))
    before = js("[...T.doc().querySelectorAll('.gr-zh gr-s')].map((e) => e.textContent)")
    pg.mouse.move(400, 3)
    c.rest(350)
    pg.locator(".read-pages [data-side=one]").click()
    pg.get_by_role("menuitemradio", name="English 單字練習").click()
    ok("選了練單字：翻譯裡換進英文字", c.until(f"F.codes[0] === 'ZH~en@B1' && ({mixes}.length > 0 || S().green)", 20), js("S()"))
    settle(f"{mixes}.length > 0")
    ok("換進去的字標得出原本的詞", c.until(f"{mixes}.length > 0", 5) and js(mixes)[0] == ["vast", "中文字"], js(mixes)[:3])
    ok("只記在這一本", until(lambda: app.books.state(en).get("alone") == "ZH~en@B1") and app.settings.get("versions") == {}, app.books.state(en))
    after = js("[...T.doc().querySelectorAll('.gr-zh gr-s')].map((e) => [...e.childNodes].map((n) => n.dataset?.from ?? n.textContent).join(''))")
    ok("其他的字一個都沒動", after[:len(before)] == before, [x for x in zip(before, after) if x[0] != x[1]][:2])
    many = js(mixes + ".length")
    js("F.tune({ mix_ratio: 1 })")
    few = js(mixes + ".length")
    ok("比例調低：馬上變少，不用問模型", few < many, (few, many))
    js("F.tune({ mix_ratio: 20 })")
    ok("調回去：跟剛才一模一樣", js(mixes + ".length") == many, js(mixes + ".length"))
    line = "getComputedStyle(T.doc().querySelector('gr-mix')).boxShadow"
    ok("預設有底線", js(line) != "none", (js(line), js("getComputedStyle(T.doc().documentElement).getPropertyValue('--gr-accent') + T.doc().documentElement.outerHTML.slice(0, 200)")))
    pg.mouse.move(400, 3)
    c.rest(350)
    pg.locator(".read-center .gr-pill").click()
    box = pg.locator(".read-pop:visible")
    ok("點級數那顆：有比例與底線", box.get_by_label("練單字換多少（%）").first.is_visible() and box.get_by_role("switch", name="換進去的字加底線").is_visible())
    box.get_by_role("switch", name="換進去的字加底線").click()
    ok("底線可以關、記得住", js(line) == "none" and until(lambda: app.settings.get("mix_line") is False), js(line))
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"mix_{c.name}.png"))
    pg.keyboard.press("Escape")
    xy = js("(() => { const r = [...T.doc().querySelectorAll('gr-mix')].map((e) => e.getBoundingClientRect()).find((r) => r.left >= 0 && r.top > 80 && r.left < innerWidth), f = T.doc().defaultView.frameElement.getBoundingClientRect(); return [r.left + f.left + r.width / 2, r.top + f.top + r.height / 2]; })()")
    pg.mouse.click(*xy)
    card = "document.querySelector('.read-card')?.innerText ?? ''"
    ok("點換進去的字：卡片寫原本的詞與詞典", c.until(f"/vast/.test({card}) && /中文字/.test({card})", 6), js(card))
    ok("收進單詞本，算英文", until(lambda: [r["key"] for r in app.db.all("SELECT key FROM word")] == ["vast"]), [r["key"] for r in app.db.all("SELECT key FROM word")])
    c.open(en)
    ok("重新打開還是練單字", c.until(f"{mixes}.length > 0", 15), js("F.two"))
    app.settings.update({"mode": "rewrite", "single": "rewrite"})
    c.open(zh)
    c.until("window.__gr.flow.ch?.paras")
    js("F.setAlone('~en@B1')")
    ok("中文書：直接換在書上", c.until("S().green", 20) or js(mixes))
    pg.keyboard.press("Enter")
    ok("中文書：遼闊換成 vast", c.until(f"{mixes}.some(([a, b]) => a === 'vast' && b === '遼闊')", 5), js(mixes))
    ok("狀態寫已經換好", "換好" in js("S().text"), js("S()"))


MUTANTS = [
    ("graded_reader/mix.py", "import threading\n", "import threading  # 對照\n", None),
    ("graded_reader/mix.py", "if x.start() in begins and x.end() in ends", "if True", "切到一半"),
    ("graded_reader/mix.py", "if same and word not in hints:", "if False:", "整本用同一個字"),
    ("graded_reader/mix.py", " or not self.fits(word, book, level)", "", "不是這一級的不收"),
    ("graded_reader/mix.py", "if at < 0 or any(base in n or n in base for n in said):", "if at < 0:", "人名不收"),
    ("graded_reader/rewrite.py", "if need := self.pair.needs(lv):", "if need := '':", "先翻譯，再挑字"),
    ("web/reader/chapters.js", "if (!base || !picks) return base;", "return base;", "標得出原本的詞"),
    ("web/reader/flow.js", "if (is('mix_ratio')) this.remix();", "", "馬上變少"),
    ("graded_reader/words.py", "if tongue or book is None and lang else", "if book is None and lang else", "收進單詞本算英文"),
    ("graded_reader/prep.py", 'for x in (book["pair"].needs(k), k) if x', "for x in (k,)", "翻譯排在前面"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_mix.py", lambda file: ["chromium"] if file.startswith("web/") else ["--no-pages"])))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        run(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        with tf.sync_playwright() as pw:
            for name in tf.ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = tf.Case(pw, name, pathlib.Path(t))
                    try:
                        pages(c)
                        wrong = [e for e in c.errs if "/api/calibre/books" not in e]
                        c.ok("沒有錯誤訊息", not wrong, wrong[:5])
                    except Exception as e:  # noqa: BLE001
                        c.ok("測試中斷", False, (str(e)[:300], c.errs[-4:]))
                    finally:
                        c.close()
        BAD.extend(tp.BAD if tp.BAD is not BAD else [])
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
