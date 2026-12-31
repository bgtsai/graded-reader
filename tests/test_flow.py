"""閱讀頁的改寫流程：狀態、光圈、點一下換、翻頁直接是改寫、換難度、漏句、工具列。
python3 tests/test_flow.py [引擎…] [--shots 資料夾]。先跑 build/make_reader.py 與 build/make_dict.py。
--mutants：逐條改壞，確認檢查抓得到（只用第一種引擎）。"""
import json
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import __version__, server as srv, update  # noqa: E402
from test_position import BAD, HELP, QUIET, check  # noqa: E402

SHOTS = pathlib.Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
ENGINES = [a for a in sys.argv[1:] if a in ("firefox", "chromium", "webkit")] or ["firefox", "chromium", "webkit"]

MORE = """() => {
  const F = window.F = __gr.flow;
  F.sid = (i, n) => i + ':' + n;
  window.S = () => { const s = F.state(); return { kind: s.kind, text: s.text, ring: s.ring, green: !!s.green, gaps: s.gaps, level: F.level }; };
  window.ringNow = () => document.querySelector('.gr-ring').dataset.state;
  // 這一頁上每一段顯示的是哪一級（沒有換的是 -）
  window.levels = () => F.pages[0].filter((i) => F.wanted(i)).map((i) => F.shown.get(F.ch.els[i]) ?? '-').join(' ');
  // 每畫一格看一次：這一頁有沒有出現過還沒換的段落
  window.watch = () => { window.seen = []; const f = () => { try { F.pages = F.pages; const p = T.page(); window.seen.push(p); } catch (e) {} if (window.seen) window.raf = requestAnimationFrame(f); }; f(); };
}"""


# 音標：看得到的那幾個，字多大、是不是內文的顏色
IPA = "(box) => [...document.querySelectorAll(box + ' .gr-ipa')].filter((e) => e.offsetWidth && e.textContent.length > 2).map((e) => [getComputedStyle(e).fontSize, getComputedStyle(e).color === getComputedStyle(e.closest('.gr')).color].join())"


