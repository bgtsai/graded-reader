"""模型來源與外部 API：金鑰怎麼存、各家參數不同、出錯時會不會一直送、用量。全部用假的伺服器（fake_api.py），不會連到外面。
python3 tests/test_sources.py [引擎…]（--no-pages 不開瀏覽器、--pages 只測頁面）；--mutants 逐條改壞（ONLY="名稱|名稱" 只跑幾個）。"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time

ROOT, HERE = pathlib.Path(__file__).resolve().parents[1], pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
from fake_api import KEY, Api  # noqa: E402
import caught
from test_backend import Client  # noqa: E402
from graded_reader.packs import PAIR  # noqa: E402

BAD = []
SENTS = [f"The {w} man number {n} walked slowly along the river and looked at the grey water for a long time." for n, w in enumerate("old young tall short poor rich sad happy".split())]


def check(name, ok, got=""):
    print("ok  " if ok else "FAIL", name, "" if ok else f" {got!r}"[:700], flush=True)
    if not ok:
        BAD.append(name)


def until(f, seconds=6):
    end = time.time() + seconds
    while time.time() < end:
        if f():
            return True
        time.sleep(0.02)
    return False


def keys_stored(tmp):
    """金鑰：不送給頁面、不寫進記錄、資料庫裡找不到。"""
    return b"".join(p.read_bytes() for p in (tmp / "data").rglob("*") if p.is_file())


def quirks(srv, api):
    """各家不收的參數：退回來就調整，學到以後第一次就對。"""
    from graded_reader.remote import Remote
    from graded_reader import prompts
    journal = type("J", (), {"note": lambda *a: None})()

    def one(**rules):
        api.rules, api.log[:] = rules, []
        kept = {}
        r = Remote({"id": 1, "name": "假的", "url": api.url, "model": "small-1", "learned": {}}, KEY, journal, keep=kept.update)
        text = [r.call(prompts.messages("B1", SENTS[:2], PAIR), 200).text() for _ in range(2)]
        return text, [x["body"] for x in api.posts()], [x["status"] for x in api.posts()], kept
    text, sent, codes, _ = one()
    check("一般的：一次就對", codes == [200, 200] and text[0].count("B1~") == 2 and "max_tokens" in sent[0] and sent[0]["stream_options"] == {"include_usage": True}, (codes, sent))
    for name, rules, tries, want in (
            ("只收 max_completion_tokens、溫度不能改、思考不能全關", {"new_limit": True, "fixed_temperature": True, "efforts": ["minimal", "low"]}, 4, lambda b: "max_tokens" not in b and "temperature" not in b and b["reasoning_effort"] == "minimal"),
            ("完全不認得思考的參數", {"efforts": []}, 4, lambda b: "reasoning_effort" not in b),
            ("不收回報用量的參數", {"no_usage": True}, 2, lambda b: "stream_options" not in b),
            ("錯誤外面多包一層（Gemini）", {"efforts": ["low"], "listed": True}, 3, lambda b: b["reasoning_effort"] == "low" and b["max_tokens"] > 5000)):
        text, sent, codes, kept = one(**rules)
        check(f"{name}：調整 {tries - 1} 次就好，之後不用再試", codes == [400 if name != "不收回報用量的參數" else 422] * (tries - 1) + [200, 200] and want(sent[-1]) and text[1].count("B1~") == 2 and kept, (codes, sent[-1], kept))
    from graded_reader.llm import Down, ModelError
    api.rules, api.log[:] = {"new_limit": True, "old_limit": True}, []
    r = Remote({"id": 1, "name": "假的", "url": api.url, "model": "small-1", "learned": {}}, KEY, journal)
    try:
        r.call(prompts.messages("B1", SENTS[:1], PAIR), 200).text()
        got = None
    except Down as e:
        got = e
    check("怎麼調都不收：試幾次就停，不會一直送", got and got.wait is None and len(api.posts()) <= 7, (got, len(api.posts())))
    api.rules, api.log[:] = {"thinks": 1000, "efforts": None}, []
    r = Remote({"id": 1, "name": "假的", "url": api.url, "model": "small-1", "learned": {}}, KEY, journal)
    try:
        r.call(prompts.messages("B1", SENTS[:1], PAIR), 200).text()
        got = ""
    except ModelError as e:
        got = str(e)
    again = r.call(prompts.messages("B1", SENTS[:1], PAIR), 200).text()
    check("思考把長度用完：說清楚，下一次多留", "思考" in got and "B1~" in again, (got, again))
    api.rules = {}


def tls(tmp):
    """加密的連線：收得到、等字的時候中斷得了。"""
    from graded_reader import remote
    api = Api(tmp)
    os.environ["SSL_CERT_FILE"] = str(api.cert)
    remote._context.cache_clear()
    r = remote.Remote({"id": 1, "name": "x", "url": api.url, "model": "small-1", "learned": {}}, KEY, type("J", (), {"note": lambda *a: None})())
    from graded_reader import prompts
    from graded_reader.llm import Cancelled, Down
    check("加密的連線收得到", r.call(prompts.messages("B1", SENTS, PAIR), 900).text().count("B1~") == 8)
    api.rules = {"delay": 1.5}
    call, took = r.call(prompts.messages("B1", SENTS, PAIR), 900), []

    def read():
        begin = time.time()
        try:
            call.text()
        except Cancelled:
            took.append(time.time() - begin)
    t = threading.Thread(target=read)
    t.start()
    time.sleep(0.5)
    call.cancel()
    t.join(3)
    check("加密的連線等字時馬上中斷", took and took[0] < 1, took)
    del os.environ["SSL_CERT_FILE"]
    remote._context.cache_clear()
    try:
        r.call(prompts.messages("B1", SENTS, PAIR), 900).text()
        got = None
    except Down as e:
        got = e
    check("憑證不對就不送，要使用者處理", got and got.wait is None and "憑證" in str(got), got)
    remote._context.cache_clear()
    api.close()


def run(tmp):
    from graded_reader import remote, server as srv, vault
    remote.AGAIN_S = (0.4, 0.8, 1.2)
    os.environ["FAKE_CTL"] = str(tmp / "ctl.json")
    (tmp / "ctl.json").write_text("{}")
    api = Api()
    quirks(srv, api)
    if os.name == "posix":
        tls(tmp)
    api.log.clear()

    for url, ok in (("https://api.openai.com/v1/", True), ("https://x.com/v1/chat/completions", True), ("http://192.168.1.5:1234/v1", True), ("http://localhost:11434/v1", True), ("http://api.x.com/v1", False), ("api.x.com", False),
                    ("https://a:b@x.com", False), ("ftp://x.com", False)):
        try:
            got = remote.base_of(url)
        except remote.BadUrl as e:
            got = e
        check(f"網址 {url}", isinstance(got, str) == ok and (not ok or not got.endswith(("/", "completions"))), got)

    app = srv.App(tmp / "data")
    model = tmp / "fake.gguf"
    model.write_bytes(b"GGUF" + b"0" * 100)
    app.settings.update({"model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py"), "dwell_ms": 0, "prep": True, "near_levels": 1})
    server = srv.make_server(app, 0)
    srv.serve_in_background(server)
    c = Client(server)
    try:
        whole(app, c, api, tmp, vault)
    finally:
        server.shutdown()
        app.close()
    left = keys_stored(tmp)
    check("整個資料夾找不到金鑰", KEY.encode() not in left)
    check("紀錄裡找不到書的內文", "walked slowly" not in "".join(p.read_text(encoding="utf-8", errors="replace") for p in (tmp / "data").rglob("*.log")))
    # 重開：能加密的系統記得，不能的要再填一次
    app = srv.App(tmp / "data")
    try:
        app.first_start()
        check("重開之後還是用那一組", app.engine.outside and app.settings.get("source") == app.engine.id and (app.engine.ready == vault.can_keep), app.engine.snapshot())
        if not vault.can_keep:
            check("沒有金鑰會說要去填", "金鑰" in app.engine.message, app.engine.message)
    finally:
        app.close()
    api.close()


def whole(app, c, api, tmp, vault):
    app.start_engine()
    check("先用電腦上的模型", until(lambda: app.engine.ready) and not app.engine.outside, app.engine.snapshot())
    local = app.engine
    good = {"name": "假的一家", "url": api.url + "/", "model": "small-1", "key": f" {KEY}\n", "price_in": 1, "price_out": 4}
    for name, change, word in (("沒填金鑰", {"key": ""}, "金鑰"), ("沒填網址", {"url": ""}, "網址"), ("沒填模型", {"model": " "}, "模型"), ("價格是負的", {"price_in": -1}, "價格"), ("金鑰有中文", {"key": "金鑰"}, "金鑰")):
        s, d = c("POST", "/api/sources", {**good, **change})
        check(f"{name}：不存、說原因", s == 400 and word in d["message"], (s, d))
    s, d = c("POST", "/api/sources", good)
    one = d.get("id")
    check("存好：頁面拿不到金鑰", s == 200 and d["sources"][0]["has_key"] and KEY not in json.dumps(d) and d["now"] == 0, d)
    row = app.db.one("SELECT * FROM source")
    check("資料庫裡的金鑰是加密過的" if vault.can_keep else "不能加密的系統不存金鑰", KEY not in str(row) and bool(row["sealed"]) == vault.can_keep and (not vault.can_keep or vault.unseal(row["sealed"]) == KEY), row)

    # ---- 試一次、列模型 ----
    s, d = c("POST", "/api/sources/try", good)
    check("試一次：真的改寫兩句、說用了多少", s == 200 and d["text"].count("B1~") == 2 and d["tok_in"] > 100, (s, d))
    check("還沒存的試一次不記帳", app.db.one("SELECT count(*) n FROM usage")["n"] == 0)
    s, d = c("POST", "/api/sources/try", {"id": one, "model": "nothing"})
    check("模型名稱不對：說得出來", s == 502 and "nothing" in d["message"], (s, d))
    s, d = c("POST", "/api/sources/try", {**good, "key": "sk-wrong-secret"})
    check("金鑰不對：說得出來，訊息裡沒有金鑰", s == 502 and "金鑰不對" in d["message"] and "sk-wrong-secret" not in d["message"], (s, d))
    s, d = c("POST", "/api/sources/models", {"id": one})
    check("列出可以用的模型", s == 200 and d["models"] == ["big-1", "small-1"], (s, d))
    n = len(api.log)
    s, d = c("POST", "/api/sources/models", {"id": one, "url": "https://evil.example/v1"})
    check("換了一家就要重填金鑰，不會把金鑰送過去", s == 400 and "重新填" in d["message"] and len(api.log) == n, (s, d))

    # ---- 換過去 ----
    api.log.clear()
    s, d = c("POST", f"/api/sources/{one}/use")
    check("換過去：馬上可以用，電腦上的模型關掉", s == 200 and app.engine.outside and app.engine.ready and local.state == "stopped" and local._proc is None, (d, local.snapshot()))
    texts = [f"{a} {b}" for a, b in zip(SENTS, SENTS[1:])]
    plan = {"client": "t", "book_id": 7, "title": "T", "level": "B1", "show": ["simple"], "before": "", "paras": [{"text": t, "chapter": "1"} for t in texts], "pages": [[0, 1], [2], [3]], "now": True}
    app.hub.join("t")
    c("PUT", "/api/rewrite/plan", plan)
    check("改寫正在讀的幾頁", until(lambda: app.rewriter.progress()["done"] == 4 and app.rewriter.progress()["ahead"] == 2), app.rewriter.progress())
    time.sleep(0.4)
    have = {r["level"] for r in app.db.all("SELECT DISTINCT level FROM rewrite")}
    check("上下各一級不預先做、背景處理不做（要錢）", have == {"B1"} and app.prep.on and not app.prep._wanted(app.prep._books()), have)
    row = app.db.one("SELECT DISTINCT model, engine FROM batch")
    check("紀錄分得出是哪一個來源", row == {"model": "127.0.0.1:small-1", "engine": "假的一家"}, row)
    used = app.db.all("SELECT * FROM usage")
    check("每次請求都記用量、照價格算錢", len(used) == len(api.posts()) and all(u["exact"] and u["book_id"] == 7 and u["kind"] == "B1" and u["words"] and abs(u["cost"] - (u["tok_in"] + 4 * u["tok_out"]) / 1e6) < 1e-12 for u in used), used[:2])
    app.settings.update({"api_near": True})
    app.rewriter.wake()
    check("打開之後才做上下各一級", until(lambda: {r["level"] for r in app.db.all("SELECT DISTINCT level FROM rewrite")} == {"A2", "B1", "B2"}))
    app.settings.update({"api_near": False})
    time.sleep(0.3)

    # ---- 查字跟改寫同時 ----
    api.rules = {"delay": 0.25}
    api.log.clear()
    more = [f"Again {t}" for t in texts]
    c("PUT", "/api/rewrite/plan", {**plan, "paras": [{"text": t, "chapter": "1"} for t in more], "pages": [[0, 1, 2, 3]]})
    until(lambda: api.posts())
    time.sleep(0.2)
    s, d = c("POST", "/api/ask/sense", {"word": "grey", "sentence": SENTS[0], "book_id": 7})
    check("查字有答案", s == 200 and "意思" in d["zh"], (s, d))
    check("查字沒有打斷正在改寫的那一批", until(lambda: app.rewriter.progress()["done"] == 8) and len([p for p in api.posts() if "Rewrite these" in p["user"]]) == 1 and not any(p.get("cut") for p in api.posts()), [(p["user"][:20], p.get("cut")) for p in api.posts()])
    check("查字也記用量", app.db.one("SELECT count(*) n FROM usage WHERE kind='ask' AND book_id=7")["n"] == 1)

    # ---- 翻到別的地方：中斷，中斷的也記 ----
    api.log.clear()
    n = app.db.one("SELECT count(*) n FROM usage")["n"]
    third = [f"Third {t}" for t in texts]
    c("PUT", "/api/rewrite/plan", {**plan, "paras": [{"text": t, "chapter": "1"} for t in third], "pages": [[0, 1, 2, 3]]})
    until(lambda: api.posts())
    time.sleep(0.6)
    api.rules = {}
    fourth = [f"Fourth {t}" for t in texts]
    c("PUT", "/api/rewrite/plan", {**plan, "paras": [{"text": t, "chapter": "1"} for t in fourth], "pages": [[0, 1]]})
    check("翻到別的地方：關掉連線、先做眼前的", until(lambda: app.rewriter.progress()["done"] == 4) and until(lambda: any(p.get("cut") for p in api.posts())), api.posts()[0].get("cut"))
    row = app.db.all("SELECT * FROM usage")[n]
    check("中斷的那次也記，標成估的", not row["exact"] and row["tok_in"] > 50 and row["tok_out"] > 0, row)

    # ---- 出錯 ----
    def page(word, n=1):
        api.log.clear()
        c("PUT", "/api/rewrite/plan", {**plan, "paras": [{"text": f"{word} {t}", "chapter": "1"} for t in texts[:n]], "pages": [list(range(n))]})
    api.rules = {"fail": [500, "Internal error"], "times": 2}
    page("Fifth")
    check("對方出錯：說會再試", until(lambda: "再試" in app.engine.message, 3), app.engine.message)
    check("過一陣子自己好了、接著做完，不算這一段失敗", until(lambda: app.rewriter.progress()["done"] == 2) and len(api.posts()) == 3 and not app.rewriter._fails, (len(api.posts()), app.rewriter._fails))
    api.rules = {"fail": [429, "Rate limit reached"], "times": 2, "after": 1}
    page("Sixth")
    check("太快被擋：照它說的等，等到就做完", until(lambda: app.rewriter.progress()["done"] == 2) and [p["status"] for p in api.posts()] == [429, 429, 200] and api.posts()[1]["at"] - api.posts()[0]["at"] >= 0.95 and app.engine.ready, [p["status"] for p in api.posts()])
    api.rules = {"break_after": 3}
    page("Seventh", 3)
    until(lambda: not app.engine.ready, 3)
    api.rules = {}
    check("講到一半斷掉：前面的留著，只重送沒寫完的", until(lambda: app.rewriter.progress()["done"] == 6) and len(api.posts()) == 2 and "[4]" in api.posts()[1]["user"] and "[5]" not in api.posts()[1]["user"], [p["user"][-300:] for p in api.posts()][1:])
    api.rules = {"fail": [429, "You exceeded your current quota", "insufficient_quota"]}
    page("Eighth")
    check("額度用完：停住、說原因", until(lambda: "額度" in app.engine.message, 3) and app.engine.state == "error", app.engine.message)
    n = len(api.posts())
    s, d = c("POST", "/api/ask/sense", {"word": "water", "sentence": SENTS[1]})
    time.sleep(1.5)
    check("停住之後一次都不再送", len(api.posts()) == n == 1 and s == 503, (n, len(api.posts()), s))
    api.rules = {}
    c("POST", "/api/engine/start")
    check("處理好按啟動就繼續", until(lambda: app.rewriter.progress()["done"] == 2), app.engine.snapshot())

    # ---- 上限、實際用量 ----
    s, d = c("GET", "/api/sources")
    u = d["sources"][0]["used"]
    check("這個月用了多少", u["month"]["times"] == app.db.one("SELECT count(*) n FROM usage")["n"] and u["month"]["cost"] > 0 and u["month"]["guessed"] >= 1, u)
    app.db.run("UPDATE usage SET at=at-40*86400 WHERE id=(SELECT max(id) FROM usage)")
    app.db.run("INSERT INTO usage(at,source_id,model,kind,book_id,words,tok_in,tok_out,exact,cost) VALUES(?,?,?,?,?,?,?,?,?,?)", (time.time(), one, "x", "ZH", 7, 2000, 5000, 4000, 1, 0.01))
    u = c("GET", "/api/sources")[1]["sources"][0]
    check("上個月的不算在這個月；做得夠多就有實際的比例", u["used"]["all"]["times"] == u["used"]["month"]["times"] + 1 and u["rates"].get("ZH") == [2.5, 2.0] and "B1" not in u["rates"], u)
    spent = u["used"]["month"]["cost"]
    c("POST", f"/api/sources/{one}", {"cap": spent + 1e-6})
    page("Capped")
    check("到了上限就停：做完手上這一次，之後不再送", until(lambda: app.engine.state == "error" and "上限" in app.engine.message, 3) and len(api.posts()) == 1, (app.engine.message, len(api.posts())))
    page("Capped again")
    c("POST", "/api/engine/start")
    time.sleep(0.5)
    check("到了上限，按啟動也不會送", not api.posts() and app.engine.state == "error", len(api.posts()))
    c("POST", f"/api/sources/{one}", {"cap": None})
    check("拿掉上限就繼續", until(lambda: app.rewriter.progress()["done"] == 2), app.engine.snapshot())

    # ---- 改、移除、換回來 ----
    s, d = c("POST", f"/api/sources/{one}", {"model": "big-1", "name": "換大的"})
    check("改模型不用重填金鑰，正在用的馬上換", s == 200 and app.engine.model.endswith(":big-1") and app.engine.ready, (s, d))
    page("Ninth")
    check("真的用新的模型", until(lambda: app.rewriter.progress()["done"] == 2) and api.posts()[0]["body"]["model"] == "big-1")
    s, d = c("POST", "/api/sources", {**good, "name": "第二組"})
    two = d["id"]
    s, d = c("POST", "/api/sources/0/use")
    check("換回電腦上的模型", s == 200 and app.engine is app.local and until(lambda: app.engine.ready), app.engine.snapshot())
    api.log.clear()
    c("PUT", "/api/rewrite/plan", {**plan, "paras": [{"text": f"Tenth {t}", "chapter": "1"} for t in texts[:1]], "pages": [[0]]})
    check("換回來之後不再送到外面", until(lambda: app.rewriter.progress()["done"] == 2) and not api.posts(), api.posts())
    c("POST", f"/api/sources/{two}/use")
    s, d = c("DELETE", f"/api/sources/{two}")
    check("移除正在用的：換回電腦上的", s == 200 and app.engine is app.local and [x["id"] for x in d["sources"]] == [one], d)
    check("移除之後金鑰真的刪掉、用量還在", app.db.one("SELECT sealed FROM source WHERE id=?", (two,))["sealed"] == "" and app.db.one("SELECT count(*) n FROM usage")["n"] > 5)
    s, d = c("POST", f"/api/sources/{two}/use")
    check("移除的不能用", s == 404)
    from graded_reader.lan import ALLOW
    check("其他裝置看不到、改不了來源", not any(p.fullmatch(u) for m, p in ALLOW for u in ("/api/sources", "/api/sources/1", "/api/sources/1/use", "/api/sources/try", "/api/sources/models")))
    # 用這台電腦時選好要準備的書，換成外部 API 不能自己開始花錢
    import fixtures as fx
    path = fx.epub(tmp / "b.epub", title="Paid", chapters=["The second book has its own words, and they are not the same. " * 40])
    with open(path, "rb") as f:
        book = app.books.add_file(f, os.path.getsize(path), "b.epub")["id"]
    app.engine.pause()
    app.prep.changed()
    until(lambda: book in app.prep._out)
    c("PUT", f"/api/books/{book}/prep", {"mode": "pick", "kinds": ["A2"]})
    api.log.clear()
    # 手上那一批還沒停下來，engine 還是舊的：這時候也要照新的來源算（Windows 上連關掉的埠要兩秒，真的發生過）
    swap, app.rewriter._swap = app.rewriter._swap, lambda lane: None
    s, _ = c("POST", f"/api/sources/{one}/use")
    check("還沒停下來就照新的算", s == 200 and app.prep.status()["detail"][book]["mode"] == "off", (s, app.prep.status()["detail"][book]))
    app.prep.choose(book, "pick", ["A2"])
    check("還沒停下來時選的也算數", app.prep.status()["detail"][book]["mode"] == "pick" and app.books.state(book)["prep"]["paid"], app.books.state(book))
    got = app.words.translate("Asked while the old one is stopping.", "", app.rewriter, PAIR)
    check("還沒停下來時查字：問新的", got["zh"] and api.posts() and app.db.one("SELECT model FROM answer ORDER BY rowid DESC LIMIT 1")["model"] == app.engine.model, got)
    c("PUT", f"/api/books/{book}/prep", {"mode": "off", "kinds": []})
    app.rewriter._swap = swap
    app.use_source(0)
    c("PUT", f"/api/books/{book}/prep", {"mode": "pick", "kinds": ["A2"]})
    api.log.clear()
    s, _ = c("POST", f"/api/sources/{one}/use")
    time.sleep(1)
    check("只做親手選的書：換過來之前選的不算", not api.posts() and app.prep.status()["detail"][book]["mode"] == "off", (len(api.posts()), app.prep.status()["detail"][book]))
    c("PUT", f"/api/books/{book}/prep", {"mode": "pick", "kinds": ["A2"]})
    check("用外部 API 時選的才做", until(lambda: app.prep.status()["state"] == "done") and api.posts(), app.prep.status())


def pages(pw, name, tmp):
    """書架的〔設定〕：新增、試一次、換過去、換回來。"""
    from test_flow import SHOTS, Case
    api = Api()
    c = Case(pw, name, tmp)
    pg, js, until_, ok = c.pg, c.js, c.until, c.ok
    button = lambda text: pg.locator("dialog").last.get_by_role("button", name=text, exact=True)
    text = "[...document.querySelectorAll('dialog')].at(-1).innerText"
    shot = lambda n: SHOTS and pg.screenshot(path=str(SHOTS / f"sources_{n}_{name}.png"))
    try:
        c.app.settings.update({"prep": True})
        c.app.start_engine()
        until(lambda: c.app.engine.ready)
        pg.goto(c.base + "/")
        pg.get_by_role("button", name="設定", exact=True).click()
        c.tab("model")
        until_("document.querySelector('.m-list')")
        ok("一開始只有這台電腦，使用中", js("document.querySelectorAll('.m-list li').length") == 1 and "使用中" in js("document.querySelector('.m-list').innerText") and js("document.querySelector('.m-local').offsetHeight > 0 && document.querySelector('.m-out').hidden"))
        button("新增").click()
        pg.locator("#m-known").select_option("Gemini")
        ok("選一家就填好網址、名稱", js("[document.querySelector('#m-url').value, document.querySelector('#m-name').value]") == ["https://generativelanguage.googleapis.com/v1beta/openai", "Gemini"])
        button("儲存").click()
        ok("沒填金鑰：說原因、不關掉", until_(f"/還沒填/.test({text})") and js("document.querySelectorAll('dialog').length") == 2)
        pg.locator("#m-url").fill(api.url)
        pg.locator("#m-url").fill("http://localhost:9/v1")
        pg.locator("#m-key").fill("sk-wrong")
        pg.locator("#m-key").press("Tab")
        ok("連不上：說原因，不是程式出錯", until_(f"/連不上/.test({text})"), js(text))
        pg.locator("#m-url").fill(api.url)
        pg.locator("#m-url").press("Tab")
        ok("填了金鑰就自己去問；不對當場知道，可以再問一次", until_(f"/金鑰不對/.test({text})") and button("再問一次").is_visible() and js("document.querySelector('.m-models').hidden"), js(text))
        pg.locator("#m-model").fill("small-1")
        button("試一次").click()
        ok("金鑰不對：當場知道", until_(f"/金鑰不對/.test({text})"), js(text))
        pg.locator("#m-key").fill(KEY)
        pg.locator("#m-key").press("Tab")
        ok("換成對的：說金鑰可以用，模型直接列出來", until_("document.querySelectorAll('.m-models li').length === 2") and "金鑰可以用" in js(text) and not button("再問一次").is_visible(), js(text))
        ok("已經填的那一個寫選了", js("document.querySelector('.m-models [aria-current]').innerText").startswith("small-1"))
        pg.get_by_role("button", name="選 big-1", exact=True).click()
        ok("按了就選", pg.locator("#m-model").input_value() == "big-1" and js("document.querySelector('.m-models [aria-current]').innerText").startswith("big-1"))
        pg.locator("#m-model").fill("sma")
        ok("打幾個字就只列對得上的", js("[...document.querySelectorAll('.m-models .m-name')].map((e) => e.textContent).join()") == "small-1")
        pg.locator("#m-model").fill("other")
        ok("名單裡沒有：說可以照用", "名單裡沒有這個名稱" in js(text) and js("document.querySelector('.m-models').hidden"))
        shot("models")
        pg.locator("#m-model").fill("small-1")
        button("試一次").click()
        ok("試一次：看得到改寫的樣子", until_(f"/可以用.*B1~/s.test({text})"), js(text))
        before = js(f"{text}.match(/一本 10 萬字.*/)[0]")
        pg.locator("#m-price_in").fill("1")
        pg.locator("#m-price_out").fill("4")
        after = js(f"{text}.match(/一本 10 萬字.*/)[0]")
        ok("填了價格就換算成一本書多少錢", "填了價格" in before and "US$0.90" in after and "US$1 約可以用" in after, (before, after))
        pg.locator("#m-currency").select_option("TWD")
        ok("換幣別跟著變", "NT$0.90" in js(text), js(text))
        shot("edit")
        pg.locator("#m-cap").fill("abc")
        button("儲存").click()
        ok("上限不是數字：說原因", until_(f"/要是數字/.test({text})"))
        pg.locator("#m-cap").fill("50")
        button("儲存").click()
        ok("存好就直接用，電腦上的模型關掉", until(lambda: c.app.engine.outside and c.app.engine.ready) and until_("document.querySelectorAll('dialog').length === 1 && document.querySelector('.m-local').hidden") and c.app.local.state == "stopped", c.app.engine.snapshot())
        ok("說清楚內文會送到哪裡", "會送到 127.0.0.1" in js(text) and "使用「Gemini」" in js(text), js(text))
        ok("關掉裡面的對話框，後面的頁面還是不捲", js("document.documentElement.style.overflow") == "hidden")
        ok("背景處理說要逐本選才做", "按過〔開始處理〕" in js(text))
        shot("using")
        # 幫忙其他使用者：能用的直接列出來
        mine = lambda: js("[...document.querySelector('#s-host').closest('.gr-sec').querySelectorAll('.gr-list>li')].map((li) => li.innerText.replace(/\\s+/g, ' '))")
        ok("能用的模型直接列出來：這台裝好的、填好金鑰的 API", until(lambda: len(mine()) == 2) and mine()[0].startswith("fake.gguf") and "使用中" in mine()[0] and mine()[1].startswith("Gemini") and "照用量付錢" in mine()[1], mine())
        pg.get_by_role("button", name="用 Gemini 幫忙", exact=True).click()
        ok("按了就換，寫清楚錢誰付、誰能用", until(lambda: "使用中" in mine()[1]) and c.app.hand.source and "錢從你的帳戶付" in js(text), mine())
        shot("help")
        pg.get_by_role("button", name="用 fake.gguf 幫忙", exact=True).click()
        ok("換回來", until(lambda: "使用中" in mine()[0]) and c.app.hand.source == 0, mine())
        ok("金鑰沒有留在頁面上", KEY not in js("document.documentElement.outerHTML + [...document.querySelectorAll('input')].map((i) => i.value).join()"))
        pg.get_by_role("button", name="編輯 Gemini").click()
        ok("編輯時看不到金鑰，但說已經存了", js("document.querySelector('#m-key').value") == "" and "已經存好" in js("document.querySelector('#m-key').placeholder"))
        pg.locator("#m-model").fill("big-1")
        button("儲存").click()
        ok("改模型馬上換", until(lambda: c.app.engine.model.endswith(":big-1")), c.app.engine.model)
        pg.get_by_role("button", name="使用 這台電腦").click()
        ok("換回這台電腦", until(lambda: not c.app.engine.outside and c.app.engine.ready) and until_("!document.querySelector('.m-local').hidden && document.querySelector('.m-out').hidden"))
        pg.get_by_role("button", name="編輯 Gemini").click()
        button("移除").click()
        ok("移除先問：金鑰救不回來", "金鑰會刪掉" in js(text))
        button("移除").click()
        ok("移除", until_("document.querySelectorAll('.m-list li').length === 1 && document.querySelectorAll('dialog').length === 1") and not c.app.sources.rows())
        pg.keyboard.press("Escape")

        # ---- 書架上逐本決定，要錢的先算給人看 ----
        import fixtures as fx
        c.app.settings.update({"batch_words": 100})
        book = c.add(fx.epub(c.tmp / "b.epub", title="Paid", chapters=["The second book has its own words, and they are not the same. " * 40]))
        app = c.app
        app.prep.changed()
        ok("這台電腦的：自動做完整本", until(lambda: app.prep.status()["detail"].get(book, {}).get("share", {}).get("B1", (0, 1))[0] > 0 and app.prep.status()["state"] == "done", 20), (app.prep.status(), app.engine.snapshot()))
        app.settings.update({"levels": {"en": "C1"}})
        one = app.sources.save({"name": "假的", "url": api.url, "model": "small-1", "key": KEY, "price_in": 1, "price_out": 4})
        api.log.clear()
        app.use_source(one)
        pg.goto(c.base + "/")
        c.rest(1200)
        ok("換成外部 API：沒有選過的書不會自己做，連自動的也不會", not api.posts() and app.prep.status()["detail"][book]["kinds"] == [], app.prep.status()["detail"])
        ok("書架上還是看得到以前做好的", until_("/不處理[^]*B1[^]*✓/.test(document.querySelector('.gr-ready').innerText)"), js("document.querySelector('.gr-ready')?.innerText"))
        pg.locator(".gr-trio-set").click()
        until_("document.querySelector('.r-list')")
        ok("用外部 API 沒有自動", js("[...document.querySelectorAll('.r-set .gr-seg button')].map((b) => b.textContent)") == ["自己選", "不要"])
        pg.get_by_role("switch", name="改寫 C1", exact=True).click()
        c.rest(700)
        ok("選了先寫要多少錢，還沒開始", "US$" in js("document.querySelector('.r-total').textContent") and not api.posts() and app.prep.status()["detail"][book]["kinds"] == [], js(text))
        shot("choose")
        button("開始處理").click()
        ok("按〔開始處理〕才做、做完", until(lambda: app.prep.status()["state"] == "done", 15) and api.posts() and {u["kind"] for u in app.db.all("SELECT kind FROM usage WHERE source_id=?", (one,))} == {"C1"}, app.prep.status())
        ok("做完會說", until_("/選的都已完成/.test(document.querySelector('.r-total').textContent)"), js(text))
        pg.keyboard.press("Escape")
        app.use_source(0)
        app.prep.choose(book, "pick", ["A2", "B2"])
        until(lambda: app.engine.ready)
        api.log.clear()
        app.use_source(one)
        until(lambda: app.prep.status()["detail"][book]["mode"] == "off", 5)  # 狀態是背景算的，慢的電腦要等一下
        c.rest(1000)
        ok("用這台電腦時選的，換成外部 API 不算數：只做親手選的書", not api.posts() and app.prep.status()["detail"][book]["mode"] == "off", app.prep.status()["detail"])
        ok("沒有錯誤訊息", not [e for e in c.errs if "Failed to load resource" not in e], c.errs[:4])
    except Exception as e:  # noqa: BLE001 — 前面找到的問題要留著
        shot("stopped")
        ok("測試中斷", False, str(e)[:500])
    finally:
        c.close()
        api.close()


MUTANTS = [
    ("", "", "", "什麼都沒改壞"),
    ("vault.py", "if text and can_keep else \"\"", "if text and can_keep else text", "不能加密的系統不存金鑰"),
    ("sources.py", "if url.split(\"/\")[2] != old[\"url\"].split(\"/\")[2]:", "if False:", "換了一家就要重填金鑰"),
    ("remote.py", ".replace(self.key, tr(\"（金鑰）\"))", "", "訊息裡沒有金鑰"),
    ("remote.py", "if fixes > FIX_MAX:", "if fixes > 40:", "怎麼調都不收"),
    ("remote.py", "if e.wait is None:\n                return self._set", "if False:\n                return self._set", "停住之後一次都不再送"),
    ("remote.py", "if full and self.state == \"ready\":", "if False:", "到了上限就停"),
    ("remote.py", "if self.sent:  #", "if self.sent and self.finish:  #", "中斷的那次也記"),
    ("rewrite.py", "return {**s, \"near_levels\": 0} if (lane or self.lanes[0]).engine.outside", "return s if (lane or self.lanes[0]).engine.outside", "上下各一級不預先做"),
    ("rewrite.py", "        if self.pays():\n            return self._ask_outside(messages, max_tokens, slot, book_id, note)\n", "", "查字沒有打斷"),
    ("rewrite.py", "except Down as e:  # 不是這一段的問題，不算它失敗\n            status, reason = \"interrupted\"", "except Down as e:\n            status, reason = \"failed\"", "不算這一段失敗"),
    ("rewrite.py", "return self._new_engine or self.engine", "return self.engine", "還沒停下來"),
    ("prep.py", "if self.rewriter.costs(book[\"person\"]) and not c.get(\"paid\"):", "if False:", "只做親手選的書"),
    ("server.py", "        if old is not new:\n            old.stop()\n", "", "電腦上的模型關掉"),
]


def mutants():
    import shutil
    only = [x for x in os.environ.get("ONLY", "").split("|") if x]
    for k, (file, old, new, want) in caught.left(enumerate(MUTANTS), lambda x: x[1]):
        if k and only and want not in only:
            continue
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            for d in ("graded_reader", "packs", "tests", "ui", "model-test"):
                shutil.copytree(ROOT / d, t / d)
            (t / "build").mkdir()
            os.symlink(ROOT / "build/out", t / "build/out")
            os.symlink(ROOT / "web", t / "web")
            if file:
                p = t / "graded_reader" / file
                code = p.read_text(encoding="utf-8")
                assert code.count(old) == 1, (file, old)
                p.write_text(code.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(t / "tests/test_sources.py"), "--no-pages"], capture_output=True, text=True, timeout=200)
        fails = [x for x in r.stdout.splitlines() if x.startswith("FAIL")]
        hit = any(want in f for f in fails) if k else not fails and "全部通過" in r.stdout
        caught.mark(MUTANTS[k], hit)
        check(f"反證 {'抓到' if hit else '沒抓到'} {file} {want}", hit, (fails or [r.stdout[-300:] + r.stderr[-500:]])[:3])


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        mutants()
    else:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            if "--pages" not in sys.argv:
                run(pathlib.Path(t))
        if "--no-pages" not in sys.argv:
            from playwright.sync_api import sync_playwright
            import test_flow
            import test_position
            test_flow.check = test_position.check = check
            with sync_playwright() as pw:
                for name in test_flow.ENGINES:
                    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                        pages(pw, name, pathlib.Path(t))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.stdout.flush()
    os._exit(bool(BAD))
