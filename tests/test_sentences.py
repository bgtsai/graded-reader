"""收藏的句子：卡片上收藏、單詞本的〔句子〕、反覆讀、難在哪裡。python3 tests/test_sentences.py [引擎…] [--no-pages] [--shots 資料夾]
--mutants：逐條改壞，確認檢查抓得到。ONLY="程式片段" 只跑幾條。"""
import json
import pathlib
import sys
import tempfile
import time

import test_doubt
import test_flow as tf
import test_position as tp
import test_words as tw
from test_flow import BAD, check, fx
from graded_reader import review, server as srv, who
from graded_reader.words import KEEP_S, BadWord

ONE = "It is a truth universally acknowledged, that a single man must be in want of a wife."
TWO = "She was not in a mood to be reasoned with."
DAY = 86400


def back(tmp):
    app = srv.App(tmp / "data")
    s = app.saved
    pair = app.books.pair(None)
    try:
        body = {"text": ONE, "title": "P", "chapter": "1", "cfi": "/6/2", "level": "B1", "shown": "A rich man wants a wife.", "zh": "", "lang": "en"}
        i = s.add(body)["id"]
        check("收藏一句，內容照當時的", (got := s.one(i)) and [got[k] for k in ("text", "level", "shown", "title", "zh", "state", "left")] == [ONE, "B1", "A rich man wants a wife.", "P", "", "new", review.STEPS], got)
        check("空白不同也是同一句", s.find("  " + ONE.replace(" ", "  "), pair) == i and s.find(TWO, pair) is None)
        app.words._save("zh", tw_key(app, ONE), {"zh": "大家都公認的道理。"}, "m", "v", pair)
        check("別的地方翻好了就抄進來", s.one(i)["zh"] == "大家都公認的道理。")
        app.words._save("zh", tw_key(app, ONE), {"zh": "重翻的。"}, "m", "v", pair)
        check("之後重翻不會跟著變", s.all()[0]["zh"] == "大家都公認的道理。")
        check("再收藏一次還是同一句，空的不會蓋掉", s.add({**body, "level": "", "shown": "", "zh": ""})["id"] == i and s.one(i)["shown"] == "A rich man wants a wife." and s.one(i)["level"] == "B1")
        # 點的是原文：拿存著的改寫
        app.db.run("INSERT INTO rewrite(key,level,out,model,prompt,at) VALUES('k1','A2',?,'m','p',1)", (json.dumps(["No.", "She would not listen."]),))
        j = s.add({"text": TWO, "title": "N", "lang": "en", "level": "A2", "key": "k1", "n": 1})["id"]
        check("點原文收藏的，補上存著的改寫", s.one(j)["shown"] == "She would not listen." and s.one(j)["level"] == "A2", s.one(j))
        check("對不到第幾句就不寫難度", s.one(s.add({"text": "Third one here.", "lang": "en", "level": "A2", "key": "k1", "n": 9})["id"])["level"] == "")
        for bad in ({"text": " "}, {"text": 3}, {"text": "a", "book_id": True}):
            try:
                s.add(bad)
                check(f"不收 {bad}", False)
            except BadWord:
                check(f"不收 {bad}", True)

        # ---- 反覆讀 ----
        now = time.time()
        q = s.queue(now=now)
        check("先收藏的先讀", [c["id"] for c in q["cards"]][:2] == [i, j] and q["total"] == 3, q)
        first = q["cards"][0]["next"]
        g = s.grade(i, 1, now)
        days = (g["card"]["due"] - review.day_start(now)) / DAY
        check("看懂了：隔幾天跟按鈕上寫的一樣", first == [1, 2] and round(days) == 2 and g["card"]["left"] == review.STEPS - 1, (first, days, g["card"]["left"]))
        check("今天不再出現，後天才有", i not in [c["id"] for c in s.queue(now=now)["cards"]] and s.queue(now=now + 3 * DAY)["cards"][0]["id"] == i)
        check("下次是什麼時候", s.queue(now=now)["next"] == {"at": g["card"]["due"], "count": 1}, s.queue(now=now)["next"])
        check("收回剛才那一次", s.undo(g["log"])["state"] == "new" and s.undo(g["log"]) is None)
        at, spans = now, []
        for _ in range(review.STEPS):
            c = s.grade(i, 1, at)["card"]
            spans.append(round((c["due"] - review.day_start(at)) / DAY))
            at = c["due"] + 60
        check("越隔越久，連續看懂幾次就是讀懂了", spans == sorted(spans) and spans[-1] >= review.MATURE_DAYS and s.one(i)["left"] == 0 and s.one(i)["state"] == "known", spans)
        c = s.grade(i, 0, at)["card"]
        check("還不懂：明天再來，從頭算", round((c["due"] - review.day_start(at)) / DAY) == 1 and c["left"] == review.STEPS, c)
        s.know([j], True)
        check("標成懂了就不排", j not in [c["id"] for c in s.queue(now=now + 99 * DAY)["cards"]])
        s.know([j], False)
        check("不占單字每天的額度", app.review.counts() == {"due": 0, "new": 0})

        # ---- 移除、分人 ----
        s.remove(i)
        check("移除：清單、排隊都沒有，在回收桶", i not in [c["id"] for c in s.all()] and s.find(ONE, pair) is None and s.grade(i, 1) is None and [r["id"] for r in s.removed()] == [i])
        check("復原：讀到哪裡還在", s.restore(i) == 1 and s.one(i)["seen"] == review.STEPS + 1)
        s.purge(i)
        check("不在回收桶的不會被永久刪除", s.one(i) is not None)
        s.remove(i)
        app.db.run("UPDATE saved SET removed_at=? WHERE id=?", (time.time() - KEEP_S - 5, i))
        check("30 天後真的刪掉", s.removed() == [] and s.restore(i) == 0 and app.db.one("SELECT count(*) n FROM saved_log")["n"] == 0)
        two = app.people.add("二號")
        with who.acting(two):
            check("別人看不到、動不了", s.all() == [] and s.grade(j, 1) is None and (s.remove(j) or True) and s.find(TWO, pair) is None)
            mine = s.add({"text": TWO, "lang": "en"})["id"]
        check("同一句各收各的", mine != j and s.one(j) is not None and s.one(mine) is None)
    finally:
        app.close()


