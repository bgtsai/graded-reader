"""閱讀頁的位置：段落換成改寫版之後，書籤、進度、目錄、畫面都不能跑掉。
python3 tests/test_position.py [引擎…] [--shots 資料夾]。先跑 build/make_reader.py。
--mutants：逐條改壞，確認檢查抓得到（約 8 分鐘，ONLY="程式片段" 只跑一條）。"""
import io
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
from PIL import Image, ImageChops  # noqa: E402
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import server as srv  # noqa: E402

SHOTS = pathlib.Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
ENGINES = [a for a in sys.argv[1:] if a in ("firefox", "chromium", "webkit")] or ["firefox", "chromium", "webkit"]
BAD = []
QUIET = ("ResizeObserver loop", "due to access control checks", "status=2152398850", "拿不到內建的字型", "字型載不進來", "AbortError: The operation was aborted. ")  # 後面五個是離開頁面時切斷還沒載完的：WebKit 的請求、Firefox 讀到一半的回應（最後一個；我們的程式沒有自己中斷過請求）、Firefox 的字型（NS_BINDING_ABORTED，和我們自己印的那兩行）。字型真的載得到由 test_panel 驗


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {got!r}"[:600]), flush=True)
    if not ok:
        BAD.append(name)


# 放進頁面的工具。假的改寫：每句換成長短不同的字，第 7 句當成漏句
HELP = """async () => {
  const B = await import('/web/reader/bridge.js'), P = await import('/web/reader/paras.js'), Q = await import('/web/reader/position.js');
  const m = await B.attached, v = m.view, r = v.renderer;
  const T = window.T = { B, P, Q, m, v, r };
  T.doc = () => r.getContents()[0].doc;
  T.index = () => r.getContents()[0].index;
  T.load = async () => {
    T.paras = P.paragraphs(T.doc());
    const j = await (await fetch('/api/text/split', { method: 'POST', body: JSON.stringify({ texts: T.paras.map(P.paraText) }) })).json();
    T.info = j.paras;
  };
  T.fake = (k, i, seed) => seed === 9 ? 'Much longer text. '.repeat(20) : (i % 7 === 6 ? null : `New${seed} words ${k} ${i} ` + (seed === 6 ? 'extraordinary misunderstanding of responsibilities ' : 'simple and short text here ').repeat((k * 3 + i * 5 + seed) % 6) + 'end.');
  T.swap = (list, seed = 0, at) => B.change(list.map((k) => ({ p: T.paras[k], sentences: T.info[k].sentences, out: seed < 0 ? null : T.info[k].sentences.map((_, i) => T.fake(k, i, seed)) })), at);
  T.collapsed = (node, o) => { const x = T.doc().createRange(); x.setStart(node, o); x.collapse(true); return x; };
  // 這一頁在視窗裡的範圍（左右留白外面是鄰頁，被裁掉看不到）
  T.box = () => {
    const f = T.doc().defaultView.frameElement.getBoundingClientRect(), o = r.getBoundingClientRect();
    if (r.scrolled) return o;
    const left = f.left - r.size + r.start;
    return { left, right: left + r.size, top: o.top, bottom: o.bottom };
  };
  // 畫面上（這一頁）看得到的段落
  T.visible = () => {
    const f = T.doc().defaultView.frameElement.getBoundingClientRect(), b = T.box(), out = [];
    T.paras.forEach((p, k) => { if ([...p.getClientRects()].some((c) => c.width && c.right + f.left > b.left + 1 && c.left + f.left < b.right - 1 && c.bottom + f.top > b.top + 1 && c.top + f.top < b.bottom - 1)) out.push(k); });
    return out;
  };
  // 這一頁看得到的字，照順序；一個字一個字量，不用引擎算的範圍
  T.page = () => {
    const b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect(), w = T.doc().createTreeWalker(T.doc().body, NodeFilter.SHOW_TEXT), x = T.doc().createRange();
    let s = '';
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      x.selectNodeContents(n);
      const whole = x.getBoundingClientRect();
      if (!whole.width || whole.right + f.left <= b.left + 1 || whole.left + f.left >= b.right - 1) continue;
      for (const g of n.data.matchAll(/\\S+/g)) {
        x.setStart(n, g.index); x.setEnd(n, g.index + 1);
        const c = x.getBoundingClientRect();
        if (c.width && c.left + f.left >= b.left - 1 && c.left + f.left < b.right - 1 && c.top + f.top >= b.top - 1 && c.top + f.top < b.bottom) s += (s ? ' ' : '') + g[0];
      }
    }
    return s;
  };
  T.rest = () => new Promise((d) => setTimeout(d, 500));
  await T.load();
}"""

