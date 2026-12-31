"""複習短文：升級舊資料、找出要複習的字寫在哪裡、寫與翻譯、閒著先寫、外部 API、完成與復原、頁面。
python3 tests/test_story.py [引擎…]（--no-pages 只測後端、--pages 只測頁面）[--shots 資料夾]；--mutants 逐條改壞，加 --pages 是頁面的（ONLY="名稱|名稱"）。"""
import http.client
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT, HERE = pathlib.Path(__file__).resolve().parents[1], pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
from fake_api import KEY, Api  # noqa: E402
import caught
import fixtures as fx  # noqa: E402
import test_flow as tf  # noqa: E402
from test_backend import Client  # noqa: E402

BAD = tf.BAD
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
    new = dbm.Database(path, dbm.MIGRATIONS[:15])
    after = rows_of(new)
    check("升級舊資料：原本每張表、每一列都沒變", len(before) >= 18 and all(len(v) == 3 for v in before.values()) and {t: after[t] for t in before} == before, [t for t in before if after.get(t) != before[t]])
    check("升級舊資料：多了短文、單字表的表，是空的", new.version == 15 and set(after) - set(before) == {"story", "wordlist", "wordlist_word"} and not any(after[t] for t in set(after) - set(before)), set(after) - set(before))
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
    check("分篇平均，不會剩一個字", [share(n, 8) for n in (0, 1, 8, 9, 16, 17, 20)] == [0, 1, 8, 5, 8, 6, 7] and [share(n, 12) for n in (12, 13, 40)] == [12, 7, 10], [share(n, 8) for n in (0, 1, 8, 9, 16, 17, 20)])


def fake(tmp, **kw):
    (tmp / "ctl.tmp").write_text(json.dumps({"delay": 0.005, **kw}))
    fx.swap(tmp / "ctl.tmp", tmp / "ctl.json")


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
    app.settings.update({"model_path": str(tmp / "fake.gguf"), "llama_path": os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py"), "setup_done": True, "tips_seen": True, "prep": False, "dwell_ms": 0, "story_size": "short", **settings})
    for w, s in words.items():
        app.words.add({"word": SURFACE.get(w, w), "sentence": s, "title": "Old Book", "cfi": "x"})
    server = srv.make_server(app, 0)
    srv.serve_in_background(server)
    return app, server


def listen(server):
    """有一個頁面開著：沒有頁面、也沒開背景處理時，閒著不做事。"""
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
    old = db.one("SELECT id FROM word WHERE word='weary'")["id"]
    app.review._put(old, 30, time.time() - 86400, 5, 0, 0)
    d = c("GET", "/api/story")[1]
    check("很熟的不寫進短文，算在今天要複習的裡面", d["quick"] == 1 and d["words"] == 11 and "weary" not in {w["word"] for w in app.story._pool("due", "", time.time())}, d)
    db.run("DELETE FROM review")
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
    check("寫好了：標題、類型、難度", st["title"].startswith("Test text: The Green Door") and st["genre"] == "mystery" and st["level"] == "B1", st)
    check("漏寫的字拿掉、編號對得上", [w["word"] for w in st["words"]] == [w for w in first if w != first[2]] and got == [SURFACE.get(w["word"], w["word"]) for w in st["words"]]
          and [b["w"] for p in st["paras"] for x in p for b in x["bits"] if not isinstance(b, str)] == list(range(5)), (first, got, st["words"]))
    ask = asked(tmp)[0]
    check("給模型的：意思、書裡那一句、難度、類型、溫度", all(w in ask["user"] for w in first) and "as in: " in ask["user"] and "Reader's level: B1 (about the 3,500" in ask["user"] and "detective" in ask["user"] and ask["body"]["temperature"] == 0.8, ask)
    check("寫的意思是在書裡遇到的", f" = 這個的意思{SURFACE.get(first[0], first[0])}" in ask["user"], ask["user"])
    until(lambda: c("GET", "/api/story")[1]["story"]["translated"])
    st = c("GET", "/api/story")[1]["story"]
    check("每一句都有中文，簡體換掉了", st["translated"] and all(x["zh"].startswith("這是第") for p in st["paras"] for x in p), st["paras"][0])
    from graded_reader.story import said
    # 只看問這一句的：這時模型閒著，可能正好開始寫下一篇，那幾次請求跟這句沒有關係
    one = said(st["paras"][0][1])
    s, d = c("POST", "/api/ask/sentence", {"text": one})
    check("點整句：直接拿翻好的，不再問", d["zh"] == st["paras"][0][1]["zh"] and not [r for r in map(json.loads, (tmp / "ctl.json.log").read_text(encoding="utf-8").splitlines()) if r.get("user", "").endswith(f"Sentence: {one}")], d)

    # 閒著先寫下一篇
    check("打開來讀了：閒著先寫下一篇", until(lambda: db.one("SELECT count(*) n FROM story WHERE translated=1")["n"] == 2), db.all("SELECT id, title, translated FROM story"))
    second = json.loads(db.one("SELECT words FROM story ORDER BY id DESC")["words"])
    check("兩篇的字不重複，漏寫的那個進下一篇", not {w["word"] for w in second} & {w["word"] for w in st["words"]} and first[2] in {w["word"] for w in second}, second)
    words(app, "extra spare")
    until(lambda: app.words.idle_job("m") is None)
    app.rewriter.wake()
    time.sleep(0.5)
    until(lambda: db.one("SELECT count(*) n FROM story WHERE translated=1")["n"] == 3)
    check("今天的全部先寫好：不只一篇，也不多寫", db.one("SELECT count(*) n FROM story")["n"] == 3 and not app.story.pick("due", ""), db.all("SELECT id, words FROM story"))
    app.settings.update({"review_day": 13})
    words(app, "later")
    check("寫好之後又收藏了新的字：後來收藏的字不會多寫", app.story.pick("due", "") == [] and "later" in {x["word"] for x in app.story._pool("due", "", time.time())}, app.story.pick("due", ""))
    app.words.remove(db.one("SELECT id FROM word WHERE word='later'")["id"])
    app.settings.reset(["review_day"])
    db.run("DELETE FROM story WHERE id=3")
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
    check("復原：整批收回，選過的還在", s == 200 and not db.one("SELECT 1 FROM review_log") and not db.one("SELECT 1 FROM review") and not db.one("SELECT 1 FROM word WHERE removed_at IS NOT NULL AND word NOT IN ('extra','spare','later')")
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
    app.settings.update({"review_day": 100})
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
    # 單字表的字：讀過的短文裡用到它的那一句當例句；詞典沒有的按了就問
    old = app.story._rows("done_at IS NOT NULL ORDER BY id DESC")[0]
    seen = app.story.met(old["words"][0]["id"])
    check("讀過的短文裡找得到用到那個字的一句", seen["surface"] in seen["shown"] and old["title"] in seen["title"] and app.story.met(10**6) == {}, seen)
    app.story.idle_job, idle = lambda *a: None, app.story.idle_job
    app.words.idle_job, bare = lambda *a: None, app.words.idle_job       # 要驗的是按了才問，不讓它閒著時先補好
    added = c("POST", "/api/lists", {"name": "L", "lang": "en", "text": "zzyzx"})[1]["id"]
    odd = db.one("SELECT id FROM word WHERE word='zzyzx'")["id"]
    s, d = c("POST", f"/api/words/{odd}/explain", {})
    check("問模型：馬上有意思，卡片也換了", s == 200 and d["zh"] and app.review._one(odd)["zh"] == d["zh"], (s, d))
    check("單字表的網址：暫停、移除、復原、亂給的", c("PUT", f"/api/lists/{added}", {"paused": True})[0] == 200 and c("GET", "/api/lists")[1]["lists"][0]["paused"] and c("PUT", f"/api/lists/{added}", {"paused": 1})[0] == 400
          and c("DELETE", f"/api/lists/{added}", {})[0] == 200 and c("POST", f"/api/lists/{added}/restore", {})[0] == 200 and c("POST", "/api/lists/99/restore", {})[0] == 404 and c("POST", "/api/lists", {"lang": "en", "text": ""})[0] == 400)
    app.lists.remove(added)
    app.story.idle_job, app.words.idle_job = idle, bare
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


def sizes(tmp):
    """長度、讓模型挑類型、不讓它先寫。"""
    from graded_reader.story import GENRES, KINDS, kind_of, messages
    app, server = make(tmp, story_size="medium")
    c, db = Client(server), app.db
    page = listen(server)
    three = ["facts", "scifi", "humor"]
    check("模型寫的類型讀得回來：幾種寫法都認得", [kind_of(x, three) for x in ("Kind: science fiction\nT\n\nB", "**Kind:** Sci-Fi\n\nT", "```\nKind of piece: Humour.\nT", "Title only\n\nB", "Kind: western\nT")]
          == [("scifi", "T\n\nB"), ("scifi", "\nT"), ("humor", "T"), ("", "Title only\n\nB"), ("", "T")], [kind_of(x, three) for x in ("Kind: science fiction\nT\n\nB", "**Kind:** Sci-Fi\n\nT", "```\nKind of piece: Humour.\nT", "Title only\n\nB", "Kind: western\nT")])
    check("只有一種：不管它寫什麼都是那一種，第一行照樣拿掉", kind_of("Kind: western\nT", ["facts"]) == ("facts", "T") and kind_of("T\n\nB", ["facts"]) == ("facts", "T\n\nB"))
    check("每一種的名稱自己都認得", all(kind_of(f"Kind: {n}\nT", list(GENRES))[0] == g for g, (n, _) in KINDS.items()) and set(KINDS) == set(GENRES))
    d = c("GET", "/api/story")[1]
    check("中等：11 個字寫成一篇", len(d["next"]) == 11, d["next"])
    app.start_engine()
    until(lambda: app.engine.ready)
    until(lambda: app.words.idle_job("m") is None)
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["story"])
    ask = asked(tmp)[0]
    lines = re.findall(r"^- ([a-z ]+): ", ask["user"], re.M)
    check("中等：請它寫 350 字", "about 350 words, in 5 to 8" in ask["user"] and ask["body"]["max_tokens"] == 1300, ask["user"][:300])
    names = {n: g for g, (n, _) in KINDS.items()}
    check("沒指定類型：給三種讓它照單字挑，選了哪種讀得回來", len(lines) == 3 and d["story"]["genre"] == names[lines[-1]] and not d["story"]["title"].startswith("Kind"), (lines, d["story"]["genre"], d["story"]["title"]))
    app.settings.update({"story_ahead": False})
    seen = set()
    for n in range(4):
        app.story.write("due", "") if n else None
        until(lambda: not app.story._now, 5)
        g = app.story.genres()
        seen |= {db.one("SELECT genre FROM story ORDER BY id DESC")["genre"]}
        check(f"剛寫過的類型不會馬上再給（第 {n + 1} 篇）", len(g) == 3 and not seen & set(g), (seen, g))
        for r in db.all("SELECT id FROM story WHERE gone_at IS NULL"):
            app.story.skip(r["id"])
    app.settings.update({"story_genres": ["facts", "mystery"]})
    check("勾了兩種：只在這兩種裡挑", sorted(app.story.genres()) == ["facts", "mystery"])
    app.settings.update({"story_genres": []})
    # 看不出寫的是哪一種
    fake(tmp, story={"forms": SURFACE, "kind": ""})
    n = len(asked(tmp))
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["story"])
    check("看不出是哪一種：再寫一次，還是不行就空著", d["story"]["genre"] == "" and len(asked(tmp)) == n + 2, (d["story"]["genre"], len(asked(tmp)) - n))
    fake(tmp, story={"forms": SURFACE})
    # 關掉先寫好
    until(lambda: app.story._next() is None, 4)
    app.story.skip(d["story"]["id"])
    app.rewriter.wake()
    time.sleep(0.5)
    check("關掉〔先寫好〕：不會自己寫", app.story.unread("due", "") == [])
    s, o = c("PUT", "/api/story/ahead", {"on": True})
    check("打開：自己寫好", s == 200 and o["ahead"] and until(lambda: app.story.unread("due", ""), 4), o)
    check("〔短文設定〕：三種長度、一天幾篇、本機不寫費用", [(x["id"], x["words"], x["put"], x["a_day"], x["price"]) for x in o["sizes"]] == [("short", 150, 8, 5, None), ("medium", 350, 12, 4, None), ("long", 700, 16, 3, None)] and o["size"] == "medium" and not o["outside"], o)
    check("on 亂給", c("PUT", "/api/story/ahead", {"on": 1})[0] == 400)
    # 剩幾個字
    app.settings.update({"story_ahead": False, "story_size": "long"})
    for r in db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.skip(r["id"])
    ids = [w["id"] for w in app.words.all()]
    app.review.know(ids[4:], True)
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["story"])
    check("剩 4 個字以下：自動寫短的", len(d["story"]["words"]) == 4 and "about 150 words" in asked(tmp)[-1]["user"], asked(tmp)[-1]["user"][:200])
    app.story.skip(d["story"]["id"])
    app.review.know(ids[4:6], False)
    c("POST", "/api/story", {})
    d = wait(c, lambda d: d["story"])
    check("長的：請它寫 700 字，譯文的空間跟著變大", "about 700 words, in 8 to 14" in asked(tmp)[-1]["user"] and len(d["story"]["words"]) == 6, asked(tmp)[-1]["user"][:200])
    # 很久沒讀就停；讀了又開始
    app.settings.update({"story_ahead": True})
    until(lambda: app.story._next() is None, 4)
    app.story.skip(d["story"]["id"])
    until(lambda: app.story._next() is None, 4)
    app.review.know(ids[6:], False)
    job = app.story._next()
    db.run("UPDATE story SET at=1")
    check("很早以前寫的、昨天才讀：照樣先寫", app.story._next() is not None or job is None, (job, app.story._next()))
    for r in db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        db.run("UPDATE story SET gone_at=1 WHERE id=?", (r["id"],))
    db.run("UPDATE story SET read_at=? WHERE read_at IS NOT NULL", (time.time() - 15 * 86400,))
    check("14 天沒讀：停", app.story._next() is None)
    page.close()
    server.shutdown()
    app.close()


