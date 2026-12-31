"""單字複習、單詞本的選取與篩選。python3 tests/test_review.py [引擎…] [--shots 資料夾] [--mutants]（ONLY="程式片段"）。"""
import os
import pathlib
import sys
import tempfile
import time

import caught
from playwright.sync_api import sync_playwright

from test_flow import BAD, ENGINES, IPA, SHOTS, Case, check, fx
from graded_reader import review as rv
from graded_reader import wordlist as wl
from graded_reader.db import Database
from graded_reader.packs import PAIR, Packs
from graded_reader.review import DAY_S, FORGOT, GOOD, HARD, day_start, left, step

T0 = time.mktime((2026, 12, 23, 22, 0, 0, 0, 0, -1))  # 晚上 10 點


class Settings(dict):
    pass


def engine(tmp):
    """排程本身：假的時間，不開頁面。"""
    from graded_reader.words import Words
    db = Database(tmp / "e.db")
    hub = type("H", (), {"send": lambda *a, **k: None})()
    words = Words(db, None, hub, None, Packs(type("P", (), {"get": lambda s, k: None})(), tmp / "none"))
    words.pair_of = lambda book: PAIR
    s = Settings(review_day=3, review_more={})
    s.update = lambda d: dict.update(s, d)
    r = words.review = rv.Review(db, s, words)
    ids = [words.add({"word": w, "sentence": f"I like {w} a lot.", "title": "B", "cfi": "x"})["id"] for w in ("one", "two", "three", "four", "five")]
    for _ in range(2):
        words.add({"word": "four", "sentence": "Then four came.", "title": "B", "cfi": "x"})
    q = r.queue(now=T0)
    check("新字：點最多次的先、每天有上限", [c["word"] for c in q["cards"]] == ["four", "five", "three"] and q["waiting"] == 2 and r.counts(T0) == {"due": 0, "new": 3}, q)
    check("第一次：10 分鐘、1 天、2 天", q["cards"][0]["next"] == [0, 1, 2], q["cards"][0]["next"])
    a, b, c = (x["id"] for x in q["cards"])
    r.grade(a, GOOD, "read", T0)
    r.grade(b, HARD, "read", T0)
    got = r.grade(c, FORGOT, "read", T0)
    check("忘了：10 分鐘後", got["card"]["due"] == T0 + 600 and got["card"]["next"][0] == 0)
    q = r.queue(now=T0 + 5)
    check("今天的新字學完了，剩忘了的那個", [x["id"] for x in q["cards"]] == [c] and q["waiting"] == 2, [x["word"] for x in q["cards"]])
    r.more(1, T0 + 5)
    check("今天多學：再多給幾個", len(r.queue(now=T0 + 5)["cards"]) == 2)
    early = T0 + 9 * 3600  # 隔天早上 7 點
    check("隔天早上就到期（凌晨 4 點換日）", b in [x["id"] for x in r.queue(now=early)["cards"]] and a not in [x["id"] for x in r.queue(now=early)["cards"]])
    n = r.counts(early)
    check("隔天又有位子：到期的先，多學的只算昨天那天", n == {"due": 2, "new": 1}, n)
    s["review_day"] = 1
    q = r.queue(now=early)
    check("位子不夠：只給最早到期的，其他說排到明天", [x["id"] for x in q["cards"]] == [c] and q["over"] == 1 and q["waiting"] == 2, q)
    s["review_day"] = 3
    check("凌晨兩點還算同一天", day_start(T0 + 4 * 3600) == day_start(T0) and day_start(T0 + 7 * 3600) == day_start(T0) + DAY_S)
    now, gaps = T0, []
    for _ in range(9):
        card = r._one(a)
        now = max(card["due"], now) + 3600
        out = r.grade(a, GOOD, "type", now)["card"]
        check(f"按鈕上寫的就是實際隔的（{card['next'][2]} 天）", out["days"] == card["next"][2] and out["due"] == day_start(now) + out["days"] * DAY_S)
        gaps.append(out["days"])
    check("記得：越隔越久，最多 365 天", gaps == sorted(gaps) and gaps[0] in (4, 5) and gaps[-1] == 365, gaps)
    check("有點難比記得短、比忘了長", all(0 < step(d, 3, 7, HARD) <= step(d, 3, 7, GOOD) for d in range(300)))
    # 收回
    before = r._state(a)
    log = r.grade(a, FORGOT, "read", now)["log"]
    check("忘了就從頭來", r._state(a)["days"] == 0)
    check("收回上一題：完全回到原樣", r.undo(log)["id"] == a and r._state(a) == before and r.undo(log) is None)
    log = r.grade(ids[0], GOOD, "read", now)["log"]
    r.undo(log)
    check("收回第一次作答：又是新字", r._state(ids[0]) is None and r._one(ids[0])["new"])
    # 讀書時又查
    words.add({"word": "one", "sentence": "x one", "title": "B", "cfi": "x"})
    check("還沒開始複習的字，再查也不動", r._state(ids[0]) is None)
    r.met(a, now + 10)
    check("剛答完又點到，不算忘了", r._state(a)["days"] == 365)
    r.met(a, now + 9999)
    check("讀書時又查了：馬上排回來", r._state(a)["days"] == 0 and a in [x["id"] for x in r.queue(now=now + 9999)["cards"]])
    # 已經會了
    r.know([a, ids[0]], True)
    ok = not {a, ids[0]} & {x["id"] for x in r.queue(now=now + 9999)["cards"]}
    check("已經會了：不再考", ok and r.states(now)[a]["state"] == "known")
    r.know([a, ids[0]], False)
    check("還要複習：回到原本的進度", r._state(a)["seen"] and r._state(ids[0]) is None, r._state(a))
    r.know([a], True)
    r.met(a, now + 99999)
    check("說會了、讀書時又查：排回來", r.states(now + 99999)[a]["state"] == "due")
    words.remove(a)
    check("移除的不考、答了也不算", a not in [x["id"] for x in r.queue(now=now + 99999)["cards"]] and r.grade(a, GOOD, "read") is None)
    words.restore(a)
    check("復原後進度還在", r._state(a) is not None)
    words.remove(a)
    words._purge(time.time() + 29 * DAY_S)
    check("回收桶放 30 天：第 29 天還在", [w["word"] for w in words.removed()] == ["four"] and 29.9 < (words.removed()[0]["until"] - time.time()) / DAY_S <= 30, words.removed())
    words._purge(time.time() + 31 * DAY_S)
    check("真的刪掉時紀錄一起刪", not db.one("SELECT 1 FROM review WHERE word_id=?", (a,)) and not db.one("SELECT 1 FROM review_log WHERE word_id=?", (a,)))
    # 熟練程度：新字剛好 5 次，每記得一次少一次
    bad = []
    for i in range(1, 400):
        d, says = 0, []
        for n in range(6):
            says.append(left(d, n, i))
            d = step(d, n, i, GOOD)
        if says != [5, 4, 3, 2, 1, 0]:
            bad.append((i, says))
    check("熟練程度：連續記得 5 次就熟，每次少一", not bad, bad[:3])
    check("忘了就回到還要 5 次", left(0, 9, 7) == 5)
    words.remove(ids[2])
    words.purge(ids[2], ids[4])
    check("永久刪除只刪回收桶裡的", not words.restore(ids[2]) and db.one("SELECT 1 FROM word WHERE id=?", (ids[4],)))
    words.add({"word": "two", "sentence": "Another two here.", "title": "B", "cfi": "x"})
    cs = [r.card(r._rows("w.id=?", (ids[1],))[0] | {"seen": n})["seen"]["shown"] for n in range(2)]
    check("例句每次換一句", len(set(cs)) == 2, cs)
    db.close()


