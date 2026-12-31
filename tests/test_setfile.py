"""設定檔的後端：提示詞、每本書自己的、外部 API 與金鑰、誰能動哪些、復原。頁面在 tests/test_share.py。
python3 tests/test_setfile.py；--mutants 逐條改壞（ONLY="名稱|名稱" 只跑幾個）。"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
MUTANT = int(os.environ.get("MUTANT", 0))
F, SO, SV = "graded_reader/setfile.py", "graded_reader/sources.py", "graded_reader/server.py"
MUTANTS = [
    ("", "", "", "什麼都沒改壞"),
    (F, 'if not hmac.compare_digest(raw[:32], hmac.digest(sign, raw[32:], "sha256")):', "if False:", "密碼不對"),
    (F, "n <= 2 ** 17 and", "n <= 2 ** 30 and", "參數太大"),
    (F, '{**got["prep"], "paid": False}', '{**got["prep"], "paid": True}', "不替人答應花錢"),
    (F, 'x = waiting.get(sha := _sha(path))', "x = None", "加入書架時套用"),
    (F, "if pair.can(k)]", "]", "做不到的不收"),
    (F, "    return req.admin and who.me() == who.FIRST", "    return True", "其他裝置看不到外部 API"),
    (F, "if req.device and k in OWN}", "if False}", "記在這台裝置"),
    (F, "if x and time.time() - x.get(\"at\", 0) > KEEP_S:", "if False:", "過了 30 天"),
    (F, "        app.sources.remove(number)\n", "", "復原：外部 API"),
    (F, "None not in (r[\"share_cap\"], old[\"price_in\"], old[\"price_out\"])", "True", "沒有價格就不開放"),
    (F, 'if k == "native" and v not in app.packs.natives:', "if False:", "沒有的語言不收"),
    (F, '        good[k] = {**now[k], **good[k]}\n', "        pass\n", "別種語言的留著"),
    (F, 'themes = [t for t in out.get("savedThemes") or [] if t.get("id") not in gone]', 'themes = out.get("savedThemes") or []', "復原：閱讀器"),
    (F, "for k, v in good.items() if v != now[k]}", "for k, v in good.items()}", "之後另外改的留著"),
    (SV, 'if k != "brought"}', "}", "不給頁面"),
    (SV, 'd.keys() & {"helping", "follow_host", "brought", "books_waiting"}', 'd.keys() & {"helping", "follow_host"}', "不能從設定改"),
]
if MUTANT:
    import importlib.machinery
    file, old, new, _ = MUTANTS[MUTANT]
    get = importlib.machinery.SourceFileLoader.get_data

    def spoiled(self, path):
        data = get(self, path)
        if str(path).replace("\\", "/").endswith(file):
            text = data.decode()
            assert text.count(old) == 1, (file, old, text.count(old))
            data = text.replace(old, new).encode()
        return data
    importlib.machinery.SourceFileLoader.get_data = spoiled
    sys.dont_write_bytecode = True
    importlib.machinery.SourceFileLoader.path_stats = lambda self, path: (_ for _ in ()).throw(OSError())

import caught
import fixtures as fx  # noqa: E402
from graded_reader import server as srv, setfile, who  # noqa: E402
from graded_reader.settings import SPEC  # noqa: E402

BAD = []


def ok(label, good, got=""):
    print(f"{'ok  ' if good else 'FAIL'} {label}" + ("" if good else f"　{str(got)[:600]}"), flush=True)
    if not good:
        BAD.append(label)


def fails(do, why):
    try:
        do()
    except setfile.BadFile as e:
        return why in str(e)
    except Exception:  # noqa: BLE001 — 別的錯誤就是沒擋到
        return False
    return False


def main(tmp):
    pc = types.SimpleNamespace(admin=True, device=None)
    a, b = srv.App(tmp / "a"), srv.App(tmp / "b")
    try:
        # ---- 每一個設定都有分到 ----
        text = (ROOT / "web/setfile.js").read_text(encoding="utf-8")
        plain = set(re.findall(r"[{,] (\w+): (?:\[|count\()", text[text.index("export const PLAIN"):text.index("const TREE")])) | set(re.findall(r"'(\w+)'", text[text.index("ahead: {"):text.index("redo_on_back")]))
        page = plain | {k for k in SPEC if k.startswith(("compare_", "key_"))} | {"reader", "prompts", "prompts_mine"}
        ok("每一個設定都有分到哪一格，或寫明不匯出", page | setfile.OUT >= set(SPEC) and not page & setfile.OUT, [set(SPEC) - page - setfile.OUT, page & setfile.OUT])

        # ---- a 台調過的 ----
        one, two = fx.epub(tmp / "one.epub", title="第一本"), fx.rich_epub(tmp / "two.epub", unique=True)
        add = lambda app, path: app.books.add_file(open(path, "rb"), os.path.getsize(path), os.path.basename(path))["id"]
        first, second = add(a, one), add(a, two)
        a.books.set_state(first, {"level": "A2", "prep": {"mode": "pick", "kinds": ["A2", "ZH"], "paid": True}, "position": {"cfi": "x"}})
        a.books.set_state(second, {"level": "B2", "versions": ["*", "T-fr"], "sides": ["zh", "simple"], "alone": "T-fr"})
        pair = a.packs.pair("en")
        a.prompts.save("B1", pair, "My own rules.", True)
        n = a.sources.save({"url": "https://api.example.com/v1", "model": "m1", "name": "我的", "price_in": 1, "price_out": 2, "cap": 5, "key": "sk-secret-1", "share": True, "share_cap": 1})
        ok("匯出前：說得出這台有哪些", set(setfile.have(a, pc)["has"]) == {"prompts", "book_level", "book_prep", "api", "caps", "keys"} and setfile.have(a, pc)["keys"] == 1, setfile.have(a, pc))
        ok("新的一台：什麼都沒有", setfile.have(b, pc)["has"] == [], setfile.have(b, pc))
        everything = ["prompts", "book_level", "book_prep", "book_lang", "api", "caps", "keys"]
        ok("密碼太短不收", fails(lambda: setfile.take(a, pc, everything, "short"), "至少要 8"))
        items = setfile.take(a, pc, everything, "correct horse")
        raw = json.dumps(items, ensure_ascii=False)
        ok("檔案裡沒有明文的金鑰、沒有讀到哪裡、沒有要不要花錢", "sk-secret" not in raw and "cfi" not in raw and "paid" not in raw, raw)
        ok("只有選的才在裡面", set(setfile.take(a, pc, ["book_level"], None)) == {"book_level"})
        ok("沒有選金鑰就不用密碼", set(setfile.take(a, pc, ["api", "caps"], None)) == {"api", "caps"})

        # ---- 看會怎樣 ----
        other = add(b, one)
        seen = setfile.look(b, pc, items, {"levels": {"en": "B2", "xx": "A1"}, "native": "zz", "pages_first": 99, "pages_stock": 9, "port": 5, "brought": {"at": 1}})
        ok("沒有的語言不收、不能改的不收、超出範圍的講得出來", seen["settings"] == {"levels": {"en": "B2"}, "pages_stock": 9} and seen["wrong"] == ["native", "pages_first"], seen)
        states = {k: v["state"] for k, v in seen["items"].items()}
        ok("這台都沒有：全部是補入", states == {k: "a" for k in ("prompts", "book_level", "book_prep", "api", "caps", "keys")}, seen)
        ok("寫得出哪幾本、幾本還不在書架上", "第一本" in seen["items"]["book_level"]["say"][0] and "1 本還不在" in seen["items"]["book_level"]["say"][1], seen["items"]["book_level"])
        ok("跟自己比：都一樣", {k: v["state"] for k, v in setfile.look(a, pc, items, {})["items"].items() if k != "keys"} == {k: "s" for k in ("prompts", "book_level", "book_prep", "api", "caps")}, setfile.look(a, pc, items, {}))

        # ---- 寫進去 ----
        ok("密碼不對：整個不寫", fails(lambda: setfile.put(b, pc, {"items": items, "settings": {"pages_stock": 9}, "password": "wrong horse"}), "密碼不對") and b.settings.get("pages_stock") == 6 and not b.sources.rows())
        ok("參數太大的不解，別人給的檔案不能讓這台忙很久", fails(lambda: setfile.unlock("x", {**items["keys"], "n": 2 ** 18}), "金鑰壞了"))
        ok("壞掉的金鑰講得出來", all(fails(lambda x=x: setfile.unlock("x", x), "金鑰壞了") for x in ({}, {**items["keys"], "salt": 5}, {**items["keys"], "data": "!"}, {**items["keys"], "n": True})))
        b.settings.update({"levels": {"ja": "N3"}, "pages_stock": 8})
        reader = {"savedThemes": [{"id": "t1", "name": "新的", "values": {"flow": "scrolled"}}], "newBookProfile": {"text": "theme:t1"}}
        good = {**items, "book_prep": [{**x, "prep": {**x["prep"], "kinds": [*x["prep"]["kinds"], "沒有這種"]}} for x in items["book_prep"]]}
        setfile.put(b, pc, {"name": "我的.json", "items": good, "settings": {"levels": {"en": "B2"}, "pages_stock": 9, "script": "hans", "review_day": 40}, "password": "correct horse", "reader": reader, "back": {"themes": {}, "gone": ["t1"], "new": None, "fonts": []}})
        st = b.books.state(other)
        ok("一般設定寫進去，別種語言的留著", b.settings.get("levels") == {"ja": "N3", "en": "B2"} and b.settings.get("pages_stock") == 9 and b.settings.get("script") == "hans", b.settings.get("levels"))
        ok("這本書的難度與要處理什麼寫進去，做不到的不收", st["level"] == "A2" and st["prep"]["kinds"] == ["A2", "ZH"] and st["prep"]["mode"] == "pick", st)
        ok("不替人答應花錢", st["prep"]["paid"] is False, st)
        row = b.sources.rows()[0]
        ok("外部 API 與金鑰寫進去，沒有自動改用它", (row["name"], row["cap"], row["share"], b.sources.key(row)[0], b.settings.get("source")) == ("我的", 5, True, "sk-secret-1", 0), row)
        ok("提示詞寫進去", b.prompts.text("B1", b.packs.pair("en")) == "My own rules.")
        ok("閱讀器那一包寫進去", b.settings.get("reader") == reader)
        page_values = srv.values_for(b, pc)
        ok("復原用的不給頁面（裡面有原本的金鑰）", "brought" not in page_values and "brought" not in b.lan.settings(0))
        fake = types.SimpleNamespace(admin=True, device=None, json_object=lambda: {"brought": {}})
        try:
            srv.put_settings(b, fake)
            ok("復原用的不能從設定改", False)
        except ValueError:
            ok("復原用的不能從設定改", True)
        late = add(b, two)
        ok("還沒有的那一本：加入書架時套用，只套一次", b.books.state(late).get("level") == "B2" and b.settings.get("books_waiting") == {}, [b.books.state(late), b.settings.get("books_waiting")])

        # ---- 復原 ----
        ok("看得到可以復原", setfile.have(b, pc)["undo"]["name"] == "我的.json")
        b.settings.update({"review_day": 77})
        now = b.settings.get("reader")
        now["savedThemes"].append({"id": "t2", "name": "之後自己存的", "values": {}})
        b.settings.update({"reader": now})
        setfile.undo(b, pc)
        st = b.books.state(other)
        ok("復原：一般設定，之後另外改的留著", b.settings.get("levels") == {"ja": "N3"} and b.settings.get("pages_stock") == 8 and not b.settings.has("script") and b.settings.get("review_day") == 77)
        ok("復原：這本書的", "level" not in st and "prep" not in st, st)
        ok("復原：外部 API", b.sources.rows() == [])
        ok("復原：提示詞", b.prompts.text("B1", b.packs.pair("en")) != "My own rules.")
        ok("復原：閱讀器只換匯入動過的", [t["id"] for t in b.settings.get("reader")["savedThemes"]] == ["t2"] and b.settings.get("reader")["newBookProfile"] == {}, b.settings.get("reader"))
        ok("復原只有一次", fails(lambda: setfile.undo(b, pc), "沒有可以復原"))

        # ---- 換掉原本有的 ----
        m = b.sources.save({"url": "https://api.example.com/v1", "model": "m1", "name": "舊名字", "cap": 1, "key": "sk-old"})
        ok("名稱、上限不同：會換掉", [setfile.look(b, pc, items, {})["items"][k]["state"] for k in ("api", "caps")] == ["c", "c"])
        setfile.put(b, pc, {"items": {"caps": items["caps"]}, "settings": {}})
        ok("沒有價格就不開放給家裡其他人", b.sources.row(m)["cap"] == 5 and not b.sources.row(m)["share"], b.sources.row(m))
        setfile.put(b, pc, {"items": {k: items[k] for k in ("api", "caps", "keys")}, "settings": {}, "password": "correct horse"})
        ok("換掉名稱與金鑰，還是同一組", len(b.sources.rows()) == 1 and b.sources.row(m)["name"] == "我的" and b.sources.key(b.sources.row(m))[0] == "sk-secret-1")
        setfile.undo(b, pc)
        ok("復原：名稱與上限換回來", b.sources.row(m)["name"] == "舊名字" and b.sources.row(m)["cap"] == 5)
        setfile.put(b, pc, {"items": {}, "settings": {"pages_stock": 12}})
        x = b.settings.get("brought")
        b.settings.update({"brought": {**x, "at": time.time() - 31 * 86400}})
        ok("過了 30 天就不能復原，留著的也丟掉", setfile.have(b, pc)["undo"] is None and not b.settings.has("brought"))

        # ---- 其他裝置 ----
        phone = b.db.run("INSERT INTO device(name, hash, added_at, seen_at) VALUES('手機','x',1,1)")
        dev = types.SimpleNamespace(admin=False, device=phone)
        with who.acting(1):
            can = setfile.can(b, dev)
            ok("其他裝置改不了整個程式的", "levels" in can and "compare_gap" in can and not can & {"native", "languages", "folder_path"}, can)
            ok("其他裝置看不到外部 API", not setfile.have(b, dev)["outside"] and "keys" not in setfile.look(b, dev, items, {})["items"] and "api" not in setfile.take(b, dev, ["api"], None))
            setfile.put(b, dev, {"items": items, "settings": {"compare_gap": 100, "native": "en"}, "password": "correct horse"})
            ok("排版記在這台裝置，電腦上的不變", b.lan.settings(phone)["compare_gap"] == 100 and b.settings.get("compare_gap") == 48 and b.settings.get("native") == "zh-Hant")
            ok("外部 API 沒有動", b.sources.row(m)["name"] == "舊名字")
            ok("別台不能替它復原排版", fails(lambda: setfile.undo(b, pc), "當時匯入的那一台"))
            setfile.undo(b, dev)
            ok("這台裝置復原", b.lan.settings(phone)["compare_gap"] == 48)
        for junk in ({}, {"prompts": [1], "book_level": {"a": 1}, "book_prep": [None, {"sha": 5}], "api": "x", "caps": [{"url": 1}], "keys": 3}, {"prompts": {"all": {"en/B1": 5, "zz/B1": "x"}}, "api": [{"url": "ftp://x", "model": "m"}]}):
            got = setfile.look(b, pc, junk, [1])
            ok("看不懂的內容不會出錯，也不會列出來", got["items"] == {} and got["settings"] == {}, got)
    finally:
        a.close()
        b.close()


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        only = [x for x in os.environ.get("ONLY", "").split("|") if x]
        for k, (file, _, _, want) in caught.left(enumerate(MUTANTS), lambda x: x[1]):
            if k and only and want not in only:
                continue
            out = subprocess.run([sys.executable, __file__], capture_output=True, text=True, env={**os.environ, "MUTANT": str(k)})
            bad = [x for x in out.stdout.splitlines() if x.startswith("FAIL")]
            hit = any(want in x for x in bad) if k else not bad and "全部通過" in out.stdout
            caught.mark(MUTANTS[k], hit)
            ok(f"反證 {'抓到' if hit else '沒抓到'} {file} {want}", hit, bad[:3] or (out.stdout + out.stderr)[-500:])
    else:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            main(pathlib.Path(t))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