MAPPING = """async () => {
  const { v, P, Q } = T, bad = [], i0 = T.index(), all = T.paras.map((_, k) => k);
  const html = T.doc().body.innerHTML;
  const cfis = [], mids = [], ends = [];
  T.paras.forEach((p, k) => T.info[k].sentences.forEach(([a, b], i) => {
    const q = P.pointAt(p, a), h = P.pointAt(p, (a + b) >> 1), e = P.pointAt(p, b, true), x = T.doc().createRange();
    x.setStart(q.node, q.offset); x.setEnd(e.node, e.offset);
    cfis.push([k, i, v.getCFI(i0, T.collapsed(q.node, q.offset)), v.getCFI(i0, x), P.offsetIn(p, q.node, q.offset) === a]);
    mids.push(v.getCFI(i0, T.collapsed(h.node, h.offset)));
  }));
  if (new Set(cfis.map((c) => c[2])).size !== cfis.length) bad.push('CFI 重複');
  if (!cfis.every((c) => c[4])) bad.push('offsetIn 跟 pointAt 對不上');
  T.swap(all, 1);
  await T.rest();
  if (getComputedStyle(T.paras[0]).display === 'none') bad.push('段落不見了');
  cfis.forEach(([k, i, cfi, span], n) => {
    const s = Q.spansOf(T.paras[k])[i], t = s.firstChild;
    const got = v.getCFI(i0, T.collapsed(t, 0)), mid = v.getCFI(i0, T.collapsed(t, t.data.length >> 1));
    if (got !== cfi || mid !== cfi) bad.push(['畫面→原文', k, i, cfi, got, mid]);
    const x = T.doc().createRange(); x.selectNodeContents(s);
    if (v.getCFI(i0, x) !== span) bad.push(['整句', k, i, span, v.getCFI(i0, x)]);
    v.getCFI(i0, T.collapsed(t, 0));
    for (const c of [cfi, mids[n]]) {
      const r = v.resolveCFI(c).anchor(T.doc());
      if (r.startContainer !== t || r.startOffset !== 0) bad.push(['原文→畫面', k, i, c, r.startContainer.data?.slice(0, 30), r.startOffset]);
    }
    const r = v.resolveCFI(span).anchor(T.doc());
    if (r.toString() !== s.textContent) bad.push(['整句回來', k, i, r.toString().slice(0, 60), s.textContent.slice(0, 60)]);
  });
  const link = T.paras[0].querySelector('gr-s a[href]'), img = T.paras[0].querySelector('gr-s img');
  if (!link || link.closest('gr-s') !== Q.spansOf(T.paras[0])[0] || !link.closest('sup')) bad.push('註腳沒有留在第 1 句');
  if (!img || img.closest('gr-s') !== Q.spansOf(T.paras[0])[3]) bad.push(['圖片沒有留在那一句', !!img]);
  if (T.paras[0].querySelector('gr-p [id]')) bad.push('id 重複');
  T.swap(all, -1);
  await T.rest();
  T.m.removeMarker('test');
  if (T.doc().body.innerHTML !== html) bad.push('換回原文後內容不一樣');
  cfis.forEach(([k, i, cfi]) => { const q = P.pointAt(T.paras[k], T.info[k].sentences[i][0]); if (v.getCFI(i0, T.collapsed(q.node, q.offset)) !== cfi) bad.push(['換回後', k, i]); });
  return [cfis.length, bad.slice(0, 6), bad.length];
}"""


