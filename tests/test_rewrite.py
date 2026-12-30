"""改寫引擎檢查（假的 llama-server）：python3 tests/test_rewrite.py [--mutants] [--real <llama-server> <gguf>]
--real：另外用真的 llama-server 跑一次啟動、串流、中斷、關閉。"""
import http.client
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(HERE)]
import fixtures as fx  # noqa: E402
from test_backend import Client  # noqa: E402

BAD = []


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print(f"FAIL {name}  {got!r}"[:600], flush=True)
    elif "-v" in sys.argv:
        print("ok  ", name)


def until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    return fn()


class Page:
    """假的頁面：開一條事件連線，收到的都記下來。"""
    def __init__(self, port, client):
        self.events = []
        self.con = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        self.con.request("GET", f"/api/events?client={client}")
        self.sock = self.con.sock
        self.r = self.con.getresponse()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while line := self.r.readline():
                if line.startswith(b"data:"):
                    self.events.append(json.loads(line[5:]))
        except (OSError, ValueError, AttributeError):
            pass

    def of(self, kind):
        return [e for e in self.events if e["type"] == kind]

    def close(self):
        self.sock.shutdown(2)


def para(name, sentences=5):
    return " ".join(f"{name} sentence number {i} walks along the quiet river road." .replace("number", "abcdefghijklmnopqrstuvwxyz"[i % 26] * 3) for i in range(sentences))


def units():
    from graded_reader import checks, segment
    from graded_reader.dictionary import Dictionary
    from graded_reader.llm import Numbered
    from graded_reader.packs import EN, PAIR
    from graded_reader.paths import dict_path

    def cut(t):
        return segment.sentences(t, EN)
    texts = json.loads((ROOT / "model-test/test_texts.json").read_text(encoding="utf-8"))["passages"]
    for p in texts:
        by = {}
        for s in p["sentences"]:
            by.setdefault(s["p"], []).append(s["t"])
        check(f"切句跟人工切的一樣 {p['id']}", all(cut(" ".join(v)) == v for v in by.values()))
    for t, want in [
        ("“Stop!” Mr. Bennet cried. “Is it so?” he asked.", 2), ("J. K. Rowling met Dr. Smith at No. 5 St. James St. on Jan. 3.", 1),
        ("It was I. He left at 5 p.m. She came . . . Then nothing... And so on.", 5), ("He said no. Then he left.", 2), ("The U.S. Army came. The 3.5 miles.", 2),
        ("“But it is,” returned she; “for Mrs. Long has been here.”", 1), ("Wait! . . .", 1), ("", 0), ("   ", 0)]:
        check(f"切句 {t[:24]}", len(cut(t)) == want, cut(t))
    a = segment.analyse("😀 Hi there.\n  Bye now all.", EN)
    check("位置照 JavaScript 算", a["sentences"] == [[0, 12], [15, 27]], a)
    check("換行空白不影響段落身分", segment.key_of("a  b\n c", EN) == segment.key_of("a b c", EN) != segment.key_of("a b d", EN))
    check("太短不改寫", not segment.analyse("* * *", EN)["rewrite"] and not segment.analyse("Chapter One", EN)["rewrite"])

    raw = "Sure!\n[1] One. Two.\n[2]Three [3] Four\n[9] extra\n[4]\n[5] Fi"
    for size in (1, 3, 100):
        p, got = Numbered(5), {}
        for i in range(0, len(raw), size):
            got.update(p.feed(raw[i:i + size]))
        got.update(p.finish(False))
        check(f"讀編號，一次 {size} 字", got == {1: "One. Two.", 2: "Three", 3: "Four"} and p.extra == [9], (got, p.extra))
    check("講完的最後一句要算", Numbered(1).feed("[1] End") == {} and (lambda p: (p.feed("[1] End"), p.finish(True))[1])(Numbered(1)) == {1: "End"})

    d = Dictionary(dict_path())
    r = checks.inspect("A2", ["Then Mr. Bennet paid 40 pounds to Jane.", "“Go,” he said."], ["He paid the reluctant man.", None], d, PAIR)
    check("檢查：漏句、人名、數字、引號、超級", r["missing"] == [2] and r["lost_names"] == ["Bennet", "Jane"] and r["lost_numbers"] == ["40"] and r["over_words"] == ["reluctant"], r)
    check("檢查：引號", checks.inspect("A2", ["“Go,” he said."], ['"Go," he said.'], d, PAIR)["quotes_ok"] and not checks.inspect("A2", ["“Go,” he said."], ["“Go, he said."], d, PAIR)["quotes_ok"])
    check("C1 不查字表", "over_level" not in checks.inspect("C1", ["A b c."], ["Reluctant."], d, PAIR))
    d.close()


