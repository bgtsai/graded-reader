"""對照模式：左右同一批句子、對齊、不切句、翻頁不漏不重複、位置、點字兩邊標記、視窗太窄。
python3 tests/test_compare.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段|程式片段" 只跑幾個）]。先跑 build/make_reader.py 與 build/make_dict.py。"""
import base64
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
from PIL import Image  # noqa: E402
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

from test_teller import until
import fixtures as fx  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

MORE = """async () => {
  T.words = await import('/web/reader/words.js');
  const C = window.C = F.cmp;
  C.rowsNow = () => [...C.page.querySelectorAll('gr-row')];
  // 這一頁：每一列左右各有哪些句子、上緣差多少、有沒有超出
  window.look = () => {
    const box = C.page.getBoundingClientRect(), bottom = C.top + C.height;
    return C.rowsNow().map((r) => {
      const [a, b] = r.children, sent = (c) => [...c.querySelectorAll('gr-s')].map((s) => C.who.get(s).n), first = (c) => { const e = c.querySelector('p,h1,table,div,li,blockquote') ?? c.firstElementChild; return (e.getClientRects()[0] ?? c.querySelector('gr-s,gr-wait').getClientRects()[0]) };
      return { b: C.who.get(a).b, i: C.who.get(a).i ?? null, left: sent(a), right: sent(b), wait: !!r.querySelector('gr-wait'), dy: Math.abs(first(a).top - first(b).top),
        over: r.getBoundingClientRect().bottom > bottom + 1, sides: [a.dataset.side, b.dataset.side], text: [a.textContent.trim(), b.textContent.trim()] };
    });
  };
  // 從頭到尾每一句一個代號
  window.units = () => C.blocks.flatMap((x, b) => Array.from({ length: C.count(b) }, (_, n) => b + ':' + n));
  window.mine = () => { const out = []; for (let { b, n } = C.start; b < C.end.b || (b === C.end.b && n < C.end.n);) { out.push(b + ':' + n); if (++n >= C.count(b)) { b++; n = 0; } } return out; };
  // 畫面上真的有的（不是算出來的）
  window.drawn = () => look().flatMap((r) => (r.i === null || r.wait && !r.right.length ? [r.b + ':0'] : r.right.map((n) => r.b + ':' + n)));
}"""


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    c.app.settings.update({"mode": "compare"})
    try:
        steps(c)
        cap(c)
        touch(c)
        arrow(c)
        c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def opened(c, book):
    c.last = book
    c.open(book)
    c.js(MORE)
    c.until("C.start || F.mode !== 'compare'", 5)
    c.rest(200)


def still(c):
    """等對照頁定下來：量到的框跟排版用的一樣、字型到了、沒有等著重排的，連續 0.3 秒都沒變。電腦忙的時候固定等 0.5 秒不夠。"""
    now, since, end = None, time.time(), time.time() + 10
    while time.time() < end:
        got = c.js("() => !C.on || !C.start || C.waiting || C.measure().key !== C.geometry || C.doc.fonts.status !== 'loaded' ? null : JSON.stringify([C.geometry, C.start, C.end, C.page.scrollHeight, C.frame.getBoundingClientRect(), innerWidth, innerHeight, drawn()])")
        if got is None or got != now:
            now, since = got, time.time()
        elif time.time() - since > .3:
            return
        c.rest(50)


def click_at(c, side, i, n, k=0):
    """點對照頁上第 i 段第 n 句的第 k 個字。"""
    x, y = c.js("""([side, i, n, k]) => { const s = C.find2({ i, n }).find((x) => x.side === side).el, r = C.doc.createRange(), w = C.doc.createTreeWalker(s, 4), all = [];
      for (let t = w.nextNode(); t; t = w.nextNode()) for (const m of t.data.matchAll(/[A-Za-z]{3,}/g)) all.push([t, m.index, m[0].length]);
      const [t, a, l] = all[k]; r.setStart(t, a); r.setEnd(t, a + l); const b = r.getClientRects()[0], f = C.frame.getBoundingClientRect(); return [b.left + f.left + b.width / 2, b.top + f.top + b.height / 2] }""", [side, i, n, k])
    c.pg.mouse.click(x, y)


def sound(c, label):
    rows = c.js("look()")
    tall = c.js("C.page.dataset.tall !== undefined")
    c.ok(f"{label}：兩邊同一批句子", all(r["wait"] or r["left"] == r["right"] for r in rows), rows[:3])
    c.ok(f"{label}：每段開頭對齊", all(r["dy"] <= 1.5 for r in rows), [r["dy"] for r in rows])
    c.ok(f"{label}：沒有超出頁尾", tall or not any(r["over"] for r in rows), rows[-1])
    c.ok(f"{label}：畫的跟算的一樣", c.js("drawn().join()") == c.js("mine().join()"), (c.js("drawn()"), c.js("mine()")))


