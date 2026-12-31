"""漏詞、錯行的檢查：哪些算可疑，扣著重送一次，重送完留比較好的，紀錄與統計都有。
python3 tests/test_doubt.py [--mutants]"""
import http.client
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
import fixtures as fx  # noqa: E402
from graded_reader import doubt, export, packs, prompts, segment  # noqa: E402
from graded_reader.dictionary import Dictionary  # noqa: E402
from graded_reader.packs import EN, PAIR, ZH_HANT  # noqa: E402
from graded_reader.paths import dict_path  # noqa: E402

BAD = []
FISH = "It was clearer than crystal to the lords of the State preserves of loaves and fishes, that things in general were settled for ever."
GOOD_FISH = "對於掌管麵包和魚的國家領主們來說，情況比水晶還要清楚：一切都已經永遠定下來了。"
LOST_FISH = "對那些掌權的人來說，情況再清楚不過了：一切都已經永遠定下來了。"
YEAR = "It was the year of Our Lord one thousand seven hundred, and the old house at number 47 was empty."


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {got!r}"), flush=True)
    if not ok:
        BAD.append(name)


def until(f, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if v := f():
            return v
        time.sleep(0.02)
    return False


def units():
    d = Dictionary(dict_path())
    look = lambda s, o, level="ZH", pair=PAIR, before=("", ""): fx.LOOK(doubt.Doubt(d), level, s, o, pair, before)
    why = lambda *a, **k: [w for w, _ in look(*a, **k)]
    check("漏了麵包和魚：抓得到，講得出是哪幾個", dict(look(FISH, LOST_FISH)).get("words") and {"loaves", "fishes"} <= set(dict(look(FISH, LOST_FISH))["words"]), look(FISH, LOST_FISH))
    check("有寫到的不算", why(FISH, GOOD_FISH) == [], look(FISH, GOOD_FISH))
    check("換一種說法、只差一個的不算", why("He put his coat on the chair and walked slowly towards the old river.", "他把大衣放在椅子上，慢慢地往那條老河走去。") == [] and why("He quickly put down his coat and then he went out.", "他很快放下大衣就出門了。") == [])
    for s, o, want in [("He was 47 years old.", "他四十七歲。", []), ("He was 47 years old.", "他４７歲。", []), ("He was 47 years old.", "他年紀不小了。", ["number"]), ("In 1775 he left.", "一七七五年他走了。", []),
                       ("In 1775 he left.", "一千七百七十五年他走了。", []), ("It cost 1,200 pounds.", "花了一千二百鎊。", []), ("It cost 200 pounds.", "花了兩百鎊。", []), ("In the 1940s he left.", "四十年代他走了。", []),
                       ("It ran 100 metres.", "跑了百米。", []), ("It cost 30000 pounds.", "花了三萬鎊。", [])]:
        check(f"數字：{s} → {o}", why(s, o) == want, look(s, o))
    check("改寫：小的數字寫成字不算，大的不見才算", why("He had 3 dogs.", "He had three dogs.", "B1") == [] and why("He had 47 dogs.", "He had many dogs.", "B1") == ["number"])
    check("混進別的文字", why("He left.", "他走了общее。") == ["script"] and why("He left.", "他を走了。") == ["script"] and why("He left quickly.", "他quickly走了。") == [] and why("He left.", "他suddenly走了。") == ["script"])
    check("譯名的間隔號、原文就有的外文不算", why("Tom Jones left.", "湯姆・瓊斯走了。") == [] and why("He said да.", "他說 да。") == [])
    long = "The tall man in the old blue coat walked slowly down to the harbour and looked at the ships for a very long time."
    check("短得不正常", "short" in why(long, "他走了。") and "short" in why(long, "He left.", "A2") and why(long, "The tall man wore an old blue coat. He walked to the harbour. He looked at the ships for a long time.", "A2") == [])
    check("跟上一句寫得一樣", "same" in why(long, "He stood there and looked at the ships in the harbour for a long time.", "B1", before=("Another one.", "He stood there and looked at the ships in the harbour for a long time.")))
    ja = packs.own("book", "ja")
    check("日文改寫：漢字、假名都行，混進韓文不行", why("下人は雨を待っていた。", "下人は雨を待っていました。", "N3", packs.Pair(ja, ZH_HANT)) == [] and why("下人は雨を待っていた。", "下人は비を待っていた。", "N3", packs.Pair(ja, ZH_HANT)) == ["script"])
    fr = packs.Pair(packs.own("book", "fr"), ZH_HANT)
    check("法文翻中文：沒有詞典，只看數字與長度", why("Il y avait 47 chats dans la grande maison noire au bord de la rivière.", "河邊那棟又大又黑的房子裡有很多貓。", "ZH", fr) == ["number"])
    for code, good, bad in (("fr", "Il a payé 1\u00a0200 livres pour les 47 chevaux.", "Il a payé cher pour les chevaux."), ("ja", "彼は47頭の馬に1200ポンド払った。", "彼は馬に大金を払った。")):
        mine = packs.Pair(packs.own("book", "en"), packs.own("native", code))
        s = "He paid 1,200 pounds for the 47 horses."
        check(f"翻成{code}：千位寫法不同不算漏，真的漏了才算", why(s, good, f"T-{code}", mine) == [] and "number" in why(s, bad, f"T-{code}", mine), look(s, good, f"T-{code}", mine))
    check("翻成日文：混進英文字、韓文要抓", why("He left suddenly.", "彼はabruptly去った。", "T-ja", mine) == ["script"] and why("He left.", "그는 去った。", "T-ja", mine) == ["script"])
    text = doubt.ask({2: [("words", ["loaves", "fishes"])], 1: [("number", ["47"])]})
    check("重送時講清楚是哪一句、少了什麼", "Sentence 1 must keep the number 47." in text and "Sentence 2 must mention: loaves, fishes." in text and "[1]" not in text, text)
    m = prompts.messages("ZH", ["A.", "B."], PAIR)
    check("拆開也留在同一個號碼：寫在訊息裡，提示詞的版本不變", "after its own number" in m[1]["content"] and "after its own number" not in m[0]["content"])
    d.close()


def run(tmp):
    from graded_reader import server as srv
    doubt.Doubt.look = fx.LOOK
    ctl = tmp / "ctl.json"
    os.environ["FAKE_CTL"] = str(ctl)

    def control(**kw):
        (tmp / "ctl.tmp").write_text(json.dumps({"load_s": 0.1, **kw}))
        fx.swap(tmp / "ctl.tmp", ctl)
    script = {FISH: ["Things were settled for ever, and the lords who kept the bread and fish knew it well.", LOST_FISH], YEAR: ["It was the year 1700. The old house, number 47, had nobody in it at all.", "那是西元一千七百年，那棟舊房子空著，沒有人住。"],
              "He left.": ["He went away.", "他走了。"]}
    control(script=script, again={FISH: GOOD_FISH, YEAR: "那年是一千七百年，舊房子空著。"})
    app = srv.App(tmp / "data")
    server = srv.make_server(app)
    srv.serve_in_background(server)
    model = tmp / "fake.gguf"
    model.write_bytes(b"GGUF")
    app.settings.update({"prep": False, "model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(ROOT / "tests/fake_llama.py"), "dwell_ms": 0, "near_levels": 0, "pages_stock": 1})

    def call(method, path, body=None):
        con = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=15)
        con.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        r = con.getresponse()
        return json.loads(r.read() or b"null")
    asked = lambda: [r for r in map(json.loads, pathlib.Path(str(ctl) + ".log").read_text(encoding="utf-8").splitlines()) if r.get("request") and not r["warm"]]
    try:
        call("POST", "/api/engine/start")
        until(lambda: app.engine.ready)
        text = " ".join(script)
        key = segment.key_of(text, EN)

        def do(show, t=text, **more):
            call("PUT", "/api/rewrite/plan", {"level": "B1", "paras": [{"text": t}], "pages": [[0]], "client": "p1", "title": "T", "show": show, **more})
        app.hub.join("p1")
        do(["zh"])
        saved = lambda k=key, level="ZH": (r := app.db.one("SELECT out FROM rewrite WHERE key=? AND level=?", (k, level))) and json.loads(r["out"])
        check("做得完，一句都沒少", until(saved) and all(saved()), saved())
        n = asked()
        check("只重送可疑的那幾句，附上少了什麼", [r["request"] for r in n] == [list(script), [FISH, YEAR]] and "must mention: " in n[1]["check"] and "loaves" in n[1]["check"] and "Sentence 2 must keep the number 47" in n[1]["check"], n)
        check("重送補好的用新的，沒有比較好的留原本的", saved() == [GOOD_FISH, script[YEAR][1], "他走了。"], saved())
        row = until(lambda: app.db.one("SELECT attempts FROM batch WHERE level='ZH' AND status='ok' ORDER BY id DESC"))
        last = {j: d for _, j, d in json.loads(row["attempts"])[-1]["doubt"]}
        check("紀錄：原因、重送前後、留了哪一份", last[0]["kept"] == "now" and last[0]["was"] == LOST_FISH and last[0]["now"] == GOOD_FISH and last[0]["left"] == [] and last[1]["kept"] == "was" and last[1]["left"][0][0] == "number", last)
        got = next(x for x in export.summary(app.db) if x["level"] == "ZH")
        check("統計：可疑幾成、修好幾句、多花幾成時間、各種原因", got["doubted"] == 2 and got["doubted_rate"] == round(2 / 3, 4) and got["doubt_fixed"] == 1 and got["doubt_reasons"]["words"] == {"found": 1, "fixed": 1} and got["doubt_reasons"]["number"]["fixed"] == 0 and 0 < got["again_share"] < 1, got)
        n = len(asked())
        do(["simple"])
        check("改寫沒有漏的不重送", until(lambda: saved(level="B1")) and len(asked()) == n + 1, asked()[n:])
        # 外部 API 重送要錢：只記下來，不重送
        app.rewriter.may, app.engine_now, box = lambda *a: True, lambda *a: {}, app.rewriter.lanes[0].engine
        box.outside, box.id = True, 1
        n, other = len(asked()), " ".join([FISH, "He left."])
        do(["zh"], other)
        k = segment.key_of(other, EN)
        check("外部 API 不重送，照樣存，可疑的有記", until(lambda: saved(k)) and saved(k)[0] == LOST_FISH and len(asked()) == n + 1 and until(lambda: '"was"' in app.db.one("SELECT attempts FROM batch ORDER BY id DESC")["attempts"]), saved(k))
        box.outside = False
    finally:
        server.shutdown()
        app.close()


MUTANTS = [
    ("graded_reader/doubt.py", "import re\n", "import re  # 對照\n", None),
    ("graded_reader/doubt.py", '[ ,.](?=', '[,.](?=', "千位寫法不同"),
    ("graded_reader/doubt.py", "if len(lost) >= NOUNS", "if len(lost) >= 1", "只差一個"),
    ("graded_reader/doubt.py", "NOUNS = 2 ", "NOUNS = 9 ", "漏了麵包"),
    ("graded_reader/doubt.py", 's.replace("二", "兩")', "s", "花了兩百鎊"),
    ("graded_reader/doubt.py", 'for c in out if c not in MARKS', "for c in out", "間隔號"),
    ("graded_reader/doubt.py", 'and (name in own or not look.search(source))', "", "原文就有的外文"),
    ("graded_reader/doubt.py", "SHORT = 0.35", "SHORT = 0.01", "短得不正常"),
    ("graded_reader/rewrite.py", 'job["held"].setdefault(key, text)\n                    return None', "pass", "只重送可疑"),
    ("graded_reader/rewrite.py", 'return text if better else d["was"]', "return text", "沒有比較好的留原本"),
    ("graded_reader/rewrite.py", 'extra["ask"] = extra.get("ask", "") + why', "pass", "附上少了什麼"),
    ("graded_reader/rewrite.py", 'again=not lane.engine.outside', "again=True", "外部 API 不重送"),
    ("graded_reader/export.py", 'if a.get("doubt"))', 'if a.get("nothing"))', "統計"),
]


def mutants(test="tests/test_doubt.py", args=lambda file: []):
    missed = []
    for file, old, new, label in caught.left(MUTANTS):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t) / "repo"
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "node_modules", "src"), symlinks=True)
            f = root / file
            s = f.read_text(encoding="utf-8")
            assert s.count(old) == 1, (file, old, s.count(old))
            f.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(root / test), *args(file)], capture_output=True, text=True, timeout=200)
            fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
            ok = not fails and r.returncode == 0 if label is None else any(label in x for x in fails)
            caught.mark((file, old, new, label), ok)
            print(("抓到  " if ok else "沒抓到 ") + (label or "對照：全部通過"), "" if ok else (fails, r.stderr[-300:]), flush=True)
            if not ok:
                missed.append(label)
            if label is None and not ok:
                break
    return missed


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(bool(mutants()))
    units()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        run(pathlib.Path(t))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
