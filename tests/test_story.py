"""複習短文：升級舊資料、找出要複習的字寫在哪裡、寫與翻譯、閒著先寫、外部 API、完成與復原、頁面。
python3 tests/test_story.py [引擎…]（--no-pages 只測後端）[--shots 資料夾]；--mutants 逐條改壞（ONLY="名稱|名稱"）。"""
import http.client
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT, HERE = pathlib.Path(__file__).resolve().parents[1], pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
from fake_api import KEY, Api  # noqa: E402
from test_backend import Client  # noqa: E402

BAD = []
WORDS = {"reluctant": "The reluctant man smiled.", "whisper": "She whispered his name.", "lantern": "A lantern hung by the door.", "bargain": "He made a bargain with the king.",
         "harbor": "The harbor was full of ships.", "stubborn": "The stubborn mule sat down.", "glance": "He glanced at the clock.", "thief": "The thieves ran away.",
         "weary": "The weary men slept.", "orchard": "They hid in the orchard.", "velvet": "She wore a velvet coat."}
SURFACE = {"whisper": "whispered", "glance": "glanced", "thief": "thieves"}


def check(name, ok, got=""):
    print("ok  " if ok else "FAIL", name, "" if ok else f" {got!r}"[:900], flush=True)
    if not ok:
        BAD.append(name)