def steps(c):
    js, ok, pg = c.js, c.ok, c.pg
    book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True))
    c.ctl(load_s=7, delay=0.1)
    c.app.engine.start()
    opened(c, book)

    # ---- 還沒改寫好 ----
    ok("一打開就是對照", js("F.mode === 'compare' && C.on && !!C.start"), js("[F.mode, C.on, C.start]"))
    rows = js("look()")
    ok("改寫那邊留白、原文照常", all(r["wait"] for r in rows if r["i"] is not None and r["b"]) and "Chapter 1" in rows[0]["text"][0] and len(rows) > 2, ([r["b"] for r in rows], js("[C.top, C.height, C.geometry, C.page.querySelector('img')?.outerHTML]")))
    ok("留白寫模型的狀態", "模型" in js("C.waits[0].textContent"), js("C.waits[0].textContent"))
    c.shot("1_loading")
    ok("模型好了寫改寫中", c.until("C.waits[0]?.textContent === '改寫中' && ringNow() === 'busy'", 15), js("[C.waits[0]?.textContent, ringNow()]"))
    c.shot("2_busy")
    sound(c, "改寫中")
    before = js("drawn().join()")
    c.ctl(delay=0.005)
    ok("好了亮綠圈", c.until("S().green", 20) and js("ringNow()") == "ok", js("S()"))
    ok("好了也不會自己換", js("C.waits.length > 0 && drawn().join()") == before)
    c.rest(700)
    start = js("C.start")
    target = js("() => { const s = C.spans.filter((x) => x.side === 'original')[3]; return [s.i, s.n] }")
    click_at(c, "original", *target)
    c.rest(100)
    ok("點一下左右一起排好、頁首不動", js("C.waits.length") == 0 and js("C.start") == start and js("look().some((r) => r.text[0].startsWith('B1~'))"), js("look()")[:2])
    ok("點到的那句兩邊都標", js("C.doc.querySelectorAll('.gr-mark').length") == 2, js("C.doc.querySelectorAll('.gr-mark').length"))
    ok("標記連斜體字一起", js("[...C.doc.querySelectorAll('.gr-mark *')].every((e) => getComputedStyle(e).backgroundColor === 'rgba(0, 0, 0, 0)')"))
    ok("圖片跟書裡一樣大", js("(() => { const a = T.doc().querySelector('img'), l = [...C.page.querySelectorAll('img')]; return l.length === 2 && l.every((x) => x.offsetWidth === a.offsetWidth && x.offsetHeight === a.offsetHeight) })()"))
    # 圖片晚到（放進去的當下就量，一定還沒載好）也要先佔好一樣大的位子，不然載好那一刻整頁往下推。平常測試裡圖片一放就好，看不出來
    late = js("""async (url) => { const box = (x) => [x.offsetWidth, x.offsetHeight], a = box(T.doc().querySelector('img')), l = [...C.page.querySelectorAll('img')];
      // 換掉 src 沒有用：新的載好之前，瀏覽器會繼續用舊的那張排。要放一張全新的
      const late = l.map((x) => { const n = C.doc.createElement('img'); for (const t of x.attributes) if (t.name !== 'src') n.setAttribute(t.name, t.value); n.src = url; x.replaceWith(n); return n; });
      const got = late.map((x) => [x.complete, ...box(x)]); late.forEach((x, k) => x.replaceWith(l[k])); return { a, got }; }""", c.base + "/ui/touch.png?late")
    ok("圖片還沒載好就先佔好一樣大的位子", len(late["got"]) == 2 and all(not g[0] and g[1:] == late["a"] for g in late["got"]), late)
    sound(c, "改寫好")
    c.shot("3_both")
    ok("下面那本書沒有動過", js("T.doc().querySelectorAll('gr-p').length") == 0)

    # ---- 點字 ----
    c.rest(900)
    click_at(c, "original", *target, 1)
    c.rest(500)
    got = js("""() => { const w = [...C.doc.querySelectorAll('gr-w')].map((e) => { const r = e.getBoundingClientRect(), x = T.words.wordAt({ target: C.doc.body, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 });
        return [C.who.get(x.range.startContainer.parentElement.closest('gr-s')).side, x.word]; });
      return { s: [...C.doc.querySelectorAll('.gr-lit')].map((e) => C.who.get(e).side).sort(), w } }""")
    ok("點字：句子兩邊都標、字兩邊都標", (got["s"] == ["original", "simple"] and len(got["w"]) >= 2 and len({x[1].lower() for x in got["w"]}) == 1 and {x[0] for x in got["w"]} == {"original", "simple"}), got)
    ok("單字卡片出來、不蓋住那一句", js("""([i, n]) => { const k = document.querySelector('.read-card:not([hidden])')?.getBoundingClientRect(), f = C.frame.getBoundingClientRect(), s = C.find2({ i, n }).find((x) => x.side === 'original').el;
      return !!k && ![...s.getClientRects()].some((r) => r.bottom + f.top > k.top + 1 && r.top + f.top < k.bottom - 1 && r.right > k.left && r.left < k.right) }""", target))
    c.shot("4_word")
    word = c.app.db.all("SELECT * FROM click ORDER BY id DESC LIMIT 1")
    cfi = word and word[0]["cfi"]
    ok("單詞本記到原文的位置", cfi and js("([cfi, t]) => { const h = F.sentenceOf(...(() => { const r = T.v.resolveCFI(cfi).anchor(T.doc()); return [r.startContainer, r.startOffset] })()); return h && h.i === t[0] && h.n === t[1] }", [cfi, target]), cfi)
    pages = js("(async () => { const a = []; for (let k = 0; k < 3; k++) { C.again(); await new Promise((r) => setTimeout(r, 60)); a.push(JSON.stringify(C.end)); } return a })()")
    ok("重新排幾次頁界都一樣", len(set(pages)) == 1, pages)
    pg.keyboard.press("Escape")
    ok("Esc 關卡片（焦點在對照頁裡）", pg.locator(".read-card:visible").count() == 0)

    # ---- 一路翻到底再翻回來 ----
    c.until("F.progress?.ahead >= 6", 25)
    js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.rest(400)
    units, seen, pages = js("units()"), [], []
    ok("從章首開始", js("C.start") == {"b": 0, "n": 0}, js("C.start"))
    bad = []
    for _ in range(60):
        here = js("drawn()")
        rows = js("look()")
        if any(not r["wait"] and r["left"] != r["right"] or r["dy"] > 1.5 or r["over"] for r in rows):
            bad.append(rows)
        seen += here
        pages.append(here)
        js("T.v.next()")
        c.until(f"!C.start || F.ch.index !== 0 || drawn()[0] !== {here[0]!r}", 3)
        if js("F.ch.index") != 0:
            break
    ok("一路翻到底：不漏、不重複、照順序", seen == units, ([u for u in units if u not in seen][:5], len(seen), len(units)))
    ok("每一頁都對齊、沒超出", not bad, bad[:1])
    ok("翻了好幾頁", len(pages) > 4, len(pages))
    c.until("C.start", 5)
    ok("接到下一章的開頭", js("F.ch.index") == 1 and js("C.start") == {"b": 0, "n": 0}, js("[F.ch.index, C.start]"))
    js("T.v.prev()")
    ok("往回翻到上一章的最後", c.until("F.ch.index === 0 && C.start", 5) and js("drawn().at(-1)") == units[-1], js("drawn()"))
    back = [js("drawn()")]
    for _ in range(60):
        if js("!C.start.b && !C.start.n"):
            break
        js("T.v.prev()")
        c.rest(30)
        back.append(js("drawn()"))
    holes = [(b[-1], a[0]) for a, b in zip(back, back[1:]) if units.index(b[-1]) < units.index(a[0]) - 1]
    ok("倒著翻回章首，中間沒有漏", back[-1][0] == units[0] and not holes, holes[:3])
    waste = [i for i, (a, b) in enumerate(zip(back, back[1:])) if units.index(b[-1]) != units.index(a[0]) - 1]
    ok("倒著排也剛好接上（只有章首那頁可以重疊）", all(i == len(back) - 2 for i in waste), waste)
    js("T.v.next()")
    c.rest(60)
    a = js("drawn()")
    js("T.v.next()")
    c.rest(60)
    js("T.v.prev()")
    c.rest(60)
    ok("剛走過的頁往回翻，頁界一樣", js("drawn()") == a, (a, js("drawn()")))

    # ---- 操作 ----
    f = js("(() => { const b = C.frame.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2] })()")
    pg.mouse.move(*f)
    at = js("drawn()[0]")
    pg.mouse.wheel(0, 100)
    ok("滾輪翻頁", c.until(f"drawn()[0] !== {at!r}", 2))
    c.rest(300)
    pg.mouse.click(f[0], f[1])  # 焦點進到對照頁裡
    c.rest(400)
    pg.keyboard.press("Escape")
    at = js("drawn()[0]")
    pg.keyboard.press("ArrowRight")
    ok("焦點在對照頁裡，方向鍵翻頁", c.until(f"drawn()[0] !== {at!r}", 2))
    c.rest(300)

    # ---- 位置 ----
    first = js("[C.start, C.blocks[C.start.b].i]")
    hit = {"i": first[1], "n": first[0]["n"]}
    ok("書籤指的是這一頁的第一句", js("F.sentenceAtStart()") == hit, (hit, js("F.sentenceAtStart()")))
    c.rest(500)
    opened(c, book)
    ok("重開在同一句", js("C.start") == first[0], (first, js("C.start")))
    c.until("F.pages[0].every((i) => !F.wanted(i) || F.fine(i))", 5)
    for _ in range(3):  # 離開進來的地方，下面那本書還停在原處
        js("T.v.next()")
        c.rest(150)
    first = js("[C.start, C.blocks[C.start.b].i]")
    hit = {"i": first[1], "n": first[0]["n"]}
    pg.keyboard.press("\\")
    c.rest(400)
    seen_now = "(([i, n]) => { const s = T.Q.spansOf(F.ch.els[i])?.[n], p = F.ch.els[i], b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect(); let rects; if (s) rects = [...s.getClientRects()]; else { const q = T.P.pointAt(p, F.ch.paras[i].sentences[n][0]), r = T.doc().createRange(); r.setStart(q.node, q.offset); r.setEnd(q.node, q.offset + 1); rects = [...r.getClientRects()]; } return rects.some((c) => c.left + f.left >= b.left - 1 && c.left + f.left < b.right) })(%s)"
    ok("快速鍵關掉對照：回到改寫、那一句還在畫面上", js("F.mode === 'rewrite' && !C.on && getComputedStyle(T.v).visibility === 'visible'") and js(seen_now % [hit["i"], hit["n"]]) and js("levels()").startswith("B1"), (js("F.mode"), js("levels()"), js("T.page()")[:80]))
    at = js("F.sentenceAtStart()")
    pg.keyboard.press("\\")
    c.rest(300)
    ok("再按一次回到對照、同一句開頭", js("C.on") and js("[C.blocks[C.start.b].i, C.start.n]") == [at["i"], at["n"]], (at, js("C.start")))
    c.button("原文")
    ok("切到原文：同一句、沒有改寫", js("F.mode") == "original" and js("T.doc().querySelectorAll('gr-p').length") == 0 and js(seen_now % [at["i"], at["n"]]), js("T.page()")[:80])
    c.button("對照")
    ok("從原文切回來", js("C.on && C.start") and js("[C.blocks[C.start.b].i, C.start.n]") == [at["i"], at["n"]], (at, js("C.start")))
    was = js("[T.v.lastLocation.fraction, F.pageStart()]")
    js("T.r.render()")
    c.rest(200)
    ok("下面那本書自己重排，進度不受影響", js("[T.v.lastLocation.fraction, F.pageStart()]") == was, (was, js("[T.v.lastLocation.fraction, F.pageStart()]")))
    js("T.v.goTo('OEBPS/text/c2.xhtml#mark3')")
    ok("目錄跳到章中間", c.until("F.ch.index === 1 && C.start && C.blocks[C.start.b].el.contains(T.doc().getElementById('mark3'))", 6), js("C.start"))
    js("T.v.goToFraction(0.5)")
    c.rest(500)
    ok("進度條跳到中間", js("F.ch.index") == 1 and 0.3 < js("T.v.lastLocation.fraction") < 0.7, js("T.v.lastLocation.fraction"))

    # ---- 換難度、對調、視窗大小 ----
    c.until("S().green || S().kind === 'ok'", 20)
    pg.keyboard.press("Enter")
    c.rest()
    c.ctl(delay=0.03)
    pg.keyboard.press("]")
    pg.keyboard.press("]")  # B2 已經預先改寫好了，要跳到還沒有的那一級
    c.rest(700)
    ok("換難度：還沒好時照樣看舊的", js("look().some((r) => r.text[0].startsWith('B1~'))") and "先顯示 B1" in js("S().text"), js("S()"))
    js("C.again()")
    c.rest(100)
    ok("重新排版也還是舊的那一級", js("look().some((r) => r.text[0].startsWith('B1~'))"), js("look()")[:2])
    c.ctl(delay=0.003)
    c.until("S().green", 20)
    pg.keyboard.press("Enter")
    ok("Enter 換成新的一級", js("look()[0].text[0].startsWith('C1~')"), (js("S()"), js("F.progress"), js("F.pages.slice(0, 3)"), js("look()[0].text[0]")[:60]))
    for _ in range(3):  # 新的比較短，頁尾可能多放進一段還沒好的，那一段再等一次
        if js("!look().some((r) => r.text[0].startsWith('B1~'))"):
            break
        c.until("S().green", 10)
        pg.keyboard.press("Enter")
    ok("整頁都換了", js("!look().some((r) => r.text[0].startsWith('B1~'))"), js("look()")[-1:])
    sound(c, "換難度後")
    at = js("C.start")
    # 工具列：模式在正中間、換模式不會動；左右兩邊各一顆，中間對調
    def bar(width=None):
        if width:
            pg.set_viewport_size({"width": width, "height": 800})
            c.rest(400)
        pg.mouse.move(300, 300)
        pg.mouse.move(400, 3)
        c.rest(350)
        return js("""() => { const m = document.querySelector('.read-center'), on = (e) => !!e.offsetWidth, p = m.querySelector('.read-pages'), l = m.querySelector('.read-level'), box = (e) => e.getBoundingClientRect(), mine = [...m.children].filter(on), mid = (e) => (box(e).left + box(e).right) / 2;
          const others = [...document.querySelector('.cwfm-toolbar-top').children].filter((e) => e !== m && on(e) && !e.className.includes?.('spacer'));
          const hit = mine.some((x) => [...mine, ...others].some((e) => e !== x && box(e).right > box(x).left - 4 && box(e).left < box(x).right + 4));
          return { seg: box(m.querySelector('.gr-seg')).left, mid: mid(p) - innerWidth / 2, pages: on(p) ? [...p.querySelectorAll('.gr-btn')].filter(on).map((b) => b.textContent) : null, hit, level: on(l) ? mid(l) / innerWidth : null, steps: on(l.firstChild) } }""")
    got = bar()
    ok("工具列正中間寫出左右各是什麼，難度在改寫那一頁上方", got["pages"] == ["改寫", "原文"] and abs(got["mid"]) <= 1 and got["level"] < .5 and got["steps"] and not got["hit"], got)
    pg.get_by_role("button", name="右邊：原文").click()
    c.rest(150)
    menu = pg.locator(".read-menu")
    ok("按右邊：一種語言一列，原文是英文那一列的第一格；另一邊的寫會對調", menu.is_visible() and menu.locator(".gr-menu-item").all_inner_texts() == ["English", "中文", "English 單字練習"] and menu.locator(".gr-menu-item[aria-checked=true]").inner_text() == "English" and menu.locator(".gr-seg").first.locator("button").all_inner_texts() == ["原文", "A2", "B1", "B2", "C1"] and menu.locator("[aria-pressed=true]").inner_text() == "原文" and menu.locator("[title=兩邊對調]").inner_text() == js("F.level"), menu.inner_text())
    ok("選單在那顆按鈕下面", js("(() => { const m = document.querySelector('.read-menu').getBoundingClientRect(), b = document.querySelector('.read-pages [data-side=right]').getBoundingClientRect(); return Math.abs((m.left + m.right) / 2 - (b.left + b.right) / 2) < 2 && m.top > b.bottom })()"))
    c.shot("7_menu")
    pg.keyboard.press("Escape")
    ok("Esc 關掉選單，頁沒有動", not menu.is_visible() and js("C.start") == at)
    pg.get_by_role("button", name="右邊：原文").click()
    menu.locator(".read-line").first.get_by_role("button", name=js("F.level"), exact=True).click()
    c.rest(200)
    was, got = got, bar()
    ok("改寫換到右頁：難度跟到右邊，模式不動", got["level"] > .6 and got["seg"] == was["seg"] and got["steps"], (was, got))
    ok("選了另一邊的：兩邊對調", js("look()[0].sides") == ["original", "simple"] and js("C.start") == at and not menu.is_visible(), js("look()[0]"))
    pg.get_by_role("button", name="左右對調").click()
    c.rest(200)
    ok("對調回來", js("look()[0].sides") == ["simple", "original"], js("look()[0]"))
    c.button()
    c.rest(200)
    ok("工具列放得下，面板不重複放", not pg.locator(".read-pop:visible").get_by_role("group", name="左邊放什麼").is_visible())
    pg.keyboard.press("Escape")
    size = pg.viewport_size
    spots = {}
    for w in (1920, 1280, 1024, 920):
        spots[w] = bar(w)
    ok("各種寬度都不重疊", not [w for w, g in spots.items() if g["hit"]] and all(g["pages"] and abs(g["mid"]) <= 1 for g in spots.values()) and all(spots[w]["steps"] for w in (1920, 1280, 1024)), spots)
    c.button("改寫")
    got = bar(1920)
    ok("回到單頁：正中間變成一顆，模式不會動", got["pages"] == ["改寫"] and abs(got["mid"]) <= 1 and got["seg"] == spots[1920]["seg"], got)
    c.button("對照")
    pg.set_viewport_size(size)
    c.rest(500)
    at = js("C.start")
    bar()
    pg.get_by_role("button", name="左右對調").click()
    c.rest(200)
    ok("左右對調", js("look()[0].sides") == ["original", "simple"] and js("C.start") == at and until(lambda: c.app.books.state(js('F.bookId'))["sides"] == ["original", "simple"]) and "en" not in c.app.settings.get("sides"), js("look()[0]"))
    sound(c, "對調後")
    js("F.flip()")
    c.rest(200)
    pg.set_viewport_size({"width": 1300, "height": 620})
    still(c)
    ok("改視窗大小：頁首不變", js("C.start") == at, (at, js("C.start")))
    sound(c, "改大小後")
    pg.set_viewport_size({"width": 860, "height": 800})
    c.until("F.mode === 'rewrite'", 5)
    c.rest(200)
    ok("太窄：先回到改寫、按鈕停用寫原因", js("F.mode === 'rewrite' && !C.on") and js("(() => { const b = [...document.querySelectorAll('.read-center .gr-seg > button')][1]; return b.getAttribute('aria-disabled') === 'true' && b.title.includes('窄') })()"), js("F.mode"))
    pg.set_viewport_size({"width": 1100, "height": 800})
    c.until("C.on && C.start", 5)
    ok("變寬：自己回到對照", js("F.mode === 'compare' && C.on && !!C.start") and c.app.settings.get("mode") == "compare")

    # ---- 深色、大字：一句比一頁高 ----
    js("() => { T.r.setStyles?.('html,body{background:#111!important;color:#ddd!important}p,li,div,h1,td{line-height:1.5!important}p{text-align:justify}'); document.dispatchEvent(new CustomEvent('cwfm:gm-set', { detail: { key: 'cwfm-settings', value: __cwfm.settings } })) }")
    c.rest(400)
    ok("書頁配色跟著換", js("getComputedStyle(C.frame).backgroundColor") == "rgb(17, 17, 17)", js("getComputedStyle(C.frame).backgroundColor"))
    c.shot("5_dark")
    pg.set_viewport_size({"width": 1000, "height": 420})
    js("() => { T.r.setStyles?.('p,li,div,h1,td{font-size:58px!important;line-height:1.5!important}'); document.dispatchEvent(new CustomEvent('cwfm:gm-set', { detail: { key: 'cwfm-settings', value: __cwfm.settings } })) }")
    c.rest(700)
    js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.rest(100)
    still(c)
    order, tall, stay, kept = [], 0, True, None
    for _ in range(40):
        d = js("drawn()")
        if not order or order[-1] != d:
            order.append(d)
        room = js("C.room(1)")
        js("T.v.next()")
        c.rest(25)
        if room:
            tall += 1
            stay = stay and js("drawn()") == d and js("C.page.scrollTop > 0")
            if kept is None:  # 字型晚到、改了設定都會重排
                kept = js("async () => { const was = C.page.scrollTop; C.again(); await new Promise(requestAnimationFrame); await new Promise(requestAnimationFrame); return [was, C.page.scrollTop]; }")
    flat = [u for d in order for u in d]
    ok("一句比一頁高：可以捲、翻頁先捲完、不會卡住", tall > 0 and len(order) > 5 and flat == units[:len(flat)], (tall, len(order), flat[:12]))
    c.shot("6_tall")
    ok("還沒捲到底，按下一頁是往下捲", stay)
    ok("捲到一半時重排，停在原本的地方", kept and kept[0] > 0 and abs(kept[0] - kept[1]) <= 2, kept)


