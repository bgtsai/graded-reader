"""只給自己看的版本：好幾個人時，自己按〔重做〕、改過提示詞做出來的只有自己看得到，主人可以換成大家共用：
python3 tests/test_own.py [引擎…] [--no-pages] [--shots 資料夾] [--mutants]
排程用假的模型（test_lanes.py），回答裡帶著提示詞的記號。ONLY="檢查名稱|…" 只跑幾條反證。"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
import fixtures as fx  # noqa: E402
import test_lanes as lanes  # noqa: E402
from graded_reader import export, segment, who  # noqa: E402
from graded_reader.packs import PAIR  # noqa: E402
from graded_reader.server import make_server, serve_in_background  # noqa: E402
from test_lanes import BAD, EN, Call, app_of, book, check, plan, rows, sentence, until  # noqa: E402

ONLY = os.environ.get("ONLY", "")
KEEP_S = 30 * 86400


class Marked(Call):
    """每一句前面寫模型的名字、提示詞裡的記號、第幾次做。"""
    def __init__(self, engine, messages):
        super().__init__(engine, messages)
        self.mark = "".join(re.findall(r"MARK\w+", messages[0]["content"]))

    def stream(self):
        for piece in super().stream():
            yield piece.replace(self.engine.model, f"{self.engine.model}{self.mark}#{self.engine.turn}", 1)


class Echo(lanes.Engine):
    turn = 1

    def call(self, messages, max_tokens, note=None):
        return Marked(self, messages)


def start(tmp, name, people=("小美",)):
    """(app, 模型, [第 2 個人…])"""
    app, _, _ = app_of(tmp / name, "one")
    e = Echo(app, "one")
    app.rewriter.use(e)
    until(lambda: app.rewriter.engine is e)
    app.local = app.engine = e
    return app, e, [app.people.add(p) for p in people]


def say(p, n=4, c=0):
    return [" ".join(sentence(c, p + i, s) for s in range(3)) for i in range(n)]


def key(t):
    return segment.key_of(t, EN)


def see(app, person, texts, level="B1"):
    """這個人看到的，每段的第一句前面那幾個字。"""
    with who.acting(person):
        got = app.rewriter.store.get([key(t) for t in texts], level, "one", app.prompts.version(level, PAIR))
    return [(got[key(t)]["out"][0] or "").split(" ")[0] if key(t) in got else None for t in texts]


def look(app, person, texts, show=("simple",), **more):
    with who.acting(person):
        app.rewriter.set_plan({**plan(texts, f"page{person}", **more), "show": list(show)}, person)


def ready(app, person, texts):
    """這個人這幾段都是該有的樣子了。"""
    with who.acting(person):
        return (g := app.rewriter.progress_of(f"page{person}")) and g["done"] == g["sentences"] and app.rewriter._running is None and len(texts) > 0


def redo(app, person, texts, kind="redo", level="B1"):
    with who.acting(person):
        app.rewriter.redo([key(t) for t in texts], level, PAIR, kind)


def own(app, where="1=1"):
    return app.db.all(f"SELECT * FROM rewrite_own WHERE {where} ORDER BY key, at")


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def alone(tmp):
    """只有一個人：跟以前一樣，什麼都寫在共用的。"""
    app, e, _ = start(tmp, "alone", ())
    try:
        t = say(0, 1)
        look(app, 1, t)
        until(lambda: ready(app, 1, t))
        e.turn = 2
        redo(app, 1, t)
        check("一個人按重做：換掉共用的那一份", until(lambda: see(app, 1, t) == ["one#2"]) and own(app) == [] and len(rows(app)) == 1, (see(app, 1, t), own(app)))
        app.prompts.save("B1", PAIR, "Rewrite MARKhome", True)
        check("一個人改提示詞：存在全家的", "MARKhome" in app.settings.get("prompts")["en/B1"]["text"] and app.settings.get("prompts_mine") == {})
    finally:
        app.close()


def again(tmp):
    """按〔重做〕。"""
    app, e, (mei, ming) = start(tmp, "again", ("小美", "小明"))
    try:
        t = say(0, 3)
        pages = {}
        for p in (1, mei, ming):
            with who.acting(p):
                pages[p] = app.hub.join(f"page{p}")
            look(app, p, t[:1], pages=[[0]])
            until(lambda p=p: ready(app, p, t))
        check("平常大家看同一份，只做一次", {tuple(see(app, p, t[:1])) for p in (1, mei, ming)} == {("one#1",)} and len(e.calls) == 1, len(e.calls))
        for q in pages.values():
            drain(q)
        e.turn = 2
        redo(app, mei, t[:1])
        check("第 2 個人按重做：自己看到新的", until(lambda: see(app, mei, t[:1]) == ["one#2"]), see(app, mei, t[:1]))
        until(lambda: ready(app, mei, t))
        check("別人看到的沒變", see(app, 1, t[:1]) == see(app, ming, t[:1]) == ["one#1"], (see(app, 1, t[:1]), rows(app)))
        check("存在自己那一份", [(r["person"], r["key"]) for r in own(app)] == [(mei, key(t[0]))], own(app))
        told = {p: [x["out"][0].split(" ")[0] for x in drain(q) if x["type"] == "para"] for p, q in pages.items()}
        check("做好了只告訴自己的頁面", told == {1: [], mei: ["one#2"], ming: []}, told)
        n = len(e.calls)
        for p in (1, mei, ming):
            look(app, p, t[:1], pages=[[0]])
        time.sleep(0.3)
        check("各自都算做好了，不會再做", len(e.calls) == n and all(ready(app, p, t) for p in (1, mei, ming)), len(e.calls) - n)
        # 主人按重做：好幾個人時也只換自己的
        e.turn = 3
        redo(app, 1, t[:1])
        check("主人按重做也只換自己的", until(lambda: see(app, 1, t[:1]) == ["one#3"]) and see(app, ming, t[:1]) == ["one#1"] and see(app, mei, t[:1]) == ["one#2"], [see(app, p, t[:1]) for p in (1, mei, ming)])
        until(lambda: ready(app, 1, t))
        e.turn = 4
        redo(app, ming, t[:1], "retry")
        check("重試做的是共用的", until(lambda: see(app, ming, t[:1]) == ["one#4"]) and [r["person"] for r in own(app)].count(ming) == 0, (see(app, ming, t[:1]), own(app)))
        until(lambda: ready(app, ming, t))
        for q in pages.values():
            drain(q)
        e.turn = 5
        redo(app, ming, t[:1], "retry")
        until(lambda: see(app, ming, t[:1]) == ["one#5"])
        until(lambda: ready(app, ming, t))
        told = {p: [x for x in drain(q) if x["type"] == "para"] for p, q in pages.items()}
        check("共用的換了，不會蓋掉有自己那一份的人的畫面", {p: len(v) for p, v in told.items()} == {1: 0, mei: 0, ming: 1} and see(app, mei, t[:1]) == ["one#2"], told)
        e.turn = 6
        redo(app, mei, t[:1], "retry")
        check("自己那一份按重試：換自己的", until(lambda: see(app, mei, t[:1]) == ["one#6"]) and see(app, ming, t[:1]) == ["one#5"], (see(app, mei, t[:1]), see(app, ming, t[:1])))
        # 一批裡不混兩份：一段要重做、旁邊的還沒做
        until(lambda: ready(app, mei, t))
        app.settings.update({"batch_words": 800})
        e.turn, e.delay = 7, 0.03
        e.state = "stopped"
        redo(app, mei, t[:1])
        look(app, mei, t, pages=[[0, 1, 2]])
        n = len(e.calls)
        e.state = "ready"
        app.rewriter.wake()
        until(lambda: ready(app, mei, t))
        check("要重做的和還沒做過的不放在同一批", len(e.calls) - n == 2 and see(app, ming, t) == ["one#5", "one#7", "one#7"] and see(app, mei, t) == ["one#7"] * 3, (len(e.calls) - n, see(app, ming, t), see(app, mei, t)))
        check("還沒做過的照樣給大家用", {r["key"] for r in own(app)} == {key(t[0])}, own(app))
        e.turn, e.delay = 8, 0.01
        with who.acting(mei):
            app.rewriter.drop([key(t[0])], "B1", PAIR, shared=False)
        gone = see(app, mei, t[:1])
        redo(app, mei, t[:1])
        check("刪掉之後又重做：看得到新的", gone == ["one#5"] and until(lambda: see(app, mei, t[:1]) == ["one#8"]), (gone, see(app, mei, t[:1])))
        until(lambda: ready(app, mei, t))
        log = app.db.all("SELECT person FROM batch ORDER BY id")
        check("紀錄寫著是誰自己的", [r["person"] for r in log].count(0) == 4 and {r["person"] for r in log} == {0, 1, mei}, log)
        who_reads = {p: app.prep._as(p, lambda: {b["person"] for b in export.batches(app.db)}) for p in (1, mei)}
        check("匯出紀錄：別人自己重做的不在裡面", who_reads == {1: {0, 1}, mei: {0, mei}}, who_reads)
    finally:
        app.close()


def both(tmp):
    """兩個人同時：一個人的重做正在做，另一個人在等同一段共用的。"""
    app, e, (mei,) = start(tmp, "both")
    try:
        t = say(0, 1)
        look(app, 1, t)
        until(lambda: ready(app, 1, t))
        e.turn, e.delay = 2, 0.15
        redo(app, 1, t)
        look(app, 1, t)
        until(lambda: any(v for k, v in app.rewriter._partial.items() if k[2] == 1))
        redo(app, mei, t, "retry")     # 共用的也要重做
        look(app, mei, t)
        with who.acting(mei):
            g = app.rewriter.progress_of(f"page{mei}")
        check("進度各算各的：別人做到一半的不算我的", g["done"] == 0 and g["sentences"] == 3, g)
        until(lambda: ready(app, 1, t) and ready(app, mei, t), 20)
        check("兩份都做了，各存各的", len(own(app)) == 1 and own(app)[0]["person"] == 1 and len(rows(app)) == 1 and len(e.calls) in (3, 4), (own(app), len(e.calls)))
        check("做好之後沒有剩下的", not app.rewriter._partial and not app.rewriter._forced and not app.rewriter._by, (app.rewriter._partial, app.rewriter._forced, app.rewriter._by))
    finally:
        app.close()


def words_of_mine(tmp):
    """自己的提示詞。"""
    app, e, (mei, ming) = start(tmp, "prompts", ("小美", "小明"))
    P = app.prompts
    try:
        t = say(0, 4)
        look(app, 1, t[:2], pages=[[0, 1]])
        until(lambda: ready(app, 1, t))
        with who.acting(mei):
            P.save("B1", PAIR, "Rewrite MARKmei", False)
            app.rewriter.edited("B1", PAIR)
            check("自己的提示詞：查的順序是自己的、全家的、原本的", P.text("B1", PAIR) == "Rewrite MARKmei" and P.text("A2", PAIR) == P.text("A2", PAIR, 0))
        check("全家的沒有變", app.settings.get("prompts") == {} and "MARK" not in P.text("B1", PAIR) and "MARK" not in P.text("B1", PAIR, 0), P.text("B1", PAIR)[:40])
        e.turn = 2
        look(app, mei, t[:3], pages=[[0, 1, 2]])
        until(lambda: ready(app, mei, t))
        check("留著：已經有的照看，沒做過的用自己的提示詞做", see(app, mei, t[:3]) == ["one#1", "one#1", "oneMARKmei#2"], see(app, mei, t[:3]))
        check("用自己的提示詞做的別人看不到", see(app, ming, t[:3]) == ["one#1", "one#1", None], see(app, ming, t[:3]))
        e.turn = 3
        look(app, ming, t[:3], pages=[[0, 1, 2]])
        until(lambda: ready(app, ming, t))
        check("別人要那一段：用全家的提示詞另外做", see(app, ming, t[:3]) == ["one#1", "one#1", "one#3"] and see(app, mei, t[:3])[2] == "oneMARKmei#2", (see(app, ming, t[:3]), see(app, mei, t[:3])))
        with who.acting(mei):
            P.save("B1", PAIR, "Rewrite MARKtwo", True)
            app.rewriter.edited("B1", PAIR)
        e.turn = 4
        look(app, mei, t[:3], pages=[[0, 1, 2]])
        until(lambda: see(app, mei, t[:3]) == ["oneMARKtwo#4"] * 3)
        until(lambda: ready(app, mei, t))
        check("要重做：全部用自己新的，別人的不動", see(app, mei, t[:3]) == ["oneMARKtwo#4"] * 3 and see(app, ming, t[:3]) == ["one#1", "one#1", "one#3"], (see(app, mei, t[:3]), see(app, ming, t[:3])))
        n = len(e.calls)
        look(app, 1, t[:3], pages=[[0, 1, 2]])
        time.sleep(0.2)
        check("別人不會跟著重做", len(e.calls) == n and ready(app, 1, t), len(e.calls) - n)
        # 全家的改了、要重做：有自己提示詞的人不受影響
        P.save("B1", PAIR, "Rewrite MARKhome", True, 0)
        app.rewriter.edited("B1", PAIR)
        e.turn = 5
        look(app, ming, t[:3], pages=[[0, 1, 2]])
        until(lambda: see(app, ming, t[:3]) == ["oneMARKhome#5"] * 3)
        until(lambda: ready(app, ming, t))
        n = len(e.calls)
        look(app, mei, t[:3], pages=[[0, 1, 2]])
        time.sleep(0.2)
        check("全家的要重做：沒有自己提示詞的跟著，有的不動", see(app, ming, t[:3]) == ["oneMARKhome#5"] * 3 and see(app, mei, t[:3]) == ["oneMARKtwo#4"] * 3 and len(e.calls) == n, (see(app, ming, t[:3]), see(app, mei, t[:3]), len(e.calls) - n))
        with who.acting(mei):
            P.save("B1", PAIR, P.text("B1", PAIR, 0), False)
            app.rewriter.edited("B1", PAIR)
            check("改回跟全家一樣：以後跟著全家的", app.settings.get("prompts_mine") == {} and P.text("B1", PAIR) == "Rewrite MARKhome", app.settings.get("prompts_mine"))
        e.turn = 6
        look(app, mei, t, pages=[[0, 1, 2, 3]])
        until(lambda: ready(app, mei, t))
        check("之後新做的給大家用，自己以前那幾段還在", see(app, mei, t) == ["oneMARKtwo#4"] * 3 + ["oneMARKhome#6"] and see(app, ming, t)[3] == "oneMARKhome#6", (see(app, mei, t), see(app, ming, t)))
        check("存提示詞之後，設定沒有讀到別人的", P.text("B1", PAIR, mei) == "Rewrite MARKhome" and P.text("B1", PAIR, 1) == "Rewrite MARKhome")
        # 沒改內容、只要重做舊的：照全家的提示詞，沒有人做過的就做成共用的
        u = say(10, 2)
        app.db.run("INSERT INTO rewrite SELECT ?, level, model, 'old', out, 0 FROM rewrite LIMIT 1", (key(u[0]),))
        app.settings.update({"prompts": {"en/B1": {"text": "Rewrite MARKhome"}}})
        app.rewriter.edited("B1", PAIR)
        with who.acting(ming):
            P.save("B1", PAIR, "Rewrite MARKhome", True)
            app.rewriter.edited("B1", PAIR)
        e.turn = 7
        look(app, ming, u, pages=[[0, 1]])
        until(lambda: ready(app, ming, u))
        check("只重做舊的：以前做的換自己的，沒做過的給大家", see(app, ming, u) == ["oneMARKhome#7"] * 2 and {r["key"] for r in own(app, f"person={ming}")} == {key(u[0])}, (see(app, ming, u), own(app, f"person={ming}")))
    finally:
        app.close()


def ahead(tmp):
    """背景處理：一人一份各算各的。"""
    app, e, (mei,) = start(tmp, "ahead")
    P = app.prompts
    try:
        n, t = book(app, tmp, "Alpha", chapters=1, paras=6)
        with who.acting(mei):
            m, _ = book(app, tmp, "Alpha", chapters=1, paras=6)
            app.settings.update({"mode": "rewrite", "prep": True})
            P.save("B1", PAIR, "Rewrite MARKmei", True)
            app.rewriter.edited("B1", PAIR)
        app.settings.update({"prep": True})
        app.prep.changed()
        got = until(lambda: app.prep.status()["state"] == "done" and app.prep._as(mei, app.prep.status)["state"] == "done", 20)
        check("兩個人都做完了，各用各的提示詞", got and see(app, 1, t) == ["one#1"] * 6 and see(app, mei, t) == ["oneMARKmei#1"] * 6, (see(app, 1, t), see(app, mei, t)))
        mine = lambda p: app.prep._as(p, app.prep.status)["detail"][n]
        check("書架上：做了多少各算各的", mine(1)["share"]["B1"][0] == mine(1)["share"]["B1"][1] and mine(mei)["share"]["B1"][0] == mine(mei)["share"]["B1"][1])
        check("有幾段只有自己看得到", mine(mei)["mine"] == {"B1": [6, 0, 0]} and mine(1)["mine"] == {}, (mine(mei)["mine"], mine(1)["mine"]))
        # 一個人按重做，做好多少的百分比，別人的不會跟著變
        e.state = "stopped"
        app.rewriter.edited("B1", PAIR)
        with who.acting(mei):
            P.save("B1", PAIR, "Rewrite MARKthree", True)
        app.rewriter.edited("B1", PAIR)
        until(lambda: mine(mei)["share"]["B1"][0] == 0)
        check("改了要重做：自己的從頭算，別人的照舊", mine(mei)["share"]["B1"][0] == 0 and mine(1)["share"]["B1"][0] > 0, (mine(mei)["share"], mine(1)["share"]))
        with who.acting(mei):
            P.save("B1", PAIR, "Rewrite MARKmei", True)
        app.rewriter.edited("B1", PAIR)
        until(lambda: mine(mei)["share"]["B1"][0] > 0)

        # 刪掉：別人也有這本，只收自己的那一份
        app.prep._as(mei, lambda: app.prep.drop(m, "B1"))
        check("刪掉：別人也在看，共用的留著，自己那一份收起來", len(rows(app, "level='B1'")) == 6 and see(app, mei, t) == ["one#1"] * 6 and all(r["gone_at"] for r in own(app)) and mine(mei)["mine"] == {"B1": [0, 6, 0]}, (see(app, mei, t), mine(mei)["mine"]))
        app.prep.own(m, "B1", "restore") if False else app.prep._as(mei, lambda: app.prep.own(m, "B1", "restore"))
        check("復原自己那一份", see(app, mei, t) == ["oneMARKmei#1"] * 6 and mine(mei)["mine"] == {"B1": [6, 0, 0]}, (see(app, mei, t), mine(mei)["mine"]))
        app.prep._as(mei, lambda: app.prep.own(m, "B1", "drop"))
        check("也可以只刪自己那一份", see(app, mei, t) == ["one#1"] * 6)
        # 只有自己有這本：真的刪，兩種一起復原
        app.prep._as(mei, lambda: app.prep.own(m, "B1", "restore"))
        app.books.remove(n)
        app.prep._as(mei, lambda: app.prep.drop(m, "B1"))
        check("只有自己有這本：都刪掉", rows(app, "level='B1'") == [] and see(app, mei, t) == [None] * 6 and mine(mei)["gone"].get("B1"), (len(rows(app)), see(app, mei, t), mine(mei)["gone"]))
        app.prep._as(mei, lambda: app.prep.drop(m, "B1", back=True))
        check("復原：共用的和自己的都回來", len(rows(app, "level='B1'")) == 6 and see(app, mei, t) == ["oneMARKmei#1"] * 6, (len(rows(app)), see(app, mei, t)))
    finally:
        app.close()


def share(tmp):
    """主人把自己的換成大家共用，30 天內可以換回來。"""
    app, e, (mei,) = start(tmp, "share")
    try:
        n, t = book(app, tmp, "Alpha", chapters=1, paras=4)
        with who.acting(mei):
            book(app, tmp, "Alpha", chapters=1, paras=4)
        for lv in ("B1",):
            look(app, 1, t, level=lv, pages=[[0, 1, 2, 3]])
            until(lambda: ready(app, 1, t))
        e.turn = 2
        redo(app, 1, t[:2])
        until(lambda: see(app, 1, t) == ["one#2"] * 2 + ["one#1"] * 2)
        until(lambda: ready(app, 1, t))
        with who.acting(mei):
            q = app.hub.join("other")
        app.prep.changed()
        mine = lambda: app.prep.status()["detail"][n]["mine"]
        until(lambda: n in app.prep.status()["detail"])
        check("主人看得到自己重做過幾段", mine() == {"B1": [2, 0, 0]}, mine())
        try:
            app.prep._as(mei, lambda: app.prep.own(n, "B1", "share"))
            refused = False
        except Exception as x:  # noqa: BLE001
            refused = "主人" in str(x)
        check("別人不能換成大家的", refused and see(app, 1, t)[0] == "one#2" and see(app, mei, t)[0] == "one#1")
        app.prep.own(n, "B1", "share")
        check("換成大家共用：大家都看到主人那一份", see(app, mei, t) == see(app, 1, t) == ["one#2"] * 2 + ["one#1"] * 2, (see(app, mei, t), see(app, 1, t)))
        told = [x for x in drain(q) if x["type"] == "remade"]
        check("開著的書跟著換", len(told) == 1 and set(told[0]["keys"]) == {key(x) for x in t[:2]} and told[0]["level"] == "B1", told)
        binned = app.db.all("SELECT * FROM rewrite_bin")
        check("原本那份放進回收桶，寫著是換誰的", len(binned) == 2 and {r["person"] for r in binned} == {1}, binned)
        d = app.prep.status()["detail"][n]
        check("書架不會以為是刪掉的，寫著可以換回來", not d["gone"].get("B1") and d["mine"] == {"B1": [0, 0, 2]} and d["share"]["B1"][0] == d["share"]["B1"][1], (d["gone"], d["mine"], d["share"]))
        k = len(e.calls)
        look(app, mei, t, pages=[[0, 1, 2, 3]])
        time.sleep(0.2)
        check("算做好了，不會再做", len(e.calls) == k)
        app.prep.own(n, "B1", "unshare")
        check("換回來：各看各的", see(app, mei, t) == ["one#1"] * 4 and see(app, 1, t) == ["one#2"] * 2 + ["one#1"] * 2 and app.db.all("SELECT * FROM rewrite_bin") == [], (see(app, mei, t), see(app, 1, t)))
        check("換回來之後又是只有自己看得到", mine() == {"B1": [2, 0, 0]}, mine())

        # 用自己的提示詞做的，全家的又說過要重做：換成共用就算數，不會又被做掉
        app.prompts.save("B1", PAIR, "Rewrite MARKhome", True, 0)
        app.prompts.save("B1", PAIR, "Rewrite MARKboss", True, 1)
        app.rewriter.edited("B1", PAIR)
        e.turn = 3
        look(app, 1, t, pages=[[0, 1, 2, 3]])
        until(lambda: see(app, 1, t) == ["oneMARKboss#3"] * 4)
        until(lambda: ready(app, 1, t))
        app.prep.own(n, "B1", "share")
        k = len(e.calls)
        look(app, mei, t, pages=[[0, 1, 2, 3]])
        time.sleep(0.3)
        check("換成共用的就算數，不會照全家的提示詞又做一次", see(app, mei, t) == ["oneMARKboss#3"] * 4 and len(e.calls) == k and ready(app, mei, t), (see(app, mei, t), len(e.calls) - k))
        app.prompts.save("B1", PAIR, "Rewrite MARKhome2", True, 0)
        app.rewriter.edited("B1", PAIR)
        e.turn = 4
        look(app, mei, t, pages=[[0, 1, 2, 3]])
        until(lambda: see(app, mei, t) == ["oneMARKhome2#4"] * 4)
        check("之後全家的再說要重做：照做", see(app, mei, t) == ["oneMARKhome2#4"] * 4, see(app, mei, t))

        # 過了 30 天：換不回來，做好的還在
        app.db.run("UPDATE rewrite_own SET shared_at=shared_at-?", (KEEP_S + 9,))
        app.db.run("UPDATE rewrite_bin SET gone_at=gone_at-?", (KEEP_S + 9,))
        app.prep.recount()
        shown = app.prep.status()["detail"][n]["mine"]
        app.prep.own(n, "B1", "unshare")
        check("過了 30 天就換不回來", shown == {} and see(app, mei, t) == ["oneMARKhome2#4"] * 4, (shown, see(app, mei, t)))
    finally:
        app.close()


def chinese(tmp):
    """翻譯、查字：自己的不寫進大家的；改譯名連自己那一份一起換。"""
    app, e, (mei,) = start(tmp, "chinese")
    W, P = app.words, app.prompts
    try:
        t = ["Rosamund walked to the quiet village near the river. She carried a silver lantern home."]
        path = fx.epub(tmp / "names.epub", title="Names", raw=[f"<p>{t[0]}</p>"])
        for p in (1, mei):
            with who.acting(p), open(path, "rb") as f:
                n = app.books.add_file(f, path.stat().st_size, path.name)["id"]
        s = segment.sentences(t[0], EN)
        with who.acting(mei):
            P.save("ZH", PAIR, "Translate MARKzh", False)
            app.rewriter.edited("ZH", PAIR)
        look(app, mei, t, show=["zh"], pages=[[0]], book_id=n)
        until(lambda: ready(app, mei, t))
        from graded_reader.words import zh_key
        said = lambda p, name="zh", k=zh_key(s[1], EN): app.prep._as(p, lambda: (W.answer(name, k) or {}).get("zh"))
        check("自己翻的：自己的整句卡片用得到，別人的沒有", (said(mei) or "").startswith("oneMARKzh#1") and said(1) is None, (said(mei), said(1)))
        e.turn = 2
        look(app, 1, t, show=["zh"], pages=[[0]], book_id=n)
        until(lambda: ready(app, 1, t))
        check("別人翻好的不會蓋掉自己的", (said(1) or "").startswith("one#2") and (said(mei) or "").startswith("oneMARKzh#1"), (said(1), said(mei)))
        # 查字
        ask = lambda p, word: app.prep._as(p, lambda: W.sense(word, s[1], "", app.rewriter, PAIR)["zh"])
        check("還沒改提示詞：大家用同一個回答", ask(1, "lantern") == "one#2" == ask(mei, "lantern") and app.db.one("SELECT count(*) n FROM answer WHERE kind LIKE 'sense%'")["n"] == 1)
        with who.acting(mei):
            P.save("SENSE", PAIR, "Sense MARKsense", False)
        e.turn = 3
        check("留著：問過的照舊", ask(mei, "lantern") == "one#2")
        check("沒問過的用自己的提示詞問，別人的另外問", ask(mei, "silver") == "oneMARKsense#3" and ask(1, "silver") == "one#3" and ask(mei, "silver") == "oneMARKsense#3", (ask(mei, "silver"), ask(1, "silver")))
        with who.acting(mei):
            P.save("SENSE", PAIR, "Sense MARKnew", True)
        e.turn = 4
        check("要重做：下次查到再問，別人的不動", ask(mei, "lantern") == "oneMARKnew#4" and ask(1, "lantern") == "one#2", (ask(mei, "lantern"), ask(1, "lantern")))
        # 單詞本
        for p in (1, mei):
            with who.acting(p):
                W.add({"word": "zorkle", "sentence": "He sat on the zorkle.", "book_id": n})
        job = {}
        for _ in range(8):
            j = W.idle_job("one", [1, mei])
            if not j:
                break
            j[2](f"補{len(job)}{''.join(re.findall(r'MARK[a-z]+', j[0][0]['content']))}")
            job[len(job)] = j
        got = {p: app.prep._as(p, lambda: [(x["zh"]) for x in W.all() if x["word"] == "zorkle"]) for p in (1, mei)}
        check("閒著時補的：各用各的提示詞，不會一直補", len(job) < 8 and "MARK" not in got[1][0] and "MARKnew" in got[mei][0], (got, len(job)))
        k = zh_key("He sat on the zorkle.", EN)
        d = app.prep._as(mei, lambda: W.detail(W.all()[0]["id"]))
        check("單詞本的句子不會重複列", len(d) == 1 and d[0]["zh"] and "MARKnew" in d[0]["sense"], d)
        check("句子的中文只補一次", app.db.one("SELECT count(*) n FROM answer WHERE key=?", (k,))["n"] == 1)

        # 改譯名
        app.names.add(n, "Rosamund")
        app.names.set(n, "Rosamund", "蘿莎蒙")
        texts = [json.loads(r["out"])[0] for r in rows(app, "level='ZH'") + own(app, "level='ZH'")]
        check("改譯名：大家的、自己的都換", len(texts) == 2 and all("蘿莎蒙" in x and "Rosamund" not in x for x in texts), texts)
        a = [said(p, "zh", zh_key(s[0], EN)) for p in (1, mei)]
        check("自己的整句卡片也換", all("蘿莎蒙" in x for x in a), a)
        c = app.db.one("SELECT id FROM name_change ORDER BY id DESC")
        app.names.undo(n, c["id"])
        texts = [json.loads(r["out"])[0] for r in rows(app, "level='ZH'") + own(app, "level='ZH'")]
        check("復原譯名也是", all("Rosamund" in x for x in texts), texts)
        # 主人自己翻的換成共用：整句卡片也跟著
        e.turn = 5
        redo(app, 1, t, level="ZH")
        until(lambda: (said(1) or "").startswith("one#5"))
        until(lambda: ready(app, 1, t))
        check("主人自己重翻的，別人查整句還是原本的", app.db.one("SELECT out FROM answer WHERE kind='zh' AND key=?", (zh_key(s[1], EN),))["out"].count("#2") == 1)
        app.prep.own(n, "ZH", "share")
        check("換成共用：整句卡片也換成同一份", app.db.one("SELECT out FROM answer WHERE kind='zh' AND key=?", (zh_key(s[1], EN),))["out"].count("#5") == 1)
        app.prep.own(n, "ZH", "unshare")
        check("換回來也是", app.db.one("SELECT out FROM answer WHERE kind='zh' AND key=?", (zh_key(s[1], EN),))["out"].count("#2") == 1)
    finally:
        app.close()


def doors(tmp):
    """從網址進來：別人的平板改自己的提示詞、重做、換成共用只有主人。"""
    from test_lan import ask
    app, e, (mei,) = start(tmp, "doors")
    pc = make_server(app, 0)
    serve_in_background(pc)
    here = lambda m, p, body=None: (lambda s, d, h: (s, json.loads(d)))(*ask("127.0.0.1", pc.server_port, m, p, body))
    try:
        app.lan.set(True)
        host, port = app.lan.info()["urls"][0][7:-1].split(":")
        tokens = {p: app.lan.pair("", app.lan.invite(p)["code"], "", False)[0] for p in (1, mei)}
        go = lambda p, m, path, body=None: (lambda s, d, h: (s, json.loads(d)))(*ask(host, int(port), m, path, body, cookie=tokens[p]))
        n, t = book(app, tmp, "Alpha", chapters=1, paras=2)
        look(app, 1, t, pages=[[0, 1]], book_id=n)
        until(lambda: ready(app, 1, t))
        s, d = go(mei, "GET", "/api/prompts")
        base = d["prompts"]["B1"]["text"]
        check("別人的平板看得到提示詞，寫著改的只給自己", s == 200 and d["owner"] is False and d["many"] is True and not d["prompts"]["B1"]["mine"], (s, d.get("owner"), d.get("many")))
        check("試改用的那一段不拿別人在讀的書", "chaptera" not in json.dumps(d["sample"]), d["sample"])
        s, d = go(mei, "POST", "/api/prompts", {"kind": "B1", "text": "Rewrite MARKmei"})
        check("沒有他的書做過：不用問要不要重做，直接存給自己", s == 200 and "ask" not in d and d["prompts"]["B1"]["mine"] is True and app.settings.get("prompts") == {}, (s, d.get("ask")))
        check("還原的是全家的那一份", d["prompts"]["B1"]["default"] == base)
        s, _ = go(mei, "POST", "/api/prompts", {"kind": "B1", "text": "Rewrite MARKall", "for": "all", "redo": False})
        check("別人不能改全家的", s == 403 and app.settings.get("prompts") == {}, s)
        s, d = go(mei, "POST", "/api/prompts/try", {"kind": "B1", "text": "Rewrite MARKtry", "passage": "The river was quiet."})
        check("可以先試", s == 200 and "MARKtry" in d["out"][0], (s, d))
        s, d = here("POST", "/api/prompts", {"kind": "B1", "text": "Rewrite MARKboss", "for": "me"})
        check("主人只改自己的：先問舊的", s == 200 and d.get("ask", {}).get("old") == 2, d)
        s, d = here("POST", "/api/prompts", {"kind": "B1", "text": "Rewrite MARKboss", "for": "me", "redo": True})
        check("存在主人自己那一份", s == 200 and app.settings.get("prompts") == {} and "MARKboss" in app.prompts.text("B1", PAIR, 1) and "MARK" not in app.prompts.text("B1", PAIR, 0))
        e.turn = 2
        look(app, 1, t, pages=[[0, 1]], book_id=n)
        until(lambda: see(app, 1, t) == ["oneMARKboss#2"] * 2)
        until(lambda: ready(app, 1, t))
        with who.acting(mei):
            book(app, tmp, "Alpha", chapters=1, paras=2)
        s, d = go(mei, "POST", "/api/rewrite/get", {"keys": [key(x) for x in t], "level": "B1", "book_id": n})
        check("從網址拿到的也是各人的", s == 200 and all(x["out"][0].startswith("one#1") for x in d["paras"].values()), d)
        look(app, mei, t, pages=[[0, 1]], book_id=n)
        s, _ = go(mei, "POST", "/api/rewrite/redo", {"keys": [key(t[0])], "level": "B1", "book_id": n, "kind": "redo"})
        check("別人的平板按重做：主人的不變", s == 200 and until(lambda: see(app, mei, t)[0] == "oneMARKmei#2") and see(app, 1, t)[0] == "oneMARKboss#2", (see(app, mei, t), see(app, 1, t)))
        until(lambda: app.rewriter._running is None)
        app.prep._again()
        check("換成共用只有主人可以", go(mei, "POST", f"/api/books/{n}/own/B1/share")[0] == 400 and see(app, 1, t)[0] == "oneMARKboss#2")
        until(lambda: app.prep.status()["detail"].get(n, {}).get("mine"))
        s, d = go(1, "POST", f"/api/books/{n}/own/B1/share")
        check("主人的平板也可以換", s == 200 and app.db.one("SELECT count(*) n FROM rewrite WHERE prompt=?", (app.prompts.version("B1", PAIR, whose=1),))["n"] == 2 and d["detail"][str(n)]["mine"] == {"B1": [0, 0, 2]}, (s, d.get("detail")))
        s, d = go(mei, "DELETE", f"/api/books/{n}/own/B1")
        check("別人刪掉自己的、復原", s == 200 and see(app, mei, t)[0] == "oneMARKboss#2" and go(mei, "POST", f"/api/books/{n}/own/B1/restore")[0] == 200 and see(app, mei, t)[0] == "oneMARKmei#2", see(app, mei, t))
        here("POST", f"/api/books/{n}/own/B1/unshare")
        s, d = here("POST", "/api/prompts", {"kind": "B1", "text": "Rewrite MARKhome", "for": "all", "redo": True})
        check("主人改大家的：自己那一份讓開，自己也看得到新的", s == 200 and "MARKhome" in app.prompts.text("B1", PAIR, 1) and app.settings.get("prompts_mine") == {} and "MARKmei" in app.prompts.text("B1", PAIR, mei))
        e.turn = 3
        look(app, 1, t, pages=[[0, 1]], book_id=n)
        check("主人的跟著重做", until(lambda: see(app, 1, t) == ["oneMARKhome#3"] * 2), see(app, 1, t))
    finally:
        pc.shutdown()
        pc.server_close()
        app.close()


def pages(c):
    """主人在電腦上、小美用平板：各看各的，換成大家共用。"""
    app, ok, pg, js = c.app, c.ok, c.pg, c.js
    mei = app.people.add("小美")
    path = fx.rich_epub(c.tmp / "a.epub", unique=True)
    n = c.add(path)
    with who.acting(mei):
        c.add(path)
    app.start_engine()
    until(lambda: app.engine.ready)
    app.lan.set(True)
    base = app.lan.info()["urls"][0].rstrip("/")
    ctx = c.br.new_context(viewport={"width": 1100, "height": 800}, locale="zh-TW")
    ctx.add_cookies([{"name": "gr_device", "value": app.lan.pair("", app.lan.invite(mei)["code"], "iPad", True)[0], "url": base}])
    tab = ctx.new_page()
    tab.set_default_timeout(8000)
    tab.set_default_navigation_timeout(30000)
    tab.on("pageerror", lambda e: "ResizeObserver" in str(e) or c.errs.append(str(e)))
    tab.on("console", lambda m: c.errs.append(f"平板 {m.text} {m.location.get('url')}") if m.type == "error" and "calibre/books" not in m.location.get("url", "") else None)

    def read(page, at):
        page.goto(f"{at}/read/{n}")
        page.wait_for_function("window.__gr?.flow?.ch?.paras", timeout=15000)
    c.open(n)
    read(tab, base)
    ready_ = "(() => { const f = __gr.flow, s = f.state(); return s.kind === 'ok' && !s.ring; })()"
    green = "(() => { const s = __gr.flow.state(); return s.ring === 'ok' || s.ring?.kind === 'ok' || !!s.ready || JSON.stringify(s).includes('green') })()"
    swap = "() => { __gr.flow.swap(); __gr.flow.update(); }"
    said = "() => { const f = __gr.flow; return JSON.stringify(f.pages[0].map((i) => f.outOf(i) ?? '')); }"
    def settle(page):
        return until(lambda: (page.evaluate(swap), page.evaluate(ready_))[1], 15)
    ok("兩邊都改寫好了", settle(pg) and settle(tab))
    # 小美用自己的提示詞
    tab.goto(base + "/")
    tab.get_by_role("button", name="設定", exact=True).click()
    tab.get_by_role("button", name="編輯提示詞").click()
    box, big = tab.locator("dialog").last, lambda: tab.locator("dialog").last.inner_text()
    until(lambda: "可以改的部分" in big())
    ok("平板上可以改提示詞，寫著只給自己用", "你改的只有你自己用" in big(), big()[:300])
    text = tab.locator("#q-text")
    old = text.input_value()
    text.fill(old + "\nMARK77")
    c.shot("own_prompt_before")
    tab.locator("dialog").last.get_by_role("button", name="儲存", exact=True).click()
    ok("別人存：不問給誰用，只問舊的要不要重做", until(lambda: "以前做好的要重做嗎" in big()), big()[:200])
    tab.locator("dialog").last.get_by_role("button", name="重做", exact=True).click()
    ok("存好了", until(lambda: "存好了" in big()) and "MARK77" in app.prompts.text("B1", PAIR, mei) and "MARK" not in app.prompts.text("B1", PAIR, 0), big()[-200:])
    if c.shots:
        tab.screenshot(path=str(c.shots / f"{c.name}_own_prompt_tablet.png"))
    read(tab, base)
    ok("平板上換成自己的，電腦上沒有變", until(lambda: (tab.evaluate(swap), "MARK77" in tab.evaluate(said))[1], 15) and "MARK77" not in js(said) and js(ready_), (tab.evaluate(said)[:200], js(said)[:200]))
    settle(tab)

    # 主人重新改寫，再換成大家共用
    count = len(own(app, "person=1"))
    js("() => { __gr.flow.redo(); }")
    ok("主人按重新改寫：存在自己那一份", until(lambda: len(own(app, "person=1")) > count, 15))
    settle(pg)
    pg.goto(c.base + "/")
    pg.locator(".gr-trio-set").first.click()
    dialog = pg.locator("dialog").last
    ok("書架：列出只有自己看得到的", until(lambda: "只有你看得到的" in dialog.inner_text()) and dialog.get_by_role("button", name="給大家用").count() == 1, dialog.inner_text())
    dialog.get_by_role("button", name="給大家用").scroll_into_view_if_needed()
    c.shot("own_part")
    press = lambda name: dialog.get_by_role("button", name=name).last.click()
    dialog.get_by_role("button", name="你自己那一份改寫 B1給大家用").click()
    ok("給大家用：寫著可以換回來，焦點在那一顆", until(lambda: "給大家用了，30 天內可以換回來" in dialog.inner_text()) and own(app, "person=1 AND shared_at IS NULL") == [] and until(lambda: js("document.activeElement.textContent") == "換回來"), js("document.activeElement.outerHTML")[:200])
    c.shot("own_shared")
    dialog.get_by_role("button", name="改寫 B1換回原本的").click()
    ok("換回來", until(lambda: own(app, "person=1 AND shared_at IS NOT NULL") == []) and until(lambda: dialog.get_by_role("button", name="給大家用").count() == 1))
    dialog.get_by_role("button", name="刪掉你自己那一份改寫 B1").click()
    ok("刪掉自己那一份：大家的還在", until(lambda: "段刪掉了，30 天內可以復原" in dialog.inner_text()) and len(rows(app, "level='B1'")) > 0 and all(r["gone_at"] for r in own(app, "person=1")), dialog.inner_text())
    dialog.get_by_role("button", name="復原你自己那一份改寫 B1").click()
    ok("復原", until(lambda: not any(r["gone_at"] for r in own(app, "person=1"))) and until(lambda: dialog.get_by_role("button", name="給大家用").count() == 1))
    pg.keyboard.press("Escape")

    # 主人存提示詞：先問給誰用
    pg.get_by_role("button", name="設定", exact=True).click()
    c.tab("model")
    pg.get_by_role("button", name="編輯提示詞").click()
    top = lambda: pg.locator("dialog").last
    until(lambda: pg.locator("#q-text").count() == 1)
    pg.locator("#q-text").fill(old + "\nMARKboss")
    top().get_by_role("button", name="儲存", exact=True).click()
    ok("主人存：先問給誰用", until(lambda: "給誰用" in top().inner_text()), top().inner_text()[:200])
    c.shot("own_whose")
    top().get_by_role("button", name="只有我", exact=True).click()
    ok("再問舊的", until(lambda: "以前做好的要重做嗎" in top().inner_text()))
    top().get_by_role("button", name="留著", exact=True).click()
    ok("只有主人用的，選單上寫著", until(lambda: "（只有你用）" in js("document.querySelector('#q-kind').textContent")) and "MARKboss" in app.prompts.text("B1", PAIR, 1) and "MARK" not in app.prompts.text("B1", PAIR, 0) and "只有你自己用的" in top().inner_text(), js("document.querySelector('#q-kind').textContent"))
    c.shot("own_mine")
    top().get_by_role("button", name="還原", exact=True).click()
    ok("還原填回大家用的那一份", pg.locator("#q-text").input_value() == old and "大家用的那一份" in top().inner_text())
    ctx.close()


def browsers():
    import test_flow as tf
    from test_position import BAD as MORE
    if tf.SHOTS:
        tf.SHOTS.mkdir(parents=True, exist_ok=True)
    with tf.sync_playwright() as pw:
        for name in tf.ENGINES:
            begin = time.time()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                c = tf.Case(pw, name, pathlib.Path(t))
                c.shots = tf.SHOTS
                try:
                    pages(c)
                    wrong = [e for e in c.errs if not "/api/calibre/books" in e]   # 沒有選書庫
                    c.ok("沒有錯誤訊息", not wrong, wrong[:4])
                except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    if MORE is not BAD:
        BAD.extend(MORE)


PARTS = (alone, again, both, words_of_mine, ahead, share, chinese, doors)
MUTANTS = [
    ("", "", "", ""),   # 對照：什麼都沒改壞，要全部通過
    ("rewrite.py", 'apart = o.text or kind != "retry" and len(who.everyone(self.db)) > 1', "apart = True", "一個人按重做：換掉共用的那一份"),
    ("rewrite.py", 'apart = o.text or kind != "retry" and len(who.everyone(self.db)) > 1', "apart = False", "別人看到的沒變"),
    ("rewrite.py", "own = me if apart or k in o.keys or k in o.old else 0", "own = me if apart else 0", "自己那一份按重試：換自己的"),
    ("rewrite.py", "for person in [own] if own else self.hub.people():", "for person in self.hub.people():", "做好了只告訴自己的頁面"),
    ("rewrite.py", "if own or key not in o.keys and key not in o.old and self._done(", "if own or self._done(", "共用的換了，不會蓋掉有自己那一份的人的畫面"),
    ("rewrite.py", "                if self._whose(p[\"key\"], level, plan.pair, plan.person) != own:\n                    break  # 一批只做", "                if False:\n                    break  # 一批只做", "只重做舊的：以前做的換自己的，沒做過的給大家"),
    ("rewrite.py", "status=status, reason=reason, person=own)", "status=status, reason=reason)", "紀錄寫著是誰自己的"),
    ("export.py", 'OURS = f"{MINE} AND person IN (0, me())"', "OURS = MINE", "匯出紀錄：別人自己重做的不在裡面"),
    ("rewrite.py", 'have = self._partial.get((p["key"], lv, self._whose(p["key"], lv, plan.pair, plan.person)), {})', 'have = next((v for k, v in self._partial.items() if k[:2] == (p["key"], lv)), {})', "進度各算各的：別人做到一半的不算我的"),
    ("rewrite.py", "system = self.prompts.system(level, plan.pair, whose=own)", "system = self.prompts.system(level, plan.pair)", "留著：已經有的照看，沒做過的用自己的提示詞做"),
    ("rewrite.py", "if o.text or key in o.old or (key, level, person) in self._forced:", "if key in o.old or (key, level, person) in self._forced:", "用自己的提示詞做的別人看不到"),
    ("rewrite.py", "return person if o.only and key in self._have.get((pair.id, level), ()) else 0", "return person if o.only else 0", "只重做舊的：以前做的換自己的，沒做過的給大家"),
    ("rewrite.py", "return person if o.only and key in self._have.get((pair.id, level), ()) else 0", "return 0", "只重做舊的：以前做的換自己的，沒做過的給大家"),
    ("rewrite.py", "self.plus = store.made(level, only) - self.old if text or only else None", "self.plus = None", "要重做：全部用自己新的，別人的不動"),
    ("prompts.py", "for x in dict.fromkeys((who.me() if whose is None else whose, 0)):", "for x in (0,):", "自己的提示詞：查的順序是自己的、全家的、原本的"),
    ("prompts.py", "            whose = 0 if who.me() == who.FIRST else who.me()\n", "            whose = 0\n", "全家的沒有變"),
    ("prompts.py", "base = self.text(kind, pair, 0) if whose else default(kind, pair)", "base = default(kind, pair)", "改回跟全家一樣：以後跟著全家的"),
    ("prep.py", 'if rewriter.has(k, kind, self.pair, person))', "if rewriter.has(k, kind, self.pair, 1))", "改了要重做：自己的從頭算，別人的照舊"),
    ("prep.py", "back, shared=not others)", "back)", "刪掉：別人也在看，共用的留著，自己那一份收起來"),
    ("rewrite.py", "for own in (0, me) if shared else (me,):\n                (self.store.undrop", "for own in (0,) if shared else (me,):\n                (self.store.undrop", "只有自己有這本：都刪掉"),
    ("rewrite.py", "DO UPDATE SET out=excluded.out, at=excluded.at, gone_at=NULL, shared_at=NULL", "DO UPDATE SET out=excluded.out, at=excluded.at", "刪掉之後又重做：看得到新的"),
    ("prep.py", "            if who.me() != who.FIRST:\n                raise BadChoice", "            if False:\n                raise BadChoice", "別人不能換成大家的"),
    ("prep.py", 'self._remade(book_id, kind, keys, everyone="share" in do)', "pass", "開著的書跟著換"),
    ("rewrite.py", "rewrite_bin WHERE person IS NULL AND level=? AND key IN ({})\", keys, level)}\n        return gone", "rewrite_bin WHERE level=? AND key IN ({})\", keys, level)}\n        return gone", "書架不會以為是刪掉的，寫著可以換回來"),
    ("rewrite.py", "AND o.prompt=rewrite.prompt AND o.shared_at>?))\",", "AND o.prompt=rewrite.prompt AND 0 AND o.shared_at>?))\",", "換成共用的就算數，不會照全家的提示詞又做一次"),
    ("rewrite.py", "(only, who.FIRST, self.prompts.since(level, pair))", "(only, who.FIRST, 0)", "之後全家的再說要重做：照做"),
    ("rewrite.py", 'elif r["shared_at"] > time.time() - KEEP_S:', "else:", "過了 30 天就換不回來"),
    ("rewrite.py", "self.on_chinese(sents, out, job[\"model\"], version, plan.pair, own)", "self.on_chinese(sents, out, job[\"model\"], version, plan.pair)", "自己翻的：自己的整句卡片用得到，別人的沒有"),
    ("words.py", "return who.me() if any(self.prompts.apart(kind, pair, who.me())) else 0", "return 0", "沒問過的用自己的提示詞問，別人的另外問"),
    ("words.py", "pair, whose=r[\"person\"]), r[\"surface\"]", "pair), r[\"surface\"]", "閒著時補的：各用各的提示詞，不會一直補"),
    ("names.py", ' | {"rewrite_own": ("key", "level", "model", "prompt", "person")}', "", "改譯名：大家的、自己的都換"),
    ("names.py", "AND (kind=? OR kind GLOB ?)\", (key, kind, f\"{kind}@*\"))", "AND kind=?\", (key, kind))", "自己的整句卡片也換"),
    ("prep.py", "if kind == b[\"pair\"].tag and self.rewriter.on_chinese:", "if False:", "換成共用：整句卡片也換成同一份"),
    ("server.py", "    if not mine and not owner:\n", "    if False:\n", "別人不能改全家的"),
    ("server.py", " AND {export.MINE}", "", "試改用的那一段不拿別人在讀的書"),
    ("server.py", "return keys & app.prep.reading() if mine else keys", "return keys", "沒有他的書做過：不用問要不要重做，直接存給自己"),
    ("server.py", "        if redo and not mine:", "        if False:", "主人的跟著重做"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            root = pathlib.Path(t)
            shutil.copytree(ROOT / "graded_reader", root / "graded_reader", ignore=shutil.ignore_patterns("__pycache__"))
            for d in ("packs", "web", "ui", "build"):
                os.symlink(ROOT / d, root / d)
            if old:
                p = root / "graded_reader" / file
                s = p.read_text(encoding="utf-8")
                assert s.count(old) == 1, (file, old, s.count(old))
                p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__, "--no-pages"], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, encoding="utf-8", timeout=400)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return (want in fails) if old else r.returncode == 0, want or "對照", fails, r.stderr[-300:]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(caught.marking(one), caught.left([m for m in MUTANTS if not ONLY or not m[1] or any(x in m[3] for x in ONLY.split("|"))])))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        for part in PARTS:
            if os.environ.get("PART") and part.__name__ not in os.environ["PART"].split(","):
                continue
            try:
                part(pathlib.Path(t).resolve())
            except Exception as e:  # noqa: BLE001 — 一組壞了，其他的照樣要知道
                __import__("traceback").print_exc()
                check(f"{part.__name__} 沒有丟例外", False, e)
    if "--no-pages" not in sys.argv and not os.environ.get("PART"):
        browsers()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