def paid(tmp):
    """外部 API 打開〔先寫好〕：自動寫，但不能一直花錢。"""
    app, server = make(tmp, story_size="short")
    page, api, c = listen(server), Api(), Client(server)
    api.rules = {"story": {"forms": SURFACE}}
    save = lambda **k: app.sources.save({"url": api.url, "model": "small-1", "price_in": 1, "price_out": 2, "currency": "USD", "cap": None, "key": KEY, **k})
    number, other = save(), save()
    app.use_source(number)
    until(lambda: app.rewriter.engine.outside and app.rewriter.source.ready)
    o = c("GET", "/api/story/options")[1]
    cost = [x["price"]["cost"] for x in o["sizes"]]
    check("外部 API：先寫好預設關著，每種長度各有估計", o["outside"] and not o["ahead"] and 0.001 < cost[0] < cost[1] < cost[2] < 0.01, cost)
    time.sleep(0.4)
    check("沒打開：不會送", not api.posts())
    s, o = c("PUT", "/api/story/ahead", {"on": True})
    done = lambda n: until(lambda: app.db.one("SELECT count(*) n FROM story WHERE translated=1")["n"] == n, 6)
    check("打開之後：沒讀過也自動把今天的全部寫好", o["ahead"] and done(2), app.db.all("SELECT id, translated FROM story"))
    time.sleep(0.6)
    check("寫一次翻一次，單詞本的中文不會跟著花錢", len(api.posts()) == 4 and {r["kind"] for r in app.db.all("SELECT kind FROM usage")} == {"STORY", "STORY-ZH"}, (len(api.posts()), app.db.all("SELECT kind FROM usage")))
    # 翻頁、查字不會把寫到一半的中斷
    api.rules = {"story": {"forms": SURFACE}, "ask_s": 0.6}
    st = c("GET", "/api/story")[1]["story"]
    c("POST", f"/api/story/{st['id']}/skip", {})
    until(lambda: len(api.posts()) == 5, 3)
    c("POST", "/api/ask/sense", {"word": "river", "sentence": "The river was slow."})
    c("PUT", "/api/rewrite/plan", {"client": "t", "book_id": None, "title": "t", "level": "B1", "show": ["simple"], "paras": [{"text": "The old man walked along the grey river again and again.", "chapter": "1"}], "pages": [[0]], "now": True})
    until(lambda: not app.story._now, 5)
    time.sleep(0.4)
    check("換一篇：自己再寫一篇；查字、改寫不會害它重送", app.db.one("SELECT count(*) n FROM usage WHERE kind='STORY'")["n"] == 3 and app.db.one("SELECT count(*) n FROM usage WHERE kind='STORY-ZH'")["n"] == 3, app.db.all("SELECT kind FROM usage"))
    # 寫壞了
    api.rules = {"story": {"short": True}}
    n = len(api.posts())
    for r in app.story.unread("due", ""):
        app.story.skip(r["id"])
    until(lambda: app.story._fails >= 2, 5)
    time.sleep(0.8)
    app.rewriter.wake()
    time.sleep(0.3)
    check("寫壞了：連續兩次就停，不一直送", len(api.posts()) == n + 2, len(api.posts()) - n)
    # 換一組
    api.rules = {"story": {"forms": SURFACE}}
    n = len(api.posts())
    app.use_source(other)
    app.story._fails = 0
    until(lambda: app.rewriter.source.id == other and app.rewriter.source.ready)
    time.sleep(0.5)
    check("換成另一組 API：要另外打開才會花它的錢", not c("GET", "/api/story/options")[1]["ahead"] and len(api.posts()) == n, len(api.posts()) - n)
    c("PUT", "/api/story/ahead", {"on": True})
    c("PUT", "/api/story/ahead", {"on": False})
    until(lambda: not app.story._now and not app.story._turning, 5)
    check("關掉只關那一組", list(app.settings.get("story_paid")) == [str(number)], app.settings.get("story_paid"))
    # 上限
    app.sources.save({"url": api.url, "model": "small-1", "price_in": 1, "price_out": 2, "currency": "USD", "cap": 0, "key": KEY}, number)
    for r in app.story.unread("due", ""):
        app.story.skip(r["id"])
    n = len(api.posts())
    app.use_source(number)
    time.sleep(0.6)
    check("到了每月上限：打開了也不寫", app.story.ahead() and len(api.posts()) == n, len(api.posts()) - n)
    api.close()
    page.close()
    server.shutdown()
    app.close()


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
    app.db.run("UPDATE story SET translated=0")      # 上次翻到一半就關掉
    app.rewriter.wake()
    time.sleep(0.6)
    check("外部 API 不會自己先寫，沒翻完的也不會自己補", len(api.posts()) == 2, len(api.posts()))
    app.db.run("UPDATE story SET translated=1")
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