def until(f, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if f():
            return True
        time.sleep(0.03)
    return False


# ---- 舊資料升級 ----
def rows_of(db):
    return {t: db.all(f'SELECT * FROM "{t}"') for t in (r["name"] for r in db.all("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))}


def upgrade(tmp):
    """v1.0.1 的資料庫（第 13 版）每張表都放幾列，升級後一列一欄都不能變。"""
    from graded_reader import db as dbm
    path = tmp / "old" / "graded-reader.db"
    old = dbm.Database(path, dbm.MIGRATIONS[:13])
    old._con.execute("PRAGMA foreign_keys=OFF")
    for t in rows_of(old):
        cols = old.all(f'PRAGMA table_info("{t}")')
        for n in (1, 2, 3):
            vals = [n if c["type"].upper() == "INTEGER" else n + 0.5 if c["type"].upper() == "REAL" else f"{t}-{c['name']}-{n} 字" for c in cols]
            old.run(f'INSERT INTO "{t}" VALUES({",".join("?" * len(cols))})', vals)
    before = rows_of(old)
    old.close()
    new = dbm.Database(path)
    after = rows_of(new)
    check("升級舊資料：原本每張表、每一列都沒變", len(before) >= 18 and all(len(v) == 3 for v in before.values()) and {t: after[t] for t in before} == before, [t for t in before if after.get(t) != before[t]])
    check("升級舊資料：多了短文的表，是空的", new.version == len(dbm.MIGRATIONS) and set(after) - set(before) == {"story"} and not after["story"], set(after) - set(before))
    saved = list(path.parent.glob("backups/*_v13_*.db"))
    check("升級前先備份了一份", len(saved) == 1)
    new.close()


# ---- 找出那些字 ----
def finding(app):
    from graded_reader.story import parse, said, share
    pair = app.packs.pair("en")

    def look(text, *targets, p=pair):
        got = parse("T\n\n" + text, list(targets), p, app.dict)
        return [(b["w"], b["t"]) for x in got["paras"] for s in x for b in s["bits"] if not isinstance(b, str)]
    check("變化形對回原形", look("The **thieves** gave a **reluctant** nod and whispered.", "thief", "reluctant", "whisper") == [(0, "thieves"), (1, "reluctant"), (2, "whispered")])
    check("沒標記的也找得到，每一處都標", look("He was weary. Weary men sleep.", "weary") == [(0, "weary"), (0, "Weary")])
    check("別的字裡面的不算", look("A warehouse is not a house.", "house") == [(0, "house")], look("A warehouse is not a house.", "house"))
    check("片語：中間變化、中間夾字", look("She gave up. He **gave it up** too.", "give up") == [(0, "gave up"), (0, "gave it up")], look("She gave up. He **gave it up** too.", "give up"))
    check("片語不跨句子", look("He had to give. Up went the kite. She gave, up on the hill, a shout.", "give up") == [])
    check("模型亂標的不算", look("The **river** was slow. The **housekeeper** slept.", "house") == [])
    check("所有格", look("The thief’s hand shook.", "thief") == [(0, "thief’s")], look("The thief’s hand shook.", "thief"))
    ja = app.packs.pair("ja")
    check("日文：一模一樣的與模型標的", look("彼は静かな港にいた。彼女は**走った**。", "港", "走る", p=ja) == [(0, "港"), (1, "走った")], look("彼は静かな港にいた。彼女は**走った**。", "港", "走る", p=ja))
    raw = "```\n# Title: **The \"Old\" Door**\n\nIt *was* late, and\nMr. Bell **glanced** back. “Who is it?” he said.\n\n\n**Nobody** came.\n```"
    got = parse(raw, ["glance"], pair, app.dict)
    check("標題與段落：去掉多餘的記號", got["title"] == 'The "Old" Door' and [[said(s) for s in p] for p in got["paras"]] == [["It was late, and Mr. Bell glanced back.", "“Who is it?” he said."], ["Nobody came."]], got)
    check("分篇平均，不會剩一個字", [share(n) for n in (0, 1, 8, 9, 16, 17, 20)] == [0, 1, 8, 5, 8, 6, 7], [share(n) for n in (0, 1, 8, 9, 16, 17, 20)])


def fake(tmp, **kw):
    (tmp / "ctl.tmp").write_text(json.dumps({"delay": 0.005, **kw}))
    os.replace(tmp / "ctl.tmp", tmp / "ctl.json")


def asked(tmp):
    """送給模型寫短文的請求。"""
    log = tmp / "ctl.json.log"
    return [d for d in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if "Words to use:" in d.get("user", "")] if log.exists() else []


def make(tmp, words=WORDS, **settings):
    from graded_reader import server as srv
    os.environ["FAKE_CTL"] = str(tmp / "ctl.json")
    fake(tmp)
    app = srv.App(tmp / "data")
    (tmp / "fake.gguf").write_bytes(b"GGUF" + b"0" * 100)
    app.settings.update({"model_path": str(tmp / "fake.gguf"), "llama_path": os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py"), "setup_done": True, "tips_seen": True, "prep": False, "dwell_ms": 0, **settings})
    for w, s in words.items():
        app.words.add({"word": SURFACE.get(w, w), "sentence": s, "title": "Old Book", "cfi": "x"})
    server = srv.make_server(app, 0)
    srv.serve_in_background(server)
    return app, server


def listen(server):
    """有一個頁面開著：沒有頁面、也沒開背景準備時，閒著不做事。"""
    con = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=300)
    con.request("GET", "/api/events?client=t")
    return con.getresponse()


def wait(c, want=lambda d: d["story"] or d["error"]):
    until(lambda: want(c("GET", "/api/story")[1]) and not c("GET", "/api/story")[1]["writing"])
    return c("GET", "/api/story")[1]


def backend(tmp):
    app, server = make(tmp)
    c, db = Client(server), app.db
    finding(app)
    page = listen(server)
    app.start_engine()
    until(lambda: app.engine.ready)
    until(lambda: app.words.idle_job("m") is None)     # 單詞本的中文先補完
    s, d = c("GET", "/api/story")
    check("還沒寫：說有幾個字、下一篇是哪些，本機模型不寫費用", s == 200 and d["story"] is None and d["words"] == 11 and len(d["next"]) == 6 and d["ready"] and not d["outside"] and d["price"] is None and len(d["genres"]) == 9, d)
    time.sleep(0.5)
    check("沒用過短文的人，閒著也不寫", not asked(tmp) and not db.one("SELECT 1 FROM story"))
    first = d["next"]
    c("POST", "/api/ask/sense", {"word": SURFACE.get(first[0], first[0]), "sentence": WORDS[first[0]]})
    fake(tmp, story={"drop": [first[2]], "forms": SURFACE})
    s, d = c("POST", "/api/story", {"source": "due", "genre": "mystery"})
    check("按了就開始寫", s == 200 and d["writing"] and d["story"] is None, d)
    until(lambda: asked(tmp))
    fake(tmp, story={"forms": SURFACE})     # 漏寫只有這一次
    d = wait(c)
    st = d["story"]
    got = [b["t"] for p in st["paras"] for x in p for b in x["bits"] if not isinstance(b, str)]
    check("寫好了：標題、類型、難度", st["title"].startswith("The Green Door") and st["genre"] == "mystery" and st["level"] == "B1", st)
    check("漏寫的字拿掉、編號對得上", [w["word"] for w in st["words"]] == [w for w in first if w != first[2]] and got == [SURFACE.get(w["word"], w["word"]) for w in st["words"]]
          and [b["w"] for p in st["paras"] for x in p for b in x["bits"] if not isinstance(b, str)] == list(range(5)), (first, got, st["words"]))
    ask = asked(tmp)[0]
    check("給模型的：意思、書裡那一句、難度、類型、溫度", all(w in ask["user"] for w in first) and "as in: " in ask["user"] and "Reader's level: B1 (about the 3,500" in ask["user"] and "detective" in ask["user"] and ask["body"]["temperature"] == 0.8, ask)
    check("寫的意思是在書裡遇到的", f" = 這個的意思{SURFACE.get(first[0], first[0])}" in ask["user"], ask["user"])
    until(lambda: c("GET", "/api/story")[1]["story"]["translated"])
    st = c("GET", "/api/story")[1]["story"]
    check("每一句都有中文，簡體換掉了", st["translated"] and all(x["zh"].startswith("這是第") for p in st["paras"] for x in p), st["paras"][0])
    from graded_reader.story import said
    n = len([r for r in map(json.loads, (tmp / "ctl.json.log").read_text(encoding="utf-8").splitlines()) if "user" in r])
    s, d = c("POST", "/api/ask/sentence", {"text": said(st["paras"][0][1])})
    check("點整句：直接拿翻好的，不再問", d["zh"] == st["paras"][0][1]["zh"] and len([r for r in map(json.loads, (tmp / "ctl.json.log").read_text(encoding="utf-8").splitlines()) if "user" in r]) == n, d)

    # 閒著先寫下一篇
    check("打開來讀了：閒著先寫下一篇", until(lambda: db.one("SELECT count(*) n FROM story WHERE translated=1")["n"] == 2), db.all("SELECT id, title, translated FROM story"))
    second = json.loads(db.one("SELECT words FROM story ORDER BY id DESC")["words"])
    check("兩篇的字不重複，漏寫的那個進下一篇", not {w["word"] for w in second} & {w["word"] for w in st["words"]} and first[2] in {w["word"] for w in second}, second)
    words(app, "extra spare")
    until(lambda: app.words.idle_job("m") is None)
    app.rewriter.wake()
    time.sleep(0.5)
    check("只先寫一篇", db.one("SELECT count(*) n FROM story")["n"] == 2)
    app.words.remove(*(r["id"] for r in db.all("SELECT id FROM word WHERE word IN ('extra','spare')")))

    # 讀到一半離開
    s, _ = c("PUT", f"/api/story/{st['id']}", {"marks": {"0": 0, "1": "known"}})
    d = c("GET", "/api/story")[1]["story"]
    check("讀到一半：記得選了什麼，不算作答", s == 200 and d["id"] == st["id"] and d["marks"] == {"0": 0, "1": "known"} and not db.one("SELECT 1 FROM review_log") and not db.one("SELECT 1 FROM review"), d["marks"])
    check("亂給的選項不收", c("PUT", f"/api/story/{st['id']}", {"marks": {"0": 9}})[0] == 400 and c("PUT", f"/api/story/{st['id']}", {"marks": {"5": 1}})[0] == 400 and c("PUT", f"/api/story/{st['id']}", {"marks": {"0": True}})[0] == 400)

    # 完成
    ids = [w["id"] for w in st["words"]]
    s, done = c("POST", f"/api/story/{st['id']}/done", {"marks": {"0": 0, "1": "known", "2": "remove", "3": 1}})
    state = {i: app.review._state(i) for i in ids}
    check("完成：忘了、有點難、沒點過的當記得", s == 200 and done["count"] == 5 and (state[ids[0]]["days"], state[ids[3]]["days"], state[ids[4]]["days"]) == (0, 1, 2), state)
    check("完成：已經會了、移除", state[ids[1]]["known"] == 1 and state[ids[2]] is None and db.one("SELECT removed_at FROM word WHERE id=?", (ids[2],))["removed_at"])
    check("紀錄寫著是短文", {r["way"] for r in db.all("SELECT way FROM review_log")} == {"story"} and db.one("SELECT count(*) n FROM review_log")["n"] == 3)
    left = {x["id"] for x in c("GET", "/api/review")[1]["cards"]}
    check("短文做過的，單字卡不再考；忘了的還要", not {ids[1], ids[2], ids[3], ids[4]} & left and ids[0] in left, left)
    check("連按兩下不會記兩次", c("POST", f"/api/story/{st['id']}/done", {"marks": {}})[0] == 400 and db.one("SELECT count(*) n FROM review_log")["n"] == 3)
    s, _ = c("POST", f"/api/story/{st['id']}/undo", {"undo": done["undo"]})
    check("復原：整批收回，選過的還在", s == 200 and not db.one("SELECT 1 FROM review_log") and not db.one("SELECT 1 FROM review") and not db.one("SELECT 1 FROM word WHERE removed_at IS NOT NULL AND word NOT IN ('extra','spare')")
          and c("GET", "/api/story")[1]["story"]["marks"] == {"0": 0, "1": "known", "2": "remove", "3": 1}, c("GET", "/api/story")[1]["story"]["marks"])

    # 文章裡的字後來在單字卡考過
    app.review.grade(ids[4], 2, "read")
    d = c("GET", "/api/story")[1]["story"]
    check("後來在單字卡考過的：不再標、不再記", [w["on"] for w in d["words"]] == [True] * 4 + [False])
    c("POST", f"/api/story/{st['id']}/done", {"marks": {}})
    check("只記還要複習的", db.one("SELECT count(*) n FROM review_log WHERE word_id=?", (ids[4],))["n"] == 1 and db.one("SELECT count(*) n FROM review_log")["n"] == 5, db.all("SELECT * FROM review_log"))
    d = c("GET", "/api/story")[1]["story"]
    check("接著是先寫好的那一篇", d and [w["word"] for w in d["words"]] == [w["word"] for w in second], d and d["words"])
    s, _ = c("POST", f"/api/story/{d['id']}/skip", {})
    d2 = c("GET", "/api/story")[1]
    check("換一篇：這篇不要，字還在", s == 200 and d2["story"] is None and {w["word"] for w in d["words"]} <= {x["word"] for x in c("GET", "/api/review")[1]["cards"]} and set(d2["next"]) == {w["word"] for w in second}, d2)
    until(lambda: db.one("SELECT count(*) n FROM story WHERE translated=0")["n"] == 0 and app.story.idle_job("m") is None)

    # 過時的
    st = wait(c)["story"] or (c("POST", "/api/story", {}), wait(c)["story"])[1]
    for w in st["words"][:-1]:
        app.review.grade(w["id"], 2, "read")
    d = c("GET", "/api/story")[1]
    check("大半的字都考過了：這篇不要了", (d["story"] or {}).get("id") != st["id"] and db.one("SELECT gone_at FROM story WHERE id=?", (st["id"],))["gone_at"], d)

    # 讓路
    words(app, "castle ladder feather shadow bridge")
    until(lambda: not app.rewriter._idling)
    time.sleep(0.3)
    app.settings.update({"review_new": 100})
    for r in db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    until(lambda: app.rewriter._idling, 2)
    for r in db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    until(lambda: not app.rewriter._idling, 4)
    for r in db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    fake(tmp, story_s=1.5, story={"forms": SURFACE})
    c("POST", "/api/story", {})
    until(lambda: app.rewriter._idling == "meek", 3)
    begin = time.time()
    s, d = c("POST", "/api/ask/sense", {"word": "river", "sentence": f"The river was slow {begin}."})
    took = time.time() - begin
    check("寫到一半有人查字：先查", s == 200 and "river" in d["zh"] and took < 1, (s, d, took))
    fake(tmp, story={"forms": SURFACE})
    check("讓完自己接著寫", wait(c)["story"] is not None)
    batches(app, tmp, c)

    # 寫壞了
    app.story._fails = 9     # 閒著的先不要寫
    until(lambda: not app.rewriter._idling, 4)
    for r in db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    fake(tmp, story={"short": True})
    n = len(asked(tmp))
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["error"])
    check("寫得太短：這台電腦的模型自己再寫一次，還是不行就說", d["story"] is None and "再試一次" in d["error"] and len(asked(tmp)) == n + 2, (d["error"], len(asked(tmp)) - n))
    app.engine.pause()
    s, d = c("POST", "/api/story", {})
    check("模型沒開：說清楚", s == 503 and d["error"] == "model_not_ready", (s, d))
    check("來源、類型亂給", c("POST", "/api/story", {"source": "x"})[0] == 400 and c("POST", "/api/story", {"genre": "x"})[0] in (400, 503))
    page.close()
    server.shutdown()
    app.close()


def words(app, names):
    for w in names.split():
        app.words.add({"word": w, "sentence": f"The {w} was old.", "title": "Old Book", "cfi": "x"})


def batches(app, tmp, c):
    """正在改寫時按了寫短文：改寫先做完。"""
    for r in app.db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    until(lambda: app.story.idle_job("m") is None and not app.rewriter._idling, 4)
    for r in app.db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    fake(tmp, delay=0.08, story={"forms": SURFACE})
    paras = [{"text": " ".join(f"The old man number {n} of {k} walked along the grey river again." for n in range(8)), "chapter": "1"} for k in range(2)]
    c("PUT", "/api/rewrite/plan", {"client": "t", "book_id": None, "title": "t", "level": "B1", "show": ["simple"], "paras": paras, "pages": [[0, 1]], "now": True})
    until(lambda: app.rewriter._running, 3)
    c("POST", "/api/story", {})
    wait(c)
    log = [r["status"] for r in app.db.all("SELECT status FROM batch ORDER BY id DESC LIMIT 1")]
    check("正在改寫眼前這一頁：短文排後面，不打斷", log == ["ok"], log)
    fake(tmp, story={"forms": SURFACE})


def outside(tmp):
    """外部 API：不會自己寫、先說大約多少、記用量。"""
    app, server = make(tmp)
    page = listen(server)
    api, c = Api(), Client(server)
    number = app.sources.save({"url": api.url, "model": "small-1", "price_in": 1, "price_out": 2, "currency": "USD", "cap": None, "key": KEY})
    app.use_source(number)
    until(lambda: app.rewriter.source.ready and app.rewriter.engine.outside)
    d = c("GET", "/api/story")[1]
    p = d["price"]
    check("外部 API：先說一篇大約多少", d["outside"] and 1000 < p["tokens"] < 2500 and 0.001 < p["cost"] < 0.004 and not p["known"] and p["currency"] == "USD", p)
    api.rules = {"story": {"forms": SURFACE}}
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["story"] and d["story"]["translated"])
    check("按了才寫，寫一次翻一次", d["story"] and d["story"]["translated"] and len(api.posts()) == 2, len(api.posts()))
    used = {r["kind"] for r in app.db.all("SELECT kind FROM usage")}
    check("用量記成短文", used == {"STORY", "STORY-ZH"}, used)
    time.sleep(0.6)
    check("外部 API 不會自己先寫下一篇", len(api.posts()) == 2 and app.db.one("SELECT count(*) n FROM story")["n"] == 1, len(api.posts()))
    api.rules = {"story": {"short": True}}
    c("POST", f"/api/story/{d['story']['id']}/skip", {})
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["error"])
    check("外部 API 寫壞了：不自己重寫一次", "再試一次" in d["error"] and len(api.posts()) == 3, (d["error"], len(api.posts())))
    api.rules = {"story": {"forms": SURFACE}}
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["story"] and d["story"]["translated"])
    check("用過兩篇以上：照實際的算", d["price"]["known"] and d["price"]["tokens"] < p["tokens"] * 2, d["price"])
    api.close()
    page.close()
    server.shutdown()
    app.close()


# ---- 反證 ----
MUTANTS = [
    ("story.py", "SIZE = 8  ", "SIZE = 8   ", None),
    ("db.py", "    # 14：複習短文", "    'DELETE FROM click WHERE id=2;' +\n    # 14：複習短文", "升級舊資料：原本每張表"),
    ("story.py", 'and not re.search(r"[.!?,;:]", text[part[0][0]:part[-1][1]])', "", "片語不跨句子"),
    ("story.py", "                if self.dict:\n                    continue\n", "", "模型亂標的不算"),
    ("story.py", "return -(-n // -(-n // SIZE)) if n else 0", "return min(n, SIZE)", "分篇平均"),
    ("story.py", 'and self._missed.get(w["id"], 0) < MISSES_MAX', 'and not self._missed.get(w["id"], 0)', "漏寫的那個進下一篇"),
    ("story.py", 'if w["id"] not in taken and', "if", "兩篇的字不重複"),
    ("story.py", '{**b, "w": place[b["w"]]}', "b", "編號對得上"),
    ("story.py", 'if any(s["read_at"] is None for s in ready):', "if False:", "只先寫一篇"),
    ("story.py", "how, i = marks.get(str(n), GOOD)", "how, i = marks.get(str(n), 1)", "沒點過的當記得"),
    ("story.py", "for n in alive:\n                how", "for n in range(len(story['words'])):\n                how", "只記還要複習的"),
    ("story.py", "* 2 >= len(s[\"words\"])", "* 2 >= 0", "大半的字都考過了"),
    ("story.py", 'range(1 if self.rewriter.source.outside else 2)', "range(2)", "不自己重寫一次"),
    ("rewrite.py", 'or slot == "story"', "", "正在改寫眼前這一頁"),
    ("rewrite.py", "self.idle_job(self.engine.model) if self.idle_job and not self.engine.outside and", "self.idle_job(self.engine.model) if self.idle_job and", "外部 API 不會自己先寫"),
    ("engine.py", '(note or {}).get("temperature", 0.3)', "0.3", "溫度"),
    ("story.py", "self.words.keep(sents, out, model", "0 and self.words.keep(sents, out, model", "直接拿翻好的"),
    ("story.py", "for log in reversed(did[\"logs\"]):", "for log in []:", "整批收回"),
]


def mutants():
    missed, only = [], [x for x in os.environ.get("ONLY", "").split("|") if x]
    for file, old, new, want in MUTANTS:
        if only and not any(x in (want or "") for x in only):
            continue
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            for d in ("graded_reader", "tests", "packs", "ui", "web", "build", "model-test"):
                shutil.copytree(ROOT / d, t / d, ignore=shutil.ignore_patterns("__pycache__", "fonts", "*.exe"))
            f = t / "graded_reader" / file
            code = f.read_text(encoding="utf-8")
            assert code.count(old) == 1, (file, old, code.count(old))
            f.write_text(code.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(t / "tests/test_story.py"), "--no-pages"], capture_output=True, text=True, encoding="utf-8", cwd=t, timeout=200)
            fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
            hit = any(want in x for x in fails) if want else not fails and "全部通過" in r.stdout
            print("反證", "抓到" if hit else "沒抓到", want or "（沒有改壞）", "" if hit else (fails[:3] or r.stderr[-600:]), flush=True)
            if not hit:
                missed.append(want)
    BAD[:] = missed


if __name__ == "__main__":
    for part in (upgrade, backend, outside):
        with tempfile.TemporaryDirectory() as t:
            try:
                part(pathlib.Path(t))
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{part.__name__} 測試中斷", False, str(e))
    if "--mutants" in sys.argv and not BAD:
        mutants()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