def run(tmp):
    from graded_reader.packs import PAIR
    from graded_reader import engine as eng, llm, rewrite as rw, server as srv
    eng.RESTART_WAIT_S = 0.05
    ctl = tmp / "ctl.json"
    os.environ["FAKE_CTL"] = str(ctl)

    def control(**kw):
        (tmp / "ctl.tmp").write_text(json.dumps(kw))
        fx.swap(tmp / "ctl.tmp", ctl)
    control(load_s=0.3)

    def log(kind=None):
        p = pathlib.Path(str(ctl) + ".log")
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        return [r for r in rows if kind in r] if kind else rows

    def requests():
        return [r for r in log("request") if not r["warm"]]
    app = srv.App(tmp / "data")
    app.settings.update({"prep": False})
    server = srv.make_server(app)
    srv.serve_in_background(server)
    c = Client(server)

    def state():
        return app.engine.snapshot()["state"]
    page = Page(server.server_port, "p1")
    c("POST", "/api/engine/start")
    check("沒選模型", state() == "none")
    model = tmp / "模型 fake.gguf"
    c("PUT", "/api/settings", {"model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py"), "dwell_ms": 0, "near_levels": 1})
    check("模型檔不在有說明", c("POST", "/api/engine/start")[1]["state"] == "error" and str(model) in app.engine.message)
    model.write_bytes(b"GGUF")
    s, d = c("POST", "/api/engine/start")
    check("載入中有剩餘時間", d["state"] == "loading" and d["eta_s"] > 100, d)
    s, _ = c("PUT", "/api/rewrite/plan", {"level": "B1", "paras": [{"text": para("Early")}], "pages": [[0]], "client": "p1"})
    check("模型沒好也收得下", s == 200 and not requests())
    try:
        app.rewriter.ask([{"role": "user", "content": "x"}])
        check("模型沒好時查字要說", False)
    except rw.NotReady:
        pass
    check("載入到好", until(lambda: state() == "ready"), app.engine.snapshot())
    check("狀態依序推給頁面", until(lambda: [e["state"] for e in page.of("engine")][-3:] == ["loading", "warming", "ready"], 2), [e["state"] for e in page.of("engine")])
    args = log("start")[-1]["start"]
    check("啟動參數", args[args.index("-dev") + 1] == "Vulkan1" and args[args.index("--host") + 1] == "127.0.0.1" and args[args.index("-c") + 1] == "8192" and args[-4:-2] != [] and "--reasoning" in args, args)
    check("金鑰不在命令列", app.engine.key not in " ".join(args))
    check("暖機夠長（超過 512 token）", log("request")[0]["size"] > 512 * 5, log("request")[0]["size"])
    check("請求參數", (lambda b: b["cache_prompt"] is False and b["chat_template_kwargs"] == {"enable_thinking": False} and b["stream"] and b["max_tokens"] > 200)(until(requests)[0]["body"]))
    until(lambda: len(page.of("para")) == 1)
    check("好了之後自動開始", page.of("para")[0]["out"][0].startswith("B1~Early sentence aaa"), page.of("para"))
    check("模型雜湊有記", until(lambda: app.db.one("SELECT sha256 FROM model")))
    check("載入秒數有記", app.settings.get("load_s") < 10)

    def plan(names, pages=None, level="B1", size=5, **kw):
        kw = {"client": "p1", "title": "T", "book_id": 1, **kw}
        ps = [{"text": n if " " in n else para(n, size), "chapter": "C1"} for n in names]
        return c("PUT", "/api/rewrite/plan", {"level": level, "paras": ps, "pages": pages or [[i] for i in range(len(ps))], **kw})[1]

    def heads(rs):
        return [(r["level"], list(dict.fromkeys(s.split()[0] for s in r["request"]))) for r in rs]

    def idle():
        def still():
            with app.rewriter._cv:  # 三項要看同一刻：看完舊的狀態、才換上新的，會誤以為做完了
                return app.rewriter._running is None and app.rewriter._next_plan is None and app.rewriter._pick(app.rewriter.plan) is None
        until(still)

    # ---- 順序與分批 ----
    idle()
    n0 = len(requests())
    names = [f"O{i}" for i in range(10)]
    c("PUT", "/api/settings", {"batch_words": 100})  # 一段 45 字，一批兩段
    d = plan(names)
    check("進度一開始是 0", (d["progress"]["done"], d["progress"]["sentences"], d["progress"]["ahead"]) == (0, 5, 0) and d["progress"]["eta_s"] > 0, d)
    idle()
    got = heads(requests()[n0:])
    check("順序：目前＋後 2 頁 → 上下一級 → 補到 6 頁 → 停", got == [("B1", ["O0", "O1"]), ("B1", ["O2"]), ("A2", ["O0", "O1"]), ("B2", ["O0", "O1"]), ("B1", ["O3", "O4"]), ("B1", ["O5", "O6"])]
          or got == [("B1", ["O0", "O1"]), ("B1", ["O2", "O3"]), ("A2", ["O0", "O1"]), ("B2", ["O0", "O1"]), ("B1", ["O4", "O5"]), ("B1", ["O6"])], got)
    check("備好的頁數", app.rewriter.progress()["ahead"] == 6, app.rewriter.progress())
    n0 = len(requests())
    plan(names)
    time.sleep(0.3)
    check("做過的不重做", len(requests()) == n0)
    check("前文是前一段的結尾", "O1 sentence" in requests()[n0 - 5]["context"] and len(requests()[n0 - 5]["context"].split()) < 110, requests()[n0 - 5]["context"][:200])
    d = c("POST", "/api/rewrite/get", {"keys": [app.rewriter.plan.paras[0]["key"], "nope"], "level": "A2"})[1]["paras"]
    check("拿得到存檔", len(d) == 1 and len(list(d.values())[0]["out"]) == 5 and list(d.values())[0]["current"])

    # 進度一句一句推
    page.events.clear()
    control(delay=0.05)
    plan(["Slow"])
    done = lambda: [e["done"] for e in page.of("progress") if e.get("sentences") == 5]
    until(lambda: page.of("para") and 5 in done())  # 「一段好了」比最後一次進度早到，慢的電腦上會剛好讀在中間
    steps = done()
    check("光圈一句一句推進", all(k in steps for k in (1, 2, 3, 4, 5)) and steps == sorted(steps), steps)

    # ---- 中斷 ----
    control(delay=0.15)
    n0 = len(requests())
    plan(["Far1", "Far2", "Far3"])
    until(lambda: app.rewriter._partial and len(requests()) > n0)
    until(lambda: any(len(v) >= 2 for v in app.rewriter._partial.values()))
    t = time.time()
    plan(["Jump"], now=True)
    until(lambda: heads(requests())[-1][1] == ["Jump"], 2)
    check("跳頁馬上改做目前頁", heads(requests())[-1][1] == ["Jump"] and time.time() - t < 1, heads(requests()[n0:]))
    check("真的關了連線", until(lambda: log("cancelled")))
    r = app.db.one("SELECT * FROM batch WHERE status='interrupted' ORDER BY id DESC")
    check("中斷有記原因", r and r["reason"] == "目前頁要先做", r and r["reason"])
    idle()
    n0 = len(requests())
    plan(["Far1", "Far2", "Far3"])
    until(lambda: len(requests()) > n0)
    q = requests()[n0]["request"]
    check("中斷過的從沒寫完的句子接著做", q[0].startswith("Far1 sentence") and "aaa" not in q[0], q[:2])
    # 翻一頁：正在做的就是新的目前頁，不能中斷
    k0 = len(log("cancelled"))
    until(lambda: app.rewriter._running)
    plan(["Far2", "Far3"], now=True)
    time.sleep(0.4)
    check("正在做的就是要的就不中斷", len(log("cancelled")) == k0)

    # 查字插隊
    control(delay=0.6)
    plan(["Busy1", "Far2", "Far3"], now=True)
    until(lambda: heads(requests())[-1][1][0] == "Busy1")
    t = time.time()
    a = app.rewriter.ask([{"role": "user", "content": "what does it mean"}])
    check("查字插隊", a.startswith("ANSWER") and time.time() - t < 1, (a, time.time() - t))
    control(delay=0)
    idle()
    out = c("POST", "/api/rewrite/get", {"keys": [p["key"] for p in app.rewriter.plan.paras], "level": "B1"})[1]["paras"]
    check("被插隊的句子順序沒亂", len(out) == 3 and all([s.split()[2] for s in v["out"]] == ["aaa", "bbb", "ccc", "ddd", "eee"] for v in out.values()), out)

    # 模型還在讀提示詞、一個字都沒吐的時候也要能中斷
    control(hang=True)
    plan(["Mute"], now=True)
    until(lambda: heads(requests())[-1][1] == ["Mute"])
    control()
    t = time.time()
    plan(["Loud"], now=True)
    until(lambda: heads(requests())[-1][1] == ["Loud"], 3)
    check("模型還沒開口也能中斷", heads(requests())[-1][1] == ["Loud"] and time.time() - t < 2, time.time() - t)
    idle()

    # 停留時間
    c("PUT", "/api/settings", {"dwell_ms": 400})
    n0 = len(requests())
    plan(["Dwell1"])
    time.sleep(0.15)
    plan(["Dwell2"])
    time.sleep(0.25)
    check("快速翻頁不送", len(requests()) == n0)
    until(lambda: len(requests()) > n0)
    time.sleep(0.2)
    check("停下來才送最後一頁", all(h[1] == ["Dwell2"] for h in heads(requests()[n0:])), heads(requests()[n0:]))
    n0 = len(requests())
    c("PUT", "/api/settings", {"dwell_ms": 5000})  # 等的時間拉長，慢的電腦也分得出「有等」與「沒等」
    plan(["Dwell3"], now=True, level="A2")
    check("換難度不用等", until(lambda: ("A2", ["Dwell3"]) in heads(requests())[n0:], 3), heads(requests())[n0:])
    c("PUT", "/api/settings", {"dwell_ms": 0})
    idle()

    # ---- 漏句 ----
    c("PUT", "/api/settings", {"near_levels": 0, "batch_words": 350})
    control(drop={"Miss sentence ccc": 1, "Gone sentence bbb": 99})
    n0 = len(requests())
    plan(["Fine", "Miss", "Gone"], [[0, 1, 2]])
    idle()
    got = heads(requests()[n0:])
    check("漏句只重送那幾段一次", got == [("B1", ["Fine", "Miss", "Gone"]), ("B1", ["Miss", "Gone"])], got)
    ps = app.rewriter.plan.paras
    out = {k: v["out"] for k, v in c("POST", "/api/rewrite/get", {"keys": [p["key"] for p in ps], "level": "B1"})[1]["paras"].items()}
    check("重送補回來的有補", all(out[ps[1]["key"]]) and out[ps[1]["key"]][2].startswith("B1~Miss sentence ccc"), out.get(ps[1]["key"]))
    check("還是漏的記成空的", [bool(x) for x in out[ps[2]["key"]]] == [True, False, True, True, True], out.get(ps[2]["key"]))
    r = app.db.one("SELECT * FROM batch ORDER BY id DESC")
    check("一頁幾秒：真的改寫過就跟著修正", app.local.pace(app.settings.get("model_path")) not in (None, 10.3), app.settings.get("pace"))
    check("紀錄：漏句與每次原始輸出", json.loads(r["checks"])["missing"] == [12] and len(json.loads(r["attempts"])) == 2 and "Fine" in json.loads(r["attempts"])[0]["raw"], r["checks"])

    # 重試補回來
    control()
    gone = ps[2]["key"]
    page.events.clear()
    c("POST", "/api/rewrite/redo", {"keys": [gone], "level": "B1", "kind": "retry", "book_id": 1})
    check("重試補回來", until(lambda: [e for e in page.of("para") if e["key"] == gone and all(e["out"])]))
    idle()

    # 一直失敗的段落不會卡住後面
    control(fail_on=["Poison"])
    n0 = len(requests())
    plan(["Poison", "After"], [[0], [1]])
    c("PUT", "/api/settings", {"batch_words": 100})
    until(lambda: app.rewriter.progress()["failed"], 6)
    idle()
    check("失敗的跳過、後面照做", app.rewriter.progress()["failed"] and app.rewriter.store.have([app.rewriter.plan.paras[1]["key"]], "B1", PAIR), heads(requests()[n0:]))
    check("失敗有通知頁面", page.of("failed"))
    n1 = len(requests())
    time.sleep(0.4)
    check("不會一直重試", len(requests()) == n1)
    control()
    c("POST", "/api/rewrite/redo", {"keys": app.rewriter.progress()["failed"], "level": "B1", "kind": "retry"})
    check("按重試會再做", until(lambda: app.rewriter.progress()["done"] == 5))

    # 一樣的段落、很長的段落、註腳號碼
    idle()
    n0 = len(requests())
    plan(["Same", "Same", "Other"], [[0, 1, 2]])
    idle()
    sent = [s for r in requests()[n0:] for s in r["request"]]
    check("一模一樣的段落只送一次", len(sent) == len(set(sent)) == 10, len(sent))
    n0 = len(requests())
    plan(["Long"], size=120)
    idle()
    rs = [r["request"] for r in requests()[n0:]]
    out = app.rewriter.store.get([app.rewriter.plan.paras[0]["key"]], "B1")
    check("超長段落分次送、合成一份", len(rs) == 2 and max(sum(len(s.split()) for s in r) for r in rs) <= 900 and [len(v["out"]) for v in out.values()] == [120], [len(r) for r in rs])
    n0 = len(requests())
    plan(["He saw the river. [12] It was very cold there. [13]"])
    idle()
    check("註腳號碼不送給模型", "[" not in "".join(requests()[n0]["request"]), requests()[n0]["request"])

    # ---- 重新改寫、換提示詞 ----
    plan(["Redo"])
    idle()
    key = app.rewriter.plan.paras[0]["key"]
    n0, at = len(requests()), app.db.one("SELECT at FROM rewrite WHERE key=?", (key,))["at"]
    control(delay=0.05)
    c("POST", "/api/rewrite/redo", {"keys": [key], "level": "B1", "book_id": 1})
    check("重新改寫時舊的還在", key in c("POST", "/api/rewrite/get", {"keys": [key], "level": "B1"})[1]["paras"] and app.rewriter.progress()["done"] < 5)
    idle()
    check("重新改寫蓋掉舊的", len(requests()) == n0 + 1 and app.db.one("SELECT at FROM rewrite WHERE key=?", (key,))["at"] > at and app.rewriter.progress()["done"] == 5)
    control()
    app.db.run("INSERT INTO rewrite VALUES(?,?,?,?,?,?)", ("oldkey", "B1", "old.gguf:1", "oldprompt", '["old one"]', 1))
    check("舊模型做的照樣用", c("POST", "/api/rewrite/get", {"keys": ["oldkey"], "level": "B1"})[1]["paras"] == {"oldkey": {"out": ["old one"], "model": "old.gguf:1", "prompt": "oldprompt", "current": False, "mine": False}})

    # ---- 中文對照 ----
    n0 = len(requests())
    c("PUT", "/api/settings", {"batch_words": 100, "pages_stock": 3, "near_levels": 1})
    idle()
    check("改設定馬上生效：不用翻頁就去備別的難度", heads(requests()[n0:]) == [("A2", ["Redo"]), ("B2", ["Redo"])], heads(requests()[n0:]))
    n0 = len(requests())
    names = ["Z0", "Z1", "“Oh, no!”", "Z3", "Z4", "Z5"]
    d = plan(names, [[0], [1, 2], [3], [4], [5]], show=["simple", "zh"])
    check("進度把兩種都算進去", d["progress"]["sentences"] == 10 and d["progress"]["show"] == ["B1", "ZH"], d["progress"])
    idle()
    got = heads(requests()[n0:])
    check("一頁改寫、一頁中文，然後才是別的難度", got == [("B1", ["Z0"]), ("ZH", ["Z0"]), ("B1", ["Z1"]), ("ZH", ["Z1", "“Oh,"]), ("B1", ["Z3"]), ("ZH", ["Z3"]),
                                    ("A2", ["Z0", "Z1"]), ("B2", ["Z0", "Z1"]), ("B1", ["Z4"]), ("ZH", ["Z4"])], got)
    ps = app.rewriter.plan.paras
    zh = c("POST", "/api/rewrite/get", {"keys": [p["key"] for p in ps], "level": "ZH"})[1]["paras"]
    check("中文一句對一句、換成繁體", zh[ps[0]["key"]]["out"][1].startswith("這是第2句") and len(zh[ps[0]["key"]]["out"]) == 5, zh.get(ps[0]["key"]))
    check("太短不改寫的段落也有中文", len(zh.get(ps[2]["key"], {}).get("out", [])) == 1 and not app.rewriter.store.have([ps[2]["key"]], "B1", PAIR), zh.get(ps[2]["key"]))
    check("中文的前文與提示詞", "translate" in requests()[n0 + 3]["context"] and "do not rewrite" not in requests()[n0 + 3]["context"], requests()[n0 + 3]["context"][:80])
    check("換難度不用重翻", (plan(names, [[0], [1, 2]], level="C1", show=["simple", "zh"]), idle(), [x[0] for x in heads(requests()[n0 + 10:])])[2].count("ZH") == 0, heads(requests()[n0 + 10:]))
    n0 = len(requests())
    s, d = c("POST", "/api/ask/sentence", {"text": ps[0]["sents"][1], "before": ""})
    check("整句卡片直接用翻好的", s == 200 and d["zh"] == zh[ps[0]["key"]]["out"][1] and len(requests()) == n0, d)
    plan(["Only1", "Only2"], show=["zh"])
    idle()
    check("左右是原文和中文時不改寫", {x[0] for x in heads(requests()[n0:])} == {"ZH"}, heads(requests()[n0:]))
    control(drop={"Gap sentence bbb": 1, "Gap sentence ccc": 2})
    plan(["Gap"], show=["zh"])
    idle()
    out = c("POST", "/api/rewrite/get", {"keys": [app.rewriter.plan.paras[0]["key"]], "level": "ZH"})[1]["paras"][app.rewriter.plan.paras[0]["key"]]["out"]
    check("中文漏句重送一次，還漏就空著", [bool(x) for x in out] == [True, True, False, True, True], out)
    control()
    app.rewriter._fails[(app.rewriter.plan.paras[0]["key"], "ZH", 0)] = 2
    check("中文失敗分開列", app.rewriter.progress()["failed_zh"] and not app.rewriter.progress()["failed"], app.rewriter.progress())
    app.rewriter.forgive()
    check("show 不對擋掉", [plan(["x"], show=x).get("error") is not None for x in ([], ["xx"], "zh")] == [True] * 3)
    c("PUT", "/api/settings", {"batch_words": 350, "pages_stock": 6, "near_levels": 0})
    plan(["Redo"])
    idle()

    # ---- 匯出 ----
    c("POST", "/api/feedback", {"kind": "report", "level": "B1", "key": key, "sentence": 2, "note": "意思不對", "book_id": 1})
    check("回報格式不對擋掉", c("POST", "/api/feedback", {"kind": "xx", "level": "B1"})[0] == 400)
    s, raw, h = c.raw("GET", "/api/export/records.zip")
    z = zipfile.ZipFile(io.BytesIO(raw))
    lines = [json.loads(x) for x in z.read("batches.jsonl").splitlines()]
    total = app.db.one("SELECT count(*) n FROM batch")["n"]
    check("匯出每一批", s == 200 and len(lines) == total and {"source", "context", "attempts", "checks", "model", "prompt", "engine"} <= lines[0].keys(), (len(lines), total))
    summ = json.loads(z.read("summary.json"))
    b1 = next(x for x in summ if x["level"] == "B1" and x.get("batches"))
    check("摘要", b1["missing"] == 1 and b1["feedback"].get("report") == 1 and b1["interrupted"] >= 1 and b1["missing_rate"] < 0.02, b1)
    z1 = next(x for x in summ if x["level"] == "ZH")
    check("摘要有中文、漏句有算", z1["missing"] == 1 and z1["batches"] > 4 and "over_level" in z1, z1)
    check("提示詞全文在裡面", set(x["prompt"] for x in lines) <= json.loads(z.read("prompts.json")).keys())
    check("匯出不留暫存檔", not list((tmp / "data").glob("*.zip")))
    f = [json.loads(x) for x in z.read("feedback.jsonl").splitlines()]
    check("回報記到是哪個模型做的", f[-1]["note"] == "意思不對" and f[-1]["model"] == app.engine.model and f[-1]["sentence"] == 2, f[-1])
    st = c("GET", "/api/rewrite/stats")[1]
    check("統計", st["batch_s"] is not None and st["waits"] > 0, st)

    # ---- 頁面關掉 ----
    rw.GONE_S = 0.5
    control(delay=0.1)
    plan([f"Gone{i}x" for i in range(7)])
    until(lambda: app.rewriter._running)
    page.close()
    srv.PING_S = 0.1
    check("頁面關掉後停止預先改寫", until(lambda: (app.db.one("SELECT reason FROM batch ORDER BY id DESC") or {}).get("reason") == "頁面關掉了", 9), app.db.one("SELECT reason,status FROM batch ORDER BY id DESC"))
    n0 = len(requests())
    time.sleep(0.5)
    check("沒有頁面就不動", len(requests()) == n0)
    page = Page(server.server_port, "p1")
    app.rewriter.wake()
    check("頁面回來接著做", until(lambda: len(requests()) > n0))
    check("重新連上先給完整狀態", until(lambda: page.of("hello")) and page.of("hello")[0]["progress"]["sentences"] == 5)
    rw.GONE_S = 15
    control()
    idle()

    # ---- 暫停、當掉 ----
    pid = log("start")[-1]["pid"]

    def alive(p):
        if os.name == "nt":  # Windows 的 os.kill(p, 0) 會真的把它關掉
            import ctypes
            k = ctypes.WinDLL("kernel32")
            k.OpenProcess.restype = ctypes.c_void_p
            h = ctypes.c_void_p(k.OpenProcess(0x100000, False, p))
            running = bool(h) and k.WaitForSingleObject(h, 0) == 0x102
            h and k.CloseHandle(h)
            return running
        try:
            os.kill(p, 0)
            return True
        except OSError:
            return False
    c("POST", "/api/engine/pause")
    check("暫停會關掉模型", state() == "paused" and not alive(pid))
    n0 = len(requests())
    plan(["Paused"])
    time.sleep(0.3)
    check("暫停時不送", len(requests()) == n0 and app.rewriter.plan)
    c("POST", "/api/engine/start")
    check("恢復後接著做", until(lambda: heads(requests())[-1][1] == ["Paused"]))
    idle()

    llm.QUIET_S = 1
    control(hang=True)
    n0 = len(log("start"))
    plan(["Hang"])
    until(lambda: len(requests()) and heads(requests())[-1][1] == ["Hang"])
    control()
    check("模型當住會重開並做完", until(lambda: len(log("start")) > n0 and app.rewriter.progress()["done"] == 5, 10), app.engine.snapshot())
    llm.QUIET_S = 180
    app.engine._crashes = []
    control(crash=True)
    plan(["Crash1", "Crash2", "Crash3"])
    c("PUT", "/api/settings", {"batch_words": 100})
    check("一直當掉就停下來說", until(lambda: state() == "error", 10) and "一直當掉" in app.engine.message, app.engine.snapshot())
    check("重開兩次就放棄", len(app.engine._crashes) == 3, len(app.engine._crashes))
    control(die_at_start=True, say="ggml_vulkan: vk::Device::allocateMemory: ErrorOutOfDeviceMemory")
    n0 = len(log("start"))
    c("POST", "/api/engine/start")
    check("記憶體不夠直接說，不重試", until(lambda: state() == "error") and len(log("start")) == n0 + 1 and "顯示卡記憶體不夠" in app.engine.message, app.engine.snapshot())
    control(load_s=0.1)
    c("POST", "/api/engine/start")
    check("按重試會好", until(lambda: state() == "ready" and app.rewriter.progress()["done"] == 5), app.engine.snapshot())
    c("POST", "/api/engine/start")
    c("POST", "/api/engine/start")
    until(lambda: state() == "ready")
    pids = [r["pid"] for r in log("start")]
    check("連按啟動只留一個", until(lambda: sum(alive(p) for p in pids) == 1), sum(alive(p) for p in pids))
    check("計畫格式不對擋掉", [c("PUT", "/api/rewrite/plan", b)[0] for b in ({}, {"level": "B1"}, {"level": "B1", "paras": [{"text": "a"}], "pages": [[5]]}, {"level": "B1", "paras": [3], "pages": [[0]]})] == [400] * 4)
    server.shutdown()
    server.server_close()
    app.close()
    check("結束時模型一起關", not any(alive(p) for p in pids))