class Case:
    def __init__(self, pw, name, tmp, mutant=None):
        self.name, self.tmp, self.spoil = name, tmp, lambda ctx: None  # 另外開的視窗也要換上改壞的程式
        self.ctl(delay=0.01)
        self.app = srv.App(tmp / "data")
        self.plainly = fx.follows(self.app)  # 真正的 settings.update
        model = tmp / "fake.gguf"
        model.write_bytes(b"GGUF" + b"0" * 100)
        self.app.settings.update({"model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py"), "mark_seconds": 1, "dwell_ms": 100, "setup_done": True, "tips_seen": True, "prep": False})
        self.server = srv.make_server(self.app, 0)
        srv.serve_in_background(self.server)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.pw, self.errs = pw, []
        self.browse()
        if mutant:
            file, old, new = mutant[:3]
            file = file if "/" in file else f"web/reader/{file}"
            code = (ROOT / file).read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            self.spoil = lambda ctx: ctx.route(f"**/{file}", lambda r: r.fulfill(body=code.replace(old, new), content_type="text/css" if file.endswith(".css") else "text/javascript"))
            self.spoil(self.ctx)

    def browse(self):
        """開瀏覽器。"""
        self.br = getattr(self.pw, self.name).launch()
        self.ctx = self.br.new_context(viewport={"width": 1100, "height": 800}, locale="zh-TW")
        self.pg = self.ctx.new_page()
        self.pg.set_default_timeout(6000)
        self.pg.set_default_navigation_timeout(30000)  # Windows 上瀏覽器第一次開網頁可能要十幾秒
        self.pg.on("pageerror", lambda e: self.errs.append(str(e) + " " + str(e.stack)[:700]) if not any(x in str(e) for x in QUIET) else None)
        self.pg.on("console", lambda m: self.errs.append(f"{m.text} {m.location.get('url')}") if m.type == "error" and not any(x in m.text for x in QUIET) else None)

    def ctl(self, **kw):
        path = self.tmp / "ctl.json"
        os.environ["FAKE_CTL"] = str(path)
        (self.tmp / "ctl.tmp").write_text(json.dumps({"shrink": True, **kw}))
        fx.swap(self.tmp / "ctl.tmp", path)

    def close(self):
        self.br.close()
        self.server.shutdown()
        self.app.close()

    def ok(self, label, ok, got=""):
        check(f"{self.name} {label}", ok, got)

    def js(self, code, arg=None):
        return self.pg.evaluate(code, arg)

    def tab(self, key):
        """書架的〔設定〕換到哪一類：language、general、library、model、data、about。"""
        self.pg.locator(f".gr-sides-item[data-at={key}]").click()

    def rest(self, ms=300):
        self.pg.wait_for_timeout(ms)

    def until(self, code, seconds=8):
        """等到成立；等不到回傳 False，由呼叫的檢查報錯。"""
        end = time.time() + seconds
        while time.time() < end:
            try:
                if self.js(code):
                    return True
            except Exception as e:  # noqa: BLE001 — 正在換頁，等新的一頁
                if not any(w in str(e) for w in ("context was destroyed", "navigat", "of null", "is null", "null is not")):  # 新的一頁還沒有內容
                    raise
            self.pg.wait_for_timeout(30)
        return False

    def add(self, path):
        with open(path, "rb") as f:
            return self.app.books.add_file(f, os.path.getsize(path), os.path.basename(path))["id"]

    def open(self, book):
        self.pg.goto(f"{self.base}/read/{book}")
        self.pg.wait_for_selector("#cwfm-loading", state="detached", timeout=30000)
        self.pg.wait_for_function("window.__gr?.flow?.ch?.paras", timeout=15000)
        self.js(HELP)
        self.js(MORE)

    def shot(self, name):
        if SHOTS:
            self.pg.screenshot(path=str(SHOTS / f"{self.name}_{name}.png"))

    def button(self, text=None):
        """按工具列中間那一組。工具列會自動收起來，先移到上緣叫出來。"""
        self.pg.mouse.move(300, 300)
        self.pg.mouse.move(400, 3)
        self.rest(350)
        if text in ("改寫", "中文", "原文"):  # 單頁時在正中央那顆的選單裡；正在對照就先回單頁
            if self.js("F.want === 'compare'"):
                self.pg.locator(".read-center .gr-seg").get_by_role("button", name="單頁", exact=True).click()
                self.rest(200)
            if self.pg.locator(".read-pages [data-side=one]").inner_text() == text:
                return
            self.pg.locator(".read-pages [data-side=one]").click()
            menu = self.pg.locator(".read-menu .read-line")
            if text == "中文":
                menu.get_by_role("menuitemradio", name=text).first.click()
            elif text == "原文":
                menu.first.get_by_role("button", name=text, exact=True).click()
            else:
                menu.first.get_by_role("button", name=self.js("F.level"), exact=True).click()
            self.pg.mouse.move(400, 3)
            self.rest(200)
            return
        b = self.pg.locator(".read-center .gr-seg").get_by_role("button", name=text, exact=True) if text else self.pg.locator(".read-center .gr-pill")
        b.click()
        self.rest(200)

    def click_sentence(self, i, n):
        """點第 i 段第 n 句（原文）的第一個字。"""
        x, y = self.js("""([i, n]) => { const p = F.ch.els[i], q = T.P.pointAt(p, F.ch.paras[i].sentences[n][0]), r = F.ch.doc.createRange();
          r.setStart(q.node, q.offset); r.setEnd(q.node, q.offset + 2); const c = r.getClientRects()[0], f = F.ch.doc.defaultView.frameElement.getBoundingClientRect();
          return [c.left + f.left + 4, c.top + f.top + c.height / 2] }""", [i, n])
        self.pg.mouse.click(x, y)


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    try:
        flow(c)
        languages(c)
        leave(c)
        c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def flow(c):
    js, ok, pg = c.js, c.ok, c.pg
    book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True))

    # ---- 模型載入中 ----
    c.ctl(load_s=10, delay=0.12)  # 慢的電腦開書要好幾秒，太短會先載入好
    c.app.engine.start()
    c.open(book)
    c.rest()
    s = js("S()")
    ok("載入中：灰點、沒有光圈、寫出原因", s["kind"] == "idle" and "模型" in s["text"] and js("ringNow()") == "off", s)
    ok("載入中：說一聲目前顯示原文", "目前顯示原文" in pg.locator(".read-notice").inner_text() and js("document.querySelector('.read-notice').dataset.off") is None)
    c.shot("1_loading")

    # ---- 改寫中 → 綠 ----
    ok("模型好了就開始", c.until("S().kind === 'busy' && S().ring > 0.1", 20), js("S()"))
    before = js("T.page()")
    mid = js("S()")
    ok("改寫中：藍光圈、有剩餘時間", js("ringNow()") == "busy" and 0 < mid["ring"] < 1 and "約" in mid["text"], mid)
    ok("光圈在工具列上面", js("Number(getComputedStyle(document.querySelector('.gr-ring')).zIndex) > Number(getComputedStyle(document.querySelector('.cwfm-toolbar-top')).zIndex)"))
    ok("提示收起來", js("document.querySelector('.read-notice').dataset.off") == "")
    c.shot("2_busy")
    c.ctl(delay=0.01)
    ok("這一頁好了：綠光圈", c.until("S().green", 20) and js("ringNow()") == "ok", js("S()"))
    ok("好了也不會自己換", js("T.page()") == before and js("levels()").replace(" ", "").strip("-") == "", js("levels()"))
    c.shot("3_green")

    # ---- 點一下換 ----
    target = js("() => { const i = F.pages[0].filter((i) => F.wanted(i) && F.ch.paras[i].sentences.length > 2)[0]; return [i, 2] }")
    js("F.greenAt = performance.now()")
    c.click_sentence(*target)
    ok("剛變綠的那一下不換", js("T.page()") == before)
    ok("剛變綠的那一下是查字", js("!!document.querySelector('.read-card:not([hidden])')"))
    pg.keyboard.press("Escape")
    c.rest(700)  # 太快的第二下會變成雙擊選字
    c.click_sentence(*target)
    want = js("([i, n]) => T.Q.spansOf(F.ch.els[i])?.[n]?.textContent", target)
    ok("點一下就換，點到的那句在頁首", bool(want) and js("T.page()").startswith(" ".join(want.split()[:3])), (want, js("T.page()")[:80]))
    ok("那一句標出來", js("([i, n]) => T.Q.spansOf(F.ch.els[i])[n].classList.contains('gr-mark') && getComputedStyle(T.Q.spansOf(F.ch.els[i])[n]).backgroundColor !== 'rgba(0, 0, 0, 0)'", target))
    c.shot("4_swapped")
    c.rest(2000)
    ok("標記過一會兒不見", js("T.doc().querySelectorAll('.gr-mark').length") == 0)

    # ---- 往後備好 ----
    ok("換好後光圈收起來", c.until("ringNow() === 'off' && S().kind === 'ok'", 15), js("S()"))
    ok("往後備好 6 頁", c.until("F.progress.ahead >= 6", 25), js("F.progress"))
    turns(c)

    # ---- 換難度 ----
    c.ctl(delay=0.05)
    level = js("levels()")
    calls = []
    pg.on("request", lambda r: calls.append(json.loads(r.post_data)["level"]) if '"level":' in (r.post_data or "") else None)   # 排程、記在書上、拿存檔，哪一個送出去都算
    pg.keyboard.press("]")
    pg.keyboard.press("]")
    ok("連按兩次：馬上顯示 C1", pg.locator(".read-center .gr-pill").inner_text() == "C1", pg.locator(".read-center .gr-pill").inner_text())
    ok("內文還是原本的", js("levels()") == level, js("levels()"))
    ok("最難時〔更難〕停用、寫原因", js("(() => { const b = [...document.querySelectorAll('.read-level > .gr-icon')].at(-1); return b.getAttribute('aria-disabled') === 'true' && !!b.title })()"))
    c.rest(700)
    ok("停手才送，中間那級不送", "B2" not in calls and "C1" in calls, calls)
    ok("寫著先顯示 B1", "先顯示 B1" in js("S().text"), js("S()"))
    ok("難度存在這本書上，不動預設的", c.app.settings.get("levels").get("en", "B1") == "B1" and c.app.books.state(book).get("level") == "C1")
    c.ctl(delay=0.005)
    ok("C1 好了", c.until("S().green", 25), js("S()"))
    first = js("F.sentenceAtStart()")
    pg.keyboard.press("Enter")
    ok("Enter 也能換，頁首還是同一句", settle(c) and set(js("levels()").split()) == {"C1"} and js("F.sentenceAtStart()") == first, (js("levels()"), first, js("F.sentenceAtStart()")))
    pg.keyboard.press("[")
    pg.keyboard.press("[")
    ok("換回有存檔的一級：直接換，不用點", c.until("levels().split(' ').every((x) => x === 'B1') && !S().green", 4), (js("levels()"), js("S()")))
    c.rest()

    # ---- 原文 ----
    here = js("F.sentenceAtStart()")
    c.button("原文")
    ok("看原文：全部換回來、光圈不亮", js("T.doc().querySelectorAll('gr-p').length") == 0 and js("ringNow()") == "off" and js("F.sentenceAtStart()") == here, (here, js("F.sentenceAtStart()")))
    c.button("改寫")
    ok("切回改寫：直接就是改寫，還在同一句", set(js("levels()").split()) == {"B1"} and js("F.sentenceAtStart()") == here, (js("levels()"), here, js("F.sentenceAtStart()")))

    # ---- 重新改寫、漏句、重試 ----
    c.rest()
    # 附近只出現一次的句子：「Part 0 of chapter 1.」每一段都有，補好一段、排版往前移之後，下一段的漏句就跑進這一頁
    word = js("""() => { const near = (i) => F.ch.texts.slice(Math.max(0, i - 6), i + 7).join(' ').replace(/\\s+/g, ' '), page = F.pages[0].filter((i) => F.wanted(i));
      for (const i of [...page.slice(1), page[0]]) for (const [a, b] of F.ch.paras[i].sentences) { const s = F.ch.texts[i].slice(a, b).replace(/\\s+/g, ' ').trim(); if (s.length > 25 && near(i).split(s).length === 2) return s; } }""")
    c.ctl(drop={word: 9}, delay=0.03)
    c.button()
    c.rest()
    c.shot("5_panel")
    pg.locator(".read-pop:visible").get_by_role("button", name="重新改寫").click()
    ok("重新改寫：光圈亮、舊的照樣看", c.until("ringNow() === 'busy'", 3) and set(js("levels()").split()) == {"B1"}, js("S()"))
    ok("重新改寫好了要點才換", c.until("S().green", 15), js("S()"))
    pg.keyboard.press("Escape")
    ok("Esc 關掉面板", pg.locator(".read-pop:visible").count() == 0)
    pg.keyboard.press("Enter")
    c.rest()
    ok("漏句：琥珀點、寫幾句", c.until("S().kind === 'warn'", 10) and js("S().gaps") >= 1, (js("S()"), word))
    gap = js("""() => { const s = F.pages[0].flatMap((i) => T.Q.spansOf(F.ch.els[i]) ?? []).filter((s) => s.classList.contains('gr-gap')), b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect();
      for (const x of s) for (const c of x.getClientRects()) if (c.left + f.left > b.left && c.left + f.left < b.right) return [c.left + f.left + 5, c.top + f.top + c.height / 2, getComputedStyle(x).textDecorationStyle] }""")
    ok("漏句有虛線底線", bool(gap) and gap[2] == "dashed", gap)
    c.ctl(delay=0.03)
    if gap:
        pg.mouse.click(gap[0], gap[1])
        c.rest(200)
        c.shot("6_gap")
        ok("點漏句：說明與重試", "沒有改寫成功" in pg.locator(".read-pop:visible").inner_text())
        pg.locator(".read-pop:visible").get_by_role("button", name="重試").click()
        ok("重試好了", c.until("S().green", 15), js("S()"))
        pg.keyboard.press("Enter")
        c.rest()
        settle(c)
        ok("漏句補上了", js("S().kind") == "ok" and js("S().gaps") == 0, js("S()"))

    # ---- 跳章、下一章、重開 ----
    ok("後面的章先讀好", c.until("F.chapters.split.has(1)", 5))
    c.ctl(delay=0.002)
    js("T.v.goTo('OEBPS/text/c3.xhtml')")
    ok("跳到沒改寫過的章：先看原文", c.until("F.ch.index === 2 && levels()", 5) and "-" in js("levels()"), js("levels()"))
    ok("馬上改寫這一頁", c.until("S().green && F.progress.ahead > 1", 15), js("S()"))
    js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.rest(700)
    js("T.v.addEventListener('load', () => { window.atLoad = F.ch.els.filter((p) => F.shown.has(p)).length }, { once: true })")
    js("watch()")
    js("T.v.goTo('OEBPS/text/c3.xhtml')")
    c.rest(900)
    seen = js("(() => { const s = window.seen; window.seen = null; return s })()")
    bare = [p[:60] for p in seen if "3 " in p[:12] and "B1~" not in p]
    ok("跳到別章，一打開就是改寫", "B1~" in js("T.page()") and not bare, (bare[:2], js("T.page()")[:100]))
    ok("排版之前就換好了", js("window.atLoad") > 0, js("window.atLoad"))
    c.rest(500)
    saved = js("F.pageStart()")
    c.open(book)
    ok("重開：不用點就是改寫", c.until("levels() && levels().split(' ').every((x) => x === 'B1')", 5), js("levels()"))
    ok("重開在同一個地方", js("F.pageStart()") == saved, (saved, js("F.pageStart()")))

    # ---- 連線斷掉再連上 ----
    c.app.db.run("DELETE FROM rewrite")
    c.app.rewriter._have.clear()
    c.ctl(delay=0.3)
    c.open(book)
    for _ in range(100):  # 這一頁真的連上了才切得斷
        if js("F.client") in list(c.app.hub._subs.values()):
            break
        c.rest(20)
    for q in list(c.app.hub._subs):
        q.put(None)
    ok("斷線：寫出來", c.until("/斷了/.test(S().text)", 3), js("S()"))
    # 斷線前送出的請求，回應晚到：不能把「斷了」清掉
    late = js("""async () => { const real = window.fetch; let go; window.fetch = async (...a) => { const r = await real(...a); if (/rewrite.plan/.test(a[0])) await new Promise((d) => { go = d; }); return r; };
      F.tell(true); for (let i = 0; i < 100 && !go; i++) await new Promise((d) => setTimeout(d, 20)); F.cut = true; F.error = '跟小程式的連線斷了，重新連線中'; go(); await new Promise((d) => setTimeout(d, 60)); window.fetch = real; return F.error; }""")
    ok("斷線時別的回應晚到，訊息還在", "斷了" in late, late)
    c.ctl(delay=0.005)
    c.rest(600)
    ok("重新連上後，中間改寫好的也拿得到", c.until("S().green", 15), js("S()"))
    del c.errs[:]  # 斷線、換頁時瀏覽器自己會印

    # ---- 模型暫停 ----
    js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.rest(300)
    c.app.db.run("DELETE FROM rewrite")
    c.app.rewriter._have.clear()
    c.app.engine.pause()
    c.open(book)
    c.rest()
    ok("暫停時：灰點、寫原因", js("S().kind") == "idle" and "暫停" in js("S().text") and "暫停" in pg.locator(".read-notice").inner_text(), js("S()"))
    c.button()
    pg.locator(".read-pop:visible").get_by_role("button", name="重試").click()
    ok("面板的〔重試〕會叫醒模型", c.until("S().green", 20), js("S()"))
    pg.mouse.click(550, 300)
    ok("面板開著時點書頁只關面板", pg.locator(".read-pop:visible").count() == 0 and "-" in js("levels()"), js("levels()"))

    toolbar(c)
    scrolling(c)