def touch(c):
    """手指點左右翻頁。iOS Safari 的 click 說不準是手指還是滑鼠（舊的沒有 pointerType、新的一律說 mouse），只有 pointerdown 可靠。"""
    c.pg.set_viewport_size({"width": 1100, "height": 800})
    c.js("(() => { __cwfm.settings.tapZoneWidthPx = 45; __gr.panel.apply(); })()")
    c.rest(500)
    tap = """([x, kind]) => { const e = C.page, o = { bubbles: true, cancelable: true, clientX: x, clientY: 400, detail: 1 }, down = new C.doc.defaultView.PointerEvent('pointerdown', { ...o, pointerType: 'touch', isPrimary: true });
      const click = new C.doc.defaultView.MouseEvent('click', o); Object.defineProperty(click, 'pointerType', { value: kind }); e.dispatchEvent(down); e.dispatchEvent(click); }"""
    for kind in (None, "mouse", "touch"):
        at = c.js("C.start")
        c.js(tap, [1080, kind])
        # 要看畫面上有沒有，不能只看畫布：畫布有畫，但整個被對照的頁面蓋住過
        ink, begin = 0, time.monotonic()
        while time.monotonic() - begin < 0.6:
            im = Image.open(io.BytesIO(c.pg.screenshot(clip={"x": 1055, "y": 370, "width": 45, "height": 60}))).convert("L")
            ink = max(ink, sum(v < 150 for v in im.tobytes()))
        arrow = ink > 20
        c.ok(f"手指翻頁也會閃箭頭（{kind}）", arrow, ink)
        c.rest(400)
        there = c.js("C.start")
        c.js(tap, [20, kind])
        c.rest(400)
        c.ok(f"手指點右邊翻頁、點左邊翻回來（click 說是 {kind}）", there != at and c.js("C.start") == at, (at, there, c.js("C.start")))


