"""自己做的下拉選單（gr-ui.js 的 openMenu）、〔設定〕七類、書架的深淺色。
python3 tests/test_menu.py [引擎…] [--shots 資料夾] [--mutants]"""
import io
import os
import pathlib
import sys
import tempfile

from PIL import Image

import caught
from test_flow import ENGINES, Case, sync_playwright
from test_position import BAD, check

import fixtures as fx

LIST = "document.querySelector('.gr-menu')"
AT = "document.querySelector('.gr-menu .gr-at')?.textContent"


def run(pw, engine, mutant=None):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        c = Case(pw, engine, tmp, mutant)
        try:
            fx.library(tmp / "lib")
            c.app.settings.update({"library_path": str(tmp / "lib")})
            menus(c)
            settings(c)
            touch(c)
            reading(c)
            every(c)
            c.ok("沒有錯誤", not c.errs, c.errs[:3])
        finally:
            c.close()


def lined(c, pg, s, where):
    """清單開著：選中那一項的字跟選單上的字左邊切齊，勾勾在字的右邊。量截圖上真正的筆畫，瀏覽器給選單多加的內距才算得到。"""
    box, item = s.bounding_box(), pg.locator(".gr-menu-item[aria-selected=true]").bounding_box()
    im = Image.open(io.BytesIO(pg.screenshot())).convert("L")
    k = im.width / pg.viewport_size["width"]

    def ink(b):  # 有筆畫的那幾欄，離選單左邊多遠
        x, y = b["x"] + 3, b["y"] + b["height"] / 2
        a = im.crop([round(n * k) for n in (x, y - 6, b["x"] + b["width"] - 3, y + 6)])
        ground, w = max(a.getcolors(9999))[1], a.width
        dots = a.tobytes()
        return [i / k + x - box["x"] for i in range(w) if any(abs(dots[r * w + i] - ground) > 50 for r in range(a.height))]
    top, low = ink(box), ink(item)
    mark = item["x"] + item["width"] - 24 - box["x"]
    c.ok(f"{where}：展開時字不會左右移位", top and low and abs(top[0] - low[0]) <= 1.01, (top[:2], low[:2]))
    c.ok(f"{where}：勾勾在右邊", low and low[-1] > mark, (low[-2:], mark))


def menus(c):
    pg, js, ok = c.pg, c.js, c.ok
    c.app.words.add({"word": "one", "sentence": "I like one a lot.", "title": "B", "cfi": "x"})
    pg.goto(c.base + "/words")
    s = pg.locator("select").nth(1)
    s.wait_for()
    names = s.evaluate("(e) => [...e.options].map((o) => o.label)")
    js("document.querySelectorAll('select')[1].addEventListener('change', (e) => { window.changed = (window.changed ?? 0) + 1; })")
    s.click()
    ok("按一下打開自己的清單", js(f"[...({LIST}?.querySelectorAll('.gr-menu-item') ?? [])].map((e) => e.textContent)") == names, names)
    ok("至少跟選單一樣寬、在下面", js(f"(() => {{ const a = document.querySelectorAll('select')[1].getBoundingClientRect(), b = {LIST}.getBoundingClientRect(); return b.width >= a.width - 1 && b.top >= a.bottom && b.left >= 0 && b.right <= innerWidth; }})()"))
    ok("選中的打勾", js(f"{LIST}.querySelectorAll('[aria-selected=true]').length") == 1)
    c.shot("menu")
    lined(c, pg, s, "單詞本")
    pg.locator(".gr-menu-item").nth(1).hover()
    ok("滑到的有底色", js(AT) == names[1])
    pg.locator(".gr-menu-item").nth(1).click()
    ok("選了就換、關掉、焦點回到選單", js(f"!{LIST} && document.activeElement === document.querySelectorAll('select')[1] && window.changed") == 1 and s.evaluate("(e) => e.selectedIndex") == 1)
    s.click()
    pg.locator(".gr-menu-item").nth(1).click()
    ok("選同一個不算換", js("window.changed") == 1)
    pg.keyboard.press("ArrowDown")
    ok("方向鍵打開，停在選中的", js(AT) == names[1], js(AT))
    pg.keyboard.press("ArrowUp")
    pg.keyboard.press("Enter")
    ok("上下鍵加 Enter", s.evaluate("(e) => e.selectedIndex") == 0 and js("window.changed") == 2)
    pg.keyboard.press(" ")
    ok("空白鍵打開", js(f"!!{LIST}"))
    pg.keyboard.press("Escape")
    ok("Esc 不選", js(f"!{LIST}") and s.evaluate("(e) => e.selectedIndex") == 0)
    s.click()
    js("window.hits = 0; document.addEventListener('click', () => { window.hits += 1; }, { once: false })")
    pg.mouse.click(5, 700)
    ok("點外面只關清單，那一下不給別人", js(f"!{LIST} && window.hits") == 0)
    pg.mouse.click(5, 700)
    ok("再點就是平常的點擊", js("window.hits") == 1)
    # 放不下：往上；很多：裡面捲；停用的跳過
    js("""() => { const s = document.createElement('select'); s.className = 'gr-input'; s.id = 'many'; s.style.cssText = 'position:fixed;left:40px;bottom:20px;width:120px';
        for (let i = 0; i < 80; i++) { const o = new Option(`item ${i}`); o.disabled = i === 3; s.append(o); } s.selectedIndex = 2; document.body.append(s); }""")
    pg.locator("#many").click()
    ok("下面放不下就往上、太多就捲", js(f"(() => {{ const a = document.querySelector('#many').getBoundingClientRect(), l = {LIST}, b = l.getBoundingClientRect(); return b.bottom <= a.top && b.top >= 0 && l.scrollHeight > l.clientHeight; }})()"))
    pg.keyboard.press("ArrowDown")
    ok("停用的跳過", js(AT) == "item 4", js(AT))
    pg.keyboard.type("item 45")
    ok("打字跳到", js(AT) == "item 45", js(AT))
    pg.keyboard.press("End")
    ok("到最後一個看得到", js(f"(() => {{ const a = document.querySelector('.gr-at').getBoundingClientRect(), b = {LIST}.getBoundingClientRect(); return a.bottom <= b.bottom && a.top >= b.top; }})()") and js(AT) == "item 79")
    pg.keyboard.press("Escape")