def real(tmp, exe, gguf):
    from graded_reader import engine as eng, server as srv
    eng.WARM_UP = [{"role": "user", "content": "Once upon a time"}]  # 小模型只有 2048 token，一個字母就是一個 token
    os.environ.pop("FAKE_CTL", None)
    app = srv.App(tmp / "real")
    app.settings.update({"prep": False})
    app.settings.update({"model_path": gguf, "llama_path": exe, "dwell_ms": 0})
    app.engine.start()
    check("真的 llama-server 載入", until(lambda: app.engine.state in ("ready", "error"), 60) and app.engine.ready, app.engine.snapshot())
    check("版本", "13418" in app.engine.version or app.engine.version, app.engine.version)
    app.rewriter.set_plan({"level": "B1", "paras": [{"text": para("Real", 1)}], "pages": [[0]]})
    r = until(lambda: app.db.one("SELECT * FROM batch WHERE status='ok'"), 60)
    a = json.loads(r["attempts"])[0]
    check("真的串流有字、有速度", a["raw"] and a["tok_s"] and a["finish"] in ("stop", "length"), a)
    from graded_reader.llm import Call, Cancelled
    call = Call(app.engine.port, app.engine.key, [{"role": "user", "content": "Once upon a time"}], 4000)
    try:
        for i, _ in enumerate(call.stream()):
            if i == 5:
                call.cancel()
        check("真的中斷", False)
    except Cancelled:
        pass
    time.sleep(0.5)
    log = app.journal.text()
    check("llama-server 真的停下來", "cancel" in log.lower(), log[-500:])
    p = app.engine._proc
    app.close()
    check("真的關掉", p.poll() is not None)