def cap(c):
    """首字放大的書：兩種寫法、幾種字級與視窗高度，放大的字都要整個在頁面裡、剛好佔整數行。
    書把那個字的行高寫得很小，交給瀏覽器排的話 Chrome、Safari 會往上凸，在頁首被切掉。"""
    c.app.settings.update({"mode": "compare", "compare_left": "zh", "compare_right": "simple"})
    for way in ("tag", True):  # odd() 要用樣式那一種：標籤那一種本來就會跟著換字型
        opened(c, c.add(fx.rich_epub(c.tmp / f"cap{way}.epub", unique=True, cap=way)))
        for left, right in (("zh", "simple"), ("simple", "original")):
            c.js("([a, b]) => F.setSides(a, b)", [left, right])
            c.until("C.on && C.start && (F.swap(), !C.rowsNow()[0].querySelector('gr-wait'))", 10)
            c.pg.add_style_tag(content=".gr-toast,.cwfm-toolbar-top,.cwfm-toolbar-top-bg,.read-bar{visibility:hidden!important}")  # 截圖時不能有別的東西蓋在字上面
            for size, width, height in ((100, 1100, 800), (180, 1024, 690), (290, 1024, 690)):
                c.pg.set_viewport_size({"width": width, "height": height})
                c.js("(n) => { for (const t of Object.values(__cwfm.settings.grType)) t.lineSpacing = 1.5; T.r.setStyles?.(`html{font-size:${n}%!important}p,li,div{line-height:1.5!important}`); document.dispatchEvent(new CustomEvent('cwfm:gm-set', { detail: { key: 'cwfm-settings', value: __cwfm.settings } })) }", size)
                c.rest(100)
                still(c)
                got = c.js("""() => { const row = C.rowsNow()[0], f = C.frame.getBoundingClientRect(); return [...row.children].map((cell) => {
                  const big = cell.querySelectorAll('gr-big'), r = big[0]?.getBoundingClientRect(), p = cell.querySelector('p'), line = parseFloat(C.doc.defaultView.getComputedStyle(p).lineHeight);
                  return r && { n: big.length, text: big[0].textContent, up: r.top - C.top, lines: r.height / line, x: f.left + r.left, y: f.top + r.top, w: r.width, h: r.height, word: p.textContent.trim().slice(0, 12) } }) }""")
                name = f"首字放大（{'標籤' if way == 'tag' else '樣式'}、{left}＋{right}、{size}%）"
                c.ok(f"{name}：左右都有、剛好在頁首、整數行", all(g and g["n"] == 1 and len(g["text"]) == 1 and abs(g["up"]) < 1 and g["lines"] > 1 and abs(g["lines"] - round(g["lines"])) < .02 for g in got), got)
                for g in filter(None, got):
                    im = Image.open(io.BytesIO(c.pg.screenshot(clip={"x": g["x"], "y": g["y"] - 12, "width": g["w"], "height": g["h"] + 12}))).convert("L")
                    ink = [k for k in range(im.height) if min(im.crop((0, k, im.width, k + 1)).tobytes()) < 90]
                    c.ok(f"{name}：字沒有凸出去、也沒有變太小", ink and ink[0] >= 12 - g["h"] * .05 and ink[-1] - ink[0] > g["h"] * .5, (ink[:1], ink[-1:], g))
        c.shot(f"7_cap_{way}")
        whole(c, way)
        sound(c, "首字放大")
    rest_plain(c)
    c.js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.until("C.start && !C.start.b && !C.start.n", 5)
    odd(c)
    cold(c)