def picture(pg):
    b = pg.viewport_size
    return Image.open(io.BytesIO(pg.screenshot(clip={"x": 0, "y": 60, "width": b["width"], "height": b["height"] - 120}))).convert("RGB")


def same(a, b):
    """差多少個像素（顏色差 24 以內不算：字的反鋸齒）。"""
    d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 24 else 0)
    return d.histogram()[255]


def stable(pg, name, before_seed=None):
    """目前頁前後的段落全部換掉，畫面一個像素都不能動。"""
    pg.wait_for_timeout(500)
    text, shot = pg.evaluate("T.page()"), picture(pg)
    pg.evaluate("s => { const v = T.visible(); T.swap(T.paras.map((_, k) => k).filter((k) => !v.includes(k)), s) }", before_seed or 2)
    pg.wait_for_timeout(700)
    after, now = pg.evaluate("T.page()"), picture(pg)
    diff = same(shot, now)
    check(f"{name}：看不到的段落換掉，這一頁的字沒變", " ".join(text.split()[1:]) in after and len(after) - len(text) < 15, (text[:80], after[:80], text[-60:], after[-60:]))
    # 上面第一個字不比：頁首是被連字號切開的半個字時，標記會把它變成獨立的一段，量法不同。畫面才是準的
    check(f"{name}：畫面沒有動", diff < 40, diff)
    if SHOTS and (diff >= 40 or after != text):
        shot.save(SHOTS / f"{name}_before.png".replace(" ", "_"))
        now.save(SHOTS / f"{name}_after.png".replace(" ", "_"))


def open_book(pg, base, book, help=True):
    pg.goto(f"{base}/read/{book}")
    pg.wait_for_selector("#cwfm-loading", state="detached", timeout=30000)
    pg.wait_for_selector(".cwfm-toolbar-top", state="attached", timeout=15000)
    pg.wait_for_timeout(800)
    pg.evaluate("document.querySelector('.read-notice')?.remove()")  # 過幾秒會自己收起來，比畫面時會算成有動
    if help:
        pg.evaluate(HELP)


def turn(pg, n):
    for _ in range(n):
        pg.evaluate("T.v.next()")
        pg.wait_for_timeout(180)


