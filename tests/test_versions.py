"""每一份＝語言＋難度：代碼、提示詞、人名表、排程、背景處理、設定。假的模型，不連外面。
python3 tests/test_versions.py；--mutants 逐條改壞（約 1 分鐘）。"""
import http.client
import io
import json
import os
import pathlib
import sys
import tempfile

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import fixtures as fx  # noqa: E402
import test_doubt  # noqa: E402
from graded_reader import doubt, packs, prompts, segment  # noqa: E402
from test_doubt import BAD, check, until  # noqa: E402

PACKS = packs.Packs({"native": "zh-Hant", "languages": ["en"]}, pathlib.Path("/nonexistent"))

ver = lambda kind, pair: prompts.version_of(prompts.default(kind, pair) + prompts.locked(kind, pair))


def units():
    en, zh = PACKS.pair("en"), PACKS.pair("zh-Hant")
    check("原本的幾份不變", en.work == ["A2", "B1", "B2", "C1", "ZH"] and ver("ZH", en) == ver("ZH", prompts.PAIR) and en.slot("ZH") == "en/zh-Hant/ZH" and en.slot("B1") == "en/B1")
    yes, no = ["B1", "ZH", "ZH@B1", "T-ja", "T-ja@N3", "T-fr@A2"], ["N3", "T-en", "T-en@B1", "T-ja@B1", "T-xx", "ZH@N3", "ZH@", "", None, "SENSE"]
    check("做得到哪幾份", all(map(en.can, yes)) and not any(map(en.can, no)), [x for x in yes if not en.can(x)] + [x for x in no if en.can(x)])
    check("中文書可以翻成英文、不能翻成中文", zh.same and zh.can("T-en@A2") and not zh.can("ZH") and not zh.can("ZH@B1"))
    ja = prompts.default("T-ja@N3", en)
    check("指定難度：那種語言的提示詞接上那一級的規則", ja.startswith(prompts.default("T-ja", en)) and "learner of Japanese at level N3" in ja and PACKS.books["ja"].rules["N3"] in ja and "{" not in ja and "English" in ja, ja[-200:])
    check("各級的版本不同", len({ver(k, en) for k in ("T-ja", "T-ja@N3", "T-ja@N4", "ZH", "ZH@B1")}) == 5)
    check("使用者訊息寫翻譯，不是改寫", prompts.messages("T-ja@N3", ["Hi."], en)[1]["content"].startswith("Translate"))
    check("旁邊的難度是同一種語言的", en.near("T-ja@N3") == ["T-ja@N4", "T-ja@N3", "T-ja@N2", "T-ja@N1"] and en.near("ZH") == ["ZH"] and en.near("B1") == en.levels)
    look = doubt.Doubt(None)
    check("漏詞檢查照翻成的那種語言看", fx.LOOK(look, "T-ja@N3", "He left.", "彼は去った。", en.to("T-ja@N3")) == [] and fx.LOOK(look, "T-ja@N3", "He left.", "그는 갔다.", en.to("T-ja@N3")) != [])


