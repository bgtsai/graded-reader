"""查字卡片、整句、單詞本。python3 tests/test_words.py [引擎…] [--shots 資料夾]。先跑 build/make_reader.py 與 build/make_dict.py。
--mutants：逐條改壞，確認檢查抓得到（只用第一種引擎）。ONLY="程式片段" 只跑一條。"""
import json
import os
import pathlib
import sys
import tempfile
import time

import caught
from playwright.sync_api import sync_playwright

import test_flow as tf
from test_flow import BAD, ENGINES, ROOT, Case, check, fx
from graded_reader.packs import PAIR

VOICE = """() => { window.spoken = []; const S = window.SpeechSynthesis?.prototype;
  if (S && !window.noVoice) { S.getVoices = () => [{ lang: 'zh-TW', name: 'z' }, { lang: 'en-GB', name: 'b', localService: true }, { lang: 'en-US', name: 'a', localService: true }]; S.speak = (u) => spoken.push([u.text, u.lang]); S.cancel = () => {};
    window.SpeechSynthesisUtterance = function (t) { this.text = t; }; } }"""
TOOLS = """() => {
  window.card = () => { const c = document.querySelector('.read-card'); return c.hidden ? '' : c.innerText; };
  window.part = (n) => { const e = document.querySelector(`.read-card [data-part="${n}"]`); return e && e.offsetHeight ? e.innerText : ''; };
  window.lit = (n) => { const h = T.doc().defaultView.CSS.highlights.get(n); return h ? [...h].map((r) => r.toString()).join('|') : ''; };
  // 這一頁看得到的字裡，第一個等於 word 的（after 給了就從那之後找），回傳中間的位置
  window.at = (word, skip = 0) => { const w = T.doc().createTreeWalker(T.doc().body, 4), b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect();
    for (let n = w.nextNode(); n; n = w.nextNode()) for (const m of n.data.matchAll(new RegExp('(?<![A-Za-z])' + word + '(?![A-Za-z])', 'g'))) {
      const r = T.doc().createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + word.length); const c = r.getClientRects()[0];
      if (c?.width && c.left + f.left > b.left && c.right + f.left < b.right && c.top + f.top > b.top && c.bottom + f.top < b.bottom && !skip--) return [(c.left + c.right) / 2 + f.left, (c.top + c.bottom) / 2 + f.top, c.left + f.left, c.right + f.left];
    } };
  window.cardBox = () => { const r = document.querySelector('.read-card').getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; };
}"""


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    c.ctx.add_init_script(f"({VOICE})()")
    try:
        cards(c)
        mouse(c)
        book_page(c)
        idle(c)
        errs = [e for e in c.errs if "/api/ask/" not in e]  # 模型沒好時的 503，瀏覽器自己會印
        c.ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def mouse(c):
    """卡片的叉叉、滑鼠離開就關；滑鼠移到哪一句就標起來。"""
    js, ok, pg = c.js, c.ok, c.pg
    pg.keyboard.press("Escape")
    c.app.settings.update({"mode": "original", "auto_add": False})
    c.open(c.book)
    js(TOOLS)
    c.rest(500)
    spot = lambda w: js("(w) => at(w, 0)", w)[:2]

    def card(word="walk"):
        pg.mouse.click(*spot(word))
        c.until("part('dict')", 3)
        c.rest(400)
        return js("cardBox()")
    b = card()
    pg.locator(".read-card").get_by_role("button", name="關閉").first.click()
    ok("叉叉關卡片", js("card()") == "" and js("lit('gr-word')") == "", js("card()"))
    c.rest(400)
    b = card()
    c.rest(500)
    ok("滑鼠還沒進卡片，不會自己關", js("card()") != "")
    # ---- 句子跨好幾行：避開整句，不是只避開那個字所在的一行 ----
    wide = b["r"] - b["l"]
    pg.keyboard.press("Escape")
    c.rest(400)
    far = js(WRAPPED, wide)
    ok("找得到跨行的句子", bool(far), far)
    if far:
        pg.mouse.click(far["x"], far["y"])
        c.until("part('dict')", 3)
        c.rest(300)
        ok("跨行的句子：卡片蓋不到下一行", js("lit('gr-word')") == far["word"] and js(CLEAR), (far, js("lit('gr-word')"), js("cardBox()")))
        pg.keyboard.press("Escape")
        c.rest(400)
    b = card()
    c.rest(300)
    # ---- 內容比放得下的多：換到放得下的那一邊；滾輪捲的是卡片，不是翻頁 ----
    line = "(n) => { const c = document.querySelector('.read-card'); for (let i = 0; i < n; i++) { const d = document.createElement('div'); d.textContent = '多一行解釋'; c.append(d); } __gr.card.place(); return { ...cardBox(), h: c.clientHeight, all: c.scrollHeight }; }"
    big = js(line, 4)
    ok("卡片長高了也整張看得到", big["all"] <= big["h"] + 1 and big["t"] >= 0 and big["b"] <= 800, big)
    big, at_ = js(line, 60), js("document.querySelector('.cwfm-progress-wrap input').value")
    ok("再長也不超出螢幕", big["t"] >= 0 and big["b"] <= 800 and big["all"] > big["h"], big)
    pg.mouse.move((big["l"] + big["r"]) / 2, (big["t"] + big["b"]) / 2, steps=3)
    for _ in range(3):
        pg.mouse.wheel(0, 120)
        c.rest(150)
    c.rest(700)
    ok("在卡片上轉滾輪：捲卡片，不翻頁", js("document.querySelector('.read-card').scrollTop") > 50 and js("document.querySelector('.cwfm-progress-wrap input').value") == at_, [js("document.querySelector('.read-card')?.scrollTop"), at_])
    pg.keyboard.press("Escape")
    c.rest(400)
    b = card()
    c.rest(300)
    x, y = (b["l"] + b["r"]) / 2, (b["t"] + b["b"]) / 2
    pg.mouse.move(x, y, steps=4)
    c.rest(500)
    ok("滑鼠在卡片裡，不關", js("card()") != "")
    pg.mouse.move(b["r"] + 6, y)
    c.rest(60)
    pg.mouse.move(x, y)
    c.rest(500)
    ok("手滑出去馬上回來，不關", js("card()") != "")
    pg.mouse.move(b["r"] + 60, y, steps=4)
    ok("滑鼠離開卡片就關", c.until("card() === ''", 2), js("card()"))
    c.rest(400)
    pg.mouse.dblclick(*spot("child"))
    c.until("part('zh')", 4)
    c.rest(300)
    pg.locator(".read-card").get_by_role("button", name="回報").click()
    pg.mouse.move(5, 795, steps=4)
    c.rest(500)
    ok("正在寫回報，離開也不關", js("card()") != "" and js("!!document.querySelector('.read-card input')"))
    c.shot("6_close")
    pg.keyboard.press("Escape")
    c.rest(400)

    # ---- 滑鼠移到的句子 ----
    over = "lit('gr-over')"
    pg.mouse.move(*spot("river"), steps=3)
    ok("移到句子：整句標起來", c.until(f"{over}.startsWith('Then he looked at the river')", 2), js(over))
    c.shot("7_over")
    ok("不是真的選取，點字照樣查", js("T.doc().getSelection().isCollapsed"))
    was = js(over)
    pg.mouse.move(*spot("walk"), steps=3)
    ok("移到別句：換一句", c.until(f"{over} && {over} !== {json.dumps(was)}", 2), js(over))
    pg.mouse.move(400, 3)
    ok("離開書頁：取消", c.until(f"{over} === ''", 2), js(over))
    js("F.tune({ hover_sentence: false })")
    pg.mouse.move(*spot("river"), steps=3)
    c.rest(200)
    ok("關掉設定就不標", js(over) == "", js(over))
    js("F.tune({ hover_sentence: true })")
    js("""([x, y]) => { const d = T.doc(), f = d.defaultView.frameElement.getBoundingClientRect(), at = { bubbles: true, clientX: x - f.left, clientY: y - f.top, pointerType: 'touch' }; d.elementFromPoint(at.clientX, at.clientY).dispatchEvent(new d.defaultView.PointerEvent('pointermove', at)); }""", spot("river"))
    c.rest(200)
    ok("手指不標", js(over) == "", js(over))

    # ---- 對照：左右同一句一起標 ----
    c.app.settings.update({"compare_left": "original", "compare_right": "simple"})
    js("() => { F.settings.compare_left = 'original'; F.settings.compare_right = 'simple'; F.setMode('compare'); }")
    c.until("F.state().green", 20)
    js("F.swap()")
    c.rest(600)
    at = js("""() => { const s = [...F.cmp.doc.querySelectorAll('gr-cell[data-side=original] gr-s')].find((e) => e.getClientRects().length && e.textContent.length > 20), r = s.getClientRects()[0], f = F.cmp.doc.defaultView.frameElement.getBoundingClientRect(); window.S = s; return [r.left + f.left + Math.min(40, r.width / 2), r.top + f.top + r.height / 2]; }""")
    pg.mouse.move(*at, steps=3)
    sides = "[...F.cmp.doc.querySelectorAll('.gr-over')].map((e) => e.closest('gr-cell').dataset.side).sort().join()"
    ok("對照：左右同一句一起標", c.until(f"{sides} === 'original,simple'", 2) and js("S.classList.contains('gr-over')"), js(sides))
    c.shot("8_over_compare")
    pg.mouse.move(400, 3)
    ok("對照：離開就取消", c.until(f"{sides} === ''", 2), js(sides))
    c.app.settings.update({"auto_add": True})