def whole(c, way):
    """放大的首字也是句子的一部分：滑鼠標底色、拖曳選取、點單字都要算進去；底色跟後面的字中間不能有縫。"""
    c.pg.set_viewport_size({"width": 1100, "height": 800})
    c.rest(500)
    at = """(k) => { const cell = [...C.rowsNow()[0].children].find((x) => x.dataset.side === 'original'), s = cell.querySelector('gr-s'), big = s.querySelector('gr-big'), f = C.frame.getBoundingClientRect(), r = big.getBoundingClientRect();
      if (k === 'spot') return [f.left + r.left + r.width / 3, f.top + r.top + r.height / 2];
      const d = C.doc, css = (e) => d.defaultView.getComputedStyle(e).backgroundColor;
      if (k === 'look') { const w = d.createTreeWalker(s, 4), range = d.createRange(); let t = w.nextNode(); while (big.contains(t) || !t.data) t = w.nextNode(); range.setStart(t, 0); range.setEnd(t, 1); return { over: s.className, big: css(big), line: css(s), gap: range.getClientRects()[0].left - r.right }; }
      const range = d.createRange(), sel = d.getSelection(); range.selectNodeContents(s); sel.removeAllRanges(); sel.addRange(range); __gr.card.selection(sel); sel.removeAllRanges(); return [s.textContent.trim(), document.querySelector('.read-card').innerText]; }"""
    c.pg.mouse.move(5, 5)
    x, y = c.js(at, "spot")
    c.pg.mouse.move(x, y)
    c.pg.mouse.move(x + 2, y)
    c.rest(300)
    got = c.js(at, "look")
    c.ok(f"滑鼠移到放大的字：整句標起來，包括那個字（{way}）", "gr-over" in got["over"] and got["big"] == got["line"] != "rgba(0, 0, 0, 0)" and abs(got["gap"]) < 1, got)
    c.shot(f"7_over_{way}")
    said, card = c.js(at, "pick")
    c.ok(f"選取一句：放大的字後面沒有多一個空白（{way}）", said[:12] in card.replace("\n", " "), (said, card))
    c.js("__gr.card.close()")
    c.pg.mouse.click(x, y)
    c.rest(500)
    first = said.split()[0].strip("“”.,")
    c.ok(f"點放大的字：查的是整個字（{way}）", c.js("document.querySelector('.read-card').innerText").lower().lstrip().startswith(first.lower()), (first, c.js("document.querySelector('.read-card').innerText")))
    c.js("__gr.card.close()")