def turns(c):
    """翻頁：下一頁直接是改寫、接得上、看不到原文閃過；往回翻也是。"""
    js, ok = c.js, c.ok
    # 下一頁的可能剛才就一起換了：換回還沒換的樣子
    back = """(which) => { const now = F.pages[0], list = F.ch.els.filter((p, i) => (which > 0 ? F.pages[1].includes(i) && !now.includes(i) : i < now[0]) && F.shown.has(p));
      for (const p of list) F.shown.delete(p); if (list.length) T.B.change(list.map((p) => ({ p, out: null })), F.pageStart()); F.refresh(); return list.length }"""
    js(back, 1)
    fresh = js("() => F.pages[1].some((i) => !F.shown.has(F.ch.els[i]))")
    ok("下一頁還沒換上（要測的就是翻頁那一刻）", fresh)
    # 照原本的排版，下一頁是從哪一句開始
    want = js("""() => { const b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect(), i = F.pages[1].find((k) => F.wanted(k)), p = F.ch.els[i];
      for (let n = 0; n < F.ch.paras[i].sentences.length; n++) { const [a, z] = F.ch.paras[i].sentences[n], sp = T.Q.spansOf(p)?.[n];
        let rects; if (sp) rects = [...sp.getClientRects()]; else { const q = T.P.pointAt(p, a), e = T.P.pointAt(p, z, true), r = T.doc().createRange(); r.setStart(q.node, q.offset); r.setEnd(e.node, e.offset); rects = [...r.getClientRects()]; }
        if (rects.some((x) => x.width > 2 && x.left + f.left > b.right - 1)) return { i, n }; } }""")
    js("watch()")
    js("T.v.next()")
    c.rest(400)
    seen = js("(() => { const s = window.seen; window.seen = null; return s })()")
    got = js("F.sentenceAtStart()")
    ok("下一頁直接是改寫", set(js("levels()").split()) == {"B1"}, js("levels()"))
    ok("下一頁從接著的那一句開始", got == want, (want, got))
    pages = list(dict.fromkeys(seen))
    ok("翻頁時沒有閃過別的內容", len(pages) <= 2, [p[:50] for p in pages])
    c.until("F.pages[0].length", 2)
    ok("前一頁先弄回還沒換的樣子", js(back, -1) > 0)
    c.rest(200)
    now = js("T.page()")
    # 往回：前一頁的結尾要接到這一頁的開頭
    js("T.v.prev()")
    c.rest(400)
    back = js("T.page()")
    seen = js("levels()")
    js("T.v.prev()")  # 前一頁可能整頁都是同一段，再往前一頁才看得出來
    c.rest(400)
    ok("往回翻也是改寫", set((seen + " " + js("levels()")).split()) == {"B1"}, (seen, js("levels()")))
    # 換了長短之後重新排版，前一頁可能多排進幾行（會重複看到），但中間不能漏掉
    whole = " ".join(js("(() => { const b = T.doc().body.cloneNode(true); b.querySelectorAll('gr-o').forEach((e) => e.remove()); return b.innerHTML.replace(/<br[^>]*>|<\\/(p|li|div|td|h1|blockquote)>/g, ' ').replace(/<[^>]+>/g, '') })()").replace("&nbsp;", " ").split())
    tail, head = " ".join(back.split()[-8:]), " ".join(now.split()[:8])
    at = whole.find(tail)
    ok("往回翻中間沒有漏掉", at >= 0 and whole.find(head) >= 0 and at + len(tail) >= whole.find(head) - 1, (tail, head, at, whole.find(head)))
    # 翻得比改寫快：翻到沒準備好的頁，是原文＋藍光圈；快速連按不會亂
    c.ctl(delay=0.3)
    for _ in range(14):
        js("T.v.next()")
        c.rest(130)
    c.rest(200)
    ok("翻太快：看得到原文、光圈亮", "-" in js("levels()") and js("ringNow()") == "busy", (js("levels()"), js("S()")))
    c.ctl(delay=0.005)
    ok("後來變綠", c.until("S().green", 20), js("S()"))
    js("T.v.prev()")
    c.rest(400)
    c.ctl(delay=0.005)
    c.until("S().green || S().kind === 'ok'", 20)
    c.pg.keyboard.press("Enter")
    c.rest()


