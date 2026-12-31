"""好幾個模型一起做（rewrite.py 的 Lane、Seat，prep.py 的一章一個模型）：python3 tests/test_lanes.py [--mutants]
模型是假的，直接接在排程上，不開 llama-server。"""
import json
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
import fixtures as fx  # noqa: E402
from graded_reader import segment  # noqa: E402
from graded_reader import server as srv  # noqa: E402
from graded_reader.llm import Cancelled, Down  # noqa: E402
from graded_reader.packs import PAIR  # noqa: E402

BAD = []
EN = PAIR.book


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print(f"FAIL {name}  {got!r}"[:700], flush=True)
    elif "-v" in sys.argv:
        print("ok  ", name)


def until(fn, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.01)
    return fn()


class Call:
    def __init__(self, engine, messages):
        self.engine, self.text_in, self.cancelled, self.finish, self.timings = engine, messages[-1]["content"], False, None, {}
        self.lines = re.findall(r"^\[(\d+)\] (.+)$", self.text_in, re.M)
        self.begin, self.end = time.monotonic(), None
        engine.calls.append(self)

    def cancel(self):
        self.cancelled = True

    def stream(self):
        e = self.engine
        try:
            for n, t in self.lines or [("", "answer")]:
                left = time.monotonic() + e.delay
                while time.monotonic() < left:
                    if self.cancelled:
                        raise Cancelled()
                    if e.broken:
                        raise Down("斷線了", 60)
                    time.sleep(0.002)
                yield f"[{n}] {e.model} {t}\n" if n else e.model
            self.finish = "stop"
        finally:
            self.end = time.monotonic()

    def text(self):
        return "".join(self.stream())


class Engine:
    outside, version, id = False, "fake", None

    def __init__(self, app, model, delay=0.01):
        self.model, self.delay, self.journal, self.calls, self.state, self.broken = model, delay, app.journal, [], "ready", False

    ready = property(lambda self: self.state == "ready")

    def call(self, messages, max_tokens, note=None):
        return Call(self, messages)

    def down(self, e):
        self.state = "error"

    def hung(self):
        pass

    def pause(self):
        pass
    start = stop = say_none = pause

    def snapshot(self):
        return {"state": self.state, "message": "", "model": self.model, "source": None}


WORDS = "river morning garden window letter station winter bottle candle farmer silver teacher village kitchen market shoulder picture ladder pocket thunder".split()


def sentence(c, p, s):
    a, b, d = (WORDS[(c * 7 + p * 3 + s * 5 + k * 11) % 20] for k in range(3))
    return f"The {a} near the {b} was quiet when chapter{'abcdefgh'[c]} part{'abcdefghijklmnopqrst'[p]} brought another {d} home."


def book(app, tmp, name, chapters=4, paras=8):
    raw = ["".join(f"<p>{' '.join(sentence(c, p, s) for s in range(3))}</p>" for p in range(paras)) for c in range(chapters)]
    raw = [r.replace("another", f"another {name.lower()}") for r in raw]
    path = fx.epub(tmp / f"{name}.epub", title=name, raw=raw)
    with open(path, "rb") as f:
        n = app.books.add_file(f, path.stat().st_size, path.name)["id"]
    texts = [" ".join(sentence(c, p, s) for s in range(3)).replace("another", f"another {name.lower()}") for c in range(chapters) for p in range(paras)]
    return n, texts


def app_of(tmp, *models, prep=False):
    app = srv.App(tmp)
    app.settings.update({"setup_done": True, "prep": prep, "dwell_ms": 0, "near_levels": 0, "batch_words": 100, "mode": "rewrite"})
    engines = [Engine(app, m) for m in models]
    app.rewriter.use(engines[0])
    until(lambda: app.rewriter.engine is engines[0])
    lanes = [app.rewriter.lanes[0], *(app.rewriter.join(e) for e in engines[1:])]
    return app, engines, lanes


def plan(texts, client="p", pages=None, level="B1", book_id=None):
    return {"client": client, "book_id": book_id, "title": "T", "level": level, "show": ["simple"], "now": True,
            "paras": [{"text": t, "chapter": "c"} for t in texts], "pages": pages or [[i] for i in range(len(texts))]}


def rows(app, where="1=1"):
    return app.db.all(f"SELECT * FROM rewrite WHERE {where}")


def twice(engines):
    """同一句被送過幾次以上。"""
    seen = {}
    for e in engines:
        for c in e.calls:
            for _, t in c.lines:
                seen[t] = seen.get(t, 0) + 1
    return {t: n for t, n in seen.items() if n > 1}


