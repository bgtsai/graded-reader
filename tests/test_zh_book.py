"""母語寫的書（中文書）從頭到尾走一遍：分級、改寫成簡單的中文、翻成指定難度的英文、練單字、對照、查字、另存。假的模型，不連外面。
python3 tests/test_zh_book.py [瀏覽器…]；--no-pages 只測後端；--mutants 逐條改壞。"""
import json
import os
import pathlib
import sys
import tempfile
import zipfile

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import fixtures as fx  # noqa: E402
import test_doubt  # noqa: E402
import test_flow as tf  # noqa: E402
import test_position as tp  # noqa: E402
from graded_reader import doubt, packs, prompts, segment  # noqa: E402
from test_doubt import BAD, check, until  # noqa: E402

PACKS = packs.Packs({"native": "zh-Hant", "languages": ["en", "ja"]}, pathlib.Path("/nonexistent"))
# 魯迅〈故鄉〉開頭，公版；第二本是自己寫的簡單句子，第三本是同一段的簡體字
OLD = ("我冒了嚴寒，回到相隔二千餘里，別了二十餘年的故鄉去。</p><p>時候既然是深冬；漸近故鄉時，天氣又陰晦了，冷風吹進船艙中，嗚嗚的響，從篷隙向外一望，蒼黃的天底下，遠近橫著幾個蕭索的荒村，沒有一些活氣。我的心禁不住悲涼起來了。</p><p>"
       "「阿！這不是我二十年來時時記得的故鄉？」我所記得的故鄉全不如此。我的故鄉好得多了。但要我記起他的美麗，說出他的佳處來，卻又沒有影像，沒有言辭了。")
EASY = "小明今天很早就起床了。他吃了兩個包子，喝了一杯牛奶。他和媽媽一起去公園。公園裡有很多人。小明看見一隻小狗，他很高興。"
SIMPLE = "我冒了严寒，回到相隔二千余里，别了二十余年的故乡去。时候既然是深冬；渐近故乡时，天气又阴晦了，冷风吹进船舱中，呜呜的响。"


def units():
    en, zh, ja, fr = (PACKS.pair(c) for c in ("en", "zh-Hant", "ja", "fr"))
    said = lambda kind, pair: prompts.messages(kind, ["句子。"], pair.to(kind))[1]["content"]
    check("中文書翻成英文：提醒主詞、時態、成語、人名怎麼寫", all(x in said("T-en@B1", zh) for x in ("leaves out who", "one tense", "成語", "Lin Xiaoming")), said("T-en@B1", zh)[:300])
    check("日文書也提醒，不留假名", "hiragana" in said("ZH", ja) and "Natsume Soseki" in said("T-en", ja))
    check("改寫、從英文翻的不用提醒", all("leaves out" not in said(k, p) for k, p in (("B1", zh), ("ZH", en), ("ZH", fr))))
    check("提醒放在使用者訊息，提示詞的版本不變", "leaves out who does" not in prompts.default("T-en", zh) + prompts.locked("T-en", zh))
    lock = {c: prompts.locked(prompts.SENSE, PACKS.pair(c)) for c in ("zh-Hant", "en")}
    check("中文書查字：不再說「不准寫中文」", "no Traditional Chinese" not in lock["zh-Hant"] and "no pinyin" in lock["zh-Hant"] and "no English" in lock["en"], lock)
    ask = lambda same: prompts.sense("S", "嚴寒", "我冒了嚴寒。", same=same)[1]["content"]
    check("中文書查字：用別的話解釋", "never just repeat it" in ask(True) and "repeat" not in ask(False), ask(True))
    zh_en, look = zh.to("T-en"), doubt.Doubt(None)
    real = fx.LOOK if hasattr(fx, "LOOK") else doubt.Doubt.look
    why = lambda out, pair=zh_en, kind="T-en", s="我冒了嚴寒，回到相隔二千餘里，別了二十餘年的故鄉去。": [x for x, _ in real(look, kind, s, out, pair)]
    check("翻成英文還留著中文字：抓得到", why("I went back to my 故鄉, a very long way off, after more than twenty years.") == ["script"] and why("I went back to my old home, a very long way off, in the bitter cold.") == [], why("I went back to my 故鄉."))
    check("英文書裡本來就有的中文字不算", why("他看見牆上寫著「故鄉」兩個字，覺得很奇怪。", en, "ZH", "He saw the word 故鄉 on the wall and thought it was very strange indeed.") == [])
    check("日文書翻成中文：漢字可以留，假名不行", why("他去了東京，然後回到家裡。", ja, "ZH", "彼は東京へ行って、家に帰った。") == [] and why("他去了東京へ，然後回到家裡。", ja, "ZH", "彼は東京へ行って、家に帰った。") == ["script"])


