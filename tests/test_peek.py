"""書卡上的資訊各自收起來、浮出的卡片、封面底邊的藍線（web/shelf.js 的 SHOWS、gr-ui.js 的 peek）。
python3 tests/test_peek.py [引擎…] [--shots 資料夾] [--mutants]。ONLY="程式片段|程式片段" 只跑幾條。"""
import contextlib
import os
import pathlib
import sys
import tempfile
import time

import caught
import test_flow as tf
from test_flow import ENGINES, QUIET, Case, sync_playwright
from test_position import BAD, check

import fixtures as fx

ALL = ["read", "grade", "state", "own", "zh"]
WAIT_MS = 300  # 定案：滑鼠停 0.3 秒才跳出來
OPEN = "document.querySelectorAll('.gr-peek:not([hidden])').length"
# 每一樣資訊在哪裡：書卡上（on）還是卡片裡（in），都沒有是空的
WHERE = """(id) => {
  const book = document.querySelector(`[data-book="${id}"]`), at = (e) => (!e || e.closest('[hidden]:not(.gr-peek)') ? '' : e.closest('.gr-peek') ? 'in' : 'on');
  const told = [...book.querySelectorAll('.gr-peek .gr-join')].map((e) => e.innerText || e.textContent).join();
  return { read: told ? 'in' : book.querySelector('.gr-band-read') ? 'on' : '', grade: at(book.querySelector('.s-grade')), state: at(book.querySelector('.gr-trio-set')), own: at(book.querySelector('.gr-rungs[aria-label^="用哪個難度打開"]')), zh: at(book.querySelector('.gr-rungs[aria-label$="翻譯的難度"]')) };
}"""