def overlap(a, b):
    return any(x.begin < y.end and y.begin < x.end for x in a.calls for y in b.calls if x.end and y.end)


def together(tmp):
    """兩個一樣的模型一起做整本：同時在做、沒有一句做兩次、全部做完。"""
    app, (a, b), _ = app_of(tmp / "together", "same", "same")
    try:
        n, texts = book(app, tmp, "Alpha")
        system = app.prompts.system
        app.prompts.system = lambda *a, **k: time.sleep(0.03) or system(*a, **k)  # 挑好到開始送之間拉長，看別條線會不會挑到同一段
        app.set_prep(True)
        done = until(lambda: app.prep.status()["state"] == "done", 30)
        check("整本做完", done and len(rows(app, "level='B1'")) == len(texts), (app.prep.status()["state"], len(rows(app))))
        check("兩個都有做、而且同時", a.calls and b.calls and overlap(a, b), (len(a.calls), len(b.calls)))
        check("沒有一句做兩次", not twice([a, b]), list(twice([a, b]).items())[:2])
        order = [segment.key_of(t, EN) for t in texts]
        got = {r["key"]: json.loads(r["out"]) for r in rows(app)}
        check("每一句都放在對的位置", all(all(o == f"same {s}" for o, s in zip(got[k], segment.sentences(t, EN))) and len(got[k]) == 3 for k, t in zip(order, texts)), next(iter(got.items())))
    finally:
        app.close()


def chapters(tmp):
    """模型不同：一章只用同一個。"""
    app, (a, b), _ = app_of(tmp / "chapters", "one", "two")
    try:
        n, texts = book(app, tmp, "Bravo", chapters=6)
        app.set_prep(True)
        until(lambda: app.prep.status()["state"] == "done", 30)
        by = {r["key"]: r["model"] for r in rows(app)}
        used = [{by.get(segment.key_of(t, EN)) for t in texts[c * 8:c * 8 + 8]} for c in range(6)]
        check("一章只用同一個模型", all(len(u) == 1 for u in used), used)
        check("兩個模型都有做", {m for u in used for m in u} == {"one", "two"}, used)
        check("同時在做", overlap(a, b))
    finally:
        app.close()


def leaving(tmp):
    """做到一半有一台不見了：寫好的留著，剩下的別台做完，一段裡沒有兩個模型。"""
    app, (a, b), lanes = app_of(tmp / "leaving", "one", "two")
    try:
        n, texts = book(app, tmp, "Charlie")
        b.delay = 0.05
        app.set_prep(True)
        until(lambda: len(rows(app, "model='two'")) >= 1 and lanes[1].running)
        kept = len(rows(app, "model='two'"))
        b.delay = 3
        until(lambda: lanes[1].call and not lanes[1].call.cancelled and time.monotonic() - lanes[1].call.begin < 0.5)
        app.rewriter.leave(lanes[1])
        check("離開就停手", until(lambda: not lanes[1].thread.is_alive(), 1) and lanes[1] not in app.rewriter.lanes)
        until(lambda: app.prep.status()["state"] == "done", 30)
        check("剩下的別台做完", len(rows(app, "level='B1'")) == len(texts), len(rows(app)))
        check("它做好的留著", len(rows(app, "model='two'")) >= kept)
        mixed = [r for r in rows(app) if any(not o.startswith(r["model"] + " ") for o in json.loads(r["out"]))]
        check("一段裡沒有混兩個模型", not mixed, mixed[:1])
    finally:
        app.close()


def broken(tmp):
    """斷線的那台不擋別台，也不算那一段失敗。"""
    app, (a, b), lanes = app_of(tmp / "broken", "one", "two")
    try:
        n, texts = book(app, tmp, "Delta")
        b.delay = 0.05
        app.set_prep(True)
        until(lambda: lanes[1].running and lanes[1].call)
        b.broken = True
        check("斷線的停下來", until(lambda: b.state == "error", 3))
        until(lambda: app.prep.status()["state"] == "done", 30)
        check("斷線的那幾段別台做完", len(rows(app, "level='B1'")) == len(texts) and not app.rewriter._fails, (len(rows(app)), app.rewriter._fails))
    finally:
        app.close()


