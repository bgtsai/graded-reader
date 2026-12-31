"""小程式後端檢查：python3 tests/test_backend.py [--mutants] [--schema Calibre 的 metadata_sqlite.sql]
先跑 build/make_dict.py 產生詞典。--mutants：逐條改壞程式，確認檢查抓得到。"""
import hashlib
import http.client
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import caught
import fixtures as fx  # noqa: E402

BAD = []


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print(f"FAIL {name}  {got!r}"[:400], flush=True)
    elif "-v" in sys.argv:
        print("ok  ", name)


def count_books(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT count(*) FROM book").fetchone()[0]
    finally:
        con.close()


def tree(folder):
    return {str(p.relative_to(folder)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "") for p in folder.rglob("*")}


class Client:
    def __init__(self, server):
        self.port = server.server_port

    def raw(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        c.request(method, path, body, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data, r.headers

    def __call__(self, method, path, data=None, **kw):
        body = None if data is None else json.dumps(data)
        s, raw, _ = self.raw(method, path, body, **kw)
        return s, json.loads(raw or b"null")


def run(tmp, schema):
    from graded_reader.packs import Packs
    PACKS = Packs(type("S", (), {"get": lambda s, k: {}})(), tmp / "none")
    from graded_reader import calibre as cal, db as dbm, server as srv
    from graded_reader.epub import BadEpub, Epub
    cal.BUSY_WAIT_S, cal.SQLITE_WAIT_S = 0.2, 0.02  # 等待全靠我們自己的重試

    # ---- EPUB 判讀 ----
    def info(**kw):
        with Epub(fx.epub(tmp / "x.epub", **kw)) as e:
            return e.info(PACKS.guess)
    i = info()
    check("EPUB 英文小說", i["kind"] == "text" and i["lang"] == "en" and i["words"] > 200, i)
    with Epub(tmp / "x.epub") as e:
        check("EPUB 書名作者封面", (e.title, e.author) == ("Pride and Prejudice", "Jane Austen") and e.cover()[:4] == b"\x89PNG")
    check("沒標語言的英文書算英文", info(lang="")["guess"] == "en")
    check("沒標語言的法文書不算英文", info(lang="", chapters=[fx.FRENCH])["guess"] != "en")
    check("標 en-US 算英文", PACKS.language(info(lang="en-US")) == "en")
    check("標 fr、內文是法文：不算英文", PACKS.language(info(lang="fr", chapters=[fx.FRENCH])) == "fr")
    check("標 fr、內文是英文：以內文為準", PACKS.language(info(lang="fr")) == "en")
    check("沒標語言的中文書算中文", info(lang="", chapters=["從前有一個人住在山上。" * 60])["guess"] == "zh-Hant")
    check("圖片書", info(picture=True)["kind"] == "picture")
    check("DRM", info(drm="http://www.w3.org/2001/04/xmlenc#aes128-cbc")["kind"] == "drm")
    check("字型混淆不算 DRM", info(drm="http://www.idpf.org/2008/embedding")["kind"] == "text")
    for name, data in [("空檔", b""), ("不是 zip", b"hello" * 99), ("截斷", (tmp / "x.epub").read_bytes()[:900])]:
        (tmp / "bad.epub").write_bytes(data)
        try:
            Epub(tmp / "bad.epub")
            check(f"壞檔要拒絕：{name}", False)
        except BadEpub:
            pass

    # ---- 書庫 ----
    check("唯讀網址 Windows", cal.ro_uri("D:\\My Books\\100%#1\\metadata.db") == "file:///D:/My%20Books/100%25%231/metadata.db?mode=ro", cal.ro_uri("D:\\My Books\\100%#1\\metadata.db"))
    check("唯讀網址 NAS", cal.ro_uri("\\\\nas\\書\\metadata.db").startswith("file:////nas/%E6%9B%B8/"), cal.ro_uri("\\\\nas\\書\\metadata.db"))
    cfg = tmp / "calcfg"
    cfg.mkdir()
    check("沒裝 Calibre 找到空的", cal.find_libraries(cfg) == [])
    (cfg / "global.py.json").write_text(json.dumps({"library_path": "/b"}))
    (cfg / "gui.json").write_text(json.dumps({"library_usage_stats": {"/a": 2, "/b": 9, "/c": 5}}))
    check("找書庫：目前的在前、不重複", cal.find_libraries(cfg) == [os.path.normpath(p) for p in ("/b", "/c", "/a")], cal.find_libraries(cfg))
    (cfg / "gui.json").write_text("{壞掉", encoding="utf-8")
    check("Calibre 設定壞掉不出錯", cal.find_libraries(cfg) == [os.path.normpath("/b")])

    lib = fx.library(tmp / "Calibre 書庫 #1", schema)
    before = tree(lib)

    # ---- 伺服器 ----
    app = srv.App(tmp / "data")
    check("詞典有載入", app.dict, app.dict_error)
    server = srv.make_server(app)
    srv.serve_in_background(server)
    c = Client(server)
    me = f"http://127.0.0.1:{c.port}"

    check("還沒選書庫有說明", c("GET", "/api/calibre/books") == (503, {"error": "library_none", "message": cal.MESSAGES["none"]}))
    c("PUT", "/api/settings", {"library_path": str(tmp / "nowhere")})
    s, d = c("GET", "/api/calibre/books")
    check("書庫不在有說明", s == 503 and d["error"] == "library_missing" and "nowhere" in d["message"], d)
    c("PUT", "/api/settings", {"library_path": str(cfg)})
    check("不是書庫有說明", c("GET", "/api/calibre/books")[1]["error"] == "library_not_library")
    c("PUT", "/api/settings", {"library_path": str(lib)})
    s, d = c("GET", "/api/calibre/books")
    check("只列有 EPUB 的", s == 200 and [b["title"] for b in d["books"]] == ["Pride and Prejudice", "Alice's Adventures"], d)
    b1 = d["books"][0]
    check("作者、語言", b1["author"] == "Jane Austen、Doe, John" and b1["langs"] == ["eng"] and b1["book_id"] is None, b1)
    check("不外洩書庫路徑", "path" not in b1 and "file" not in b1)
    s, raw, h = c.raw("GET", "/api/calibre/books/1/cover")
    check("封面縮圖", s == 200 and h["Content-Type"] == "image/jpeg" and len(raw) < 20000, (s, len(raw)))
    s, raw, h2 = c.raw("GET", "/api/calibre/books/1/cover", headers={"If-None-Match": h["ETag"]})
    check("封面沒變回 304", s == 304 and raw == b"", s)
    check("沒封面回 404", c("GET", "/api/calibre/books/2/cover")[0] == 404)

    s, k = c("POST", "/api/shelf", {"calibre_id": 1})
    check("加入書架", s == 200 and k["title"] == "Pride and Prejudice" and k["pack"]["code"] == "en", k)
    s, k2 = c("POST", "/api/shelf", {"calibre_id": 1})
    check("重複加入是同一本", k2["id"] == k["id"] and len(c("GET", "/api/shelf")[1]["books"]) == 1)
    check("全部書籍標出已加入", c("GET", "/api/calibre/books")[1]["books"][0]["book_id"] == k["id"])
    src = lib / "Jane Austen/Pride and Prejudice (1)/pp.epub"
    s, raw, h = c.raw("GET", f"/api/books/{k['id']}/file.epub")
    check("書檔原樣送出", raw == src.read_bytes() and h["Content-Type"] == "application/epub+zip")
    s, part, h = c.raw("GET", f"/api/books/{k['id']}/file.epub", headers={"Range": "bytes=10-19"})
    check("讀一段", s == 206 and part == raw[10:20] and h["Content-Range"] == f"bytes 10-19/{len(raw)}", (s, h["Content-Range"]))
    s, part, _ = c.raw("GET", f"/api/books/{k['id']}/file.epub", headers={"Range": "bytes=-22"})
    check("讀尾段", s == 206 and part == raw[-22:])
    check("超出範圍 416", c.raw("GET", f"/api/books/{k['id']}/file.epub", headers={"Range": f"bytes={len(raw)}-"})[0] == 416)

    # 讀到一半的狀態
    c("PUT", f"/api/books/{k['id']}/state", {"position": {"cfi": "epubcfi(/6/2!/4)", "percent": 0.4}, "bookmarks": [1]})
    c("PUT", f"/api/books/{k['id']}/state", {"bookmarks": None})
    state = c("GET", f"/api/books/{k['id']}")[1]["state"]  # 其他的是加入書架時抄的通用設定
    check("狀態存取", state.pop("position", None) == {"cfi": "epubcfi(/6/2!/4)", "percent": 0.4} and state.keys() == {"kept", "level", "versions", "sides", "alone"}, state)

    # ---- 閱讀器的書籤（網址格式是 mod 定的）----
    rb = f"/api/reader/book/{k['id']}"
    check("沒有書籤時是空的", c("GET", rb) == (200, {"bookmarks": [], "navhist": None}), c("GET", rb))
    for n in ("a-1", "b_2"):
        c("PUT", f"{rb}/bookmark/{n}", {"cfi": f"epubcfi({n})", "note": "字"})
    c("PUT", f"{rb}/bookmark/a-1", {"cfi": "epubcfi(new)"})
    c("PUT", f"{rb}/navhist", {"toc": {"idx": 0, "entries": ["x"]}})
    check("書籤逐筆新增、修改", c("GET", rb)[1] == {"bookmarks": [{"cfi": "epubcfi(new)", "id": "a-1"}, {"cfi": "epubcfi(b_2)", "note": "字", "id": "b_2"}],
                                             "navhist": {"toc": {"idx": 0, "entries": ["x"]}}}, c("GET", rb))
    check("書籤刪除", c("DELETE", f"{rb}/bookmark/a-1")[0] == 200 and [b["id"] for b in c("GET", rb)[1]["bookmarks"]] == ["b_2"])
    check("書籤少了位置會擋", c("PUT", f"{rb}/bookmark/c", {"note": "x"})[0] == 400)
    check("沒有的書不能放書籤", c("PUT", "/api/reader/book/99999/bookmark/a", {"cfi": "x"})[0] == 404)
    many = [threading.Thread(target=c, args=("PUT", f"{rb}/bookmark/t{i}", {"cfi": "x"})) for i in range(12)]
    [t.start() for t in many]
    [t.join() for t in many]
    check("同時加書籤不會互相蓋掉", len(c("GET", rb)[1]["bookmarks"]) == 13, len(c("GET", rb)[1]["bookmarks"]))
    c("PUT", f"/api/books/{k['id']}/state", {"bookmarks": None, "navhist": None})
    s, raw, h = c.raw("GET", f"/read/{k['id']}")
    check("閱讀頁網址", s == 200 and b"/web/read.js" in raw and h["Content-Type"].startswith("text/html"), (s, raw[:80]))
    c("PUT", f"/api/books/{k['id']}/state", {"level": "B2"})
    check("書架帶難度", c("GET", "/api/shelf")[1]["books"][0]["level"] == "B2")
    check("書架帶進度", c("GET", "/api/shelf")[1]["books"][0]["position"]["percent"] == 0.4)
    c("POST", "/api/shelf", {"calibre_id": 2})
    order = [b["title"] for b in c("GET", "/api/shelf")[1]["books"]]
    check("新加入的在前", order[0] == "Alice's Adventures", order)
    c("POST", f"/api/books/{k['id']}/open")
    order = [b["title"] for b in c("GET", "/api/shelf")[1]["books"]]
    check("最近讀的在前", order[0] == "Pride and Prejudice", order)

    # Calibre 改了書名（路徑與檔案內容都變）
    con = sqlite3.connect(lib / "metadata.db")
    con.create_function("title_sort", 1, lambda s: s)
    con.create_function("uuid4", 0, lambda: "auto")
    new = lib / "Jane Austen/P&P (1)"
    src.parent.rename(new)
    fx.epub(new / "pp.epub", title="P&amp;P", chapters=fx.ENGLISH[:1])
    con.execute("UPDATE books SET title='P&P', path='Jane Austen/P&P (1)' WHERE id=1")
    con.commit()
    con.close()
    s, r = c("POST", f"/api/books/{k['id']}/open")
    check("改書名後還是同一本", s == 200 and r["title"] == "P&P" and "position" in r["state"], r)
    check("換過檔就重抄", c.raw("GET", f"/api/books/{k['id']}/file.epub")[1] == (new / "pp.epub").read_bytes())

    # 書庫被鎖住
    lock = sqlite3.connect(lib / "metadata.db", isolation_level=None, check_same_thread=False)
    lock.execute("BEGIN EXCLUSIVE")
    app.books.calibre = cal.Calibre()
    threading.Timer(0.3, lambda: lock.execute("ROLLBACK")).start()
    check("Calibre 正在寫：等它寫完", c("GET", "/api/calibre/books")[0] == 200)
    lock.close()

    # 書庫不見（NAS 關機）
    away = tmp / "away"
    for left in range(50, -1, -1):  # Windows：背景剛好在讀裡面的書時改不了名稱
        try:
            lib.rename(away)
            break
        except PermissionError:
            if not left:
                raise
            time.sleep(0.1)
    check("書庫不在，書架照樣能開", c("POST", f"/api/books/{k['id']}/open")[0] == 200)
    s, d = c("GET", "/api/calibre/books")
    check("書庫不在時全部書籍寫明原因", s == 503 and d["error"] == "library_missing", d)
    check("書庫不在加入書架有說明", c("POST", "/api/shelf", {"calibre_id": 2})[0] == 503)
    away.rename(lib)

    # NAS 很慢：先回「還在讀」，不卡住畫面
    real, cal.read_books, cal.LIST_WAIT_S = cal.read_books, lambda p: (time.sleep(1.5), real(p))[1], 0.2
    app.books.calibre = cal.Calibre()
    t = time.time()
    s, d = c("GET", "/api/calibre/books")
    check("書庫很慢先回應", d.get("error") == "library_loading" and time.time() - t < 1, d)
    time.sleep(1.6)
    check("讀完後拿得到", c("GET", "/api/calibre/books")[0] == 200)
    cal.read_books, cal.LIST_WAIT_S = real, 8

    # 下架再上架
    c("DELETE", f"/api/shelf/{k['id']}")
    kept = tmp / f"data/books/{k['id']}.epub"
    gone = lambda: c("GET", "/api/shelf/removed")[1]["books"]
    check("下架：書檔留在回收桶 30 天", len(c("GET", "/api/shelf")[1]["books"]) == 1 and kept.exists() and [b["id"] for b in gone()] == [k["id"]] and 29.9 < (gone()[0]["until"] - time.time()) / 86400 <= 30, gone())
    check("從回收桶還原", c("POST", f"/api/shelf/{k['id']}/restore")[0] == 200 and len(c("GET", "/api/shelf")[1]["books"]) == 2 and not gone())
    c("DELETE", f"/api/shelf/{k['id']}")
    c("DELETE", f"/api/shelf/{k['id']}")  # 已經在回收桶裡的再移一次，天數不重算
    app.db.run("UPDATE person_book SET removed_at=removed_at-29*86400 WHERE book_id=?", (k["id"],))
    c("DELETE", f"/api/shelf/{k['id']}")
    check("第 29 天還在", [b["id"] for b in gone()] == [k["id"]] and gone()[0]["until"] - time.time() < 86400 and kept.exists())
    app.db.run("UPDATE person_book SET removed_at=removed_at-2*86400 WHERE book_id=?", (k["id"],))
    check("滿 30 天刪掉書檔，書架上的不動", gone() == [] and not kept.exists() and len(list((tmp / "data/books").glob("*.epub"))) == 1)
    check("書檔刪了，書庫裡還有就能還原", c("POST", f"/api/shelf/{k['id']}/restore")[0] == 200 and kept.exists())
    c("DELETE", f"/api/shelf/{k['id']}")
    s, again = c("POST", f"/api/books/{k['id']}/open")
    check("打開回收桶裡的書：放回書架", s == 200 and again["on_shelf"] and not gone())
    c("DELETE", f"/api/shelf/{k['id']}")
    c("DELETE", "/api/shelf/removed")
    check("清空回收桶", gone() == [] and not kept.exists() and len(c("GET", "/api/shelf")[1]["books"]) == 1)
    s, again = c("POST", "/api/shelf", {"calibre_id": 1})
    check("再上架接回進度", again["id"] == k["id"] and again["position"]["percent"] == 0.4 and c.raw("GET", f"/api/books/{k['id']}/file.epub")[0] == 200)

    # 自己開檔
    data = fx.epub(tmp / "own.epub", title="", author="").read_bytes()
    s, raw, _ = c.raw("POST", "/api/shelf/file", data, {"X-Filename": "%E6%88%91%E7%9A%84%E6%9B%B8.epub", "Origin": me})
    own = json.loads(raw)
    check("開啟檔案，沒書名用檔名", s == 200 and own["title"] == "我的書" and own["source"] == "file", own)
    s, raw, _ = c.raw("POST", "/api/shelf/file", data)
    check("同一個檔再開是同一本", json.loads(raw)["id"] == own["id"])
    s, raw, _ = c.raw("GET", f"/api/books/{own['id']}/cover")
    check("檔案的封面", s == 200 and raw[:2] == b"\xff\xd8")
    n = len(c("GET", "/api/shelf")[1]["books"])
    s, raw, _ = c.raw("POST", "/api/shelf/file", b"not an epub")
    check("壞檔有說明、不進書架", s == 422 and "EPUB" in json.loads(raw)["message"] and len(c("GET", "/api/shelf")[1]["books"]) == n)
    check("沒有留下暫存檔", not list((tmp / "data").rglob("*.part")), list((tmp / "data").rglob("*.part")))

    # ---- 設定 ----
    check("設定預設值", c("GET", "/api/settings")[1]["values"]["levels"] == {})
    for bad in ({"level": "Z9"}, {"pages_first": 0}, {"pages_first": True}, {"nope": 1}, {"reader": 5}, {"batch_words": "350"}):
        check(f"擋掉不合法設定 {bad}", c("PUT", "/api/settings", bad)[0] == 400)
    check("一項不合法整批不寫", c("PUT", "/api/settings", {"levels": {"en": "A2"}, "pages_first": 99})[0] == 400 and c("GET", "/api/settings")[1]["values"]["levels"] == {})
    c("PUT", "/api/settings", {"levels": {"en": "A2"}, "reader": {"font": "Georgia"}})
    check("恢復預設只動指定的", (lambda v: (v["levels"], v["reader"]))(c("POST", "/api/settings/reset", {"keys": ["levels"]})[1]["values"]) == ({}, {"font": "Georgia"}))

    # ---- 查字 ----
    def look(w):
        import urllib.parse
        return c("GET", "/api/dict?w=" + urllib.parse.quote(w))[1]

    def first(w):
        e = look(w)["entries"]
        return e[0]["word"] if e else None
    for w, want in {"reluctant": "reluctant", "Reluctant,": "reluctant", "misfortunes": "misfortune", "saw": "see", "left": "leave", "ground": "ground", "children": "child",
                    "better": "good", "was": "be", "am": "be", "carriage’s": "carriage", "“carriage": "carriage", "look'd": "look", "’tis": "it", "hath": "have",
                    "knowest": "knowest", "_very_": "very", "neigh\u00adbour": "neighbour", "good‑natured": "good-natured", "don’t": "don't", "": None, "qqqqzz": None}.items():
        check(f"查字 {w}", first(w) == want, first(w))
    check("簡轉繁", "許可" in look("leave")["entries"][0]["zh"][0] and "计" not in json.dumps(look("computer"), ensure_ascii=False))
    check("過去式先給動詞的意思", look("bore")["entries"][0]["zh"][0].startswith("v"), look("bore")["entries"][0])
    check("變化形有標", look("went")["entries"][0]["form"] == "過去式")
    check("複合字拆開查", [p["text"] for p in look("breakfast-parlour")["parts"]] == ["breakfast", "parlour"])
    check("人名", look("Elizabeth")["proper"] and look("Bingley’s")["proper"] and not look("May")["proper"] and not look("Carriage")["proper"])
    said = {w: look(w)["entries"][0]["ipa"] for w in ("live", "bow", "bath", "brass", "er", "jacques", "ally", "examination", "aftermarket")} if "entries" in look("live") else {}
    check("兩種唸法分開寫，次重音照舊", said.get("live") == "liv, laiv" and said["bow"] == "bəu, bau" and not any("ˌ" in said[w] for w in ("bath", "brass", "er", "jacques")) and said["ally"] == "ˈælai, əˈlai" and "ˌ" in said["examination"] and "ˌ" in said["aftermarket"], said)
    check("音標沒有西里爾字母", "ә" not in json.dumps([look(w) for w in ("reluctant", "above", "banana")], ensure_ascii=False) and look("reluctant")["entries"][0]["ipa"] == "riˈlʌktənt")
    ranks = [app.dict.rank(w) for w in ("house", "went", "don't", "reluctant", "countenance")]
    check("分級排名", ranks[0] < 2000 and ranks[1] < 100 and ranks[2] < 100 and 2000 < ranks[3] < 5000 and ranks[4] > 5000, ranks)
    con = sqlite3.connect(ROOT / "build/out/dict.db")
    weird = con.execute("SELECT key, ipa FROM entry WHERE ipa GLOB '*[^a-zæɑɒɔəɜɡɪŋʃʊʌʒðθːˈˌ.,;()éãõ~ -]*' LIMIT 5").fetchall()
    con.close()
    check("音標字元乾淨", not weird, weird)

    # ---- 一般的資料夾 ----
    from graded_reader import folder as fd
    plain = tmp / "books"
    (plain / "Sub").mkdir(parents=True)
    one = fx.epub(plain / "one.epub", title="The One", author="Ann Lee")
    fx.epub(plain / "Sub/two.epub", title="Two")
    (plain / "bad.epub").write_bytes(b"x")
    c("PUT", "/api/settings", {"folder_path": str(plain), "library_path": ""})

    def listed():
        app.books.folder._done_at = 1e-9  # 不等五秒
        end = time.time() + 5
        while True:
            s, d = c("GET", "/api/calibre/books")
            if s != 200 or not d["folder"]["busy"] or time.time() > end:
                return d
    d = listed()
    row = {b["title"]: b for b in d.get("books", [])}
    check("資料夾：含子資料夾，壞的不列、有數", set(row) == {"The One", "Two"} and d["folder"]["bad"] == 1 and row["The One"]["title_sort"] == "One" and row["The One"]["author_sort"] == "Lee Ann" and row["Two"]["langs"] == ["eng"] and not d["wrong"], d)
    check("不把路徑給頁面", all("path" not in b for b in d["books"]))
    check("資料夾的書有封面", c.raw("GET", f"/api/calibre/books/{row['Two']['id']}/cover")[0] == 200)
    s, got = c("POST", "/api/shelf", {"calibre_id": row["The One"]["id"]})
    check("從資料夾加入", s == 200 and got["title"] == "The One" and next(b for b in listed()["books"] if b["title"] == "The One")["book_id"] == got["id"], got)
    c("PUT", f"/api/books/{got['id']}/state", {"position": {"fraction": 0.3}})
    looked = []
    real_look, fd._look = fd._look, lambda p: looked.append(p) or real_look(p)
    fx.epub(one, title="One, renamed", author="Ann Lee")
    s, again = c("POST", f"/api/books/{got['id']}/open")
    check("檔案改過還是同一本，讀到哪裡都在", again["id"] == got["id"] and again["title"] == "One, renamed" and again["position"]["fraction"] == 0.3, again)
    d = listed()
    check("只重看改過的那一個", [os.path.basename(p) for p in looked] == ["one.epub"] and next(b for b in d["books"] if b["title"] == "One, renamed")["book_id"] == got["id"], looked)
    fd._look = real_look
    c("DELETE", f"/api/shelf/{got['id']}")
    c("DELETE", "/api/shelf/removed")
    check("書檔刪了，資料夾裡還有就能還原", c("POST", f"/api/shelf/{got['id']}/restore")[0] == 200 and c.raw("GET", f"/api/books/{got['id']}/file.epub")[0] == 200)
    s, raw, _ = c.raw("POST", "/api/shelf/file", (plain / "Sub/two.epub").read_bytes(), {"X-Filename": "two.epub", "Origin": me})
    s, same = c("POST", "/api/shelf", {"calibre_id": row["Two"]["id"]})
    check("跟自己開過的同一個檔是同一本", same["id"] == json.loads(raw)["id"])
    c("PUT", "/api/settings", {"folder_path": str(app.books.files.parent)})
    check("不列自己抄來的那一份", listed()["books"] == [], listed()["books"][:2])
    c("PUT", "/api/settings", {"folder_path": str(tmp / "沒有")})
    s, d = c("GET", "/api/calibre/books")
    check("資料夾不在有說明", s == 503 and d["error"] == "library_folder_missing" and "沒有" in d["message"], d)
    c("PUT", "/api/settings", {"library_path": str(lib)})
    s, d = c("GET", "/api/calibre/books")
    check("一個不在，另一個照列", s == 200 and d["books"] and d["wrong"][0]["code"] == "library_folder_missing", d)
    check("資料夾裡的檔案沒有被動到", sorted(p.name for p in plain.rglob("*") if p.is_file()) == ["bad.epub", "one.epub", "two.epub"])
    c("PUT", "/api/settings", {"folder_path": ""})

    # ---- 擋別的網站 ----
    check("改過的 Host 擋掉", c("GET", "/api/shelf", host="evil.example")[0] == 403)
    check("Host 埠號不對擋掉", c("GET", "/api/shelf", host="127.0.0.1:1")[0] == 403)
    check("別的 Origin 擋掉", c("DELETE", f"/api/shelf/{own['id']}", headers={"Origin": "http://evil.example"})[0] == 403)
    check("Origin null 擋掉", c("GET", "/api/shelf", headers={"Origin": "null"})[0] == 403)
    check("本機別的埠也擋", c("GET", "/api/shelf", headers={"Origin": "http://127.0.0.1:1"})[0] == 403)
    for site in ("cross-site", "same-site"):
        check(f"{site} 不帶 Origin 也擋", c("GET", "/api/shelf", headers={"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "no-cors"})[0] == 403)
    check("別的網頁連進 API 擋掉", c("GET", "/api/shelf", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"})[0] == 403)
    check("別的網頁連進頁面可以", c.raw("GET", "/ui/preview.html", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"})[0] == 200)
    check("自己的頁面可以", c("GET", "/api/shelf", headers={"Origin": me, "Sec-Fetch-Site": "same-origin"})[0] == 200)
    for p in ("/ui/../README.md", "/ui/..%2f..%2fREADME.md", "/ui/%2e%2e/README.md", "/ui//etc/passwd", "/graded_reader/db.py", "/ui/..\\README.md"):
        check(f"出不了資料夾 {p}", c.raw("GET", p)[0] == 404, c.raw("GET", p)[0])
    check("js 型別固定", c.raw("GET", "/ui/gr-ui.js")[2]["Content-Type"].startswith("text/javascript"))
    check("只聽本機", server.server_address[0] == "127.0.0.1")

    # 回應後內容沒讀完，不能被當成下一個請求
    k9 = http.client.HTTPConnection("127.0.0.1", c.port, timeout=5)
    k9.request("POST", "/api/nope", b"GET /api/shelf HTTP/1.1\r\n\r\n")
    r = k9.getresponse()
    r.read()
    check("錯誤回應後不留殘餘內容", r.status == 404 and r.headers["Connection"] == "close", dict(r.headers))
    k9.close()
    s, raw, _ = c.raw("PUT", "/api/settings", b"{", {"Origin": me})
    check("內容不是 JSON", s == 400)
    check("動作不支援", c("DELETE", "/api/status")[0] == 405)

    # 同時一堆請求
    errs = []

    def hammer(i):
        for j in range(15):
            if c("PUT", f"/api/books/{k['id']}/state", {f"k{i}": j})[0] != 200 or c("GET", "/api/shelf")[0] != 200:
                errs.append(i)
    ts = [threading.Thread(target=hammer, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("同時讀寫", not errs and all(c("GET", f"/api/books/{k['id']}")[1]["state"][f"k{i}"] == 14 for i in range(8)), errs)

    # 埠被占用換下一個
    app.settings.update({"port": c.port})
    two = srv.make_server(app)
    check("埠被占用會換", two.server_port != c.port)
    two.server_close()
    server.shutdown()
    server.server_close()
    app.close()

    # ---- 書庫唯讀 ----
    after = tree(lib)
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    ours = {p for p in changed if "Jane Austen" in p or p == "metadata.db"}  # 測試自己改的
    check("沒有動到書庫", changed == ours and not any(p.endswith(("-wal", "-shm", "-journal")) for p in after), changed - ours)

    # ---- 資料庫升級 ----
    p = tmp / "data/graded-reader.db"
    keep = dbm.MIGRATIONS
    dbm.MIGRATIONS = [*keep, "CREATE TABLE extra(x); INSERT INTO extra VALUES(7)"]
    d = dbm.Database(p)
    check("升級後資料還在", d.version == len(keep) + 1 and d.one("SELECT x FROM extra")["x"] == 7 and d.one("SELECT count(*) n FROM book")["n"] == 5)
    d.close()
    saved = list((tmp / "data/backups").glob("*.db"))
    check("升級前有備份", len(saved) == 1 and count_books(saved[0]) == 5, saved)
    dbm.MIGRATIONS = keep
    try:
        dbm.Database(p).close()
        check("舊程式不開新資料", False)
    except dbm.TooNew:
        pass
    q = tmp / "half.db"
    dbm.Database(q).close()
    dbm.MIGRATIONS = [*keep, "CREATE TABLE half(x); INSERT INTO nowhere VALUES(1)"]
    try:
        dbm.Database(q).close()
        check("升級失敗要出錯", False)
    except sqlite3.OperationalError:
        pass
    dbm.MIGRATIONS = keep
    d = dbm.Database(q)
    check("升級失敗整段退回", not d.one("SELECT name FROM sqlite_master WHERE name='half'") and d.version == len(keep))
    d.close()


# (檔案, 原文, 改壞, 應該抓到的檢查)
MUTANTS = [
    ("server.py", "if not own:", "if False:", "改過的 Host 擋掉"),
    ("server.py", "if origin is not None and", "if False and", "別的 Origin 擋掉"),
    ("server.py", 'if site not in (None, "same-origin", "none") and not opening:', "if False:", "cross-site 不帶 Origin 也擋"),
    ("server.py", ' and not self.path.startswith("/api/")', "", "別的網頁連進 API 擋掉"),
    ("server.py", "if full.startswith(root + os.sep) and os.path.isfile(full):", "if os.path.isfile(full):", "出不了資料夾 /ui/../README.md"),
    ("server.py", 'if not self.body_read and (', "if False and (", "錯誤回應後不留殘餘內容"),
    ("db.py", 'self._con.executescript(f"BEGIN;{step};PRAGMA user_version={i + 1};COMMIT;")', 'self._con.executescript(f"{step};PRAGMA user_version={i + 1};")', "升級失敗整段退回"),
    ("folder.py", "ON CONFLICT(path) DO UPDATE SET book_id=excluded.book_id", "ON CONFLICT(path) DO NOTHING", "從資料夾加入"),
    ("folder.py", 'if r and r["stamp"] == stamp:', "if False:", "只重看改過的"),
    ("folder.py", "skip = {os.path.normcase(os.path.abspath(p)) for p in self.skip()}", "skip = set()", "不列自己抄來的"),
    ("books.py", "if len(wrong) == 2:", "if wrong:", "只列有 EPUB 的"),
    ("books.py", '        key = old["source_key"] if old else _sha(part)', "        key = _sha(part) if part else old['source_key']", "檔案改過還是同一本"),
    ("db.py", "            self._backup(now)", "            pass", "升級前有備份"),
    ("settings.py", "check(k, v)  # 全部合法才寫，不寫一半", "pass", "擋掉不合法設定 {'level': 'Z9'}"),
    ("settings.py", "isinstance(value, bool) or not", "not", "擋掉不合法設定 {'pages_first': True}"),
    ("calibre.py", 'if not any(w in text for w in ("lock", "busy", "readonly", "unable to open")):', "if True:", "Calibre 正在寫：等它寫完"),
    ("calibre.py", "t.join(seconds)", "t.join()", "書庫很慢先回應"),
    ("calibre.py", 'safe="/:"', 'safe="/:#%"', "唯讀網址 Windows"),
    ("books.py", 'return b["uuid"] or', 'return b["title"] or', "改書名後還是同一本"),
    ("books.py", 'if not (old and old["file_stamp"] == stamp and', "if not (old and", "換過檔就重抄"),
    ("books.py", "marks = self.state(book_id).get(\"bookmarks\", {})", "marks = {}", "書籤逐筆新增、修改"),
    ("epub.py", 'e.get("Algorithm") not in FONT_OBFUSCATION', "True", "字型混淆不算 DRM"),
    ("epub.py", "    return sum(w in book.common", "    return True or sum(w in book.common", "沒標語言的法文書不算英文"),
    ("dictionary.py", 'found.sort(key=lambda e: (_only_form(e), e["rank"] or 10**9))', "pass", "查字 saw"),
    ("dictionary.py", ".replace(\"\\u00ad\", \"\")", "", "查字 neigh\u00adbour"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            for d in ("graded_reader", "packs", "ui", "web", "model-test"):
                shutil.copytree(ROOT / d, root / d, ignore=shutil.ignore_patterns("__pycache__", "vendor", "fonts"))
            (root / "README.md").write_text("x")
            (root / "build").mkdir()
            os.symlink(ROOT / "build/out", root / "build/out")
            p = root / "graded_reader" / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, (file, old, s.count(old))
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, timeout=300)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return any(want in f for f in fails), want, fails, r.stderr[-300:]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(caught.marking(one), caught.left(MUTANTS)))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    schema = fx.SCHEMA
    if "--schema" in sys.argv:
        schema = pathlib.Path(sys.argv[sys.argv.index("--schema") + 1]).read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as t:
        try:
            run(pathlib.Path(t), schema)
        except BaseException:
            print(f"測試中斷；已找到 {BAD}")
            raise
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if BAD:
        sys.exit(1)
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
