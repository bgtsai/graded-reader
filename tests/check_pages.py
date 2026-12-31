"""介面自檢：把每一個真的頁面打開，深淺兩套，用程式量有沒有被蓋住、格子太滿、對不齊、字被切掉。
元件展示頁（check_ui.py）看不出這些：元件本身沒錯，放進頁面才出錯。使用者看出來的每一種問題都加成一條規則。
python3 tests/check_pages.py [--shots 資料夾] [--mutants] [--lang en|fr|ja|widest|long]。--lang 換一種母語，只看淺色：en、fr、ja＝自帶的；widest＝每一句拿自帶語言裡最寬的那一種；long＝假的語言，每句比中文長、沒有空白以外的斷點，畫面上還有中文就是漏了。
--mutants 把以前真的發生過的樣子放回去，每一條規則都要抓得到。"""
import faulthandler
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import threading
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import server as srv, setfile  # noqa: E402
from graded_reader import db as dbm  # noqa: E402
from graded_reader import text  # noqa: E402
from graded_reader.text import tr  # noqa: E402
from look_rules import BARE, FREE, LOOK  # noqa: E402
from check_strings import longer, pretend_pack, widest  # noqa: E402
from test_getpack import pack, zipped  # noqa: E402
from test_flow import SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402
from fake_story import story as fake_story  # noqa: E402
from graded_reader.story import messages, parse  # noqa: E402

ONLY = os.environ.get("ONLY", "")  # ONLY="設定 關於|閱讀的設定" 只看名稱這樣開頭的幾頁
SIZE = os.environ.get("SIZE", "")  # SIZE=手機 只看一種寬度，三種可以同時各跑一個；LIGHT=1 只看淺色
LANG = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else ""
WIDE = """() => { const out = [], han = __HAN__, top = [...document.querySelectorAll('.cwfm-panel.cwfm-open,.cwfm-bm-card,dialog[open]')].at(-1) ?? document;
  for (const e of top.querySelectorAll('*')) {
    if (e.closest('script,style,[data-user]') || !e.checkVisibility?.()) continue;
    for (const t of [...[...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data), ...['title', 'aria-label', 'placeholder'].map((k) => e.getAttribute(k) ?? '')]) if (han.test(t) && !/[這这][個个]的意思|[这這]句的中文|这是第[0-9]+句|這是第[0-9]+句|（週.）|霞鶩文楷|日本語|繁體中文/.test(t)) out.push(`還有中文：${e.localName}.${e.className} ${t.trim().slice(0, 40)}`);
  }
  return [...new Set(out)]; }""".replace("__HAN__", "/[這說會還沒們對關點讀寫擇顯檔單從〔]/" if LANG == "ja" else r"/[\u3400-\u9fff\uff01-\uff5e\u3001-\u3011]/")   # 日文也用漢字，只找日文不用的寫法

# 頁面上的每個控制項：現在看得見的、藏著的。同一個控制項在每一頁、每種寬度都要是同一個名字，所以書名、數字、人名換成記號
CONTROLS = r"""() => { const top = [...document.querySelectorAll('.cwfm-panel.cwfm-open,.cwfm-bm-card,dialog[open]')].at(-1), at = location.pathname.replace(/\/\d+/, '').replace('/here', '/'), seen = [], hidden = [];
  const said = (e) => (e.getAttribute('aria-label') || e.labels?.[0]?.textContent || e.placeholder || e.textContent || e.title || '').trim().replace(/「[^」]*」|《[^》]*》/g, '').replace(/繁體中文|日本語|中文|[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9.' -]*|\d[\d.,%]*|的那一個|便宜/g, '#').replace(/(練單字|改寫|#)?\s*#[\s#]*(翻譯|單字練習)?[\s#]*/g, '#').replace(/\s+/g, '').slice(0, 30);
  for (const e of document.querySelectorAll('.gr :is(button,input:not([type=hidden],[type=file]),select,textarea,[role=button],[role=radio],[role=switch],[role=slider])')) {
    const r = e.getBoundingClientRect(), on = r.width > 0 && r.height > 0 && e.checkVisibility({ visibilityProperty: true }), word = said(e);
    if (on && top && !top.contains(e)) continue; // 對話框後面的，這一頁沒有量
    const id = e.id.replace(/-(en|fr|ja|zh-Hant|eo|la)-/, '-*-').replace(/\d+/g, '#');
    (on ? seen : hidden).push(`${at} ${id ? `#${id}` : /[^#]/.test(word) ? `${e.localName}「${word}」` : `${e.localName}.${[...e.classList].filter((c) => !/^gr-(is|raised|good)/.test(c)).join('.') || e.parentElement.classList[0]}`}`); }
  return [seen, hidden]; }"""
CAUGHT = {"seen": set(), "hidden": {}}
GEMINI = "Gemini, the cheap one" if LANG else "Gemini 便宜的那一個"
SIZES = {"電腦": (1280, 860), "平板": (1080, 715), "手機": (390, 780)}


PANEL = {"文字": "gr_text", "版面": "gr_layout", "顏色": "gr_color", "翻頁": "gr_turn", "顯示與隱藏": "gr_show", "快速鍵": "gr_keys", "改寫與翻譯": "gr_simple", "查字": "gr_words", "設定檔": "gr_profile", "關於": "gr_more"}