def daily(tmp):
    """一天總共幾個字、兩邊輪流放新字、很熟的字。"""
    from graded_reader.words import Words
    db = Database(tmp / "d.db")
    words = Words(db, None, type("H", (), {"send": lambda *a, **k: None})(), None, Packs(type("P", (), {"get": lambda s, k: None})(), tmp / "none"))
    words.pair_of = lambda book: PAIR
    s = Settings(review_day=6, review_more={})
    s.update = lambda d: dict.update(s, d)
    r = words.review = rv.Review(db, s, words)
    def listed(lid, *names, **kw):
        db.run("INSERT INTO wordlist(id,at,name,kind,lang,paused_at) VALUES(?,1,'L','mine','en',?)", (lid, kw.get("paused")))
        for n, w in enumerate(names):
            db.run("INSERT OR IGNORE INTO word(key,word,ipa,zh,added_at) VALUES(?,?,'','',1)", (w, w))
            db.run("INSERT INTO wordlist_word VALUES(?,?,?,'')", (lid, db.one("SELECT id FROM word WHERE key=?", (w,))["id"], n))
    for w in ("b1", "b2"):
        words.add({"word": w, "sentence": f"I like {w}.", "title": "B", "cfi": "x"})
    listed(1, "x1", "x2", "b1", "x3", "x4", "x5")
    listed(2, "x2", "y1")
    listed(3, "z1", paused=5)
    names = lambda now=T0: [c["word"] for c in r.queue(now=now)["cards"]]
    q = r.queue(now=T0)
    check("新字兩邊輪流放，一邊沒有了都給另一邊", names() == ["b2", "x1", "b1", "x2", "x3", "x4"], names())
    check("還沒學的：重複的只算一次，暫停的表不算", q["waiting"] == 2, q["waiting"])
    ids = {w["word"]: w["id"] for w in db.all("SELECT id, word FROM word")}
    r.grade(ids["b2"], GOOD, "read", T0)
    check("學了一個之後輪到另一邊，總數不變", names(T0 + 5) == ["x1", "b1", "x2", "x3", "x4"], names(T0 + 5))
    r.grade(ids["x1"], FORGOT, "read", T0)
    r.grade(ids["x1"], FORGOT, "read", T0 + 700)
    check("同一個字考好幾次只佔一個位子", names(T0 + 1400) == ["b1", "x2", "x3", "x4", "x1"], names(T0 + 1400))
    db.run("UPDATE wordlist SET gone_at=1 WHERE id=1")
    check("移除的表不再放新字", names(T0 + 1400) == ["b1", "x2", "y1", "x1"], names(T0 + 1400))
    for days, late, want in ((9, 0, False), (10, 0, True), (30, 29, True), (30, 31, False), (0, 0, False)):
        got = rv.sure({"days": days, "due": T0 - late * DAY_S}, T0)
        check(f"隔 {days} 天、過期 {late} 天：{'很熟' if want else '不算很熟'}", got == want)
    check("新字不算很熟", not rv.sure({"days": None, "due": None}, T0))
    db.close()


def lines():
    """看單字表的每一種寫法。"""
    for text, want in (("abandon", ("abandon", "")), ("abandon 放棄", ("abandon", "放棄")), ("1. abandon v. 放棄；拋棄", ("abandon", "v. 放棄；拋棄")), ("12\tabandon\t[ə'bændən]\t放棄", ("abandon", "放棄")),
                       ("abandon, to give up", ("abandon", "to give up")), ('"abandon","放棄, 拋棄"', ("abandon", "放棄, 拋棄")), ("give up 放棄", ("give up", "放棄")), ("mother-in-law 岳母", ("mother-in-law", "岳母")),
                       ("abandon /əˈbæn/ 放棄", ("abandon", "放棄")), ("ice cream - 冰淇淋", ("ice cream", "冰淇淋")), ("don't 不要", ("don't", "不要")), ("abandon 25", ("abandon", "")), ("放棄", None),
                       ("I went to the store with my old friend.", None), ("2024", None), ("", ()), ("#separator:tab", ())):
        check(f"一行：{text!r}", wl.line_of(text) == want, wl.line_of(text))
    check("日文：讀音算在意思裡", wl.line_of("食べる（たべる）吃", True) == ("食べる", "（たべる）吃"))
    check("一行用逗號隔開好幾個字", wl.read("apple, banana, cherry pie") == ([("apple", ""), ("banana", ""), ("cherry pie", "")], []))
    for head in ("word,meaning", "單字,中文"):
        check(f"第一行是欄位名稱：{head}", wl.read(head + "\ncat,貓") == ([("cat", "貓")], []), wl.read(head + "\ncat,貓"))
    check("看不懂的行說得出來", wl.read("cat\n放棄") == ([("cat", "")], ["放棄"]))


