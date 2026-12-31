"""最下面的進度：刻度尺、方形的翻頁鈕、右邊兩列（百分比、第幾頁/共幾頁）。單頁、對照、捲動都要翻一頁就是一頁，到最後一頁剛好數完。
python3 tests/test_counter.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段|程式片段" 只跑幾個）]。先跑 build/make_reader.py 與 build/make_dict.py。"""
import os
import pathlib
import sys
import tempfile
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

LOOK = """() => {
  const q = (s) => document.querySelector(s), box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map((x) => Math.round(x * 10) / 10); };
  const pick = q('.gr-ruler-room input:not([hidden])'), at = q('.gr-ruler-at'), pen = q('.gr-ruler>svg'), left = pen.getBoundingClientRect().left, turns = [...document.querySelectorAll('.gr-ruler-turn')];
  const real = [...pen.querySelectorAll('rect')].map((r) => +r.getAttribute('x') + .5).sort((a, b) => a - b), pin = box(q('.gr-ruler-pin'));
  return { ruler: box(q('.gr-ruler')), prev: box(turns[0]), next: box(turns.at(-1)), room: box(pick), at: box(at), bar: box(q('.cwfm-toolbar-bg')), lines: turns.map((t) => getComputedStyle(t).boxShadow.split('inset').length - 1),
    ticks: real, gap: Math.min(...real.slice(1).map((x, i) => x - real[i])), bigs: pen.querySelectorAll('[data-big]').length, pin: (pin[0] + pin[2]) / 2 - left,
    told: getComputedStyle(q('.gr-ruler-now')).opacity === '1', words: [...pen.querySelectorAll('text')].map((t) => [+t.textContent, +t.getAttribute('x'), box(t)]), now: [q('.gr-ruler-now').textContent, box(q('.gr-ruler-now'))],
    rows: [...at.children].map((e) => [e.textContent, box(e), e.scrollWidth <= e.clientWidth]), wide: document.documentElement.scrollWidth <= innerWidth };
}"""


def apart(s):
    """刻度的數字都在自己那一格裡、互不相疊，藍色的線不穿過任何一個；現在第幾頁的牌子在尺的上面、左右不超出那一格。"""
    boxes, line, chip = sorted(w[2] for w in s["words"]), s["pin"] + s["ruler"][0], s["now"][1]
    return (boxes[0][0] >= s["prev"][2] and boxes[-1][2] <= s["next"][0] and all(a[2] <= b[0] for a, b in zip(boxes, boxes[1:])) and not any(b[0] <= line <= b[2] for b in boxes)
            and chip[3] <= s["ruler"][1] and chip[0] >= s["room"][0] - .5 and chip[2] <= s["room"][2] + .5 and chip[0] <= line <= chip[2])


def true_place(s, total):
    """刻度上寫的頁數、藍色的線，都在照頁數該在的地方。"""
    a, z = s["ticks"][0], s["ticks"][-1]
    want = lambda q: a + (z - a) * (q - 1) / (total - 1)  # noqa: E731
    return all(abs(w[1] - want(w[0])) <= 1.5 for w in s["words"]) and abs(s["pin"] - want(int(s["now"][0]))) <= 1.5


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    c.app.settings.update({"mode": "original", "tips_seen": True})
    try:
        steps(c)
        c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def pages(c):
    """[第幾頁, 共幾頁]"""
    return [int(x) for x in c.js("document.querySelector('.gr-ruler-at>span:last-child').textContent").split("/")]


def sure(c, seconds=25):
    """等背景把每一章都排過：總頁數不再是估的（data-about 拿掉），畫面上看不出來。"""
    return c.until("!document.querySelector('.gr-ruler-at[data-about]')", seconds)


def bar(c):
    """把會自己收起來的工具列叫出來，等它滑到定位。"""
    for y in (400, 780, 797):
        c.pg.mouse.move(400, y)
        c.rest(150)
    c.until("!document.querySelector('.cwfm-toolbar').matches('.cwfm-autohidden') && document.querySelector('.cwfm-toolbar').getBoundingClientRect().bottom <= innerHeight + .5", 4)


def go(c, code, wait=250):
    c.js(f"async () => {{ await {code}; }}")
    c.rest(wait)