def pages(c, book):
    """每一頁怎麼打開。"""
    def kept():
        """收藏了三句：有長的、有問過難在哪裡的、還沒翻好的。"""
        if c.app.saved.all():
            return
        long = "However little known the feelings or views of such a man may be on his first entering a neighbourhood, this truth is so well fixed in the minds of the surrounding families, that he is considered as the rightful property of some one or other of their daughters."
        for text, shown, zh in (("Nobody opened the green door.", "", ""), ("She was not in a mood to be reasoned with, nor was he in one to reason.", "She did not want to listen.", "這句的中文"),
                                (long, "The families nearby think he already belongs to one of their daughters.", "這句的中文")):
            i = c.app.saved.add({"text": text, "title": "A rather long title for a small book", "chapter": "Chapter 1", "lang": "en", "level": "B1", "shown": shown, "zh": zh})["id"]
        c.app.db.run("UPDATE saved SET why=? WHERE id=?", ("The subject is “this truth”; read what comes after “that” first.\nHere “property” is said as a joke.", i))

    def sentence_card():
        c.pg.route("**/api/ask/sentence", lambda r: r.fulfill(json={"zh": "這句的中文"}))
        box = c.js("""() => { const f = [...document.querySelectorAll('foliate-view')].flatMap((v) => [...(v.renderer?.getContents?.() ?? [])]).map((x) => x.doc)[0], o = f.defaultView.frameElement.getBoundingClientRect(), w = f.createTreeWalker(f.body, 4);
          for (let n = w.nextNode(); n; n = w.nextNode()) { if (n.data.trim().length < 20) continue; const r = f.createRange(); r.setStart(n, 2); r.setEnd(n, 6); const b = r.getBoundingClientRect(), x = b.left + o.left, y = b.top + o.top;
            if (b.width && x > 20 && x < innerWidth - 60 && y > 60 && y < innerHeight - 160) return [x + 5, y + b.height / 2]; } }""")
        c.pg.mouse.dblclick(*box)
        c.pg.locator(".read-card").first.wait_for()
        c.rest(400)

    def go(path):
        c.pg.goto(c.base + path)
        c.rest(700)

    def click(text, last=False):
        b = c.pg.get_by_role("button", name=text, exact=True)
        (b.last if last else b.first).click()
        c.rest(400)

    def lend(state, message="", api=False):
        """這台的模型借給別台了（不真的連）。"""
        c.app.settings.update({"helping": {"on": True, "url": "http://192.168.1.20:43217", "source": c.app.sources.rows()[0]["id"] if api else 0} if state != "off" else {}})
        c.app.hand.state, c.app.hand.message = state, message

    def alone(what="#s-host"):
        """只留這一段（平常是「借給另一台電腦」）：前面的幾段別的畫面看過了，捲到一半會被標題蓋住。"""
        c.js("(what) => { const sec = document.querySelector(what).closest('.gr-sec'); for (const x of [...sec.parentElement.children]) if (x !== sec && x.matches('.gr-sec')) x.remove(); }", what)

    def sets(key=None, page="/"):
        """書架的〔設定〕，直接換到某一類；None＝剛打開的樣子（手機是分類清單）。"""
        go(page)
        click(tr("設定"))
        if key:
            c.tab(key)
            c.rest(300)

    def key_once():
        """有一組外部 API 的金鑰可以備份。"""
        if not any(r["model"] == "m-share" for r in c.app.sources.rows()):
            c.app.sources.save({"url": "https://api.example.com/v1", "model": "m-share", "name": "Example", "cap": 5, "key": "sk-share"})

    def own_set(name):
        """〔設定〕資料那一類的「設定檔」。"""
        c.pg.locator(".s-set .gr-sec", has=c.pg.locator("#set-bring")).get_by_role("button", name=tr(name), exact=True).click()

    def whole_set():
        """會換掉、補入、不變都有，還有金鑰。"""
        path = c.tmp / "graded-reader-20261230.json"
        old = json.loads(SETS.read_text(encoding="utf-8"))["items"]
        items = {k: old[k] for k in ("turn", "color") if k in old} | {"levels": {"levels": {"en": "C1"}}, "daily": {"review_day": 77}, "words": {"auto_add": True}, "secrets": setfile.lock("12345678", [])}
        path.write_text(json.dumps({"app": "graded-reader", "kind": "settings", "format": 1, "at": "2026-12-30T10:00:00Z", "profile": "iPad", "items": items}), encoding="utf-8")
        return path

    def newer(state):
        """有新版時的樣子：可以更新（found）、沒換成而且要自己下載（error）。"""
        u = c.app.update
        u.program = c.tmp if state == "found" else None
        u.new = {"version": "1.10.0", "released": "2027-01-01", "size": 66 << 20, "notes": {k: ["Names of people stay the same through the whole book", "Small fixes"] for k in ("en", "zh-Hant")}} if state != "idle" else None
        u.state, u.message = state, tr("更新沒有完成：{0}", "timed out") if state == "error" else ""

    def source(k):
        ids = [r["id"] for r in c.app.sources.rows()]
        c.app.use_source(ids[0] if k else 0)

    def home(more=True):
        """家裡有兩個人／只有一個人。"""
        ids = [p["id"] for p in c.app.people.list() if p["name"] == "Mei"]
        if more:
            c.app.people.restore(ids[0]) if ids and not c.app.people.here(ids[0]) else ids or c.app.people.add("Mei")
        elif ids and c.app.people.here(ids[0]):
            c.app.people.remove(ids[0])

    def mine(many=True):
        """自己重做過幾段、有一種換成大家共用了；many=False 收回來。"""
        db, r = c.app.db, c.app.rewriter
        db.run("DELETE FROM rewrite_own")
        for lv, n, given in (("B1", 1234, "NULL"), ("B2", 3, "1e12"), ("ZH", 40, "NULL")) if many else ():
            for k, _ in c.app.prep.sizes(book)[:n]:
                db.run(f"INSERT OR IGNORE INTO rewrite_own(person,key,level,model,prompt,out,at,shared_at) VALUES(1,?,?,'m','p','[\"x\"]',1,{given})", (k, lv))
        with r._cv:
            for lv in ("B1", "B2", "ZH"):
                r._forget(lv)
        c.app.prep.recount()

    def story(written=True):
        """複習短文：寫好的一篇，或還沒寫。"""
        app = c.app
        if not getattr(c, "awake", False):  # 查整句、查字要模型
            c.awake = True
            if not app.engine.ready:
                app.start_engine()
            for _ in range(100):
                if app.engine.ready:
                    break
                c.rest(100)
        app.settings.update({"review_way": "story"})
        app.db.run("DELETE FROM story")
        targets = app.story.pick("due", "")
        if written:
            pair = app.packs.pair("en")
            got = parse(fake_story(messages("", pair, "B1", ["facts"], targets)[1]["content"]), [w["word"] for w in targets], pair, app.dict, ["facts"])
            for p in got["paras"]:
                for s in p:
                    s["zh"] = "" if pair.same else "這是一句翻譯。" if not LANG else "Translated."
            app.story._save(got, "due", targets, pair, "B1", "", "m")
            app.db.run("UPDATE story SET translated=1")

    def many():
        """全部書籍有好幾頁：上下兩組頁數都要看得到。"""
        lib = c.tmp / "many"
        if not lib.exists():
            lib.mkdir()
            for i in range(24):
                fx.epub(lib / f"{i}.epub", title=f"Book {i}", chapters=[f"This is book {i}. It is short."], cover=False)
        c.app.settings.update({"folder_path": str(lib), "library_rows": 1})

    was = {}

    def queued(on=True):
        """兩本在排：中間寫排第幾，按得開。模型沒開，所以停在那裡。用自己的兩本書，用完整個拿掉，別的頁面才不受影響。"""
        app = c.app
        if on:
            queued(False)  # 深色那一次接著來，記的要是原本的樣子
            was.update(ready=app.engine.state in ("loading", "warming", "ready"), prep=app.settings.get("prep"), hold=app.books.state(book).get("prep_hold", ""), ids=[])
            app.prep.run(book, False)
            if was["ready"]:  # 假的模型一下子就做完，看不到在排隊
                app.engine.pause()
            for n in (1, 2):
                path = c.tmp / f"line{n}.epub"
                if not path.exists():
                    fx.epub(path, title=f"Line {n}", chapters=[f"The book number {n} has its own words, and they are not the same. " * 20])
                was["ids"].append(c.add(path))
            app.settings.update({"prep": True})
            for i in was["ids"]:
                app.prep.choose(i, "pick", ["C1"])
            end = time.time() + 10
            while len(app.prep._line()) < 2 and time.time() < end:
                app.prep.changed()
                c.rest(100)
        elif was:
            for i in was["ids"]:
                app.books.remove(i)
                app.db.run("DELETE FROM book WHERE id=?", (i,))
            app.settings.update({"prep": was["prep"]})
            app.books.set_state(book, {"prep_hold": was["hold"]})
            app.prep._again()
            if was["ready"]:
                app.start_engine()
            was.clear()

    def working():
        """假裝模型正在做排第一的那一本：狀態直接推給頁面，小程式那邊沒有變。"""
        st = c.app.prep.status()
        c.app.hub.send("engine", state="ready", message=tr("模型準備好了"), model="", source=0)
        c.app.hub.send("prep", **{**st, "state": "work", "percent": 62, "eta_s": 1300}, n=10 ** 6)
        c.app.hub.send("doing", doing={"what": "book", "book_id": st["book_id"], "title": "The Strange Case of Dr Jekyll and Mr Hyde", "level": "C1"})
        c.rest(300)

    def tucked(*what):
        """書卡上收起來的資訊。用完要還原，別的頁面才照平常的樣子量。"""
        c.app.settings.update({"shelf_hide": list(what)})

    def out(nth=0):
        """叫出第幾本的卡片：等到真的跳出來。"""
        c.pg.mouse.move(3, 3)
        c.pg.locator(".gr-ready").first.wait_for(state="attached")
        b = c.pg.locator(".s-part").first.locator(".gr-cover")
        b.nth(min(nth, b.count() - 1)).hover(position={"x": 40, "y": 60})
        c.pg.locator(".gr-peek:visible").wait_for()
        c.rest(250)

    def hosted(on=True):
        """平常看主機的書架（主機沒開）。"""
        c.app.settings.update({"helping": {"url": "http://127.0.0.1:9"} if on else {}, "follow_host": on})

    def undone():
        for t in ("review", "review_log"):
            c.app.db.run(f"DELETE FROM {t}")

    def lists(some=True):
        """單字表：一張在學、一張暫停、一張移除了。"""
        c.app.settings.update({"review_way": "read"})
        for r in c.app.db.all("SELECT id FROM wordlist"):
            c.app.db.run("DELETE FROM wordlist WHERE id=?", (r["id"],))
        if some:
            ids = [c.app.lists.add({"name": n, "lang": "en", "text": "curious\nlantern\nwhisper"})["id"] for n in ("GRE 3000", "Business English for beginners, part one", "TOEIC")]
            c.app.lists.pause(ids[1], True)
            c.app.lists.remove(ids[2])

    def names():
        if LANG == "en":  # 英文母語看英文書沒有翻譯，也就沒有人名表：當成法文書
            c.app.books.speak(book, "fr")
            c.app.prep.changed()
        go("/")
        c.pg.locator(".gr-trio-set").first.click()
        c.rest(300)
        c.pg.locator(".gr-dialog .gr-row", has_text=tr("人名")).last.get_by_role("button", name=tr("打開"), exact=True).click()
        c.pg.locator("[data-name]").first.wait_for()
        if LANG == "en":
            c.app.books.speak(book, None)
            c.app.prep.changed()

    def reading(group=None):
        c.open(book)
        c.rest(600)
        if group:
            c.pg.mouse.move(400, 3)
            c.rest(300)
            tool(tr("設定"))
            c.rest(300)
            c.pg.locator(f'.gr-side .gr-sides-item[data-at="{group}"]').click()
            c.rest(300)

    def tool(name):
        """閱讀頁上面那一排的按鈕（閱讀器原本的：目錄、搜尋、書籤）。"""
        c.pg.mouse.move(300, 3)
        c.rest(300)
        c.pg.locator(f'.cwfm-toolbar-top button[aria-label="{name}"]').click()
        c.rest(400)

    def marked(what=""):
        """在書裡加一個書籤，再打開目錄。書籤留在書上，重複加不要緊。"""
        reading()
        tool(tr("加入書籤"))
        c.pg.locator(".read-mark textarea").fill("A note" if LANG else "這裡要再看一次")
        if what == "dialog":
            return
        c.pg.locator(".read-mark [data-main]").click()
        c.rest(400)
        tool(tr("目錄"))
        if what == "export":
            c.pg.locator(".gr-toc-picks>:last-child").click()
        elif what:
            c.pg.locator(".cwfm-bm-exp").first.click()
            c.rest(200)
        if what == "delete":
            c.pg.locator(".cwfm-bm-card .gr-end").click()
        c.rest(300)

    def search(word):
        reading()
        tool(tr("搜尋"))
        c.pg.keyboard.type(word)
        c.rest(1500)

    def tongues(what):
        """勾了好幾種語言時，選哪一頁放什麼的地方最擠。"""
        was = {k: c.app.settings.get(k) for k in ("languages", "mode")}
        c.app.settings.update({"languages": ["en", "fr", "ja", "zh-Hant"], "mode": what})
        try:
            if not c.app.books.grade_of(c.app.books.get(book)):
                go("/")  # 打開書架才會開始估
            end = time.time() + 10
            while not c.app.books.grade_of(c.app.books.get(book)) and time.time() < end:  # 估好了選單上才有三角形
                c.rest(100)
            reading()
            c.pg.mouse.move(400, 3)
            c.rest(300)
            c.pg.locator(".read-pages .gr-btn:visible").first.click()
            c.rest(300)
        finally:
            c.app.settings.update(was)

    def facing(group):
        """設定裡「對照」那一組：版面的左右、邊距，文字的中文（有簡繁可以選）。"""
        reading(group)
        c.pg.locator(".gr-side .gr-sides-pane:not([hidden]) .gr-seg button", has_text=tr("對照")).first.click()
        more = c.pg.locator(".gr-side .gr-sides-pane:not([hidden]) .gr-seg button", has_text=c.app.packs.pair("en").native.short).filter(visible=True)
        if group == "gr_text" and more.count():
            more.first.click()
        c.rest(300)

    def langs(*codes):
        """勾選哪幾種語言；沒有給＝全部。"""
        c.app.settings.update({"languages": list(codes) or ["en", "fr", "ja", "zh-Hant"]})

    def paused(on=True):
        c.app.prep.run(book, not on)
        if on:
            c.app.prep.choose(book, "pick", ["C1"])
        else:
            c.app.prep.choose(book, "auto", [])

    def crowd(on=True):
        """這本左頁看法文、右頁看中文：譯名有兩份；名字多到要按〔顯示更多〕。"""
        langs()
        c.app.books.set_state(book, {"versions": ["T-ja" if LANG == "fr" else "T-fr", c.app.books.pair(book).tag or "-"]} if on else {"versions": ["*", c.app.books.pair(book).tag or "-"]})
        have = [f"Person{chr(65 + i // 26)}{chr(97 + i % 26)}" for i in range(70)]
        for n in have:
            c.app.names._add(book, n, 5) if on else c.app.db.run("DELETE FROM name WHERE book_id=? AND name=?", (book, n))

    def two_langs(on=True):
        """單詞本有兩種語言的字：多一個篩選。"""
        for t, k in (("review_log", "word_id"), ("review", "word_id"), ("click", "word_id"), ("word", "id")):
            c.app.db.run(f"DELETE FROM {t} WHERE {k} IN (SELECT id FROM word WHERE key='fr|maison')")
        if on:
            c.app.words.add({"word": "maison", "title": "Contes", "sentence": "La maison est grande.", "lang": "fr"})  # 走正式的加入：只寫 word 那一列，單詞本不會列出來

    def drill(what):
        """練單字：這本左邊換成翻成某一級的（工具列的字最長）、右邊練單字；shelf 看書架、sets 看要處理什麼、level 打開難度那顆。"""
        c.app.settings.update({"languages": ["en", "fr", "ja", "zh-Hant"], "prep": False})
        pair = c.app.books.pair(book)
        lang, to = pair.practice()[0], next(n for n in ("fr", "ja") if n not in (pair.book.code, pair.native.code))
        kind = f"{'' if pair.same else pair.tag}~{lang.code}@{lang.levels[1]}"
        wide = c.pg.viewport_size["width"] >= 900 and what != "single"
        was, own = c.app.settings.get("mode"), c.app.books.state(book)
        c.app.settings.update({"mode": "compare" if wide else "rewrite"})
        c.app.books.set_state(book, {"versions": [f"T-{to}@B1", kind], "sides": ["simple", "zh"], "alone": kind, "view": None})  # 每本書各記自己的，改通用設定沒有用
        try:
            if what in ("shelf", "sets"):
                go("/")
                c.until("[...document.querySelectorAll('.gr-ready .gr-lang')].some((e) => e.checkVisibility() && e.nextElementSibling)")
                if what == "sets":
                    c.pg.locator(f'[data-book="{book}"] .gr-trio-set').first.click()
                    c.rest(300)
                return
            c.open(book)
            c.pg.mouse.move(400, 3)
            c.rest(400)
            if what == "level":
                c.pg.locator(".read-center .gr-pill:visible").first.click()
                c.rest(300)
        finally:
            c.app.settings.update({"mode": was})
            c.app.books.set_state(book, {k: own.get(k) for k in ("versions", "sides", "alone", "view")})
    return {
        "書架": lambda: go("/"),
        "書架 好幾頁": lambda: (many(), go("/"), c.pg.locator(".s-foot .gr-btn").last.wait_for(), c.rest(300), c.js("document.querySelectorAll('.s-part')[1].scrollIntoView()"), c.rest(100), c.app.settings.update({"folder_path": "", "library_rows": 3})),
        "書架 滑鼠在封面上": lambda: (go("/"), c.pg.locator(".gr-book").first.hover(), c.rest(200)),
        "書架 收起來": lambda: (tucked("read", "grade", "own"), go("/"), c.rest(200), tucked()),
        "書架 浮出的卡片": lambda: (queued(), tucked("read", "grade", "state", "own", "zh"), go("/"), out(), tucked()),
        "書架 浮出的卡片 右邊": lambda: (queued(), tucked("grade", "state", "own", "zh"), go("/"), out(1), tucked()),
        "書架 通用設定": lambda: (queued(False), go("/"), c.pg.locator(".s-mine>.s-c3>.gr-btn").first.click(), c.pg.locator(".s-usual").first.wait_for(), c.rest(300)),
        "書架 通用設定 其他語言": lambda: (langs("en", "fr"), go("/"), c.pg.locator(".s-mine>.s-c3>.gr-btn").first.click(), c.pg.locator("#s-usual-en-0-lang").select_option("more:"), c.pg.locator(".gr-menu").wait_for(), c.rest(300)),
        "書架 顯示什麼": lambda: (queued(False), go("/"), c.pg.locator(".s-mine>.s-c3>.gr-btn").last.click(), c.rest(300)),
        "書架 排隊": lambda: (queued(), go("/"), c.until("document.querySelectorAll('.gr-trio-now[aria-disabled=\"false\"]').length > 1"), c.pg.locator('.gr-trio-now[aria-disabled="false"]').nth(1).click(), c.rest(300)),  # 下一頁才復原，量的時候要還在排
        "書架 模型狀態": lambda: (queued(), go("/"), c.pg.locator(".gr-teller>.gr-btn").click(), c.rest(300)),
        "書架 模型狀態 暫停": lambda: (queued(), c.app.engine.pause(), go("/"), c.pg.locator(".gr-teller>.gr-btn").click(), c.rest(300)),
        "書架 模型狀態 處理中": lambda: (queued(), go("/"), working(), c.pg.locator(".gr-teller>.gr-btn").click(), c.rest(300)),
        "書架 回收桶": lambda: (queued(False), go("/"), click(tr("回收桶")), c.rest(300)),
        "設定": lambda: (source(0), sets("model")),
        "設定 分類": lambda: sets(),
        "設定 語言": lambda: sets("language"),
        "設定 一般": lambda: sets("general"),
        "設定 書庫": lambda: sets("library"),
        "設定 關於": lambda: sets("about"),
        "設定 關於 有新版": lambda: (newer("found"), sets("about"), newer("idle")),
        "設定 關於 沒更新成": lambda: (newer("error"), sets("about"), newer("idle")),
        "設定 看語言包": lambda: (sets("language"), c.pg.locator("#s-pack-file").set_input_files(str(PACKS)), c.pg.get_by_role("button", name=tr("安裝"), exact=True).wait_for(), c.rest(300)),
        "設定 資料": lambda: (sets("data"), c.rest(300)),
        "設定 資料 搬過的": lambda: (sets("data"), c.rest(300), c.js("(t) => { [...document.querySelectorAll('.gr-dialog button')].find((b) => b.textContent === t).hidden = false; }", tr("改回預設")), alone("#s-data")),   # 真的搬一次別的頁面會少書
        "設定 模型 沒啟動": lambda: (source(0), c.app.engine.pause(), sets("model"), c.rest(300)),
        "設定 借給主機 先不幫忙": lambda: (source(0), c.app.settings.update({"helping": {"on": False, "url": "http://192.168.1.20:43217", "source": 0}}), setattr(c.app.hand, "state", "off"), sets("model"), c.rest(300), alone(), lend("off")),
        "設定 資料 連主機": lambda: (sets("data"), click(tr("連到主機")), c.pg.locator("#j-host").wait_for(), c.rest(200)),
        "設定 資料放在哪裡": lambda: (sets("data"), c.rest(300), alone("#s-data")),
        "設定 資料夾不在": lambda: (c.app.settings.update({"folder_path": str(c.tmp / ("missing" if LANG else "沒有這個"))}), sets("library"), c.rest(800), c.app.settings.update({"folder_path": ""})),
        "設定 換位置": lambda: (sets("data"), c.rest(300), c.pg.locator("#s-data").fill(str(c.tmp / "other")), c.pg.locator("#s-data").press("Enter"), c.rest(300), alone("#s-data")),
        "設定 用外部 API": lambda: (source(1), sets("model"), source(0)),
        "設定 借給主機": lambda: (source(0), sets("model"), c.rest(300), alone()),
        "設定 借給主機 配對過": lambda: (source(0), lend("ready"), sets("model"), c.rest(300), alone(), lend("off")),
        "設定 借給主機 用外部 API": lambda: (source(0), lend("ready", api=True), sets("model"), c.rest(300), alone(), lend("off")),
        "設定 借給主機 連不上": lambda: (source(0), lend("connecting", tr("連不上主機，過一會再試。（{0}）", "timed out")), sets("model"), c.rest(300), alone(), lend("off")),
        "要處理什麼": lambda: (langs(), go("/"), c.pg.locator(".gr-trio-set").first.click(), c.rest(300)),
        "人名": lambda: (names(), c.pg.locator("[data-name]").first.wait_for(), c.rest(200)),
        "人名 改到一半": lambda: (names(), c.pg.locator("[data-name] input").first.fill("X"), c.js("() => { const d = [...document.querySelectorAll('dialog')].at(-1); d.scrollTo(0, 9999); }"), c.rest(200)),
        "要處理什麼 刪掉一種": lambda: ([c.app.prep.drop(book, k, back=True) for k in c.app.packs.pair("en").work], go("/"), c.pg.locator(".gr-trio-set").first.click(), c.rest(300), c.pg.locator(".r-drop[aria-disabled=false]").first.click(), c.rest(400)),
        "要處理什麼 只有你看得到的": lambda: (home(), mine(), go("/"), c.pg.locator(".gr-trio-set").first.click(), c.rest(500), c.js("[...document.querySelectorAll('.r-set h3')].at(-2).scrollIntoView()"), c.rest(200)),  # 下一頁才收回來，量的時候要還在
        "要處理什麼 只有你看得到的 刪了": lambda: (home(), mine(), go("/"), c.pg.locator(".gr-trio-set").first.click(), c.rest(500), c.pg.get_by_role("button", name=tr("刪掉你自己那一份{0}", tr("改寫 {0}", "B1")), exact=True).click(), c.rest(400)),
        "要處理什麼 另存": lambda: (mine(False), home(False), go("/"), c.pg.locator(".gr-trio-set").first.click(), c.rest(500), c.js("document.querySelector('.r-left').scrollIntoView()")),
        "要處理什麼 用外部 API": lambda: (source(1), go("/"), c.rest(500), c.pg.locator(".gr-trio-set").first.click(), c.rest(300), c.pg.locator("#r-add-lang").select_option("own"), c.pg.locator("#r-add-level").select_option(index=0), c.pg.get_by_role("button", name=tr("加入"), exact=True).last.click(), c.pg.get_by_role("button", name=tr("開始處理"), exact=True).wait_for(), source(0)),
        "要處理什麼 暫停著": lambda: (paused(), go("/"), c.pg.locator(".gr-trio-set").first.click(), c.pg.get_by_role("button", name=tr("開始"), exact=True).first.wait_for(), c.rest(300)),  # 下一頁才放開，量的時候要還停著
        "人名 好幾種語言": names if LANG == "en" else lambda: (paused(False), crowd(), go("/"), c.pg.locator(".gr-trio-set").first.click(), c.rest(300), c.pg.locator(".gr-dialog .gr-row", has_text=tr("人名")).last.get_by_role("button", name=tr("打開"), exact=True).click(), c.pg.locator("#names-lang").wait_for(), c.rest(200), crowd(False)),
        "新增外部 API": lambda: (sets("model"), click(tr("新增"), True)),
        "新增外部 API 問不到": lambda: (sets("model"), click(tr("新增"), True), c.pg.route("**/api/sources/models", lambda r: r.fulfill(status=400, json={"error": "bad", "message": tr("金鑰裡有不該有的字，重新複製一次。")})), c.pg.locator("#m-url").fill("https://api.example.com/v1"), c.pg.locator("#m-key").fill("sk-x"), c.pg.locator("#m-key").press("Tab"), c.pg.get_by_role("button", name=tr("再問一次"), exact=True).wait_for(), c.pg.unroute("**/api/sources/models")),
        "新增外部 API 選模型": lambda: (sets("model"), click(tr("新增"), True), c.pg.locator("#m-url").fill("https://api.example.com/v1"), c.pg.locator("#m-key").fill("sk-x"), c.pg.locator("#m-key").press("Tab"), c.pg.locator(".m-models li").first.wait_for(), c.pg.locator(".m-models button").nth(1).click(), c.rest(200)),
        "編輯外部 API": lambda: (sets("model"), click(tr("編輯 {0}", GEMINI)), c.js("document.querySelector('.m-edit').scrollTo(0, 9999)")),
        "提示詞": lambda: (sets("model"), click(tr("編輯提示詞"))),
        "提示詞 給誰用": lambda: (home(), sets("model"), click(tr("編輯提示詞")), c.pg.locator("#q-text").fill("Rewrite it."), click(tr("儲存"), True), c.rest(300), home(False)),
        "提示詞 只有你用": lambda: (home(), c.app.prompts.save("B1", c.app.packs.pair("en"), "Mine.", False, 1), sets("model"), click(tr("編輯提示詞")), c.rest(300), c.app.prompts.save("B1", c.app.packs.pair("en"), c.app.prompts.text("B1", c.app.packs.pair("en"), 0), False, 1), home(False)),
        "提示詞 試過": lambda: (sets("model"), click(tr("編輯提示詞")), c.pg.locator("#q-text").fill("Rewrite it for CEFR level B1.\n用短句。"), click(tr("試改"), True), c.pg.locator(".gr-versus").wait_for(), c.rest(600), c.js("document.querySelector('.q-edit').scrollTo(0, 9999)")),
        "提示詞 用外部 API": lambda: (source(1), sets("model"), click(tr("編輯提示詞")), c.pg.locator("#q-kind").select_option("SENSE"), c.js("document.querySelector('.q-edit').scrollTo(0, 9999)"), source(0)),
        "設定 家裡的人": lambda: (home(), source(0), sets("model")),
        "設定 外部 API 給家裡的人": lambda: (home(), source(1), sets("model"), source(0)),
        "編輯外部 API 給家裡的人": lambda: (home(), sets("model"), click(tr("編輯 {0}", GEMINI)), c.pg.get_by_role("switch", name=tr("家裡其他人也能用")).last.click(), c.js("document.querySelector('.m-edit').scrollTo(0, 9999)")),
        "其他裝置": lambda: (home(False), c.app.lan.set(False), go("/"), click(tr("其他裝置"))),
        "其他裝置 家裡的人": lambda: (home(), c.app.lan.set(True), go("/"), click(tr("其他裝置")), c.pg.locator("#l-whose").wait_for()),
        "其他裝置 改名": lambda: (c.app.lan.set(True), go("/"), click(tr("其他裝置")), c.pg.locator("#l-whose").wait_for(), c.pg.get_by_role("button", name=tr("改名"), exact=True).last.click(), c.js("document.querySelector('dialog[open]').scrollTo(0, 9999)")),
        "單詞本": lambda: go("/words"),
        "單詞本 兩種語言": lambda: (two_langs(), go("/words"), c.rest(200), two_langs(False)),
        "單詞本 選取": lambda: (two_langs(), go("/words"), click(tr("選取")), c.pg.locator(".w-list button,.w-list input,.gr-list [role=checkbox]").first.click(), c.rest(200), two_langs(False)),
        "單詞本 句子": lambda: (kept(), go("/"), go("/words#sentences"), c.pg.locator(".w-say").first.click(), c.rest(300)),
        "單詞本 匯出": lambda: (kept(), go("/"), go("/words"), click(tr("匯出")), c.rest(600)),
        "單詞本 選取句子": lambda: (kept(), go("/"), go("/words#sentences"), click(tr("選取")), c.rest(200)),
        "複習 句子": lambda: (kept(), go("/"), go("/review#sentences"), c.pg.keyboard.press("Space"), c.rest(300)),
        "複習 句子 讀過一句": lambda: ([c.app.db.run(f"DELETE FROM {t}") for t in ("saved_log", "saved")], kept(), go("/"), go("/review#sentences"), c.pg.keyboard.press("Space"), c.rest(300), c.pg.keyboard.press("Space"), c.pg.get_by_role("button", name=tr("上一句"), exact=True).wait_for(), c.rest(200)),
        "複習 考過一題": lambda: (undone(), two_langs(), c.app.settings.update({"review_way": "read"}), go("/review"), c.rest(300), c.pg.keyboard.press("Space"), c.rest(300), c.pg.keyboard.press("Space"), c.pg.get_by_role("button", name=tr("上一題"), exact=True).wait_for(), c.rest(200), two_langs(False), undone()),
        "複習": lambda: (c.app.settings.update({"review_way": "read"}), go("/review")),
        "複習 文字": lambda: (c.app.settings.update({"review_way": "read"}), go("/review"), click(tr("文字")), c.rest(200)),
        "單字表 沒有": lambda: (lists(0), go("/review"), click(tr("單字表")), c.rest(300)),
        "單字表": lambda: (lists(), go("/review"), click(tr("單字表")), c.rest(300)),
        "單字表 匯入": lambda: (go("/review"), click(tr("單字表")), c.rest(300), c.pg.locator(".gr-dialog .gr-acts .gr-btn").first.click(), c.pg.locator("#l-text").fill("curious, wants to know\nlantern\nzzyzx\n2024" if LANG else "curious 好奇的\nlantern\nzzyzx\n這一行"), c.rest(900), lists(0)),
        "單字表 某一級": lambda: (lists(0), go("/review"), click(tr("單字表")), c.rest(300), c.pg.locator(".gr-dialog .gr-acts .gr-btn").nth(1).click(), c.rest(900)),
        "短文設定": lambda: (story(), go("/review"), click(tr("短文設定")), c.rest(300)),
        "短文設定 要錢": lambda: (story(), source(1), go("/review"), click(tr("短文設定")), c.rest(300), source(0)),
        "短文": lambda: (story(), go("/review"), c.pg.locator(".v-text").wait_for()),
        "短文 看翻譯": lambda: (story(), go("/review"), LANG == "en" or click(tr("看翻譯"))),
        "短文 最下面": lambda: (story(), go("/review"), c.pg.locator(".v-text").wait_for(), c.js("scrollTo(0, 9999)"), c.rest(200)),
        "短文 解釋卡片": lambda: (story(), go("/review"), c.pg.locator(".gr-due").first.click(), c.rest(500)),
        "短文 查整句": lambda: (story(), go("/review"), c.pg.locator(".v-text gr-s").first.dblclick(position={"x": 5, "y": 8}), c.rest(500)),
        "短文 還沒寫": lambda: (story(False), source(1), go("/review"), c.rest(400), source(0)),
        "短文 讀完": lambda: (story(), go("/review"), c.pg.locator(".v-acts [data-main]").click(), c.rest(500), undone()),
        "提示詞 複習短文": lambda: (sets("model"), click(tr("編輯提示詞")), c.pg.locator("#q-kind").select_option("STORY")),
        "第一次使用": lambda: (go("/setup"), click(tr("下一步"))),
        **{f"第一次使用 {name}": (lambda n=n: (langs("en", "fr"), go("/setup"), [click(tr("下一步")) for _ in range(n)], c.rest(300), langs())) for n, name in ((2, "書放在哪裡"), (3, "模型"), (4, "打開書時"))},
        "第一次使用 怎麼用": lambda: go("/setup"),
        "第一次使用 連到主機": lambda: (go("/setup"), c.pg.locator(".gr-choice").nth(1).click(), click(tr("下一步")), c.pg.get_by_label(tr("配對碼")).fill("123456"), click(tr("連上主機"))),
        "連不上主機": lambda: (hosted(), go("/host"), c.rest(400)),
        "書架 連到主機時看這台的": lambda: (hosted(), go("/here")),
        "設定 資料 連到主機": lambda: (hosted(), sets("data", "/here"), click(tr("搬到主機")), hosted(False)),
        "閱讀": reading,
        "閱讀 加入書籤": lambda: marked("dialog"),
        "閱讀 目錄": marked,
        "閱讀 書籤卡片": lambda: marked("card"),
        "閱讀 刪除書籤": lambda: marked("delete"),
        "閱讀 匯出書籤": lambda: marked("export"),
        "閱讀 整句的卡片": lambda: (reading(), LANG == "en" or sentence_card()),   # 母語是英文時，英文書沒有整句的卡片
        "閱讀 搜尋": lambda: search("the"),
        "閱讀 搜尋 找不到": lambda: search("zzyzx"),
        "練單字 書架": lambda: drill("shelf"),
        "練單字 要處理什麼": lambda: drill("sets"),
        "練單字 閱讀": lambda: drill(""),
        "練單字 單頁": lambda: drill("single"),
        "練單字 難度那顆": lambda: drill("level"),
        "選單 單頁看哪一種": lambda: tongues("rewrite") if c.pg.viewport_size["width"] >= 700 else reading(),
        "選單 左右放什麼": lambda: tongues("compare") if c.pg.viewport_size["width"] >= 900 else reading(),
        **{f"閱讀的設定 {name}": (lambda key=key: reading(key)) for name, key in PANEL.items()},
        "閱讀的設定 版面 對照": lambda: facing("gr_layout"),
        "閱讀的設定 文字 對照": lambda: facing("gr_text"),
        "閱讀的設定 版面 邊距": lambda: (reading("gr_layout"), [b.click() for b in c.pg.locator(".gr-side .gr-sides-pane:not([hidden]) .gr-seg").filter(visible=True).get_by_role("button", name=tr("留白固定"), exact=True).all()], c.rest(300)),
        "閱讀 難度那顆": lambda: (reading(), c.pg.mouse.move(400, 3), c.rest(300), c.pg.locator(".read-center .gr-pill:visible").first.click(), c.rest(300)),
        "閱讀的設定 匯出": lambda: (reading("gr_profile"), c.pg.locator(".cwfm-settings-panel").get_by_role("button", name=tr("匯出"), exact=True).click(), c.rest(200)),
        "閱讀的設定 匯入": lambda: (reading("gr_profile"), c.pg.locator("#set-bring").set_input_files(str(SETS)), c.rest(300)),
        "閱讀的設定 匯入過": lambda: (c.app.settings.update({"brought": {"at": time.time(), "name": "graded-reader-20261230.json"}}), reading("gr_profile"), c.rest(300), c.app.settings.reset(["brought"])),
        "設定 匯出設定": lambda: (key_once(), sets("data"), own_set("匯出"), c.rest(300)),
        "設定 備份金鑰": lambda: (key_once(), sets("data"), own_set("匯出"), c.rest(300), c.pg.locator(".gr-dialog[open]").last.get_by_role("button", name=tr("匯出"), exact=True).click(), c.rest(200)),
        "設定 匯入設定": lambda: (key_once(), sets("data"), c.pg.locator("#set-bring").set_input_files(str(whole_set())), c.rest(400), c.pg.locator(".gr-leaf[data-key=levels]").click(), c.pg.locator(".gr-leaf[data-key=daily]").hover()),
    }