MUTANTS = [
    ("rewrite.py", "lane.engine.paced(model, job[\"words\"], seconds)", "pass", "一頁幾秒：真的改寫過就跟著修正"),
    ("rewrite.py", "found = {n: self.dict.traditional(t) for n, t in found.items()}", "pass", "中文一句對一句、換成繁體"),
    ("rewrite.py", ">= (1 if level == self.pair.tag else segment.MIN_WORDS)", ">= segment.MIN_WORDS", "太短不改寫的段落也有中文"),
    ("rewrite.py", "for lv in self.show:\n                    add(stage, lv, [page])", "for lv in self.show:\n                    add(stage, lv, pages)", "一頁改寫、一頁中文，然後才是別的難度"),
    ("rewrite.py", "if level == plan.pair.tag and self.on_chinese:", "if False:", "整句卡片直接用翻好的"),
    ("rewrite.py", '(s["near_levels"] if self.level in self.show else 0)', 's["near_levels"]', "左右是原文和中文時不改寫"),
    ("rewrite.py", "if len(mine) > len(asked & old.keys()):", "if False:", "重送補回來的有補"),
    ("rewrite.py", "self._settle(job, key, level, gaps=True)", "pass", "還是漏的記成空的"),
    ("rewrite.py", "if now and not now & busy and not spare():\n                self._interrupt(\"目前頁要先做\", lane)", "if now and not now & busy and not spare():\n                pass", "跳頁馬上改做目前頁"),
    ("rewrite.py", 'rest = [(p["key"], n, t) for n, t in enumerate(p["sents"]) if n not in have]', 'rest = [(p["key"], n, t) for n, t in enumerate(p["sents"])]', "中斷過的從沒寫完的句子接著做"),
    ("rewrite.py", "if now and not now & busy and not spare():", "if now:", "正在做的就是要的就不中斷"),
    ("rewrite.py", 'self._asks.append(a)\n            self._make_room("查字插隊", lambda lane: not a.meek or self._gives_way(lane), a.person)', "self._asks.append(a)", "查字插隊"),
    ("rewrite.py", 'if p["key"] in used:', "if False:", "一模一樣的段落只送一次"),
    ("rewrite.py", 'r"\\s*\\[\\d+\\]", "", u[2]', 'r"^$", "", u[2]', "註腳號碼不送給模型"),
    ("rewrite.py", "if units and words + w > ONE_REQUEST_WORDS:", "if False:", "超長段落分次送、合成一份"),
    ("rewrite.py", 'elif status == "failed":', "elif False:", "失敗的跳過、後面照做"),
    ("rewrite.py", "if x.plan and self.hub.gone_for(x.plan.client) <= GONE_S", "if x.plan", "頁面關掉後停止預先改寫"),
    ("rewrite.py", "(0 if now else self.settings", "(0 if True else self.settings", "快速翻頁不送"),
    ("rewrite.py", " and (o.plus is not None or (key, level, 0) not in self._forced)", "", "重新改寫蓋掉舊的"),
    ("llm.py", "while not self.call.cancelled:", "while True:", "模型還沒開口也能中斷"),
    ("llm.py", "max(self._from, len(self.raw) - 5)", "len(self.raw)", "讀編號，一次 1 字"),
    ("engine.py", "if len(self._crashes) > CRASHES_MAX or hint:", "if len(self._crashes) > CRASHES_MAX:", "記憶體不夠直接說，不重試"),
    ("engine.py", "if p and p.poll() is None:\n            p.kill()", "if False:\n            p.kill()", "暫停會關掉模型"),
    ("segment.py", 'shift += ord(c) > 0xFFFF', "shift += 0", "位置照 JavaScript 算"),
]


def mutants():
    only = os.environ.get("ONLY")
    from concurrent.futures import ThreadPoolExecutor

    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            for d in ("graded_reader", "packs", "ui", "model-test"):
                shutil.copytree(ROOT / d, root / d, ignore=shutil.ignore_patterns("__pycache__"))
            (root / "build").mkdir()
            os.symlink(ROOT / "build/out", root / "build/out")
            p = root / "graded_reader" / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, (file, old, s.count(old))
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, timeout=400)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return want in fails, want, fails, r.stderr[-300:]
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(one, [m for m in MUTANTS if not only or m[3] in only.split("|")]))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        try:
            units()
            run(pathlib.Path(t))
            if "--real" in sys.argv:
                i = sys.argv.index("--real")
                real(pathlib.Path(t), sys.argv[i + 1], sys.argv[i + 2])
        except BaseException:
            print(f"測試中斷；已找到 {BAD}", flush=True)
            os.name == "nt" or subprocess.run(["pkill", "-f", f"{t}/"])
            raise
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if BAD:
        sys.exit(1)
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
