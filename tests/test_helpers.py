"""別台電腦的模型來幫忙（helpers.py 主機那邊、hand.py 幫手那邊）：python3 tests/test_helpers.py [--mutants]
兩個小程式真的用網路連，模型是假的。"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
import test_lanes as lanes  # noqa: E402
from graded_reader import hand, helpers, vault  # noqa: E402
from graded_reader.llm import ModelError  # noqa: E402
from graded_reader.packs import PAIR  # noqa: E402
from graded_reader.settings import BadSetting  # noqa: E402
from test_lanes import BAD, Call, app_of, book, check, plan, rows, sentence, until  # noqa: E402

helpers.LOST_S, hand.AGAIN_S = 1.5, (0.2,)


class Local(lanes.Engine):
    """幫手那台的模型：跟 engine.py 一樣有 message、沒有 down()。"""
    message, crash, flood = "", "", False
    down = None

    def pace(self, model):
        return 12.4 if model.endswith("a.gguf") else None

    def call(self, messages, max_tokens, note=None):
        self.note = note
        return Loud(self, messages) if self.crash or self.flood else Call(self, messages)


class Loud(Call):
    def stream(self):
        if self.engine.crash:
            raise ModelError(self.engine.crash)
        for _ in range(200):
            if self.cancelled:
                raise helpers.Cancelled()
            yield "x" * 1000
        self.finish = "stop"


def two(tmp, own="ready", **more):
    """主機（A）與幫手（B），配對好、連上了。"""
    host, (mine,), _ = app_of(tmp / "host", "A", **more)
    mine.state = own
    guest, _, _ = app_of(tmp / "guest", "unused")
    guest.local = guest.engine = guest.rewriter.lanes[0].engine
    guest.local.__class__ = Local
    guest.local.model = "B"
    host.lan.start()
    return host, mine, guest, guest.local


def url(host):
    return f"http://127.0.0.1:{host.lan.server.server_port}"


def join(host, guest):
    guest.hand.pair(url(host), host.lan.invite()["code"])
    return until(lambda: any(h.ready for h in host.helpers.all()), 5)


def ask(address, method, path, body=None, cookie=""):
    r = urllib.request.Request(address + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})}, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as x:
            return x.status, json.load(x)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def refused(fn, *a):
    try:
        fn(*a)
    except hand.BadHost as e:
        return str(e)
    return ""


def pairing(tmp):
    host, mine, guest, local = two(tmp, own="none")
    check("沒寫埠號：說網址要長怎樣", "192.168" in refused(guest.hand.pair, "192.168.1.5", "123456"))
    check("外面的網址不連", "同一個網路" in refused(guest.hand.pair, "http://8.8.8.8:43217", "123456"))
    check("連不上的講原因", "連不上" in refused(guest.hand.pair, "http://127.0.0.1:9", "123456"))
    host.lan.invite()
    check("配對碼不對：把主機的話給使用者看，也不會開始", "配對碼不對" in refused(guest.hand.pair, url(host), "xxxxxx") and not guest.hand.on)
    check("主機自己沒有模型、也沒有人幫忙：不能用", host.engine_now()["state"] == "stopped" and not host.rewriter.ready)
    check("配對好就連上", join(host, guest) is True, (guest.hand.state, guest.hand.message))
    now = host.engine_now()
    check("主機變成可以用，寫出是誰的模型", now["state"] == "ready" and now["own"] == "stopped" and now["helpers"][0]["model"] == "B" and now["helpers"][0]["name"] in now["message"], now)
    check("幫手那邊寫已經連上", until(lambda: guest.hand.state == "ready"), guest.hand.snapshot())
    kept = guest.settings.get("helping")
    check("記得主機在哪裡", kept["on"] and kept["url"] == url(host), kept)
    from graded_reader.server import own_values as shown
    guest.settings.update({"helping": {**kept, "sealed": "secret"}})
    check("通行碼不給頁面，其他裝置整個看不到", "secret" not in json.dumps(shown(guest.settings.all())) and "helping" not in guest.lan.settings(1))
    # 沒配對的、別台的
    base, cookie = url(host), f"{hand.COOKIE}={guest.hand._token}"
    check("沒配對過的不能來幫忙", ask(base, "POST", "/api/help/hello", {"protocol": 1, "name": "x", "model": "m"})[0] == 401)
    h = host.helpers.all()[0]
    token = host.lan.pair("", host.lan.invite()["code"], "", False)[0]
    check("別台配對過的裝置不能冒充這一台", ask(base, "GET", f"/api/help/next?id={h.id}&wait=0", cookie=f"{hand.COOKIE}={token}")[1].get("error") == "helper_gone")
    status, d = ask(base, "POST", "/api/help/hello", {"protocol": helpers.PROTOCOL + 1, "name": "x", "model": "m"}, f"{hand.COOKIE}={token}")
    check("版本不同：說該更新哪一台", status == 409 and d["error"] == "helper_version" and "主機" in d["message"], d)
    check("自己這台的頁面不能假裝是幫手", ask(base, "POST", "/api/help/hello", {"protocol": 1}, cookie)[0] == 409)
    # 先不要幫忙
    guest.hand.stop()
    check("先不要幫忙：馬上離開，不用等", until(lambda: not host.helpers.all(), 1) == True and host.engine_now()["state"] == "stopped", host.engine_now())  # noqa: E712
    check("主機那邊的線也收掉", len(host.rewriter.lanes) == 1)
    guest.hand.start()
    check("再開始：不用重新配對", until(lambda: any(x.ready for x in host.helpers.all()), 5))
    device = host.helpers.all()[0].device
    host.lan.remove(device)
    check("主機把這台移除：停下來說原因，不會一直試", until(lambda: guest.hand.state == "error", 12) and "配對" in guest.hand.message, guest.hand.snapshot())
    guest.close()
    host.close()


def working(tmp):
    host, mine, guest, local = two(tmp, own="none")
    join(host, guest)
    texts = [" ".join(sentence(0, p, s) for s in range(3)) for p in range(6)]
    host.rewriter.set_plan(plan(texts))
    check("主機沒有模型：全部由幫手做完", until(lambda: len(rows(host)) == 6), len(rows(host)))
    check("記的是幫手的模型", {r["model"] for r in rows(host)} == {"B"} and {r["model"] for r in host.db.all("SELECT model FROM batch")} == {"B"})
    out = [json.loads(r["out"]) for r in rows(host)]
    check("字一個都沒少、沒有亂", sorted(s for o in out for s in o) == sorted(f"B {s}" for t in texts for s in lanes.segment.sentences(t, PAIR.book)), out[:1])
    check("一句都沒有重送", not lanes.twice([local]))
    check("溫度照主機給的", local.note["temperature"] == 0.3, local.note)
    got = host.rewriter.ask([{"role": "user", "content": "hi"}], 50)
    check("查字也由幫手回答，記得是哪個模型", got == "B" and got.model == "B", (got, got.model))

    # 這台電腦的主人自己要用
    local.delay = 0.1
    more = [" ".join(sentence(1, p, s) for s in range(3)) for p in range(7)]  # 往後最多備 7 頁
    host.rewriter.set_plan(plan(more))
    until(lambda: guest.hand.working)
    begin = time.monotonic()
    said = guest.rewriter.ask([{"role": "user", "content": "\n".join(f"[{n}] own" for n in range(1, 8))}], 50)
    check("自己的電腦先做自己的事", said.startswith("[1] B own") and time.monotonic() - begin < 2 and any(c.cancelled for c in local.calls), time.monotonic() - begin)
    local.delay = 0.01
    check("自己用完再接著幫，主機那邊不算失敗", until(lambda: len(rows(host)) == 13) and not host.rewriter._fails, (len(rows(host)), host.rewriter._fails))

    # 主機不要了：翻到別的地方
    local.delay = 0.3
    far = [" ".join(sentence(2, p, s) for s in range(3)) for p in range(8)]
    was = len(local.calls)
    host.rewriter.set_plan(plan(far))
    until(lambda: len(local.calls) > was)
    old = local.calls[-1]
    host.rewriter.set_plan(plan([" ".join(sentence(3, p, s) for s in range(3)) for p in range(3)]))
    check("主機停掉的，幫手馬上也停", until(lambda: old.cancelled, 2))
    local.delay = 0.01
    until(lambda: not host.rewriter.progress(host.rewriter.plan)["sentences"] or host.rewriter.progress(host.rewriter.plan)["done"] == host.rewriter.progress(host.rewriter.plan)["sentences"])
    until(lambda: not guest.hand.working and not any(x.taken for x in host.rewriter.lanes))
    time.sleep(0.3)

    # 模型在幫手那邊當掉：算這一段的，不會一直送
    local.crash, n = "boom", len(local.calls)
    host.rewriter.set_plan(plan([" ".join(sentence(4, 0, s) for s in range(3))]))
    check("幫手的模型出錯：同一段最多試兩次", until(lambda: host.rewriter._fails, 5) and (time.sleep(1.5) or len(local.calls) - n) == 2, len(local.calls) - n)
    local.crash = ""

    # 送回來的東西怪怪的
    local.flood = True
    call = host.rewriter.lanes[1].engine.call([{"role": "user", "content": "x"}], 10)
    text = call.text()
    check("送回來太長就切斷", len(text) == 1000 + 10 * helpers.CHARS_PER_TOKEN and call.finish == "length", (len(text), call.finish))
    local.flood = False
    guest.close()
    host.close()


def losing(tmp):
    """做到一半斷線、主機重開、關機。"""
    host, mine, guest, local = two(tmp, own="none")
    join(host, guest)
    texts = [" ".join(sentence(0, p, s) for s in range(3)) for p in range(7)]
    local.delay = 0.05
    host.rewriter.set_plan(plan(texts))
    until(lambda: len(rows(host)) >= 2)
    real = guest.hand._ask

    def dead(*a, **k):
        raise hand.Lost("斷線")
    guest.hand._ask = dead
    check("沒消息就收回來，不等人按", until(lambda: not host.helpers.all(), 6), host.engine_now())
    kept = len(rows(host))
    check("做好的都留著", kept >= 2)
    guest.hand._ask = real
    local.delay = 0.01
    check("網路回來自己接上，剩下的接著做完", until(lambda: len(rows(host)) == 7, 10), (kept, len(rows(host)), guest.hand.snapshot()))
    # 跟主機自己的模型一起做整本
    n, _ = book(host, tmp, "Whole", chapters=6, paras=8)
    mine.state, mine.delay, local.delay = "ready", 0.02, 0.02
    host.settings.update({"prep": True})
    host.prep.changed()
    done = until(lambda: host.db.one("SELECT count(*) c FROM rewrite WHERE level='B1'")["c"] >= 55, 40)
    check("主機跟幫手一起把整本做完", done and any(c.lines for c in mine.calls) and lanes.overlap(mine, local), host.db.one("SELECT count(*) c FROM rewrite")["c"])
    # 查字查到一半那台走了：主機自己的模型接手，不用再點一次
    host.settings.update({"prep": False})
    until(lambda: not any(x.taken for x in host.rewriter.lanes))
    mine.state, local.delay, was, got = "stopped", 1, len(local.calls), []
    waiting = threading.Thread(target=lambda: got.append(host.rewriter.ask([{"role": "user", "content": "[1] who"}], 50)))
    waiting.start()
    until(lambda: len(local.calls) > was)
    mine.state = "ready"
    host.helpers.drop(host.helpers.all()[0])
    waiting.join(10)
    check("查字查到一半那台走了：別人接手", got and got[0].model == "A", got)
    local.delay = 0.02
    until(lambda: any(h.ready for h in host.helpers.all()), 5)
    # 換一個模型
    local.model = "C"
    check("幫手換了模型：主機當成另一個", until(lambda: any(h.model == "C" for h in host.helpers.all()), 12), [h.model for h in host.helpers.all()])
    # 幫手借出去的時候自己的背景處理不做
    check("借出去的時候自己的書先不處理", guest.prep.lent and not guest.prep.on)
    guest.hand.stop(forget=True)
    guest.settings.update({"prep": True})
    check("收回來就照常", guest.prep.on and guest.settings.get("helping") == {})
    guest.close()
    host.close()


def handing(tmp):
    """交工作：回應在路上掉了可以再拿一次；說寫完了就不會再給。"""
    h = helpers.Helper(1, "x", "m", None, lambda: None)
    call = h.call([], 10)
    h.give(call)
    first, again = h.next(0), h.next(0)
    check("回應掉了再問，拿到同一件", first and first == again, (first, again))
    h.said(call.id, "a", {"finish": "stop", "error": "", "down": False, "timings": {}})
    check("寫完了就不再給一次", h.next(0) is None)


class Api(lanes.Engine):
    """幫手那台自己的外部 API。"""
    outside, id, message, hung = True, 0, "", lambda self: None

    def __init__(self, app, number, told):
        super().__init__(app, "api.example.com:big", 0.02)
        self.id, self.told, self.notes = number, told, []

    def call(self, messages, max_tokens, note=None):
        self.notes.append(note)
        return Call(self, messages)

    def hold(self, message):
        self.state, self.message = "error", message
        self.told()


def paid(tmp):
    """借出去的是自己的外部 API：金鑰不離開這台電腦，只替自己做，要花錢的事照樣要先選。"""
    host, mine, guest, local = two(tmp, own="none")
    key = "sk-test-0123456789abcdef"
    number = guest.sources.save({"name": "雲端", "url": "https://api.example.com/v1", "model": "big", "key": key, "price_in": 1, "price_out": 1})
    made, sent = [], []
    guest.sources.remote = lambda n, told: made.append(Api(guest, n, told)) or made[-1]
    talk = guest.hand.host


    def tell(m, p, body=None):
        body = {**body, "share": True} if body and body.get("outside") else body   # 就算那台說要給全家，主機也不收
        sent.append(json.dumps(body, ensure_ascii=False))
        return talk(m, p, body)
    guest.hand.host = tell
    try:
        join(host, guest)
        check("平常借的是這台的模型", host.helpers.all()[0].outside is False and guest.hand.snapshot()["source"] == 0)
        guest.hand.use(number)
        h = until(lambda: next((x for x in host.helpers.all() if x.ready and x.outside), None), 8)
        check("換成外部 API：主機知道要花錢", h and h.model == "api.example.com:big", host.helpers.all())
        ming = host.people.add("小明")
        check("只替自己做，不管原本有沒有給全家", h.share is False and host.may_use(h, 1) and not host.may_use(h, ming))
        guest.hand.share(True)
        time.sleep(0.5)
        check("也不能打開給全家", host.helpers.all()[0].share is False)
        texts = [" ".join(sentence(0, p, s) for s in range(3)) for p in range(4)]
        host.rewriter.set_plan(plan(texts))
        check("正在看的頁照做", until(lambda: len(rows(host)) == 4) and {r["model"] for r in rows(host)} == {"api.example.com:big"}, rows(host))
        check("用量記得是哪一種、幾個字", made[-1].notes[0].get("kind") == "B1" and made[-1].notes[0].get("words", 0) > 0, made[-1].notes[:1])
        check("金鑰沒有送給主機", sent and not any(key in x or "sealed" in x for x in sent))
        now = host.engine_now()
        check("主機的頁面知道現在要花錢", now["state"] == "ready" and now["source"] == -1 and now["model"] == "api.example.com:big", now)
        check("別人的頁面不會以為要花他的錢", host.engine_now(ming)["state"] == "stopped" and host.engine_now(ming).get("source") != -1)
        n, _ = book(host, tmp, "Alpha", chapters=1, paras=3)
        host.settings.update({"prep": True, "mode": "rewrite"})
        host.prep._again()
        time.sleep(0.6)
        check("整本書：沒有選過就不做", len(rows(host)) == 4 and host.prep.status()["detail"].get(n, {}).get("mode", "off") == "off", (len(rows(host)), host.prep.status()))
        host.prep.choose(n, "pick", ["B1"])
        check("親手選了才做", until(lambda: len(rows(host)) == 7), len(rows(host)))
        # 這台自己的事不受影響：外部 API 可以同時做
        check("這台自己的書照樣處理，自己在用也不用停手", guest.prep.lent is False and guest.hand._me()["ready"] is True)
        # 主機自己的模型好了：不要錢的先
        count = len(made[-1].calls)
        mine.state = "ready"
        host.rewriter.wake()
        more = [" ".join(sentence(1, p, s) for s in range(3)) for p in range(4)]
        host.rewriter.set_plan(plan(more))
        until(lambda: len(rows(host)) == 11)
        check("有不用錢的模型可以用就不花錢", len(made[-1].calls) == count and host.engine_now().get("source") != -1, len(made[-1].calls) - count)
        mine.state = "none"
        # 到了上限
        made[-1].hold("這個月到上限了")
        check("到了上限：主機知道、寫出原因", until(lambda: not h.ready and "上限" in h.message), (h.state, h.message))
        guest.hand.use(0)
        check("換回這台的模型", until(lambda: any(x.ready and not x.outside for x in host.helpers.all()), 8) and guest.hand.snapshot()["source"] == 0 and guest.prep.lent is True)
        # 舊版的主機不懂「要花錢」：不能借給它
        guest.hand.host = lambda m, p, body=None: {k: v for k, v in talk(m, p, body).items() if k != "outside"}
        guest.hand.use(number)
        check("主機太舊、分不出要花錢：不借", until(lambda: guest.hand.state == "error") and "更新主機" in guest.hand.message and until(lambda: not host.helpers.all()), guest.hand.snapshot())
        # 能用的直接列出來
        folder = tmp / "models"
        folder.mkdir()
        for name in ("a.gguf", "big-00001-of-00002.gguf", "big-00002-of-00002.gguf", "mmproj-a.gguf", "note.txt"):
            (folder / name).write_bytes(b"x")
        guest.settings.update({"model_path": str(folder / "a.gguf"), "download_path": str(folder)})
        empty = guest.sources.save({"name": "沒金鑰", "url": "https://b.example.com/v1", "model": "m", "key": key})
        guest.sources._keys.pop(empty)
        guest.db.run("UPDATE source SET sealed='' WHERE id=?", (empty,))
        got = guest.hand.choices()
        check("裝好的模型、填好金鑰的外部 API 都列出來，不能用的不列", [c["name"] for c in got] == ["a.gguf", "big-00001-of-00002.gguf", "雲端"] and [c["now"] for c in got] == [False, False, True] and [c.get("pace") for c in got] == [12.4, None, None] and key not in json.dumps(got), got)
        guest.start_engine = lambda: None
        guest.hand.use(0, str(folder / "big-00001-of-00002.gguf"))
        check("選另一個模型檔：這台自己也換", guest.settings.get("model_path").endswith("big-00001-of-00002.gguf") and guest.hand.choices()[1]["now"])
        try:
            guest.hand.use(0, str(tmp / "guest" / "secret.gguf"))
            wrong = ""
        except hand.BadHost as e:
            wrong = str(e)
        check("沒有列出來的檔不收", "找不到" in wrong, wrong)
        try:
            guest.hand.use(99)
            wrong = ""
        except hand.BadHost as e:
            wrong = str(e)
        check("沒有那一組：說原因", "不在" in wrong, wrong)
    finally:
        guest.close()
        host.close()


def names(tmp):
    """兩個模型同時碰到同一個新名字：後回報的改成先到的寫法，存好的也改。"""
    host, _, _ = app_of(tmp / "host", "A")
    n, _ = book(host, tmp, "Names", chapters=1, paras=2)
    pair, s = PAIR, "Then Marlow went home."
    first = host.names.learn(n, "Marlow = 馬洛", [(s, "然後馬洛回家了。")], pair)
    second = host.names.learn(n, "Marlow = 馬羅", [(s, "然後馬羅回家了。")], pair)
    check("先回報的算數，後來的知道要改", first == {} and second == {"Marlow": ("馬羅", "馬洛")}, (first, second))
    check("一樣的不用改", host.names.learn(n, "Marlow = 馬洛", [(s, "然後馬洛回家了。")], pair) == {})
    texts = [f"{s} The river was cold."]
    p = lanes.srv.Rewriter.__init__.__globals__["Plan"](plan(texts, book_id=n), host.books.pair)
    key = p.paras[0]["key"]
    job = {"plan": p, "own": 0, "level": "ZH", "model": "A", "version": "v", "result": {(key, 0): "然後馬羅回家了。", (key, 1): "河很冷。"}}
    units, told, q = [(key, 0, p.paras[0]["sents"][0]), (key, 1, p.paras[0]["sents"][1])], [], host.hub.join("x")
    host.rewriter._have.setdefault((pair.id, "ZH"), set()).add(key)   # 已經存檔的
    host.rewriter._agree(job, "ZH", units, {1: "然後馬羅回家了。", 2: "河很冷。"}, second)
    while not q.empty():
        told.append(q.get())
    saved = json.loads(host.db.one("SELECT out FROM rewrite WHERE key=? AND level='ZH'", (key,))["out"])
    check("已經存檔的也改，頁面收到新的", saved == ["然後馬洛回家了。", "河很冷。"] and any(e["type"] == "para" and e["out"] == saved for e in told), (saved, told))
    host.close()


def settings(tmp):
    host, _, _ = app_of(tmp / "host", "A")
    from graded_reader.server import make_server, put_settings, serve_in_background
    server = make_server(host, 0)
    serve_in_background(server)
    base = f"http://127.0.0.1:{server.server_port}"
    status, d = ask(base, "PUT", "/api/settings", {"helping": {"on": True, "url": "http://evil"}})
    check("頁面不能直接改借給誰", status == 400 and host.settings.get("helping") == {}, (status, d))
    check("自己這台的網址沒有幫手那幾個", ask(base, "POST", "/api/help/hello", {"protocol": 1, "name": "x", "model": "m"})[0] == 404)
    check("看得到現在借給誰", ask(base, "GET", "/api/hand") == (200, {"state": "off", "message": "", "working": False, "url": "", "share": True, "source": 0, "choices": []}))
    check("還沒配對按開始：說原因", ask(base, "POST", "/api/hand/start", {})[1].get("error") == "bad_host")
    host.settings.update({"helping": {"on": True, "url": base}})
    host.hand.resume()
    check("通行碼解不開（換了電腦）：請他重新配對", host.hand.state == "error" and "重新配對" in host.hand.message)
    host.close()
    server.shutdown()
    _ = put_settings, BadSetting, vault


ALL = [pairing, working, losing, handing, paid, names, settings]


def main():
    for f in ALL:
        if ONLY and f.__name__ not in ONLY:
            continue
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            try:
                f(pathlib.Path(t))
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{f.__name__} 中斷", False, str(e))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過", flush=True)


ONLY = os.environ.get("PART", "").split(",") if os.environ.get("PART") else []
MUTANTS = [
    ("helpers.py", "share = not outside and (", "share = (", "paid", "只替自己做"),
    ("helpers.py", "and share != h.share and not h.outside:", "and share != h.share:", "paid", "也不能打開給全家"),
    ("rewrite.py", " and not (lane.engine.outside and lane is not self.lanes[0] and self._free(person))", "", "paid", "有不用錢的模型"),
    ("prep.py", 'if self.rewriter.costs(book["person"]) and not c.get("paid"):', 'if self.rewriter.pays(book["person"]) and not c.get("paid"):', "paid", "整本書：沒有選過就不做"),
    ("server.py", "if self.rewriter and self.rewriter.costs(person):", "if False:", "paid", "主機的頁面知道"),
    ("hand.py", 'if e.outside and d.get("outside") is not True:', "if False:", "paid", "主機太舊"),
    ("hand.py", 'lent = self.state != "off" and not self.source', 'lent = self.state != "off"', "paid", "這台自己的書照樣處理"),
    ("rewrite.py", "if lane.gone and not self._stop and not a.on_done and", "if False and", "losing", "別人接手"),
    ("helpers.py", "if not h or h.device != device or h.gone:", "if not h or h.gone:", "pairing", "冒充"),
    ("helpers.py", "if protocol != PROTOCOL:", "if False:", "pairing", "版本不同"),
    ("helpers.py", "if time.monotonic() - h.heard > LOST_S:", "if False:", "losing", "沒消息"),
    ("helpers.py", "if not call or call.id != number or call.cancelled or self.gone:", "if not call:", "working", "幫手馬上也停"),
    ("helpers.py", "yield text[:max(0, self.most - self.got + len(text))]", "yield text", "working", "太長就切斷"),
    ("helpers.py", "if self._job and not self._job.over and", "if self._job and", "handing", "不再給一次"),
    ("hand.py", "if not near(address):", "if False:", "pairing", "外面的網址"),
    ("hand.py", 'elif x.code in ("pair", "helper_version", "forbidden"):', "elif False:", "pairing", "移除"),
    ("hand.py", "if e.model != model:", "if False:", "losing", "換了模型"),
    ("hand.py", "if self.app.rewriter.wanted and not end and not engine.outside:", "if False:", "working", "先做自己的事"),
    ("hand.py", '        if number:\n            try:\n                self.host("POST", "/api/help/bye", {"id": number})', "        if number:\n            try:\n                pass", "pairing", "馬上離開"),
    ("hand.py", '            self.app.prep.lent = lent', "            pass", "losing", "先不處理"),
    ("rewrite.py", "                if clash:\n", "                if False:\n", "names", None),
    ("rewrite.py", 'job["result"].update({(key, j): t for j, t in enumerate(out)})', "return", "names", "頁面收到"),
    ("names.py", "clash[name] = said, table[name]", "pass", "names", "後來的知道"),
    ("server.py", 'if d.keys() & {"helping", "follow_host", "brought", "books_waiting"}:', "if False:", "settings", "不能直接改"),
    ("server.py", 'if k != "sealed"}', "}", "pairing", "通行碼不給"),
    ("lan.py", '| {"port", "helping", "follow_host", "brought"}', '| {"port", "brought"}', "pairing", "通行碼不給"),
]


def mutate():
    missed = 0
    for file, old, new, part, label in caught.left(MUTANTS):
        if label is None:
            continue
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old", "fonts", "*.gguf"))
            p = home / "graded_reader" / file
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests" / "test_helpers.py")], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PART": part, "GR_ROOT": str(home)}, timeout=300).stdout
        hit = any(line.startswith("FAIL") and any(x in line for x in label.split("|")) for line in out.splitlines())
        caught.mark((file, old, new, part, label), hit)
        missed += not hit
        print(f"{'抓到' if hit else '沒抓到'}  {file} {old[:50]!r}" + ("" if hit else f"\n{out[-600:]}"), flush=True)
    print("反證全部抓到" if not missed else f"{missed} 個沒抓到")
    return missed


if __name__ == "__main__":
    main()
    if "--mutants" in sys.argv and not BAD:
        sys.exit(bool(mutate()))
    sys.exit(bool(BAD))