# 兩列各自排：一列的按鈕後面多一個開關，跟別列的按鈕錯開（語言頁的難度選單真的發生過）
TWO = "() => { const pane = document.querySelector('.gr-dialog .gr-sides-pane:not([hidden])'), row = [...pane.querySelectorAll('.gr-row')].find((r) => r.lastElementChild.matches('.gr-btn') && r.checkVisibility()); row.append(pane.querySelector('.gr-sw').cloneNode(true)); }"
PACKS = pathlib.Path(tempfile.gettempdir()) / "some-packs.zip"
SETS = pathlib.Path(tempfile.gettempdir()) / "some-settings.json"  # 匯出的閱讀設定：有會變的、跟現在一樣的、看不懂的、缺字型的


def fill(c):
    kai = {"fontFamily": "My Kai", "fontSize": 165, "letterSpacing": 0.05, "lineSpacing": 2.1, "justify": False}
    SETS.write_text(json.dumps({"app": "graded-reader", "kind": "reading-settings", "format": 1, "profile": "iPad", "uploaded": ["My Kai"], "items": {
        "single_en": kai, "compare_zh": kai, "single": {"horizontalSizeMode": "content", "targetContentWidthPx": 640, "maxColumnCount": 2, "columnGapPx": 9999}, "compare": {"compare_dim": 0},
        "color": {"activeColorTheme": "sepia", "customTextColor": "#5b4636", "customBackgroundColor": "#f4ecd8"}, "keys": {"pagingKeys": {"prev": ["ArrowLeft", "Ctrl+Shift+k"], "next": [" ", "j"]}, "key_easier": "-"}}}), encoding="utf-8")
    PACKS.write_bytes(zipped({"a/pack.json": pack(by="Someone"), "b/pack.json": "{", "c/pack.json": pack(code="fr", tested="gemma-3-12b: good at B1, sometimes too literal at A2")}))
    if LANG:
        made = {"long": "eo", "widest": "la"}.get(LANG)
        if made:
            pretend_pack(c.tmp / "data/packs" / made, longer if LANG == "long" else widest(), made)
            c.app.packs.look()
        c.app.settings.update({"native": made or LANG})
        text.use(c.app.packs.words)
    fx.library(c.tmp / "lib")
    # 夠長才估得出原文難度：「全部書籍」要看得到刻度表（書架上的改成另一種以後，兩條反證沒有東西可以改壞）
    fx.epub(c.tmp / "lib/Jane Austen/Pride and Prejudice (1)/pp.epub", chapters=["He was not at all inclined to acknowledge the extraordinary impropriety of her behaviour. " * 80])
    c.app.settings.update({"library_path": str(c.tmp / "lib"), "prep": True})
    path = fx.rich_epub(c.tmp / "a.epub", unique=True)
    (c.tmp / "other").mkdir()  # 別的資料夾裡也有一份書架
    dbm.copy_db(c.app.db._con, c.tmp / "other/graded-reader.db")
    book = c.add(path)
    c.app.books.remove(c.add(fx.epub(c.tmp / "gone.epub", title="A rather long title for a book that was removed from the shelf")))
    for name, said in (("Bennet", "班奈特" if not LANG else "Bennet"), ("Elizabeth", ""), ("Fitzwilliam-Darcy of Pemberley", "" if LANG else "彭伯里莊園的費茲威廉・達西")):
        c.app.names._add(book, name, 1234 if said else 3)
        if said:
            c.app.names._write(book, name, c.app.books.pair(book).tag, said, True)
    c.app.names._add(book, "Chapter", 40)
    c.app.names.remove(book, "Chapter")
    # 不會真的連出去：沒有人在讀，也沒有按〔試一次〕
    one = c.app.sources.save({"name": GEMINI, "url": "https://api.example.com/v1", "model": "gemini-3.1-flash-lite-preview-long-name", "key": "sk-x", "price_in": 0.1, "price_out": 0.4, "cap": 5})
    for at, cost in ((time.time(), 0.0123), (time.time() - 60 * 86400, 1.5)):
        c.app.db.run("INSERT INTO usage(at,source_id,model,kind,book_id,words,tok_in,tok_out,exact,cost) VALUES(?,?,'m','B1',1,9000,23456,14567,1,?)", (at, one, cost))
    for k, w in enumerate(["river", "slowly", "acknowledged", "neighbourhood", "walked", "impatiently"]):
        c.app.words.add({"word": w, "book_id": book, "title": "A rather long title for a small book", "chapter": "Chapter 1", "sentence": f"He saw the {w} there, number {k}.", "cfi": "epubcfi(/6/2!/4/2)", "level": "B1"})
    return book