# 卡片有沒有蓋到標起來的那個字所在的句子（每一行都看）
CLEAR = """() => { const b = cardBox(), f = T.doc().defaultView.frameElement.getBoundingClientRect(), h = F.sentenceOf(...(() => { const r = [...T.doc().defaultView.CSS.highlights.get('gr-word')][0]; return [r.startContainer, r.startOffset] })());
      const [a, z] = F.ch.paras[h.i].sentences[h.n], p = F.ch.els[h.i], s = T.P.pointAt(p, a), e = T.P.pointAt(p, z, true), r = T.doc().createRange(); r.setStart(s.node, s.offset); r.setEnd(e.node, e.offset);
      return ![...r.getClientRects()].some((x) => x.width > 1 && x.right + f.left > b.l && x.left + f.left < b.r && x.bottom + f.top > b.t && x.top + f.top < b.b) }"""
# 找一個句子跨了好幾行、下一行就在卡片正下方的字：只避開那個字所在的一行，會蓋到同一句的下一行
WRAPPED = """(wide) => { const doc = T.doc(), f = doc.defaultView.frameElement.getBoundingClientRect(), box = (r) => ({ l: r.left + f.left, r: r.right + f.left, t: r.top + f.top, b: r.bottom + f.top });
  for (const [k, para] of F.ch.paras.entries()) for (const [a, z] of para.sentences ?? []) {
    const el = F.ch.els[k], text = T.P.paraText(el).slice(a, z);
    for (const m of text.matchAll(/[A-Za-z]{4,}/g)) {
      const s = T.P.pointAt(el, a + m.index), e = T.P.pointAt(el, a + m.index + m[0].length, true), r = doc.createRange(); r.setStart(s.node, s.offset); r.setEnd(e.node, e.offset);
      const w = box(r.getBoundingClientRect()), x = (w.l + w.r) / 2;
      if (w.l < 60 || w.r > innerWidth - 60 || w.t < 60 || w.b > innerHeight / 2 || r.getClientRects().length !== 1) continue;
      const from = T.P.pointAt(el, a), to = T.P.pointAt(el, z, true), all = doc.createRange(); all.setStart(from.node, from.offset); all.setEnd(to.node, to.offset);
      if ([...all.getClientRects()].map(box).some((q) => q.r - q.l > 20 && q.t >= w.b - 4 && q.t < w.b + 30 && q.r > x - wide / 2 + 10 && q.l < x + wide / 2 - 10)) return { x, y: (w.t + w.b) / 2, word: m[0] };
    }
  }
  return null; }"""