def engine(pw, name, base, app, book, mutant=None):
    br = getattr(pw, name).launch()
    ctx = br.new_context(viewport={"width": 1100, "height": 800}, locale="zh-TW")
    ctx.add_init_script("try{sessionStorage.setItem('cwfm-no-tutorial','1')}catch(e){}")
    if mutant:
        file, old, new = mutant[:3]
        code = (ROOT / "web/reader" / file).read_text(encoding="utf-8")
        assert code.count(old) == 1, old
        ctx.route(f"**/web/reader/{file}", lambda r: r.fulfill(body=code.replace(old, new), content_type="text/javascript"))
    pg = ctx.new_page()
    pg.set_default_timeout(15000)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)) if not any(x in str(e) for x in QUIET) else None)
    pg.on("console", lambda m: errs.append(f"{m.text} {m.location.get('url')}") if m.type == "error" and not any(x in m.text for x in QUIET) else None)
    app.books.set_state(book, {"position": None, "bookmarks": None, "navhist": None})
    app.settings.reset(["reader"])
    open_book(pg, base, book)
    check(f"{name} 開得了書", "Chapter 1" in pg.evaluate("T.page()"), pg.evaluate("T.page()")[:80])
    n, bad, count = pg.evaluate(MAPPING)
    check(f"{name} {n} 句的位置互換", not count, (count, bad))
    skipped = pg.evaluate("T.doc().body.querySelectorAll('td,h1').length + '|' + T.paras.filter(p => /Roses|in this table|Chapter/.test(p.textContent)).length")
    check(f"{name} 詩、表格、標題不改寫", skipped.endswith("|0"), skipped)

    # ---- 原文的頁：前後段落換掉 ----
    turn(pg, 5)
    stable(pg, f"{name} 原文頁")
    stable(pg, f"{name} 原文頁再換一版", 3)

    # ---- 改寫的頁（頁首在句子中間）----
    pg.evaluate("T.swap(T.paras.map((_, k) => k), 1)")
    pg.wait_for_timeout(500)
    turn(pg, 3)
    mid = pg.evaluate("""() => { const x = T.r.getVisibleRange(), s = (x.startContainer.parentElement).closest('gr-s'); return s ? x.startOffset : -1 }""")
    for _ in range(6):
        if mid > 0:
            break
        turn(pg, 1)
        mid = pg.evaluate("""() => { const x = T.r.getVisibleRange(), s = (x.startContainer.parentElement).closest('gr-s'); return s ? x.startOffset : -1 }""")
    check(f"{name} 找到頁首在句子中間的改寫頁", mid > 0, mid)
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"{name}_page.png"))
    stable(pg, f"{name} 改寫頁", 4)
    text = pg.evaluate("T.page()")
    pg.set_viewport_size({"width": 900, "height": 700})
    pg.wait_for_timeout(1000)
    pg.set_viewport_size({"width": 1100, "height": 800})
    pg.wait_for_timeout(1000)
    check(f"{name} 改寫頁縮放後回來", pg.evaluate("T.page()")[:60] == text[:60], (text[:60], pg.evaluate("T.page()")[:60]))
    a = pg.evaluate("T.page()")
    turn(pg, 1)
    b = pg.evaluate("T.page()")
    joined = " ".join(pg.evaluate("[...T.doc().querySelectorAll('h1,td,gr-s')].map(e => e.textContent).join(' ')").split())
    tail, head = a.split()[-6:], b.split()[:6]
    check(f"{name} 下一頁接得上", " ".join(tail + head) in joined, (tail, head))

    # ---- 書籤、目錄、搜尋、重開 ----
    cfi = pg.evaluate("T.m.pageStart().cfi")
    first = pg.evaluate("c => T.v.resolveCFI(c).anchor(T.doc()).startContainer.parentElement.closest('gr-s').textContent", cfi)
    pg.wait_for_timeout(500)
    saved = app.books.state(book).get("position")
    check(f"{name} 進度存進小程式", saved and saved["cfi"] and 0 < saved["fraction"] < 1, saved)
    pg.evaluate("void window.__cwfm.openBookmarkDialog()")
    pg.locator(".read-mark button").filter(has_text="儲存").click()
    pg.wait_for_timeout(1000)
    marks = list(app.books.state(book).get("bookmarks", {}).values())
    check(f"{name} 書籤存進小程式，記的是原文的位置", [m["cfi"] for m in marks] == [cfi], (marks, cfi))
    # 目錄裡的書籤：打開卡片、移除不先問、短訊息可以復原
    pg.mouse.move(300, 3)
    pg.wait_for_timeout(300)
    pg.locator('.cwfm-toolbar-top button[aria-label="目錄"]').click()
    pg.locator(".cwfm-bm-exp").first.click()
    pg.locator(".cwfm-bm-card").get_by_role("button", name="移除", exact=True).click()
    pg.wait_for_timeout(400)
    gone = [app.books.state(book).get("bookmarks", {}), pg.locator(".cwfm-bm-row").count(), pg.locator(".cwfm-bm-card,dialog[open]").count()]
    pg.locator(".gr-toast").get_by_role("button", name="復原", exact=True).click()
    pg.wait_for_timeout(500)
    check(f"{name} 書籤移除不先問，按〔復原〕原樣回來", not gone[0] and gone[1:] == [0, 0] and list(app.books.state(book).get("bookmarks", {}).values()) == marks and pg.locator(".cwfm-bm-row").count() == 1, gone)
    pg.locator(".cwfm-open .gr-side-head .gr-icon").click()
    pg.evaluate("T.v.goToFraction(0.01)")
    pg.wait_for_timeout(600)
    check(f"{name} 離開後書籤鈕變回空心", pg.evaluate("document.querySelector('.cwfm-toolbar-top button[data-filled]')?.dataset.filled") != "true")
    pg.evaluate("c => T.v.goTo(c)", cfi)
    pg.wait_for_timeout(600)
    check(f"{name} 跳回書籤看得到那一句", first.split()[-3:] and " ".join(first.split()[-3:]) in pg.evaluate("T.page()"), (first, pg.evaluate("T.page()")[:200]))
    check(f"{name} 書籤鈕變紅", pg.evaluate("document.querySelector('.cwfm-toolbar-top button[data-filled]')?.dataset.filled") == "true")

    pg.evaluate("T.v.goTo('OEBPS/text/c2.xhtml')")
    pg.wait_for_timeout(800)
    pg.evaluate("async () => { await T.load(); T.swap(T.paras.map((_, k) => k), 5) }")
    pg.wait_for_timeout(400)
    want = pg.evaluate("() => { const p = T.doc().getElementById('mark3').closest('p'); return T.Q.spansOf(p)[2].textContent }")
    pg.evaluate("T.v.goTo('OEBPS/text/c2.xhtml#mark3')")
    pg.wait_for_timeout(600)
    check(f"{name} 目錄跳到段落中間的錨點", want in pg.evaluate("T.page()"), (want, pg.evaluate("T.page()")[:200]))

    hit = pg.evaluate("""async () => { for await (const r of T.v.search({ query: 'looked at the river' })) if (r.subitems && r.label && /2/.test(r.label)) return r.subitems[4].cfi; }""")
    want = pg.evaluate("c => T.v.resolveCFI(c).anchor(T.doc()).startContainer.parentElement.closest('gr-s')?.textContent", hit)
    pg.evaluate("c => T.v.goTo(c)", hit)
    pg.wait_for_timeout(600)
    check(f"{name} 搜尋到原文的字，跳到對應的改寫句", want and " ".join(want.split()[:4]) in pg.evaluate("T.page()"), (hit, want))

    # 換章節、新的一章還沒載入時改視窗大小：閱讀器原本會去排一份空的文件
    n = pg.evaluate("""async () => { let bad = 0; const id = setInterval(() => { try { T.r.render(); } catch (e) { bad++; } }, 0);
      for (const index of [2, 0, 1, 2, 1]) { await T.r.goTo({ index, anchor: () => 0 }); await T.rest(); } clearInterval(id); return bad }""")
    check(f"{name} 章節還沒載入時重排不出錯", n == 0, n)
    pg.evaluate("T.v.clearSearch()")

    turn(pg, 2)
    pg.wait_for_timeout(600)
    cfi = pg.evaluate("T.m.pageStart().cfi")
    open_book(pg, base, book)
    pg.wait_for_timeout(500)
    now = pg.evaluate("T.m.pageStart().cfi")
    check(f"{name} 重開停在同一句的原文", now == cfi, (cfi, now))
    check(f"{name} 重開書籤還在", pg.evaluate("fetch('/api/reader/book/%d').then(r => r.json()).then(j => j.bookmarks.length)" % book) == 1)

    # ---- 換成指定的位置：前面全部變長變短，目標句要在頁首 ----
    pg.evaluate("T.v.goTo('OEBPS/text/c3.xhtml')")
    pg.wait_for_timeout(800)
    pg.evaluate("T.load()")
    for n in (1, 0):  # 段落中間的句子、段落開頭的句子（前一個字在前一段）
        target = pg.evaluate("""(n) => { const v = T.visible(), k = T.info.findIndex((x, i) => i > v[v.length - 1] + 2 && x.sentences.length > 4), q = T.P.pointAt(T.paras[k], T.info[k].sentences[n][0]);
          const at = T.v.getCFI(T.index(), T.collapsed(q.node, q.offset)); T.swap(T.paras.map((_, i) => i), 2, at); return T.Q.spansOf(T.paras[k])[n].textContent }""", n)
        pg.wait_for_timeout(600)
        check(f"{name} 指定的句子（第 {n + 1} 句）排到頁首", pg.evaluate("T.page()").startswith(" ".join(target.split()[:4])), (target, pg.evaluate("T.page()")[:80]))
        text = pg.evaluate("T.page()")
        pg.evaluate("T.swap([T.paras.length - 1], 2)")
        pg.wait_for_timeout(400)
        check(f"{name} 換上一樣長的內容，頁首也不動（{n + 1}）", pg.evaluate("T.page()") == text, (text[:60], pg.evaluate("T.page()")[:60]))

    heads = pg.evaluate("""() => [3, 4, 5, 6, 7, 8].map((k) => { const q = T.P.pointAt(T.paras[k], 0), at = T.v.getCFI(T.index(), T.collapsed(q.node, q.offset));
      T.swap(T.paras.map((_, i) => i), 2, at); return [T.Q.spansOf(T.paras[k])[0].textContent.split(' ').slice(0, 4).join(' '), T.page().slice(0, 40)] })""")
    check(f"{name} 每一段的開頭都排得到頁首", all(b.startswith(a) for a, b in heads), heads)

    if name == "chromium":   # 一頁一頁找，直到頁首是被連字號切開的半個字；只看剛好翻到的那一頁，換一種字型就看不到這種情況了
        half = """() => { const x = T.r.getVisibleRange(), t = x.startContainer.data ?? '', n = x.startOffset; return n > 0 && /\\p{L}{2}/u.test(t.slice(n - 1, n + 1)); }"""
        pg.evaluate("T.swap(T.paras.map((_, k) => k), 6)")   # 長的字才會被切開
        pg.wait_for_timeout(500)
        found, way = False, "next"
        for k in range(220):   # 在這一章裡來回翻，不能翻到別章（準備好的只有這一章）；翻到頭就換一種寬度往回翻
            at, last = pg.evaluate("[T.r.page, T.r.pages - 2]")
            if way == "next" and at >= last or way == "prev" and at <= 1:
                way = "prev" if way == "next" else "next"
                pg.set_viewport_size({"width": 1100 - k, "height": 800})
                pg.wait_for_timeout(500)
            else:
                pg.evaluate(f"T.r.{way}()")
            pg.wait_for_timeout(100)
            if found := pg.evaluate(half):
                break
        check(f"{name} 頁首是半個字：引擎報的位置要往前找", found)
        if found:
            pg.wait_for_timeout(500)
            stable(pg, f"{name} 頁首是半個字", 5)
        pg.set_viewport_size({"width": 1100, "height": 800})

    # ---- 閱讀器自己的對位關掉、捲動模式 ----
    for label in ("對位關掉", "捲動模式"):
        open_book(pg, base, book)
        if label == "捲動模式":
            pg.evaluate("() => { window.__cwfm.settings.flow = 'scrolled'; T.r.setAttribute('flow', 'scrolled') }")
        else:
            pg.evaluate("window.__cwfm.settings.preciseAnchorAlign = false")
        pg.wait_for_timeout(400)
        if label == "捲動模式":
            pg.evaluate("T.v.goToFraction(0.4)")
            pg.wait_for_timeout(700)
            pg.evaluate("T.load()")
            pg.wait_for_timeout(400)
        else:
            turn(pg, 2)
            pg.wait_for_timeout(300)
        pg.evaluate("window.cfi = T.v.lastLocation.cfi")
        pg.evaluate("T.swap(T.paras.map((_, i) => i), 9)")  # 前面一下子變得很長
        pg.wait_for_timeout(700)
        # 沒有對位時頁首不一定是那一句，但那一句的開頭一定要在這一頁上
        seen = pg.evaluate("""() => { const x = T.v.resolveCFI(window.cfi).anchor(T.doc()), s = x.startContainer.parentElement.closest('gr-s');
          if (!s) return 'no'; const c = s.getClientRects()[0], b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect();
          return c.left + f.left >= b.left - 1 && c.left + f.left < b.right && c.top + f.top >= b.top - 1 && c.top + f.top < b.bottom }""")
        check(f"{name} {label}：全部換掉後還看得到同一句", seen is True, seen)
    check(f"{name} 沒有錯誤訊息", not errs, errs[:4])
    br.close()