def look(c, name, dark, size, spoil=""):
    if dark and "閱讀" not in name:  # 閱讀頁跟著系統的深淺（run 裡設好了）
        c.js("() => document.querySelectorAll('.gr').forEach((e) => e.classList.add('gr-dark'))")
    if spoil:
        c.js(spoil)
    c.rest(150)
    if SHOTS and not spoil:
        c.pg.screenshot(path=str(SHOTS / f"{name}_{size}_{'深' if dark else '淺'}.png"))
    got = c.js(LOOK, [FREE, BARE])
    if not spoil:
        shown, hidden = c.js(CONTROLS)
        CAUGHT["seen"].update(shown)
        for x in hidden:
            CAUGHT["hidden"].setdefault(x, name)
    for _ in range(8 if "設定" in name else 1):  # 目錄、搜尋每一列都一樣，多看一頁就好
        if not c.js("() => { const e = [...document.querySelectorAll('.gr-side.cwfm-open :is(.gr-sides-room,.gr-found-list,.gr-toc),dialog[open] .gr-sides-room')].at(-1), was = e?.scrollTop; e?.scrollBy(0, e.clientHeight - 60); return !!e && e.scrollTop > was + 1; }"):  # 面板裡捲得到的也要看過
            break
        got += [x for x in c.js(LOOK, [FREE, BARE]) if x.startswith("被蓋住") and x not in got]
    return got + (c.js(WIDE) if LANG and LANG != "widest" and not spoil else [])  # widest 裡有日文，漏包的字由 long 看