# ---- 頁面 ----
def pages(pw, name, tmp, mutant=None):
    c = tf.Case(pw, name, tmp, mutant)
    try:
        letters(c)
        reading(c)
        options(c)
        dividing(c)
        paying(c)
        prompt(c)
        c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e], c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


LOOK = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const s = getComputedStyle(e); return [s.fontFamily.split(',')[0].replaceAll('"', ''), Math.round(parseFloat(s.fontSize) * 10) / 10, Math.round(parseFloat(s.lineHeight) / parseFloat(s.fontSize) * 100) / 100, s.textAlign]; }"""


def look(font, size, line, justify=False):
    return {"fontFamily": font, "fontSize": size, "letterSpacing": 0, "lineSpacing": line, "justify": justify, "hyphenate": False, "disableLigatures": True}


def letters(c):
    """單字卡與短文的文字：跟著閱讀，也可以另外調，閱讀的設定不動。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    book = c.add(fx.rich_epub(c.tmp / "letters.epub"))
    seen = lambda sel: js(LOOK, sel)
    # 沒調過排版：跟真的閱讀器算的一樣，電腦、平板、手機各一次
    for name, size, touch in (("電腦", (1100, 800), False), ("平板", (820, 1180), True), ("手機", (390, 844), True)):
        ctx = c.br.new_context(viewport={"width": size[0], "height": size[1]}, screen={"width": size[0], "height": size[1]}, has_touch=touch, locale="zh-TW", **({"is_mobile": True} if touch and c.name != "firefox" else {}))
        c.spoil(ctx)
        p = ctx.new_page()
        p.goto(f"{c.base}/read/{book}")
        p.wait_for_function("window.__gr?.panel?.fresh && window.__gr?.flow?.ch?.paras", timeout=20000)
        real, mine = p.evaluate("""async () => { const { readingLook } = await import('/web/letters.js'), f = window.__gr.panel.fresh(), own = readingLook({ reader: {}, mode: 'rewrite' }, null); return [[f.single_en, f.single_zh], [own.en, own.zh]]; }""")
        ok(f"沒調過：{name}跟閱讀器第一次打開時一樣", real == mine and real[0]["fontSize"] > 60, (real, mine))
        ctx.close()
    app.settings.reset(["reader"])

    groups = lambda n: {"single_en": look("TeX Gyre Schola", 120 + n, 1.6), "single_zh": look("霞鶩文楷", 130 + n, 1.9), "compare_en": look("Source Serif 4", 150 + n, 1.4, True), "compare_zh": look("", 160 + n, 2)}
    reader = {"savedThemes": [{"id": "a", "name": "甲", "values": {"grType": {**groups(0), "font": 3}}}, {"id": "b", "name": "乙", "values": {"grType": {**groups(5), "font": 3}}}],
              "newBookProfile": {"text": "theme:a"}, "bookSettings": {}, "uploadedFonts": []}
    app.settings.update({"reader": reader, "mode": "rewrite", "review_way": "read"})
    app.words.add({"word": "reluctant", "sentence": WORDS["reluctant"], "title": "Old Book", "chapter": "Chapter 1", "cfi": "x"})
    app.db.run("UPDATE word SET zh='帳本' WHERE word='reluctant'")
    card = lambda: (pg.goto(c.base + "/review"), pg.locator(".v-word").wait_for())
    card()
    ok("單字卡的句子：字型、大小、行距跟閱讀一樣", seen(".v-en") == ["TeX Gyre Schola", 19.2, 1.6, "start"], seen(".v-en"))
    ok("單字也用那種字型，大一階", seen(".v-word>.gr-text")[:2] == ["TeX Gyre Schola", 24], seen(".v-word>.gr-text"))
    ok("字型真的拿到了", js("document.fonts.check('20px \"TeX Gyre Schola\"') && [...document.fonts].some((f) => /TeX Gyre Schola/.test(f.family) && f.status === 'loaded')"))
    ok("按鈕、標題不變", seen(".v-acts button")[1] == 14 and seen("h1")[1] == 20)
    pg.keyboard.press(" ")
    ok("中文用中日韓那一組", seen(".v-back .gr-text-zh") == ["霞鶩文楷", 20.8, 1.9, "start"], seen(".v-back .gr-text-zh"))
    c.shot("0_card")
    app.settings.update({"mode": "compare"})
    card()
    ok("平常用對照：拿對照那一組", seen(".v-en") == ["Source Serif 4", 24, 1.4, "justify"], seen(".v-en"))
    app.settings.update({"mode": "rewrite", "reader": {**reader, "bookSettings": {str(book): {"profile": "theme:b", "t": 1}}}})
    card()
    ok("最近讀的那一本用別的設定檔：跟著它", seen(".v-en")[1] == 20, seen(".v-en"))
    app.settings.update({"reader": reader})
    card()

    # 另外調
    pg.get_by_role("button", name="文字", exact=True).click()
    ok("打開〔文字〕：寫現在跟閱讀一樣，還原按不了", "現在跟閱讀一樣" in js("document.querySelector('.v-letters').innerText") and pg.get_by_role("button", name="跟閱讀一樣").get_attribute("aria-disabled") == "true")
    ok("選單停在現在的字型", js("document.querySelector('.v-letters select').value") == "TeX Gyre Schola" and js("[...document.querySelectorAll('.v-letters input')].map((i) => i.value)") == ["120", "1.6"], js("[...document.querySelectorAll('.v-letters input')].map((i) => i.value)"))
    c.shot("0_letters")
    before = app.settings.get("reader")
    pg.get_by_role("button", name="大小(%)：增加").click()
    pg.get_by_role("button", name="行距(倍)：增加").click()
    ok("調大：卡片馬上變", seen(".v-en")[1:3] == [20, 1.7], seen(".v-en"))
    pg.locator(".v-letters").get_by_role("button", name="中日韓").click()
    pg.locator(".v-letters select").select_option("")
    ok("中日韓另外調，範例跟著換", seen(".v-sample")[0] == "Segoe UI" and "綠色的門" in js("document.querySelector('.v-sample').textContent") and seen(".v-en")[1] == 20, seen(".v-sample"))
    want = {"en": {"fontSize": 125, "lineSpacing": 1.7}, "zh": {"fontFamily": ""}}
    ok("只記改過的，閱讀的設定一個字都沒動", until(lambda: app.settings.get("review_type") == want, 3) and app.settings.get("reader") == before == reader, app.settings.get("review_type"))
    grown = {**reader, "savedThemes": [{**reader["savedThemes"][0], "values": {"grType": {**groups(40), "font": 3, "single_en": look("Source Serif 4", 200, 2.2)}}}]}
    app.settings.update({"reader": grown})
    card()
    ok("重新打開還在；沒調的那幾項繼續跟著閱讀", seen(".v-en") == ["Source Serif 4", 20, 1.7, "start"], seen(".v-en"))
    app.settings.update({"reader": reader})
    js("document.dispatchEvent(new Event('visibilitychange'))")
    ok("別的分頁改了閱讀的字型，切回來就跟著", c.until("getComputedStyle(document.querySelector('.v-en')).fontFamily.includes('TeX Gyre')", 3))
    pg.get_by_role("button", name="文字", exact=True).click()
    pg.get_by_role("button", name="大小(%)：減少").click()
    ok("調回一樣的：那一項不再另外記", until(lambda: app.settings.get("review_type") == {"en": {"lineSpacing": 1.7}, "zh": {"fontFamily": ""}}, 3), app.settings.get("review_type"))
    pg.get_by_role("button", name="跟閱讀一樣").click()
    ok("〔跟閱讀一樣〕：兩種文字都回去", until(lambda: app.settings.get("review_type") == {}, 3) and seen(".v-en") == ["TeX Gyre Schola", 19.2, 1.6, "start"], (app.settings.get("review_type"), seen(".v-en")))

    # 上傳的字型：在這個瀏覽器的資料庫裡
    app.settings.update({"reader": {**reader, "uploadedFonts": [{"id": "f1", "name": "Mine"}], "savedThemes": [{"id": "a", "name": "甲", "values": {"grType": {**groups(0), "font": 3, "single_en": look("Mine", 120, 1.6)}}}]}})
    c.quiet = len(c.errs)
    card()
    ok("這個瀏覽器沒有那個字型：照樣能用，資料庫跟閱讀器的一樣", seen(".v-en")[1] == 19.2 and js("""() => new Promise((r) => { const o = indexedDB.open('cwfm-fonts', 1); o.onsuccess = () => { r([...o.result.objectStoreNames].join() + ' ' + o.result.transaction('fonts').objectStore('fonts').keyPath); o.result.close(); }; })""") == "fonts id")
    c.errs[:] = [e for e in c.errs if "找不到上傳的字型" not in e]
    js("""() => fetch('/web/fonts/TeXGyreSchola-Regular.woff2').then((r) => r.arrayBuffer()).then((data) => new Promise((done, bad) => { setTimeout(() => bad(new Error('存不進去')), 4000); const o = indexedDB.open('cwfm-fonts', 1); o.onsuccess = () => { const t = o.result.transaction('fonts', 'readwrite'); t.objectStore('fonts').put({ id: 'f1', data, format: 'woff2' }); t.oncomplete = () => { o.result.close(); done(); }; }; }))""")
    card()
    ok("上傳的字型也用得到", seen(".v-en")[0] == "Mine" and c.until("[...document.fonts].some((f) => /Mine/.test(f.family) && f.status === 'loaded')", 3))

    # 短文
    app.settings.update({"reader": reader, "review_type": {"zh": {"fontSize": 100}}})
    app.words.remove(next(w["id"] for w in app.words.all()))
    app.db.run("DELETE FROM click")
    app.db.run("DELETE FROM word")