def run(tmp):
    from graded_reader import newbook, server as srv
    os.environ["FAKE_CTL"] = str(tmp / "ctl.json")
    (tmp / "ctl.json").write_text(json.dumps({"load_s": 0.1}))
    app = srv.App(tmp / "data")
    try:
        ids = {}
        for name, text, lang in (("old", OLD * 12, "zh-TW"), ("easy", EASY * 60, "zh"), ("simple", SIMPLE * 40, "")):
            f = fx.epub(tmp / f"{name}.epub", title=name, lang=lang, chapters=[text])
            with open(f, "rb") as raw:
                ids[name] = app.books.add_file(raw, f.stat().st_size, f.name)["id"]
        app.grades.changed()
        code = lambda n: app.books.pair(ids[n]).book.code
        check("標了、沒標、簡體字的都認得是中文書", [code(n) for n in ids] == ["zh-Hant"] * 3, [code(n) for n in ids])
        level = lambda n: (app.grades.of(f"b{ids[n]}", "zh-Hant") or {}).get("level")
        check("算得出原文多難：簡單的是最低那一級", until(lambda: level("easy") and level("old"), 15) and level("easy") == "A2" and level("old") != "A2", [level(n) for n in ids])
        until(lambda: level("simple"), 10)
        check("簡體字的書算出來跟繁體的一樣難", level("simple") == level("old") or level("simple") in ("B2", "C1"), (level("simple"), level("old")))
        pair = app.books.pair(ids["old"])
        app.names.learn(ids["old"], "林小明 = Lin Xiaoming; 不在句子裡 = Nobody", [("林小明走進船艙。", "Lin Xiaoming walked into the cabin.")], pair.to("T-en"))
        got = app.names.of(ids["old"], ["後來林小明又來了。"], pair.to("T-en"))
        check("沒有大小寫的人名也記得住，下次照寫", got == {"林小明": "Lin Xiaoming"}, got)
        # 另存：改寫、翻成英文某一級
        texts = [t for _, t in app.prep.texts(ids["old"])]
        for kind, out, want in (("B1", "新的句子。", "新的句子。新的句子。"), ("T-en@B1", "New line.", "New line. New line.")):
            made = {segment.key_of(t, pair.book): [out] * len(segment.split(t, pair.book)) for t in texts}
            newbook.write(app.books.file(ids["old"]), tmp / "out.epub", kind, lambda keys: {k: made[k] for k in keys if k in made}, pair)
            with zipfile.ZipFile(tmp / "out.epub") as z:
                body = "".join(z.read(n).decode() for n in z.namelist() if n.endswith("xhtml"))
            check(f"另存成 EPUB：{kind}", want in body and "嚴寒" not in body and ("lang=\"en\"" in body) == (kind != "B1"), body[:300])
    finally:
        app.close()


AT = """([w, side]) => { for (const f of [side ? F.cmp?.doc : F.ch.doc]) { const t = f.createTreeWalker(f.body, 4), b = f.defaultView.frameElement.getBoundingClientRect(); let n;
  while ((n = t.nextNode())) { const k = n.data.indexOf(w); if (k < 0 || n.parentElement.closest('gr-o') || (side && n.parentElement.closest('gr-cell')?.dataset.side !== side)) continue;
    const r = f.createRange(); r.setStart(n, k); r.setEnd(n, k + 1); const c = r.getBoundingClientRect(); if (c.width) return [c.left + b.left + c.width / 2, c.top + b.top + c.height / 2]; } } }"""
MIXED = "[...T.doc().querySelectorAll('gr-mix')].map((e) => [e.textContent, e.dataset.from])"


