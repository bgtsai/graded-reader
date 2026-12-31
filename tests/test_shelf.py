"""選書頁、程式設定、閱讀頁設定裡的「改寫」分組。
python3 tests/test_shelf.py [引擎…] [--shots 資料夾] [--mutants]。ONLY="程式片段|程式片段" 只跑幾條。"""
import contextlib
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import threading
import time

import caught
import test_flow as tf
from test_flow import ENGINES, Case, sync_playwright
from test_position import BAD, check

import fixtures as fx
from graded_reader import place  # noqa: E402 — 路徑在 test_position 裡設好了

MANY = 200


def big_library(folder):
    """fx.library 再加：一本法文書、一本 DRM 書、一本 Brontë，和很多本湊數的。"""
    fx.library(folder)
    con = sqlite3.connect(folder / "metadata.db")
    ex = con.execute
    ex("INSERT INTO languages(id,lang_code) VALUES(2,'fra')")
    books = [("Zazie", "Raymond Queneau", "fra", {"lang": "fr"}), ("Locked", "Some One", "eng", {"drm": "http://x/drm"}), ("Jane Eyre", "Charlotte Brontë", "eng", {})]
    books += [(f"Filler {i:03}", f"Writer {i:03}", "eng", None) for i in range(MANY)]
    for i, (title, author, lang, make) in enumerate(books, 10):
        path = f"{author}/{title} ({i})"
        ex("INSERT INTO books(id,title,sort,author_sort,path,uuid,timestamp) VALUES(?,?,?,?,?,?,?)", (i, title, title, author, path, f"u-{i}", f"2020-01-01 00:{i // 60:02}:{i % 60:02}+00:00"))
        ex("INSERT INTO authors(id,name,sort) VALUES(?,?,?)", (i, author, author))
        ex("INSERT INTO books_authors_link(book,author) VALUES(?,?)", (i, i))
        ex("INSERT INTO books_languages_link(book,lang_code) VALUES(?,?)", (i, 2 if lang == "fra" else 1))
        ex("INSERT INTO data(book,format,uncompressed_size,name) VALUES(?,'EPUB',1,'b')", (i,))
        if make is not None:
            (folder / path).mkdir(parents=True)
            fx.epub(folder / path / "b.epub", title=title, author=author, **make)
    con.commit()
    con.close()


TITLES = "(n) => [...document.querySelectorAll('.s-part')[n].querySelectorAll('.gr-name')].map((e) => e.textContent)"


