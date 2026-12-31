"""書架標題旁的模型狀態：現在在做什麼、接著做什麼（rewrite.py 的 doing、web/prep.js 的 modelState、gr-ui.js 的 teller）。
python3 tests/test_teller.py [引擎…] [--shots 資料夾] [--mutants]。ONLY="程式片段|程式片段" 只跑幾條。"""
import os
import pathlib
import sys
import tempfile
import threading
import time

import caught
import test_flow as tf
from test_flow import ENGINES, Case, sync_playwright
from test_position import BAD, check

import fixtures as fx

HEAD = ".gr-teller>.gr-btn"
SAYS = f"document.querySelector('{HEAD}')?.innerText.replace(/\\s+/g, ' ').trim()"
DOT = f"document.querySelector('{HEAD}').dataset.state"
ROWS = "[...document.querySelectorAll('.gr-pairs>dt')].map((e) => [e.textContent, ...[...e.nextElementSibling.children].map((x) => x.textContent)])"
SHUT = "document.querySelector('.gr-teller>.gr-panel').hidden"


def until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(.02)
    return False


def real(c):
    """真的跑：每一件事開始時都要說，接著做的中間不能閃成沒事。"""
    app, ok, seen = c.app, c.ok, []
    send = app.hub.send
    app.hub.send = lambda kind, **d: (seen.append(d["doing"]) if kind == "doing" else None, send(kind, **d))[1]
    app.rewriter.hub.send = app.hub.send
    app.engine.start()
    ok("模型好了", until(lambda: app.engine.ready, 30), app.engine.message)
    c.ctl(delay=0.004)
    a = c.add(fx.epub(c.tmp / "a.epub", title="First Book", chapters=["One small word after another makes a very long road for us. " * 60], cover=True))
    b = c.add(fx.epub(c.tmp / "b.epub", title="Second Book", chapters=["Another quiet road runs along the river to the old town. " * 60], cover=True))
    d = c.add(fx.epub(c.tmp / "d.epub", title="Third Book", chapters=["The third road is short and it ends beside the grey sea. " * 60], cover=True))
    for i in (a, b, d):
        app.prep.choose(i, "pick", ["B1", "ZH"])
    ok("還沒開始：沒在做什麼", app.rewriter.doing == {}, app.rewriter.doing)
    c.pg.goto(c.base + "/")
    ok("背景處理關著：寫已暫停", c.until(f"{SAYS} === '已暫停'") and c.js(DOT) == "idle", c.js(SAYS))
    app.set_prep(True)
    ok("背景處理：說是哪一本、哪一種", until(lambda: app.rewriter.doing.get("what") == "book") and app.rewriter.doing["book_id"] in (a, b, d) and app.rewriter.doing["level"] in ("B1", "ZH"), app.rewriter.doing)
    ok("書架上馬上變成處理中", c.until(f"{SAYS}.startsWith('處理中')") and c.js(DOT) == "busy", c.js(SAYS))
    ok("一本做完才換下一本，全部做完就沒事了", until(lambda: app.prep.status()["state"] == "done" and app.rewriter.doing == {}, 60), (app.prep.status()["state"], app.rewriter.doing))
    ok("一批接一批的中間不閃成沒事", seen.count({}) <= 2, seen)
    ok("書架上寫待命中", c.until(f"{SAYS} === '待命中'") and c.js(DOT) == "ok", c.js(SAYS))
    c.pg.locator(HEAD).click()
    ok("都做完了", c.js(ROWS) == [["現在：", "沒有在處理"], ["接著：", "都已完成"]], c.js(ROWS))
    # 查字
    c.ctl(delay=0.3)
    t = threading.Thread(target=lambda: app.words.translate("A brand new sentence to translate.", "", app.rewriter, app.packs.pair("en")))
    t.start()
    ok("查字：打開著的那一塊跟著變", c.until(f"{ROWS}[0][1] === '查字'") and c.js(SAYS) == "處理中", (c.js(ROWS), c.js(SAYS)))
    t.join()
    ok("查完回到待命中", c.until(f"{SAYS} === '待命中'"), c.js(SAYS))
    ok("剛連上就拿得到", "doing" in c.js("""new Promise((r) => { const e = new EventSource('/api/events?client=x'); e.onmessage = (m) => { e.close(); r(JSON.parse(m.data)); }; })"""))
    app.hub.send = app.rewriter.hub.send = send
    return a, b, d