def rest_plain(c):
    """書只放大章首那個字（:first-of-type::first-letter），後面的段落單獨搬出來也會變成「第一個」：不能跟著放大。"""
    c.js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.until("C.start && !C.start.b && !C.start.n", 5)
    seen, bad = 0, []
    for _ in range(20):
        got = c.js("""() => [...C.page.querySelectorAll('.ind')].filter((p) => !p.querySelector('gr-big')).map((p) => { const css = (x) => C.doc.defaultView.getComputedStyle(p, x), a = css('::first-letter'), b = css(null);
          return { text: p.textContent.slice(0, 20), letter: [a.fontSize, a.float], body: [b.fontSize, 'none'] }; })""")
        seen += len(got)
        bad += [g for g in got if g["letter"] != g["body"]]
        if seen > 1:
            break
        c.js("T.v.next()")
        c.rest(60)
    c.ok("只有章首的字放大，後面的段落不跟著", seen > 1 and not bad, (seen, bad[:2]))


def odd(c):
    """使用者自己選的字型：放大的字要用同一種；上下留白很怪的字型，字頭也要跟第一行對齊、不會凸到頁首外面。"""
    c.js("([a, b]) => F.setSides(a, b)", ["zh", "simple"])
    strange = "" if c.name == "webkit" else "ascent-override:60%;descent-override:60%"  # WebKit 不認這兩個，只檢查有沒有換字型
    c.js("""(more) => { const s = F.ch.doc.createElement('style'); s.textContent = `@font-face{font-family:Odd;src:local("Noto Sans CJK TC"),local("Noto Sans CJK TC Regular"),local("Microsoft JhengHei"),local("Microsoft JhengHei UI"),local("Arial");${more}}`; F.ch.doc.head.append(s);
      for (const t of Object.values(__cwfm.settings.grType)) { t.fontFamily = 'Odd'; t.fontSize = 180; t.lineSpacing = 1.5; } __gr.type.load(__cwfm.settings); __gr.panel.apply(); C.again(true); }""", strange)
    c.rest(900)
    got = c.js("""() => [...C.rowsNow()[0].children].map((cell) => { const b = cell.querySelector('gr-big'), p = b.parentElement, css = (e) => C.doc.defaultView.getComputedStyle(e), r = b.getBoundingClientRect(), f = C.frame.getBoundingClientRect(), q = cell.getBoundingClientRect();
      return { font: css(b).fontFamily, body: css(p).fontFamily, size: parseFloat(css(p).fontSize), line: parseFloat(css(p).lineHeight), x: f.left + r.left, y: f.top + r.top, w: r.width, h: r.height, right: f.left + q.right }; })""")
    c.shot("8_odd")
    for g, side in zip(got, ("中文", "改寫")):
        c.ok(f"自己選的字型，首字也用同一種（{side}）", "Odd" in g["font"] and g["font"] == g["body"], g)
        im = Image.open(io.BytesIO(c.pg.screenshot())).convert("L")
        im = im.crop((0, int(g["y"]) - 20, im.width, int(g["y"] + g["h"])))
        top = lambda x, w: next((k for k in range(im.height) if min(im.crop((int(x), k, int(x + w), k + 1)).tobytes()) < 110), None)
        big, small = top(g["x"], g["w"]), top(g["x"] + g["w"] + 14, min(120, g["right"] - g["x"] - g["w"] - 14))
        c.ok(f"上下留白很怪的字型：字頭跟第一行對齊（{side}）", big is not None and small is not None and abs(big - small) <= g["size"] * .14, (big, small, g))