def settle(c):
    """新的一級比較短，頁尾可能多放進一段還沒好的，那一段再等一次、再按一次。"""
    for _ in range(3):
        if c.js("S().kind === 'ok' && !S().green"):
            break
        c.until("S().green || S().kind === 'ok'", 10)
        c.pg.keyboard.press("Enter")
        c.rest(100)
    return True


def toolbar(c):
    js, ok, pg = c.js, c.ok, c.pg
    c.rest()
    js("__cwfm.settings.autoHideToolbar = false")
    pg.mouse.move(400, 3)
    for w, steps, modes in ((1100, True, True), (860, True, True), (620, False, True), (380, False, False)):
        pg.set_viewport_size({"width": w, "height": 800})
        c.rest(500)
        pg.mouse.move(w / 2, 300)
        pg.mouse.move(w / 2 - 20, 3)
        c.rest(350)
        got = js("""() => { const m = document.querySelector('.read-center'), mine = [...m.children].filter((e) => e.offsetWidth), bar = [...mine, ...document.querySelector('.cwfm-toolbar-top').children].filter((e) => e !== m && e.offsetWidth && !e.className.includes?.('spacer'));
          const hit = mine.filter((x) => { const r = x.getBoundingClientRect(); return bar.some((e) => { const b = e.getBoundingClientRect(); return e !== x && b.right > r.left - 4 && b.left < r.right + 4 }) }).length;
          const all = [...m.querySelectorAll('button')].filter((b) => b.offsetWidth).every((b) => { const x = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(x.left + x.width / 2, x.top + x.height / 2)) });
          return { hit, all, steps: !!m.querySelector('.read-level .gr-icon').offsetWidth, modes: !!m.querySelector('.gr-seg').offsetWidth, mid: (() => { const s = m.querySelector('.read-pages').getBoundingClientRect(); return Math.abs(s.left + s.width / 2 - innerWidth / 2); })() } }""")
        ok(f"寬 {w}：工具列不重疊、都點得到", not got["hit"] and got["all"] and got["steps"] == steps and got["modes"] == modes, got)
        if w == 1100:
            ok("看哪一種放在正中間", got["mid"] <= 1, got)
        c.shot(f"7_width{w}")
    c.button()
    c.rest(200)
    ok("窄的時候看哪一種在面板裡", pg.locator(".read-pop:visible").locator("#read-pick-2-lang").is_visible())
    ok("面板沒有超出畫面", js("(() => { const r = document.querySelector('.read-pop:not([hidden])').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight })()"))
    c.shot("8_narrow_panel")
    pg.keyboard.press("Escape")
    pg.set_viewport_size({"width": 1100, "height": 800})
    c.rest(500)
    text = js("[...document.querySelectorAll('.cwfm-panel')].map((e) => e.textContent).join(' ')")
    for note in update.changes(__version__, "zh-Hant"):   # 「關於」裡這一版改了什麼：我們自己寫的，會提到 Docker
        text = text.replace(note, "")
    ok("用不到的介面收掉了", not any(x in text for x in ("雲端", "重新看教學", "Docker")) and "閱讀器版本" in text, [x for x in ("雲端", "重新看教學", "Docker") if x in text])
    ok("英文書的排版預設", js("[__cwfm.settings.letterSpacing, __cwfm.settings.lineSpacing]") == [0, 1.5], js("[__cwfm.settings.letterSpacing, __cwfm.settings.lineSpacing]"))
    js("document.documentElement.dataset.cwfmScheme = document.documentElement.dataset.cwfmScheme === 'dark' ? 'light' : 'dark'")
    c.rest(200)
    c.button()
    c.rest(200)
    ok("介面深淺跟著換", js("document.querySelector('.read-center').classList.contains('gr-dark') === (document.documentElement.dataset.cwfmScheme === 'dark')"))
    c.shot("9_other_theme")
    pg.keyboard.press("Escape")