def drawn(c, a, b, d):
    """各種狀態怎麼寫：狀態自己給，跟真的跑分開。"""
    app, ok, js, pg = c.app, c.ok, c.js, c.pg
    app.engine.pause()
    c.until(f"{SAYS} === '模型暫停'")
    n = [10 ** 6]
    share = {"B1": [10, 40], "ZH": [40, 40], "A2": [0, 40], "B2": [0, 40], "C1": [0, 40]}
    detail = {str(i): {"mode": "pick", "kinds": ["B1", "ZH"], "level": "B1", "grade": "B2", "plain": False, "view": "", "hold": "", "finished": False, "share": share, "gone": {}} for i in (a, b, d)}
    work = {"state": "work", "books": {str(a): 62}, "detail": detail, "rate": {"simple": .1, "zh": .1}, "book_id": a, "title": "First Book", "percent": 62, "eta_s": 1200, "more": 2, "queue": {str(b): 1, str(d): 2}, "next": {"book_id": b, "title": "Second Book", "eta_s": 7200}}

    def give(engine="ready", doing=None, prep=None, message="模型準備好了", source=0):
        app.hub.send("engine", state=engine, message=message, model="api.example.com:big", source=source)
        app.hub.send("doing", doing=doing or {})
        n[0] += 1
        app.hub.send("prep", **{**work, **(prep or {})}, n=n[0])
        c.rest(150)
        return js(SAYS), js(DOT), js(ROWS)
    book = {"what": "book", "book_id": a, "title": "First Book", "level": "B1"}
    says, dot, rows = give(doing=book)
    ok("正在處理：按鈕上寫整本做了多少", (says, dot) == ("處理中 62%", "busy"), (says, dot))
    ok("現在、接著、再來各一列", rows == [["現在：", "《First Book》", "B1 25%，整本約剩 20 分"], ["接著：", "《Second Book》", "B1，約 2.0 小時"], ["再來：", "還有 1 本"]], rows)
    says, dot, rows = give(doing={"what": "near", "book_id": d, "title": "Third Book", "level": "ZH"})
    ok("正在讀的插進來：背景那本變成接著", says == "處理中" and rows == [["現在：", "《Third Book》", "正在讀的這幾頁，中文"], ["接著：", "《First Book》", "B1，約 20 分"], ["再來：", "還有 2 本"]], (says, rows))
    says, dot, rows = give(doing={"what": "story"}, prep={"state": "done", "book_id": None, "next": None, "more": 0, "queue": {}})
    ok("寫短文，後面沒有了", says == "處理中" and rows == [["現在：", "複習短文"], ["接著：", "都已完成"]], (says, rows))
    says, dot, rows = give("loading", {}, {"state": "wait"}, "模型載入中")
    ok("模型載入中：接著要做的照樣看得到", (says, dot) == ("載入中", "idle") and rows[0] == ["現在：", "停著"] and rows[1][1] == "《First Book》" and rows[2][1] == "還有 2 本", (says, dot, rows))
    says, dot, rows = give("error", {}, {"state": "wait"}, "模型一直當掉：測試用的原因")
    ok("模型出錯：紅點、寫出原因", (says, dot) == ("模型出錯", "bad") and "測試用的原因" in js("document.querySelector('.gr-teller .gr-is-bad')?.textContent ?? ''"), (says, dot))
    top = "[...document.querySelectorAll('.gr-teller>.gr-panel>.gr-sm:not([hidden])')].map((e) => e.textContent).join()"
    give(doing=book)
    ok("正常時不重複按鈕上的話", js(top) == "", js(top))
    give(doing=book, source=3)
    ok("用外部 API：寫是哪一家", js(top) == "用外部 API（api.example.com:big）", js(top))
    says, dot, rows = give(prep={"state": "off", "book_id": None, "next": None, "more": 0, "queue": {}, "books": {}})
    ok("全部暫停中", (says, dot) == ("已暫停", "idle") and rows == [["現在：", "沒有在處理"], ["接著：", "全部暫停中"]], (says, dot, rows))
    ok("沒有寫出 undefined 這類字", js(SAYS) and not [x for x in ("undefined", "NaN", "null") if x in js("document.querySelector('.gr-teller').textContent")])

    # ---- 打開、收起來 ----
    give(doing=book)
    ok("一直開著，內容換了也不會關", js(SHUT) is False)
    pg.keyboard.press("Escape")
    ok("Esc 收起來，焦點回到按鈕", js(SHUT) and js(f"document.activeElement === document.querySelector('{HEAD}')"))
    pg.keyboard.press("Enter")
    ok("鍵盤打得開，狀態報得出來", not js(SHUT) and js(f"document.querySelector('{HEAD}').getAttribute('aria-expanded')") == "true")
    pg.locator(".gr-teller>.gr-panel dd").first.dispatch_event("pointerdown", {"bubbles": True})
    ok("點裡面不會關", not js(SHUT))
    pg.locator(".s-top h1").click()
    ok("點外面收起來", js(SHUT))
    pg.locator(HEAD).click()
    pg.locator(HEAD).click()
    ok("再按一次收起來", js(SHUT))
    js(f"window.hits = 0; document.querySelector('{HEAD}').addEventListener('click', () => window.hits++, {{ once: true }})")
    at = pg.locator(HEAD).bounding_box()
    pg.mouse.move(at["x"] + 40, at["y"] + 14)
    pg.mouse.down()
    give(doing={**book, "level": "ZH"}, prep={"percent": 63})
    pg.mouse.up()
    ok("進度在變的時候按下去也算數", js("window.hits") == 1 and not js(SHUT))
    c.shot("1_open")

    # ---- 放在哪裡 ----
    for w in (1280, 1060, 1000, 860, 700, 390):
        pg.set_viewport_size({"width": w, "height": 900})
        c.rest(120)
        got = js("""() => { const b = document.querySelector('.gr-teller>.gr-btn').getBoundingClientRect(), p = document.querySelector('.gr-teller>.gr-panel').getBoundingClientRect(), f = (x, y) => !!document.elementFromPoint(x, y)?.closest('.gr-teller');
          return { left: Math.abs(p.left - b.left), gap: p.top - b.bottom, right: innerWidth - p.right, wide: document.documentElement.scrollWidth - innerWidth,
            top: [[.1, .1], [.5, .5], [.9, .9], [.1, .9], [.9, .1]].every(([x, y]) => { const at = p.top + p.height * y; return at > innerHeight || f(p.left + p.width * x, at); }) }; }""")
        ok(f"寬 {w}：貼在按鈕下面、整塊看得到、沒有東西疊在上面", got["left"] <= 1 and 7 <= got["gap"] <= 9 and got["right"] >= 0 and got["wide"] <= 0 and got["top"], got)
    c.shot("2_phone")


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    try:
        drawn(c, *real(c))
        errs = [e for e in c.errs if "Failed to load resource" not in e]
        c.ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