def walk(c, label, code, by, most=200):
    """一頁一頁翻到底，中間每次都剛好差 1。回傳最後的 [第幾頁, 共幾頁]。"""
    got, wrong, stuck = pages(c), [], 0
    for _ in range(most):
        place = c.js("JSON.stringify([T.r.getContents()[0].index, T.r.scrolled ? T.r.start : T.r.page, F.cmp.on && F.cmp.start])")
        go(c, code, 120)
        c.until("!F.cmp.on || F.cmp.start", 3)
        c.until("F.ch?.paras", 3)
        c.rest(80)
        if c.js("JSON.stringify([T.r.getContents()[0].index, T.r.scrolled ? T.r.start : T.r.page, F.cmp.on && F.cmp.start])") == place:
            stuck += 1
            c.rest(150)
            if stuck > 3:
                break
            continue
        now = pages(c)
        if now[0] != got[0] + by:
            wrong.append((got, now))
        got = now
    c.ok(f"{label}：翻一頁就是一頁", not wrong, wrong[:4])
    return got


def steps(c):
    ok, js, pg = c.ok, c.js, c.pg
    book = c.add(fx.rich_epub(c.tmp / "a.epub", repeat=5, unique=True))
    c.open(book)
    c.rest(600)
    ok("剛打開時總頁數是估的，畫面上不寫 ≈", c.until("/^1\\/\\d+$/.test(document.querySelector('.gr-ruler-at[data-about]>span:last-child')?.textContent)", 3))
    bar(c)

    # ---- 樣子 ----
    s = js(LOOK)
    ok("整條工具列就是一把尺：左右、上下都鋪滿，高度跟以前一樣 48", s["ruler"][3] - s["ruler"][1] == 48 == s["bar"][3] - s["bar"][1] and s["ruler"][0] == 0 and s["ruler"][1] == s["bar"][1], s)
    ok("箭頭只有垂直的分割線：左邊一條、右邊兩條", s["lines"] == [1, 2] and s["prev"][0] == s["ruler"][0] and s["prev"][3] - s["prev"][1] == 48, (s["lines"], s["prev"]))
    ok("刻度只畫在第 1 頁到最後一頁之間，箭頭與右邊的數字底下沒有", s["room"][0] < s["ticks"][0] and s["ticks"][-1] < s["room"][2], (s["room"], s["ticks"][0], s["ticks"][-1]))
    ok("尺剛好接在兩個箭頭中間", s["room"][0] == s["prev"][2] and s["room"][2] == s["next"][0], s)
    ok("刻度寫頁數，從 1 到最後一頁", s["now"][0] == "1" and s["words"][-1][0] == pages(c)[1] and len(s["words"]) >= 3, s["words"])
    ok("最右邊兩列：上面百分比、下面頁數", s["rows"][0][0].endswith("%") and "/" in s["rows"][1][0] and s["rows"][0][1][3] <= s["rows"][1][1][1] and s["at"][0] >= s["next"][2] and all(r[2] for r in s["rows"]), s["rows"])
    ok("用滑鼠的：左右的箭頭是瘦長的", s["prev"][2] - s["prev"][0] == s["next"][2] - s["next"][0] == 28, (s["prev"], s["next"]))
    x, y = s["ruler"][0] + s["pin"], s["ruler"][1] + 24
    pg.mouse.move(x + 90, y)
    away = js(LOOK)["told"]
    pg.mouse.move(x + 6, y)
    near = js(LOOK)["told"]
    pg.mouse.move(x + 90, y)
    ok("滑鼠指著藍色的線才寫第幾頁，離開就收", [away, near, js(LOOK)["told"]] == [False, True, False], (away, near))
    c.shot("1_single")

    # ---- 單頁 ----
    first = pages(c)
    ok("一打開是第 1 頁，後面有好幾頁", first[0] == 1 and first[1] > 10, first)
    ok("停下來就在背景把每一章排過，不再是估的", sure(c), pages(c))
    counted = pages(c)
    ok("背景用的框用完就拿掉", c.until("!document.querySelector('.read-measure')", 3))
    end = walk(c, "單頁往後", "T.v.next()", 1)
    ok("單頁：最後一頁剛好數完，是 100% 的位置", end[0] == end[1], end)
    ok("背景算的總頁數，跟真的一頁一頁翻完一樣", counted[1] == end[1], (counted, end))
    s = js(LOOK)
    ok("最後一頁：藍色的線在尺的最右邊", true_place(s, end[1]) and apart(s), s)
    ok("第一頁估的總頁數，跟真的差不到一成五", abs(first[1] - end[1]) <= end[1] * .15, (first, end))
    front = walk(c, "單頁往前", "T.v.prev()", -1)
    ok("單頁：翻回第 1 頁，總頁數不變", front == [1, end[1]], (front, end))

    # ---- 拖 ----
    r = js(LOOK)["room"]
    bar(c)
    pg.mouse.move(r[0] + 40, r[1] + 16)
    pg.mouse.down()
    pg.mouse.move((r[0] + r[2]) / 2 + 4, r[1] + 16, steps=5)  # 不停在兩頁正中間：那裡差半個像素就換頁
    half = pages(c)
    ok("拖著的時候頁數跟著變", abs(half[0] - end[1] / 2) <= end[1] * .1 and half[1] == end[1], half)
    ok("拖著的時候寫第幾頁", js(LOOK)["told"])
    pg.mouse.up()
    c.rest(700)
    now = pages(c)
    ok("放開就到那一頁", now == half, (half, now))
    miss = []
    for q in range(3, end[1], 7):
        js("(q) => { const i = document.querySelector('.gr-ruler-room input:not([hidden])'); i.value = q; i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); }", q)
        c.rest(350)
        if pages(c)[0] != q:
            miss.append((q, pages(c)))
    ok("拖到哪一頁都剛好到", not miss, miss)
    js("(q) => { const i = document.querySelector('.gr-ruler-room input:not([hidden])'); i.value = q; i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); }", now[0])
    c.rest(500)
    s = js(LOOK)
    ok("中間：刻度、頁數、藍色的線都在對的地方，字不相疊", s["now"][0] == str(now[0]) and true_place(s, now[1]) and apart(s), s)
    c.shot("1_middle")
    bad, most = [], {}
    for q in range(1, now[1] + 1):  # 停在每一頁都看一次：藍色的線不能穿過刻度上的數字
        js("(q) => { const i = document.querySelector('.gr-ruler-room input:not([hidden])'); i.value = q; i.dispatchEvent(new Event('input')); }", q)
        s = js(LOOK)
        if not (apart(s) and true_place(s, now[1])):
            bad.append((q, s["now"], s["words"]))
        most[q] = {w[0] for w in s["words"]}
    ok("停在每一頁：字都不相疊、位置都對", not bad, bad[:2])
    full = set().union(*most.values())
    ok("只藏被線穿過的那一個，旁邊的都留著", all(len(full - m) <= 1 for m in most.values()) and any(m == full for m in most.values()), sorted(full))
    js("(q) => { const i = document.querySelector('.gr-ruler-room input:not([hidden])'); i.value = q; i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); }", now[0])
    c.rest(500)
    pg.locator(".gr-ruler-room input:not([hidden])").focus()
    pg.keyboard.press("ArrowRight")
    c.rest(500)
    pg.mouse.move(400, 200)
    ok("用鍵盤移的時候也寫", js(LOOK)["told"])
    ok("鍵盤的方向鍵：一次一頁", pages(c)[0] == now[0] + 1, (now, pages(c)))
    js("() => document.activeElement.blur()")
    now = pages(c)
    v = js("+document.querySelector('.cwfm-progress-wrap input').value")
    pg.mouse.wheel(0, 120)
    c.rest(500)
    ok("在尺上轉滾輪照樣翻頁", js("+document.querySelector('.cwfm-progress-wrap input').value") > v and pages(c)[0] == now[0] + 1, (now, pages(c)))
    pg.locator(".gr-ruler-turn").first.click()
    c.rest(500)
    ok("左邊的箭頭往前一頁", pages(c) == now, (now, pages(c)))

    # ---- 排版變了就重估 ----
    js("() => { for (const t of Object.values(__cwfm.settings.grType)) t.fontSize = 170; __gr.type.load(__cwfm.settings); __gr.panel.apply(); }")
    c.rest(900)
    big = pages(c)
    ok("排版變了：又是估的", js("!!document.querySelector('.gr-ruler-at[data-about]')"))
    # 背景讀章節時剛好讀不到（閱讀器正好收掉那一章）：晚一點再試，不會從此都用估的
    js("() => { const was = Blob.prototype.text; window.slips = 0; Blob.prototype.text = function () { return window.slips < 2 ? (window.slips += 1, Promise.reject(new Error('讀不到'))) : was.call(this); }; }")
    ok("字變大：總頁數變多，還在差不多的地方", big[1] > now[1] * 1.3 and abs(big[0] / big[1] - now[0] / now[1]) < .08, (now, big))
    ok("有兩次讀不到章節：再試就好，照樣排完", sure(c) and js("window.slips") == 2, js("window.slips"))
    pg.set_viewport_size({"width": 1100, "height": 560})
    c.rest(1200)
    low = pages(c)
    ok("視窗變矮：又變多", low[1] > big[1], (big, low))
    js("() => { __gr.counter.off = true; }")  # 背景先不排：機器快的話一下就全部換成真的，看不到估的時候翻頁準不準
    pg.set_viewport_size({"width": 1100, "height": 800})
    c.rest(1200)
    end = walk(c, "重估以後往後", "T.v.next()", 1)
    ok("重估以後：最後一頁也剛好數完", end[0] == end[1], end)

    # ---- 對照 ----
    js("() => { for (const t of Object.values(__cwfm.settings.grType)) t.fontSize = 120; __gr.type.load(__cwfm.settings); __gr.panel.apply(); F.settings.compare_left = 'original'; F.settings.compare_right = 'zh'; F.setMode('compare'); }")
    c.until("F.cmp.start", 10)
    go(c, "T.v.goTo(0)", 900)
    walk(c, "對照還沒排過往後", "T.v.next()", 1, most=45)
    go(c, "T.v.goTo(0)", 900)
    js("() => { __gr.counter.off = false; __gr.counter.again(); }")
    ok("對照：書的開頭是第 1 頁", pages(c)[0] == 1 and pages(c)[1] > 5, pages(c))
    c.shot("2_compare")
    begin = time.time()
    ok("對照：背景也排得完", c.until("__gr.counter.ready", 40), pages(c))
    print(f"     對照排完 {pages(c)[1]} 頁，連停下來等的時間 {time.time() - begin:.1f} 秒", flush=True)
    ok("對照：還有沒翻好的段落，總頁數照樣是估的", not sure(c, 1), pages(c))
    counted = pages(c)
    js("""() => { for (const [, ch] of F.chapters.split) for (const p of ch.paras) if (!F.chapters.get(p.key, F.pack.tag)) F.chapters.put(p.key, F.pack.tag, p.sentences.map(() => '這是翻好的一句中文，長度跟平常差不多。')); F.onMade(); }""")
    ok("對照：全部翻好以後重算，不再是估的", sure(c, 30), pages(c))
    js("() => { F.swap(); }")
    go(c, "T.v.goTo(0)", 900)
    counted = pages(c)
    end = walk(c, "對照往後", "T.v.next()", 1)
    ok("對照：最後一頁剛好數完，跟背景算的一樣", end[0] == end[1] == counted[1], (end, counted))
    front = walk(c, "對照往前", "T.v.prev()", -1)
    ok("對照：翻回第 1 頁", front[0] == 1, front)

    # ---- 單頁看翻譯：翻好的段落換上去之後才是真的長度 ----
    js("() => { F.setMode('zh'); }")
    c.rest(600)
    go(c, "T.v.goTo(0)", 700)
    ok("單頁翻譯：背景排完", sure(c), pages(c))
    counted = pages(c)
    end = walk(c, "單頁翻譯往後", "T.v.next()", 1)
    ok("單頁翻譯：跟背景算的一樣", end[0] == end[1] == counted[1], (end, counted))
    go(c, "T.v.goTo(0)", 700)

    # ---- 捲動 ----
    js("() => { F.setMode('original'); }")
    c.rest(600)
    js("() => { __cwfm.settings.flow = 'scrolled'; __gr.panel.apply(); }")
    c.rest(900)
    if js("T.r.scrolled"):
        go(c, "T.v.goTo(0)", 700)
        a = pages(c)
        go(c, "T.v.goToFraction(0.999)", 900)
        b = pages(c)
        ok("捲動：開頭是第 1 頁，最後數完", a[0] == 1 and b[0] == b[1], (a, b))
        js("() => { __cwfm.settings.flow = 'paginated'; __gr.panel.apply(); }")
        c.rest(700)
    else:
        ok("捲動模式沒有打開", False, js("__cwfm.settings.flow"))

    # ---- 第一章是書名頁：還沒看過長的章節，照版面與字級估 ----
    long_ = " ".join(f"This is sentence {i} of a rather ordinary chapter about the weather." for i in range(700))
    c.open(c.add(fx.epub(c.tmp / "b.epub", title="Short start", chapters=["A Novel", long_, long_ + " End.", long_ + " Last."])))
    c.rest(700)
    guess = pages(c)
    go(c, "T.v.goToFraction(0.999)", 900)
    real = pages(c)
    ok("從書名頁估的總頁數，差不到三成", guess[0] == 1 and abs(guess[1] - real[1]) < real[1] * .3, (guess, real))
    ok("背景排完：還是在最後一頁", sure(c) and pages(c)[0] == pages(c)[1], pages(c))

    # ---- 深色、手機、平板 ----
    for label, size in (("平板", (820, 1100)), ("手機", (360, 740))):
        pg.set_viewport_size({"width": size[0], "height": size[1]})
        c.rest(900)
        s = js(LOOK)
        ok(f"{label}：刻度變疏但看得出一格一格", s["gap"] >= 5 and apart(s), (s["gap"], s["words"], s["now"]))
        ok(f"{label}：放得下，不超出畫面", s["wide"] and s["at"][2] <= size[0] and all(r[2] for r in s["rows"]) and s["room"][2] - s["room"][0] > 120, s)
        pg.mouse.move(100, size[1] - 3)
        c.rest(400)
        c.shot(f"3_{size[0]}")