def scrolling(c):
    js, ok = c.js, c.ok
    c.until("S().green", 20)
    js("() => { __cwfm.settings.flow = 'scrolled'; T.r.setAttribute('flow', 'scrolled') }")
    c.rest(700)
    js("T.v.goToFraction(0.12)")
    c.rest(100)
    spot = """() => { const p = F.ch.els.find((p) => p.getBoundingClientRect().bottom + T.doc().defaultView.frameElement.getBoundingClientRect().top > T.box().top + 20);
      return [F.ch.els.indexOf(p), Math.round(p.getBoundingClientRect().top + T.doc().defaultView.frameElement.getBoundingClientRect().top)] }"""
    ok("捲動：後面的會先備好", c.until("F.progress?.ahead >= 3", 25), js("F.progress"))
    # 畫面上面的全部當成要重換一次（換另一個長度），逼它在看不到的地方改變高度
    js("""() => { F.ch.els.forEach((p, i) => { if (i < F.pages[0][0] && F.shown.has(p)) { F.stale.add(p); F.chapters.put(F.ch.paras[i].key, 'B1', F.ch.paras[i].sentences.map(() => 'Short.')); } }) }""")
    js("[...__cwfm.shadowMap.get(T.r).querySelectorAll('*')].find((e) => e.scrollHeight > e.clientHeight + 50).scrollTop += 150")
    c.rest(100)
    a = js(spot)
    c.rest(1100)
    b = js(spot)
    ok("捲動：畫面外的換好了", c.until("F.ch.els.every((p, i) => F.pages[0].includes(i) || !F.wanted(i) || !F.ready(i) || F.fine(i))", 5))
    ok("捲動：看得到的沒動", a[0] == b[0] and abs(a[1] - b[1]) <= 1, (a, b, js("levels()")))