def asks(c, what):
    p = pathlib.Path(str(c.tmp / "ctl.json") + ".log")
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    return [r["user"] for r in rows if r.get("user") and what in r["user"]]


def cards(c):
    js, ok, pg = c.js, c.ok, c.pg
    book = c.book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True))
    c.app.settings.update({"mode": "original"})
    c.open(book)
    js(TOOLS)
    c.rest(500)

    def click(word, skip=0, times=1, delay=0):
        x, y = js("([w, s]) => at(w, s)", [word, skip])[:2]
        pg.mouse.move(x, y)
        for k in range(times):
            pg.mouse.down(click_count=k + 1)
            pg.mouse.up(click_count=k + 1)
            if k < times - 1 and delay:
                pg.wait_for_timeout(delay)

    def words():
        return {w["word"]: w for w in c.app.words.all()}

    # ---- 模型還沒開 ----
    before = js("T.page()")
    click("walk")
    c.until("part('dict')", 3)
    ok("點一下：馬上有單字、音標、詞典", "walk" in js("card()") and "wɔːk" in js("card()").replace("ɔ:", "ɔː") and "行走" in js("part('dict')") + "走", js("card()"))
    ok("詞典最多先給 3 行", js("part('dict')").count("\n") <= 3, js("part('dict')"))
    ok("書裡那個字標出來", js("lit('gr-word')") == "walk", js("lit('gr-word')"))
    ok("模型沒好：寫出來，詞典照用", c.until("part('sense') === '模型還沒好'", 3), js("part('sense')"))
    ok("自動加入單詞本", c.until("/已加入單詞本/.test(card())", 3) and list(words()) == ["walk"], (js("card()"), words()))
    ok("卡片不蓋住那一句", js(CLEAR), js("cardBox()"))
    c.shot("1_word_no_model")
    c.app.engine.start()
    ok("模型好了，開著的卡片自己補上", c.until("part('sense') === '這個的意思walk'", 15), js("part('sense')"))
    ok("書的內容與位置都沒變", js("T.page()") == before and js("T.doc().querySelectorAll('gr-p').length") == 0)
    c.shot("2_word")

    # ---- 喇叭、更多、移除 ----
    pg.locator(".read-card").get_by_role("button", name="唸出來").click()
    ok("喇叭用美式英文唸", js("spoken") == [["walk", "en-US"]], js("spoken"))
    more = pg.locator(".read-card").get_by_role("button", name="更多")
    n = js("part('dict').split('\\n').length")
    if more.count():
        more.click()
        ok("更多：展開其他解釋", js("part('dict').split('\\n').length") > n - 1 and more.count() == 0, js("part('dict')"))
    ok("卡片的音標：16 級、內文的顏色", js(tf.IPA, ".read-card") == ["16px,true"], js(tf.IPA, ".read-card"))
    pg.locator(".read-card").get_by_role("button", name="移除").click()
    ok("移除", c.until("/已移除/.test(card())", 3) and not words(), words())
    pg.locator(".read-card").get_by_role("button", name="加回來").click()
    ok("加回來，次數不變", c.until("/已加入/.test(card())", 3) and words()["walk"]["clicks"] == 1, words())

    # ---- 關卡片 ----
    click("old")
    ok("卡片開著時點別的字，先只關卡片", js("card()") == "" and js("lit('gr-word')") == "")
    c.rest(450)
    ok("那一下沒有加入單詞本", list(words()) == ["walk"], words())
    click("old")
    c.until("card()", 2)
    pg.keyboard.press("Escape")
    ok("Esc 關卡片", js("card()") == "")
    c.rest(450)
    ok("0.3 秒內就關掉的不加入", list(words()) == ["walk"], words())
    # 點空白與標點
    x = js("at('Chapter', 1)")
    pg.mouse.click(x[2] - 15, x[1])
    c.rest(100)
    ok("點縮排的空白不查", js("card()") == "", js("card()"))
    c.rest(350)
    click("Chapter")
    ok("標題也能查", c.until("/^Chapter/.test(card())", 2), js("card()"))
    pg.keyboard.press("Escape")
    c.rest(350)

    # ---- 點兩下 ----
    had = len(asks(c, "Word: "))
    click("child", times=2, delay=60)
    ok("點兩下：整句中文，簡體字換成繁體", c.until("/^這句的中文Then he looked at/.test(part('zh'))", 5), js("card()"))
    ok("整句標出來", js("lit('gr-sentence')").startswith("Then he looked at the river, slowly,") and js("lit('gr-word')") == "", js("lit('gr-sentence')"))
    ok("瀏覽器自己的選取清掉", js("T.doc().getSelection().isCollapsed"))
    c.rest(450)
    ok("點兩下不加入單詞本、也不問單字", list(words()) == ["walk"] and len(asks(c, "Word: ")) == had, words())
    ok("翻譯附上前文", "He stopped twice" in asks(c, "Sentence: Then he looked")[0].split("Sentence: ")[0], asks(c, "Sentence: Then he looked"))
    c.shot("3_sentence")
    pg.locator(".read-card").get_by_role("button", name="回報").click()
    pg.keyboard.type("Bad ] one")
    pg.keyboard.press("Enter")
    ok("回報：記下句子、中文、寫的話", c.until("/已經記下來/.test(card())", 3) and (lambda f: f and f["note"] == "Bad ] one" and f["text"].startswith("Then he looked") and f["zh"].startswith("這句的中文") and f["key"] == "")(
        c.app.db.one("SELECT * FROM feedback WHERE kind='report'")), c.app.db.all("SELECT * FROM feedback"))
    ok("在回報裡打字不會觸發快速鍵", js("F.level") == "B1")
    pg.keyboard.press("Escape")
    n = len(asks(c, "Sentence: Then he looked"))
    c.rest(350)
    click("child", times=2, delay=60)
    ok("同一句第二次不再問模型", c.until("/^這句的中文/.test(part('zh'))", 3) and len(asks(c, "Sentence: Then he looked")) == n)
    pg.keyboard.press("Escape")
    c.rest(350)
    click("river", times=2, delay=380)
    ok("慢慢點兩下：第二下只關卡片，不留選取", js("card()") == "" and js("T.doc().getSelection().isCollapsed"), js("card()"))
    c.rest(300)

    # ---- 人名、拖曳 ----
    click("Bennet")
    c.until("part('dict') || /模型解釋/.test(card())", 3)
    c.rest(450)
    ok("人名不自動加入，但有按鈕", "加入" in js("card()") and "已加入" not in js("card()") and "Bennet" not in words(), (js("card()"), list(words())))
    pg.keyboard.press("Escape")
    c.rest(350)
    js("F.tune({ auto_add: false })")
    click("child")
    c.until("part('dict')", 3)
    c.rest(500)
    ok("關掉自動加入：點了不加，按鈕還在", "child" not in words() and "已加入" not in js("card()") and pg.locator(".read-card").get_by_role("button", name="加入").count() == 1, (js("card()"), list(words())))
    js("F.tune({ auto_add: true })")
    pg.keyboard.press("Escape")
    c.rest(350)
    a, b = js("at('old')"), js("at('man')")
    pg.mouse.move(a[2] + 1, a[1])
    pg.mouse.down()
    pg.mouse.move(b[3] - 1, b[1], steps=6)
    pg.mouse.up()
    ok("拖曳：選到的範圍", c.until("/^old man/.test(card()) && /這個的意思old man/.test(part('sense'))", 5), js("card()"))
    c.shot("4_selection")
    ok("拖曳不自動加入", "old man" not in words(), list(words()))
    pg.locator(".read-card").get_by_role("button", name="加入").click()
    ok("按了才加入", c.until("/已加入單詞本/.test(card())", 3) and "old man" in words(), list(words()))
    pg.mouse.click(*js("at('walk')")[:2])
    ok("點別處：關卡片、選取取消", js("card()") == "" and js("T.doc().getSelection().isCollapsed"))
    c.rest(350)

    # ---- 詞典沒有的字、翻頁 ----
    ok("詞典沒有的字：標明模型解釋", unknown(c))
    click("walk")
    c.until("card()", 2)
    js("T.v.next()")
    ok("翻頁時卡片跟著關", c.until("!card()", 2))
    js("T.v.prev()")
    c.rest(600)

    # ---- 改寫版 ----
    c.ctl(delay=0.005, simple="quiet")
    c.button("改寫")
    ok("改寫好了", c.until("S().green || S().kind === 'ok'", 25), js("S()"))
    if js("S().green"):
        pg.keyboard.press("Enter")
    c.until("S().kind === 'ok' && levels().split(' ').every((x) => x === 'B1')", 5)
    pg.mouse.move(300, 300)
    c.rest(400)
    w = js("async () => { const { madeText } = await import('/web/reader/marks.js'); const s = F.sentenceAtStart(); for (let i = F.pages[0].find((k) => F.wanted(k)); ; i++) { const n = T.Q.spansOf(F.ch.els[i])?.findIndex((x) => madeText(x).split(' ').length > 3); if (n >= 0) return { i, n, shown: madeText(T.Q.spansOf(F.ch.els[i])[n]), text: F.original({ i, n }).text } } }")
    word = next(x for x in w["shown"].split("~")[1].split() if x.isalpha() and len(x) > 2)
    c.rest(300)
    click(word)
    c.until("/已加入單詞本/.test(card())", 3)
    row = c.app.db.one("SELECT * FROM click ORDER BY id DESC")
    ok("改寫版也能查：記下兩種句子、難度、位置", row["level"] == "B1" and row["shown"] == w["shown"] and row["sentence"] == w["text"] and row["cfi"].startswith("epubcfi("), (row, w))
    # 加入單詞本跟問模型是同時送的，加入會先回來
    end = time.time() + 5
    while time.time() < end and w["shown"] not in asks(c, "Word: ")[-1]:
        c.rest(50)
    ok("問的是眼前那一句", w["shown"] in asks(c, "Word: ")[-1], asks(c, "Word: ")[-1])
    c.shot("5_rewritten")
    pg.keyboard.press("Escape")
    c.rest(350)
    click(word, times=2, delay=60)
    ok("改寫版的整句：從原文翻", c.until("/^這句的中文/.test(part('zh'))", 5) and js("part('zh')").startswith("這句的中文" + w["text"][:25]), (js("part('zh')"), w))
    pg.keyboard.press("Escape")
    # 看原文時，改寫換成了哪個字
    c.button("原文")
    pg.mouse.move(300, 300)
    c.rest(400)
    said = next(x for x in w["shown"].split() if x.isalpha() and len(x) > 2)
    c.ctl(delay=0.005, simple=said)
    other = next(x for x in w["text"].split() if x.isalpha() and len(x) > 2 and x.lower() != said.lower())
    click(other)
    ok("看原文：告訴改寫版換成哪個字", c.until("part('simple')", 5) and js("part('simple')") == f"簡單說法：{said}", (js("card()"), said, other))
    c.shot("6_simple")
    pg.keyboard.press("Escape")
    c.rest(350)
    c.ctl(delay=0.005, simple="notthere")
    other2 = next(x for x in w["text"].split() if x.isalpha() and len(x) > 2 and x not in (said, other))
    click(other2)
    c.until("/^這個/.test(part('sense'))", 5)
    c.rest(100)
    ok("改寫裡沒有的不寫", js("part('simple')") == "", js("part('simple')"))
    pg.keyboard.press("Escape")

    # ---- 靠邊、深色 ----
    js("() => { __cwfm.settings.bgColor = '#1a1a1a' }")
    pg.set_viewport_size({"width": 700, "height": 420})
    c.rest(700)
    spots = js("""() => { const b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect(), out = []; const w = T.doc().createTreeWalker(T.doc().body, 4);
      for (let n = w.nextNode(); n; n = w.nextNode()) { if (n.parentElement.closest('a,gr-o')) continue; for (const m of n.data.matchAll(/[a-z]{4,}/gi)) { const r = T.doc().createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length); const c = r.getClientRects()[0];
        if (c?.width && c.left + f.left > b.left && c.right + f.left < b.right && c.top + f.top > 60 && c.bottom + f.top < 330) out.push([(c.left + c.right) / 2 + f.left, (c.top + c.bottom) / 2 + f.top]) } }
      return [out[0], out[out.length >> 1], out.at(-1)] }""")
    for k, (x, y) in enumerate(spots):
        pg.mouse.move(x + 3, y)
        pg.mouse.click(x, y)
        c.until("part('dict') && part('sense')", 3)
        c.rest(500)
        b = js("cardBox()")
        ok(f"小視窗第 {k + 1} 個位置：卡片在畫面裡、不蓋住字", b["b"] > b["t"] and b["l"] >= 0 and b["r"] <= 700 and b["t"] >= 0 and b["b"] <= 420 and not (b["l"] < x < b["r"] and b["t"] < y < b["b"]), (b, x, y))
        c.shot(f"7_small{k}")
        pg.keyboard.press("Escape")
        c.rest(350)
    start = js("T.r.start")
    pg.mouse.move(500, 200)
    pg.mouse.move(696, 200)
    pg.mouse.click(696, 200)
    c.rest(600)
    ok("點旁邊的空白照樣翻頁", js("T.r.start") > start and not js("card()"), (start, js("T.r.start"), js("card()")))
    js("T.v.prev()")
    pg.set_viewport_size({"width": 1100, "height": 800})
    c.rest(600)