def arrow(c):
    """翻頁時的箭頭：外框三角形的重心停在留白正中央、最寬占一半、左右對稱，跟點擊區多寬無關。對照看左右留白，單頁量內文真正的邊。"""
    c.pg.set_viewport_size({"width": 1100, "height": 800})
    # 門檻看最深的那一點：最外面那一排像素剛好是它的四分之一，門檻不能切在附近；箭頭約 0.53 秒才長到最後的大小
    ink = """async () => { const out = [], half = innerWidth / 2, box = (from) => { const a = document.querySelector('.cwfm-page-anim'), k = a.width / innerWidth, w = Math.round(half * k), d = a.getContext('2d').getImageData(from ? a.width - w : 0, 0, w, a.height).data; let most = 0; for (let i = 3; i < d.length; i += 4) most = Math.max(most, d[i]); let l = 1e9, r = -1, top = 1e9, low = -1;
            for (let i = 3; i < d.length; i += 4) if (d[i] > most * .12) { const p = (i - 3) / 4, x = p % w, y = Math.floor(p / w); l = Math.min(l, x); r = Math.max(r, x); top = Math.min(top, y); low = Math.max(low, y); }
            return r < 0 ? null : { side: from ? 'right' : 'left', edge: (from ? w - 1 - r : l) / k, wide: (r - l + 1) / k, tall: (low - top + 1) / k }; };
          for (const next of [true, false]) { (next ? F.mod.turnRight : F.mod.turnLeft)(); const end = performance.now() + 620; while (performance.now() < end) { await new Promise(requestAnimationFrame); } out.push(box(next)); await new Promise((d) => setTimeout(d, 900)); }
          return out; }"""

    # 畫布上真的畫出來的像素，重心離那一側的邊緣多遠（用透明度加權，不看程式怎麼算）
    ink = ink.replace("return r < 0", "let sum = 0, all = 0; for (let i = 3; i < d.length; i += 4) { const x = ((i - 3) / 4) % w; sum += d[i] * (from ? w - 1 - x : x); all += d[i]; } const heart = (sum / all + .5) / k;\n            return r < 0").replace("edge: (from", "heart, edge: (from")
    # 外框的三角形填滿之後的重心：中線的寬、半高、線寬的一半，用格點積分
    solid = """(wide) => { const H = 27.5 / 2, W = 12, R = 27.5 * 6 / 24 / 2, unit = wide / (W + 2 * R); let sum = 0, n = 0;
      const far = (x, y, a, b, c, d) => { const t = Math.max(0, Math.min(1, ((x - a) * (c - a) + (y - b) * (d - b)) / ((c - a) ** 2 + (d - b) ** 2))); return Math.hypot(x - a - t * (c - a), y - b - t * (d - b)); };
      for (let x = -R; x < W + R; x += .05) for (let y = -H - R; y < H + R; y += .1) { const inside = x >= 0 && x <= W && Math.abs(y) <= H * (1 - x / W);
        if (inside || far(x, y, 0, -H, W, 0) <= R || far(x, y, 0, H, W, 0) <= R || far(x, y, 0, -H, 0, H) <= R) { sum += x; n++; } } return (W / 2 - sum / n) * unit; }"""

    def see(label, blank):
        got = c.js(ink)
        move = [c.js(solid, g["wide"]) if g else 0 for g in got]
        c.ok(f"翻頁的箭頭重心在留白正中央（{label}）", all(g and m > .3 and abs(g["edge"] + g["wide"] / 2 - (blank[g["side"]] / 2 - m)) <= 1 for g, m in zip(got, move)), (got, blank, move))
        c.ok(f"左右對稱（{label}）", all(got) and abs(got[0]["wide"] - got[1]["wide"]) <= .1 and abs(got[0]["edge"] - got[1]["edge"]) <= max(.1, abs(blank["left"] - blank["right"]) / 2 + .6 if blank["left"] != blank["right"] else 0), got)
        c.ok(f"箭頭不超過留白的一半（{label}）", all(g and g["wide"] <= blank[g["side"]] / 2 + 1 and g["tall"] > 7 for g in got), (got, blank))
        return got
    was = c.js("F.settings.compare_margin")
    for zone, margin in ((120, 48), (20, 48), (120, 12), (120, 100)):
        c.js("([z, m]) => { __cwfm.settings.tapZoneWidthPx = z; __gr.panel.apply(); F.tune({ compare_margin: m }); }", [zone, margin])
        c.rest(700)
        see(f"對照，點擊區 {zone}、留白 {margin}", {"left": margin, "right": margin})
    # 視窗寬是單數、縮放 125%、150%：左右還是一樣遠，差不到一個像素。重心要一樣；邊緣那一排半透明的像素左右深淺會差一點（Firefox），算進不算進差一個像素
    for scale in (1.25, 1.5):
        ctx = c.br.new_context(viewport={"width": 1101, "height": 801}, device_scale_factor=scale, locale="zh-TW")
        c.spoil(ctx)
        first, c.pg = c.pg, ctx.new_page()
        try:
            opened(c, c.last)
            for margin in (48, 37):
                c.js("(m) => F.tune({ compare_margin: m })", margin)
                c.rest(700)
                got = c.js(ink)
                c.ok(f"縮放 {scale}、留白 {margin}：左右對稱", all(got) and abs(got[0]["heart"] - got[1]["heart"]) < .05 and all(abs(got[0][k] - got[1][k]) < 1 / scale + .01 for k in ("edge", "wide")), got)
        finally:
            c.pg = first
            ctx.close()
    c.js("(m) => F.tune({ compare_margin: m })", was)
    c.js("() => { F.setMode('original'); }")
    c.rest(900)
    sizes = []
    for zone, pad in ((200, 60), (20, 60), (45, 140)):
        c.js("([z, p]) => { const s = __cwfm.settings; s.tapZoneWidthPx = z; s.leftRightPadding = p; __gr.panel.apply(); }", [zone, pad])
        c.rest(900)
        c.js("F.mod.turnRight()")
        c.rest(1500)
        blank = c.js("""() => { const f = F.ch.doc.defaultView.frameElement.getBoundingClientRect(); let left = 1e9, right = 1e9;
          for (const p of F.ch.els) for (const x of p.getClientRects()) { const a = x.left + f.left, b = x.right + f.left; if (x.width > 20 && a > -1 && b < innerWidth + 1) { left = Math.min(left, a); right = Math.min(right, innerWidth - b); } } return { left, right }; }""")
        c.ok(f"單頁：測試量到的留白合理（{pad}）", 20 < blank["left"] < 400 and 20 < blank["right"] < 400, blank)
        sizes.append(see(f"單頁，點擊區 {zone}、邊界 {pad}", blank))
    c.ok("點擊區改寬改窄，箭頭都不動", all(abs(a["edge"] - b["edge"]) <= 1 and abs(a["wide"] - b["wide"]) <= 1 for a, b in zip(sizes[0], sizes[1])), sizes[:2])
    c.shot("8_arrow")
    c.js("() => { __cwfm.settings.leftRightPadding = 120; __gr.panel.apply(); F.setMode('compare'); }")
    c.rest(900)