def reading(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    text = lambda: js("document.querySelector('#app').innerText")
    title = lambda t, s=6: c.until(f"document.querySelector('.v-card h2, .v-card .gr-t-sec')?.textContent === {t!r}", s)
    marks = lambda: json.loads(app.db.one("SELECT marks FROM story ORDER BY id LIMIT 1")["marks"])
    due = lambda n: pg.locator(f".gr-due[data-w='{n}']").first
    rows = lambda: js("[...document.querySelectorAll('.v-list select')].map((s) => s.value)")
    c.ctl(delay=0.005, story={"forms": SURFACE})
    app.settings.update({"story_genres": ["facts"], "story_size": "short"})
    names = list(WORDS)[:9]
    for w in names:
        app.words.add({"word": SURFACE.get(w, w), "sentence": WORDS[w], "title": "Old Book", "chapter": "Chapter 1", "cfi": "x"})
    ids = {w["word"]: w["id"] for w in app.words.all()}
    c.ctl(delay=0.005, story_s=1.5, story={"forms": SURFACE})
    pg.goto(c.base + "/review")
    pg.get_by_role("button", name="短文", exact=True).click()
    ok("還沒寫：說會放進哪幾個字", title("寫一篇短文") and "把這 5 個字" in text() and "還有 9 個" in text(), text())
    ok("本機模型不寫費用", "token" not in text())
    ok("模型沒開：按不了、寫原因", js("[...document.querySelectorAll('#app .v-acts button')][0].getAttribute('aria-disabled')") == "true" and "模型還沒好" in text(), text())
    c.shot("1_offer")
    app.start_engine()
    ok("模型好了：自己變成可以按", c.until("[...document.querySelectorAll('#app .v-acts button')][0].getAttribute('aria-disabled') === 'false'", 8))
    until(lambda: app.words.idle_job("m") is None)
    pg.get_by_role("button", name="寫短文").click()
    ok("正在寫", title("正在寫短文", 1), text())
    c.shot("2_writing")
    ok("寫好了自己出現", c.until("!!document.querySelector('.v-text')", 9), text())
    until(lambda: app.db.one("SELECT translated FROM story WHERE id=1")["translated"])
    ok("畫底線的就是這五個字，清單也是", js("document.querySelectorAll('.gr-due').length") == 5 and len(rows()) == 5 and rows() == ["2"] * 5, (js("document.querySelectorAll('.gr-due').length"), rows()))
    ok("知識短文：註明不保證正確", "不保證正確" in text())
    ok("離開旁邊寫不會記錄", "離開\n不會記錄" in text().replace("\n\n", "\n"), text()[-80:])
    ok("短文：內容照閱讀的排版", js(LOOK, '.v-text') == ["TeX Gyre Schola", 19.2, 1.6, "start"] and js(LOOK, '.v-title')[:2] == ["TeX Gyre Schola", 24], (js(LOOK, '.v-text'), js(LOOK, '.v-title')))
    c.shot("3_story")
    before = js("[...document.querySelectorAll('.v-text p')].map((p) => p.innerText)")

    # 解釋卡片
    first = js("document.querySelector('.gr-due').textContent")
    due(0).click()
    card = pg.locator(".read-card").first
    card.wait_for()
    said = card.inner_text()
    ok("點底線的字：意思、書裡那一句、五個選項", all(x in said for x in ("Old Book", "忘了", "有點難", "記得", "已經會了", "移除", "1 天後再考")) and first in js("document.querySelector('.read-card mark').textContent"), said)
    ok("點開看過：放在有點難", c.until("document.querySelector('.v-list select').value === '1'", 2) and until(lambda: marks() == {"0": 1}, 2), (rows(), marks()))
    ok("看過的變淡，別的不變", js("[...document.querySelectorAll('.gr-due')].map((e) => 'done' in e.dataset)") == [True, False, False, False, False])
    ok("卡片不蓋住那一句", js("() => { const a = document.querySelector('.read-card').getBoundingClientRect(); return [...document.querySelector('.gr-due').closest('gr-s').getClientRects()].every((b) => b.bottom <= a.top + 1 || b.top >= a.bottom - 1); }"))
    c.shot("4_card")
    card.get_by_role("button", name="忘了").click()
    ok("選了：卡片關掉、清單跟著變、馬上記住", c.until("document.querySelector('.read-card').hidden && document.querySelector('.v-list select').value === '0'", 2) and until(lambda: marks() == {"0": 0}, 2), (rows(), marks()))
    c.rest(400)     # 太快會當成點兩下
    due(0).click()
    ok("再打開：停在剛才選的", card.locator("[aria-pressed=true]").inner_text() == "忘了")
    c.rest(400)
    pg.keyboard.press("Escape")
    ok("Esc 關掉，選的不變", js("document.querySelector('.read-card').hidden") and rows()[0] == "0")
    pg.locator(".v-list select").nth(1).select_option("known")
    ok("清單上直接改", until(lambda: marks() == {"0": 0, "1": "known"}, 2) and "data-done" in js("document.querySelector(\".gr-due[data-w='1']\").outerHTML"), marks())
    due(2).focus()
    pg.keyboard.press("Enter")
    ok("鍵盤也能打開，焦點在選項上", c.until("document.activeElement.textContent === '有點難'", 2), js("document.activeElement.outerHTML"))
    until(lambda: "2" in marks(), 2)
    pg.keyboard.press("Escape")
    ok("關掉後焦點回到那個字", js("document.activeElement.dataset.w") == "2")

    # 點兩下：整句
    due(3).dblclick(delay=60)
    ok("點兩下：整句的翻譯", c.until("/這是第/.test(document.querySelector('.read-card').innerText)", 4) and js("!!document.querySelector('gr-s.gr-mark')"), js("document.querySelector('.read-card').innerText"))
    c.rest(500)
    ok("點兩下不算看過那個字", "3" not in marks() and rows()[3] == "2", marks())
    c.shot("5_sentence")

    # 整篇翻譯
    n = len(js("[...document.querySelectorAll('.v-text p')].map((p) => p.innerText)"))
    zh = lambda: js("[...document.querySelectorAll('.v-turned')].map((p) => p.innerText)")
    want = ["".join(x["zh"] for x in p) for p in json.loads(app.db.one("SELECT paras FROM story WHERE id=1")["paras"])]
    ok("翻譯預設收著", zh() == [])
    pg.get_by_role("button", name="看翻譯").click()
    ok("看翻譯：每一段下面是那一段的翻譯", zh() == want and js("[...document.querySelectorAll('.v-text p')].every((p, i) => p.matches('.v-turned') === (i % 2 === 1))"), zh())
    ok("翻譯照中日韓那一組，加上複習自己調的大小", js(LOOK, '.v-turned') == ["霞鶩文楷", 16, 1.9, "start"], js(LOOK, '.v-turned'))
    c.shot("5_whole")
    due(3).click()
    c.rest(100)
    pg.keyboard.press("Escape")
    ok("翻譯開著，字照樣能點", rows()[3] == "2")
    pg.get_by_role("button", name="收起翻譯").click()
    ok("收起來", zh() == [] and n == len(want))
    app.db.run("UPDATE story SET translated=0, paras=replace(paras, '這是第', '') WHERE id=1")
    app.story._fails = 9
    pg.reload()
    c.until("!!document.querySelector('.v-text')", 5)
    pg.get_by_role("button", name="看翻譯").click()
    ok("還沒翻好：說正在翻，翻好自己出現", "正在翻譯" in text() and c.until("document.querySelectorAll('.v-turned').length > 0", 6) and zh() == want and "正在翻譯" not in text(), (zh(), text()))
    app.story._fails = 0
    pg.get_by_role("button", name="收起翻譯").click()

    # 其他的字
    spot = js("() => { const s = document.querySelector('.v-text gr-s').firstChild, r = document.createRange(), i = s.data.indexOf('street'); r.setStart(s, i); r.setEnd(s, i + 6); const b = r.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }")
    pg.mouse.click(*spot)
    ok("其他的字：照查字卡片，加入單詞本", c.until("/已加入單詞本/.test(document.querySelector('.read-card').innerText)", 5) and "street" in js("document.querySelector('.read-card .gr-head').textContent"), js("document.querySelector('.read-card').innerText"))
    ok("查的字標出來", js("document.querySelector('.v-text mark')?.textContent") == "street")
    c.shot("6_word")
    got = app.db.one("SELECT c.* , w.lang FROM click c JOIN word w ON w.id=c.word_id ORDER BY c.id DESC LIMIT 1")
    ok("出處寫短文的標題", got["title"].startswith("Test text: The Green Door") and got["chapter"] == "複習短文" and got["book_id"] is None and got["sentence"].endswith("the street."), got)
    pg.locator("h1").click()
    ok("點外面關掉，字恢復原狀", js("document.querySelector('.read-card').hidden && !document.querySelector('.v-text mark')") and js("[...document.querySelectorAll('.v-text p')].map((p) => p.innerText)") == before)
    app.words.remove(next(w["id"] for w in app.words.all() if w["word"] == "street"))

    # 拖曳選一段
    box = js("() => { const s = document.querySelector('.v-text gr-s').firstChild, r = document.createRange(), i = s.data.indexOf('green door'); r.setStart(s, i); r.setEnd(s, i + 10); const b = r.getBoundingClientRect(); return [b.left + 1, b.right - 1, b.y + b.height / 2]; }")
    pg.mouse.move(box[0], box[2])
    pg.mouse.down()
    pg.mouse.move(box[1], box[2], steps=5)
    pg.mouse.up()
    ok("拖曳選一段：查那一段", c.until("document.querySelector('.read-card .gr-head')?.textContent === 'green door'", 3), js("document.querySelector('.read-card').innerText"))
    y = js("[document.querySelector('.read-card').getBoundingClientRect().top, scrollY]")
    pg.set_viewport_size({"width": 1100, "height": 780})
    c.rest(100)
    due(0).click()
    a = js("[document.querySelector('.read-card').getBoundingClientRect().top - document.querySelector('.gr-due').getBoundingClientRect().top, scrollY]")
    js("scrollBy(0, 40)")
    c.until(f"Math.abs(document.querySelector('.read-card').getBoundingClientRect().top - document.querySelector('.gr-due').getBoundingClientRect().top - ({a[0]})) < 1.5", 4)   # 機器忙的時候 WebKit 晚一點才發捲動事件
    b = js("[document.querySelector('.read-card').getBoundingClientRect().top - document.querySelector('.gr-due').getBoundingClientRect().top, scrollY]")
    ok("捲動時卡片跟著那個字", b[1] > a[1] and abs(a[0] - b[0]) < 1.5, (y, a, b))
    pg.keyboard.press("Escape")
    pg.set_viewport_size({"width": 1100, "height": 800})

    # 離開再回來
    pg.get_by_role("button", name="離開").click()
    c.until("location.pathname === '/'", 4)
    ok("離開：什麼都沒記", not app.db.one("SELECT 1 FROM review_log") and not app.db.one("SELECT 1 FROM review"))
    pg.goto(c.base + "/review")
    ok("回來：記得在短文、同一篇、選過的都在", c.until("!!document.querySelector('.v-text')", 5) and rows() == ["0", "known", "1", "2", "2"] and app.settings.get("review_way") == "story", rows())

    # 換到單字卡再回來
    pg.get_by_role("button", name="認字").click()
    ok("換到認字：照常一張一張", c.until("!!document.querySelector('.v-word')", 4) and not js("!!document.querySelector('.v-text')"), text())
    pg.get_by_role("button", name="短文", exact=True).click()
    c.until("!!document.querySelector('.v-text')", 5)

    # 設定還沒讀到就按
    app.settings.update({"review_way": "read"})
    js("sessionStorage.setItem('slow', 1)")
    pg.add_init_script("if (sessionStorage.getItem('slow')) { sessionStorage.removeItem('slow'); const real = fetch; window.fetch = async (u, o) => { const r = await real(u, o); if (u === '/api/settings' && o.method === 'GET') await new Promise((d) => setTimeout(d, 800)); return r; }; }")
    pg.reload()
    pg.get_by_role("button", name="短文", exact=True).click()
    c.rest(1200)
    ok("剛打開就按〔短文〕：不會跳回認字", js("!!document.querySelector('.v-text') && document.querySelector('.gr-seg [aria-pressed=true]').textContent === '短文'"), text())

    # 完成
    until(lambda: app.db.one("SELECT count(*) n FROM story WHERE translated=1")["n"] == 2)
    pg.locator(".v-list select").nth(4).select_option("remove")
    pg.get_by_role("button", name="完成").click()
    ok("完成：寫每種幾個、還剩幾個", title("讀完了") and "忘了 1 個、有點難 1 個、記得 1 個、已經會了 1 個、移除 1 個" in text() and "還有 5 個字要複習" in text(), text())
    ok("真的記錄了", app.db.one("SELECT count(*) n FROM review_log WHERE way='story'")["n"] == 3 and app.db.one("SELECT count(*) n FROM word WHERE removed_at IS NOT NULL")["n"] == 2)
    c.shot("7_done")
    pg.get_by_role("button", name="復原").click()
    ok("復原：回到那一篇，選過的都在", c.until("!!document.querySelector('.v-text')", 4) and rows() == ["0", "known", "1", "2", "remove"] and not app.db.one("SELECT 1 FROM review_log"), rows())
    pg.locator(".v-list select").nth(4).select_option("2")
    pg.get_by_role("button", name="完成").click()
    title("讀完了")
    was = js("document.querySelector('.v-card').innerText")
    pg.get_by_role("button", name="下一篇").click()
    ok("下一篇：先寫好的那一篇", c.until("document.querySelectorAll('.gr-due').length === 4", 5), (was, text()))
    second = js("document.querySelector('.v-card h2').textContent")
    app.story._fails = 9     # 閒著的先不要寫
    pg.get_by_role("button", name="換一篇").click()
    ok("換一篇：本機模型馬上寫新的", c.until(f"document.querySelector('.v-text') && document.querySelector('.v-card h2').textContent !== {second!r}", 9) or app.db.one("SELECT count(*) n FROM story")["n"] == 3, text())
    pg.locator(".gr-toast").get_by_role("button", name="復原").click()
    ok("換錯了可以復原", c.until(f"document.querySelector('.v-card h2')?.textContent === {second!r}", 5) and app.db.one("SELECT gone_at FROM story WHERE id=2")["gone_at"] is None, text())

    # 手機、深色
    pg.set_viewport_size({"width": 390, "height": 800})
    c.rest(200)
    ok("手機寬度不會左右捲", js("document.documentElement.scrollWidth <= innerWidth"), js("document.documentElement.scrollWidth"))
    due(0).click()
    c.rest(200)
    c.shot("8_phone")
    pg.keyboard.press("Escape")
    pg.set_viewport_size({"width": 1100, "height": 800})
    js("localStorage.setItem('gr-scheme', 'dark')")
    pg.reload()
    c.until("!!document.querySelector('.v-text')", 5)
    due(1).click()
    c.rest(400)
    ok("深色：卡片也是深的", max(int(x) for x in re.findall(r"\d+", js("getComputedStyle(document.querySelector('.read-card')).backgroundColor"))[:3]) < 80)
    c.shot("9_dark")
    pg.keyboard.press("Escape")
    js("localStorage.removeItem('gr-scheme')")

    # 別的地方讀完了
    app.story.finish(2, {})
    pg.get_by_role("button", name="完成").click()
    ok("別的地方讀完了：說清楚，換成現在的樣子", c.until("/已經不在了/.test(document.querySelector('.gr-toast').innerText)", 3) and c.until(f"document.querySelector('.v-card h2')?.textContent !== {second!r}", 3), text())
    c.errs[:] = [e for e in c.errs if "/api/story/2/done" not in e]
    for r in app.db.all("SELECT id FROM story WHERE done_at IS NULL AND gone_at IS NULL"):
        app.story.finish(r["id"], {})
    for i in ids.values():
        app.review.know([i], True)
    pg.reload()
    ok("都複習過了：跟單字卡一樣說", title("都複習過了"), text())


def options(c):
    """〔短文設定〕：長度、類型、先寫好。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    said = lambda: js("document.querySelector('dialog').innerText")
    app.settings.update({"story_genres": [], "story_size": "medium", "story_ahead": True, "review_way": "read"})
    pg.reload()
    c.until("document.querySelector('.gr-seg [aria-pressed=true]')?.textContent === '認字'", 5)
    ok("〔短文設定〕只在短文出現", js("[...document.querySelectorAll('.v-plan,.v-listed')].map((b) => [b.textContent, b.hidden])") == [["短文設定", True], ["單字表", False]], js("[...document.querySelectorAll('.v-plan,.v-listed')].map((b) => [b.textContent, b.hidden])"))
    pg.get_by_role("button", name="短文", exact=True).click()
    pg.get_by_role("button", name="短文設定").click()
    box = pg.locator("dialog")
    box.wait_for()
    ok("打開：中等、沒選類型、先寫好開著，寫清楚各是什麼意思", all(x in said() for x in ("大約 350 字，最多放 12 個", "只剩 4 個字以下", "最久沒寫的三種", "連續 14 天沒讀")) and "token" not in said() and box.get_by_role("switch").get_attribute("aria-checked") == "true" and js("document.querySelectorAll('dialog .gr-picks [aria-pressed=true]').length") == 0, said())
    c.shot("12_options")
    box.get_by_role("button", name="長", exact=True).click()
    ok("換長度：說明跟著變，存起來", c.until("/大約 700 字，最多放 16 個/.test(document.querySelector('dialog').innerText)", 3) and app.settings.get("story_size") == "long", said())
    box.get_by_role("button", name="奇幻").click()
    ok("選一種", c.until("/每一篇都寫這一種/.test(document.querySelector('dialog').innerText)", 3) and until(lambda: app.settings.get("story_genres") == ["fantasy"], 3), app.settings.get("story_genres"))
    box.get_by_role("button", name="歷史").click()
    ok("選兩種", c.until("/從選的裡面/.test(document.querySelector('dialog').innerText)", 3) and until(lambda: app.settings.get("story_genres") == ["fantasy", "history"], 3), app.settings.get("story_genres"))
    box.get_by_role("switch", name="先寫好").click()
    ok("關掉先寫好", until(lambda: app.settings.get("story_ahead") is False, 3))
    pg.keyboard.press("Escape")
    pg.get_by_role("button", name="短文設定").click()
    box.wait_for()
    ok("再打開：都記得", js("[...document.querySelectorAll('dialog [aria-pressed=true]')].map((b) => b.textContent)") == ["長", "奇幻", "歷史"] and box.get_by_role("switch").get_attribute("aria-checked") == "false")
    pg.set_viewport_size({"width": 390, "height": 800})
    c.rest(200)
    c.shot("12_options_phone")
    pg.set_viewport_size({"width": 1100, "height": 800})
    pg.keyboard.press("Escape")
    app.settings.update({"story_genres": [], "story_size": "short", "story_ahead": True})


def dividing(c):
    """新的、快忘的寫進短文；很熟的用單字卡。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    text = lambda: js("document.querySelector('#app').innerText")
    words(app, "castle ladder feather valley")
    ids = {w["word"]: w["id"] for w in app.words.all()}
    for w, late in (("ladder", 1), ("feather", 40)):
        app.review._put(ids[w], 30, time.time() - late * 86400, 5, 0, time.time() - 99 * 86400)
    app.settings.update({"story_genres": ["mystery"]})
    until(lambda: app.words.idle_job("m") is None)
    pg.reload()
    ok("很熟的不寫進短文、說一聲；過期太久的照樣寫", c.until("/把這 3 個字/.test(document.body.innerText) && /另外 1 個很熟的/.test(document.body.innerText)", 5) and "ladder" not in text() and "feather" in text(), text())
    c.shot("7_divided")
    pg.get_by_role("button", name="寫短文").click()
    c.until("!!document.querySelector('.v-text')", 9)
    app.review.grade(ids["valley"], 2, "read")
    pg.get_by_role("button", name="完成").click()
    pg.get_by_role("button", name="看單字卡").click()
    ok("短文讀完：剩下很熟的，直接換成單字卡", c.until("document.querySelector('.v-word')?.innerText.includes('ladder')", 5) and js("document.querySelector('.gr-seg [aria-pressed=true]').textContent") == "短文" and "還有 1 個" in text(), text())
    pg.keyboard.press("Space")
    pg.keyboard.press("3")
    ok("考完了：記成單字卡，都複習完", c.until("/複習完了/.test(document.body.innerText)", 5) and app.db.one("SELECT way FROM review_log WHERE word_id=? ORDER BY id DESC", (ids["ladder"],))["way"] == "read", text())
    c.shot("7_all_done")
    app.review._put(ids["ladder"], 30, time.time() - 86400, 5, 0, 1)
    app.db.run("DELETE FROM review_log WHERE word_id=?", (ids["ladder"],))
    pg.reload()
    ok("只剩很熟的：說用單字卡", c.until("/剩下的用單字卡/.test(document.body.innerText)", 5) and "看一眼就好" in text(), text())
    c.shot("7_cards")
    app.review.know([ids["ladder"]], True)
    # 每天總共幾個：做完了可以多學
    app.settings.update({"review_day": 5})     # 今天已經答了不只 5 個
    words(app, "meadow")
    pg.reload()
    ok("今天的份做完：說還有幾個、可以多學", c.until("/還有 1 個字沒開始學/.test(document.body.innerText)", 5), text())
    c.shot("7_more")
    pg.get_by_role("button", name="今天多學").click()
    ok("今天多學：放進短文", c.until("/把這 1 個字/.test(document.body.innerText)", 5) and "meadow" in text(), text())
    app.settings.reset(["review_day", "review_more"])
    app.review.know([ids["feather"], app.words.all()[0]["id"]], True)
    app.words.remove(*(w["id"] for w in app.words.all()))
    app.db.run("DELETE FROM click")
    app.db.run("DELETE FROM word")


def paying(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    api = Api()
    api.rules = {"story": {"forms": SURFACE}}
    text = lambda: js("document.querySelector('#app').innerText")
    app.use_source(app.sources.save({"name": "Some API", "url": api.url, "model": "small-1", "price_in": 1, "price_out": 2, "currency": "USD", "cap": None, "key": KEY}))
    until(lambda: app.rewriter.source.ready and app.rewriter.engine.outside)
    words(app, "castle ladder feather")
    n = len(api.posts())
    pg.reload()
    ok("外部 API：先寫估計費用、送到哪裡", c.until("/一篇約 [\\d,]+ token，US\\$0\\.00\\d+，會送到「Some API」/.test(document.body.innerText)", 5), text())
    c.shot("10_price")
    c.rest(500)
    ok("外部 API：沒按就不送", len(api.posts()) == n)
    pg.get_by_role("button", name="寫短文").click()
    ok("按了才寫", c.until("!!document.querySelector('.v-text')", 8), text())
    until(lambda: app.db.one("SELECT translated FROM story ORDER BY id DESC")["translated"])
    n = len(api.posts())
    pg.get_by_role("button", name="換一篇").click()
    ok("外部 API 換一篇：回到費用，不會自己寫", c.until("/會送到/.test(document.body.innerText)", 4) and not c.rest(500) and len(api.posts()) == n, text())
    # 先寫好：看得到費用，打開之後不再問
    pg.get_by_role("button", name="短文設定").click()
    box = pg.locator("dialog")
    box.wait_for()
    said = lambda: js("document.querySelector('dialog').innerText")
    ok("先寫好：外部 API 預設關著，寫一篇多少、一天幾篇、合計", box.get_by_role("switch").get_attribute("aria-checked") == "false" and re.search(r"「Some API」[^]*一篇約 [\d,]+ token，US\$0\.00\d+；一天最多 5 篇，約 [\d.,]+ ?萬? token，US\$0\.0\d+".replace("[^]", "[\\s\\S]"), said()), said())
    c.shot("13_ahead_price")
    was = said()
    box.get_by_role("button", name="長", exact=True).click()
    ok("換長度：費用跟著換", c.until(f"document.querySelector('dialog').innerText !== {was!r}", 3) and "一天最多 3 篇" in said(), said())
    box.get_by_role("button", name="短", exact=True).click()
    box.get_by_role("switch", name="先寫好").click()
    ok("打開：馬上開始寫，關掉對話框就看得到", until(lambda: len(app.settings.get("story_paid")) == 1, 3))
    pg.keyboard.press("Escape")
    ok("寫好了自己出現，沒有再問", c.until("!!document.querySelector('.v-text')", 8), text())
    until(lambda: not app.story._now and not app.story._turning, 5)
    title = js("document.querySelector('.v-card h2').textContent")
    pg.get_by_role("button", name="換一篇").click()
    ok("打開之後換一篇：直接寫新的，不用再按", c.until("!!document.querySelector('.v-text') && app.innerText", 9) and until(lambda: app.db.one("SELECT count(*) n FROM story WHERE done_at IS NULL AND gone_at IS NULL")["n"] >= 1, 5), text())
    api.close()


def prompt(c):
    js, ok, pg = c.js, c.ok, c.pg
    pg.goto(c.base + "/#set=model")
    pg.get_by_role("button", name="編輯提示詞").click()
    pg.locator("#q-kind").select_option("STORY")
    said = pg.locator(".q-edit").inner_text()
    ok("提示詞：叫複習短文，沒有拿一段試試", js("document.querySelector('#q-kind').selectedOptions[0].textContent") == "複習短文" and "拿一段試試" not in said and "寫成一篇短文" in said and "找出標題" in said, said)
    c.shot("11_prompt")
    pg.locator("#q-text").fill("Write something short.")
    pg.get_by_role("button", name="儲存").click()
    ok("改了存得起來", c.until("/存好了/.test(document.querySelector('.q-edit').innerText)", 4), pg.locator(".q-edit").inner_text())
    pg.locator("#q-kind").select_option("B1")
    ok("換回別種：可以試", "拿一段試試" in pg.locator(".q-edit").inner_text())


def tongues(tmp):
    """短文裡查字：沒有書號，照短文的語言。"""
    app, server = make(tmp, {})
    c = Client(server)
    app.words.add({"word": "chat", "lang": "fr", "sentence": "Le chat dort.", "title": "T", "cfi": ""})
    ok = app.words.all()[0]
    check("短文裡加入的字：照短文的語言", ok["lang"] == "fr" and app.db.one("SELECT key FROM word")["key"] == "fr:chat", ok)
    check("查詞典照語言：法文的 chat 不是英文的 chat", not c("GET", "/api/dict?w=chat&lang=fr")[1]["entries"] and c("GET", "/api/dict?w=chat")[1]["entries"] and c("GET", "/api/dict?w=chat&lang=en")[1]["entries"])
    app.start_engine()
    until(lambda: app.engine.ready)
    until(lambda: app.words.idle_job("m") is None)
    c("POST", "/api/ask/sense", {"word": "port", "sentence": "Le port est grand.", "lang": "fr"})
    c("POST", "/api/ask/sentence", {"text": "Le port est petit.", "lang": "fr"})
    got = app.db.all("SELECT kind, lang FROM answer WHERE lang='fr'")
    check("問模型：當成法文問、存成法文的", {r["kind"] for r in got} == {"sense", "zh"} and not app.db.one("SELECT 1 FROM answer WHERE lang='en'"), got)
    check("lang 亂給不會壞", c("POST", "/api/ask/sentence", {"text": "Hello there.", "lang": ["x"]})[0] == 200 and c("GET", "/api/dict?w=cat&lang=zz")[0] == 200)
    server.shutdown()
    app.close()


# ---- 反證 ----
MUTANTS = [
    ("story.py", "FEW = 4  ", "FEW = 4   ", None),
    ("db.py", "    # 14：複習短文", "    'DELETE FROM click WHERE id=2;' +\n    # 14：複習短文", "升級舊資料：原本每張表"),
    ("story.py", 'and not re.search(r"[.!?,;:]", text[part[0][0]:part[-1][1]])', "", "片語不跨句子"),
    ("story.py", "                if self.dict:\n                    continue\n", "", "模型亂標的不算"),
    ("story.py", "return -(-n // -(-n // most)) if n else 0", "return min(n, most)", "分篇平均"),
    ("story.py", 'if self._missed.get(w["id"], 0) < MISSES_MAX', 'if not self._missed.get(w["id"], 0)', "漏寫的那個進下一篇"),
    ("story.py", ' if w["id"] not in taken]', "]", "兩篇的字不重複"),
    ("story.py", '{**b, "w": place[b["w"]]}', "b", "編號對得上"),
    ("story.py", 'for s in self.unread(kind, lang, now):', 'if any(s["read_at"] is None for s in self.unread(kind, lang, now)):\n            return None\n        for s in self.unread(kind, lang, now):', "今天的全部先寫好"),
    ("story.py", 'len(left) - len(taken - {w["id"] for w in pool})', "len(left)", "後來收藏的字不會多寫"),
    ("story.py", "how, i = marks.get(str(n), GOOD)", "how, i = marks.get(str(n), 1)", "沒點過的當記得"),
    ("story.py", "for n in alive:\n                how", "for n in range(len(story['words'])):\n                how", "只記還要複習的"),
    ("story.py", "* 2 >= len(s[\"words\"])", "* 2 >= 0", "大半的字都考過了"),
    ("story.py", 'range(1 if self.rewriter.costs() else 2)', "range(2)", "不自己重寫一次"),
    ("rewrite.py", 'or slot == "story"', "", "正在改寫眼前這一頁"),
    ("story.py", "not source.ready or not self.ahead()", "not source.ready", "外部 API 不會自己先寫"),
    ("engine.py", '(note or {}).get("temperature", 0.3)', "0.3", "溫度"),
    ("story.py", "self.words.keep(sents, out, model", "0 and self.words.keep(sents, out, model", "直接拿翻好的"),
    ("story.py", 'if not c["quick"]])', "])", "很熟的不寫進短文"),
    ("story.py", 'return "short" if count <= FEW else', "return", "剩 4 個字以下"),
    ("story.py", 'NO_KIND = 0.5 ', "NO_KIND = 0.0 ", "看不出是哪一種"),
    ("story.py", "key=lambda g: (last.get(g, 0), random.random())", "key=lambda g: random.random()", "剛寫過的類型不會馬上再給"),
    ("story.py", 'self.pick(kind, lang, now) if self.ahead() else None', "self.pick(kind, lang, now)", "關掉〔先寫好〕"),
    ("story.py", "self._fails += ahead", "self._fails += 0", "連續兩次就停"),
    ("story.py", "return str(source.id) in self.settings.get(\"story_paid\")", "return bool(self.settings.get(\"story_paid\"))", "換成另一組 API"),
    ("story.py", 'slot = f"story-{threading.get_ident()}" if self.rewriter.pays() else "story"', 'slot = "card"', "不會害它重送"),
    ("story.py", "> QUIET_DAYS * DAY_S:", "> 99 * QUIET_DAYS * DAY_S:", "14 天沒讀"),
    ("server.py", "            return self.story.ahead_outside(people)\n", "            return self.words.idle_job(engine.model, people) or self.story.ahead_outside(people)\n", "單詞本的中文不會跟著花錢"),
    ("story.py", "for log in reversed(did[\"logs\"]):", "for log in []:", "整批收回"),
]


PAGE_MUTANTS = [
    ("web/story.js", "const HARD = 1, GOOD = 2;", "const HARD = 1, GOOD = 2; // 沒有改壞", None),
    ("web/letters.js", "short >= 600 ? 180", "short >= 600 ? 170", "沒調過：平板"),
    ("web/letters.js", "Math.min(short - 240, 760), 23)", "Math.min(short - 240, 760), 21)", "沒調過：電腦"),
    ("web/letters.js", "sized(short - 32, 16)", "sized(short - 32, 14)", "沒調過：手機"),
    ("web/letters.js", "mode === 'compare' && innerWidth", "false && innerWidth", "平常用對照"),
    ("web/letters.js", "find(all.bookSettings?.[last]?.profile) ??", "", "用別的設定檔"),
    ("web/letters.js", "const own = { ...this.own[this.at], [key]: value };", "const own = { ...this.look(this.at), [key]: value };", "只記改過的"),
    ("web/letters.js", "if (value === this.reading[this.at][key]) delete own[key];", "", "調回一樣的"),
    ("web/letters.js", "() => { this.own = {}; this.fill();", "() => { delete this.own[this.at]; this.fill();", "兩種文字都回去"),
    ("web/reader/fonts.js", "createObjectStore('fonts', { keyPath: 'id' })", "createObjectStore('fonts')", "資料庫跟閱讀器的一樣"),
    ("web/letters.js", "this.faces.textContent = css;", "{}", "字型真的拿到了"),
    ("web/review.js", "got && letters.use(got.values, got.last)", "got", "切回來就跟著"),
    ("web/story.js", "zh = worded(el('p', 'v-turned',", "zh = ((x) => x)(el('p', 'v-turned',", "翻譯照中日韓那一組"),
    ("web/story.js", "if (card.now === mine) this.mark(n, HARD); }, DOUBLE_MS);", "}, DOUBLE_MS);", "點開看過"),
    ("web/story.js", "this.mark(n, HARD); }, DOUBLE_MS);", "this.mark(n, HARD); }, 0);", "點兩下不算"),
    ("web/story.js", "this.save({ marks: this.marks });", "", "馬上記住"),
    ("web/story.js", "this.marks = { ...story.marks };", "this.marks = {};", "選過的都在"),
    ("web/story.js", "this.spot.side.y -= dy;", "{}", "捲動時卡片"),
    ("web/review.js", "if (!chosen) way", "way", "剛打開就按"),
    ("web/story.js", "m.replaceWith(...m.childNodes);", "", "字恢復原狀"),
    ("web/story.js", "&& !got.outside &&", "&&", "不會自己寫"),
    ("web/story.js", "get chapter() { return tr`複習短文`; }", "get chapter() { return ''; }", "出處寫短文"),
    ("web/story.js", "back.focus({ preventScroll: true })", "{}", "焦點回到那個字"),
    ("web/story.js", "if (e.code === 'bad_story') this.look();", "", "別的地方讀完了"),
    ("web/story.js", "n.classList.remove('gr');", "{}", "卡片也是深的"),
    ("web/story.js", "['story', 'hello'].includes(e.type)) this.fresh();", "false) this.fresh();", "翻好自己出現"),
    ("web/story.js", "long.textContent = tr", "long.textContent ||= tr", "換長度：說明跟著變"),
    ("web/review.js", "plan.hidden = way !== 'story';", "", "只在短文出現"),
    ("web/prompts.js", "sec.hidden = k === 'STORY' || k === 'WHY';", "", "沒有拿一段試試"),
    ("web/review.js", "live((e) => story.heard(e),", "live(() => {},", "自己變成可以按"),
]


def page_mutants():
    missed, only = [], [x for x in os.environ.get("ONLY", "").split("|") if x]
    for m in caught.left(PAGE_MUTANTS, part=" 頁面"):
        if only and not any(x in (m[3] or "") for x in only):
            continue
        BAD.clear()
        page_run(tf.ENGINES[0], m)
        hit = any(m[3] in b for b in BAD) if m[3] else not BAD
        caught.mark(m, hit)
        print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
        if not hit:
            missed.append(m[3])
    BAD[:] = missed


def page_run(name, mutant=None):
    from playwright.sync_api import sync_playwright
    begin = time.time()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t, sync_playwright() as pw:
        try:
            pages(pw, name, pathlib.Path(t), mutant)
        except Exception as e:  # noqa: BLE001
            check(f"{name} 測試中斷", False, str(e))
    print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)


def mutants():
    missed, only = [], [x for x in os.environ.get("ONLY", "").split("|") if x]
    for file, old, new, want in caught.left(MUTANTS):
        if only and not any(x in (want or "") for x in only):
            continue
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            for d in ("graded_reader", "tests", "packs", "levels", "ui", "web", "build", "model-test"):
                shutil.copytree(ROOT / d, t / d, ignore=shutil.ignore_patterns("__pycache__", "fonts", "*.exe"))
            f = t / "graded_reader" / file
            code = f.read_text(encoding="utf-8")
            assert code.count(old) == 1, (file, old, code.count(old))
            f.write_text(code.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(t / "tests/test_story.py"), "--no-pages"], capture_output=True, text=True, encoding="utf-8", cwd=t, timeout=200)
            fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
            hit = any(want in x for x in fails) if want else not fails and "全部通過" in r.stdout
            caught.mark((file, old, new, want), hit)
            print("反證", "抓到" if hit else "沒抓到", want or "（沒有改壞）", "" if hit else (fails[:3] or r.stderr[-600:]), flush=True)
            if not hit:
                missed.append(want)
    BAD[:] = missed


if __name__ == "__main__":
    if tf.SHOTS:
        tf.SHOTS.mkdir(parents=True, exist_ok=True)
    for part in () if "--pages" in sys.argv else (upgrade, backend, sizes, outside, paid, tongues):
        with tempfile.TemporaryDirectory() as t:
            try:
                part(pathlib.Path(t))
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{part.__name__} 測試中斷", False, str(e))
    if "--no-pages" not in sys.argv:
        for engine in tf.ENGINES:
            page_run(engine)
    if "--mutants" in sys.argv and not BAD:
        page_mutants() if "--pages" in sys.argv else mutants()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
