"""人名表：先掃大寫字、翻譯時附給模型與回報、漏了重送、改譯名把翻好的都換掉與復原；書架、閱讀設定、查字卡片三個入口。
python3 tests/test_names.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段|…" 只跑幾個）]"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import names, packs, prompts, segment  # noqa: E402
from graded_reader.llm import Numbered  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402
from test_prep import fx_until  # noqa: E402

EN = packs.Book(fx.part("en", "book"))
FR = packs.Book(fx.part("fr", "book"))


def units():
    text = ["The old man saw Harry there. He said to Harry that Mr. Weasley’s house was cold. Then Ron came.",
            "They went to New York with Ron. In New York the rose was red, and Rose was late. We like New York.",
            "“Come here,” said Ronald. He said, “Come, Harry.” On Monday the English boy saw Mr. Weasley. I think I’ll go, and I’m Rose. The rose, the rose!",
            "It was not cold. But was it? They come and go, but never stay. NASA called and NASA left."]
    got = names.scan(text, EN)
    check("先掃：名字與次數", got == {"Harry": 3, "New York": 3, "Ron": 2, "Weasley": 2}, got)
    got = names.scan(["Il parle de l’Angleterre et d’Anne. On voit qu’Anne aime l’Angleterre lundi. Avec Monsieur Dupont, chez Dupont."], FR)
    check("先掃：法文黏在前面的字", got == {"Angleterre": 2, "Anne": 2, "Dupont": 2}, got)
    for label, got, want in [
        ("換：只換完整的字", names.swap("Ronald和Ron走了，Ron's", "Ron", "榮恩"), "Ronald和榮恩走了，榮恩's"),
        ("換：中文夾著的也算完整", names.swap("看到Harry了", "Harry", "哈利"), "看到哈利了"),
        ("換：新的裡面有舊的，不會越換越長", names.swap("哈利波特說哈利", "哈利", "哈利波特"), "哈利波特說哈利波特"),
        ("換：舊的裡面有新的", names.swap("哈利波特說", "哈利波特", "哈利"), "哈利說"),
        ("換：直撇號彎撇號一樣", names.swap("O’Brien來了", "O'Brien", "歐布萊恩"), "歐布萊恩來了"),
        ("所有格去掉、姓不動", [names.bare(w, EN) for w in ("Harry’s", "I'll", "O’Brien")], ["Harry", "I", "O’Brien"]),
    ]:
        check(label, got == want, got)
    fix = names.Names.fix
    check("照表換", fix("Ron met Harry Potter.", "Ron遇到Harry Potter。", {"Harry Potter": "哈利波特", "Harry": "哈利", "Ron": "榮恩"}) == ("榮恩遇到哈利波特。", False), fix("Ron met Harry Potter.", "Ron遇到Harry Potter。", {"Harry Potter": "哈利波特", "Harry": "哈利", "Ron": "榮恩"}))
    check("少了譯名看得出來", fix("Ron came.", "他來了。", {"Ron": "榮恩"}) == ("他來了。", True) and fix("He came.", "他來了。", {"Ron": "榮恩"}) == ("他來了。", False))
    # 模型的回答：[0] 那一行，忘了寫 [0]，每次只收到幾個字
    for label, raw, sents, zero in [("回報的那一行分開收", "[1] 哈利來了。\n[2] 他走了。\n[0] Harry = 哈利; Ron = 榮恩", {1: "哈利來了。", 2: "他走了。"}, "Harry = 哈利; Ron = 榮恩"),
                                    ("忘了寫 [0]：不接在最後一句後面", "[1] 哈利來了。\n[2] 他走了。\nHarry = 哈利; Ron = 榮恩", {1: "哈利來了。", 2: "他走了。"}, "")]:
        p, got = Numbered(2, zero=True), {}
        for i in range(0, len(raw), 5):
            got.update(p.feed(raw[i:i + 5]))
        got.update(p.finish(True))
        check(label, got == sents and p.zero.strip() == zero and not p.extra, (got, p.zero, p.extra))
    # 沒有人名時，送出去的一個字都沒變；有人名也不動系統提示詞
    pair = prompts.PAIR
    plain, more = prompts.messages(pair.tag, ["Harry came."], pair, "Before."), prompts.messages(pair.tag, ["Harry came."], pair, "Before.", names=names.Names.note({"Harry": "哈利"}, pair), ask=names.Names.request(pair))
    check("沒有人名：訊息裡沒有人名的事", plain[1]["content"] == "Context (for reference only, do not translate):\nBefore.\n\nTranslate these sentences:\n[1] Harry came.\n\nIf one sentence becomes two or more, keep them all on one line after its own number.", plain)
    check("有人名：系統提示詞不變", more[0] == plain[0] and "Harry = 哈利" in more[1]["content"] and more[1]["content"].index("[1] Harry") < more[1]["content"].index("[0]"), more)
    d = fx.part("ja", "book")
    try:
        packs.Book({**d, "names": {"skip": []}})
        check("沒有大小寫的語言不能寫 names", False)
    except packs.BadPack:
        check("沒有大小寫的語言不能寫 names", True)


TEXT = ["Then Harry walked to the station with Ron and Hogwarts was far away. Harry sat down near Ron. It rained all day.",
        "After that Harry met Hermione near Hogwarts. The water was cold and Ron was tired. Nobody else saw Harry at all."]


def steps(c):
    ok, pg, app, js = c.ok, c.pg, c.app, c.js
    until = lambda f, seconds=10: fx_until(f, seconds)
    chapters = [f"{TEXT[k % 2]} This is part {k} near Gringotts, and part {k} was long. " for k in range(6)]
    book = c.add(fx.epub(c.tmp / "a.epub", title="First", chapters=chapters))
    calls = {"Harry": "哈瑞", "Ron": "Ron", "Hogwarts": "霍格", "Hermione": "妙麗"}
    c.ctl(delay=0, calls=calls, lies={"Nobody": "沒人", "Voldemort": "佛地魔", "Monday": "週一", "story": "故事"})
    app.settings.update({"batch_words": 800, "mode": "compare", "compare_left": "zh", "compare_right": "original", "levels": {"en": "B1"}})
    do = lambda **d: app.names.set(book, d["name"], d["said"])
    pair = app.books.pair(book)
    listed = lambda: {n["name"]: n for n in app.names.list(book)["names"]}
    requests = lambda: [r for r in map(json.loads, (c.tmp / "ctl.json.log").read_text(encoding="utf-8").splitlines()) if r.get("level") == "ZH"]
    chinese = lambda: [t for r in app.db.all("SELECT out FROM rewrite WHERE level='ZH'") for t in json.loads(r["out"])]
    until(lambda: app.db.one("SELECT 1 FROM name_scan WHERE book_id=?", (book,)))
    got = listed()
    ok("加入書架後先掃好，譯名空著", {k: v["seen"] for k, v in got.items()} == {"Harry": 12, "Ron": 9, "Gringotts": 6, "Hogwarts": 6, "Hermione": 3} and not any(v["said"] for v in got.values()), got)
    app.engine.start()
    app.prep.choose(book, "pick", ["ZH"])
    app.set_prep(True)
    ok("整本翻好", until(lambda: len(chinese()) >= 24, 20), len(chinese()))
    until(lambda: app.rewriter._running is None)
    got = listed()
    ok("模型用的寫法記下來了", {k: v["said"] for k, v in got.items()} == {**calls, "Gringotts": ""}, got)
    ok("亂報的不收", not {"Nobody", "Voldemort", "Monday", "story"} & got.keys(), list(got))
    asks = [r["asked"] for r in requests()]
    ok("遇到新名字才請它回報，同一個不再問", asks == [True, True, False, False, False, False], asks)
    ok("跟原文一樣的不附", all("Ron" not in r["names"] for r in requests()), [r["names"] for r in requests()])
    ok("翻的句子沒有混進回報", not any("=" in t for t in chinese()), chinese()[:4])

    # ---- 改譯名：翻好的都換掉、單詞本也換、復原 ----
    app.words.add({"word": "station", "book_id": book, "title": "First", "chapter": "", "sentence": "Then Harry walked to the station with Ron and Hogwarts was far away.", "cfi": "", "level": "B1"})
    was, n = chinese(), len(requests())
    r = do(name="Harry", said="哈利")
    now = chinese()
    ok("改譯名：翻好的全部換掉", not any("哈瑞" in t for t in now) and sum(t.count("哈利") for t in now) == sum(t.count("哈瑞") for t in was) > 6, now[:3])
    ok("只動有這個名字的句子", [a for a, b in zip(was, now) if a == b] == [a for a in was if "哈瑞" not in a], now[:3])
    ok("說換了幾處", r["n"] >= 9 and r["change"], r)
    word = app.words.all()[0]["id"]
    ok("單詞本的句子也換", "哈利" in app.words.detail(word)[0]["zh"], app.words.detail(word))
    ok("換掉不用問模型", len(requests()) == n, len(requests()) - n)
    app.names.undo(book, r["change"])
    ok("復原：一個字都不差", chinese() == was and listed()["Harry"]["said"] == "哈瑞" and not listed()["Harry"]["mine"], chinese()[:3])
    do(name="Ron", said="榮恩")
    ok("原本留原文的也換得掉", not any("Ron" in t for t in chinese()) and any("榮恩" in t for t in chinese()), chinese()[:3])
    do(name="Harry", said="哈利")

    # ---- 重翻：照表寫，不照寫的由程式換，漏掉的重送一次 ----
    def again(**ctl):
        c.ctl(delay=0, calls=calls, **ctl)
        app.set_prep(False)  # 停下來再刪，不然刪到一半就開始重做，順序每次不同
        until(lambda: app.rewriter._running is None)
        time.sleep(0.2)
        app.rewriter.drop([k for k, _ in app.prep.texts(book)], "ZH", pair)
        app.db.run("DELETE FROM rewrite_bin")
        start = len(requests())
        app.set_prep(True)
        app.prep.recount()
        until(lambda: len(chinese()) >= 24 and app.rewriter._running is None, 20)
        time.sleep(0.2)
        return requests()[start:]
    got = again()
    ok("附給模型用得到的譯名", [g["names"] for g in got[:2]] == [{"Harry": "哈利", "Ron": "榮恩", "Hogwarts": "霍格"}, {"Harry": "哈利", "Ron": "榮恩", "Hogwarts": "霍格", "Hermione": "妙麗"}], [g["names"] for g in got])
    ok("照著寫", not any("哈瑞" in t for t in chinese()) and any("哈利" in t for t in chinese()), chinese()[:3])
    base = len(got)
    got = again(deaf={"Harry": "Harry"})
    ok("留著原文的由程式換，不重送", len(got) == base and not any("Harry" in t for t in chinese()) and any("哈利" in t for t in chinese()), (len(got), base, chinese()[:3]))
    got = again(deaf={"Harry": "他"}, once=True)
    ok("漏掉的重送那幾句", [len(g["request"]) for g in got[:2]] == [4, 2] and all("Harry" in s for s in got[1]["request"]), [g["request"] for g in got[:3]])
    ok("重送之後就有了", sum("哈利" in t for t in chinese()) >= 9, chinese()[:6])
    got = again(deaf={"Harry": "他"})
    ok("還是不寫：只重送一次，用原本的、不留空", len(got) == base * 2 and None not in chinese() and any("他" in t for t in chinese()), (len(got), chinese()[:3]))
    got = again(deaf={"Harry": "它"}, once=True, mute=True)
    ok("重送時整句漏了：用第一次的，不變成空的", None not in chinese()[:4] and "它" in chinese()[0], chinese()[:4])  # 後面幾章的句子一樣，假的模型兩次都漏
    row = app.db.one("SELECT * FROM name WHERE name='Harry'")
    ok("使用者寫的，模型改不動", listed()["Harry"]["said"] == "哈利" and listed()["Harry"]["mine"] and row["seen"] == 12, listed()["Harry"])

    # ---- 不是人名、自己加 ----
    app.names.remove(book, "Hogwarts")
    ok("拿掉的不附給模型", "Hogwarts" not in app.names.of(book, [TEXT[0]], pair) and listed()["Hogwarts"]["gone"])
    app.names.learn(book, "Hogwarts = 霍格華茲", [("Hogwarts was far.", "霍格華茲很遠。")], pair)
    ok("拿掉的不會又被模型加回來", listed()["Hogwarts"]["gone"] and listed()["Hogwarts"]["said"] == "霍格", listed()["Hogwarts"])
    app.names.remove(book, "Gringotts")
    app.names.learn(book, "Gringotts = 古靈閣", [("The Gringotts bank.", "古靈閣銀行。")], pair)
    ok("拿掉的、還沒有譯名的也一樣", listed()["Gringotts"]["said"] == "", listed()["Gringotts"])
    app.names.remove(book, "Hogwarts", back=True)
    ok("放回來就照舊", app.names.of(book, [TEXT[0]], pair).get("Hogwarts") == "霍格")
    try:
        app.names.add(book, "Dumbledore")
        ok("書裡沒有的不能加", False)
    except names.BadName:
        ok("書裡沒有的不能加", True)

    # ---- 畫面 ----
    c.ctl(delay=0, calls=calls)
    again()
    pg.goto(c.base + "/")
    pg.locator(".gr-trio-set").first.click()
    c.rest(500)
    row = pg.locator(".gr-dialog .gr-row", has_text="人名").last
    ok("要處理什麼：寫幾個", "4 個" in row.inner_text(), row.inner_text())
    row.get_by_role("button", name="打開").click()
    pg.locator("[data-name=Harry]").wait_for()
    order = js("[...document.querySelectorAll('[data-name]')].map((e) => e.dataset.name)")
    ok("最常出現的在前", order == ["Harry", "Ron", "Hogwarts", "Hermione", "Gringotts"], order)
    c.shot("names")
    line = pg.locator("[data-name=Hogwarts]")
    box = line.locator("input")
    ok("沒改時是垃圾桶", line.get_by_role("button", name="Hogwarts 不是人名").is_visible() and not line.get_by_role("button", name="存 Hogwarts 的譯名").is_visible())
    box.fill("霍格華茲")
    ok("改到一半露出打勾", line.get_by_role("button", name="存 Hogwarts 的譯名").is_visible() and not line.get_by_role("button", name="Hogwarts 不是人名").is_visible())
    box.press("Escape")
    ok("Esc 放回原本的，對話框還在", box.input_value() == "霍格" and line.is_visible(), box.input_value())
    box.fill("霍格華茲")
    box.press("Enter")
    ok("Enter 存、說換了幾處", c.until("/Hogwarts：已經換掉 \\d+ 處/.test(document.querySelector('.gr-dialog:last-of-type [role=status]')?.textContent ?? [...document.querySelectorAll('[role=status]')].map((e) => e.textContent).join())"), js("[...document.querySelectorAll('[role=status]')].map((e) => e.textContent)"))
    ok("真的換了", any("霍格華茲" in t for t in chinese()) and "你寫的" in line.inner_text(), line.inner_text())
    ok("焦點留在那一格", js("document.activeElement.closest('[data-name]')?.dataset.name") == "Hogwarts")
    pg.get_by_role("button", name="復原", exact=True).last.click()
    c.rest(300)
    ok("畫面上的復原", not any("霍格華茲" in t for t in chinese()) and line.locator("input").input_value() == "霍格", line.locator("input").input_value())
    pg.locator("[data-name=Hermione]").get_by_role("button", name="Hermione 不是人名").click()
    c.rest(300)
    ok("不是人名：移到最下面，可以放回來", "不當成人名" in pg.locator("[data-name=Hermione]").inner_text() and pg.get_by_role("button", name="把 Hermione 放回來").is_visible())
    pg.get_by_label("書裡的寫法").fill("station")
    pg.get_by_label("新的人名 的譯名").fill("車站")
    pg.get_by_role("button", name="加入", exact=True).last.click()
    c.rest(400)
    ok("自己加一個", listed().get("station", {}).get("said") == "車站" and listed()["station"]["mine"], listed().get("station"))
    pg.keyboard.press("Escape")
    pg.keyboard.press("Escape")

    # ---- 翻成好幾種語言：一種語言一份，各改各的 ----
    fr = pair.to("T-fr")
    key, text = next((k, t) for k, t in app.prep.texts(book) if "Harry" in t)
    sents = segment.sentences(text, pair.book)
    n = next(i for i, s in enumerate(sents) if "Harry" in s)
    app.db.run("INSERT OR REPLACE INTO rewrite(key,level,model,prompt,out,at) VALUES(?,?,?,?,?,1.0)", (key, "T-fr", "m", "p", json.dumps(["Harry est venu." if i == n else "Oui." for i in range(len(sents))])))
    french = lambda: json.loads(app.db.one("SELECT out FROM rewrite WHERE key=? AND level='T-fr'", (key,))["out"])[n]  # noqa: E731
    was = chinese()
    app.books.set_state(book, {"versions": ["T-fr", "ZH"]})
    got = app.names.list(book, "T-fr")
    ok("看得到有哪幾種語言", [x["tag"] for x in got["langs"]] == ["ZH", "T-fr"] and got["tag"] == "T-fr", got["langs"])
    ok("法文那一份自己從頭開始，不拿中文的", all(not x["said"] for x in got["names"]), got["names"][:3])
    pg.goto(c.base + "/")
    pg.locator(f"[data-book='{book}'] .gr-trio-set").first.click()
    pg.locator(".gr-dialog .gr-row", has_text="人名").last.get_by_role("button", name="打開").click()
    lang = pg.locator("#names-lang")
    lang.wait_for()
    ok("先看母語那一份", lang.input_value() == "ZH" and pg.locator("[data-name=Harry] input").input_value() == "哈利")
    lang.select_option("T-fr")
    line = pg.locator("[data-name=Harry] input")
    ok("換成法文：格子是空的、說明寫法文", c.until("document.querySelector('[data-name=Harry] input')?.value === ''") and "Français" in pg.locator(".gr-dialog").last.inner_text(), line.input_value())
    c.shot("names_fr")
    line.fill("Henri")
    line.press("Enter")
    ok("改法文的：翻好的法文換掉，中文一個字都沒動", fx_until(lambda: french() == "Henri est venu.", 5) and chinese() == was and listed()["Harry"]["said"] == "哈利", (french(), listed()["Harry"]))
    pg.get_by_role("button", name="復原", exact=True).last.click()
    ok("復原也只動法文的", fx_until(lambda: french() == "Harry est venu.", 5) and chinese() == was, french())
    c.until("document.querySelector('[data-name=Harry] input')?.value === ''")  # 畫面重畫完才打字，不然打的會被換掉
    line.fill("Henri")
    line.press("Enter")
    fx_until(lambda: french() == "Henri est venu.", 5)
    lang.select_option("ZH")
    ok("換回中文：還是哈利", c.until("document.querySelector('[data-name=Harry] input')?.value === '哈利'"), line.input_value())
    ok("翻成法文時附的是法文的", app.names.of(book, ["Harry came."], fr) == {"Harry": "Henri"} and app.names.of(book, ["Harry came."], pair) == {"Harry": "哈利"}, app.names.of(book, ["Harry came."], fr))
    pg.keyboard.press("Escape")
    app.books.set_state(book, {"versions": ["*", "ZH"]})
    ok("沒在看法文了，記過的還是看得到", [x["tag"] for x in app.names.list(book)["langs"]] == ["ZH", "T-fr"], app.names.list(book)["langs"])

    # ---- 查字卡片改，開著的書馬上換 ----
    c.open(book)
    js("F.setLevel && 0")
    ok("書裡是中文", c.until("F.cmp.on && document.querySelector('.read-compare, iframe.read-compare') && F.cmp.find2({ i: 0, n: 0 }).some((x) => x.side === 'zh' && x.made)"), js("F.mode"))
    spot = js("""() => { const e = F.cmp.find2({ i: F.pages[0].find((i) => /Harry/.test(F.ch.texts[i])), n: 0 }).find((x) => x.side === 'original').el, d = e.ownerDocument, w = d.createTreeWalker(e, 4);
      for (let t; (t = w.nextNode());) { const at = t.data.indexOf('Harry'); if (at < 0) continue; const r = d.createRange(); r.setStart(t, at + 1); r.setEnd(t, at + 3); const q = r.getBoundingClientRect(), f = d.defaultView.frameElement.getBoundingClientRect(); return [q.left + f.left + q.width / 2, q.top + f.top + q.height / 2]; } }""")
    pg.mouse.click(*spot)
    part = pg.locator("[data-part=name]")
    part.wait_for()
    ok("卡片寫著譯名", "譯名 哈利" in part.inner_text(), part.inner_text())
    c.rest(400)
    c.shot("card")
    part.get_by_role("button", name="改譯名").click()
    part.locator("input").fill("海瑞")
    part.locator("input").press("Enter")
    c.until("/已經換掉/.test(document.querySelector('[data-part=name]')?.textContent)")
    ok("卡片上改好、說換了幾處", "已經換掉" in part.inner_text(), part.inner_text())
    ok("眼前這一頁馬上換，不用再點", c.until("F.cmp.find2({ i: F.pages[0].find((i) => /Harry/.test(F.ch.texts[i])), n: 0 }).find((x) => x.side === 'zh').el.textContent.includes('海瑞')"), js("F.cmp.find2({ i: F.pages[0].find((i) => /Harry/.test(F.ch.texts[i])), n: 0 }).map((x) => x.el.textContent)"))
    part.get_by_role("button", name="復原").click()
    ok("復原也馬上換回來", c.until("F.cmp.find2({ i: F.pages[0].find((i) => /Harry/.test(F.ch.texts[i])), n: 0 }).find((x) => x.side === 'zh').el.textContent.includes('哈利')"))
    ok("整句翻譯照表寫", app.names.fix("Harry came.", "Harry來了。", app.names.of(book, ["Harry came."], pair))[0] == "哈利來了。")
    ok("別的字沒有譯名那一列", app.names.about(book, "tired") is None and app.names.about(book, "Harry’s")["name"] == "Harry")
    ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/" not in e], c.errs[:4])


MUTANTS = [  # (檔案, 原本, 改壞, 應該抓到的那一項開頭)
    ("graded_reader/names.py", "low[w.lower()] < middle[w]", "True", "先掃：名字與次數"),
    ("graded_reader/names.py", 'left = rf"(?<!{LETTER})" if re.match(LETTER, word) else ""', 'left = ""', None),
    ("graded_reader/names.py", 'right = rf"(?!{LETTER})" if re.search(LETTER + r"\\Z", word) else ""', 'right = ""', "換：只換完整的字"),
    ("graded_reader/names.py", "return new.join(map(one, text.split(new))) if old in new else one(text)", "return one(text)", "換：新的裡面有舊的"),
    ("graded_reader/names.py", "if not any(t and found(name, s) and said in t for s, t in done):", "if False:", "亂報的不收"),
    ("graded_reader/names.py", "if t and found(name, s) and new(t) != t]]", "if t and new(t) != t][1:]]", "改譯名：翻好的全部換掉"),
    ("graded_reader/names.py", "            self._asked |= words", "            pass", "遇到新名字才請它回報"),
    ("graded_reader/names.py", "len(said) > SAID_MAX or name in gone:", "len(said) > SAID_MAX:", "拿掉的、還沒有譯名的也一樣"),
    ("graded_reader/rewrite.py", 'if miss and job["hold"] and not fresh:', "if False:", "漏掉的重送那幾句"),
    ("graded_reader/rewrite.py", 'self._partial.setdefault((key, level, own), {}).setdefault(j, text)', "pass", "重送時整句漏了"),
    ("graded_reader/rewrite.py", "or u[0] in short and u[:2] in held]", "or u[0] in short]", "漏掉的重送那幾句"),
    ("graded_reader/llm.py", "if self._ask and n == self.count:", "if False:", "忘了寫 [0]"),
    ("web/reader/flow.js", "if (this.swap()) this.refresh();\n  }\n\n  /** 該看哪一份", "}\n\n  /** 該看哪一份", "眼前這一頁馬上換"),
    ("web/names.js", "ok.hidden = !now; drop.hidden = now;", "", "沒改時是垃圾桶"),
    ("graded_reader/names.py", "        said = segment.normal(said) if isinstance(said, str) else \"\"\n", "        said, tag = segment.normal(said) if isinstance(said, str) else \"\", \"\"\n", "改法文的"),
    ("web/names.js", "namesDo(book, { ...what, tag })", "namesDo(book, what)", "改法文的"),
]


def mutants():
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    only = [x for x in os.environ.get("ONLY", "").split("|") if x]
    for file, old, new, want in caught.left(MUTANTS):
        if not want or only and not any(x in old for x in only):
            continue
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t) / "gr"
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "fonts", "__pycache__", "web-old"))
            f = root / file
            s = f.read_text(encoding="utf-8")
            assert s.count(old) == 1, old
            f.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, "tests/test_names.py", ENGINES[0]], cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
            hit = [line for line in r.stdout.splitlines() if line.startswith("FAIL") and want in line]
            caught.mark((file, old, new, want), hit)
            check(f"反證 {'抓到' if hit else '沒抓到'} {want}", bool(hit), (r.stdout + r.stderr)[-500:])


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        mutants()
    else:
        units()
        with sync_playwright() as pw:
            for name in ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = Case(pw, name, pathlib.Path(t))
                    try:
                        steps(c)
                    except Exception as e:  # noqa: BLE001
                        import traceback
                        traceback.print_exc()
                        check(f"{name} 測試中斷", False, str(e)[:300])
                    finally:
                        c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