class Watch:
    """瀏覽器偶爾會整個不動（量畫面的那一行沒有時限，會等到整關被砍掉）。
    GitHub Actions 上卡住的那三次不是瀏覽器：小程式用資料庫沒握著鎖，整個行程都停住，連這裡也不會動，只有 faulthandler 印得出來（test_people.py 的 crowded）。
    一頁太久沒好就印出瀏覽器每個行程的樣子、把它關掉，換一個新的重看這一頁；同一頁兩次都這樣才算沒過。"""
    LONG_S = 90   # 平常一頁 1～4 秒

    def __init__(self, c):
        self.c, self.at, self.cut = c, time.time(), False
        threading.Thread(target=self._loop, daemon=True).start()

    def beat(self):
        self.at, self.cut = time.time(), False

    def _loop(self):
        while True:
            time.sleep(1)
            if not self.cut and time.time() - self.at > self.LONG_S:
                self.cut = True
                self._kill()

    @staticmethod
    def _kill():
        rows = [r.split(None, 4) for r in subprocess.run(["ps", "-eo", "pid,ppid,stat,pcpu,args"], capture_output=True, text=True, encoding="utf-8").stdout.splitlines()[1:]]
        mine = {str(os.getpid())}
        for _ in range(6):
            mine |= {r[0] for r in rows if r[1] in mine}
        for pid, _, stat, cpu, args in [r for r in rows if r[0] in mine and "chrom" in r[4] and "driver/node" not in r[4]]:   # 只關這支自己開的
            kind = args.split("--type=")[1].split()[0] if "--type=" in args else "browser"
            print(f"     瀏覽器不動了：{pid} {kind} {stat} {cpu}%", flush=True)
            try:
                os.kill(int(pid), signal.SIGKILL)
            except ProcessLookupError:
                pass

    def again(self, go):
        """做一頁；瀏覽器不動被關掉的話，換一個新的再做一次。"""
        for turn in range(2):
            self.beat()
            try:
                return go()
            except Exception:
                if not self.cut or turn:
                    raise
                size = self.size
                self.c.browse()
                self.c.pg.set_viewport_size(size)
                self.c.pg.emulate_media(color_scheme=self.scheme)