def turning(c, rest):
    """全部書籍有好幾頁：一頁幾列、翻頁、跳頁、折疊、換寬度、換排序。"""
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    sec = pg.locator(".s-part").nth(1)
    cols = lambda: js("getComputedStyle(document.querySelectorAll('.gr-books')[1]).gridTemplateColumns.split(' ').length")
    at = lambda: [int(sec.locator(".s-at").first.input_value()), int("".join(x for x in sec.locator(".s-c2>span").first.inner_text() if x.isdigit()))]
    press = lambda name, k=0: sec.get_by_role("button", name=name, exact=True).nth(k).click()
    kept = lambda k: c.app.settings.get(k)
    n, per = MANY + 5, cols() * 3
    first = rest()
    ok("一頁剛好三列，每列都滿", len(first) == per and at() == [1, -(-n // per)], (len(first), per, at()))
    ok("第一頁：〔上一頁〕停用", js("[...document.querySelectorAll('.s-part')[1].querySelectorAll('.s-c1>.gr-btn')].map((b) => b.getAttribute('aria-disabled')).join()") in ("true,false,true,false", "true,null,true,null"))
    seen = list(first)
    for _ in range(at()[1] - 1):
        press("下一頁")
        seen += rest()
    ok("翻到最後：每本出現一次、不漏", len(seen) == n and at()[0] == at()[1], (len(seen), n, at()))
    ok("最後一頁：〔下一頁〕停用", sec.get_by_role("button", name="下一頁", exact=True).first.get_attribute("aria-disabled") == "true")
    # 總頁數放不下會截斷：滑鼠移上去、手指點一下、鍵盤移到都寫得出完整的
    total, says = sec.locator(".s-c2>span").first, f"共 {at()[1]:,} 頁"
    bubble = lambda: js("document.querySelector('.gr-hint')?.textContent ?? null")
    total.scroll_into_view_if_needed()
    total.hover()
    ok("總頁數：滑鼠移上去有提示，只寫頁數", bubble() == says, (bubble(), says))
    spot = js("(() => { const r = document.querySelector('.gr-hint').getBoundingClientRect(); return [r.left >= 0, r.right <= innerWidth, r.top >= 0]; })()")
    ok("提示不超出畫面", all(spot), spot)
    c.shot("hint") if hasattr(c, "shot") else None
    pg.mouse.move(3, 3)
    ok("滑鼠移開就收起來", bubble() is None, bubble())
    touch = lambda e: e.evaluate("(e) => { for (const k of ['pointerenter', 'pointerdown', 'pointerup', 'pointerleave']) e.dispatchEvent(new PointerEvent(k, { bubbles: true, pointerType: 'touch' })); }")
    touch(total)
    ok("手指點一下跳出來，手指離開還在", bubble() == says, bubble())
    touch(pg.locator("body"))
    ok("點別的地方就收起來", bubble() is None, bubble())
    c.rest(800)
    total.focus()
    ok("鍵盤移到也有", bubble() == says, bubble())
    pg.keyboard.press("Escape")
    ok("Esc 收起來", bubble() is None, bubble())
    box = sec.locator(".s-at").first
    box.fill("2")
    box.press("Enter")
    ok("打頁數直接跳", at()[0] == 2 and rest() == seen[per:per * 2], at())
    box.fill("999")
    box.press("Enter")
    ok("打太大就到最後一頁", at()[0] == at()[1], at())
    press("上一頁", 1)
    c.rest(200)
    top = js("document.querySelectorAll('.s-part')[1].querySelector('.gr-fold').getBoundingClientRect().top - document.querySelector('.s-head').getBoundingClientRect().bottom")
    ok("用下面那一組翻：回到這一區的開頭，標題沒被蓋住", 0 <= top < 60, top)
    box.fill("2")
    box.press("Enter")
    mark = rest()[0]
    pg.set_viewport_size({"width": 700, "height": 800})
    ok("視窗變窄：重新排滿，原本那一頁的第一本還看得到", until(f"getComputedStyle(document.querySelectorAll('.gr-books')[1]).gridTemplateColumns.split(' ').length < {per // 3}") and until(f"document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length === {cols() * 3}") and mark in rest(), (mark, rest()[:3]))
    pg.set_viewport_size({"width": 1100, "height": 800})
    ok("變回來也一樣", until(f"document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length === {per}") and mark in rest(), rest()[:3])
    pg.get_by_label("全部書籍：每頁幾列", exact=True).select_option("1")
    ok("改成一列：還在同一本附近，記住了", len(rest()) == per // 3 and mark in rest() and until("true") and (c.rest(200) or kept("library_rows") == 1), (rest(), kept("library_rows")))
    pg.locator(".s-order").select_option("title")
    ok("換排序：回第一頁", at()[0] == 1)
    press("下一頁")
    pg.get_by_label("搜尋書名、作者、系列").fill("filler")
    ok("搜尋：回第一頁", at()[0] == 1 and len(rest()) == per // 3, at())
    pg.get_by_label("搜尋書名、作者、系列").fill("")
    # 折疊
    pg.get_by_role("button", name="全部書籍", exact=True).click()
    c.rest(200)
    ok("折起來：只剩標題與幾本，記住了", rest() == [] and not sec.locator(".s-at").first.is_visible() and str(n) in sec.inner_text() and kept("library_fold") is True and kept("shelf_fold") is False, sec.inner_text())
    pg.reload()
    ok("重新整理還是折著", until(f"/{n}/.test(document.querySelectorAll('.s-part')[1].innerText)") and rest() == [])
    pg.get_by_label("搜尋書名、作者、系列").fill("jane eyre")
    ok("折著也搜尋得到：先打開給你看", rest() == ["Jane Eyre"], rest())
    ok("只有一列就不顯示翻頁", not sec.locator(".s-at").first.is_visible())
    pg.get_by_label("搜尋書名、作者、系列").fill("")
    ok("清掉搜尋又折回去", rest() == [])
    pg.get_by_role("button", name="全部書籍", exact=True).click()
    pg.get_by_label("全部書籍：每頁幾列", exact=True).select_option("3")
    pg.locator(".s-order").select_option("added")
    ok("打開就回來", len(rest()) == per and kept("library_fold") is False or c.rest(200) or kept("library_fold") is False, len(rest()))


def shelf(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    lib, name = c.tmp / "my lib", lambda t: pg.get_by_role("button", name=t, exact=True)
    mine, rest = lambda: js(TITLES, 0), lambda: js(TITLES, 1)
    saved = lambda k: c.app.settings.get(k)
    toast = "(document.querySelector('.gr-toast')?.textContent ?? '')"
    pg.goto(c.base + "/")
    ok("還沒選書庫：說明與按鈕", until("/選好 Calibre 書庫/.test(document.body.innerText)") and name("設定書庫").is_visible())
    ok("書架是空的有說明", "還沒有書" in js("document.body.innerText"))

    # ---- 程式設定 ----
    name("設定").click()
    pg.wait_for_selector("dialog[open]")
    c.tab("library")
    ok("自動找到書庫", until(f"document.querySelector('dialog').innerText.includes({json.dumps(str(lib))})"))
    ok("打開時不捲動後面", js("getComputedStyle(document.documentElement).overflowY") == "hidden")
    js("document.body.classList.add('gr-dark')")
    ok("深色時對話框的字也是淺的", js("getComputedStyle(document.querySelector('dialog h2')).color === getComputedStyle(document.body).color"))
    c.shot("0_dark")
    js("document.body.classList.remove('gr-dark')")
    box = pg.get_by_label("Calibre 的書庫資料夾", exact=True)
    box.fill(str(c.tmp / "nowhere"))
    name("儲存").first.click()
    ok("書庫不對：當場講原因", until("/找不到書庫/.test(document.querySelector('dialog').innerText)"))
    box.fill(f'  "{lib}" ')
    box.press("Enter")
    ok("書庫：Enter 就存，去掉前後引號", until("/讀到 \\d+ 本有 EPUB/.test(document.querySelector('dialog').innerText)") and saved("library_path") == str(lib) and box.input_value() == str(lib), saved("library_path"))
    box.fill("改到一半")
    pg.keyboard.press("Escape")
    c.rest(150)
    ok("Esc 關掉、沒按儲存就不存", until("!document.querySelector('dialog')") and saved("library_path") == str(lib))
    ok("關掉後可以捲動", js("getComputedStyle(document.documentElement).overflowY") != "hidden")

    # ---- 全部書籍 ----
    ok("換書庫馬上列出來", until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0"))
    turning(c, rest)
    ok("後畫的封面還沒載入", js("[...document.querySelectorAll('.gr-cover img')].every((i) => i.loading === 'lazy')"))
    js("scrollTo(0, 0)")
    ok("先列全部的語言", str(MANY + 5) in js("document.querySelectorAll('.s-part')[1].querySelector('.gr-cols').innerText"), js("document.querySelectorAll('.s-part')[1].querySelector('.gr-cols').innerText"))
    find = pg.get_by_label("搜尋書名、作者、系列")
    tongues = lambda: js("[...document.querySelector('.s-lang').options].map((o) => o.text).join()")
    ok("篩選只列勾選的語言，附幾本", tongues().startswith(f"全部語言,English　{MANY + 3}") and "沒標語言的　1" in tongues() and "Français" not in tongues(), tongues())
    pg.get_by_label("語言", exact=True).select_option("none")
    ok("沒標語言的自己一項", rest() == ["Alice's Adventures"], rest())
    pg.get_by_label("語言", exact=True).select_option("en")
    find.fill("zazie")
    ok("別的語言藏起來、有說明", rest() == [] and "全部語言" in js("document.querySelectorAll('.s-part')[1].innerText"))
    js("fetch('/api/settings', { method: 'PUT', body: JSON.stringify({ languages: ['en', 'fr'] }) })")
    ok("勾選一種語言：開著的書架馬上多一項", until("/Français/.test(document.querySelector('.s-lang').textContent)"), tongues())
    pg.get_by_label("語言", exact=True).select_option("fr")
    ok("選語言", until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length === 1") and rest() == ["Zazie"], rest())
    pg.get_by_label("語言", exact=True).select_option("")
    find.fill("bronte jane")
    ok("搜尋：不分重音、書名作者混著打", rest() == ["Jane Eyre"], rest())
    find.fill("")
    pg.locator(".s-order").select_option("title")
    ok("照書名排", rest()[:2] == ["Alice's Adventures", "Filler 000"], rest()[:2])
    pg.locator(".s-order").select_option("author")
    ok("照作者排", rest()[0] == "Jane Eyre", rest()[:2])
    c.rest(200)
    ok("排序與語言記住了", saved("shelf_sort") == "author" and saved("shelf_lang") == "")
    pg.reload()
    ok("重新整理後照舊", until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0") and rest()[0] == "Jane Eyre" and js("document.querySelector('.s-lang').value") == "")

    # ---- 上架、下架 ----
    class Pick:
        """封面右上角的按鈕：滑鼠移到那一格才出現。"""
        def __init__(self, label):
            self.b = pg.get_by_role("button", name=label, exact=True)
            self.count = self.b.count

        def click(self):
            pg.locator(".gr-book", has=self.b).first.hover()
            self.b.first.click()
    add, out, there = (lambda t: Pick(f"加入書架 {t}")), (lambda t: Pick(f"從書架移除 {t}")), (lambda t: Pick(f"{t} 已經在書架上"))
    seen = lambda p: p.b.first.evaluate("async (e) => { await new Promise((r) => setTimeout(r, 200)); return Number(getComputedStyle(e).opacity) }")
    find.fill("jane")
    pg.mouse.move(2, 2)
    ok("滑鼠沒移上去：看不到＋", seen(add("Jane Eyre")) == 0)
    pg.locator(".gr-book", has=add("Jane Eyre").b).hover()
    ok("移到封面：＋出現", seen(add("Jane Eyre")) == 1)
    add("Jane Eyre").b.focus()
    pg.mouse.move(2, 2)
    ok("用鍵盤移過去也出現", seen(add("Jane Eyre")) == 1)
    add("Jane Eyre").click()
    ok("＋：加入書架、不離開這一頁", until("document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-book').length === 1") and mine() == ["Jane Eyre"] and pg.url.rstrip("/") == c.base, mine())
    pg.mouse.move(2, 2)
    ok("上面是垃圾桶，下面是一直看得到、不能按的 ✓", out("Jane Eyre").count() == 1 and there("Jane Eyre").count() == 1 and seen(there("Jane Eyre")) == 1 and there("Jane Eyre").b.get_attribute("aria-disabled") == "true")
    there("Jane Eyre").b.click(force=True)
    c.rest(200)
    ok("按 ✓ 不會移除", mine() == ["Jane Eyre"])
    book = c.app.books.shelf()[0]["id"]
    c.app.books.set_state(book, {"position": {"cfi": "", "fraction": 0.42}, "level": "A2"})
    out("Jane Eyre").click()
    ok("一個動作就移到回收桶", until("/已移到回收桶/.test(" + toast + ")") and mine() == [] and not js("!!document.querySelector('dialog')"))
    ok("用滑鼠按：焦點不搬", js("document.activeElement?.textContent") != "回收桶")
    name("復原").click()
    ok("復原", until("document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-book').length === 1") and js(fx.CARD, book)["on"] == "A2" and js("document.querySelector('.gr-cover').getAttribute('aria-description')") == "讀到 42%", js("document.querySelector('.s-part').innerText"))
    ok("讀到哪裡是封面底邊的色帶，沒有圓圈", js("(() => { const e = document.querySelector('.gr-band-read'); return [e.firstChild.style.width, getComputedStyle(document.querySelector('.gr-read')).display].join(); })()") == "42%,none")
    # 對話框、選單關掉以後焦點留在這一本裡：滑鼠不在了，垃圾桶就不能還在
    pg.locator(".gr-book .gr-trio-set").first.click()
    pg.wait_for_selector("dialog[open]")
    pg.locator("dialog[open]").get_by_role("button", name="關閉").first.click()
    pg.mouse.move(3, 3)
    c.rest(300)
    ok("關掉對話框、滑鼠離開，垃圾桶就不見", js("!!document.activeElement.closest('.gr-book')") and seen(out("Jane Eyre")) == 0, [js("document.activeElement.className"), seen(out("Jane Eyre"))])
    out("Jane Eyre").b.focus()
    pg.keyboard.press("Enter")
    ok("用鍵盤按垃圾桶：焦點接到回收桶", until("document.activeElement?.textContent === '回收桶'") and mine() == [], js("document.activeElement?.outerHTML.slice(0, 80)"))
    name("復原").click()
    until("document.querySelectorAll('.s-part')[0].querySelectorAll('.gr-book').length === 1")
    find.fill("locked")
    pg.get_by_role("button", name="閱讀 Locked", exact=True).last.click()
    ok("加密的書：說打不開、不離開", until("/加密/.test(" + toast + ")") and pg.url.rstrip("/") == c.base)
    find.fill("")

    # ---- 加入書籍、拖進來 ----
    fx.epub(c.tmp / "own.epub", title="My Own File")
    fx.epub(c.tmp / "own2.epub", title="Second File")
    (c.tmp / "bad.epub").write_bytes(b"nothing")
    pg.locator("input[type=file]").set_input_files([str(c.tmp / "own2.epub"), str(c.tmp / "bad.epub")])
    ok("一次開兩個：好的加入、壞的講是哪一個", until("/已加入 1 本.*bad\\.epub/.test(" + toast + ")") and "Second File" in mine(), js(toast))
    data = list((c.tmp / "own.epub").read_bytes())
    drag = """([bytes, name]) => { const d = new DataTransfer(); d.items.add(new File([new Uint8Array(bytes)], name));
      const go = (t) => { const e = new DragEvent(t, { bubbles: true, cancelable: true, dataTransfer: d }); document.body.dispatchEvent(e); return e.defaultPrevented; };
      go('dragenter'); const shown = !document.querySelector('.s-drop').hidden; go('dragover'); return [shown, go('drop'), document.querySelector('.s-drop').hidden]; }"""
    ok("拖一個檔進來：有提示，不讓瀏覽器自己打開", js(drag, [data, "own.epub"]) == [True, True, True])
    pg.wait_for_url("**/read/*", timeout=8000)
    ok("開一個檔就直接讀", True)
    pg.wait_for_function("window.__gr?.flow?.ch?.paras", timeout=15000)
    pg.goto(c.base + "/")
    until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0")
    ok("排序也管我的書架", mine() == sorted(mine(), key=lambda t: {"Jane Eyre": "Charlotte"}.get(t, "Jane")), mine())
    pg.locator(".s-order").select_option("added")
    ok("剛讀的排最前面", mine()[0] == "My Own File", mine())
    own = next(b["id"] for b in c.app.books.shelf() if b["title"] == "My Own File")
    out("My Own File").click()
    ok("自己開的檔案也不問，書檔留著", until("!/My Own File/.test(document.querySelector('.s-part').innerText)") and not js("!!document.querySelector('dialog')") and c.app.books._file(own).exists())

    # ---- 回收桶 ----
    d = pg.locator("dialog")
    says = lambda t: until(f"document.querySelector('dialog')?.innerText.includes({json.dumps(t)})", 4)
    name("回收桶").click()
    ok("回收桶列出來，寫剩幾天", says("My Own File") and says("剩 30 天") and says("1 本，放 30 天後刪掉書檔"), js("document.querySelector('dialog')?.innerText"))
    c.rest(300)
    c.shot("1b_bin")
    d.get_by_role("button", name="復原 My Own File", exact=True).click()
    ok("還原：回到書架、桶子空了", says("回收桶是空的") and until("/My Own File/.test(document.querySelector('.s-part').innerText)"))
    pg.keyboard.press("Escape")
    out("My Own File").click()
    until("!/My Own File/.test(document.querySelector('.s-part').innerText)")
    name("回收桶").click()
    says("My Own File")
    d.get_by_role("button", name="清空", exact=True).click()
    ok("清空先問一次", says("刪掉這 1 本的書檔？") and c.app.books._file(own).exists())
    d.get_by_role("button", name="取消", exact=True).click()
    ok("取消就不刪", says("1 本，放") and len(c.app.books.removed()) == 1)
    d.get_by_role("button", name="清空", exact=True).click()
    d.get_by_role("button", name="永久刪除", exact=True).click()
    ok("清空：書檔刪掉", says("回收桶是空的") and not c.app.books._file(own).exists() and "My Own File" not in mine())
    pg.keyboard.press("Escape")

    # ---- 書庫不在 ----
    os.rename(lib, c.tmp / "gone")
    pg.reload()
    ok("書庫不在：寫原因、可以再試", until("/找不到書庫/.test(document.body.innerText)") and name("再試一次").is_visible())
    ok("書架照樣在", "Jane Eyre" in mine(), mine())
    out("Jane Eyre").click()
    until("!/Jane Eyre/.test(document.querySelector('.s-part').innerText)")
    name("復原").click()
    ok("書庫不在也能移除、復原", until("/Jane Eyre/.test(document.querySelector('.s-part').innerText)"), mine())
    os.rename(c.tmp / "gone", lib)
    name("再試一次").click()
    ok("再試就好了", until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0"))
    # 換到別的書庫：書號一樣但不是同一本
    other = c.tmp / "other"
    if not other.exists():
        fx.library(other)
        with contextlib.closing(sqlite3.connect(other / "metadata.db", isolation_level=None)) as con:
            con.execute("UPDATE books SET id=id+100, uuid=uuid||'x'")
            con.execute("UPDATE data SET book=book+100")
            con.execute("UPDATE books SET id=12 WHERE id=101")  # 跟 Jane Eyre 同號
            con.execute("UPDATE data SET book=12 WHERE book=101")
    c.app.settings.update({"library_path": str(other)})
    pg.reload()
    until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0")
    js("document.dispatchEvent(new Event('visibilitychange'))")  # 書架重讀一次也不能弄混
    c.rest(300)
    ok("別的書庫同號的書不算在書架上", add("Pride and Prejudice").count() == 1 and add("Alice's Adventures").count() == 1)
    c.app.settings.update({"library_path": str(lib)})

    # ---- 一般的資料夾 ----
    plain = c.tmp / "我的 epub"
    (plain / "Verne").mkdir(parents=True)
    fx.epub(plain / "a.epub", title="The Folder Book", author="Ann Lee")
    fx.epub(plain / "Verne/b.EPUB", title="Zeta", author="Jules Verne")
    fx.epub(plain / "Verne/c.epub", title="Livre", lang="fr")
    (plain / "壞的.epub").write_bytes(b"nothing")
    names = lambda: js("[...document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-name')].map((e) => e.textContent)")
    pg.reload()
    until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0")
    name("設定").click()
    c.tab("library")
    box = pg.get_by_label("一般放 EPUB 的資料夾（沒有 Calibre 就選這個）", exact=True)
    box.fill(str(plain))
    box.press("Enter")
    ok("資料夾：寫找到幾本、幾個壞的", until("/找到 3 本 EPUB，另外 1 個檔壞了/.test(document.querySelector('dialog').innerText)", 10), js("document.querySelector('dialog').innerText")[:400])
    c.shot("2b_folder")
    pg.keyboard.press("Escape")
    find.fill("folder book")
    ok("跟 Calibre 的書列在一起", until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length === 1") and names() == ["The Folder Book"], names())
    find.fill("verne")
    ok("子資料夾裡的也有，作者、資料夾名稱都搜尋得到", until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length === 2") and set(names()) == {"Zeta", "Livre"}, names())
    find.fill("zeta")
    add("Zeta").click()
    ok("加到書架", until("/Zeta/.test(document.querySelector('.s-part').innerText)") and there("Zeta").count() == 1, mine())
    find.fill("")
    os.rename(plain, c.tmp / "不見了")
    c.app.books.folder._done_at = 1e-9  # 不等五秒
    pg.reload()
    ok("資料夾不在：寫原因，Calibre 的書照列", until("/找不到資料夾/.test(document.querySelectorAll('.s-part')[1].innerText) && document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 3", 10), js("document.querySelectorAll('.s-part')[1].innerText")[:200])
    ok("書架上那一本照樣在", "Zeta" in mine(), mine())
    c.app.settings.update({"folder_path": ""})

    # ---- 設定裡的模型 ----
    pg.reload()
    until("document.querySelectorAll('.s-part')[1].querySelectorAll('.gr-book').length > 0")
    name("設定").click()
    c.tab("model")
    name("啟動模型").click()
    ok("啟動模型，狀態自己更新", until("/模型準備好了/.test(document.querySelector('dialog').innerText)", 10) and name("暫停模型").is_visible())
    c.shot("2_settings")
    # 偶爾（約 100 次 1 次，只在 WebKit）沒有暫停，還沒找到原因：把點擊與請求記下來
    asked = []
    pg.on("request", lambda r: asked.append(r.url.rsplit("/", 1)[1]) if "/api/engine/" in r.url else None)
    js("for (const t of ['mousedown', 'mouseup', 'click']) document.addEventListener(t, (e) => (window.clicks ??= []).push(`${t} ${e.target.textContent.slice(0, 20)}`), true)")
    name("暫停模型").click()
    ok("暫停模型", until("/模型已暫停/.test(document.querySelector('dialog').innerText)"), [c.app.engine.state, js("document.querySelector('.s-engine')?.innerText"), js("window.clicks"), asked])
    if c.name != "webkit":  # 無頭 WebKit 不觸發下載事件
        c.tab("data")
        with pg.expect_download() as d:
            pg.locator(".gr-sec", has_text="改寫紀錄").get_by_role("button", name="匯出", exact=True).click()
        ok("匯出紀錄", d.value.suggested_filename.endswith(".zip"), d.value.suggested_filename)
    picked = []
    c.app.pick, c.app.can_pick = (lambda kind, start: picked.append((kind, start)) or str(other)), True
    pg.keyboard.press("Escape")
    name("設定").click()
    c.tab("library")
    pg.get_by_role("button", name="選擇", exact=True).first.click()
    ok("〔選擇〕選好就存", until(f"document.querySelector('#s-library').value === {json.dumps(str(other))}") and saved("library_path") == str(other) and picked == [("library", str(lib))], picked)
    pg.keyboard.press("Escape")
    c.app.settings.update({"library_path": str(lib)})
    # 格線：按鈕都是 1 格（模型狀態那顆是 2 格），沒有半像素
    odd = js("[...document.querySelectorAll('.gr-btn')].filter((b) => b.offsetParent && b.getBoundingClientRect().width !== (b.closest('.gr-teller') ? 154 : 73)).map((b) => b.textContent)")
    ok("按鈕都是一格寬", odd == [], odd)
    pg.set_viewport_size({"width": 420, "height": 800})
    c.rest(150)
    ok("視窗窄也不會左右捲", js("document.documentElement.scrollWidth <= innerWidth"), js("document.documentElement.scrollWidth"))
    c.shot("3_narrow")
    pg.set_viewport_size({"width": 1100, "height": 800})
    if c.name != "firefox":  # Playwright 的 Firefox 不能當成手機
        with contextlib.closing(c.br.new_context(viewport={"width": 1080, "height": 715}, has_touch=True, is_mobile=True, locale="zh-TW")) as ctx:
            c.spoil(ctx)
            pad = ctx.new_page()
            pad.goto(c.base + "/")
            pad.wait_for_selector(".gr-pick-add")
            faint = pad.evaluate("[...document.querySelectorAll('.gr-pick')].filter((e) => getComputedStyle(e).opacity !== '1' || getComputedStyle(e).pointerEvents === 'none').length")
            ok("觸控：垃圾桶和加號一直都在", faint == 0 and pad.locator(".gr-pick-out").count() > 0, faint)
            if tf.SHOTS:
                pad.screenshot(path=str(tf.SHOTS / f"{c.name}_3b_touch.png"))


def fx_until(fn, seconds=5):
    end = time.time() + seconds
    while not fn() and time.time() < end:
        time.sleep(0.02)
    return fn()


def places(c):
    """〔設定〕的「資料放在哪裡」。"""
    pg, js, ok, until, app = c.pg, c.js, c.ok, c.until, c.app
    name = lambda t: pg.locator("dialog").get_by_role("button", name=t, exact=True)
    pg.goto(c.base + "/")
    until("document.querySelectorAll('.gr-book').length > 0")
    name_of = lambda t: pg.get_by_role("button", name=t, exact=True)
    name_of("設定").click()
    c.tab("data")
    sec = "[...document.querySelectorAll('dialog .gr-sec')].find((s) => s.querySelector('h3')?.textContent === '資料放在哪裡')"
    text = f"({sec}?.innerText ?? '')"
    ok("資料在哪裡、用了多少、剩多少", until(f"/用了 [\\d.]+ MB，磁碟剩 [\\d.]+ GB/.test({text})") and pg.locator("#s-data").input_value() == str(app.place.data), js(text))
    ok("新下載的模型、設定的位置也寫了", until(f"/那裡有 .*會問要不要把正在用的模型一起搬/.test({text}) && {text}.includes('固定跟著程式')") and pg.get_by_label("新下載的模型").is_visible(), js(text))
    ok("沒改過不能按更換", name("更換").get_attribute("aria-disabled") == "true" and not name("改回預設").is_visible())
    box = pg.locator("#s-data")
    home, to = app.place.home, c.tmp / "新的 位置"
    to.mkdir()
    (to / "別的.txt").write_text("x")
    box.fill("//nas/books")
    box.press("Enter")
    ok("網路磁碟：講原因", until(f"/NAS/.test({text})"), js(text))
    name("取消").click()
    ok("取消：回到現在的位置", box.input_value() == str(home) and not name("取消").is_visible())
    app.pick = lambda kind, start: str(to) if kind == "data" else ""
    pg.locator(".gr-field", has=pg.locator("#s-data")).get_by_role("button", name="選擇", exact=True).click()
    ok("先說會放在哪裡、要複製多少", until(f"{text}.includes({json.dumps(str(to / place.SUB))}) && /要複製 .*剩 /.test({text})"), js(text))
    js(f"{sec}.scrollIntoView()")
    c.shot("6_place_ask")
    gate, copy = threading.Event(), place.copy_file
    place.copy_file = lambda a, b: (gate.wait(8), copy(a, b))
    name("搬過去").click()
    ok("搬的時候：進度、可以停止", until(f"{sec}.querySelector('.gr-bar').offsetHeight > 0") and name("停止").is_visible(), js(text))
    c.shot("7_place_moving")
    gate.set()
    ok("搬好了：換成新的位置", until(f"/搬好了/.test({text})") and app.place.data == to / place.SUB and until(f"document.querySelector('#s-data').value === {json.dumps(str(to / place.SUB))}"), js(text))
    place.copy_file = copy
    ok("寫出之前的在哪裡", until(f"{text}.includes({json.dumps(f'之前的那一份還在 {home}')})"), js(text))
    kept = place.DB
    (home / kept).rename(home / "gone.db")
    js("dispatchEvent(new Event('focus'))")
    ok("刪掉之後回到視窗：那一句不見，不用重開〔設定〕", until(f"!{text}.includes('之前的那一份還在')") and name("知道了").is_visible(), js(text))
    (home / "gone.db").rename(home / kept)
    name("知道了").click()
    name("改回預設").click()
    ok("那裡已經有一份：說清楚兩種選擇", until(f"/已經有一份書架：\\d+ 本書/.test({text})") and name("用那一份").is_visible() and name("搬過去").is_visible(), js(text))
    js(f"{sec}.scrollIntoView()")
    c.shot("8_place_has")
    name("用那一份").click()
    ok("沒辦法自己重開時：說下次開就是", until(f"/下次開程式就是那一份/.test({text})") and place.read(home) == home, js(text))
    place.note(home, to / place.SUB, home)

    # ---- 新下載的模型換位置：正在用的要不要一起搬 ----
    from graded_reader import carry
    was, new, third = pathlib.Path(app.settings.get("model_path")), c.tmp / "D models", c.tmp / "D models 2"
    get, box = app.settings.get, pg.locator("#s-download")
    app.settings.update({"download_path": str(was.parent)})
    pg.reload()
    until("document.querySelectorAll('.gr-book').length > 0")
    name_of("設定").click()
    c.tab("data")
    until(f"/會問要不要把正在用的模型/.test({text})")
    box.fill(str(new))
    box.press("Enter")
    ok("換位置先問要不要一起搬，還沒存", until(f"/正在用的模型（.*）在 .*要一起搬到/.test({text})") and get("download_path") == str(was.parent) and all(name(x).is_visible() for x in ("一起搬", "不搬", "取消")), js(text))
    js(f"{sec}.scrollIntoView()")
    c.shot("9_carry_ask")
    name("取消").click()
    ok("取消：什麼都沒變", box.input_value() == str(was.parent) and get("download_path") == str(was.parent) and not name("一起搬").is_visible(), box.input_value())
    box.fill(str(new))
    box.press("Enter")
    name("不搬").click()
    ok("不搬：只換新下載的位置", until(f"!{text}.includes('要一起搬到')") and fx_until(lambda: get("download_path") == str(new)) and get("model_path") == str(was) and was.exists())
    c.rest(400)  # 存好的回應會把輸入框寫回去
    disk, copy, gate = carry._same_disk, carry.copy_file, threading.Event()
    carry._same_disk, carry.copy_file = (lambda a, t: False), (lambda a, b, tick=None: (gate.wait(8), copy(a, b, tick)))
    box.fill(str(third))
    box.press("Enter")
    ok("模型不在下載的資料夾裡、在別的磁碟：說清楚", until(f"/會先複製、核對過，再刪掉原本的.*別的程式也在用/.test({text})"), js(text))
    name("一起搬").click()
    ok("搬模型的時候：可以停止", until(f"[...{sec}.querySelectorAll('button')].some((b) => b.textContent === '停止' && b.offsetParent)", 5), js(text))
    c.rest(300)
    c.shot("10_carry_moving")
    gate.set()
    now = third / was.name
    ok("模型搬好了", until(f"/搬好了/.test({text})") and get("model_path") == str(now) and now.exists() and not was.exists() and get("download_path") == str(third), (js(text), get("model_path")))
    ok("上面的路徑也跟著換", until(f"document.querySelector('#s-model').value === {json.dumps(str(now))} && document.querySelector('#s-download').value === {json.dumps(str(third))}"), js("[document.querySelector('#s-model').value, document.querySelector('#s-download').value]"))
    c.shot("11_carry_done")
    name("知道了").click()
    ok("按了知道了就收起來", not name("知道了").is_visible())
    carry._same_disk, carry.copy_file = disk, copy
    box.fill(str(c.tmp / "D models 3"))
    box.press("Enter")
    name("一起搬").click()
    ok("同一個磁碟一下子就好，也看得到結果", until(f"/搬好了/.test({text})") and (c.tmp / "D models 3" / was.name).exists() and not now.exists(), js(text))
    until(f"document.querySelector('#s-model').value === {json.dumps(str(c.tmp / 'D models 3' / was.name))}")
    c.rest(300)  # 搬好會重讀一次設定，讀到一半就離開這一頁，Firefox 會報連線錯誤
    pg.keyboard.press("Escape")


def group(c):
    """閱讀頁設定面板裡我們自己的設定：改寫與翻譯、快速鍵、對照的版面。"""
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    get = lambda k: c.app.settings.get(k)
    c.app.engine.start()
    c.app.settings.update({"dwell_ms": 100, "mode": "rewrite", "levels": {"en": "B1"}})
    c.open(c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True)))

    def panel(key="gr_simple"):
        pg.mouse.move(300, 300)
        pg.mouse.move(400, 3)
        c.rest(350)
        pg.locator('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"])').click()
        section(key)
        c.rest(250)
    section = lambda key: pg.locator(f'.gr-side .gr-sides-item[data-at="{key}"]').click()
    panel()
    wide = js("(() => { const g = document.querySelector('.gr-side .gr-sides-pane:not([hidden])'), r = g.getBoundingClientRect(); return [...g.querySelectorAll('*')].filter((e) => e.offsetParent && e.getBoundingClientRect().right > r.right + 0.5).length })()")
    ok("沒有東西超出面板", wide == 0, wide)
    c.shot("4_group")
    def saved(key, want):   # 存是一個接一個送的，忙的時候晚到；睡固定的時間會剛好看到前一個
        end = time.time() + 4
        while get(key) != want and time.time() < end:
            c.rest(50)
        return get(key) == want
    plus = lambda t: pg.get_by_role("button", name=f"{t}：增加", exact=True)
    minus = lambda t: pg.get_by_role("button", name=f"{t}：減少", exact=True)
    until("F.sent.length > 0")
    for _ in range(3):
        plus("最多備幾頁").click()
    ok("按 ＋ 馬上算數", js("F.settings.pages_stock") == 9 and until("JSON.parse(F.sent).pages.length === 10"), js("[F.settings.pages_stock, JSON.parse(F.sent).pages.length]"))
    ok("存進小程式", saved("pages_stock", 9), get("pages_stock"))
    plus("停留幾秒才開始").click()
    ok("秒存成毫秒，零頭對齊", saved("dwell_ms", 500) and pg.get_by_label("停留幾秒才開始", exact=True).input_value() == "0.5", get("dwell_ms"))
    batch = pg.get_by_label("一批約幾個字", exact=True)
    batch.fill("99999")
    batch.press("Enter")
    ok("超過範圍就用最大的", saved("batch_words", 800) and batch.input_value() == "800")
    batch.fill("abc")
    batch.press("Enter")
    ok("不是數字就還原", batch.input_value() == "800")
    for _ in range(4):
        minus("漏句重送幾次").click(force=True)
    ok("到底就停", saved("retries", 0))

    # 快速鍵
    section("gr_keys")
    key = lambda k: pg.locator(f'.gr-side [data-key="{k}"]')
    at = js("T.page?.() && F.pages[0].join()")
    key("key_harder").click()
    pg.keyboard.press("ArrowRight")
    ok("閱讀器在用的鍵不能選，也不會翻頁", "往右翻頁" in js("document.querySelector('.gr-side .gr-sides-pane:not([hidden])').innerText") and js("F.pages[0].join()") == at and get("key_harder") == "]")
    pg.keyboard.press("Escape")
    js("document.querySelector('.gr-side .gr-sides-room').scrollTop = 0")
    c.rest(100)
    js("document.querySelector('[data-key=key_harder]').click(); document.querySelector('.gr-side .gr-sides-room').scrollTop = 9999")
    c.rest(150)  # 開頭捲出畫面，選鍵不能因此取消
    pg.keyboard.press("[")
    ok("自己重複的也不行", "更簡單" in js("document.querySelector('.gr-side .gr-is-warn:not([hidden])')?.textContent ?? ''"))
    pg.keyboard.press("Escape")
    ok("Esc 只取消選鍵，不關面板", key("key_harder").inner_text() == "]" and js("!!document.querySelector('.cwfm-settings-panel.cwfm-open')"))
    key("key_swap").click()
    pg.keyboard.press("Space")
    c.rest(200)
    ok("選空白鍵：不會又變成按那顆按鈕", saved("key_swap", " ") and key("key_swap").inner_text() == "空白鍵", key("key_swap").inner_text())
    key("key_harder").click()
    pg.keyboard.press("h")
    ok("換好快速鍵", saved("key_harder", "h") and key("key_harder").inner_text() == "h")
    section("gr_simple")
    own = lambda k: c.app.books.state(js("F.bookId")).get(k)
    pg.locator("#read-view-0-level").select_option("A2")
    ok("在面板改難度", js("F.level") == "A2" and js("F.codes.join()") == "A2", js("[F.level, F.codes]"))
    was = js("F.codes.join()")
    pg.locator("#read-view-1-level").select_option("C1")
    ok("單頁時改左頁：畫面不動，別列也不動", fx_until(lambda: (own("versions") or [""])[0] == "C1") and js("F.codes.join()") == was and pg.locator("#read-view-0-level").input_value() == "A2", [own("versions"), js("F.codes")])
    pg.locator("#read-view-1-level").select_option("A2")
    pg.locator("#read-view-0-lang").select_option("ZH")
    ok("單頁換成中文：畫面馬上換", until("F.mode === 'zh' && F.codes.join() === 'ZH'") and fx_until(lambda: own("alone") == "ZH"), [js("[F.mode, F.codes]"), own("alone")])
    pg.locator("#read-view-0-lang").select_option("own")
    pg.locator("#read-view-0-level").select_option("A2")
    ok("換回改寫", until("F.mode === 'rewrite' && F.codes.join() === 'A2'"), js("[F.mode, F.codes]"))
    # 分組與工具列互相對得上
    pg.keyboard.press("Escape")
    c.rest(300)
    if js("!!document.querySelector('.cwfm-settings-panel.cwfm-open')"):
        pg.locator(".cwfm-open .gr-side-head .gr-icon").last.click()
        c.rest(300)
    pg.keyboard.press("]")
    ok("舊的鍵沒用了", js("F.level") == "A2")
    pg.keyboard.press("h")
    ok("新的鍵有用", js("F.level") == "B1", js("F.level"))
    c.rest(600)

    # 對照的項目馬上看得到
    c.button("對照")
    until("F.cmp.on && !!F.cmp.start")
    left = "F.cmp.doc.querySelector('gr-cell').getBoundingClientRect().width"
    was = js(left)
    panel()
    ok("打開時是現在的難度", pg.locator("#read-view-0-level").input_value() == "B1" and pg.locator("#read-view-1-level").input_value() == js("F.codes[0]"), js("[F.level, F.codes]"))
    pg.locator("#read-view-0-level").select_option("original")
    ok("對照時改單頁：還是對照，左右不動", fx_until(lambda: own("alone") == "original") and js("F.mode") == "compare" and js("F.codes.length") == 2, js("[F.mode, F.codes]"))
    pg.locator("#read-view-0-lang").select_option("own")
    pg.locator("#read-view-0-level").select_option("B1")
    section("gr_layout")
    for _ in range(2):
        plus("左邊佔幾 %").click()
    c.rest(250)
    ok("左欄變寬", js(left) > was * 1.1, [was, js(left)])
    # 邊調邊看畫面的有滑桿：按住出現刻度尺、面板變淡，放開才存
    bar = pg.get_by_role("slider", name="左邊佔幾 %", exact=True)
    ok("滑桿跟著數字走", bar.input_value() == "60", bar.input_value())
    ok("對照的五項有滑桿，秒數、頁數沒有", {"左邊佔幾 %", "中間空隙", "左右邊距", "上下邊距", "原文調淡幾 %"} <= set(js("[...document.querySelectorAll('.gr-side .gr-range')].map((e) => e.getAttribute('aria-label'))")) and pg.get_by_role("slider", name="最多備幾頁", exact=True).count() == 0)
    r = bar.bounding_box()
    y, wide = r["y"] + r["height"] / 2, js(left)
    pg.mouse.move(r["x"] + r["width"] * .75, y)
    pg.mouse.down()
    pg.mouse.move(r["x"] + r["width"] * .75 - 60, y, steps=6)
    c.rest(150)
    ok("按住：刻度尺出現、面板變淡", js("!!document.querySelector('.gr-mag') && document.querySelector('.cwfm-settings-panel').hasAttribute('data-peek')"))
    c.shot("5_slide")
    pg.mouse.up()
    c.rest(500)
    ok("放開：數字、畫面、存檔一起變", get("compare_ratio") == int(bar.input_value()) < 60 and pg.get_by_label("左邊佔幾 %", exact=True).last.input_value() == bar.input_value() and c.until(f"({left}) < {wide}", 5), [get("compare_ratio"), bar.input_value()])
    ok("刻度尺收起來了", until("!document.querySelector('.gr-mag')", 2))
    section("gr_simple")
    pg.locator("#read-view-2-lang").select_option("ZH")
    c.rest(200)
    ok("右邊改中文", fx_until(lambda: c.app.books.state(js("F.bookId"))["sides"][-1] == "zh") and js("F.kinds.join()") == "simple,zh")
    c.shot("5_compare")
    for k in ("gr_layout", "gr_simple", "gr_keys"):  # 每一類各自還原
        section(k)
        pg.locator(".gr-side .gr-sides-pane:not([hidden])").get_by_role("button", name="還原", exact=True).click()
        c.rest(300)
    section("gr_simple")
    want = {"pages_stock": 6, "dwell_ms": 1000, "batch_words": 350, "retries": 1, "key_harder": "]", "compare_ratio": 50}
    got = {k: get(k) for k in want}
    ok("恢復預設：小程式", got == want, got)
    got = js("(ks) => Object.fromEntries(ks.map((k) => [k, F.settings[k]]))", list(want))
    ok("恢復預設：這一頁也馬上照做", got == want and abs(js(left) - was) < 2 and pg.get_by_label("最多備幾頁", exact=True).input_value() == "6", got)
    ok("左右各放什麼是這本自己的，還原不動它", c.app.books.state(js("F.bookId"))["sides"][-1] == "zh" and js("F.settings.compare_right") == "zh", c.app.books.state(js("F.bookId")))
    ok("難度不跟著重設", get("levels").get("en", "B1") == "B1" and js("F.level") == "B1")
    ok("這一組的字級與底色跟面板一致", js("document.querySelector('.gr-side').classList.contains('gr-dark') === (document.documentElement.dataset.cwfmScheme === 'dark')"))

    # DRM 的書直接打網址
    book = c.add(fx.epub(c.tmp / "locked.epub", title="Locked 2", drm="http://x/drm"))
    pg.goto(f"{c.base}/read/{book}")
    ok("加密的書：閱讀頁說明原因", until("/加密/.test(document.body.innerText)") and not js("!!window.__gr"))
    c.errs[:] = [e for e in c.errs if "加密" not in e and not e.endswith("/web/read.js")]  # 說明原因時會順便印出來


def run(pw, name, tmp, mutant=None):
    big_library(tmp / "my lib")
    os.environ["CALIBRE_CONFIG_DIRECTORY"] = str(tmp)
    (tmp / "global.py.json").write_text(json.dumps({"library_path": str(tmp / "my lib")}))
    c = Case(pw, name, tmp, mutant)
    try:
        shelf(c)
        places(c)
        group(c)
        # 書庫不在、壞檔、沒封面的回應，瀏覽器自己會印一行
        errs = [e for e in c.errs if "Failed to load resource" not in e]
        c.ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


SHELF, SETUP = "web/shelf.js", "web/reader/setup.js"
MUTANTS = [
    (SHELF, "const MOST_ROWS = 10;", "const MOST_ROWS = 10 ;", None),
    ("web/reader/flow.js", "    this.two = this.placed();\n    for (const [n, kind", "    this.two = two;\n    for (const [n, kind", "單頁時改左頁"),
    ("web/reader/flow.js", "if (this.want === 'compare') this.fit(); else this.setMode(this.other);\n  }\n  /** 每一頁", "this.setMode(this.other);\n  }\n  /** 每一頁", "對照時改單頁"),
    ("web/reader/flow.js", "if (this.want === 'compare') this.fit(); else this.setMode(this.other);\n  }\n  /** 每一頁", "}\n  /** 每一頁", "單頁換成中文"),
    (SHELF, "if (!stay) me.first = 0; ", "", "回第一頁"),
    (SHELF, "new ResizeObserver(() => { mine.fit(); rest.fit(); }).observe(app);", "", "視窗變窄"),
    (SHELF, "me.first = page * per;", "me.first = 0;", "翻到最後"),
    (SHELF, "Math.min(pages - 1, me.page)", "me.page", "打太大"),
    (SHELF, "if (below) scrollTo(0, scrollY + sec.getBoundingClientRect().top - head.offsetHeight);", "", "用下面那一組翻"),
    (SHELF, "find.value.trim() ? me.peek ?? true : me.open;", "me.open;", "折著也搜尋得到"),
    (SHELF, "x.open = !values[`${key}_fold`];", "", "重新整理還是折著"),
    (SHELF, "lang === NONE ? code === '' : code === lang", "code === lang", "沒標語言的自己一項"),
    (SHELF, "if (e.type === 'packs') loadPacks()", "if (false) loadPacks()", "馬上多一項"),
    (SHELF, ".normalize('NFD').replace(/\\p{M}/gu, '')", "", "搜尋：不分重音"),
    (SHELF, "if (b.info.kind === 'drm') { toast.say(LOCKED); return; }", "", "加密的書：說打不開"),
    (SHELF, "onPick(e.detail === 0)", "onPick()", "用鍵盤按垃圾桶"),
    (SHELF, "onPick(e.detail === 0)", "onPick(true)", "用滑鼠按"),
    (SHELF, "if (row) row.book_id = got.id;", "", "上面是垃圾桶"),
    (SHELF, "if (kind === 'in') setOff(pick, true, hint); else", "", "上面是垃圾桶"),
    (SHELF, "async () => { toast.hide(); try { await back(b.id);", "async () => { toast.hide(); try {", "復原"),
    (SHELF, "btn(tr`清空`, () => sure(true))", "btn(tr`清空`, () => act('DELETE', '/api/shelf/removed'))", "清空先問一次"),
    ("ui/gr-ui.css", "{opacity:0;pointer-events:none;transition:opacity .12s}", "{}", "滑鼠沒移上去"),
    ("ui/gr-ui.css", "@media (hover:hover){\n .gr .gr-book .gr-pick", "@media all{\n .gr .gr-book .gr-pick", "觸控：垃圾桶", "chromium"),  # Firefox 假裝不出沒有滑鼠的裝置
    ("ui/gr-ui.css", ".gr-pick:not([aria-disabled=\"true\"]):focus-visible{opacity:1", ".gr-pick:not([aria-disabled=\"true\"]):active{opacity:1", "用鍵盤移過去"),
    (SHELF, "if (!here.has(b.book_id)) b.book_id = null;", "b.book_id = shelf.find((x) => x.calibre_id === b.id)?.id ?? null;", "別的書庫同號"),
    (SHELF, "e.preventDefault(); const ok", "const ok", "拖一個檔進來"),
    ("ui/gr-ui.css", "border-radius:var(--gr-r-panel);color:var(--gr-fg);background:var(--gr-bg);box-shadow:var(--gr-panel-sh);overflow-y", "border-radius:var(--gr-r-panel);background:var(--gr-bg);box-shadow:var(--gr-panel-sh);overflow-y", "深色時對話框的字"),
    ("web/program.js", "if (here) from.event(e);", "", "啟動模型，狀態自己更新"),
    ("web/place.js", "if (e.type === 'moving' && now) paint(e);", "", "搬好了：換成新的位置"),
    ("web/place.js", "back.hidden = now.default;", "back.hidden = false;", "沒改過不能按更換"),
    ("web/place.js", "tell(old, now.before &&", "tell(old, '' &&", "寫出之前的在哪裡"),
    ("web/place.js", "  addEventListener('focus', returned);", "", "刪掉之後回到視窗"),
    (SETUP, "e.preventDefault(); // 選空白", "// 選空白", "選空白鍵"),
    (SETUP, "if (own || theirs) {", "if (own) {", "閱讀器在用的鍵不能選"),
    (SETUP, "    flow.tune(changes);\n", "", "按 ＋ 馬上算數"),
    (SETUP, "if (keys.includes(sides[0]) && sides.some((k) => values[k] !== settings[k])) flow.setSides(...sides.map((k) => values[k]));", "", "恢復預設：這一頁"),
    ("web/reader/flow.js", "if (is('pages_stock')) this.refresh();", "if (is('pages_stock')) ;", "按 ＋ 馬上算數"),
    ("web/reader/flow.js", "'compare_dim')) this.cmp.again();", "'compare_dim')) ;", "左欄變寬"),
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