def tw_key(app, text):
    from graded_reader.words import zh_key
    return zh_key(text, app.books.pair(None).book)


def pages(c):
    js, ok, pg = c.js, c.ok, c.pg
    book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True))
    c.app.settings.update({"mode": "original", "auto_add": False})
    c.app.engine.start()
    ok("模型好了", ready(c), c.app.engine.message)
    c.open(book)
    js(tw.TOOLS)
    c.rest(500)
    card = pg.locator(".read-card").first

    def twice(word):
        pg.mouse.dblclick(*js("(w) => at(w, 0)", word)[:2])
        c.until("part('zh').includes('的中文')", 6)
        c.rest(200)
    twice("child")
    names = js("[...document.querySelectorAll('.read-card .gr-acts button')].map((b) => b.textContent || b.getAttribute('aria-label'))")
    EDGE = "(t) => { const c = document.querySelector('.read-card').getBoundingClientRect(), b = [...document.querySelectorAll('.read-card .gr-btn')].find((x) => x.textContent === t).getBoundingClientRect(); return [c.right - b.right, c.bottom - b.bottom].map(Math.round); }"
    at = js(EDGE, "收藏")
    ok("整句卡片：〔回報〕在左、〔收藏〕在右", names == ["回報", "收藏"], names)
    card.get_by_role("button", name="收藏").click()
    ok("按了寫已收藏，可以移除", c.until("card().includes('已收藏') && card().includes('移除')", 4), js("card()"))
    ok("還是在同一列", js("new Set([...document.querySelectorAll('.read-card .gr-acts>*')].map((e) => Math.round(e.getBoundingClientRect().top + e.offsetHeight / 2))).size") == 1)
    ok("〔移除〕跟剛才的〔收藏〕同一個位置", js(EDGE, "移除") == at, (js(EDGE, "移除"), at))
    c.shot("1_card")
    [s] = c.app.saved.all()
    ok("原文、翻譯、位置都存了", "child" in s["text"] and "的中文" in s["zh"] and s["cfi"].startswith("epubcfi") and s["book_id"] == book, s)
    pg.keyboard.press("Escape")
    c.rest(400)
    pg.mouse.click(*js("(w) => at(w, 0)", "walk")[:2])
    c.until("card().includes('加入')", 5)
    c.rest(300)
    ok("跟單字卡的〔加入〕同一個位置：右下角", js(EDGE, "加入") == at, (js(EDGE, "加入"), at))
    pg.keyboard.press("Escape")
    c.rest(400)
    twice("child")
    ok("再點同一句：已經收藏過", c.until("card().includes('已收藏')", 4), js("card()"))
    card.get_by_role("button", name="移除").click()
    ok("移除後又可以收藏", c.until("!card().includes('已收藏') && card().includes('收藏')", 4) and c.app.saved.all() == [], js("card()"))
    card.get_by_role("button", name="收藏").click()
    c.until("card().includes('已收藏')", 4)
    pg.keyboard.press("Escape")

    # 看改寫時收藏：連當時的改寫一起
    c.app.settings.update({"mode": "rewrite"})
    c.open(book)
    js(tw.TOOLS)
    c.until("__gr.flow.ready?.(0) || document.querySelector('[data-state=ok]')", 3)
    c.rest(2500)
    js("T.v.next()")   # 翻頁就換成改寫
    c.until("[...T.doc().querySelectorAll('gr-s')].some((s) => /^B1~/.test(s.textContent))", 12)
    c.rest(600)
    spot = js("""() => { const f = T.doc().defaultView.frameElement.getBoundingClientRect(), b = T.box(); for (const s of T.doc().querySelectorAll('gr-s')) { const r = s.getClientRects()[0]; if (r && r.width > 60 && r.left + f.left > b.left && r.right + f.left < b.right && r.top + f.top > b.top + 60 && /^B1~/.test(s.textContent)) return [r.left + f.left + 30, r.top + f.top + 6, s.textContent]; } }""")
    pg.mouse.dblclick(*spot[:2])
    c.until("part('zh').includes('的中文')", 6)   # 翻譯出來時卡片會換位置
    c.rest(300)
    card.get_by_role("button", name="收藏").click()
    c.until("card().includes('已收藏')", 4)
    s = c.app.saved.all()[0]
    ok("看改寫時收藏：存的是看到的改寫與原文", s["level"] == "B1" and s["shown"] == spot[2] and not s["text"].startswith("B1~"), (s, spot))

    # ---- 單詞本的〔句子〕 ----
    long = c.app.saved.add({"text": ONE * 3, "title": "Another", "lang": "en", "level": "B1", "shown": "Rich men want wives.", "zh": "大家都知道。"})["id"]
    pg.goto(c.base + "/words")
    pg.get_by_role("button", name="句子", exact=True).click()
    pg.locator(".w-say").first.wait_for()
    ok("三句，最近的在最上面", pg.locator(".w-say").count() == 3 and pg.locator(".w-total").inner_text() == "3 句" and ONE in pg.locator(".w-say").first.inner_text())
    ok("原文整句都看得到", js("(() => { const e = document.querySelector('.w-full'); return e.scrollWidth <= e.clientWidth + 1 && e.offsetHeight > 40; })()"))
    ok("沒點開看不到答案", "Rich men" not in pg.locator("#app").inner_text())
    pg.locator(".w-say").first.click()
    more = pg.locator(".w-more")
    ok("點開才有改寫、翻譯", "Rich men want wives." in more.inner_text() and "大家都知道。" in more.inner_text() and "改寫 B1" in more.inner_text())
    more.get_by_role("button", name="難在哪裡").click()
    ok("問模型難在哪裡：一點一點、繁體、寫明可能有錯", c.until("document.querySelectorAll('.w-why li').length === 2", 8) and "主語先讀" in more.inner_text() and "可能有錯" in more.inner_text(), more.inner_text())
    ok("問過的存起來，換成再問一次", c.app.saved.one(long)["why"].count("\n") == 1 and more.get_by_role("button", name="再問一次").is_visible(), c.app.saved.one(long)["why"])
    c.shot("2_list")
    pg.reload()
    pg.locator(".w-say").first.wait_for()
    ok("重新整理還在〔句子〕", pg.url.endswith("#sentences"))
    pg.get_by_label("搜尋句子").fill("大家都知道")
    ok("翻譯也搜得到", c.until("document.querySelectorAll('.w-say').length === 1", 3) and pg.locator(".w-total").inner_text() == "3 句裡的 1 句")
    pg.get_by_label("搜尋句子").fill("")
    pg.locator(".gr-item>.gr-icon").first.click()
    ok("垃圾桶：移除一句", c.until("document.querySelectorAll('.w-say').length === 2", 3) and long not in [s["id"] for s in c.app.saved.all()])
    pg.keyboard.press("Control+z")
    ok("Ctrl+Z 復原", c.until("document.querySelectorAll('.w-say').length === 3", 3))
    pg.get_by_role("button", name="選取").click()
    pg.get_by_role("button", name="全選").click()
    pg.locator(".w-batch").get_by_role("button", name="已經懂了").click()
    c.until("document.querySelectorAll('.w-known').length === 3", 3)
    ok("一次標三句", {s["state"] for s in c.app.saved.all()} == {"known"})
    pg.get_by_role("button", name="取消").click()
    pg.get_by_role("button", name="復原", exact=True).first.click()
    c.until("document.querySelectorAll('.w-known').length === 0", 3)
    pg.get_by_role("button", name="單字", exact=True).click()
    ok("切回單字：不會留著句子", c.until("!document.querySelector('.w-say') && document.querySelector('.w-empty')?.innerText.includes('還沒有單字')", 3) and "#" not in pg.url, pg.url)
    pg.get_by_role("button", name="句子", exact=True).click()
    pg.locator(".w-say").first.wait_for()

    # ---- 複習頁的〔句子〕 ----
    pg.get_by_role("button", name="複習", exact=True).click()
    pg.locator(".v-card").wait_for()
    left = pg.locator(".v-count")
    ok("從〔句子〕按複習：直接讀句子", left.inner_text() == "還有 3 句" and pg.get_by_role("button", name="句子", exact=True).get_attribute("aria-pressed") == "true", left.inner_text())
    ok("平常的練習方式沒有被改掉", c.app.settings.get("review_way") == "read")
    ok("單字表、每天總共收起來", not pg.get_by_role("button", name="單字表").is_visible() and not pg.get_by_text("每天總共").is_visible())
    text = pg.locator(".v-card").inner_text()
    ok("一開始只有原文", "改寫" not in text and "翻譯" not in text, text)
    c.shot("3_read")
    pg.keyboard.press("Space")
    ok("空白鍵：看改寫和翻譯", c.until("document.querySelector('.v-back')?.innerText.includes('翻譯')", 3) and "明天再讀" in js("document.querySelector('.v-acts').innerText") and "2 天後再讀" in js("document.querySelector('.v-acts').innerText"), js("document.querySelector('.v-acts').innerText"))
    c.shot("4_open")
    pg.keyboard.press("2")
    ok("按 2 看懂了：下一句", c.until("document.querySelector('.v-count').innerText === '還有 2 句'", 3) and not js("!!document.querySelector('.v-back')"))
    pg.get_by_role("button", name="上一句").click()
    ok("上一句：收回來", c.until("document.querySelector('.v-count').innerText === '還有 3 句'", 3) and {s["state"] for s in c.app.saved.all()} == {"new"})
    for _ in range(3):
        pg.keyboard.press("Space")
        c.until("!!document.querySelector('.v-back')", 3)
        n = left.inner_text()
        pg.get_by_role("button", name="看懂了").click()
        c.until(f"document.querySelector('.v-count').innerText !== '{n}'", 3)
    done = js("document.querySelector('.v-done')?.innerText ?? ''")
    ok("讀完了，寫下次什麼時候", "這次讀了 3 句" in done and "下次" in done and "3 句" in done, done)
    pg.get_by_role("button", name="認字").click()
    ok("換回認字：是單字", c.until("document.querySelector('.v-done')?.innerText.includes('還沒有單字')", 3) and pg.get_by_role("button", name="單字表").is_visible())