def half(tmp):
    """一段寫到一半換別的模型接手：從頭寫。"""
    app, (a, b), lanes = app_of(tmp / "half", "one", "two")
    try:
        long = " ".join(sentence(0, 0, s) for s in range(8))
        a.delay = b.delay = 0.05
        a.state = "off"
        app.rewriter.set_plan(plan([long]))
        until(lambda: any(len(v) >= 3 for v in app.rewriter._partial.values()))
        b.broken = True
        until(lambda: b.state == "error")
        a.state = "ready"
        app.rewriter.wake()
        until(lambda: app.rewriter._partial.get((segment.key_of(long, EN), "B1", 0), {}).get(0, "").startswith("one "))
        app.rewriter.ask([{"role": "user", "content": "what"}])  # 接手之後才寫一句又被打斷：剩下的不能拿別台的來湊
        out = until(lambda: rows(app))
        check("接手的第一次就整段都送", len(a.calls[0].lines) == 8, len(a.calls[0].lines))
        check("接手的從頭寫，不混兩個模型", out and out[0]["model"] == "one" and all(o.startswith("one ") for o in json.loads(out[0]["out"])), out)
    finally:
        app.close()


def readers(tmp):
    """兩台裝置同時看書：各自的頁都有人做、輪流，各自只收到自己的進度。"""
    app, (a,), _ = app_of(tmp / "readers", "one")
    try:
        qs = {c: app.hub.join(c) for c in ("pc", "pad")}
        app.settings.update({"pages_first": 4})
        mine = [" ".join(sentence(1, p, s) for s in range(8)) for p in range(8)]   # 一段超過一批的量，一次只會送一段
        yours = [" ".join(sentence(2, p, s) for s in range(8)) for p in range(8)]
        app.rewriter.set_plan(plan(mine, "pc"), 0)
        app.rewriter.set_plan(plan(yours, "pad"), 7)
        done = lambda t: segment.key_of(t, EN) in {r["key"] for r in rows(app)}
        until(lambda: done(mine[0]) and done(yours[0]), 6)
        check("兩邊眼前的頁都先做", done(mine[0]) and done(yours[0]) and len(rows(app)) <= 4, len(rows(app)))
        until(lambda: all(map(done, mine[:5] + yours[:5])), 20)
        who = [("pc" if any(t in s for s in mine) else "pad") for c in a.calls for _, t in c.lines[:1]]
        check("一樣急的輪流", len(who) >= 10 and all(x != y for x, y in zip(who[1:9], who[2:10])), who)  # 第一件送出時另一台還沒說看到哪裡
        got = {}
        for c, q in qs.items():
            got[c] = []
            while True:
                try:
                    got[c].append(q.get_nowait())
                except queue.Empty:
                    break
        want = {c: app.rewriter.progress_of(c) for c in qs}
        app.rewriter.set_plan(plan(mine[:1], "pc", level="A2"), 0)
        until(lambda: rows(app, "level='A2'"))
        levels = []
        while True:
            try:
                levels.append(qs["pad"].get_nowait())
            except queue.Empty:
                break
        check("都收得到自己的進度", all([e for e in got[c] if e["type"] == "progress"] for c in qs) and all(want.values()))
        check("收不到別人的進度", not [e for e in levels if e["type"] == "progress" and e["level"] == "A2"], levels[-3:])
        check("沒說過看到哪裡的頁沒有進度", app.rewriter.progress_of("nobody") is None)
    finally:
        app.close()


def urgent(tmp):
    """有一條空著時查字、翻頁都不打斷別人；都在忙時請背景的那條讓。"""
    app, (a, b), lanes = app_of(tmp / "urgent", "same", "same")
    try:
        n, texts = book(app, tmp, "Echo", chapters=6)
        a.delay = b.delay = 0.15
        app.set_prep(True)
        until(lambda: all(x.running and x.call for x in lanes))
        begin = time.monotonic()
        got = app.rewriter.ask([{"role": "user", "content": "what"}])
        check("都在忙：查字馬上有人做", got == "same" and time.monotonic() - begin < 0.6, (got, time.monotonic() - begin))
        cut = lambda: [r["reason"] for r in app.db.all("SELECT reason FROM batch WHERE status='interrupted'")]
        until(cut, 2)
        check("只有一條讓開", cut() == ["查字插隊"], cut())
        app.set_prep(False)
        until(lambda: not any(x.running for x in lanes))
        before = len(cut())
        long = " ".join(sentence(3, 1, s) for s in range(8))
        app.rewriter.set_plan(plan([long]))
        until(lambda: any(x.running and x.call for x in lanes))
        app.rewriter.ask([{"role": "user", "content": "what"}])
        until(lambda: rows(app, f"key='{segment.key_of(long, EN)}'"), 5)
        check("有一條空著：不打斷正在做的", len(cut()) == before, cut()[before:])
    finally:
        app.close()