def pages(c):
    app, pg, js, ok = c.app, c.pg, c.js, c.ok
    app.settings.update({"native": "zh-Hant", "languages": ["en", "ja"], "mode": "rewrite", "single": "rewrite", "prep": False, "mix_ratio": 20})
    c.ctl(load_s=0.1, calls={"林小明": "Lin Xiaoming"}, mix={"影像": "image", "嚴寒": "cold", "船艙": "cabin", "美麗": "beauty", "荒村": "village"})
    old = c.add(fx.epub(c.tmp / "old.epub", title="故鄉", lang="zh-TW", chapters=[OLD, OLD * 12]))
    easy = c.add(fx.epub(c.tmp / "easy.epub", title="小明", lang="zh", chapters=[EASY * 60]))
    simple = c.add(fx.epub(c.tmp / "simple.epub", title="故乡", lang="", chapters=[(SIMPLE + "</p><p>") * 12 + SIMPLE]))
    app.grades.changed()
    app.start_engine()
    until(lambda: app.engine.ready and app.grades.of(f"b{easy}", "zh-Hant"), 15)

    # 讀：改寫 → 英文 B1 → 練單字
    c.open(old)
    ok("中文書：先看改寫", c.until("S().kind === 'ok'", 15) and js("F.two") == ["B1", ""], js("[S(), F.two]"))
    pg.keyboard.press("Enter")

    def pick(row, level):
        pg.mouse.move(400, 3)
        c.rest(350)
        pg.locator(".read-pages [data-side=one]").click()
        line = pg.locator(".read-menu .read-line").filter(has=pg.get_by_role("menuitemradio", name=row, exact=True))
        line.get_by_role("button", name=level, exact=True).or_(line.get_by_role("menuitemradio", name=level, exact=True)).last.click()
        c.until("S().kind === 'ok'", 15)
        pg.keyboard.press("Escape")
        c.rest(200)
        if js("S().green"):
            pg.keyboard.press("Enter")
            c.until("!S().green", 5)

    def fits():
        """工具列的字沒有超出按鈕。"""
        return js("[...document.querySelectorAll('.read-pages .gr-btn')].filter((b) => b.checkVisibility()).map((b) => { const r = b.getBoundingClientRect(), a = b.firstElementChild.getBoundingClientRect(), z = b.lastElementChild.getBoundingClientRect(); return [b.innerText, Math.round(a.left - r.left), Math.round(r.right - z.right)]; })")
    pick("English", "B1")
    ok("翻成英文 B1：只記在這一本", js("F.codes") == ["T-en@B1"] and until(lambda: app.books.state(old).get("alone") == "T-en@B1") and app.books.state(old)["versions"] == ["*", "-"] and app.settings.get("alone") == {}, (js("F.codes"), app.books.state(old)))
    ok("狀態寫翻好了", "翻好" in js("S().text"), js("S()"))
    ok("工具列的「English B1」放得下", all(min(a, b) >= 6 for _, a, b in fits()) and "English B1" in str(fits()), fits())
    pick("English 單字練習", "B1")
    ok("練單字：直接換在中文上", c.until(f"{MIXED}.length > 0", 5) and js(MIXED)[0][1] in OLD, js(MIXED)[:3])
    ok("狀態寫換好了", "換好" in js("S().text"), js("S()"))

    # 對照：左邊英文、右邊練單字
    app.settings.update({"mode": "compare", "sides": {"zh-Hant": ["zh", "simple"]}})
    app.books.set_state(old, {"versions": ["~en@B1", "T-en@B1"], "view": None})
    c.open(old)
    c.until("F.cmp.doc?.querySelector('gr-cell p') && S().kind === 'ok'", 15)
    pg.keyboard.press("Enter")
    ok("對照：兩份都在，狀態不說改寫", c.until("F.cmp.doc.querySelectorAll('gr-cell[data-side=simple] gr-mix').length > 0", 5) and js("F.codes") == ["T-en@B1", "~en@B1"] and "翻好" in js("S().text"), js("[S(), F.codes]"))
    if tf.SHOTS:
        c.shot("zh_compare")

    # 查字、點整句
    js("F.setAlone('original')")
    c.until("!F.cmp.on", 5)
    c.rest(500)
    pg.mouse.click(*js(AT, ["蕭索", ""]))
    card = "document.querySelector('.read-card:not([hidden])')?.innerText ?? ''"
    ok("查字：整個詞，解釋是中文", c.until(f"/蕭索/.test({card}) && /意思/.test({card})", 8), js(card))
    log = [json.loads(x) for x in pathlib.Path(os.environ["FAKE_CTL"] + ".log").read_text(encoding="utf-8").splitlines()]
    ok("問的時候說明是同一種語言", any("never just repeat it" in (x.get("user") or "") for x in log), [x.get("user") for x in log if x.get("user")][-1:])
    pg.keyboard.press("Escape")
    c.rest(500)
    pg.mouse.dblclick(*js(AT, ["蕭索", ""]))
    c.rest(900)
    ok("點兩下整句：不用翻，不跳錯誤", "不用翻譯" not in js(card), js(card))

    # 簡單的書直接看原文；選了練單字就照選的打開
    app.settings.update({"mode": "rewrite"})
    c.open(easy)
    ok("原文夠簡單：直接看原文", c.until("F.mode === 'original'", 5), js("[F.mode, F.two]"))
    app.books.set_state(easy, {"alone": "~en@B1", "view": None})
    c.open(easy)
    ok("簡單的書選了練單字：打開是練單字", c.until("F.codes[0] === '~en@B1' && S().kind === 'ok'", 10), js("[F.mode, F.codes, S()]"))
    c.open(simple)
    c.until("S().kind === 'ok'", 15)
    pg.keyboard.press("Enter")
    ok("簡體字的書：改寫出來是繁體", c.until("/嚴寒/.test(F.ch.els.at(-1).querySelector('gr-p')?.textContent)", 5), js("F.ch.els.at(-1).innerText"))

    # 書架
    app.books.set_state(old, {"versions": ["~en@B1", "T-en@B1"], "sides": ["zh", "simple"], "view": None})
    pg.goto(c.base + "/")
    c.until(f"document.querySelectorAll('[data-book=\"{old}\"] .gr-rung').length > 5", 10)
    lanes = lambda b: js(f"[...document.querySelectorAll('[data-book=\"{b}\"] .gr-ready .gr-lang')].filter((e) => e.checkVisibility() && e.firstElementChild.textContent !== '原文').map((e) => e.firstElementChild.textContent)")
    ok("書架：選了的才多一條，練單字自己一條", c.until(f"[...document.querySelectorAll('[data-book=\"{old}\"] .gr-lang')].some((e) => e.checkVisibility() && /單字練習/.test(e.textContent))", 8) and lanes(old) == ["繁體中文", "English", "English 單字練習"] and lanes(simple) == ["繁體中文"], (lanes(old), lanes(simple)))
    pg.locator(f'[data-book="{old}"] .gr-rungs:visible').last.locator(".gr-rung:visible").filter(has_text="B2").first.click()
    ok("書架：練單字按得到別級", until(lambda: app.books.state(old).get("versions") == ["~en@B2", "T-en@B1"]), app.books.state(old))
    if tf.SHOTS:
        c.shot("zh_shelf")
    pg.locator(f'[data-book="{old}"]').get_by_role("button", name="要處理什麼").first.click()
    box = lambda: js("[...document.querySelectorAll('dialog')].at(-1).innerText")
    c.until("/另存成/.test([...document.querySelectorAll('dialog')].at(-1)?.innerText)", 5)
    c.rest(400)
    ok("要處理什麼：說法合這本書", "打開的會先把整本做好" in box() and "English 單字練習 B2" in box() and "~" not in box() and "中文的時候" not in box(), box()[:400])
    ok("另存的選單沒有練單字", not any("~" in x or "練單字" in x for x in js("[...document.querySelector('dialog .r-kind').options].map((o) => o.text)")), js("[...document.querySelector('dialog .r-kind').options].map((o) => o.text)"))