# 每一條改壞一處，後面是該抓到它的檢查（名稱的一部分）
MUTANTS = [
    ("bridge.js", "let mod = null, ready, cover = () => null;\n", "let mod = null, ready, cover = () => null; // 沒有改壞\n", None),  # 對照：什麼都沒壞就要全部通過
    ("bridge.js", "  settle(changes);", "", "原文頁：畫面沒有動"),  # 攔網址時瀏覽器不用快取，圖片一定晚到
    ("position.js", "if (n.localName === 'gr-p') return NodeFilter.FILTER_REJECT;", "", "中斷"),
    ("position.js", "if (n.localName === 'gr-o') return NodeFilter.FILTER_SKIP;", "", "中斷"),
    ("position.js", "was && was.s === a ? charIn(a, was.offset) : charIn(a, 0)", "charIn(a, 0)", "改寫頁：看不到的段落換掉"),
    ("position.js", "n.parentElement?.closest('gr-o,rt,rp') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT", "NodeFilter.FILTER_ACCEPT", "每一段的開頭都排得到頁首"),
    ("position.js", "x.removeAttribute('id')", "void 0", "位置互換"),
    ("bridge.js", "  renderer.render();\n", "\n", "頁首也不動"),
    ("bridge.js", "if (at) { mod.setLock(at); pinned = at; }", "", "每一段的開頭都排得到頁首"),
    ("bridge.js", "view.resolveNavigation = (target) =>", "view.unused = (target) =>", "目錄跳到段落中間的錨點"),
    ("bridge.js", "at > 0; at--", "false; at--", "頁首是半個字", "chromium"),  # Firefox 剛好沒有排出被切開的頁首
    ("bridge.js", "nav.index === c.index ? nav.anchor(c.doc) : null", "null", "全部換掉後還看得到同一句"),
]


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t, sync_playwright() as pw:
        app = srv.App(pathlib.Path(t) / "data")
        app.settings.update({"setup_done": True, "tips_seen": True})
        server = srv.make_server(app)
        srv.serve_in_background(server)
        with open(fx.rich_epub(pathlib.Path(t) / "rich.epub"), "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(0)
            book = app.books.add_file(f, size, "rich.epub")["id"]
        for name in ENGINES:
            begin = time.time()
            try:
                engine(pw, name, f"http://127.0.0.1:{server.server_port}", app, book)
            except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                check(f"{name} 測試中斷", False, str(e))
            print(f"     {name} {time.time() - begin:.0f} 秒")
        if "--mutants" in sys.argv and not BAD:
            missed = 0
            only = os.environ.get("ONLY", "")
            for m in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split('|'))]):
                BAD.clear()
                try:
                    engine(pw, m[4] if len(m) > 4 else ENGINES[0], f"http://127.0.0.1:{server.server_port}", app, book, m)
                except Exception as e:  # noqa: BLE001
                    BAD.append(f"中斷 {e}"[:200])
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
        server.shutdown()
        app.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