# (檔, 原本的字, 改成什麼, 應該抓到哪一條)。第一條沒有改壞，要全部通過
MUTANTS = [
    ("counter.js", "    this.nodes = []; // 跟著深淺色換的", "    this.nodes = []; // 沒有改壞", None),
    ("counter.js", "const all = r.pages - 2;", "const all = r.pages;", "剛好數完"),
    ("counter.js", "    this.known.set(index, at.all);\n", "    this.known.clear(); this.known.set(index, at.all);\n", "翻一頁就是一頁"),
    ("counter.js", "if (key !== this.key) this.reset(key);", "this.key = key;", "字變大"),
    ("counter.js", "this.write(+pick.value, this.total, this.about); });", "});", "拖著的時候"),
    ("counter.js", "Math.max(2, mine.now + Math.sign(at.start - mine.at.start))", "Math.max(2, Math.round(at.start / per * 1.2) + 1)", "對照還沒排過往後"),
    ("counter.js", "'west'] * FULL);", "'west'] * 4);", "從書名頁估"),
    ("ui/gr-ui.js", "px * k >= RULER_NEAREST", "true", "刻度變疏"),
    ("ui/gr-ui.js", "    pen.innerHTML = out.join('');", "    for (let q = 0; q > -4; q--) put(q, 'small');\n    pen.innerHTML = out.join('');", "刻度只畫在"),
    ("ui/gr-ui.js", "if (Math.abs(c - at) > half) out", "out", "字都不相疊"),
    ("ui/gr-ui.js", "long(q) / 2 + 2; if", "long(q) / 2 + 60; if", "只藏被線穿過的"),
    ("ui/gr-ui.js", "Math.max(0, Math.min(room.offsetWidth - mine, at - room.offsetLeft - mine / 2))", "at - room.offsetLeft - mine / 2", "刻度變疏"),
    ("ui/gr-ui.js", "Math.abs(e.clientX - pin.getBoundingClientRect().left) <= RULER_PAD", "true", "滑鼠指著藍色的線"),
    ("ui/gr-ui.js", "{ held = true; keyed = false; tell(); }", "{}", "拖著的時候寫第幾頁"),
    ("ui/gr-ui.js", "() => { keyed = true; tell(); }", "() => {}", "用鍵盤移的時候也寫"),
    ("ui/gr-ui.css", "gr-ruler-turn{width:28px}", "gr-ruler-turn{width:44px}", "瘦長的"),
    ("measure.js", "(before + b.width) / r.size", "(before + b.width) / r.size * 1.4", "不再是估的"),
    ("measure.js", "(doc.head ?? doc.documentElement).append(sheet(css.at(-1)), sheet(CSS));", "", "不再是估的"),
    ("counter.js", "if (slips > SLIPS_MAX) throw e;", "throw e;", "再試就好"),
    ("counter.js", "all[i] > 1 ? left / (all[i] - 1) : 0", "left / all[i]", "拖到哪一頁都剛好到"),
]


if __name__ == "__main__":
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
            for m in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split('|'))]):
                BAD.clear()
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