# 從頭到尾都藏著、沒有一頁量過的控制項：在這裡寫理由，沒有理由就要在 pages() 多開一頁把它叫出來
UNSEEN = {
    "/ button.gr-rung": "一條有幾格由那本書決定，用不到的格子收起來；用得到的樣子在「書架」那幾頁",
    "/ button「#：看其他資訊」": "只有手指操作的裝置才出現，test_peek.py 用觸控的視窗看",
    "/ button「下載」": "模型檔與 llama.cpp 都有了就收起來；測試用的假模型一直都在，還沒有的樣子由 test_setup.py 看",
    "/read button.gr-btn.gr-btn-fit": "一句沒做好時，那一句旁邊跳出來的提示，test_flow.py 看",
    "/read button「重試」": "這一頁有一句沒做好才出現，test_flow.py 看",
    "/read input.cwfm-progress-wrap": "閱讀器自己的滑桿，一直藏著：看得到的是刻度尺那一支",
    "/setup #s-download": "同上面的〔下載〕：測試用的假模型一直都在",
    "/setup button「下載」": "同上",
    "/read #set-open": "匯入時檔案裡有鎖起來的金鑰才問密碼；同一個視窗在書架那邊看過（設定 匯入設定）",
    "/read button「前往下一個位置」": "閱讀器自己的：跳到註腳再回來才出現",
    "/read button「返回上一個位置」": "閱讀器自己的：跟上面同一塊",
    "/read button「收起（紀錄保留，工具列上也能用）」": "閱讀器自己的：跟上面同一塊",
}