def settings(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    c.rest(400)
    pg.goto(c.base + "/#set=model")
    pg.wait_for_selector("dialog[open]")
    here = "[...document.querySelectorAll('.gr-sides-pane')].filter((e) => e.checkVisibility()).map((e) => e.querySelector('h3').textContent).join()"
    ok("網址直接打開那一類", until(f"{here} === '模型'"), js(here))
    names = js("[...document.querySelectorAll('.gr-sides-item')].map((e) => e.textContent)")
    ok("七類", names == ["通用設定", "語言", "一般", "書庫", "模型", "資料", "關於"], names)
    size = js("(() => { const r = document.querySelector('dialog').getBoundingClientRect(); return [r.width, r.height]; })()")
    pick = lambda t: pg.locator(".gr-sides-item", has_text=t).click()
    for t in names:
        pick(t)
        ok(f"{t}：框不變大小、內容沒有左右捲", js("(() => { const r = document.querySelector('dialog').getBoundingClientRect(); return [r.width, r.height]; })()") == size and js("(() => { const e = document.querySelector('.gr-sides-room'); return e.scrollWidth <= e.clientWidth; })()"))
        c.shot(f"set_{t}")
    # 對話框裡的選單
    pick("語言")
    pg.locator("dialog select:visible").first.click()
    ok("對話框裡的清單在對話框裡、看得到", js(f"!!{LIST}.closest('dialog') && {LIST}.contains(document.elementFromPoint({LIST}.getBoundingClientRect().left + 20, {LIST}.getBoundingClientRect().top + 20))"))
    pg.keyboard.press("Escape")
    c.rest(100)
    ok("Esc 只關清單、不關對話框", js(f"!{LIST} && !!document.querySelector('dialog[open]')"))
    # 深淺色
    pick("一般")
    press = lambda t: pg.get_by_role("button", name=t, exact=True).click()
    dark = "document.body.classList.contains('gr-dark')"
    press("深色")
    ok("深色：馬上換", js(dark))
    pick("語言")
    pg.locator("dialog select:visible").first.click()
    ok("深色時清單也是深的", js(f"getComputedStyle({LIST}).backgroundColor === getComputedStyle(document.querySelector('dialog')).backgroundColor"))
    c.shot("menu_dark")
    pg.keyboard.press("Escape")
    js("localStorage.setItem('gr-scheme', 'light')")
    pg.goto(c.base + "/words")
    ok("別的頁面也是、不跟著書", until(dark))
    c.rest(400)  # Firefox：請求做到一半就換頁會報錯
    pg.goto(c.base + "/#set=general")
    pg.wait_for_selector("dialog[open]")
    ok("記住選的是哪一個", until("document.querySelector('[aria-label=書架的顏色] [aria-pressed=true]')?.textContent === '深色'"))
    press("跟著書")
    ok("跟著書：回到上次讀書的", not js(dark) and js("localStorage.getItem('gr-shelf-scheme')") is None)
    # 找設定：打字就列出在哪一類，按了到那一項
    pg.goto(c.base + "/")
    pg.locator(".s-head").get_by_role("button", name="設定", exact=True).click()
    pg.get_by_label("找設定").fill("改寫紀錄")
    ok("找設定：找得到在哪一類", js("[...document.querySelectorAll('.gr-hit')].map((e) => e.innerText.replace('\\n', '｜'))") == ["改寫紀錄｜資料"], js("[...document.querySelectorAll('.gr-hit')].map((e) => e.innerText)"))
    pg.get_by_label("找設定").press("Enter")
    ok("按了就到那一類", until("document.querySelector('.gr-sides-item[aria-current=true]').dataset.at === 'data'"))
    # 窄的：先列分類，點進去，再回來
    pg.set_viewport_size({"width": 390, "height": 760})
    pg.goto(c.base + "/")
    pg.locator(".s-head").get_by_role("button", name="設定", exact=True).click()
    pg.wait_for_selector("dialog[open]")
    ok("窄的：先只有分類", until("document.querySelectorAll('.gr-sides-item').length === 7") and not js("document.querySelector('.gr-sides-room').checkVisibility()"))
    c.shot("narrow_list")
    pick("書庫")
    ok("點進去看內容", js(here) == "書放在哪裡" and not js("document.querySelector('.gr-sides-nav').checkVisibility()"), js(here))
    ok("標題寫那一類", js("document.querySelector('dialog h2').textContent") == "書庫")
    c.shot("narrow_in")
    pg.locator(".gr-sides-back").click()
    ok("再回到分類", js("document.querySelector('.gr-sides-nav').checkVisibility() && document.activeElement.textContent") == "書庫")
    pg.set_viewport_size({"width": 1100, "height": 800})


def touch(c):
    """手指點：打開自己的清單、點了就換；從選單上滑過去不打開。"""
    if c.name == "firefox":  # Playwright 的 Firefox 沒有觸控
        return
    ctx = c.br.new_context(viewport={"width": 820, "height": 1100}, has_touch=True, locale="zh-TW")
    c.spoil(ctx)
    pg = ctx.new_page()
    pg.goto(c.base + "/words")
    s = pg.locator("select").nth(1)
    s.tap()
    c.ok("手指點：打開", pg.locator(".gr-menu").count() == 1)
    lined(c, pg, s, "觸控")
    pg.locator(".gr-menu-item").nth(1).tap()
    c.ok("手指選", pg.locator(".gr-menu").count() == 0 and s.evaluate("(e) => e.selectedIndex") == 1)
    s.tap()
    pg.touchscreen.tap(400, 900)
    c.ok("手指點外面：關掉", pg.locator(".gr-menu").count() == 0)
    s.evaluate("""(e) => { const at = (y) => { const t = new Touch({ identifier: 1, target: e, clientX: 100, clientY: y }); return { touches: [t], changedTouches: [t], bubbles: true, cancelable: true }; };
        e.dispatchEvent(new TouchEvent('touchstart', at(300))); e.dispatchEvent(new TouchEvent('touchmove', at(240))); e.dispatchEvent(new TouchEvent('touchend', { ...at(240), touches: [] })); }""") if c.name == "chromium" else None
    c.ok("從上面滑過去不打開", pg.locator(".gr-menu").count() == 0)
    ctx.close()


def reading(c):
    """閱讀頁面板裡閱讀器自己的選單也換了，而且點清單不會把面板關掉。"""
    pg, js, ok = c.pg, c.js, c.ok
    book = fx.epub(c.tmp / "b.epub", title="T", author="A")
    c.open(c.add(book or c.tmp / "b.epub"))
    js("document.querySelector('.cwfm-toolbar-top button:is([title=設定],[aria-label=設定])').click()")
    pg.wait_for_selector(".cwfm-settings-panel.cwfm-open")
    c.rest(400)
    for key in ("gr_turn", "gr_layout", "gr_color", "gr_profile", "gr_more"):
        pg.locator(f".gr-side .gr-sides-item[data-at={key}]").click()
        if pg.locator(".cwfm-settings-panel select:visible").count():
            break
    s = pg.locator(".cwfm-settings-panel select:visible").first
    s.scroll_into_view_if_needed()
    c.rest(200)  # 捲動會把清單關掉
    n = s.evaluate("(e) => e.options.length")
    s.click()
    ok("閱讀器的選單也是自己的清單", js(f"{LIST}?.querySelectorAll('.gr-menu-item').length ?? 0") == n, n)
    ok("清單在最上面", js(f"{LIST}.contains(document.elementFromPoint({LIST}.getBoundingClientRect().left + 20, {LIST}.getBoundingClientRect().top + 20))"))
    c.shot("reader")
    lined(c, pg, s, "閱讀的設定")
    was = s.evaluate("(e) => e.selectedIndex")
    pg.locator(".gr-menu-item:not([aria-disabled])").nth(0 if was else 1).click()
    c.rest(200)
    ok("選得到、面板還開著", s.evaluate("(e) => e.selectedIndex") != was and js("!!document.querySelector('.cwfm-settings-panel.cwfm-open')"))
    s.click()
    pg.keyboard.press("Escape")
    c.rest(200)
    ok("Esc 只關清單、不關面板", js(f"!{LIST} && !!document.querySelector('.cwfm-settings-panel.cwfm-open')"))


MUTANTS = [
    ("ui/gr-ui.css", "28px var(--gr-s1) var(--gr-s1);border-radius", "28px var(--gr-s1) var(--gr-s4);border-radius", "展開時字不會左右移位"),
    ("ui/gr-ui.css", "right:11px;top:50%;width:5px", "left:11px;top:50%;width:5px", "勾勾在右邊"),
    ("ui/gr-ui.js", "// 進度光圈", "// 進度光圈 ", "什麼都沒改壞"),
    ("ui/gr-ui.js", "  if (s) { e.preventDefault(); openMenu(s); }\n});\non('pointerup'", "  if (s) e.preventDefault();\n});\non('pointerup'", "按一下打開自己的清單"),
    ("ui/gr-ui.js", "if (k === 'Escape' || e.altKey", "if (e.altKey", "Esc 不選"),
    ("ui/gr-ui.js", "from.closest('dialog[open]') ?? document.body", "document.body", "對話框裡的清單在對話框裡"),
    ("ui/gr-ui.js", "up = size.height > below && above > below", "up = false", "下面放不下就往上"),
    ("ui/gr-ui.js", "if (eaten) { eaten = false; eat(e); closeMenu(); }", "if (eaten) { eaten = false; closeMenu(); }", "點外面只關清單"),
    ("ui/gr-ui.js", "if (mine(e)) { eat(e); return take(menu, row(e)); }", "if (mine(e)) return take(menu, row(e));", "Locator.click"),  # 點下去沒擋住，後面就點不到了，走不到「面板還開著」
    ("web/theme.js", "own === 'book' ? read(KEY) : own", "read(KEY)", "深色：馬上換"),
    ("ui/gr-ui.css", ".gr-sided:not([data-in]) .gr-sides-room,", "", "窄的：先只有分類"),
]


def every(c):
    """書架、語言頁、「要處理什麼」、單詞本：看得到的每一個選單都打開量一次，勾勾都在右邊。"""
    pg = c.pg
    for where, go in {"書架": "/", "語言": "/#set=language", "模型": "/#set=model", "單詞本": "/words"}.items():
        pg.goto("about:blank")
        pg.goto(c.base + go)
        c.until("document.querySelector('select')", 5)
        c.rest(500)
        found = pg.locator("dialog[open] select:visible" if "#" in go else "select:visible")
        for i in range(found.count()):
            s = found.nth(i)
            if s.is_disabled() or s.get_attribute("aria-disabled") == "true":
                continue
            s.scroll_into_view_if_needed()
            s.click()
            lined(c, pg, s, f"{where} 第 {i + 1} 個選單")
            pg.keyboard.press("Escape")


def main():
    args = sys.argv[1:]
    if "--shots" in args:
        i = args.index("--shots")
        import test_flow
        test_flow.SHOTS = pathlib.Path(args[i + 1])
        test_flow.SHOTS.mkdir(parents=True, exist_ok=True)
        del args[i:i + 2]
    with sync_playwright() as pw:
        for name in [a for a in args if a in ENGINES] or ENGINES:
            run(pw, name)
        if BAD or "--mutants" not in args:
            sys.exit(1 if BAD else 0)
        missed = []
        for m in caught.left(MUTANTS):
            BAD.clear()
            try:
                run(pw, ENGINES[0], m)
            except Exception as e:  # noqa: BLE001
                BAD.append(str(e))
            good = not BAD if m[3] == "什麼都沒改壞" else any(m[3] in str(b) for b in BAD)
            caught.mark(m, good)
            print("反證", "抓到" if good else "沒抓到", m[3], "" if good else BAD[:2], flush=True)
            missed += [] if good else [m[3]]
        sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