def cards(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    app = c.app
    app.engine.pause()
    ids = [c.add(fx.epub(c.tmp / f"{i}.epub", title=f"Book {i}", chapters=[f"The book number {i} has its own words, and they are not the same. " * 40], cover=True)) for i in range(7)]
    app.books.set_state(ids[0], {"position": {"cfi": "", "fraction": 0.42}})
    app.settings.update({"prep": True})
    for i in ids:
        app.prep.choose(i, "pick", ["B1", "ZH"])
    real, work = app.prep.status, {}

    def status():
        """假裝模型正在做其中一本：真的做一下子就做完，看不到。"""
        st = real()
        if work:
            st.update(state="work", book_id=work["id"], more=2, queue={x: n for n, x in enumerate([i for i in ids if i != work["id"]][:2], 1)}, title="Book", percent=5, eta_s=60)
        return st
    app.prep.status = status
    work["id"] = ids[0]
    cover = lambda i: pg.locator(f'[data-book="{i}"] .gr-cover')
    where = lambda i: js(WHERE, i)
    saved = lambda: app.settings.get("shelf_hide")

    def start(*hide, page=pg):
        app.settings.update({"shelf_hide": list(hide)})
        page.goto(c.base + "/")
        page.wait_for_function("document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-rungs').length > 7 && !document.querySelector('.gr-trio-now').textContent.includes('還沒')")
        page.wait_for_timeout(200)

    # ---- 沒有收起來的東西 ----
    pg.set_viewport_size({"width": 1100, "height": 900})
    start()
    first, last = ids[0], js("[...document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-book')].map((e) => +e.dataset.book)")
    order, cols = last, js("getComputedStyle(document.querySelector('.gr-books')).gridTemplateColumns.split(' ').length")
    ok("預設全部在書卡上", where(first) == dict.fromkeys(ALL, "on"), where(first))
    cover(first).hover()
    c.rest(WAIT_MS + 300)
    ok("沒有收起來的：停著也不跳卡片", js(OPEN) == 0)
    LAMPS = "[...document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-lamp')].map((e) => [+e.closest('.gr-book').dataset.book, e.hidden ? '' : 'busy' in e.dataset ? 'busy' : 'wait'])"
    lamps = lambda: {i: v for i, v in js(LAMPS)}
    ok("燈號：正在處理的藍、排隊的灰", lamps()[first] == "busy" and lamps()[order[1]] == "wait", lamps())
    ok("燈號是書名的第一個字，跟第一行對齊；沒有燈的書名從最左邊開始", js("""(() => {
      const edge = (n) => { const r = document.createRange(); r.selectNodeContents(n.lastChild); const [a, b] = r.getClientRects(), o = n.getBoundingClientRect(); return [a.left - o.left, b ? b.left - o.left : 0, a.top + a.height / 2]; };
      return [...document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-name')].every((n) => { const e = n.querySelector('.gr-lamp'), r = e.getBoundingClientRect(), [x, x2, mid] = edge(n);
        return Math.abs(x2) < 1 && (e.hidden ? Math.abs(x) < 1 : Math.abs(x - 16) < 1 && r.left === n.getBoundingClientRect().left && r.width === 8 && Math.abs(r.top + 4 - mid) <= 2); });
    })()"""))

    # ---- 開關 ----
    pg.get_by_role("button", name="書卡上要顯示什麼").click()
    pg.wait_for_selector("dialog[open]")
    c.rest(100)
    c.shot("1_switches")
    names = js("[...document.querySelectorAll('dialog .gr-sw')].map((e) => [e.getAttribute('aria-label'), e.getAttribute('aria-checked')])")
    ok("五樣各一個開關，都開著", [n for n, _ in names] == ["閱讀進度", "原文難度", "處理狀態", "改寫的難度", "翻譯的難度"] and {v for _, v in names} == {"true"}, names)
    for k, what in enumerate(ALL):
        pg.locator("dialog .gr-sw").nth(k).click()
        ok(f"關掉第 {k + 1} 個：只有它進卡片", where(first) == {**dict.fromkeys(ALL, "on"), what: "in"}, where(first))
        ok(f"關掉第 {k + 1} 個：存起來了", until("true") and fx_until(lambda: saved() == [what]), saved())
        pg.locator("dialog .gr-sw").nth(k).click()
        ok(f"再打開第 {k + 1} 個：回到書卡上", where(first) == dict.fromkeys(ALL, "on") and fx_until(lambda: saved() == []), (where(first), saved()))
    pg.keyboard.press("Escape")

    # ---- 全部收起來 ----
    start(*ALL)
    ok("全部收起來：書卡上沒有空的框", js("[...document.querySelectorAll('.gr-book>.gr-tile')].filter((e) => e.offsetHeight).length") == 0)
    ok("重新打開頁面還是收著", where(first) == dict.fromkeys(ALL, "in"), where(first))
    line = lambda: [i for i, v in lamps().items() if v == "busy"]
    ok("狀態收起來，燈號照樣在", line() == [first] and lamps()[order[1]] == "wait", lamps())
    work["id"] = order[1]
    start(*ALL)
    ok("換一本做，藍燈跟著換", line() == [order[1]], (line(), order))

    cover(order[0]).hover(position={"x": 30, "y": 40})
    c.rest(WAIT_MS - 200)
    ok("還沒停到 0.3 秒：不跳", js(OPEN) == 0)
    ok("停到 0.3 秒：跳出來", until(f"{OPEN} === 1", 2))
    c.rest(200)
    c.shot("2_card")
    # 從封面移到卡片：經過中間的空隙不能收起來
    r = js("(() => { const p = document.querySelector('.gr-peek:not([hidden])').getBoundingClientRect(), b = document.querySelector('.gr-peek:not([hidden])').parentElement.getBoundingClientRect(); return [b.right, p.left, p.top, p.width, b.width]; })()")
    ok("卡片跟書一樣寬、隔 16", abs(r[1] - r[0] - 16) < 1 and abs(r[3] - r[4]) < 1, r)
    pg.mouse.move(r[0] + 8, r[2] + 30)
    c.rest(100)
    pg.mouse.move(r[1] + 20, r[2] + 30)
    c.rest(150)
    ok("滑鼠移到卡片上還在", js(OPEN) == 1)
    pg.locator(f'[data-book="{order[0]}"] .gr-peek .gr-rung').filter(has_text="C1").first.click()
    ok("卡片裡選難度照樣有用", fx_until(lambda: app.books.state(order[0]).get("level") == "C1") and js(OPEN) == 1, app.books.state(order[0]))
    pg.locator(f'[data-book="{order[0]}"] .gr-peek .gr-trio-set').click()
    ok("卡片裡〔要處理什麼〕打得開", until("!!document.querySelector('dialog[open]')"))
    pg.keyboard.press("Escape")
    until("!document.querySelector('dialog[open]')")
    pg.mouse.move(3, 3)
    c.rest(150)
    ok("滑鼠離開就收起來", js(OPEN) == 0)
    cover(order[0]).hover()
    c.rest(100)
    pg.mouse.move(3, 3)
    c.rest(WAIT_MS + 200)
    ok("只是經過：不跳", js(OPEN) == 0)
    over, name = cover(order[0]).bounding_box(), pg.locator(f'[data-book="{order[0]}"] .gr-name').bounding_box()  # 位置先量好：機器忙的時候，兩次之間隔太久就不算「經過」
    pg.mouse.move(over["x"] + 40, over["y"] + 60)
    pg.mouse.move(name["x"] + 40, name["y"] + 10)
    c.rest(WAIT_MS + 200)
    ok("經過封面、停在書名上：不跳", js(OPEN) == 0)
    pg.mouse.move(3, 3)
    # 最右邊那一本
    end = order[cols - 1]
    cover(end).hover()
    ok("最右邊那一本：卡片放左邊，不多出一截", until(f"{OPEN} === 1", 2) and js("(() => { const e = document.querySelector('.gr-peek:not([hidden])'), r = e.getBoundingClientRect(), b = e.parentElement.getBoundingClientRect(); return r.right < b.left && document.documentElement.scrollWidth <= innerWidth; })()"))
    c.rest(200)
    c.shot("3_right")
    pg.keyboard.press("Escape")
    ok("Esc 收起來", js(OPEN) == 0)
    pg.mouse.move(3, 3)
    # 畫面底下放不下：往上挪，箭頭還是指著封面
    pg.set_viewport_size({"width": 1100, "height": 860})
    cover(order[0]).hover()
    until(f"{OPEN} === 1", 2)
    r = js("(() => { const r = document.querySelector('.gr-peek:not([hidden])').getBoundingClientRect(); return [r.top, r.height]; })()")
    pg.mouse.move(3, 3)
    pg.set_viewport_size({"width": 1100, "height": round(r[0] + r[1] - 40)})   # 高度照這張卡片算，一定放不下 40；寫死的話卡片矮一點就剛好放得下，等於沒測
    at = cover(order[0]).bounding_box()
    pg.mouse.move(at["x"] + 40, at["y"] + 30)   # 不用 hover()：它會先把封面捲到看得見的地方
    until(f"{OPEN} === 1", 2)
    low = js("(() => { const e = document.querySelector('.gr-peek:not([hidden])'), r = e.getBoundingClientRect(), t = e.firstElementChild.getBoundingClientRect(), b = e.parentElement.querySelector('.gr-cover').getBoundingClientRect(), y = (t.top + t.bottom) / 2; return [r.bottom <= innerHeight, r.top >= document.querySelector('.s-head').getBoundingClientRect().bottom, y > b.top && y < Math.min(b.bottom, innerHeight), r.bottom, r.top, y]; })()")
    ok("畫面矮：卡片整張看得到，箭頭指著封面", all(low[:3]), low)
    pg.mouse.move(3, 3)
    pg.set_viewport_size({"width": 1100, "height": 900})
    # 鍵盤
    find = pg.locator(".s-find")
    find.focus()
    ok("用程式把焦點放上去不算鍵盤", js(OPEN) == 0)
    for _ in range(40):
        pg.keyboard.press("Tab" if c.name != "webkit" else "Alt+Tab")
        if js("document.activeElement.matches('.gr-cover')"):
            break
    ok("用鍵盤移到封面：馬上打開", js("document.activeElement.matches('.gr-cover')") and js(OPEN) == 1, js("document.activeElement.className"))
    for _ in range(30):
        pg.keyboard.press("Tab" if c.name != "webkit" else "Alt+Tab")
        if js("!!document.activeElement.closest('.gr-peek')"):
            break
    ok("鍵盤移得進卡片", js("!!document.activeElement.closest('.gr-peek')") and js(OPEN) == 1)
    was = js("document.activeElement.closest('.gr-book').dataset.book")
    for _ in range(30):
        pg.keyboard.press("Tab" if c.name != "webkit" else "Alt+Tab")
        if js("document.activeElement.closest('.gr-book')?.dataset.book") != was:
            break
    ok("移到下一本：換成下一本的", js(OPEN) == 1 and js("document.querySelector('.gr-peek:not([hidden])').parentElement.dataset.book") != was)

    # ---- 電腦上的圓圈 ----
    ok("電腦上沒有「⋯」", js("[...document.querySelectorAll('.gr-read')].every((e) => getComputedStyle(e).display === 'none')"))
    start("grade")
    pg.mouse.move(3, 3)
    cover(first).click(position={"x": 8, "y": 8})
    ok("點封面打開書", until("location.pathname.startsWith('/read/')"))

    # ---- 手指 ----
    if c.name == "firefox":  # Playwright 的 Firefox 不能當成手機
        return
    pg.goto("about:blank")  # 剛才打開過書，位置會被存成書裡的
    c.rest(500)
    app.books.set_state(first, {"position": {"cfi": "", "fraction": 0.42}})
    app.settings.update({"shelf_rows": 10})  # 七本都在同一頁
    with contextlib.closing(c.br.new_context(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True, locale="zh-TW")) as ctx:
        c.spoil(ctx)
        ph = ctx.new_page()
        ph.on("pageerror", lambda e: c.errs.append(str(e)) if not any(x in str(e) for x in QUIET) else None)
        dots = lambda: ph.evaluate("[...document.querySelectorAll('.gr-read')].filter((e) => getComputedStyle(e).display !== 'none').map((e) => e.textContent)")
        start(page=ph)
        ok("手機、沒有收起來的：沒有「⋯」", dots() == [], dots())
        ok("讀到哪裡：封面底邊的色帶", ph.evaluate("(() => { const e = [...document.querySelectorAll('.gr-band-read')].find((x) => !x.hidden), a = e.getBoundingClientRect(), b = e.parentNode.getBoundingClientRect(); return [document.querySelectorAll('.gr-band-read:not([hidden])').length, Math.round(100 * e.firstChild.getBoundingClientRect().width / a.width), a.width === b.width, a.bottom === b.bottom].join(); })()") == "1,42,true,true")
        start("grade", page=ph)
        shown = ph.evaluate("document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-book').length")
        ok("手機、有收起來的：每本都有「⋯」", dots() == ["⋯"] * shown, dots())
        ph.touchscreen.tap(*ph.evaluate("(() => { const r = document.querySelectorAll('.gr-read')[1].getBoundingClientRect(); return [r.x + 18, r.y + 18]; })()"))
        ph.wait_for_timeout(200)
        ok("點圓圈打開卡片，不是打開書", ph.evaluate(OPEN) == 1 and ph.url.rstrip("/") == c.base, ph.url)
        fits = ph.evaluate("(() => { const r = document.querySelector('.gr-peek:not([hidden])').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && document.documentElement.scrollWidth <= innerWidth; })()")
        ok("手機：卡片整張在畫面裡", fits)
        if tf.SHOTS:
            ph.screenshot(path=str(tf.SHOTS / f"{c.name}_4_phone.png"))
        ph.touchscreen.tap(*ph.evaluate("(() => { const r = document.querySelectorAll('.gr-read')[1].getBoundingClientRect(); return [r.x + 18, r.y + 18]; })()"))
        ok("再點一下收起來", ph.evaluate(OPEN) == 0)
        ph.touchscreen.tap(*ph.evaluate("(() => { const r = document.querySelectorAll('.gr-read')[1].getBoundingClientRect(); return [r.x + 18, r.y + 18]; })()"))
        ph.locator(".s-part h2").first.tap(position={"x": 200, "y": 5}, force=True)
        ph.wait_for_timeout(150)
        ok("點外面收起來", ph.evaluate(OPEN) == 0)
        ph.locator(".gr-cover").nth(1).tap(position={"x": 40, "y": 40})
        ph.wait_for_url("**/read/*")
        ok("點封面照樣打開書", "/read/" in ph.url)


def fx_until(fn, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(.05)
    return False


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    try:
        cards(c)
        errs = [e for e in c.errs if "Failed to load resource" not in e]
        c.ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


SHELF, UI, CSS, READY = "web/shelf.js", "ui/gr-ui.js", "ui/gr-ui.css", "web/ready.js"
MUTANTS = [   # 最後一格＝只能用哪一種瀏覽器看（手機那幾頁 Firefox 做不出來）
    (SHELF, "const MOST_ROWS = 10;", "const MOST_ROWS = 10 ;", None),
    (UI, "const PEEK_MS = 300,", "const PEEK_MS = 0,", "還沒停到"),
    (UI, "const PEEK_MS = 300,", "const PEEK_MS = 3000,", "停到 0.3 秒"),
    (UI, "if (peeking === me || !has()) return;", "if (peeking === me) return;", "停著也不跳"),
    (UI, "    x.addEventListener('pointerleave', () => clearTimeout(timer));\n", "", "停在書名上"),
    (UI, "if (e.pointerType === 'mouse') me.close(); });", "});", "滑鼠離開就收起來"),
    (UI, "h.right + gap + w > document.documentElement.clientWidth - PEEK_EDGE", "false", "最右邊那一本"),
    (UI, "Math.min(h.top, innerHeight - PEEK_EDGE - tall)", "h.top", "畫面矮"),
    (UI, "if (keyed) me.open();", "", "用鍵盤移到封面"),
    (UI, "if (e.key === 'Escape' && !document.querySelector('dialog[open]')) peeking?.close();", "", "Esc 收起來"),
    (UI, "if (beside(e)) peeking.close();", "", "點外面收起來", "chromium"),
    (CSS, ".gr-lamp{display:inline-block;", ".gr-lamp{display:block;", "書名的第一個字"),
    (CSS, ".gr .gr-read{display:none;", ".gr .gr-read{", "電腦上沒有"),
    (CSS, " .gr .gr-read[data-more]{display:grid;cursor:pointer}", "", "每本都有", "chromium"),
    (UI, "bar.style.width = `${percent}%`;", "", "封面底邊的色帶", "chromium"),
    (CSS, ".gr-peek::before{content:\"\";", ".gr-peek::before{", "滑鼠移到卡片上還在"),
    (SHELF, "lamp.hidden = !light;", "", "燈號"),
    (SHELF, "lamp.toggleAttribute('data-busy', light === 'busy');", "", "正在處理的藍"),
    (READY, "at: prep.queue?.[id], last: prep.more, waits: true };", "at: prep.queue?.[id], last: prep.more };", "排隊的灰"),
    (SHELF, "    for (const x of values.shelf_hide) away.add(x);", "", "還是收著"),
    (SHELF, "      keep({ shelf_hide: [...away] });\n", "", "存起來了"),
    (SHELF, "if (read !== null && away.has('read')) tucked.push(readTile(read));", "", "只有它進卡片"),
    (READY, "    for (const x of [node, more]) x.hidden = ![...x.children].some((e) => !e.hidden);", "", "沒有空的框"),
]


if __name__ == "__main__":
    if tf.SHOTS:
        tf.SHOTS.mkdir(parents=True, exist_ok=True)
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
            for m in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
                BAD.clear()
                once(m[4] if len(m) > 4 else ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
