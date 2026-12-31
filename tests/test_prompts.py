"""提示詞：改、試一段、要不要重做舊的、還原；做到一半改掉時不會記錯版本。
python3 tests/test_prompts.py [引擎…]（--no-pages 只測後端）；--mutants 逐條改壞（ONLY="名稱|名稱" 只跑幾個）。"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
from test_backend import Client  # noqa: E402
from test_sources import BAD, check, until  # noqa: E402
from graded_reader.packs import EN, PAIR  # noqa: E402

TEXTS = [f"The {w} man number {n} walked slowly along the river and looked at the grey water. He did not say much to the {w} woman." for n, w in enumerate("old young tall short poor rich".split())]
# 還沒有這個功能的版本（a95a683）算出來的，改寫法時一個字都不能差，不然使用者以前做好的全部變成「舊的提示詞」。
# A2、B1 在 2026-12-24 換過（切得太碎：B1 原句 15～25 字有八成被切開），真的要換時才改這裡
WAS = {"A2": "4baf11c340", "B1": "710fe32fb6", "B2": "a33dbdc2fb", "C1": "03ad7bdb92", "ZH": "d6b4457b73"}


def run(tmp):
    from graded_reader import segment, server as srv
    os.environ.update(FAKE_CTL=str(tmp / "ctl.json"), FAKE_LOG=str(tmp / "log.jsonl"))
    ctl = lambda **d: (tmp / "ctl.json").write_text(json.dumps(d))
    ctl()
    app = srv.App(tmp / "data")
    model = tmp / "fake.gguf"
    model.write_bytes(b"GGUF" + b"0" * 100)
    app.settings.update({"model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py"), "dwell_ms": 0, "prep": False, "near_levels": 0})
    server = srv.make_server(app, 0)
    srv.serve_in_background(server)
    c = Client(server)
    save = lambda kind, text, **more: c("POST", "/api/prompts", {"kind": kind, "text": text, **more})
    plan = {"client": "t", "book_id": 7, "title": "T", "level": "B1", "show": ["simple"], "before": "", "paras": [{"text": t, "chapter": "1"} for t in TEXTS], "pages": [[0, 1], [2, 3]], "now": True}
    go = lambda **more: c("PUT", "/api/rewrite/plan", {**plan, **more})
    rows = lambda level="B1": app.db.all("SELECT * FROM rewrite WHERE level=? ORDER BY at", (level,))
    ready = lambda: app.rewriter.progress()["done"] == app.rewriter.progress()["sentences"] and app.rewriter.progress()["ahead"] == 1
    try:
        check("原本的提示詞一個字都沒變", {k: app.prompts.version(k, PAIR) for k in WAS} == WAS, {k: app.prompts.version(k, PAIR) for k in WAS})
        app.start_engine()
        until(lambda: app.engine.ready)
        app.hub.join("t")
        s, d = c("GET", "/api/prompts")
        base = d["prompts"]["B1"]["text"]
        check("九種都看得到，鎖住的分開", s == 200 and list(d["prompts"]) == ["A2", "B1", "B2", "C1", "ZH", "SENSE", "SENTENCE", "STORY", "WHY"] and "[1], [2]" in d["prompts"]["B1"]["locked"] and "Output format" not in base, d)
        check("沒讀過書：有現成的可以試", len(d["sample"]["text"]) > 20 and d["sample"]["word"] and d["sample"]["sentence"], d["sample"])
        go()
        check("先用原本的做好", until(lambda: ready() and len(rows()) == 4), app.rewriter.progress())
        until(lambda: app.db.one("SELECT 1 FROM batch"))  # 紀錄比存檔晚一點寫
        _, d = c("GET", "/api/prompts")
        check("試的那一段先放最近讀的", d["sample"]["text"] in TEXTS, d["sample"])
        for name, bad, word in (("空的", " \n ", "空的"), ("太長", "x" * 3001, "太長"), ("不是文字", 5, "不對")):
            s, d = save("B1", bad)
            check(f"{name}：不存、說原因", s == 400 and word in d["message"] and app.prompts.text("B1", PAIR) == base, (s, d))
        check("沒有這一種", save("B9", "x")[0] == 400)

        # ---- 試一段 ----
        n = len(rows())
        s, d = c("POST", "/api/prompts/try", {"kind": "B1", "text": base + "\nMARK1", "passage": TEXTS[0]})
        check("試：用改過的做、一句一格", s == 200 and len(d["out"]) == 2 and all(t.startswith("B1MARK1~") for t in d["out"]) and d["source"][0].startswith("The old man"), (s, d))
        check("試了不會存", len(rows()) == n and app.prompts.text("B1", PAIR) == base)
        s, d = c("POST", "/api/prompts/try", {"kind": "ZH", "text": "MARK2", "passage": TEXTS[0]})
        check("試中文：簡體換成繁體", s == 200 and "MARK2這是" in d["out"][0], (s, d))
        s, d = c("POST", "/api/prompts/try", {"kind": "SENSE", "text": "MARK3 Give the meaning", "passage": TEXTS[0], "word": "river"})
        check("試查字", s == 200 and d["out"] == ["MARK3這個的意思river"], (s, d))
        s, d = c("POST", "/api/prompts/try", {"kind": "SENTENCE", "text": "MARK4 Translate the given", "passage": TEXTS[0]})
        check("試整句", s == 200 and d["out"][0].startswith("MARK4這句的中文"), (s, d))
        for name, bad in (("沒填要試的", {"passage": " "}), ("太長", {"passage": "word " * 201}), ("沒填要查的字", {"kind": "SENSE", "word": " "})):
            s, d = c("POST", "/api/prompts/try", {"kind": "B1", "text": "x", "passage": TEXTS[0], "word": "a", **bad})
            check(f"試：{name}", s == 400 and d["message"], (s, d))

        # ---- 改了，舊的留著 ----
        s, d = save("B1", base + "\nMARK5")
        check("有舊的就先問，還沒存", s == 200 and d.get("ask", {}).get("old") == 4 and app.prompts.text("B1", PAIR) == base, (s, d))
        s, d = save("B1", base + "\nMARK5", redo=False)
        check("留著：存好", s == 200 and d["prompts"]["B1"]["text"].endswith("MARK5") and app.prompts.text("A2", PAIR).count("MARK") == 0, (s, d))
        go()
        time.sleep(0.5)
        check("留著：舊的還算做好", len(rows()) == 4 and ready(), app.rewriter.progress())
        go(pages=[[4], [5]])
        check("還沒做的用新的", until(lambda: len(rows()) == 6) and all("MARK5" in r["out"] for r in rows()[4:]), [r["out"][:30] for r in rows()])
        until(lambda: "MARK5" in (app.db.one("SELECT text FROM prompt WHERE version=?", (app.prompts.version("B1", PAIR),)) or {"text": ""})["text"])
        time.sleep(0.2)
        log = app.db.one("SELECT b.prompt, p.text FROM batch b JOIN prompt p ON p.version=b.prompt ORDER BY b.id DESC")
        check("紀錄存的是那時候的全文", "MARK5" in log["text"] and log["prompt"] == app.prompts.version("B1", PAIR), log)

        # ---- 改了，要重做 ----
        go()
        s, d = save("B1", base + "\nMARK6", redo=True)
        old = c("POST", "/api/rewrite/get", {"keys": [app.rewriter.plan.paras[0]["key"]], "level": "B1"})[1]["paras"]
        check("重做好以前舊的還看得到", len(old) == 1, old)
        check("重做：讀到的這幾頁重新做", until(lambda: len([r for r in rows() if "MARK6" in r["out"]]) == 4), [r["out"][:30] for r in rows()])
        check("舊的一筆都沒刪", len(rows()) == 10, len(rows()))
        time.sleep(0.4)
        check("做完就停", len(rows()) == 10 and ready(), app.rewriter.progress())
        got = c("POST", "/api/rewrite/get", {"keys": [app.rewriter.plan.paras[0]["key"]], "level": "B1"})[1]["paras"]
        check("給頁面的是新的", all("MARK6" in "".join(p["out"]) for p in got.values()) and got, got)

        go(pages=[[4], [5]])
        check("翻到別的舊段落也重做", until(lambda: len(rows()) == 12) and all("MARK6" in r["out"] for r in rows()[10:]), len(rows()))

        # ---- 做到一半改掉 ----
        ctl(delay=0.3)
        go(level="A2", paras=[{"text": "Again " + t, "chapter": "1"} for t in TEXTS], pages=[[0, 1, 2, 3]])
        until(lambda: (app.rewriter.progress()["done"] or 0) >= 1)
        a2 = app.prompts.text("A2", PAIR)
        s, d = save("A2", a2 + "\nMARK7", redo=True)
        ctl()
        check("做到一半改掉：這一段從頭用新的", until(lambda: app.rewriter.progress()["done"] == 8) and all(json.loads(r["out"])[0].startswith("A2MARK7") and all("MARK7" in t for t in json.loads(r["out"])) for r in rows("A2") if r["prompt"] == app.prompts.version("A2", PAIR)), [r["out"] for r in rows("A2")])
        check("每一份的版本都對得上內容", rows("A2") and all(("MARK7" in r["out"]) == (r["prompt"] == app.prompts.version("A2", PAIR)) for r in rows("A2")), [(r["prompt"], r["out"][:20]) for r in rows("A2")])

        # ---- 還原 ----
        s, d = save("B1", base)
        check("還原也先問：只算原本的提示詞沒做過的", d.get("ask", {}).get("old") == 2, d)
        s, d = save("B1", base, redo=False)
        check("還原：跟沒改過一樣", "en/B1" not in app.settings.get("prompts") and app.prompts.version("B1", PAIR) == WAS["B1"], app.settings.get("prompts"))
        got = c("POST", "/api/rewrite/get", {"keys": [segment.key_of(TEXTS[0], EN)], "level": "B1"})[1]["paras"]
        check("還原之後看到的是原本的提示詞做的", got and all(p["current"] and "MARK" not in "".join(p["out"]) for p in got.values()), got)

        # ---- 查字、整句 ----
        ask = lambda: c("POST", "/api/ask/sense", {"word": "river", "sentence": TEXTS[0]})[1]["zh"]
        first = ask()
        s, d = save("SENSE", "MARK8 Give the meaning")
        check("查過的字也先問", d.get("ask") == {"old": 1}, d)
        save("SENSE", "MARK8 Give the meaning", redo=False)
        check("查字留著：不重問", ask() == first, ask())
        save("SENSE", "MARK9 Give the meaning", redo=True)
        check("查字重做：下次查到用新的", ask().startswith("MARK9"), ask())
        app.words.keep(["Kept from the compare page."], ["對照頁翻的。"], "m", app.prompts.version("ZH", PAIR), PAIR)
        c("POST", "/api/ask/sentence", {"text": TEXTS[1]})
        s, d = save("SENTENCE", "MARK1 Translate the given")
        check("整句：對照頁翻的不算舊的", d.get("ask") == {"old": 1}, d)
        save("SENTENCE", "MARK1 Translate the given", redo=True)
        zh = [c("POST", "/api/ask/sentence", {"text": t})[1]["zh"] for t in (TEXTS[1], "Kept from the compare page.")]
        check("整句重做，對照頁翻的照用", zh[0].startswith("MARK1") and zh[1] == "對照頁翻的。", zh)

        # ---- 背景處理跟著重做 ----
        import fixtures as fx
        fx.epub(tmp / "b.epub", title="Prep", chapters=["The second book has its own words, and they are not the same. " * 5 + str(k) for k in range(3)])
        with open(tmp / "b.epub", "rb") as f:
            book = app.books.add_file(f, os.path.getsize(tmp / "b.epub"), "b.epub")["id"]
        app.settings.update({"prep": True})
        app.prep.choose(book, "pick", ["B2"])
        share = lambda: app.prep.status()["detail"].get(book, {}).get("share", {}).get("B2", (0, 1))
        check("背景處理做完", until(lambda: share()[0] == share()[1] > 0, 15), app.prep.status())
        s, d = save("B2", app.prompts.text("B2", PAIR) + "\nMARK2")
        check("問的時候說得出有幾個字、要多久", d["ask"]["words"] == share()[1] and d["ask"]["seconds"] > 0, (d, share()))
        save("B2", app.prompts.text("B2", PAIR) + "\nMARK2", redo=True)
        check("背景處理也重做", until(lambda: len([r for r in rows("B2") if "MARK2" in r["out"]]) == len({r["key"] for r in rows("B2")}) and share()[0] == share()[1], 15), (share(), len(rows("B2"))))

        # ---- 程式更新、原本的提示詞換了新版 ----
        app.settings.update({"prompts": {"en/C1": {"only": "0123456789"}, "en/B1": "壞掉的", "en/zh-Hant/ZH": {"text": 5}}})
        check("以前按的重做對不上版本就不算，壞掉的當成沒改過", app.prompts.only("C1", PAIR) is None and app.prompts.version("B1", PAIR) == WAS["B1"] and app.prompts.version("ZH", PAIR) == WAS["ZH"])
    finally:
        server.shutdown()
        app.close()


def pages(pw, name, tmp):
    from test_flow import SHOTS, Case
    import fixtures as fx
    c = Case(pw, name, tmp)
    pg, js, until_, ok = c.pg, c.js, c.until, c.ok
    top = "[...document.querySelectorAll('dialog')].at(-1)"
    text = f"{top}.innerText"
    button = lambda t: pg.locator("dialog").last.get_by_role("button", name=t, exact=True)
    shot = lambda n: SHOTS and pg.screenshot(path=str(SHOTS / f"prompts_{n}_{name}.png"))
    versus = "document.querySelector('.gr-versus').innerText"
    try:
        book = c.add(fx.rich_epub(c.tmp / "a.epub", unique=True))
        c.app.start_engine()
        until(lambda: c.app.engine.ready)
        c.open(book)
        until_("S().kind === 'ok'", 15)
        js("() => { F.swap(); F.update(); }")
        ok("書先用原本的提示詞改寫好", js("S().kind === 'ok' && !S().ring"), js("S()"))
        shown = "() => JSON.stringify(F.pages[0].map((i) => F.outOf(i) ?? ''))"
        read, shelf = pg, c.ctx.new_page()
        shelf.set_default_timeout(6000)
        shelf.on("pageerror", lambda e: "ResizeObserver loop" in str(e) or c.errs.append(str(e)))
        c.pg = pg = shelf
        js, button = pg.evaluate, lambda t: pg.locator("dialog").last.get_by_role("button", name=t, exact=True)

        def until_(code, s=6):
            return until(lambda: js(code), s)
        pg.goto(c.base + "/")
        pg.get_by_role("button", name="設定", exact=True).click()
        c.tab("model")
        pg.get_by_role("button", name="編輯提示詞").click()
        until_("document.querySelector('#q-text')")
        off = lambda t: button(t).get_attribute("aria-disabled") == "true"
        ok("打開：看得到內容，沒改過不能存、不用還原", "easier English" in pg.locator("#q-text").input_value() and off("儲存") and off("還原") and "Output format" in js("document.querySelector('.gr-fixed').textContent"))
        ok("要試的先放最近讀的那一段", len(pg.locator("#q-passage").input_value()) > 40 and not pg.locator("#q-word").is_visible())
        pg.locator("#q-kind").select_option("SENSE")
        ok("查單字才有要查的字", pg.locator("#q-word").is_visible() and pg.locator("#q-word").input_value() != "")
        pg.locator("#q-kind").select_option("B1")
        old = pg.locator("#q-text").input_value()
        pg.locator("#q-text").fill(old + "\nMARK1")
        ok("改了就能存、能還原，清單上寫還沒存", not off("儲存") and not off("還原") and "B1（還沒存）" in js("document.querySelector('#q-kind').textContent"))
        button("試改").click()
        ok("新舊並排", until_(f"/B1~/.test({versus}) && /B1MARK1~/.test({versus})"), js(versus))
        shot("try")
        ok("試了還沒存", c.app.prompts.text("B1", PAIR) == old)
        pg.keyboard.press("Escape")
        until_("document.querySelectorAll('dialog').length === 1")
        pg.get_by_role("button", name="編輯提示詞").click()
        until_("document.querySelector('#q-text')")
        ok("不小心關掉，改到一半的還在", pg.locator("#q-text").input_value().endswith("MARK1") and "還在" in js(text))
        button("儲存").click()
        ok("存之前問舊的要不要重做", until_(f"/以前做好的要重做嗎/.test({text}) && /做好 [\\d,]+ 段/.test({text})"), js(text))
        shot("ask")
        button("取消").click()
        ok("取消：沒有存", c.app.prompts.text("B1", PAIR) == old and until_("document.querySelectorAll('dialog').length === 2"))
        button("儲存").click()
        until_(f"/以前做好的/.test({text})")
        button("重做").click()
        ok("存好了", until_(f"/存好了/.test({text})") and c.app.prompts.text("B1", PAIR).endswith("MARK1") and off("儲存") and "B1（改過）" in js("document.querySelector('#q-kind').textContent"), js(text))
        # 開著的書：重做好了亮綠圈，點一下才換
        ok("開著的書先不動，重做好了亮綠圈", until(lambda: read.evaluate("S().green"), 15) and "MARK1" not in read.evaluate(shown), read.evaluate("S()"))
        read.evaluate("() => { F.swap(); F.update(); }")
        ok("換上的是新的", "MARK1" in read.evaluate(shown), read.evaluate("S()"))
        button("還原").click()
        ok("還原先填回去，存了才算", pg.locator("#q-text").input_value() == old and c.app.prompts.text("B1", PAIR) != old and "按〔儲存〕才會用" in js(text))
        button("儲存").click()
        until(lambda: c.app.prompts.text("B1", PAIR) == old or "以前做好的" in js(text), 3)
        if "以前做好的" in js(text):
            button("留著").click()
        again = pg.get_by_role("button", name="重做舊的", exact=True)
        ok("沒有舊的就不出現", until(lambda: not again.is_visible(), 3))
        c.app.db.run("UPDATE rewrite SET prompt='old' || rowid WHERE level='B1'")  # 程式更新、原本的提示詞換了新版的樣子
        pg.keyboard.press("Escape")
        until_("document.querySelectorAll('dialog').length === 1")
        pg.get_by_role("button", name="編輯提示詞").click()
        until_("document.querySelector('#q-text')")
        ok("沒改內容也能重做舊的", until_(f"/有 [\\d,]+ 段是用以前的提示詞做的/.test({text})") and again.is_visible(), js(text))
        pg.locator("#q-text").fill(old + "\nMARK9")
        ok("改了內容就不出現：存的時候會問", not again.is_visible())
        pg.locator("#q-text").fill(old)
        shot("again")
        again.click()
        ok("重做舊的：照樣先問", until_(f"/以前做好的要重做嗎/.test({text})"), js(text))
        button("重做").click()
        ok("說要重做就不再出現", until_(f"/存好了/.test({text})") and not again.is_visible() and c.app.prompts.only("B1", PAIR), js(text))
        ok("還原好了", until(lambda: c.app.prompts.text("B1", PAIR) == old) and until_("!/改過|還沒存/.test(document.querySelector('#q-kind').textContent)"), js(text))
        ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    except Exception as e:  # noqa: BLE001 — 前面找到的問題要留著
        shot("stopped")
        ok("測試中斷", False, str(e)[:500])
    finally:
        c.close()


MUTANTS = [
    ("", "", "", "什麼都沒改壞"),
    ("../packs/en/pack.json", "never drop it.\\n", "never drop it. \\n", "原本的提示詞一個字都沒變"),
    ("prompts.py", "if v and v == self.version(kind, pair, whose=whose) else None", "or None", "對不上版本就不算"),
    ("prompts.py", "if len(text) > TEXT_MAX:", "if False:", "太長：不存"),
    ("rewrite.py", "        if not only:\n            return \"1\", ()", "        if True:\n            return \"1\", ()", "翻到別的舊段落也重做"),
    ("rewrite.py", "            self._have[pair.id, lv] = self.store.all(lv, pair)\n", "", "重做：讀到的這幾頁重新做"),
    ("rewrite.py", "                for k in [k for k in x if k[1] == lv]:\n                    del x[k]\n", "                pass\n", "這一段從頭用新的"),
    ("words.py", "if self._counts(kind, r[\"prompt\"], pair, r[\"kind\"] != name):", "if True:", "查字重做"),
    ("words.py", " or (kind == prompts.SENTENCE and not pair.same and version == self.prompts.version(pair.tag, pair))", "", "對照頁翻的照用"),
    ("server.py", "        if old[\"old\"]:\n            return {\"ask\": old}\n", "", "有舊的就先問"),
]


def mutants():
    import shutil
    only = [x for x in os.environ.get("ONLY", "").split("|") if x]
    for k, (file, old, new, want) in caught.left(enumerate(MUTANTS), lambda x: x[1]):
        if k and only and want not in only:
            continue
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            for d in ("graded_reader", "packs", "tests", "ui", "model-test"):
                shutil.copytree(ROOT / d, t / d)
            (t / "build").mkdir()
            os.symlink(ROOT / "build/out", t / "build/out")
            os.symlink(ROOT / "web", t / "web")
            if file:
                p = t / "graded_reader" / file
                code = p.read_text(encoding="utf-8")
                assert code.count(old) == 1, (file, old, code.count(old))
                p.write_text(code.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(t / "tests/test_prompts.py"), "--no-pages"], capture_output=True, text=True, timeout=200)
        fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
        hit = any(want in f for f in fails) if k else not fails and "全部通過" in r.stdout
        caught.mark(MUTANTS[k], hit)
        check(f"反證 {'抓到' if hit else '沒抓到'} {file} {want}", hit, (fails or [r.stdout[-300:] + r.stderr[-500:]])[:3])


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        mutants()
    else:
        if "--pages" not in sys.argv:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                run(pathlib.Path(t))
        if "--no-pages" not in sys.argv:
            from playwright.sync_api import sync_playwright
            import test_flow
            import test_position
            test_flow.check = test_position.check = check
            with sync_playwright() as pw:
                for name in test_flow.ENGINES:
                    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                        pages(pw, name, pathlib.Path(t))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.stdout.flush()
    os._exit(bool(BAD))