def run(tmp):
    from graded_reader import server as srv
    ctl = tmp / "ctl.json"
    os.environ["FAKE_CTL"] = str(ctl)
    ctl.write_text(json.dumps({"load_s": 0.1}))
    app = srv.App(tmp / "data")
    server = srv.make_server(app)
    srv.serve_in_background(server)
    model = tmp / "fake.gguf"
    model.write_bytes(b"GGUF")
    app.settings.update({"prep": False, "model_path": str(model), "llama_path": os.environ.get("FAKE_LLAMA") or str(ROOT / "tests/fake_llama.py"), "dwell_ms": 0, "near_levels": 0, "pages_stock": 1})
    book = tmp / "b.epub"
    fx.rich_epub(book)

    def call(method, path, body=None, code=200):
        con = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=15)
        con.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        r = con.getresponse()
        got = json.loads(r.read() or b"null")
        return got if r.status == code else {"status": r.status, **(got or {})}
    try:
        call("POST", "/api/engine/start")
        until(lambda: app.engine.ready)
        number = app.books.add_file(io.BytesIO(book.read_bytes()), book.stat().st_size, "b.epub")
        number = number["id"] if isinstance(number, dict) else number
        pair, text = app.books.pair(number), "Elizabeth walked to the village with Jane. They talked for a long time."
        key = segment.key_of(text, pair.book)
        app.hub.join("p1")
        do = lambda **more: call("PUT", "/api/rewrite/plan", {"level": "B1", "paras": [{"text": text}], "pages": [[0]], "client": "p1", "title": "T", "book_id": number, "show": ["simple", "zh"], **more})
        saved = lambda level: (r := app.db.one("SELECT out FROM rewrite WHERE key=? AND level=?", (key, level))) and json.loads(r["out"])
        got = do(level="T-ja@N3", other="ZH@B1")
        check("左右放日文 N3 與中文 B1：兩份都做、分開存", until(lambda: saved("T-ja@N3") and saved("ZH@B1")) and not saved("B1") and not saved("ZH"), got)
        rows = {r["level"]: r["prompt"] for r in app.db.all("SELECT level, prompt FROM batch WHERE status='ok'")}
        check("用的是那一份的提示詞", rows == {k: ver(k, pair) for k in ("T-ja@N3", "ZH@B1")}, rows)
        got = do()
        check("沒有寫 other 就照舊", got["progress"]["show"] == ["B1", "ZH"] and until(lambda: saved("B1") and saved("ZH")), (got, saved("B1"), saved("ZH")))
        check("做不到的擋掉", do(level="T-en").get("status") == 400 and do(other="N3").get("status") == 400)
        # 人名表：照語言分，改一次每一級都換
        app.names._add(number, "Elizabeth", 1)
        for level in ("ZH", "ZH@B1"):
            app.db.run("UPDATE rewrite SET out=? WHERE key=? AND level=?", (json.dumps(["伊莉莎跟珍走到村子。", "她們聊了很久。"], ensure_ascii=False), key, level))
        app.db.run("INSERT OR REPLACE INTO name_said VALUES(?,?,?,?,0,0)", (number, "Elizabeth", "ZH", "伊莉莎"))
        app.names._tables.clear()
        app.prep.texts = lambda n: [(key, text)]
        app.names.set(number, "Elizabeth", "伊麗莎白")
        check("改譯名：指定難度的也一起換", all(saved(k)[0].startswith("伊麗莎白") for k in ("ZH", "ZH@B1")), [saved("ZH"), saved("ZH@B1")])
        # 平常看哪兩份：設定、這本單獨選的、做不到的當成沒選
        look = lambda own=None: app.books.versions(pair, "B1", own)
        check("沒選過：平常的難度與母語翻譯", look() == ("B1", "ZH"))
        check("設定存得進去", call("PUT", "/api/settings", {"versions": {"en": ["", "T-ja@N3"]}}).get("status") is None and look() == ("B1", "T-ja@N3"), look())
        check("這本單獨選的優先、語言包沒有的當成沒選", look(["T-fr@A2", "T-xx@A1"]) == ("T-fr@A2", "T-ja@N3"), look(["T-fr@A2", "T-xx@A1"]))
        check("設定寫錯的擋掉", call("PUT", "/api/settings", {"versions": {"en": ["", "T-ja@B1"]}}).get("status") == 400 and call("PUT", "/api/settings", {"versions": {"en": ["B1"]}}).get("status") == 400)
        app.books.set_state(number, {"versions": ["T-fr@A2", ""]})
        app.settings.update({"mode": "compare", "sides": {"en": ["simple", "zh"]}})
        b = next(b for b in app.prep._books() if b["id"] == number)
        check("背景處理照這本的兩份做", app.prep.kinds(b) == ["T-fr@A2", "T-ja@N3"], app.prep.kinds(b))
        check("書架數得到同一種語言的每一級", {"ZH", "T-fr", "T-fr@B1", "T-ja@N1", "B1"} <= set(app.prep.every(b)), app.prep.every(b))
        app.prep.choose(number, "pick", ["ZH@A2", "C1", "A2"])
        check("自己選：由簡到難，別種語言接在後面", app.db.one("SELECT value FROM person_state WHERE book_id=? AND key='prep'", (number,)) and json.loads(app.db.one("SELECT value FROM person_state WHERE book_id=? AND key='prep'", (number,))["value"])["kinds"] == ["A2", "C1", "ZH@A2"])
    finally:
        server.shutdown()
        app.close()


MUTANTS = [
    ("graded_reader/packs.py", "import json\n", "import json  # 對照\n", None),
    ("graded_reader/packs.py", " and (not level or level in self.steps(tag))", "", "做得到哪幾份"),
    ("graded_reader/packs.py", "not self.to(kind).same and ", "", "做得到哪幾份"),
    ("graded_reader/prompts.py", '.replace("{BOOK}", pair.book.name) + pair.rules(kind)', '.replace("{BOOK}", pair.book.name)', "接上那一級的規則"),
    ("graded_reader/names.py", "(level=? OR level GLOB ?)", "(level=? OR 0 AND level GLOB ?)", "指定難度的也一起換"),
    ("graded_reader/books.py", "if x and pair.can(x)", "if x", "語言包沒有的當成沒選"),
    ("graded_reader/prep.py", "*pair.near(one)]", "one]", "數得到同一種語言的每一級"),
    ("graded_reader/prep.py", "for k in order if k in kinds", "for k in kinds if k in order", "由簡到難"),
    ("graded_reader/rewrite.py", 'self.other = d.get("other") or self.pair.tag', "self.other = self.pair.tag", "兩份都做"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_versions.py")))
    units()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        run(pathlib.Path(t))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
