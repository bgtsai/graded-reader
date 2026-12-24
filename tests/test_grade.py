"""原文分級：算法、哪些不算、背景慢慢算、畫面。
python3 tests/test_grade.py [引擎…] [--shots 資料夾] [--texts 資料夾（一個 .txt 一本，印出分數，調界線用）]"""
import json
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import grade  # noqa: E402
from graded_reader.dictionary import Dictionary  # noqa: E402
from graded_reader.packs import EN  # noqa: E402
from graded_reader.paths import dict_path  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

EASY = "The old man went to the house. He was very tired and he wanted to sleep. A small dog sat near the door. The man gave it some food and water. "
HARD = ("Notwithstanding the indefatigable perseverance of the harpooneers, whose countenances betokened an unutterable melancholy, the forecastle resounded with blasphemous "
        "imprecations, and the inscrutable captain, leaning against the bulwarks, contemplated the phosphorescent immensity with an implacable and monomaniacal vindictiveness. ")


def units():
    d = Dictionary(dict_path())
    rate = lambda t: grade.level(grade.score([t], d.rank, EN), EN)
    check("簡單的短句是 A2", rate(EASY * 40) == "A2", grade.score([EASY * 40], d.rank, EN))
    check("又長又難是 C1", rate(HARD * 40) == "C1", grade.score([HARD * 40], d.rank, EN))
    check("公版小說的段落是 B2 以上", rate(" ".join(fx.ENGLISH) * 6) in ("B2", "C1"), grade.score([" ".join(fx.ENGLISH) * 6], d.rank, EN))
    names = "Then Raskolnikov met Porfiry and Svidrigailov there. "
    check("人名地名不算難字", abs(grade.score([(EASY + names) * 40], d.rank, EN) - grade.score([(EASY + "Then he met him and his friend there. ") * 40], d.rank, EN)) < 0.15, (grade.score([(EASY + names) * 40], d.rank, EN), grade.score([EASY * 40], d.rank, EN)))
    check("太短的不寫", rate(EASY) is None)
    check("四級的界線", [grade.level(x, EN) for x in (0.39, 0.4, 0.737, 1.69, 1.7, 2.39, 2.4, None)] == ["A2", "B1", "B1", "B1", "B2", "B2", "C1", None])
    check("刻度表的落點：每一級 1 格、交界是整數、不會標進隔壁那一級", [grade.place(x, EN) and grade.place(x, EN)["at"] for x in (-9, 0.4, 1.05, 1.6999, 1.7, 2.4, 9, None)] == [0, 1, 1.5, 1.99, 2, 3, 3.99, None], [grade.place(x, EN) for x in (-9, 0.4, 1.05, 1.6999, 1.7, 2.4, 9)])
    if "--texts" in sys.argv:
        for f in sorted(pathlib.Path(sys.argv[sys.argv.index("--texts") + 1]).glob("*.txt")):
            s = grade.score([" ".join(p.split()) for p in f.read_text(encoding="utf-8", errors="replace").split("\n\n")], d.rank, EN)
            print(f"     {f.stem}  {s}  {grade.level(s, EN)}")
    d.close()


def steps(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    lib = c.tmp / "epubs"
    lib.mkdir()
    fx.epub(lib / "easy.epub", title="Easy", chapters=[EASY * 40])
    fx.epub(lib / "hard.epub", title="Hard", lang="", chapters=[HARD * 40])
    fx.epub(lib / "french.epub", title="French", lang="fr", chapters=[fx.FRENCH * 10])
    fx.epub(lib / "quiet.epub", title="French too", lang="", chapters=[fx.FRENCH * 10])
    app.settings.update({"folder_path": str(lib), "shelf_lang": ""})
    mine = c.add(fx.epub(c.tmp / "own.epub", title="Own", chapters=[EASY * 40]))
    grade_of = "(sel) => document.querySelector(sel)?.querySelector('.gr-scale')?.getAttribute('aria-label')"
    app.grades.rest = 0
    pg.goto(c.base + "/")
    says = lambda title, want: c.until(f"[...document.querySelectorAll('.gr-book')].some((e) => e.querySelector('.gr-name').textContent === {json.dumps(title)} && (e.querySelector('.gr-scale')?.getAttribute('aria-label') ?? '').startsWith({json.dumps(want)}) && !!e.querySelector('.gr-scale') === {json.dumps(bool(want))})", 10)
    ok("書架上的書：算好自己出現", says("Own", "原文約 A2"), js(grade_of, f"[data-book='{mine}']"))
    ok("全部書籍也標", says("Easy", "原文約 A2") and says("Hard", "原文約 C1"))
    c.rest(300)
    ok("不是英文的不標（標了語言、沒標語言都看得出來）", says("French", "") and says("French too", ""))
    ok("寫明是估計", "估計" in js("document.querySelector('.gr-scale').title"))
    look = js("""() => [...document.querySelectorAll('.gr-book')].filter((e) => e.querySelector('.gr-scale')).map((e) => { const s = e.querySelector('.gr-scale'), t = s.querySelector('i').getBoundingClientRect(), on = s.querySelector('[data-on]').getBoundingClientRect(), all = s.getBoundingClientRect(), x = t.left + t.width / 2;
      return { in: x >= on.left - 1.5 && x <= on.right + 1.5, names: [...s.querySelectorAll('span')].map((n) => n.textContent).join(), fits: t.left >= all.left - 6 && t.right <= all.right + 6 && t.bottom <= on.top + 1 }; })""")
    ok("三角形的尖角落在亮的那一段上方", look and all(x["in"] and x["fits"] and x["names"] == "A2,B1,B2,C1" for x in look), look)
    ok("沒有刻度表的書一樣高", js("new Set([...document.querySelectorAll('.gr-facts:not([data-rows])')].map((e) => e.offsetHeight)).size") == 1)
    c.shot("1_grade")
    looked, real = [], grade.sample
    grade.sample = lambda path, english=None: looked.append(pathlib.Path(path).name) or real(path, english)
    again = grade.Grades(app.db, app.books, app.dict, app.hub)
    again.rest = 0
    again._round()
    ok("算過的不重算", looked == [], looked)
    time.sleep(0.02)
    fx.epub(lib / "easy.epub", title="Easy", chapters=[HARD * 41])
    import os
    os.utime(lib / "easy.epub", (time.time() + 5, time.time() + 5))
    app.books.folder._done_at = 1e-9
    again._round()
    ok("檔案換過的重算", looked == ["easy.epub"], looked)
    grade.sample = real
    pg.reload()
    ok("重新整理還在", says("Own", "原文約 A2") and says("Easy", "原文約 C1"))


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    units()
    with sync_playwright() as pw:
        for name in ENGINES:
            begin = time.time()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                c = Case(pw, name, pathlib.Path(t))
                try:
                    steps(c)
                    c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
                except Exception as e:  # noqa: BLE001
                    c.shot("stopped")
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
