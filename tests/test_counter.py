"""最下面的進度：刻度尺、方形的翻頁鈕、右邊兩列（百分比、第幾頁/共幾頁）。單頁、對照、捲動都要翻一頁就是一頁，到最後一頁剛好數完。
python3 tests/test_counter.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段|程式片段" 只跑幾個）]。先跑 build/make_reader.py 與 build/make_dict.py。"""
import os
import pathlib
import sys
import tempfile
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

LOOK = """() => {
  const q = (s) => document.querySelector(s), box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map((x) => Math.round(x * 10) / 10); };
  const input = q('.cwfm-progress-wrap input'), at = q('.gr-ruler-at'), t = [...q('.gr-ruler-room>svg').children].map((r) => [+r.getAttribute('x'), +r.getAttribute('height')]);
  return { ruler: box(q('.gr-ruler')), prev: box(q('.gr-ruler-turn')), next: box([...document.querySelectorAll('.gr-ruler-turn')].at(-1)), room: box(input), at: box(at), bar: box(q('.cwfm-toolbar-bg')),
    ticks: t, gap: Math.min(...t.slice(1).map((x, i) => x[0] - t[i][0])), rows: [...at.children].map((e) => [e.textContent, box(e), e.scrollWidth <= e.clientWidth]),
    round: getComputedStyle(q('.gr-ruler-turn')).borderTopRightRadius, wide: document.documentElement.scrollWidth <= innerWidth };
}"""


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
    bar(c)

    # ---- 樣子 ----
    s = js(LOOK)
    ok("整條高度跟以前一樣（32，工具列 48）", s["ruler"][3] - s["ruler"][1] == 32 and s["bar"][3] - s["bar"][1] == 48, s)
    ok("箭頭是方的，切在長條的左右兩端", s["prev"][0] == s["ruler"][0] and s["next"][2] == s["ruler"][2] and all(b[2] - b[0] == 32 and b[3] - b[1] == 32 for b in (s["prev"], s["next"])) and s["round"] == "0px", s)
    ok("刻度尺剛好接在兩個箭頭中間", s["room"][0] == s["prev"][2] and s["room"][2] == s["next"][0], s)
    ok("一小格 1%、每 10% 一條長的", len(s["ticks"]) == 101 and [i for i, t in enumerate(s["ticks"]) if t[1] == 16] == list(range(0, 101, 10)), s["ticks"][:12])
    ok("最右邊兩列：上面百分比、下面頁數", s["rows"][0][0].endswith("%") and "/" in s["rows"][1][0] and s["rows"][0][1][3] <= s["rows"][1][1][1] and s["at"][0] > s["ruler"][2] and all(r[2] for r in s["rows"]), s["rows"])
    c.shot("1_single")

    # 指針對準刻度：放在 30%，指針的中間就是那一條長刻度
    pin = js("() => { const i = document.querySelector('.cwfm-progress-wrap input'), t = [...document.querySelectorAll('.gr-ruler-room rect')][30]; return [i.offsetWidth, +t.getAttribute('x') + .5]; }")
    ok("刻度的位置跟指針同一種算法", abs(23 / 2 + (pin[0] - 23) * .3 - pin[1]) <= 1, pin)

    # ---- 單頁 ----
    first = pages(c)
    ok("一打開是第 1 頁，後面有好幾頁", first[0] == 1 and first[1] > 10, first)
    end = walk(c, "單頁往後", "T.v.next()", 1)
    ok("單頁：最後一頁剛好數完，是 100% 的位置", end[0] == end[1], end)
    ok("第一頁估的總頁數，跟真的差不到一成五", abs(first[1] - end[1]) <= end[1] * .15, (first, end))
    front = walk(c, "單頁往前", "T.v.prev()", -1)
    ok("單頁：翻回第 1 頁，總頁數不變", front == [1, end[1]], (front, end))

    # ---- 拖 ----
    r = js(LOOK)["room"]
    bar(c)
    pg.mouse.move(r[0] + 40, r[1] + 16)
    pg.mouse.down()
    pg.mouse.move((r[0] + r[2]) / 2, r[1] + 16, steps=5)
    half = pages(c)
    ok("拖著的時候頁數跟著變", abs(half[0] - end[1] / 2) <= end[1] * .1 and half[1] == end[1], half)
    pg.mouse.up()
    c.rest(700)
    now = pages(c)
    ok("放開就到那一頁", abs(now[0] - half[0]) <= 2, (half, now))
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
    ok("字變大：總頁數變多，還在差不多的地方", big[1] > now[1] * 1.3 and abs(big[0] / big[1] - now[0] / now[1]) < .08, (now, big))
    pg.set_viewport_size({"width": 1100, "height": 560})
    c.rest(1200)
    low = pages(c)
    ok("視窗變矮：又變多", low[1] > big[1], (big, low))
    pg.set_viewport_size({"width": 1100, "height": 800})
    c.rest(1200)
    end = walk(c, "重估以後往後", "T.v.next()", 1)
    ok("重估以後：最後一頁也剛好數完", end[0] == end[1], end)

    # ---- 對照 ----
    js("() => { for (const t of Object.values(__cwfm.settings.grType)) t.fontSize = 120; __gr.type.load(__cwfm.settings); __gr.panel.apply(); F.settings.compare_left = 'original'; F.settings.compare_right = 'zh'; F.setMode('compare'); }")
    c.until("F.cmp.start", 10)
    go(c, "T.v.goTo(0)", 900)
    ok("對照：書的開頭是第 1 頁", pages(c)[0] == 1 and pages(c)[1] > 5, pages(c))
    c.shot("2_compare")
    end = walk(c, "對照往後", "T.v.next()", 1)
    ok("對照：最後一頁剛好數完", end[0] == end[1], end)
    front = walk(c, "對照往前", "T.v.prev()", -1)
    ok("對照：翻回第 1 頁", front[0] == 1, front)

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

    # ---- 深色、手機、平板 ----
    for label, size in (("平板", (820, 1100)), ("手機", (360, 740))):
        pg.set_viewport_size({"width": size[0], "height": size[1]})
        c.rest(900)
        s = js(LOOK)
        ok(f"{label}：刻度變疏但看得出一格一格", s["gap"] >= 5 and len([t for t in s["ticks"] if t[1] == 16]) == 11, (s["gap"], len(s["ticks"])))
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
    ("counter.js", "    slider.addEventListener('input', () => this.drag(+slider.value));\n", "", "拖著的時候"),
    ("counter.js", "Math.max(2, mine.now + Math.sign(at.start - mine.at.start))", "Math.max(2, Math.round(at.start / per * 1.2) + 1)", "對照往後"),
    ("counter.js", "BYTES[type.book] * FULL", "BYTES[type.book] * 4", "從書名頁估"),
    ("ui/gr-ui.js", "const every = [1, 2, 5, 10].find((k) => w * k / 100 >= RULER_NEAREST) ?? 10", "const every = 1", "刻度變疏"),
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
            for m in [m for m in MUTANTS if not only or any(x in m[1] for x in only.split('|'))]:
                BAD.clear()
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