def unseen(parts):
    """「單頁看改寫時的難度」歪著給了使用者：規則抓得到，是那個樣子從來沒有被打開過。所以沒量過的也要說出來。parts＝每一種寬度的 [看得見的, 藏著的]。"""
    seen = set().union(*(a for a, _ in parts))
    left = {k: v for _, b in reversed(parts) for k, v in b.items() if k not in seen}
    check("每一個控制項都至少量過一次", not left.keys() - UNSEEN.keys(), [f"{k}（藏在：{v}）" for k, v in sorted(left.items()) if k not in UNSEEN])
    check("寫了理由的真的還藏著", not UNSEEN.keys() - left.keys(), sorted(UNSEEN.keys() - left.keys()))


def run(c):
    # 填了金鑰就會去問有哪些模型：不真的連出去
    srv.models = lambda base, key: [f"{n}-{k}" for n in ("claude-opus", "claude-sonnet", "gemini-flash-lite-preview-with-a-long-name") for k in range(1, 30)] + ["text-embedding-3"]
    book, watch = fill(c), Watch(c)
    opens = {k: v for k, v in pages(c, book).items() if not ONLY or any(k.startswith(x) for x in ONLY.split("|"))}
    for size, (w, h) in SIZES.items():
        if SIZE and size != SIZE:
            continue
        watch.size = {"width": w, "height": h}
        c.pg.set_viewport_size(watch.size)
        for name, go in opens.items():
            for dark in (False,) if LANG or os.environ.get("LIGHT") else (False, True):
                label = f"{name}（{size}、{'深' if dark else '淺'}）"
                watch.scheme = "dark" if dark else "light"
                c.pg.emulate_media(color_scheme=watch.scheme)
                try:
                    got = watch.again(lambda: (go(), look(c, name, dark, size))[1])
                except Exception as e:  # noqa: BLE001 — 一頁打不開，其他頁照看
                    got = [f"打不開：{str(e)[:200]}"]
                check(label, not got, got)
                if got and SHOTS:  # 上面那一行太長會截斷，全部的留在這裡
                    with open(SHOTS / f"{size}.jsonl", "a", encoding="utf-8") as f:
                        f.write(json.dumps([label, got], ensure_ascii=False) + "\n")
    if not SIZE and not ONLY:
        unseen([[CAUGHT["seen"], CAUGHT["hidden"]]])
    if os.environ.get("SEEN"):
        pathlib.Path(os.environ["SEEN"], f"{SIZE or '全部'}.json").write_text(json.dumps([sorted(CAUGHT["seen"]), CAUGHT["hidden"]], ensure_ascii=False), encoding="utf-8")
    if "--mutants" not in sys.argv:
        return
    c.pg.set_viewport_size({"width": 1280, "height": 860})
    # 後面三個是使用者或自己真的看過的樣子
    SORT = """() => { const s = document.querySelector('.s-order'), g = document.createElement('div'); g.className = 'gr-seg gr-full'; g.style.gridColumn = '-3/-1';
      for (const t of ['最近', '書名', '作者']) { const b = document.createElement('button'); b.textContent = t; g.append(b); } g.firstChild.className = 'gr-raised'; g.firstChild.setAttribute('aria-pressed', 'true');
      document.querySelector('.s-find').style.gridColumn = '1/-4'; document.querySelector('.s-lang').style.gridColumn = '-4'; s.replaceWith(g); }"""  # 使用者看出來的：外框切齊，裡面三格跟上面四顆按鈕對不起來，又比旁邊的高
    for name, rule, spoil in [
        ("單詞本", None, "() => {}"),
        (f"閱讀的設定 {next(n for n in PANEL if '改寫' in n)}", "說明太貼近", "() => document.querySelectorAll('.gr-side .gr-row+.gr-sm').forEach((e) => { e.style.marginTop = '0'; })"),
        ("設定", "兩個按鈕太近", "() => document.querySelectorAll('.gr-dialog .gr-row').forEach((e) => { e.style.marginTop = '0'; e.style.marginBottom = '0'; })"),
        ("單詞本", "上緣被蓋住", "() => document.querySelectorAll('.gr-box').forEach((e) => { e.style.marginTop = '0'; })"),
        ("設定 一般", "格子太滿", "() => { [...document.querySelectorAll('.gr-dialog .gr-seg button')].find((b) => b.checkVisibility()).textContent = '跟著正在讀的那一本'; }"),
        ("設定 一般", "同一組字數差太多", "() => { [...document.querySelectorAll('.gr-dialog .gr-seg button')].find((b) => b.checkVisibility()).textContent = '跟著正在讀的那一本'; }"),
        ("設定", "按鈕太滿", "() => { document.querySelector('.gr-dialog .gr-sides-pane:not([hidden]) .gr-btn:not(.gr-btn2)').textContent = '複製這份紀錄'; }"),
        ("設定", "右緣沒對齊", "() => { document.querySelector('.gr-dialog .gr-sides-pane:not([hidden]) .gr-sw').style.marginRight = '12px'; }"),
        ("書架", "上下沒對齊", "() => document.querySelectorAll('.gr-ready .gr-trio').forEach((e) => { e.style.position = 'relative'; e.style.top = '6px'; })"),
        ("書架", "上下沒對齊", "() => document.querySelectorAll('.gr-facts .s-grade>:first-child').forEach((e) => { e.style.alignSelf = 'flex-end'; })"),
        ("書架", "名稱與內容沒對齊", "() => document.querySelectorAll('.gr-facts').forEach((f) => { const e = f.querySelector('.gr-scale'); if (!e) return; const x = f.firstElementChild.cloneNode(true); x.children[1].style.marginLeft = '9px'; f.append(x); })"),
        ("書架", "上下兩塊沒對齊", "() => document.querySelectorAll('.gr-tile.s-grade').forEach((e) => { e.style.paddingLeft = '0'; })"),
        ("書架", "離上面的字太近", "() => document.querySelectorAll('.gr-book .gr-tile').forEach((e) => { e.style.marginTop = '4px'; })"),
        ("書架", "淺底沒有邊", "() => document.querySelectorAll('.gr-tile').forEach((e) => { e.style.boxShadow = 'none'; })"),
        ("書架 浮出的卡片", None, "() => {}"),
        ("書架 浮出的卡片", "上下兩塊沒對齊", "() => { document.querySelector('.gr-peek:not([hidden]) .s-grade .gr-lang').style.paddingLeft = '6px'; }"),
        ("書架 浮出的卡片", "箭頭沒有指著封面", "() => { document.querySelector('.gr-peek:not([hidden])>i').style.top = '340px'; }"),
        ("書架 浮出的卡片", "浮出的卡片超出畫面", "() => { document.querySelector('.gr-peek:not([hidden])').style.top = '-400px'; }"),
        ("書架 浮出的卡片", "浮出的卡片離書不對", "() => { document.querySelector('.gr-peek:not([hidden])').style.marginLeft = '-12px'; }"),
        ("單詞本", "字被切掉", "() => { const e = document.querySelector('.w-word'); e.style.textOverflow = 'clip'; e.style.width = '20px'; }"),
        ("書架", "不在書架的格線上", "() => { document.querySelector('.s-lang').style.width = '120px'; }"),
        ("書架", "選項裡面沒對齊", SORT),
        ("書架", "並排的不一樣高", SORT),
        ("設定 語言", "沒有對齊", "() => { const e = document.querySelector('#s-pack').parentElement.querySelector('.gr-btn'); e.style.position = 'relative'; e.style.left = '5px'; document.querySelector('#s-make').style.marginLeft = '9px'; document.querySelector('#s-make').style.marginRight = '9px'; }"),
        ("設定", "沒有對齊", TWO),
        ("設定", "上下錯開", TWO),
        ("單詞本", "字比格子寬", "() => document.querySelectorAll('.gr-level').forEach((e) => { e.style.width = '60px'; })"),
        ("設定 備份金鑰", "幾格寬沒有作用", "() => document.querySelectorAll('.gr-field>.gr-w3').forEach((e) => { e.style.width = '190px'; })"),   # Actions 上瀏覽器自己決定的寬度；本機的字型剛好是 234，看不出來
        # 閱讀器原本的控制項：以前不在名單裡，歪了也說「全部通過」
        ("閱讀的設定 文字", "輸入框跟別的不一樣", "() => document.querySelectorAll('.gr-side input.gr-input').forEach((e) => { e.style.border = '1px solid'; })"),
        ("閱讀的設定 文字", "拉霸和數字框沒有各佔一半", "() => document.querySelectorAll('.gr-slide>.gr-step').forEach((e) => { e.style.width = '130px'; })"),
        ("閱讀的設定 快速鍵", "上下錯開", "() => document.querySelectorAll('.gr-tags').forEach((e) => { e.style.display = 'flex'; })"),
        ("閱讀 目錄", "沒有對齊", "() => { const e = document.querySelector('.gr-toc-picks'); e.style.display = 'flex'; e.style.gap = '4px'; }"),
        ("閱讀 書籤卡片", "沒有對齊", "() => { document.querySelector('.cwfm-bm-card .gr-acts').style.paddingLeft = '54px'; }"),
        ("設定 語言", "說明縮進去", "() => document.querySelectorAll('.gr-item .gr-sm').forEach((e) => { e.style.paddingLeft = '27px'; })"),
        ("設定 語言", "國旗沒有跟名稱對齊", "() => document.querySelectorAll('.gr-flag').forEach((e) => { e.style.marginTop = '0'; })"),
        ("書架", "整頁可以左右捲", "() => { document.querySelector('main').style.minWidth = '1400px'; }"),
        ("設定", "字色跟主題相反", "() => { document.querySelector('.gr-dialog').style.color = document.body.classList.contains('gr-dark') ? '#000' : '#fff'; }"),
        ("單詞本 匯出", "選中的不立體", "() => document.querySelectorAll('.gr-picks>.gr-btn').forEach((e) => { e.style.boxShadow = 'none'; })"),
        ("閱讀的設定 文字", "沒選的不是平的", "() => document.querySelectorAll('.gr-side .gr-set').forEach((e) => { e.style.boxShadow = '0 0 0 1px red'; })"),
        ("閱讀 書籤卡片", "字不在按鈕中間", "() => { const e = document.querySelector('.cwfm-bm-card .gr-end'); e.style.flex = '1 1 0'; e.style.display = 'flex'; e.style.justifyContent = 'flex-end'; }"),
        ("單詞本", "沒有用元件", "() => { const b = document.createElement('button'); b.textContent = '按我'; b.className = 'w-new'; document.querySelector('main').append(b); }"),
        ("單詞本", "字疊在按鈕上", "() => { document.querySelector('.w-total').style.gridArea = '1/7'; }"),
        ("單詞本", "被蓋住點不到", "() => { const e = document.createElement('div'); e.style.cssText = 'position:fixed;inset:0;z-index:99'; document.body.append(e); }"),
    ]:
        if ONLY and name not in opens:   # 只看幾頁時，別頁的反證跳過
            continue
        watch.size = {"width": 1280, "height": 860}
        got = watch.again(lambda: (opens[name](), look(c, name, False, "", spoil))[1])
        hit = any(g.startswith(rule) for g in got) if rule else not got
        check(f"反證 {'抓到' if hit else '沒抓到'} {rule or '什麼都沒改壞'}", hit, got[:3])


if __name__ == "__main__":
    if "--unseen" in sys.argv:   # pages_all.sh：三種寬度各自跑完，合起來才知道哪些從來沒量過
        unseen([json.loads(f.read_text(encoding="utf-8")) for f in sorted(pathlib.Path(sys.argv[sys.argv.index("--unseen") + 1]).glob("*.json"))])
        sys.exit(bool(BAD))
    faulthandler.dump_traceback_later(20 * 60, exit=True)   # 平常最多 14 分鐘。卡住時印出每條執行緒停在哪一行，不要等到整關被砍掉什麼都沒有
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as t:
        c = Case(pw, "chromium", pathlib.Path(t))
        try:
            run(c)
            errs = [e for e in c.errs if "/api/calibre/" not in e and "/api/host/" not in e and "/api/sources/models" not in e]  # 測試沒有書庫、沒有真的主機，金鑰也是故意不對的
            check("沒有錯誤訊息", not errs, errs[:4])
        finally:
            c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