MUTANTS = [
    ("graded_reader/prompts.py", "import hashlib\n", "import hashlib  # 對照\n", None),
    ("graded_reader/prompts.py", "    if translated(level) and pair.book.hints:", "    if False:", "提醒主詞"),
    ("graded_reader/prompts.py", 'only = only.replace("no {BOOK}, ", "")', "pass", "不准寫中文"),
    ("graded_reader/doubt.py", "(name in own or not look.search(source))", "not look.search(source)", "還留著中文字"),
    ("graded_reader/rewrite.py", 'else pair.book.code == "zh-Hant"):', "else False):", "改寫出來是繁體"),
    ("web/read.js", "[three.alone]).some(isRewrite)", "[three.alone]).some(Boolean)", "打開是練單字"),
    ("web/reader/card.js", "if (this.flow.pack.same) return;", "", "不跳錯誤"),
    ("web/reader/bar.js", "      b.classList.add('gr-btn-fit');\n", "", "放得下"),
    ("web/ready.js", "d.line.hidden = d.node.hidden = !two.some((k) => kinOf(k) === d.kin)", "d.line.hidden = d.node.hidden = true", "練單字自己一條"),
    ("web/ready.js", "kinds[k][1] > kinds[k][0] && !mixed(k)", "kinds[k][1] > kinds[k][0]", "另存的選單"),
    ("web/reader/flow.js", "this.foreign(k) || drill(k)), done1", "this.foreign(k)), done1", "狀態不說改寫"),
    ("web/read.js", "slotOf(two, three.alone) ? 'zh'", "!isRewrite(three.alone) ? 'zh'", "測試中斷"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_zh_book.py", lambda file: ["chromium"] if file.startswith("web/") or file.endswith("rewrite.py") else ["--no-pages"])))
    units()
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
                        c.ok("測試中斷", False, (str(e)[:400], c.errs[-4:]))
                    finally:
                        c.close()
        BAD.extend(tp.BAD if tp.BAD is not BAD else [])
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
