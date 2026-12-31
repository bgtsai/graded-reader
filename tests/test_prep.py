"""背景處理：段落跟瀏覽器切的一樣、順序、讓路、範圍、跳過哪些書、自動結束與睡眠、畫面。
python3 tests/test_prep.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段" 只跑幾個）] [--books 解開的 EPUB 資料夾…]"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import paras, segment  # noqa: E402
from graded_reader.packs import EN, PAIR  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

TRICKY = '''<?xml version="1.0" encoding="utf-8"?><!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>t</title><style>p{margin:0}</style></head><body>
<p>Plain&#160;text with an &amp; and a caf\u00e9\u2014dash.<sup><a href="#n">12</a></sup> After.</p><p>A star<a href="#x">*</a> and <a href="#y">b</a> and <sup>2</sup> and <sub><a href="#q">a</a></sub>.</p>
<div>loose text <p>inside</p> tail</div><blockquote>Quote<br/>one break</blockquote><p>Three<br/>line<br/>poem</p><table><tr><td>cell</td></tr></table>
<section><h2>Title</h2><div><span>In a <!-- hidden -->span</span><script>var x=1;</script></div></section><ul><li>One</li><li><p>Two</p></li></ul>
<p><![CDATA[Raw <text> here]]></p><p>   </p><aside><p>Aside text</p></aside><header><p>No</p></header><pre>code</pre><p><svg xmlns="http://www.w3.org/2000/svg"><text>draw</text></svg>Pic</p></body></html>'''
LOOSE = '<html><head><title>t</title></head><body><p>First &nbsp;one<p>Second <b>bold</p><div>Third<br>line</div><ul><li>a<li>b</ul><p>End &mdash; now<img src=x></body></html>'
PARSE = """([r, xml]) => { const d = new DOMParser().parseFromString(r, xml ? 'application/xhtml+xml' : 'text/html'); if (d.querySelector('parsererror')) return ['讀不過']; return paragraphs(d).map(paraText); }"""


def parity(pw, name):
    """段落要跟頁面切的一模一樣。"""
    code = (ROOT / "web/reader/paras.js").read_text(encoding="utf-8").replace("export ", "")
    code = code.replace("import { rawAt, rawOf, shownAt } from '../hanzi.js';", "const rawOf = (n) => n.data, rawAt = (n, at) => at, shownAt = rawAt;")  # 沒有換過簡繁
    br = getattr(pw, name).launch()
    pg = br.new_page()
    pg.add_script_tag(content=code + ";Object.assign(window, { paragraphs, paraText });")
    norm = lambda xs: [segment.normal(x) for x in xs]
    both = lambda raw, xml=True: (norm(paras.paragraphs(raw.encode())), norm(pg.evaluate(PARSE, [raw, xml])))
    a, b = both(TRICKY)
    check(f"{name} 段落跟瀏覽器一樣：各種寫法", a == b and len(a) > 8, [x for x in zip(a, b) if x[0] != x[1]] or (len(a), len(b), a, b))
    a, b = both(LOOSE, False)
    check(f"{name} 段落跟瀏覽器一樣：不合規定的 HTML", a == b and len(a) == 6, (a, b))
    import zipfile
    with tempfile.TemporaryDirectory() as t:
        with zipfile.ZipFile(fx.rich_epub(pathlib.Path(t) / "r.epub", unique=True, short=True)) as z:
            a, b = both(z.read("OEBPS/text/c1.xhtml").decode())
    check(f"{name} 段落跟瀏覽器一樣：測試書", a == b and len(a) > 30, (len(a), len(b)))
    if "--books" in sys.argv:
        for folder in sys.argv[sys.argv.index("--books") + 1:]:
            wrong = [f.name for f in sorted(pathlib.Path(folder).rglob("*.xhtml")) if (lambda r: r[0] != r[1])(both(f.read_text(encoding="utf-8")))]
            check(f"{name} 段落跟瀏覽器一樣：{folder}", not wrong, wrong)
    br.close()


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp)
    try:
        steps(c)
        c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e and "Load failed" not in e], c.errs[:4])  # 後者：換頁時正在問進度的請求被切斷
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def steps(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    until = lambda fn, s=15: fx_until(fn, s)

    def sent(first=0):
        p = pathlib.Path(str(c.tmp / "ctl.json") + ".log")
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        return [r for r in rows if r.get("request") and not r["warm"]][first:]

    def batches(first=0):
        return app.db.all("SELECT id, book_id, level, stage, status, source FROM batch WHERE id>? ORDER BY id", (first,))
    a = c.add(fx.rich_epub(c.tmp / "a.epub", unique=True, short=True))
    b = c.add(fx.epub(c.tmp / "b.epub", title="Second", chapters=[f"The second book has its own words in part {n}, and they are not the same. " * 12 for n in range(6)]))
    pic = c.add(fx.epub(c.tmp / "p.epub", title="Dutch", lang="nl", chapters=["Dit is een heel ander boek met andere woorden erin. " * 20]))
    a, b, pic = (x["id"] if isinstance(x, dict) else x for x in (a, b, pic))
    app.settings.update({"batch_words": 100, "mode": "compare", "compare_left": "zh", "compare_right": "simple"})
    texts = [t for sec in paras.of_book(app.books.file(a)) for t in sec]
    keys = [segment.key_of(t, EN) for t in texts]
    secs = [len(x) for x in paras.of_book(app.books.file(a))]

    # ---- 從中途開始、順序 ----
    start = secs[0] + 20  # 第二章中間
    app.db.run("UPDATE person_book SET read_at=? WHERE book_id=?", (time.time(), a))
    app.books.set_state(a, {"prep_at": keys[start], "position": {"fraction": 0.5}})
    c.ctl(delay=0)
    app.engine.start()
    until(lambda: app.engine.ready)
    ok("關著時什麼都不做", not sent() and app.prep.status()["state"] == "off" and not app.prep.busy())
    app.set_prep(True)
    ok("頁面沒開也會開始", until(lambda: app.prep.status()["state"] == "work" and sent()), app.prep.status())
    ok("還沒做完：不自動結束", app.prep.busy())
    ok("整個書架做完", until(lambda: app.prep.status()["state"] == "done", 90), app.prep.status())
    rows = batches()
    order = []
    for r in rows:
        if r["book_id"] == a and r["level"] == "B1":
            order += [k for k, _, _ in json.loads(r["source"]) if not order or order[-1] != k]
    at = [keys.index(k) for k in dict.fromkeys(order) if keys.count(k) == 1]  # 測試書有重複的段落，看不出是哪一段的不算
    chap = lambda i: 0 if i < secs[0] else 1 if i < secs[0] + secs[1] else 2
    runs = [x for i, x in enumerate(map(chap, at)) if not i or x != chap(at[i - 1])]
    ok("從目前位置往後開始", at[0] in range(start, start + 8), (start, at[:3]))
    ok("這一章後面 → 這一章前面 → 後面的章 → 前面的章", runs == [1, 2, 0] and at.index(min(i for i in at if chap(i) == 1)) > at.index(max(i for i in at if chap(i) == 1)), runs)
    ok("先做最近讀的那本，再做另一本", [r["book_id"] for r in rows].index(b) > max(i for i, r in enumerate(rows) if r["book_id"] == a) and pic not in {r["book_id"] for r in rows}, [r["book_id"] for r in rows])
    kinds = [r["level"] for r in rows if r["book_id"] == a]
    ok("改寫和中文輪流", set(kinds) == {"B1", "ZH"} and max(len(list(g)) for _, g in __import__("itertools").groupby(kinds)) <= 4, kinds)
    ok("沒有重做同一段", len(at) == len(set(at)) and all(r["status"] == "ok" for r in rows), [r["status"] for r in rows if r["status"] != "ok"])
    ok("每一段都有了", all(app.rewriter.has(k, "ZH", PAIR) for k, t in zip(keys, texts) if segment.words(t, EN)) and all(app.rewriter.has(k, "B1", PAIR) for k, t in zip(keys, texts) if segment.words(t, EN) >= segment.MIN_WORDS))
    ok("做完就不擋自動結束", until(lambda: not app.prep.busy(), 3))

    # ---- 開書：整本都直接是改寫 ----
    app.books.set_state(a, {"position": None})
    n = len(sent())
    c.open(a)
    c.until("F.ch?.paras && S().kind !== 'busy'", 10)
    ok("開書不用再等、不用再送", c.until("S().kind === 'ok' || S().green", 5) and not [r for r in sent(n) if r["level"] in ("B1", "ZH")], (js("S()"), [r["level"] for r in sent(n)]))
    where = app.books.state(a).get("prep_at")
    ok("記住目前看到哪一段", where in keys, where)

    # ---- 換難度：從目前位置重新來，中文不重做 ----
    c.ctl(delay=0.03)  # 太快的話，下面要跳過去的那一章背景已經先做好了，沒有東西要讓
    last = batches()[-1]["id"]
    pg.keyboard.press("]")
    until(lambda: app.prep.status()["state"] == "work", 5)
    until(lambda: [r for r in batches(last) if r["stage"] == "book"], 20)
    ok("換難度後照新的難度做，中文不重翻", {r["level"] for r in batches(last) if r["stage"] == "book"} == {"B2"}, batches(last)[:3])

    # ---- 讓路 ----
    until(lambda: app.rewriter._running and app.rewriter._running["stage"] == "book", 10)
    begin = time.monotonic()
    got = app.words.translate("A brand new sentence to translate.", "", app.rewriter, PAIR)
    ok("查字插隊", got["zh"] and time.monotonic() - begin < 1.5, time.monotonic() - begin)
    was = app.rewriter._running
    c.ctl(delay=0.6)  # 夠慢，而且要等新的一批：正在做的那批還是照舊的快慢，慢的機器上會在頁面跳過去之前做完
    working = lambda: until(lambda: app.rewriter._running and app.rewriter._running is not was and app.rewriter._running["stage"] == "book", 20)
    stopped = lambda why: until(lambda: [r for r in app.db.all("SELECT reason FROM batch WHERE stage='book' AND status='interrupted'") if r["reason"] == why], 3)
    working()
    js("T.v.goTo('OEBPS/text/c3.xhtml')")
    ok("跳到還沒做的地方：背景那一批馬上讓開", bool(stopped("目前頁要先做")), app.db.all("SELECT id, level, stage, status, reason, words, seconds FROM batch ORDER BY id DESC LIMIT 6"))
    c.ctl(delay=0.004)
    ok("跳到還沒做的地方：那一頁先做", c.until("S().green || S().kind === 'ok'", 8), js("S()"))
    last = batches()[-1]["id"]
    until(lambda: [r for r in batches(last) if r["stage"] == "book" and r["book_id"] == a], 20)
    r = next((r for r in batches(last) if r["stage"] == "book" and r["book_id"] == a), None)
    ok("背景接著從新的位置做", r and chap(keys.index(json.loads(r["source"])[0][0])) == 2, r and r["source"][:80])

    # ---- 閱讀頁的設定 ----
    pg.mouse.move(300, 300)
    pg.mouse.move(400, 3)
    c.rest(350)
    pg.locator('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"])').click()
    pg.locator('.gr-side .gr-sides-item[data-at="gr_simple"]').click()
    c.rest(300)
    js("[...document.querySelectorAll('.gr-side h4')].find((e) => e.textContent === '背景處理').scrollIntoView()")
    ok("面板寫正在做哪本", c.until("/處理中《.+》\\d+%，約剩/.test(document.querySelector('.gr-side .gr-sides-pane:not([hidden])').innerText)", 5), js("document.querySelector('.gr-side .gr-sides-pane:not([hidden])').innerText")[:300])
    ok("沒有東西超出面板", js("(() => { const g = document.querySelector('.gr-side .gr-sides-pane:not([hidden])'), r = g.getBoundingClientRect(); return [...g.querySelectorAll('*')].filter((e) => e.offsetParent && e.getBoundingClientRect().right > r.right + 0.5).length })()") == 0)
    c.shot("1_reader")
    c.ctl(delay=0.6)  # 夠慢，按下去的時候才一定還在做同一批
    was = app.rewriter._running
    until(lambda: app.rewriter._running and app.rewriter._running is not was and app.rewriter._running["stage"] == "book", 10)
    pg.get_by_role("switch", name="背景處理").click()
    ok("關掉時正在做的那一批也停", bool(stopped("不用準備這本了")))
    n = len(sent())
    ok("關掉就停", app.settings.get("prep") is False and until(lambda: not (app.rewriter._running and app.rewriter._running["stage"] == "book"), 2))
    c.rest(500)
    ok("停了就不再送", len(sent()) - n <= 1, len(sent()) - n)

    # ---- 選書頁 ----
    c.ctl(delay=0.004)
    app.set_prep(True)
    pg.goto(c.base + "/")
    tile = lambda i: pg.locator(f'[data-book="{i}"] .gr-ready')
    rows = lambda i: js(fx.CARD, i)["rows"]
    ok("書架上每本寫出做了哪幾種、各做多少", c.until("document.querySelectorAll('.gr-rung').length > 3", 8) and {x[1] for x in rows(a)} >= {"B1", "B2", "中文"} and [x[2] for x in rows(a) if x[1] == "中文"] == ["✓"], rows(a))
    ok("以前做過、現在不用做的是淺藍；要做的是藍的", {x[1]: x[0] for x in rows(a)}["B1"] in ("wait", "ok") and {x[1]: x[0] for x in rows(a)}["B2"] in ("busy", "ok"), rows(a))
    ok("不是英文的書不寫", not tile(pic).count())
    levels = lambda i: [x[1] for x in rows(i) if x[1] != "原文"]
    ok("每一級固定都列，沒有跑的不寫數字", levels(a) == levels(b) == ["A2", "B1", "B2", "C1", "中文"] and ["none", "C1", ""] in rows(b), rows(b))
    c.shot("3_shelf")
    box = pg.locator(f'[data-book="{a}"] .gr-trio-set').bounding_box()
    js("window.hits = 0; document.querySelector('.gr-trio-set').addEventListener('click', (e) => { window.hits++; e.stopImmediatePropagation(); }, { capture: true, once: true })")
    c.ctl(delay=0.004)
    pg.mouse.move(box["x"] + 20, box["y"] + 14)
    pg.mouse.down()
    c.rest(500)
    pg.mouse.up()
    ok("進度在變的時候按下去也算數", js("window.hits") == 1)
    want = lambda i=a: app.prep.status()["detail"][i]
    # 逐本決定
    top = pg.locator("dialog").last
    c.rest(600)  # 剛打開的頁面還會重畫一次書架
    c.until("/\\d+%/.test(document.querySelector('.gr-ready')?.innerText)", 3)
    tile(a).locator('.gr-trio-set').click()
    seen = lambda: js("[...document.querySelectorAll('.r-list>li:not([hidden])')].map((x) => x.querySelector('.gr-sw').getAttribute('aria-label') + (x.querySelector('[aria-checked=true]') ? ' 開' : ' 關'))")  # noqa: E731
    ok("按下去：只列看得到的那幾份，都開著；沒有三檔可以選", c.until("document.querySelector('.r-list>li')", 3) and sorted(seen()[:2]) == ["中文翻譯 開", "改寫 B2 開"] and all(x.endswith("關") for x in seen()[2:]) and not top.locator(".gr-seg").count(), seen())
    top.locator("#r-add-lang").select_option("own")
    top.locator("#r-add-level").select_option("A2")
    ok("加一種：先寫大約多久、不用錢", "整本約" in top.inner_text() and "不用錢" in top.inner_text(), top.inner_text())
    top.get_by_role("button", name="加入", exact=True).click()
    ok("加了 A2：變成自己選，原本的照留", until(lambda: want()["mode"] == "pick" and sorted(want()["kinds"]) == ["A2", "B2", "ZH"]), want())
    top.get_by_role("switch", name="改寫 B2", exact=True).click()
    until(lambda: sorted(want()["kinds"]) == ["A2", "ZH"])
    ok("只做選的那幾種", until(lambda: app.rewriter._running and app.rewriter._running["stage"] == "book" and app.rewriter._running["level"] == "A2", 15), app.rewriter._running and app.rewriter._running["level"])
    ok("對話框寫還要多久，數字自己更新", c.until("/A2[^]*做好 [1-9]\\d?%，還要約/.test(document.querySelector('.r-list').innerText)", 10), js("document.querySelector('.r-list').innerText"))
    c.shot("4_choose")
    for name in ("改寫 A2", "中文翻譯"):
        top.get_by_role("switch", name=name, exact=True).click()
        c.rest(200)
    ok("全部關掉：停下來、換別本", until(lambda: want()["mode"] == "off" and want()["kinds"] == [] and a not in [x["id"] for x in app.prep._wanted(app.prep._list)]) and until(lambda: not (app.rewriter._running and app.rewriter._running["stage"] == "book" and app.rewriter._running["plan"].book_id == a)), want())
    top.locator("#r-view-0-level").select_option("B1")
    c.rest(400)
    ok("全部關掉之後換單頁：列出來，不會自己打開", until(lambda: "改寫 B1 關" in seen()) and want()["mode"] == "off", (seen(), want()))
    top.get_by_role("switch", name="改寫 B1", exact=True).click()
    until(lambda: want()["kinds"] == ["B1"])
    top.locator("#r-view-0-level").select_option("B2")
    ok("再換一份：新的打開、不再看的關掉", until(lambda: want()["kinds"] == ["B2"]), (seen(), want()))
    app.prep.choose(a, "auto", [])
    until(lambda: want()["mode"] == "auto" and want()["kinds"] == ["B2", "ZH"])
    c.ctl(delay=0.8)  # 夠慢，下面看按鈕的時候一定還沒做完
    top.locator("#r-add-lang").select_option("own")
    top.locator("#r-add-level").select_option("C1")
    top.get_by_role("button", name="加入", exact=True).click()
    until(lambda: "C1" in want()["kinds"])
    app.set_prep(False)
    app.prep.tell()
    ok("全部暫停時選：說清楚、可以直接開始", c.until("/現在暫停著/.test(document.querySelector('dialog').innerText)", 5), js("document.querySelector('dialog').innerText"))
    pg.keyboard.press("Escape")
    c.until("!document.querySelector('dialog')", 2)

    # ---- 一本的〔開始〕〔暫停〕、全部的三顆按鈕 ----
    app.books.set_state(a, {"level": "C1"})
    app.prep.choose(a, "auto", [])
    app.prep.choose(b, "pick", ["A2", "B2", "C1"])
    state = lambda i: js("(i) => { const e = document.querySelector(`[data-book='${i}'] .gr-trio`); return [e.children[1].textContent, { play: '開始', pause: '暫停' }[e.children[2].dataset.icon]].join() }", i)
    says = lambda **w: until(lambda: all(state({"a": a, "b": b}[k]) == v for k, v in w.items()), 5)
    both = lambda: (state(a), state(b), {i: want(i)["hold"] for i in (a, b)}, app.settings.get("prep"))
    going = lambda: until(lambda: sorted((state(a), state(b))) == ["排第 1,暫停", "處理中,暫停"], 5)  # 手上那一批會做完，先做哪本不一定
    one = lambda i: pg.locator(f"[data-book='{i}'] .gr-trio-go").click()
    whole = lambda name: pg.locator(".s-mine").get_by_role("button", name=name, exact=True)
    can = lambda *names: until(lambda: [n for n in ("全部暫停", "接續之前", "全部開始") if whole(n).get_attribute("aria-disabled") == "false"] == list(names), 3)
    working_on = lambda *ids: until(lambda: {x["id"] for x in app.prep._wanted(app.prep._list)} == set(ids) and (r := app.rewriter._running) and r["stage"] == "book" and r["plan"].book_id in ids, 8)
    ok("全部暫停著：兩本都寫暫停中", says(a="暫停中,開始", b="暫停中,開始") and can("接續之前", "全部開始"), both())
    one(b)
    ok("全部暫停時只開始一本：只有它會跑", says(a="暫停中,開始", b="處理中,暫停") and working_on(b) and can("全部暫停", "接續之前", "全部開始"), both())
    whole("全部暫停").click()
    says(b="暫停中,開始")
    whole("接續之前").click()
    ok("接續之前：只恢復剛才在跑的那一本", says(a="暫停中,開始", b="處理中,暫停") and working_on(b), both())
    whole("接續之前").click()
    ok("再按一次：更早跟著停住的也恢復", going() and working_on(a, b) and can("全部暫停"), both())
    was = want()["kinds"]
    one(a)
    ok("暫停一本：停下來換別本，選的都留著", says(a="暫停中,開始", b="處理中,暫停") and working_on(b) and want()["kinds"] == was and can("全部暫停", "全部開始"), both())
    c.shot("5_buttons")
    whole("全部暫停").click()
    says(b="暫停中,開始")
    whole("接續之前").click()
    ok("接續之前不動單獨暫停的", says(a="暫停中,開始", b="處理中,暫停") and working_on(b), both())
    app.books.set_state(b, {"prep_hold": "all"})
    app.prep.run_all("resume")
    ok("一本單獨暫停、一本跟著停住：接續之前只恢復後者", {i: want(i)["hold"] for i in (a, b)} == {a: "self", b: ""}, both())
    whole("全部開始").click()
    ok("全部開始：單獨暫停的也開始", going() and working_on(a, b), both())

    # ---- 排第幾：按中間那一格，拖刻度尺 ----
    now_on = lambda: (r := app.rewriter._running) and r["stage"] == "book" and r["plan"].book_id
    app.db.run("UPDATE person_book SET read_at=? WHERE book_id=?", (time.time(), a))  # 最近讀的是 a，照平常 a 先
    app.books.set_state(a, {"prep_first": None})
    app.books.set_state(b, {"prep_first": 1766000000.5})  # 以前按過〔先做〕的書記的是時間：照樣排在前面
    ok("以前按過〔先做〕的還是排在前面", [x["id"] for x in app.prep._wanted(app.prep._books())][:2] == [b, a])
    app.books.set_state(b, {"prep_first": None})
    app.prep.changed()
    until(lambda: now_on() == a, 30)
    tail = lambda i, what: pg.locator(f"[data-book='{i}'] {what}")
    asked = pg.locator("dialog.gr-line")

    def press(i, step):
        if not asked.count():
            tail(i, ".gr-trio-now").click()
        asked.locator(".gr-ruler-turn").nth(int(step > 0)).click()
        pg.keyboard.press("Escape")

    near = lambda: js("[...document.querySelectorAll('.gr-line-near>span')].map((e) => e.textContent.replace(/\\s+/g, ' ')).join('|')")
    ok("在排隊的才能調整", says(a="處理中,暫停", b="排第 1,暫停") and [tail(i, ".gr-trio-now").get_attribute("aria-disabled") for i in (a, b)] == ["false", "false"], both())
    c.shot("5b_queue")
    was = app.rewriter._running
    press(b, -1)
    ok("往前一格：畫面馬上換成處理中", until(lambda: state(b) == "處理中,暫停" and state(a) == "排第 1,暫停", 1), both())
    ok("手上那本停下來換它", until(lambda: now_on() == b, 6) and bool(stopped("別本要先做")), now_on())
    app.db.run("UPDATE person_book SET read_at=? WHERE book_id=?", (time.time() + 1, a))
    app.prep.changed()
    was = app.rewriter._running
    ok("開始讀別本不會打亂", until(lambda: app.rewriter._running is not was and now_on(), 20) == b and says(a="排第 1,暫停"), both())
    press(b, 1)
    ok("正在做的往後一格：退到第 1，換下一本", until(lambda: now_on() == a, 2) and says(b="排第 1,暫停"), both())
    app.engine.pause()
    says(a="等模型,暫停")
    press(b, -1)
    ok("模型停著時也馬上換", says(b="等模型,暫停", a="排第 1,暫停"), both())
    # 三本以上：只有相鄰的兩本對調，沒換到最前面就不動手上那本
    line = lambda: [x["id"] for x, _ in app.prep._line()]
    extra = [c.add(fx.epub(c.tmp / f"more{n}.epub", title=f"More {n}", chapters=[f"The extra book {n} has its own words in part {k}. " * 9 for k in range(4)])) for n in (1, 2)]
    app.prep.changed()
    until(lambda: len(line()) == 4, 10)
    full = line()
    app.prep._jump = None
    app.prep.move(full[3], 2)
    ok("最後一本往前一格：手上那本不動", line() == [full[0], full[1], full[3], full[2]] and app.prep._jump is None, (full, line()))
    app.prep.move(full[2], 1)
    ok("跳過好幾格：中間的各退一格", line() == [full[0], full[2], full[1], full[3]], (full, line()))
    app.prep.move(full[1], 99)
    app.prep.move(full[0], -1)
    ok("超過頭尾的排到頭尾", line() == [full[0], full[2], full[3], full[1]], (full, line()))

    # 拖刻度尺：上面寫前一本、下面寫後一本，細線接到自己那一格，放開才算
    names = {x["id"]: x["title"] for x in app.books.shelf()}
    me = full[1]
    pg.goto(c.base + "/")  # 剛加的兩本要出現在書架上
    c.until("document.querySelectorAll('.gr-trio').length >= 4")
    until(lambda: state(me) == "排第 3,暫停", 5)
    tail(me, ".gr-trio-now").click()
    c.rest(200)
    ok("打開時停在現在的位置，寫出前一本，沒有後一本", near() == f"2 {names[full[3]]}|這是最後一本", near())
    LINES = """() => { const q = (s) => document.querySelector(`dialog.gr-line ${s}`), mid = (e) => { const r = e.getBoundingClientRect(); return (r.left + r.right) / 2; }, wrap = document.querySelector('dialog.gr-line').getBoundingClientRect(), left = q('.gr-ruler>svg').getBoundingClientRect().left;
      const ticks = [...document.querySelectorAll('dialog.gr-line .gr-ruler rect[data-big]')].map((r) => left + +r.getAttribute('x') + .5).sort((x, y) => x - y), at = (x) => ticks.findIndex((t) => Math.abs(t - x) <= 1);
      const rows = [...document.querySelectorAll('.gr-line-near')], ruler = q('.gr-ruler').getBoundingClientRect(), box = (e) => e.getBoundingClientRect();
      return { pin: at(mid(q('.gr-ruler-pin'))), leads: rows.map((r) => (r.children[0].hidden ? null : at(mid(r.children[0])))), title: q('.gr-line-t').textContent, touch: Math.abs(box(rows[0].children[0]).bottom - ruler.top) <= 1 && Math.abs(box(rows[1].children[0]).top - ruler.bottom) <= 1,
        middle: Math.abs(wrap.left + wrap.right - innerWidth) <= 2 && Math.abs(wrap.top + wrap.bottom - innerHeight) <= 2, name: q('h2').textContent,
        inside: wrap.left >= 8 && wrap.right <= innerWidth - 8 && rows.every((r) => box(r.children[1]).left >= wrap.left && box(r.children[1]).right <= wrap.right), above: box(rows[0].children[1]).bottom <= ruler.top && box(rows[1].children[1]).top >= ruler.bottom }; }"""
    r = asked.locator(".gr-ruler-room").bounding_box()
    spot = lambda n: r["x"] + 20 + (r["width"] - 40) * n / 3
    pg.mouse.move(spot(3), r["y"] + 30)
    pg.mouse.down()
    pg.mouse.move(spot(1), r["y"] + 30, steps=6)
    c.rest(100)
    look = js(LINES)
    ok("拖著：標題、前一本、後一本都跟著變", look["title"] == "這本排第 1" and near() == f"現在 {names[full[0]]}|2 {names[full[2]]}", (look, near()))
    ok("細線接到前後那兩格，書名一上一下，都在框裡", look["pin"] == 1 and look["leads"] == [0, 2] and look["touch"] and look["above"] and look["inside"], look)
    ok("在畫面正中央，標題是這本的書名", look["middle"] and look["name"] == names[me], look)
    ok("還沒放開，順序不動", line()[3] == me, line())
    c.shot("5c_line")
    pg.mouse.up()
    ok("排好了馬上照新的順序寫", near() == f"現在 {names[full[0]]}|2 {names[full[2]]}", near())
    ok("放開才排過去", until(lambda: line() == [full[0], me, full[2], full[3]], 3) and until(lambda: state(me) == "排第 1,暫停", 3), (line(), state(me)))
    ok("排好了還開著，可以再調", asked.count() == 1)
    asked.get_by_role("button", name="關閉").click()
    ok("右上角可以關閉", until(lambda: asked.count() == 0, 2))
    tail(me, ".gr-trio-now").click()
    pg.mouse.click(5, 5)
    ok("點外面也關閉", until(lambda: asked.count() == 0, 2))
    app.prep.move(me, 3)
    app.db.run("UPDATE person_book SET read_at=? WHERE book_id=?", (time.time() + 9, full[2]))
    app.prep._again()
    ok("排過之後讀了最後一本：前面排好的不變", line()[:2] == [full[0], full[2]], (full, line()))
    for i in extra:
        app.books.remove(i)
    app.prep._again()
    app.engine.start()
    until(lambda: app.engine.ready)
    r = c.pg.request.put(f"{c.base}/api/books/{pic}/prep", data={"move": -1}, headers={"Origin": c.base})
    ok("沒有在排隊的不能按", r.status == 400, r.status)
    app.prep.choose(a, "off", [])
    ok("做完或不用做了就忘掉", until(lambda: "prep_first" not in app.books.state(a), 5), app.books.state(a))
    app.books.set_state(b, {"prep_first": None})
    app.prep.run_all("stop")
    app.prep.run_all("start")
    ok("全部開始不會打開設成不要的", says(a="不處理,開始", b="處理中,暫停") and working_on(b), both())
    one(a)
    ok("不要的按〔開始〕：變回自動", going() and want()["mode"] == "auto", both())
    app.books.set_state(a, {"position": {"fraction": 0.995}})
    app.prep.choose(a, "auto", [])
    ok("讀完的寫清楚", says(a="已讀完,開始"), both())
    one(a)
    ok("讀完的按〔開始〕就做", going() and want()["mode"] == "pick", both())
    app.books.set_state(a, {"position": {"fraction": 0.2}, "level": "B2"})
    app.prep.choose(a, "auto", [])
    c.ctl(delay=0.004)
    pg.get_by_role("button", name="設定", exact=True).click()
    c.tab("model")
    ok("〔設定〕裡也有", c.until("/處理中《|都已完成|沒有要處理的書/.test(document.querySelector('dialog').innerText)", 5), js("document.querySelector('dialog').innerText")[:400])
    js("[...document.querySelectorAll('dialog h3')].find((e) => e.textContent === '背景處理').scrollIntoView()")
    c.rest(200)
    c.shot("2_program")
    r = c.pg.request.put(f"{c.base}/api/books/{a}/state", data={"prep": {"mode": "pick", "kinds": ["C1"], "paid": True}}, headers={"Origin": c.base})
    ok("別的網址改不了要處理什麼", r.ok and app.prep.status()["detail"][a]["mode"] == "auto")

    # ---- 讀完的、拿掉的、暫停 ----
    app.books.set_state(a, {"position": {"fraction": 0.995}})
    ok("讀完的不做", a not in [x["id"] for x in app.prep._wanted(app.prep._books())])
    app.books.set_state(a, {"position": {"fraction": 0.2}})
    app.prep.changed()
    app.engine.pause()
    ok("模型暫停：不擋自動結束", until(lambda: not app.prep.busy(), 3))
    app.books.remove(b)
    app.prep.changed()
    ok("從書架拿掉的不做", until(lambda: b not in app.prep._out, 3))


def fx_until(fn, seconds):
    end = time.monotonic() + seconds
    while True:
        got = fn()
        if got or time.monotonic() > end:
            return got
        time.sleep(0.03)


# 每一條改壞小程式的一處，後面是該抓到它的檢查；第一條沒有改壞
MUTANTS = [
    ("prep.py", "return [r for r in [(max(a, at), b), (a, max(a, at)),", "return [r for r in [(max(a, at), b), (a, max(a, at)),  # 沒有改壞\n", None),
    ("prep.py", "return [r for r in [(max(a, at), b), (a, max(a, at)),", "return [r for r in [(a, b),", "從目前位置往後開始"),
    ("prep.py", "*reversed(self.sections[:k])", "", "每一段都有了"),
    ("prep.py", "kind = min(first, key=lambda k: (first[k], kinds.index(k)))", "kind = next(iter(first))", "改寫和中文輪流"),
    ("prep.py", "ORDER BY b.read_at IS NULL, b.read_at DESC,", "ORDER BY b.read_at IS NOT NULL,", "先做最近讀的那本"),
    ("prep.py", 'if info.get("kind") != "text" or not code:', "if False:", "先做最近讀的那本"),
    ("prep.py", 'fraction >= FINISHED,', "False,", "讀完的"),
    ("rewrite.py", 'if self._front(lane) and not spare():', "if False:", "馬上讓開"),
    ("rewrite.py", "elif not self.prep.still(r[\"plan\"]):", "elif False:", "那一批也停"),
    ("rewrite.py", 'self.prep.place(plan.book_id, plan.paras[plan.pages[0][0]]["key"])', "pass", "從新的位置做"),
    ("prep.py", 'if b["looked"] and not b["hold"] and', 'if b["looked"] and', "暫停一本"),
    ("prep.py", '"prep_hold": ALL}', '"prep_hold": SELF}', "只有它會跑"),
    ("prep.py", 'if do == "resume" and not self.on:', "if False:", "只恢復剛才在跑的"),
    ("prep.py", '"resume": (ALL,)', '"resume": (ALL, SELF)', "只恢復後者"),
    ("prep.py", '"start": (ALL, SELF)', '"start": (ALL,)', "單獨暫停的也開始"),
    ("prep.py", '"n": self._n}', '"n": self._n + 9}', "全部暫停時選"),
    ("prep.py", "key=lambda b: -b[\"first\"]", "key=lambda b: 0", "開始讀別本不會打亂"),
    ("prep.py", "self._now, self._jump = {None: (who.me(), line[0])}, (who.me(), line[0])", "self._now = {None: (who.me(), line[0])}", "手上那本停下來換它"),
    ("prep.py", "self._now, self._jump = {None: (who.me(), line[0])}, (who.me(), line[0])", "self._jump = who.me(), line[0]", "模型停著時"),
    ("prep.py", "            if line[0] != top:\n", "            if True:\n", "手上那本不動"),
    ("prep.py", "most + last - n}", "most}", "手上那本停下來換它"),
    ("prep.py", "enumerate(line[:last + 1])", "enumerate(line[:1])", "手上那本不動"),
    ("prep.py", "max(0, min(len(line) - 1, to))", "to", "超過頭尾"),
    ("prep.py", "line.insert(to, line.pop(at))", "line[at], line[to] = line[to], line[at]", "跳過好幾格"),
    ("../ui/gr-ui.js", "pick.addEventListener('input', () => { held = true; paint(); });", "pick.addEventListener('input', () => to(+pick.value));", "還沒放開"),
    ("../ui/gr-ui.js", "const [lead, text] = near[i].children, x = i ?", "const [lead, text] = near[i].children, x = !i ?", "細線接到"),
    ("../ui/gr-ui.js", "others = names.filter((_, i) => i !== at)", "others = names", "打開時停在"),
("../ui/gr-ui.js", "names.splice(n, 0, ...names.splice(at, 1)); at = n;", "at = n;", "排好了馬上照新的順序"),
    ("prep.py", 'self.books.set_state(b["id"], {"prep_first": None})', "None", "就忘掉"),
    ("paras.py", 'if not note:', "if True:", "各種寫法"),
]


def whole(mutants=False):
    with sync_playwright() as pw:
        for name in ENGINES:
            begin = time.time()
            parity(pw, name)
            with tempfile.TemporaryDirectory() as t:
                try:
                    run(pw, name, pathlib.Path(t))
                except Exception as e:  # noqa: BLE001
                    check(f"{name} 測試中斷", False, str(e))
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")


def mutate():
    """小程式的反證：改的是 Python，所以整份複製到別處、改掉一處、另外開一個行程跑。"""
    import shutil
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.gguf"))
            p = home / "graded_reader" / file
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests" / "test_prep.py"), ENGINES[0]], capture_output=True, text=True, encoding="utf-8").stdout
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        hit = any(label in x for x in fails) if label else "全部通過" in out
        caught.mark((file, old, new, label), hit)
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", old[:60], "" if hit else fails[:3] or out[-200:], flush=True)
    return missed


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    whole()
    if "--mutants" in sys.argv and not BAD:
        sys.exit(bool(mutate()))
    sys.exit(bool(BAD))