def swapping(tmp):
    """第 0 條換模型來源，不影響別條手上的。"""
    app, (a, b), lanes = app_of(tmp / "swapping", "one", "two")
    try:
        n, texts = book(app, tmp, "Foxtrot")
        a.delay = b.delay = 0.05
        app.set_prep(True)
        until(lambda: all(x.running and x.call for x in lanes))
        call, c = lanes[1].call, Engine(app, "three")
        app.rewriter.use(c)
        until(lambda: app.rewriter.engine is c)
        check("別條不停", not call.cancelled)
        until(lambda: app.prep.status()["state"] == "done", 30)
        check("換了照樣做完", len(rows(app, "level='B1'")) == len(texts) and c.calls, len(rows(app)))
        mixed = [r for r in rows(app) if any(not o.startswith(r["model"] + " ") for o in json.loads(r["out"]))]
        check("換模型時一段裡也沒有混", not mixed, mixed[:1])
        cancelled = threading.Event()
        app.close()
        cancelled.set()
        check("關掉時每一條都停", not any(x.thread.is_alive() for x in lanes))
    finally:
        app.close()


MUTANTS = [
    (None, "", "", ""),
    ("rewrite.py", "return lane is not None and any(x.holds(key, level, own) for x in self.lanes if x is not lane)", "return False", "沒有一句做兩次"),
    ("rewrite.py", "                            lane.running = job  # 放開鎖之前就記好，別條線才不會挑到同一段\n", "                            pass\n", "沒有一句做兩次"),
    ("rewrite.py", "            if self._by.get(x, model) != model:\n", "            if False:\n", "接手的從頭寫"),
    ("rewrite.py", "return self._partial.get(x, {}) if mine else {}", "return self._partial.get(x, {})", "第一次就整段都送"),
    ("rewrite.py", "job.pop(\"seat\").served = self._served", "job.pop(\"seat\")", "一樣急的輪流"),
    ("rewrite.py", "self._seats.setdefault(device, Seat())", "self._seats.setdefault(0, Seat())", "一樣急的輪流"),
    ("rewrite.py", "self.hub.send(\"progress\", to=client, **out)", "self.hub.send(\"progress\", **out)", "收不到別人的進度"),
    ("rewrite.py", "        if any(lane.free for lane in lanes):\n            return\n", "", "不打斷正在做的"),
    ("rewrite.py", "        if found:\n            self._interrupt(why, found)\n", "        if found:\n            self._interrupt(why)\n", "只有一條讓開"),
    ("rewrite.py", "self._interrupt(\"換模型\", self.lanes[0])", "self._interrupt(\"換模型\")", "別條不停"),
    ("rewrite.py", "self._interrupt(\"離開了\", lane)\n            self._cv", "pass\n            self._cv", "離開就停手"),
    ("prep.py", "                if self._taken((b[\"id\"], kind, sec), lane):\n                    continue\n", "", "一章只用同一個模型"),
    ("prep.py", "any(x.engine.ready and x.engine.model == by for x in self.rewriter.lanes if x is not lane)", "True", "剩下的別台做完"),
]


def mutants():
    missed = []
    for f, was, new, want in caught.left(MUTANTS):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            root = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "docs", "tests", "fonts", "__pycache__", "web-old", "ui"))
            if f:
                p = root / "graded_reader" / f
                s = p.read_text(encoding="utf-8")
                assert s.count(was) == 1, (f, s.count(was), was)
                p.write_text(s.replace(was, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__], env={**os.environ, "GR_ROOT": str(root)}, capture_output=True, text=True, encoding="utf-8", timeout=400)
            fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
            good = r.returncode == 0 if not f else any(want in x for x in fails)
            caught.mark((f, was, new, want), good)
            print("抓到" if good and f else "對照通過" if good else "沒抓到", want or "什麼都沒改壞", "" if good else (fails, r.stderr[-400:]), flush=True)
            if not good:
                missed.append(want or "對照")
                if not f:
                    break
    print("反證全部抓到" if not missed else f"沒抓到：{missed}")
    return bool(missed)


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(mutants())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        for part in (together, chapters, leaving, broken, half, readers, urgent, swapping):
            try:
                part(pathlib.Path(t))
            except Exception as e:  # noqa: BLE001 — 一組壞了，其他的照樣要知道
                __import__("traceback").print_exc()
                check(f"{part.__name__} 沒有丟例外", False, e)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
