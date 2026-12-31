"""自帶的書語言包（英文、法文、日文）× 母語（繁體中文、英文）：切句、點字、注音、沒有空格的句子、斜體、直書、另存成 EPUB，六種組合都打得開。
python3 tests/test_tongues.py [引擎…]（--no-pages 只測後端）[--shots 資料夾]；--mutants 逐條改壞，只用第一種引擎。"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
from graded_reader import newbook, packs, paras, segment  # noqa: E402
import caught
from test_flow import BAD, ENGINES, Case, check, fx  # noqa: E402

FR, JA = packs.own("book", "fr"), packs.own("book", "ja")
PACKS = packs.Packs({"native": "zh-Hant"}, pathlib.Path("/nonexistent"))
CUT = [  # (語言, 整段, 該切成幾句)
    (FR, "« Bonjour ! » Il partit. « Où vas-tu ? » demanda M. Dupont.", ["« Bonjour ! »", "Il partit.", "« Où vas-tu ? » demanda M. Dupont."]),
    (FR, "— Je pars, dit-elle… Puis elle sortit. Mme de Rênal, etc., rit.", ["— Je pars, dit-elle…", "Puis elle sortit.", "Mme de Rênal, etc., rit."]),
    (FR, "J. K. Dupont vit l’homme. À midi, il pleuvait.", ["J. K. Dupont vit l’homme.", "À midi, il pleuvait."]),
    (JA, "「行こう。」と彼は言った。そうか…と思った。", ["「行こう。」と彼は言った。", "そうか…と思った。"]),
    (JA, "「はい！」「ええ？」彼は笑った。（終わり。）次の日、雨が降った", ["「はい！」", "「ええ？」", "彼は笑った。", "（終わり。）", "次の日、雨が降った"]),
]
# 夏目漱石《吾輩は猫である》、福樓拜《包法利夫人》開頭，都是公版
JAPANESE = ['吾輩は<ruby>猫<rt>ねこ</rt></ruby>である。名前はまだ<em>無い</em>。どこで生れたかとんと<ruby>見当<rp>（</rp><rt>けんとう</rt><rp>）</rp></ruby>がつかぬ。</p><p>何でも薄暗いじめじめした所でニャーニャー泣いていた事だけは記憶している。吾輩はここで始めて人間というものを見た。</p>'
            '<p>「どこへ行く。」と書生は言った。しかもあとで聞くとそれは書生という人間中で一番<em>獰悪</em>な種族であったそうだ。',
            'この書生というのは時々我々を捕えて煮て食うという話である。しかしその当時は何という考もなかったから別段恐しいとも思わなかった。']
FRENCH = ['Nous étions à l’étude, quand le <em>proviseur</em> entra. Ceux qui dormaient se réveillèrent, et chacun se leva. « Asseyez-vous ! » dit l’homme.</p><p>Le proviseur nous fit signe de nous rasseoir. Puis, se tournant vers le maître, il parla à demi-voix.',
          'Resté dans l’angle, derrière la porte, le nouveau était un gars de la campagne. Il avait les cheveux coupés droit sur le front.']


def backend(tmp):
    for book, text, want in CUT:
        got = [text[a:b] for a, b in segment.split(text, book)]
        check(f"{book.code} 切句：{text[:16]}", got == want, got)
    pages = tmp / "ja.epub"
    fx.epub(pages, title="猫", lang="ja", chapters=JAPANESE)
    text = paras.of_book(pages)[0]
    check("注音不算進內文", text[0] == "吾輩は猫である。名前はまだ無い。どこで生れたかとんと見当がつかぬ。", text[:1])
    check("兩個字算一個", segment.words("吾輩は猫", JA) == 2)
    for code, tag, words in (("fr", "", FRENCH), ("ja", "", JAPANESE), ("en", "", ["The old man went to the river, and he was very happy that day. " * 8])):
        p = tmp / f"guess-{code}.epub"
        fx.epub(p, lang=tag, chapters=[t * 3 for t in words])
        from graded_reader.epub import Epub
        with Epub(p) as b:
            got = b.info(PACKS.guess)
        check(f"沒標語言也認得出 {code}", got["guess"] == code, got)

    # 另存成 EPUB：斜體對到新句子裡同樣的字，句子之間不加空格，注音不留在改寫裡
    pair, other = packs.Pair(JA, packs.ZH_HANT), packs.Pair(FR, packs.own("native", "en"))
    raw = f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{JAPANESE[0]}</p></body></html>'.encode()
    made = {segment.key_of(t, JA): [f"新{s}" for s in segment.sentences(t, JA)] for t in text}
    got = newbook.page(raw, "N3", made.get, pair).decode()
    check("日文斜體對回去，句子之間沒有空格", "新吾輩は猫である。新名前はまだ<em>無い</em>。新どこ" in got and "ねこ" not in got, got[60:260])
    raw = f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{FRENCH[0]}</p></body></html>'.encode()
    texts = paras.paragraphs(raw)
    made = {segment.key_of(t, FR): ["One.", "Two.", "Three."][:len(segment.split(t, FR))] for t in texts}
    got = newbook.page(raw, "T-en", made.get, other).decode()
    check("翻成英文：句子之間有空格，標上語言", 'lang="en"' in got and "One. Two. Three." in got, got[60:260])


PLACE = """([word, skip]) => { const doc = F.ch.doc, w = doc.createTreeWalker(doc.body, 4), f = doc.defaultView.frameElement.getBoundingClientRect(); let n;
  while ((n = w.nextNode())) { if (n.parentElement.closest('gr-o,rt')) continue; const k = n.data.indexOf(word); if (k < 0) continue;
    const r = doc.createRange(); r.setStart(n, k + skip); r.setEnd(n, k + skip + 1); const c = r.getBoundingClientRect(); if (c.width) return [c.left + f.left + c.width / 2, c.top + f.top + c.height / 2]; } }"""


def pages(c):
    app, js, ok = c.app, c.js, c.ok
    app.settings.update({"mode": "original", "prep": False, "hover_sentence": False})
    fr = c.add(fx.epub(c.tmp / "fr.epub", title="Bovary", lang="fr", chapters=FRENCH))
    ja = c.add(fx.epub(c.tmp / "ja.epub", title="猫", lang="ja", chapters=JAPANESE))
    fx.epub(c.tmp / "flat.epub", title="縦書き", lang="ja", chapters=JAPANESE)
    with zipfile.ZipFile(c.tmp / "flat.epub") as a, zipfile.ZipFile(c.tmp / "tall.epub", "w") as b:
        for i in a.infolist():
            b.writestr(i, a.read(i.filename).replace(b"</head>", b"<style>html,body{writing-mode:vertical-rl;-epub-writing-mode:vertical-rl}</style></head>"))
    tall = c.add(c.tmp / "tall.epub")
    en = c.add(fx.epub(c.tmp / "en.epub", lang="en", chapters=["He went to the river, acknowledged the king, and was happy.</p><p>" + fx.ENGLISH[0], *fx.ENGLISH[1:]]))
    app.start_engine()

    def click(word, skip=0):
        c.until("window.__gr?.card && F.ch?.paras && F.pages[0].length", 10)   # Windows 上剛開書那一下還沒接好點擊
        c.rest(300)
        x, y = js(PLACE, [word, skip])
        c.pg.mouse.click(x, y)
        c.until("document.querySelector('.read-card:not([hidden]) .gr-head')", 8)
        got = js("document.querySelector('.read-card:not([hidden]) .gr-head')?.textContent ?? ''")
        c.pg.keyboard.press("Escape")
        c.rest(600)
        return got

    def swapped():
        c.pg.keyboard.press("Enter")
        return c.until("F.pages[0].filter((i) => F.wanted(i)).every((i) => F.fine(i))", 10)
    for code, book in (("fr", fr), ("ja", ja)):
        c.open(book)
        ok(f"{code}：頁面跟小程式切出一樣的段落", js("F.ch.els.map((p) => T.P.paraText(p))") == paras.of_book(c.tmp / f"{code}.epub")[0], js("F.ch.els.map((p) => T.P.paraText(p))"))
        ok(f"{code}：可以改寫", js("F.pack.code") == code and not js("F.blocked"))
    c.open(fr)
    got = click("l’homme", 3)
    ok("法文：點 l’homme 查的是 homme", got == "homme", got)
    ok("法文：有音標記號的整個字", click("étions") == "étions")
    c.open(ja)
    got = click("記憶")
    ok("日文：點一個字查的是整個詞", got == "記憶", got)
    c.shot("1_ja")

    # 改寫
    app.settings.update({"mode": "rewrite"})
    c.open(ja)
    c.until("S().kind === 'ok'", 15)
    ok("日文改寫好了", swapped(), js("S()"))
    made = js("F.ch.els[0].querySelector('gr-p').textContent")
    ok("改寫：句子之間沒有空格，注音不在裡面", " " not in made and "ねこ" not in made and made.count("~") == 3, made)
    ok("改寫：斜體對回去", js("[...F.ch.els[0].querySelectorAll('gr-p gr-f')].map((e) => e.textContent)") == ["無い"], js("F.ch.els[0].querySelector('gr-p').innerHTML"))
    c.open(fr)
    c.until("S().kind === 'ok'", 15)
    ok("法文改寫好了", swapped(), js("S()"))
    ok("法文改寫：句子之間有空格、斜體", " B1~" in js("F.ch.els[0].querySelector('gr-p').textContent") and js("[...F.ch.els[0].querySelectorAll('gr-p gr-f')].map((e) => e.textContent)") == ["proviseur"], js("F.ch.els[0].querySelector('gr-p').innerHTML"))

    # 直書的書：閱讀器一律改成橫排（calibre-web-foliate-mod 的決定）
    c.open(tall)
    ok("直書改成橫排", js("getComputedStyle(F.ch.els[1]).writingMode") == "horizontal-tb", js("[getComputedStyle(F.ch.els[1]).writingMode, F.ch.doc.head.innerHTML.slice(0, 300)]"))
    c.until("S().kind === 'ok'", 15)
    ok("直書也換得成改寫", swapped(), js("S()"))
    c.shot("2_tall")
    app.settings.update({"mode": "compare", "compare_left": "simple", "compare_right": "zh"})
    c.open(tall)
    c.until("F.cmp.doc?.querySelector('gr-cell p')", 8)
    got = js("[getComputedStyle(F.cmp.doc.querySelector('gr-cell p') ?? F.cmp.doc.body).writingMode, F.cmp.doc.body.innerHTML.slice(0, 300)]")
    ok("對照：直書改成橫排", got[0] == "horizontal-tb", got)
    c.until("S().kind === 'ok' && S().green", 15)
    c.pg.keyboard.press("Enter")
    c.rest(500)
    ok("對照：兩邊都有字", js("F.cmp.doc.querySelectorAll('gr-cell[data-side=simple] gr-s').length > 2 && F.cmp.doc.querySelectorAll('gr-cell[data-side=zh] gr-s').length > 2"))
    c.shot("3_compare")

    # 六種組合
    for native, tag in (("zh-Hant", "ZH"), ("en", "T-en")):
        app.settings.update({"native": native, "mode": "rewrite", "single": "rewrite"})
        for code, book, levels in (("en", en, ["A2", "B1", "B2", "C1"]), ("fr", fr, ["A2", "B1", "B2", "C1"]), ("ja", ja, ["N4", "N3", "N2", "N1"])):
            c.open(book)
            c.until("S().kind === 'ok'", 15)
            got = js("[F.pack.code, F.pack.levels, F.pack.tag, F.pack.same, S().kind]")
            ok(f"{code} × {native}", got == [code, levels, tag, code == native, "ok"], got)

    # 母語是英文：詞典只有中文解釋，卡片不能剩一個按了只看到字本身的〔更多〕
    app.settings.update({"mode": "original"})
    c.open(en)
    seen = {}
    for word in ("went", "acknowledged", "happy"):
        c.until("window.__gr?.card && F.pages[0].length", 10)
        c.rest(300)
        c.pg.mouse.click(*js(PLACE, [word, 0]))
        c.until("document.querySelector('.read-card:not([hidden]) .gr-head')", 8)
        c.rest(500)
        seen[word] = js("[document.querySelector('.read-card').innerText, document.querySelectorAll('.read-card .gr-link').length, [...document.querySelectorAll('.read-card .gr-def')].filter((e) => !e.innerText.trim()).length]")
        c.pg.keyboard.press("Escape")
        c.rest(400)
    c.shot("4_en_card")
    ok("母語是英文：沒有空的詞典解釋", all(g[1:] == [0, 0] for g in seen.values()), seen)


# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("graded_reader/segment.py", "import hashlib\n", "import hashlib  # 對照\n", None),
    ("graded_reader/segment.py", 'gap = r"\\s?" if d.get("gap") else ""', 'gap = ""', "fr 切句"),
    ("graded_reader/segment.py", "not (rules.glue and ", "not (False and ", "ja 切句"),
    ("graded_reader/paras.py", "note or k.name in READING or", "note or", "注音不算進內文"),
    ("graded_reader/newbook.py", "tight = pair.native.script in TIGHT if other else not spaced", "tight = other and pair.native.script in TIGHT", "句子之間沒有空格"),
    ("graded_reader/newbook.py", "_found(new, part, chinese or not spaced)", "_found(new, part, chinese)", "日文斜體"),
    ("web/reader/tongue.js", "return cut && elide.has(", "return false && elide.has(", "l’homme"),
    ("web/reader/tongue.js", "cutter = spaced ||", "cutter = true ||", "整個詞"),
    ("web/reader/tongue.js", "gap = gapOf(pack.code);", "gap = ' ';", "句子之間沒有空格"),
    ("web/reader/marks.js", "&& !SPACELESS.test(c)", "", "斜體對回去"),
    ("web/reader/card.js", "else if (i && x.zh.length)", "else if (i)", "沒有空的詞典解釋"),
    ("web/reader/paras.js", " || isReading(c)", "", "切出一樣的段落"),
]


def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|")) or m[3] is None]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, old
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(home / "tests/test_tongues.py"), "chromium"], env={**os.environ, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True, encoding="utf-8", timeout=240)
            text = r.stdout + r.stderr
            good = r.returncode == 0 if label is None else any(label in x for x in text.splitlines() if "FAIL" in x)
            caught.mark((file, old, new, label), good)
            missed += not good
            print(("抓到 " if label and good else "ok " if good else "沒抓到 ") + old.strip()[:60], flush=True)
            if not good:
                print(text[-900:])
            if label is None and not good:
                return 1
    return missed


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(bool(mutate()))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        backend(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = Case(pw, name, pathlib.Path(t))
                    try:
                        pages(c)
                    except Exception as e:  # noqa: BLE001 — 前面找到的問題要印得出來
                        c.ok("測試中斷", False, f"{type(e).__name__}: {str(e)[:500]}")
                    c.ok("沒有錯誤", not [e for e in c.errs if "calibre/books" not in e], c.errs[:3])
                    c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