def languages(c):
    for lang, label in (("nl", "標了荷蘭文"), ("", "沒標語言、內容是荷蘭文")):
        book = c.add(fx.epub(c.tmp / f"f{lang}.epub", title=f"F{lang}", lang=lang, chapters=["De oude man liep langzaam naar de rivier en keek naar het water. Hij wist niet waarom het kind naar hem lachte. " * 6] * 2, cover=False))
        c.open(book)
        c.rest()
        s = c.js("S()")
        c.ok(f"{label}：不改寫、按鈕停用並寫原因", "沒有這種語言" in s["text"] and c.js("ringNow()") == "off" and c.js(
            "[...document.querySelectorAll('.read-level > .gr-icon, .read-pages [data-side=one], .read-center .gr-seg > button')].every((b) => b.getAttribute('aria-disabled') === 'true' && b.title)"), s)


# 每一條改壞一處，後面是該抓到它的檢查（名稱的一部分）；第一條什麼都沒改壞，要全部通過
def leave(c):
    """換了難度、模式，馬上離開這一頁（還沒停手的那 0.4 秒）也要記住。"""
    c.app.settings.update({"mode": "rewrite"})
    book = c.add(fx.rich_epub(c.tmp / "leave.epub", unique=True))
    c.open(book)
    had = len(c.errs)
    want = c.js("() => { const to = F.level === 'A2' ? 'B2' : 'A2'; F.setLevel(to); F.setMode('compare'); location.href = '/words'; return to; }")
    end = time.time() + 5
    while time.time() < end and (c.app.books.state(book).get("level") != want or c.app.settings.get("mode") != "compare"):
        c.rest(50)
    c.ok("換難度後馬上離開：記住了", c.app.books.state(book).get("level") == want, (want, c.app.books.state(book).get("level")))
    c.ok("換模式後馬上離開：記住了", c.app.settings.get("mode") == "compare", c.app.settings.get("mode"))
    # 離開時還在讀的（書的內容、改寫）瀏覽器會取消，WebKit、Firefox 會印出來；存檔失敗的訊息不一樣，照樣算錯誤
    c.errs[had:] = [e for e in c.errs[had:] if not any(e.startswith(f"[gr] TypeError: {x}") for x in ("Load failed", "NetworkError", "Failed to fetch"))]