def unknown(c):
    """把一個字從畫面上的文字換成詞典沒有的。"""
    c.js("() => { const w = T.doc().createTreeWalker(T.doc().body, 4); for (let n = w.nextNode(); n; n = w.nextNode()) if (/smiled/.test(n.data)) { n.data = n.data.replace('smiled', 'zorbla'); return } }")
    c.pg.mouse.click(*c.js("at('zorbla')")[:2])
    good = c.until("/模型解釋/.test(card()) && part('sense') === '這個的意思zorbla'", 5)
    c.until("/已加入單詞本/.test(card())", 3)
    c.pg.keyboard.press("Escape")
    c.rest(350)
    return good


def book_page(c):
    js, ok, pg = c.js, c.ok, c.pg
    pg.mouse.move(300, 300)
    pg.mouse.move(400, 3)
    c.rest(350)
    order = js("[...document.querySelectorAll('.cwfm-toolbar-top button')].map((b) => b.getAttribute('aria-label')).filter(Boolean)")
    ok("單詞本鈕在書籤與設定中間", order[-3] == "單詞本" and len(order) > 5, order)
    pg.get_by_role("button", name="單詞本").click()
    pg.wait_for_selector(".w-row")
    names = "[...document.querySelectorAll('.w-word')].map((e) => e.textContent)"
    all_ = js(names)
    ok("清單：最近加入在前", all_[-1] == "walk" and "old man" in all_ and "zorbla" in all_, all_)
    ok("詞典沒有的字寫模型的解釋", "這個的意思zorbla" in pg.locator(".w-row", has_text="zorbla").inner_text())
    c.rest(200)
    c.shot("8_list")
    pg.locator(".w-order").select_option("letter")
    ok("照字母排", js(names) == sorted(all_, key=str.lower), js(names))
    c.app.words.add({"word": "walked", "book_id": None, "title": "Other", "sentence": "He walked home. Then he slept.", "cfi": ""})
    pg.reload()
    pg.wait_for_selector(".w-row")
    pg.locator(".w-order").select_option("most")
    ok("點最多次在前，變化形算同一個字", js(names)[0] == "walk" and "2 次" in pg.locator(".w-row").first.inner_text(), pg.locator(".w-row").first.inner_text())
    find = pg.get_by_role("searchbox")
    find.fill("行走")
    c.rest(100)
    by_zh = js(names)
    find.fill("WAL")
    c.rest(100)
    ok("搜尋單字、不分大小寫", js(names) == ["walk"], js(names))
    ok("搜尋中文", all(any(w["word"] == x and "行走" in w["zh"] for w in c.app.words.all()) for x in by_zh), by_zh)
    find.fill("qqq")
    c.rest(100)
    ok("沒有符合的", "沒有符合" in pg.locator(".w-empty").inner_text())
    find.fill("")
    pg.get_by_label("依書篩選").select_option(label="Other")
    ok("依書篩選", js(names) == ["walk"], js(names))
    pg.get_by_label("依書篩選").select_option("")
    pg.locator(".w-row", has_text="walk").first.click()
    pg.wait_for_selector(".w-seen")
    seen = pg.locator(".w-more").inner_text()
    ok("單詞本的音標：16 級、內文的顏色", js(tf.IPA, ".w-more") == ["16px,true"], js(tf.IPA, ".w-more"))
    ok("點開：每次的句子、出處、時間", "He walked home." in seen and "very long walk" in seen and "Rich" in seen and "原文" in seen, seen)
    ok("那個字有標出來", js("[...document.querySelectorAll('.w-seen mark')].map((e) => e.textContent)") == ["walked", "walk"], js("[...document.querySelectorAll('.w-seen mark')].map((e) => e.textContent)"))
    ok("閒著時補上句子的中文", c.until("[...document.querySelectorAll('.w-zh')].every((e) => /^這句的中文/.test(e.textContent))", 10), js("[...document.querySelectorAll('.w-zh')].map((e) => e.textContent)"))
    c.shot("9_open")
    go = pg.get_by_role("button", name="到書裡看")
    ok("不在書架上的書不能去、寫原因", js("[...document.querySelectorAll('.w-seen .gr-btn')][0].getAttribute('aria-disabled')") == "true" and bool(js("[...document.querySelectorAll('.w-seen .gr-btn')][0].title")))
    pg.locator(".w-more").get_by_role("button", name="移除").click()
    ok("移除：不問，可以復原", c.until("/已移除 walk/.test(document.querySelector('.gr-toast').textContent)", 3) and "walk" not in js(names))
    pg.locator(".gr-toast").get_by_role("button", name="復原").click()
    ok("復原", c.until("[...document.querySelectorAll('.w-word')].some((e) => e.textContent === 'walk')", 3) and js("/已復原：已移除 walk/.test(document.querySelector('.gr-toast').innerText)"))
    pg.set_viewport_size({"width": 480, "height": 700})
    c.rest(200)
    ok("窄視窗不會左右捲", js("document.documentElement.scrollWidth <= innerWidth"), js("document.documentElement.scrollWidth"))
    c.shot("10_narrow")
    pg.set_viewport_size({"width": 1100, "height": 800})
    js("localStorage.setItem('gr-scheme', 'dark')")
    pg.reload()
    pg.wait_for_selector(".w-row")
    pg.locator(".w-row", has_text="old man").first.click()
    pg.wait_for_selector(".w-seen")
    c.rest(200)
    ok("深色跟著閱讀頁", js("document.body.classList.contains('gr-dark')"))
    c.shot("11_dark")
    here = c.app.books.state(c.book)["position"]["cfi"]
    pg.locator(".w-seen").get_by_role("button", name="到書裡看").first.click()
    pg.wait_for_function("window.__gr?.flow?.ch?.paras", timeout=20000)
    js(tf.HELP)
    js(tf.MORE)
    c.rest(500)
    ok("到書裡看：開在那一句", js("T.page()").startswith("It was a very"), js("T.page()")[:120])
    ok("預覽的提示不蓋住工具列與第一行", js("(() => { const r = document.querySelector('.cwfm-preview-bar').getBoundingClientRect(); return r.top >= 600 && r.bottom <= document.querySelector('.gr-ruler').getBoundingClientRect().top; })()"))
    ok("不動原本的閱讀進度", c.app.books.state(c.book)["position"]["cfi"] == here, (c.app.books.state(c.book)["position"]["cfi"], here))
    c.shot("12_back")