def cold(c):
    """關掉再打開（iPad 從桌面的捷徑進來）：第一眼就要是使用者上傳的字型、首字放大。字型檔要另外從瀏覽器裡拿，比書晚到。"""
    font = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans Mono:style=Bold"], capture_output=True, text=True).stdout if os.name == "posix" else ""
    if not font.endswith(".ttf"):
        return
    data = base64.b64encode(pathlib.Path(font).read_bytes()).decode()
    c.js("""async (data) => { const s = __cwfm.settings, bytes = Uint8Array.from(atob(data), (x) => x.charCodeAt(0)).buffer;
      const db = await new Promise((ok, no) => { const r = indexedDB.open('cwfm-fonts', 1); r.onupgradeneeded = () => r.result.createObjectStore('fonts', { keyPath: 'id' }); r.onsuccess = () => ok(r.result); r.onerror = no; });
      await new Promise((ok) => { const t = db.transaction('fonts', 'readwrite'); t.objectStore('fonts').put({ id: 'mono', data: bytes, format: 'ttf' }); t.oncomplete = ok; });
      s.uploadedFonts = [{ id: 'mono', name: 'My Mono', format: 'ttf' }]; for (const t of Object.values(s.grType)) t.fontFamily = 'My Mono'; __gr.type.load(s); __gr.panel.apply(); }""", data)
    c.rest(900)
    c.js("C.show({ b: 0, n: 0 }, 'navigation')")
    c.rest(900)
    for turn in (1, 2):  # 第二次讓字型晚 1.5 秒才拿到，中文字型十幾 MB 時就是這樣
        if turn == 2:
            c.pg.add_init_script("{ const open = indexedDB.open.bind(indexedDB); IDBFactory.prototype.open = function (n, v) { if (n !== 'cwfm-fonts') return open(n, v); const fake = {}, r = open(n, v); r.onsuccess = () => setTimeout(() => { fake.result = r.result; fake.onsuccess?.(); }, 1500); return fake; }; }")
        c.pg.goto("about:blank")
        opened(c, c.last)
        c.until("window.C?.on && C.start && C.rowsNow()[0] && !C.rowsNow()[0].querySelector('gr-wait')", 12)
        c.rest(2500)
        got = c.js("""() => { const p = C.rowsNow()[0].children[1].querySelector('p'), d = C.doc, pen = d.createElement('canvas').getContext('2d'); const w = (t) => { pen.font = '40px "My Mono"'; return pen.measureText(t).width; };
          const css = (e) => d.defaultView.getComputedStyle(e).fontFamily, b = p.querySelector('gr-big'); return { at: C.start, faces: [...d.fonts].filter((f) => f.family.includes('My Mono')).map((f) => f.status), wide: Math.abs(w('iiii') - w('MMMM')) < 1, font: css(p), big: b && [css(b), b.getBoundingClientRect().height / parseFloat(d.defaultView.getComputedStyle(p).lineHeight)] }; }""")
        c.ok(f"重新打開：第一眼就是上傳的字型（{turn}）", got["faces"] == ["loaded"] and got["wide"] and "My Mono" in got["font"], got)
        c.ok(f"重新打開：首字有放大、用同一種字型（{turn}）", got["big"] and "My Mono" in got["big"][0] and got["big"][1] > 1.9, got)
    c.shot("9_cold")


# 每一條改壞一處，後面是該抓到它的檢查；第一條什麼都沒改壞，要全部通過
MUTANTS = [
    ("compare.js", "if (down && page.dataset.tall !== undefined)", "if (false)", "捲到一半時重排"),
    ("compare.js", "this.trail = [];\n    this.showBefore(now, 'page');", "this.trail = []; // 沒有改壞\n    this.showBefore(now, 'page');", None),
    ("compare.js", "if (before(this.fill(spots[k]), to)) hi = k; else lo = k;", "lo = k;", "中間沒有漏"),
    ("compare.js", "end = at + k < this.count(b) ? { b, n: at + k } : { b: b + 1, n: 0 };", "end = { b: b + 1, n: 0 };", "一路翻到底"),
    ("compare.js", "if (this.on && !e.detail.compare) e.stopImmediatePropagation();", "", "進度不受影響"),
    ("compare.js", "if (this.fits(one.row)) continue;", "if (b < from.b + 6) continue;", "沒超出"),
    ("compare.js", "if (this.room(d)) { page.scrollTop += d * page.clientHeight * SCROLL_STEP; return; }", "", "往下捲"),
    ("compare.js", "if (!lo) page.dataset.tall = '';", "", "一句比一頁高"),
    ("flow.js", "return this.shown.has(p) ? this.outs.get(p) : undefined;", "return this.chapters.get(this.ch.paras[i].key, this.level);", "還是舊的那一級"),
    ("flow.js", "if (!this.swap() || !hit) return;", "this.take(); this.cmp.show(hit ? this.cmp.pointOf(hit) : this.cmp.start, 'page'); if (!hit) return;", "頁首不動"),
    ("flow.js", "const compared = this.cmp.on, at = compared ? this.cmp.leaveAt() : this.pageStart();", "const compared = this.cmp.on, at = null;", "那一句還在畫面上"),
    ("card.js", "flatMap((e) => findWord(e, word)) : [];", "flatMap(() => []) : [];", "字兩邊都標"),
    ("compare.js", "for (const [k, v] of [['width', `${w}px`], ['height', 'auto'], ['aspect-ratio', `${w} / ${h}`]]) x.style.setProperty(k, v, 'important');", "", "先佔好一樣大"),
    ("position.js", "gr-s.gr-over gr-big[data-lines]{background:var(--gr-over)!important}", "", "包括那個字"),
    ("words.js", "if (next) text =", "if (false) text =", "沒有多一個空白"),
    ("compare.js", "if (style.big && !from && !top.querySelector('gr-wait')) enlarge(", "if (false) enlarge(", "首字放大"),
    ("input.js", "|| by === 'mouse') return false;", "|| e.pointerType === 'mouse') return false;", "手指點右邊"),
    ("compare.js", "top.classList.add('gr-plain');", "", "後面的段落不跟著"),
    ("compare.js", "forEach(fitLetter);", "forEach(() => {});", "字頭跟第一行對齊"),
    ("compare.js", " || !(font || HAN.test(m[2])))", " || true)", "首字也用同一種"),
    ("compare.js", "f.className = 'read-compare';", "f.className = 'read-compare'; setInterval(() => { const a = document.querySelector('.cwfm-page-anim'); a?.style.setProperty('z-index', '50', 'important'); }, 5);", "手指翻頁也會閃箭頭"),
    ("compare.js", "document.addEventListener('gr:styled', () => this.again(true));", "", "第一眼就是上傳的字型"),
    ("bridge.js", "Math.min(scale, blank * ARROW_SHARE / glyph)", "scale", "不超過留白的一半"),
    ("flow.js", "if (this.cmp.on) left = right = this.settings.compare_margin;", "if (0) ;", "在留白正中央（對照"),
    ("flow.js", "const blank = out[dir] + this.sides[dir];", "const blank = __cwfm.settings.tapZoneWidthPx;", "箭頭都不動"),
    ("bridge.js", " - lean(w, h, r)) * k)", ") * k)", "重心在留白正中央"),
    ("bridge.js", "full / k - d;", "innerWidth - Math.round((innerWidth - x) * k) / k;", "左右對稱"),
    ("bar.js", "const onLeft = last?.mode === 'compare' &&", "const onLeft = false && last?.mode === 'compare' &&", "難度在改寫那一頁上方"),
]


def main(run, mutants):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        def once(name, mutant=None):
            with tempfile.TemporaryDirectory() as t:
                try:
                    run(pw, name, pathlib.Path(t), mutant)
                except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                    check(f"{name} 測試中斷", False, str(e))
        for name in ENGINES:
            begin = time.time()
            once(name)
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
        if "--mutants" in sys.argv and not BAD:
            missed, only = 0, os.environ.get("ONLY", "")
            for m in caught.left([m for m in mutants if not only or any(x in m[1] for x in only.split('|'))]):
                BAD.clear()
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))


if __name__ == "__main__":
    main(run, MUTANTS)