MUTANTS = [
    ("flow.js", "addEventListener('pagehide', () => this.keepLevel());", "", "換難度後馬上離開"),
    ("flow.js", "error: this.cut ? this.error : ''", "error: ''", "訊息還在"),
    ("flow.js", "let busy = false;", "let busy = false; // 沒有改壞", None),
    ("flow.js", "renderer.page <= renderer.pages - 2) this.swap();", "false) this.swap();", "下一頁直接是改寫"),
    ("flow.js", "if (!renderer.scrolled && renderer.page > 1) this.swap();", "", "往回翻也是改寫"),
    ("flow.js", "performance.now() - this.greenAt < FRESH_GREEN_MS", "false", "剛變綠的那一下不換"),
    ("flow.js", "const at = hit ? this.cfiOf(hit) : this.pageStart();", "const at = this.pageStart();", "點到的那句在頁首"),
    ("flow.js", "this.levelTimer = setTimeout(() => this.settle().catch((e) => this.trouble(e)), LEVEL_WAIT_MS);", "this.settle();", "中間那級不送"),
    ("flow.js", "if (this.kinds.some((k) => this.waiting(k))) this.replace(null);", "", "直接換，不用點"),
    ("flow.js", "const list = this.take();\n      if (!this.cmp.on) place(list);", "", "排版之前就換好了"),
    ("flow.js", "if (!first) this.catchUp();", "", "重新連上後"),
    ("input.js", "if (bar.open || (doc === document && bar.wasOpen))", "if (false)", "只關面板"),
    ("bar.js", "if (this.layOut()) break;", "this.layOut(); break;", "寬 620"),
    ("flow.js", "if (Math.abs(d) >= 0.5) this.scroller.scrollTop += d;", "", "看得到的沒動"),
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