def idle(c):
    """閒著時補翻譯要讓路。"""
    c.ctl(delay=0.005, ask_s=3)
    c.app.db.run("DELETE FROM answer")
    c.app.rewriter.wake()
    c.until("false", 0.8)
    c.ctl(delay=0.005, ask_s=0.05)
    t = time.time()
    c.app.words.sense("fresh", "A fresh start.", "", c.app.rewriter, PAIR)
    c.ok("查字不用等閒著時的翻譯", time.time() - t < 1.5, time.time() - t)
    # 移除的過一陣子才真的刪掉
    w = next(x for x in c.app.words.all() if x["word"] == "walk")
    c.app.words.remove(w["id"])
    c.app.db.run("UPDATE word SET removed_at=removed_at-31*86400 WHERE id=?", (w["id"],))
    c.app.words.all()
    c.ok("移除的最後真的刪掉，連句子一起", not c.app.db.one("SELECT 1 FROM click WHERE word_id=?", (w["id"],)) and not c.app.words.restore(w["id"]))


MUTANTS = [
    ("input.js", "last = null; // 上一下", "last = null; // 沒有改壞；上一下", None),
    ("card.js", "this.away = setTimeout(() => this.close(), AWAY_MS);", "", "滑鼠離開卡片就關"),
    ("card.js", "n.addEventListener('pointerenter', () => clearTimeout(this.away));", "", "手滑出去馬上回來"),
    ("card.js", " || this.node.querySelector('input')) return;", ") return;", "正在寫回報"),
    ("card.js", "tone = ipa('')", "tone = el('span', 'gr-sm')", "卡片的音標"),
    ("hover.js", "for (const s of els) s.classList.add('gr-over');", "one.el.classList.add('gr-over');", "左右同一句一起標"),
    ("hover.js", "!flow.settings.hover_sentence || ", "", "關掉設定就不標"),
    ("input.js", "if (e.pointerType !== 'mouse' || by !== 'mouse' || e.buttons || bar.open ||", "if (e.buttons || bar.open ||", "手指不標"),
    ("input.js", "first.t - before.t < DOUBLE_MS", "false", "點兩下：整句中文"),
    ("input.js", "if (e.detail > 1) sel?.removeAllRanges();", "", "慢慢點兩下"),
    ("card.js", "auto && flow.settings.auto_add", "auto", "關掉自動加入"),
    ("card.js", "auto && flow.settings.auto_add && !named && !found?.proper", "auto", "人名不自動加入"),
    ("card.js", "Math.max(0, auto ? DOUBLE_MS - (performance.now() - begin) : 0)", "0", "點兩下不加入單詞本"),
    ("input.js", "z === over && word ? 'none' : ''", "''", "小視窗第"),
    ("card.js", "this.unready && engine.state === 'ready'", "false", "模型好了"),
    ("card.js", "const near = this.rects(spot.keep)", "const near = [on]", "跨行的句子：卡片蓋不到下一行"),
    ("card.js", "n.addEventListener('wheel', (e) => e.stopPropagation(), { passive: true });", "", "在卡片上轉滾輪"),
    ("words.js", "if ([...range.getClientRects()].some(", "if (true || [...range.getClientRects()].some(", "點縮排的空白不查"),
    ("card.js", "sentence: where.shown, simpler", "sentence: where.text, simpler", "問的是眼前那一句"),
    ("card.js", "{ text: where.text, before: where.before });\n    this.askZh();", "{ text: where.shown, before: where.before });\n    this.askZh();", "從原文翻"),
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
