"""上下兩條工具列：手指或滑鼠還按著就不自動收起來，放開後重新數 3 秒。
python3 tests/test_hold.py [引擎…] [--mutants]。先跑 build/make_reader.py 與 build/make_dict.py。"""
import contextlib
import pathlib
import sys
import tempfile
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from test_flow import ENGINES, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

HIDE_S = 3  # 閱讀器定的：幾秒沒動就收
SLIDER, TOP = ".gr-ruler-room input:not([hidden])", ".read-center"
# 手指的事件：webkit 與 firefox 沒辦法真的按住不放，三種都用同一套假的；chromium 另外用真的按一次
FINGER = """([sel, kind, id, left]) => {
  const node = window.pressed?.[id] ?? document.querySelector(sel), t = { identifier: id, target: node }, down = kind === 'touchstart';
  (window.pressed ??= {})[id] = down ? node : undefined;
  const e = new Event(kind, { bubbles: true, cancelable: true }), all = left.map((k) => ({ identifier: k, target: window.pressed[k] }));
  Object.defineProperties(e, { changedTouches: { value: [t] }, touches: { value: all }, targetTouches: { value: all.filter((x) => x.target === node) } });
  node.dispatchEvent(e);
}"""
HIDDEN = "document.querySelector('.cwfm-toolbar').matches('.cwfm-autohidden')"


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    c.app.settings.update({"mode": "original"})
    ok, js, pg = c.ok, c.js, c.pg

    def wake():
        """用點的叫出來（跟 iPad 一樣），滑鼠放在書的中間。"""
        pg.mouse.move(400, 400)
        c.until(HIDDEN, 5)
        js("() => document.querySelector('.cwfm-autohide-zone.cwfm-bottom').click()")
        return time.time()

    def finger(kind, sel=SLIDER, k=1, left=()):
        js(FINGER, [sel, kind, k, list(left)])

    def stays(label, seconds=HIDE_S + 1.2):
        ok(label, not c.until(HIDDEN, seconds))

    def goes(label, begin):
        """放開後重新數：不會馬上收，也不會不收。"""
        gone = c.until(HIDDEN, HIDE_S + 2)
        ok(label, gone and time.time() - begin > HIDE_S - .4, round(time.time() - begin, 1))
    try:
        c.open(c.add(fx.rich_epub(c.tmp / "a.epub", repeat=3, unique=True)))
        js("() => { __cwfm.settings.autoHideToolbar = true; __gr.panel.apply(); }")
        begin = wake()
        ok("沒有人碰：3 秒後照樣收起來", c.until(HIDDEN, HIDE_S + 2) and time.time() - begin > HIDE_S - .4)

        wake()
        c.rest(1500)
        finger("touchstart", left=[1])
        stays("手指按著進度條：不收")
        finger("touchend")
        goes("手指放開：重新數 3 秒才收", time.time())

        wake()
        finger("touchstart", TOP, left=[1])
        stays("手指按著上面那一條：也不收")
        finger("touchcancel")
        goes("手指的動作被系統取消：也會收", time.time())

        wake()
        finger("touchstart", k=1, left=[1])
        finger("touchstart", TOP, k=2, left=[1, 2])
        finger("touchend", k=1, left=[2])
        stays("兩根手指放開一根：不收")
        finger("touchend", TOP, k=2)
        goes("兩根都放開：會收", time.time())

        wake()
        js("() => { const b = document.createElement('i'); b.id = 'gone'; document.querySelector('.cwfm-toolbar').append(b); }")
        finger("touchstart", "#gone", left=[1])
        js("() => document.querySelector('#gone').remove()")
        finger("touchend")
        goes("按到的東西按下去就不見了：放開後照樣會收", time.time())

        wake()
        r = js(f"(() => {{ const r = document.querySelector('{SLIDER}').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
        c.until("document.querySelector('.cwfm-toolbar').getBoundingClientRect().bottom <= innerHeight + .5", 2)
        pg.mouse.move(*r)
        pg.mouse.down()
        pg.mouse.move(r[0] + 60, 300, steps=4)
        stays("滑鼠拖著進度條、移到外面：不收")
        pg.mouse.up()
        goes("滑鼠放開：會收", time.time())

        if name == "chromium":
            with contextlib.closing(c.br.new_context(viewport={"width": 1080, "height": 810}, has_touch=True, is_mobile=True, locale="zh-TW")) as ctx:
                c.spoil(ctx)
                pg = c.pg = ctx.new_page()
                c.open(1)
                js("() => { __cwfm.settings.autoHideToolbar = true; __gr.panel.apply(); }")
                pg.mouse.move(400, 300)  # 測試用的滑鼠一開始停在左上角，算停在工具列上
                pg.mouse.move(400, 400)
                ok("觸控的視窗：沒有人碰也會收", c.until(HIDDEN, 6))
                js("() => document.querySelector('.cwfm-autohide-zone.cwfm-bottom').click()")
                c.rest(500)
                r = js(f"(() => {{ const r = document.querySelector('{SLIDER}').getBoundingClientRect(); return [r.left + 60, r.top + r.height / 2]; }})()")
                cdp = ctx.new_cdp_session(pg)
                send = lambda kind, *at: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in at]})  # noqa: E731
                send("touchStart", tuple(r))
                for k in range(1, 6):
                    send("touchMove", (r[0] + 40 * k, r[1]))
                    c.rest(100)
                ok("真的手指：工具列叫得出來", not js(HIDDEN))
                stays("真的用手指拖著進度條：不收")
                send("touchEnd")
                goes("真的放開手指：會收", time.time())
        ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    finally:
        c.close()


# (檔, 原本的字, 改成什麼, 應該抓到哪一條)。第一條沒有改壞，要全部通過
MUTANTS = [
    ("hold.js", "const fingers = new Set();", "const fingers = new Set( );", None),
    ("hold.js", "fingers.size > 0", "false", "手指按著進度條"),
    ("hold.js", "if (!held()) again();", "", "重新數 3 秒"),
    ("hold.js", "for (const k of ['touchend', 'touchcancel']) from.addEventListener(k, end);", "for (const k of ['touchend', 'touchcancel']) bar.addEventListener(k, end);", "按下去就不見了"),
    ("hold.js", "for (const t of x.changedTouches) fingers.delete(t.identifier);", "fingers.clear();", "放開一根"),
    ("hold.js", "for (const k of ['touchend', 'touchcancel']) from.addEventListener(k, end);", "from.addEventListener('touchend', end);", "被系統取消"),
]


if __name__ == "__main__":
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
            missed = 0
            for m in caught.left(MUTANTS):
                BAD.clear()
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[2][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