UI, CSS, PREP, SHELF = "ui/gr-ui.js", "ui/gr-ui.css", "web/prep.js", "web/shelf.js"
MUTANTS = [
    (SHELF, "const MOST_ROWS = 10;", "const MOST_ROWS = 10 ;", None),
    (SHELF, "if (['hello', 'engine', 'doing'].includes(e.type)) telling();", "", "查字"),
    (PREP, "const line = book ? [...(mine ? [] : [book]),", "const line = book ? [", "正在讀的插進來"),
    (PREP, "total = book ? p.more + (mine ? 0 : 1) : 0", "total = book ? p.more : 0", "正在讀的插進來"),
    (PREP, "filter((k) => share(b.book_id, k) < 100)", "filter(() => true)", "現在、接著、再來"),
    (PREP, "n: mine ? `${book.percent}%` : ''", "n: ''", "按鈕上寫整本"),
    (PREP, "what ? 'busy' : 'ok'", "'ok'", "書架上馬上變成處理中"),
    (PREP, "    message.classList.toggle('gr-is-bad', state === 'bad');\n", "", "模型出錯"),
    (UI, "!(e.target instanceof Node && node.contains(e.target))) open(false);", "false) open(false);", "點外面收起來"),
    (UI, "if (!box.hidden && !(e.target instanceof Node && node.contains(e.target))) open(false);", "if (!box.hidden) open(false);", "點裡面不會關"),
    (UI, "{ open(false); b.focus(); }", "{ b.focus(); }", "Esc 收起來"),
    (UI, "reword(text, says); reword(tail, n);", "b.children[1].replaceWith(text.cloneNode()); b.children[1].textContent = says; b.children[2].textContent = n;", "進度在變的時候"),
    (CSS, ".gr-teller>.gr-panel{position:absolute;z-index:2;", ".gr-teller>.gr-panel{position:absolute;", "整塊看得到"),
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
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