def lists(tmp):
    """匯入單字表：附的意思、進度、完成日、暫停、移除、單詞本、例句、請模型補。"""
    from graded_reader.dictionary import Dictionary
    from graded_reader.words import KEEP_S, Words
    db = Database(tmp / "l.db")
    packs = Packs(type("P", (), {"get": lambda s, k: None})(), tmp / "none")
    said = type("S", (), {"system": lambda *a, **k: "sys", "only": lambda *a: "", "apart": lambda *a: (False, None), "version": lambda *a: "v"})()
    words = Words(db, Dictionary(fx.ROOT / "build/out/dict.db"), type("H", (), {"send": lambda *a, **k: None})(), said, packs)
    words.pair_of = lambda book: PAIR
    s = Settings(review_day=4, review_more={})
    s.update = lambda d: dict.update(s, d)
    r = words.review = rv.Review(db, s, words)
    ls = wl.WordLists(db, words, r, packs)
    words.add({"word": "river", "sentence": "The river was slow.", "title": "B", "cfi": "x"})
    text = "reluctant 不情願的（我寫的）\nleft\nrivers\nRELUCTANT\nzzyzx\nwent\n放棄"
    see = ls.look({"text": text, "lang": "en"})
    check("先看：共幾個、用誰的意思、重複的、看不懂的、已經在單詞本的", {k: see[k] for k in ("count", "own", "dict", "model", "had", "again", "bad")} ==
          {"count": 5, "own": 1, "dict": 3, "model": 1, "had": 1, "again": 1, "bad": ["放棄"]}, see)
    check("先看不會存東西", not db.all("SELECT * FROM wordlist") and db.one("SELECT count(*) n FROM word")["n"] == 1)
    a = ls.add({"text": text, "lang": "en", "name": "我的表"})["id"]
    order = [x["word"] for x in db.all("SELECT w.word FROM wordlist_word lw JOIN word w ON w.id=lw.word_id ORDER BY n")]
    check("照表的順序；left 不換成 leave，went 換成 go，rivers 接上原本的 river", order == ["reluctant", "left", "river", "zzyzx", "go"], order)
    check("沒開始學的不出現在單詞本", [w["word"] for w in words.all()] == ["river"])
    cards = {c["word"]: c for c in r.queue()["cards"]}
    check("用使用者附的意思，沒附的用詞典的", cards["reluctant"]["zh"] == "不情願的（我寫的）" and not cards["reluctant"]["from_model"] and cards["left"]["zh"] and set(cards) == {"river", "reluctant", "left", "zzyzx"}, cards)
    messages, _, done = words.idle_job("m")          # 先補讀書那一句
    done("河水很慢。")
    messages, _, done = words.idle_job("m")
    check("詞典沒有的請模型補", "Word: zzyzx" in messages[1]["content"], messages)
    done("一個怪字")
    check("補好就用得到，而且不再問", r._one(cards["zzyzx"]["id"])["zh"] == "一個怪字" and r._one(cards["zzyzx"]["id"])["from_model"] and words.idle_job("m") is None)
    now = time.time()
    r.grade(cards["left"]["id"], GOOD, "read", now)
    got = ls.all(now)[0]
    check("進度：學過幾個、還剩幾個", (got["total"], got["learned"], got["left"]) == (5, 1, 4), got)
    check("開始學了就出現在單詞本，寫是哪一張表", {(w["word"], w["list"], w["clicks"]) for w in words.all()} == {("river", "我的表", 1), ("left", "我的表", 0)}, words.all())
    ls.pause(a, True)
    got = ls.all(now)[0]
    check("暫停：不排新字、不寫完成日", [c["word"] for c in r.queue(now=now)["cards"]] == ["river"] and got["paused"] and got["done"] is None, got)
    ls.pause(a, False)
    check("繼續", len(r.queue(now=now)["cards"]) == 3)
    ls.remove(a)
    check("移除：不排新字，學過的還在", [c["word"] for c in r.queue(now=now)["cards"]] == ["river"] and r._state(cards["left"]["id"]) and ls.all(now)[0]["until"])
    check("移除的可以復原", ls.restore(a) and len(r.queue(now=now)["cards"]) == 3)
    r.grade(cards["reluctant"]["id"], GOOD, "read", now)
    ls.remove(a)
    late = now + KEEP_S + 60
    check("滿 30 天：沒學過的字清掉，學過的留著，附的意思也留著", ls.all(late) == [] and {w["word"] for w in db.all("SELECT word FROM word")} == {"river", "left", "reluctant"}
          and r._one(cards["reluctant"]["id"])["zh"] == "不情願的（我寫的）", db.all("SELECT word FROM word"))
    check("滿 30 天就復原不了", not db.run("UPDATE wordlist SET gone_at=?", (now - KEEP_S - 60,)) and not ls.restore(a) or not ls.restore(a))
    for bad in ({"text": "", "lang": "en"}, {"text": "cat", "lang": "xx"}, {"text": 3, "lang": "en"}, {"text": "\n".join("w" + "abcdefghij"[i // 1000 % 10] * 2 + "abcdefghij"[i // 100 % 10] + "abcdefghij"[i // 10 % 10] + "abcdefghij"[i % 10] + "x" * (i // 10000) for i in range(10001)), "lang": "en"}):
        try:
            ls.add(bad)
            check("不能匯入的說原因", False, str(bad)[:60])
        except wl.BadList as e:
            check(f"不能匯入的說原因：{e}", True)

    # 例句：讀過的短文裡用到它的那一句
    r.stories = type("T", (), {"met": lambda self, i, seen: {"surface": "left", "shown": "Turn left.", "zh": "左轉。", "sense": "", "title": "短文"}})()
    check("沒在書裡遇過的字，拿讀過的短文當例句", r._one(cards["left"]["id"])["seen"]["shown"] == "Turn left.")
    # 某一級的字
    s["review_day"] = 40
    words.add({"word": "service", "sentence": "The service was slow.", "title": "B", "cfi": "x"})

    def refused(d):
        try:
            ls.add(d)
        except wl.BadList:
            return True
    have = ls.levels()
    check("現成的分級單字：六級", list(have) == ["en"] and [x["id"] for x in have["en"]] == ["A1", "A2", "B1", "B2", "C1", "C2"] and all(800 < x["count"] < 2500 and not x["on"] for x in have["en"]), have)
    see = ls.look({"level": "B1", "lang": "en"})
    made = ls.add({"level": "B1", "lang": "en"})
    kind = db.one("SELECT name, kind FROM wordlist WHERE id=?", (made["id"],))
    ranks = [words.dict.common(x["word"]) or 10**6 for x in db.all("SELECT w.word FROM wordlist_word lw JOIN word w ON w.id=lw.word_id WHERE list_id=? ORDER BY n", (made["id"],))]
    check("學某一級：數字跟先看的一樣，常用的在前", made["count"] == see["count"] > 2000 and kind == {"name": "B1 單字", "kind": "level:B1"} and ranks[:500] == sorted(ranks[:500]), (made, see["count"], kind, ranks[:20]))
    check("學過的字照原本的進度", see["had"] == 1 and db.one("SELECT count(*) n FROM word WHERE word='service'")["n"] == 1, see["had"])
    check("在學的標出來，不能再加一次；移除了就可以", [x["id"] for x in ls.levels()["en"] if x["on"]] == ["B1"] and refused({"level": "B1", "lang": "en"}) and not ls.remove(made["id"]) and not any(x["on"] for x in ls.levels()["en"]))
    check("沒有這一級、那種語言沒有分級", refused({"level": "Z9", "lang": "en"}) and refused({"level": "B1", "lang": "fr"}))
    db.close()


def forecast(tmp):
    """完成日：真的一天一天照排的考、全部答記得，結果要跟估的同一天。"""
    from graded_reader.words import Words
    db = Database(tmp / "f.db")
    packs = Packs(type("P", (), {"get": lambda s, k: None})(), tmp / "none")
    words = Words(db, None, type("H", (), {"send": lambda *a, **k: None})(), None, packs)
    words.pair_of = lambda book: PAIR
    s = Settings(review_day=6, review_more={})
    s.update = lambda d: dict.update(s, d)
    r = words.review = rv.Review(db, s, words)
    ls = wl.WordLists(db, words, r, packs)
    name = lambda i: "w" + chr(97 + i // 26) + chr(97 + i % 26)
    for i in range(12):
        words.add({"word": name(i), "sentence": "A.", "title": "B", "cfi": "x"})
    text = lambda a, b: "\n".join(name(i) for i in range(a, b))
    now = day_start(time.time()) + 8 * 3600
    for c in r.queue(now=now)["cards"][:4]:          # 今天已經考了一些
        r.grade(c["id"], GOOD, "read", now)
    early = ls.look({"text": text(10, 50), "lang": "en"}, now)["done"]
    first, second = ls.add({"text": text(10, 50), "lang": "en"})["id"], ls.add({"text": text(50, 70), "lang": "en"})["id"]
    want = {x["id"]: x["done"] for x in ls.all(now)}
    check("匯入前看到的日期跟匯入後一樣", early == want[first], (early, want))
    check("第二張接在第一張後面", want[second] > want[first] > now, want)
    real, day = {}, now
    for _ in range(400):
        for c in r.queue(now=day)["cards"]:
            r.grade(c["id"], GOOD, "read", day)
        for x in ls.all(day):
            if not x["left"]:
                real.setdefault(x["id"], day_start(day))
        if len(real) == 2:
            break
        day += DAY_S
    check("真的考下去，學完的那一天跟估的一樣", real == want, ({k: (v - now) / DAY_S for k, v in real.items()}, {k: (v - now) / DAY_S for k, v in want.items()}))
    s["review_day"] = 3
    db.run("DELETE FROM review")
    slow = {x["id"]: x["done"] for x in ls.all(now)}
    s["review_day"] = 30
    fast = {x["id"]: x["done"] for x in ls.all(now)}
    check("每天考多一點就早一點學完", slow[second] > fast[second], (slow, fast))
    db.close()


def listing(c):
    """單字表的對話框：貼上、選檔案、改每天幾個、暫停、移除與復原。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    app.settings.update({"review_way": "read", "review_day": 40})
    pg.goto(c.base + "/review")
    pg.wait_for_selector(".v-card")
    pg.get_by_role("button", name="單字表").click()
    box = pg.locator("dialog")
    box.wait_for()
    ok("還沒有單字表：說怎麼開始", c.until("/還沒有單字表/.test(document.querySelector('dialog').innerText)", 3), box.inner_text())
    c.shot("16_lists_none")
    put = lambda: box.locator(".gr-acts").get_by_role("button", name="匯入")
    put().click()
    area = box.get_by_label("要匯入的字")
    area.wait_for()
    ok("還沒貼上不能匯入，寫原因", put().get_attribute("aria-disabled") == "true" and "先貼上" in put().get_attribute("title"))
    area.fill("curious 好奇的\nlantern\nwhisper v. 小聲說\nzzyzx\n這一行不是英文")
    ok("先看會匯入什麼", c.until("/共 4 個字/.test(document.querySelector('dialog').innerText)", 5) and all(x in box.inner_text() for x in ("2 個用你寫的意思", "1 個用詞典的意思", "1 個詞典查不到", "有 1 行看不懂", "這一行不是英文", "學完（估計）")), box.inner_text())
    c.shot("17_lists_load")
    box.get_by_label("名稱").fill("我的表")
    put().click()
    ok("匯入後回到清單：進度與日期", c.until("/我的表[^]*學過 0 個，還剩 4 個[^]*大約 .+ 學完/.test(document.querySelector('dialog').innerText)", 5), box.inner_text())
    c.shot("18_lists")
    row = box.locator("li").first
    row.get_by_role("button", name="暫停").click()
    ok("暫停", c.until("/已暫停/.test(document.querySelector('dialog').innerText)", 3) and app.lists.all()[0]["paused"], box.inner_text())
    ok("按了之後焦點還在同一顆", js("document.activeElement.textContent") == "繼續", js("document.activeElement.outerHTML.slice(0, 80)"))
    row.get_by_role("button", name="繼續").click()
    c.until("!/已暫停/.test(document.querySelector('dialog').innerText)", 3)
    row.get_by_role("button", name="移除 我的表").click()
    ok("移除不先問，同一列可以復原", c.until("/已移除，30 天內可以復原/.test(document.querySelector('dialog').innerText)", 3) and app.lists.all()[0]["until"], box.inner_text())
    c.shot("19_lists_gone")
    row.get_by_role("button", name="復原 我的表").click()
    ok("復原", c.until("/還剩 4 個/.test(document.querySelector('dialog').innerText)", 3) and not app.lists.all()[0]["until"], box.inner_text())
    box.get_by_role("button", name="某一級").click()
    ok("某一級：預設 B1，先看有幾個、哪天學完，寫出處", c.until("/共 2[\\d]{3} 個字[^]*學完（估計）/.test(document.querySelector('dialog').innerText)", 5) and box.locator("[aria-pressed=true]").inner_text() == "B1" and "CEFR-J" in box.inner_text(), box.inner_text())
    c.shot("19_levels")
    box.get_by_role("button", name="C2").click()
    ok("換一級：跟著換", c.until("/共 8[\\d]{2} 個字/.test(document.querySelector('dialog').innerText)", 5), box.inner_text())
    box.get_by_role("button", name="開始學").click()
    ok("開始學：出現在清單", c.until("/C2 單字[^]*學過 0 個/.test(document.querySelector('dialog').innerText)", 5), box.inner_text())
    c.shot("19_levels_on")
    box.get_by_role("button", name="某一級").click()
    ok("在學的那一級按不了", c.until("[...document.querySelectorAll('dialog .gr-seg button')].at(-1)?.title === '已經在學了'", 3))
    box.get_by_role("button", name="取消").click()
    c.until("document.querySelectorAll('dialog li').length === 2", 3)
    gone = app.lists.all()[1]["id"]
    app.lists.remove(gone)
    app.lists._purge(time.time() + 99 * 86400)
    was = app.settings.get("review_day")
    box.get_by_role("button", name="每天總共幾個字：增加").click()
    ok("在這裡改每天幾個，存得到", c.until("document.querySelector('dialog input[role=spinbutton]').value === '45'", 3) and any(app.settings.get("review_day") == was + 5 or time.sleep(0.05) for _ in range(60)), app.settings.get("review_day"))
    put().click()
    area.wait_for()
    for name, data in (("big5.txt", "candle\t蠟燭\nharbor\t港口".encode("big5")), ("utf16.txt", "candle\t蠟燭\nharbor\t港口".encode("utf-16"))):
        box.locator("input[type=file]").set_input_files({"name": name, "mimeType": "text/plain", "buffer": data})
        ok(f"選檔案（{name}）：字看得懂、名稱用檔名", c.until("/蠟燭/.test(document.querySelector('dialog dl').innerText)", 5) and box.get_by_label("名稱").input_value() == name[:-4], box.inner_text())
    box.locator("input[type=file]").set_input_files({"name": "a.xlsx", "mimeType": "x/y", "buffer": b"PK\x03\x04aaaa"})
    ok("Excel 檔：說要怎麼做", c.until("/另存成 CSV/.test(document.querySelector('dialog').innerText)", 3), box.inner_text())
    box.get_by_role("button", name="取消").click()
    c.until("/我的表/.test(document.querySelector('dialog').innerText)", 3)
    box.get_by_role("button", name="關閉").click()
    ok("關掉之後，今天就考得到表裡的字，上面的數字也跟著", c.until("document.querySelector('.v-new input').value === '45' && /還有 [1-9]/.test(document.querySelector('.v-count').textContent)", 5) and "curious" in [x["word"] for x in app.review.queue()["cards"]], js("document.querySelector('#app').innerText"))
    for _ in range(12):                              # 考到表裡的字為止
        word = js("document.querySelector('.v-word>.gr-text')?.textContent ?? ''")
        pg.keyboard.press("Space")
        c.until("!!document.querySelector('.v-back')", 3)
        if word == "zzyzx":
            break
        if word == "curious":
            ok("卡片用使用者附的意思，沒有「點過 0 次」", "好奇的" in js("document.querySelector('.v-card').innerText") and "點過" not in js("document.querySelector('.v-card').innerText"))
        pg.keyboard.press("Space")
        c.until("!document.querySelector('.v-back')", 3)
    ok("沒有意思的字可以問模型", word == "zzyzx" and pg.get_by_role("button", name="問模型").is_visible(), word)
    c.shot("20_ask")
    pg.goto(c.base + "/words")
    pg.wait_for_selector(".w-row")
    pg.locator(".w-row", has_text="curious").click()
    ok("單詞本：學過的才有，寫是哪一張表、不是查來的", c.until("/從單字表來的/.test(document.querySelector('.w-more')?.innerText ?? '')", 3) and "我的表" in pg.locator(".w-row", has_text="curious").inner_text() and pg.locator(".w-row", has_text="zzyzx").count() == 0)
    c.shot("21_words_list")


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    try:
        page(c)
        book(c)
        listing(c)
        c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e], c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def page(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    text = lambda: js("document.querySelector('#app').innerText")
    pg.goto(c.base + "/review")
    ok("沒有單字：說怎麼開始", c.until("/還沒有單字/.test(document.body.innerText)", 5), text())
    book = c.book = c.add(fx.epub(c.tmp / "a.epub", title="Walks"))
    said = [("walk", "walked", "He walked home, then walked back."), ("reluctant", "reluctant", "The reluctant man smiled."), ("the old man", "the old man", "He saw the old man."),
            ("house", "house", "A warehouse by the house on the hill."), ("river", "river", "The river was slow.")]
    ids = {}
    for w, surface, sentence in said:
        ids[w] = app.words.add({"word": surface, "book_id": book, "title": "Walks", "chapter": "Chapter 1", "sentence": sentence, "cfi": "epubcfi(/6/2!/4/2)", "level": "B1"})
    ids = {w["word"]: w["id"] for w in app.words.all()}
    app.words._save("zh", app.words.db.one("SELECT zh_key FROM click WHERE surface='walked'")["zh_key"], {"zh": "他走回家，又走回來。"}, "m", "p", PAIR)
    app.words.add({"word": "walked", "book_id": book, "title": "Walks", "chapter": "Chapter 1", "sentence": said[0][2], "cfi": "epubcfi(/6/2!/4/2)"})
    pg.goto(c.base + "/")
    ok("書架上寫幾個要複習", c.until("[...document.querySelectorAll('.gr-btn')].some((b) => b.textContent === '複習 5')", 5), text()[:200])
    c.shot("1_shelf")
    pg.get_by_role("button", name="複習 5").click()
    ok("第一張：點最多次的字，先不給答案", c.until("document.querySelector('.v-word')?.innerText.includes('walk')", 5) and "走" not in js("document.querySelector('.v-card').innerText"), text())
    ok("複習的音標：16 級、內文的顏色", js(IPA, ".v-word") == ["16px,true"], js(IPA, ".v-word"))
    ok("句子裡標出那個字", js("[...document.querySelectorAll('.v-en mark')].map((e) => e.textContent).join()") == "walked")
    c.shot("2_front")
    ok("用滑鼠的電腦：有寫空白鍵", js("getComputedStyle(document.querySelector('.v-keys')).display") != "none")
    if c.name != "firefox":  # Playwright 的 Firefox 不能裝成手機
        ctx = c.br.new_context(viewport={"width": 390, "height": 844}, locale="zh-TW", has_touch=True, is_mobile=True)
        c.spoil(ctx)
        t = ctx.new_page()
        t.goto(c.base + "/review")
        t.wait_for_selector(".v-word")
        got = t.evaluate("[matchMedia('(hover:none)').matches, document.body.innerText]")
        ok("觸控：看不到空白鍵、Enter 這些按鍵", got[0] and "空白鍵" not in got[1] and "Enter" not in got[1], got)
        t.locator(".v-acts button").first.tap()
        t.wait_for_selector(".v-back")
        got = t.evaluate("document.body.innerText")
        ok("觸控：看答案之後也沒有", "空白鍵" not in got and "Enter" not in got, got)
        ctx.close()
    pg.keyboard.press("Space")
    ok("空白鍵看答案，寫下次隔多久", c.until("/走/.test(document.querySelector('.v-back')?.innerText ?? '') && /10 分鐘[^]*1 天[^]*2 天/.test(document.querySelector('.v-acts').innerText)", 3), text())
    top = js("document.querySelector('.v-acts').getBoundingClientRect().top")
    c.shot("3_back")
    pg.keyboard.press("3")
    ok("按 3＝記得，換下一張", c.until("!document.querySelector('.v-word').innerText.includes('walk')", 3) and app.review._state(ids["walk"])["days"] == 2 and "還有 4 個" in text(), text())
    ok("看答案前後按鈕不跳", abs(js("document.querySelector('.v-acts').getBoundingClientRect().top") - top) < 1, top)
    pg.get_by_role("button", name="上一題").click()
    ok("上一題：回到那張、紀錄收回", c.until("document.querySelector('.v-word').innerText.includes('walk')", 3) and app.review._state(ids["walk"]) is None and "還有 5 個" in text(), text())
    pg.keyboard.press("Enter")
    c.until("!!document.querySelector('.v-back')", 2)
    pg.keyboard.press("1")
    c.until("!document.querySelector('.v-back')", 2)
    ok("忘了的留在這一輪", "還有 5 個" in text(), text())
    js("() => { const real = Date.now; window.back = () => { Date.now = real; }; Date.now = () => real() + 700000; }")
    pg.keyboard.press("Space")
    c.until("!!document.querySelector('.v-back')", 2)
    pg.keyboard.press("2")
    ok("十分鐘到了，忘了的插隊", c.until("!document.querySelector('.v-back') && document.querySelector('.v-word').innerText.includes('walk')", 2), text())
    js("back()")
    pg.keyboard.press("Space")
    c.until("!!document.querySelector('.v-back')", 2)
    pg.keyboard.press("1")
    c.until("!document.querySelector('.v-back')", 2)
    first = js("document.querySelector('.v-word>.gr-text').textContent")
    ok("別的字裡面的不算", first == "house" and js("document.querySelector('.v-en').innerHTML") == "A warehouse by the <mark class=\"\">house</mark> on the hill." or js("document.querySelector('.v-en mark').previousSibling.data") == "A warehouse by the ", (first, js("document.querySelector('.v-en').innerHTML")))
    pg.keyboard.press("Space")
    pg.get_by_role("button", name="已經會了").click()
    ok("已經會了：換下一張，可以復原", c.until("/不再考/.test(document.querySelector('.gr-toast').innerText)", 3) and app.review.states()[ids[first]]["state"] == "known")
    pg.locator(".gr-toast").get_by_role("button", name="復原").click()
    ok("復原：回到那張", c.until(f"document.querySelector('.v-word>.gr-text').textContent === {first!r}", 3) and app.review._state(ids[first]) is None)
    for _ in range(3):
        pg.keyboard.press("Space")
        c.until("!!document.querySelector('.v-back')", 2)
        pg.keyboard.press("Space")
        c.until("!document.querySelector('.v-back')", 2)
    ok("空白鍵＝記得", app.review._state(ids[first])["days"] == 2, app.review._state(ids[first]))
    ok("最後再考忘了的那個", "還有 1 個" in text() and "walk" in js("document.querySelector('.v-word').innerText"), text())

    # ---- 拼字 ----
    pg.get_by_role("button", name="拼字").click()
    ok("拼字：看得到中文，看不到那個字", c.until("!!document.querySelector('.v-type')", 3) and "walk" not in text() and "他走回家" in text() and js("document.querySelectorAll('.v-hole').length") == 2, text())
    c.shot("4_type")
    box = pg.get_by_role("textbox", name="把這個字打出來")
    box.fill("wolk")
    box.press("Enter")
    ok("寫錯：寫出你寫的，預設忘了", c.until("/你寫的是 wolk/.test(document.body.innerText) && document.querySelector('[data-main]').textContent === '忘了'", 3), text())
    c.shot("5_wrong")
    pg.keyboard.press("Space")
    c.until("!!document.querySelector('.v-type')", 3)
    ok("寫錯後重考，空格是空的", box.input_value() == "")
    pg.get_by_role("button", name="提示").click()
    ok("提示：第一個字母與長度", "w 開頭，4 個字母" in js("document.querySelector('.gr-toast').innerText"))
    pg.keyboard.type("Walked 1"[:6])
    pg.keyboard.press("Enter")
    ok("書裡的寫法也算對；看過提示就預設有點難", c.until("/對了/.test(document.body.innerText) && document.querySelector('[data-main]').textContent === '有點難'", 3), text())
    pg.keyboard.press("Enter")
    ok("都考完：寫下次是什麼時候", c.until("/複習完了/.test(document.body.innerText) && /下次：.+個/.test(document.body.innerText)", 4), text())
    c.shot("6_done")
    ok("練習方式記得住", app.settings.get("review_way") == "type")
    app.settings.update({"review_day": 5, "review_way": "read"})
    app.words.add({"word": "slowly", "book_id": book, "title": "Walks", "sentence": "He went slowly.", "cfi": ""})
    pg.reload()
    ok("今天的位子用完，可以多學", c.until("/都複習過了/.test(document.body.innerText) && /還有 1 個字沒開始學/.test(document.body.innerText)", 4), text())
    pg.get_by_role("button", name="今天多學").click()
    ok("今天多學", c.until("document.querySelector('.v-word')?.innerText.includes('slowly')", 4), text())
    app.settings.reset(["review_more"])
    pg.set_viewport_size({"width": 390, "height": 700})
    pg.keyboard.press("Space")
    c.rest(200)
    ok("手機寬度不會左右捲", js("document.documentElement.scrollWidth <= innerWidth"), js("document.documentElement.scrollWidth"))
    c.shot("7_phone")
    pg.set_viewport_size({"width": 1100, "height": 800})
    app.db.run("UPDATE review SET due=1 WHERE word_id=?", (ids["river"],))
    pg.reload()
    c.until("document.querySelector('.v-word')?.innerText.includes('river')", 4)
    app.words.remove(ids["river"])
    pg.keyboard.press("Space")
    c.until("!!document.querySelector('.v-back')", 2)
    pg.keyboard.press("3")
    ok("別的地方移除了這個字：直接換下一張", c.until("!/river/.test(document.body.innerText)", 4), text())
    app.words.restore(ids["river"])
    c.errs[:] = [e for e in c.errs if "/api/review" not in e]  # 上面那個 404，瀏覽器自己會印


def book(c):
    """單詞本：篩選、選取。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    names = lambda: js("[...document.querySelectorAll('.w-word')].map((e) => e.textContent)")
    pg.goto(c.base + "/words")
    pg.wait_for_selector(".w-row")
    pick = pg.get_by_label("依進度篩選")
    seen = {}
    for label in ("該複習", "學習中", "還沒開始", "已經會了", "常見字"):
        pick.select_option(label=label)
        seen[label] = names()
    ok("依進度篩選", "river" in seen["該複習"] and set(seen["該複習"]) < set(seen["學習中"]) and seen["還沒開始"] == ["slowly"] and not seen["已經會了"], seen)
    ok("常見字：B1 以內的", "house" in seen["常見字"] and "reluctant" not in seen["常見字"], seen["常見字"])
    pg.get_by_role("button", name="選取").click()
    pg.get_by_role("button", name="全選").click()
    n = len(seen["常見字"])
    ok("全選只選篩出來的", js("document.querySelector('.w-batch').innerText").startswith(f"已選 {n} 個"), js("document.querySelector('.w-batch').innerText"))
    c.shot("8_pick")
    pg.locator(".w-batch").get_by_role("button", name="已經會了").click()
    ok("一次標好幾個已經會了", c.until(f"/不再考 {n} 個字/.test(document.querySelector('.gr-toast').innerText)", 3) and names() == [] and sum(w["state"] == "known" for w in app.words.all()) == n, names())
    pg.locator(".gr-toast").get_by_role("button", name="復原").click()
    ok("復原：進度都還在", c.until(f"document.querySelectorAll('.w-word').length === {n}", 3) and app.review._state(next(w["id"] for w in app.words.all() if w["word"] == "house"))["seen"] == 1)
    pick.select_option("")
    rows = pg.locator(".w-row")
    rows.nth(0).click()
    rows.nth(3).click(modifiers=["Shift"])
    ok("按住 Shift 選一段", "已選 4 個" in js("document.querySelector('.w-batch').innerText"))
    gone = names()[:4]
    pg.locator(".w-batch").get_by_role("button", name="移除").click()
    ok("一次移除", c.until("/已移除 4 個字/.test(document.querySelector('.gr-toast').innerText)", 3) and not set(gone) & {w["word"] for w in app.words.all()})
    pg.locator(".gr-toast").get_by_role("button", name="復原").click()
    c.until("document.querySelectorAll('.w-word').length > 4", 3)
    ok("一次復原", set(gone) <= {w["word"] for w in app.words.all()})
    ok("沒選字不能按、寫原因", js("[...document.querySelectorAll('.w-batch button')].slice(1).every((b) => b.getAttribute('aria-disabled') === 'true' && b.title)"))
    pg.get_by_role("button", name="取消").click()
    pg.locator(".w-row", has_text="reluctant").click()
    ok("點開寫下次複習", c.until("/下次複習 \\d+\\/\\d+/.test(document.querySelector('.w-more').innerText)", 3), js("document.querySelector('.w-more').innerText"))
    pg.locator(".w-more").get_by_role("button", name="已經會了").click()
    ok("單個字也能標已經會了", c.until("[...document.querySelectorAll('.w-known')].some((e) => /reluctant[^]*不再考/.test(e.innerText))", 3))
    pg.set_viewport_size({"width": 390, "height": 700})
    c.rest(200)
    ok("手機寬度不會左右捲", js("document.documentElement.scrollWidth <= innerWidth"), js("document.documentElement.scrollWidth"))
    c.shot("9_words_phone")
    pg.set_viewport_size({"width": 1100, "height": 800})
    row_acts(c)


def row_acts(c):
    """每列直接移除、復原、回收桶、熟練程度。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    names = lambda: js("[...document.querySelectorAll('.w-word')].map((e) => e.textContent)")
    says = lambda: js("document.querySelector('.gr-toast').innerText")
    top = pg.locator(".w-head")
    pg.reload()
    pg.wait_for_selector(".w-row")
    ok("清單跟固定的頁首有間隔，上緣的框線與陰影才看得到", js("document.querySelector('.w-list').getBoundingClientRect().top - document.querySelector('.w-head').getBoundingClientRect().bottom") >= 12)
    want = {w["word"]: "不再考" if w["state"] == "known" else f"再 {w['left']} 次" for w in app.words.all()}
    got = js("Object.fromEntries([...document.querySelectorAll('.w-row')].map((b) => [b.firstChild.textContent, b.querySelector('.gr-level').innerText.trim()]))")
    ok("熟練程度：每列都寫還要幾次", got == want and "再 4 次" in got.values() and "再 5 次" in got.values(), (got, want))
    ok("圓點數跟次數對得上", js("[...document.querySelectorAll('.gr-level')].every((e) => { const n = /再 (\\d)/.exec(e.innerText); return !n || e.querySelectorAll('.gr-on').length === 5 - n[1]; })"))
    ok("沒做過事，復原不能按", top.get_by_role("button", name="復原").get_attribute("aria-disabled") == "true")
    c.shot("10_words")
    all_ = names()
    pg.locator(".gr-item").nth(1).locator(".gr-icon").click()
    ok("一個動作就移除，不展開那一列", c.until(f"/已移除/.test(document.querySelector('.gr-toast').innerText) && document.querySelectorAll('.w-row').length === {len(all_) - 1}", 3) and all_[1] not in names() and not js("!!document.querySelector('.w-more')"), names())
    pg.locator(".gr-item").nth(0).locator(".gr-icon").click()
    c.until(f"document.querySelectorAll('.w-row').length === {len(all_) - 2}", 3)
    c.shot("11_removed")
    top.get_by_role("button", name="復原").click()
    ok("復原一次退一步", c.until(f"document.querySelectorAll('.w-row').length === {len(all_) - 1}", 3) and all_[0] in names() and all_[1] not in names(), names())
    find = pg.get_by_role("searchbox")
    find.fill("e")
    pg.keyboard.press("Control+z")
    c.rest(300)
    ok("打字時的 Ctrl+Z 不會復原單字", all_[1] in {w["word"] for w in app.words.removed()})
    find.fill("")
    pg.locator("h1").click()
    pg.keyboard.press("Control+z")
    ok("Ctrl+Z 也能復原", c.until(f"document.querySelectorAll('.w-row').length === {len(all_)}", 3) and names() == all_, names())
    first = pg.locator(".gr-item").nth(0).locator(".gr-icon")
    first.focus()
    pg.keyboard.press("Enter")
    ok("用鍵盤移除：焦點到下一列的同一顆", c.until(f"document.querySelectorAll('.w-row').length === {len(all_) - 1} && document.activeElement.getAttribute('aria-label') === '移除 {all_[1]}'", 3), js("document.activeElement.outerHTML.slice(0, 200)"))
    pg.locator(".gr-item").nth(0).locator(".gr-icon").click()
    c.until(f"document.querySelectorAll('.w-row').length === {len(all_) - 2}", 3)
    top.get_by_role("button", name="回收桶").click()
    box = pg.locator("dialog")
    box.wait_for()
    ok("回收桶：最近移除的在前、寫剩幾天", names()[-2:] == [all_[1], all_[0]] and "剩 30 天" in box.inner_text(), box.inner_text())
    c.shot("12_bin")
    box.get_by_role("button", name=f"復原 {all_[0]}").click()
    ok("還原一個", c.until(f"document.querySelectorAll('.w-row').length === {len(all_) - 1} && document.querySelectorAll('dialog .w-word').length === 1", 3) and all_[0] in {w["word"] for w in app.words.all()})
    box.get_by_role("button", name="清空").click()
    ok("清空先問一次", "救不回來" in box.inner_text() and len(app.words.removed()) == 1, box.inner_text())
    c.shot("13_sure")
    box.get_by_role("button", name="取消").click()
    ok("取消就不刪", len(app.words.removed()) == 1 and "救不回來" not in box.inner_text())
    box.get_by_role("button", name="清空").click()
    box.get_by_role("button", name="永久刪除").click()
    ok("永久刪除", c.until("/回收桶是空的/.test(document.querySelector('dialog').innerText)", 3) and not app.words.removed())
    box.get_by_role("button", name="關閉").click()
    ok("永久刪掉的，復原不會再退那一步", top.get_by_role("button", name="復原").get_attribute("aria-disabled") == "true", says())
    js("localStorage.setItem('gr-scheme', 'dark')")
    pg.reload()
    pg.wait_for_selector(".w-row")
    pg.locator(".gr-item").nth(0).locator(".gr-icon").click()
    c.until("!document.querySelector('.gr-toast').hidden", 3)
    top.get_by_role("button", name="回收桶").click()
    box.wait_for()
    c.shot("14_dark_bin")
    box.get_by_role("button", name="關閉").click()
    c.shot("15_dark")


# 頁面的反證；第一條沒有改壞
MUTANTS = [
    ("web/review.js", "const MORE = 10;", "const MORE = 10; // 沒有改壞", None),
    ("web/review.js", "if (g === 0 && got.card) later.push(got.card);", "", "忘了的留在這一輪"),
    ("web/review.css", "@media (hover:none){.v-keys{display:none}}", "", "觸控"),
    ("web/review.js", "later[0]?.due <= Date.now() / 1000", "false", "十分鐘到了"),
    ("web/review.js", "return h; }, hide);", "return h; }, false);", "看不到那個字"),
    ("web/review.js", "!right() ? 0 : hinted ? 1 : 2", "2", "預設忘了"),
    ("web/review.js", "if (now) queue.unshift(now);\n    now = card;", "now = card;", "紀錄收回"),
    ("web/review.js", "if (e.code === 'not_found') next(); else sorry(e);", "sorry(e);", "直接換下一張"),
    ("web/say.js", "!/[\\p{L}\\p{M}]$/u.test(text.slice(0, m.index))", "true", "別的字裡面的不算"),
    ("web/words.js", "for (const w of shown) all", "for (const w of words) all", "全選只選篩出來的"),
    ("web/words.js", "tick(w, e.shiftKey)", "tick(w, false)", "按住 Shift"),
    ("ui/gr-ui.css", ".gr-box{margin:var(--gr-s3) 0 0;", ".gr-box{margin:0;", "清單跟固定的頁首有間隔"),
    ("ui/gr-ui.js", "i < max - left", "i < left", "圓點數跟次數"),
    ("web/words.js", "const last = done.pop();", "const last = done.shift();", "復原一次退一步"),
    ("web/words.js", "e.target.matches?.('input') || ", "", "打字時的 Ctrl+Z"),
    ("web/words.js", "if (keys) (list", "if (false) (list", "焦點到下一列"),
    ("web/words.js", "btn(tr`清空`, () => sure(true))", "btn(tr`清空`, () => act('purge', gone.map((w) => w.id)))", "清空先問一次"),
    ("web/words.js", "done.splice(i, 1);", "{}", "永久刪掉的，復原"),
    ("web/lists.js", "for (const code of ['utf-8', 'big5', 'gb18030'])", "for (const code of ['utf-8'])", "選檔案（big5"),
    ("web/lists.js", "else if (focus) rows", "else if (false) rows", "焦點還在同一顆"),
    ("web/lists.js", "day = v; changed = true; onDay(v);", "day = v; changed = true;", "上面的數字也跟著"),
    ("web/review.js", "if (!changed || (now && open)) return;", "return;", "關掉之後"),
    ("web/review.js", "if (!c.zh) other.append(ask(c));", "", "可以問模型"),
]


def once(name, mutant=None):
    begin = time.time()
    with tempfile.TemporaryDirectory() as t, sync_playwright() as pw:
        try:
            run(pw, name, pathlib.Path(t), mutant)
        except Exception as e:  # noqa: BLE001
            check(f"{name} 測試中斷", False, str(e))
    print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        engine(pathlib.Path(t))
        daily(pathlib.Path(t))
        lines()
        lists(pathlib.Path(t))
        forecast(pathlib.Path(t))
    for name in ENGINES:
        once(name)
    if "--mutants" in sys.argv and not BAD:
        missed, only = 0, os.environ.get("ONLY", "")
        for m in caught.left([m for m in MUTANTS if not only or only in m[1] or only == m[0]]):
            BAD.clear()
            once(ENGINES[0], m)
            hit = any(m[3] in b for b in BAD) if m[3] else not BAD
            caught.mark(m, hit)
            missed += not hit
            print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
        BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