def ready(c, seconds=20):
    end = time.time() + seconds
    while time.time() < end and not c.app.engine.ready:
        time.sleep(.05)
    return c.app.engine.ready


MUTANTS = [
    ("graded_reader/sentences.py", "import json\n", "import json  # 對照\n", None),
    ("graded_reader/sentences.py", "if got and got[\"zh\"]:", "if False:", "抄進來"),
    ("graded_reader/sentences.py", "WHERE zh='' AND native=?\", (self", "WHERE native=?\", (self", "重翻不會跟著變"),
    ("graded_reader/sentences.py", "zh=CASE WHEN excluded.zh<>'' THEN excluded.zh ELSE zh END", "zh=excluded.zh, shown=excluded.shown", "空的不會蓋掉"),
    ("graded_reader/sentences.py", "level if shown else \"\"", "level", "不寫難度"),
    ("graded_reader/sentences.py", "days = self._next(r) if grade == GOT else 1", "days = self._next(r)", "明天再來"),
    ("graded_reader/sentences.py", "\"UPDATE saved SET removed_at=? WHERE id=? AND person=me() AND", "\"UPDATE saved SET removed_at=? WHERE id=? AND", "同一句各收各的"),
    ("graded_reader/sentences.py", "AND removed_at IS NOT NULL\", (i,)", "\", (i,)", "不會被永久刪除"),
    ("graded_reader/sentences.py", "s.known=0 AND (s.due IS NULL", "(s.due IS NULL", "標成懂了就不排"),
    ("ui/gr-ui.css", "justify-content:flex-end;gap:var(--gr-s2);flex:1 1 0", "gap:var(--gr-s2);flex:1 1 0", "右下角"),
    ("web/reader/card.js", "if (id) kept(id);", "", "已經收藏過"),
    ("web/reader/card.js", "level: where.level || flow.level || '', shown: where.level", "level: '', shown: where.level", "看到的改寫"),
    ("web/sentences.js", "[s.text, s.shown, s.zh].some(", "[s.text].some(", "翻譯也搜得到"),
    ("web/words.js", "for (const n of [tools, batch, list, empty, kept.tools, kept.batch, kept.list, kept.empty]) n.remove();", "", "不會留著句子"),
    ("web/words.js", "${v ? '#sentences' : ''}", "", "測試中斷"),
    ("web/review.js", "location.hash === '#sentences' ? 'sentences' : values.review_way", "values.review_way", "直接讀句子"),
    ("web/read-sentences.js", "if (this.open && (k === '1' || k === '2'))", "if (false)", "按 2"),
    ("web/words.css", ".words .w-say>*{overflow:visible;white-space:normal}", "", "整句都看得到"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_sentences.py", lambda file: ["chromium"] if file.startswith(("web/", "ui/")) else ["--no-pages"])))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        back(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        with tf.sync_playwright() as pw:
            for name in tf.ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = tf.Case(pw, name, pathlib.Path(t))
                    c.ctx.add_init_script(f"({tw.VOICE})()")
                    try:
                        pages(c)
                        c.ok("沒有錯誤訊息", not c.errs, c.errs[:5])
                    except Exception as e:  # noqa: BLE001
                        c.shot("stopped")
                        c.ok("測試中斷", False, (str(e)[:1100], c.errs[-4:]))
                    finally:
                        c.close()
        BAD.extend(tp.BAD if tp.BAD is not BAD else [])
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
