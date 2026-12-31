"""匯出學習資料要的東西：單字、收藏的句子、書籤，一次給頁面，挑哪些、做成哪一種檔案在 web/export.js。

書籤讀的是 person_state 裡閱讀器存的那一份，書不在書架上了也算。"""
import json
import re


def _mark(book_id, m):
    """一個書籤：只拿看得懂的欄位，壞掉的那一個跳過。"""
    if not isinstance(m, dict) or not isinstance(m.get("cfi"), str):
        return None
    text = {k: m[k].strip() if isinstance(m.get(k), str) else "" for k in ("name", "chapter", "excerpt", "note")}
    num = {k: m[k] if isinstance(m.get(k), (int, float)) and not isinstance(m[k], bool) else 0 for k in ("fraction", "created")}
    return {"book_id": book_id, "cfi": m["cfi"], **text, "fraction": num["fraction"], "at": num["created"] / 1000}


def _place(m):
    """照書的順序排：先看第幾個檔案（CFI 開頭 /6/ 後面那個數字），同一個檔案裡看讀到幾成。"""
    n = re.search(r"/6/(\d+)", m["cfi"])
    return int(n[1]) if n else 0, m["fraction"], m["at"]


def gather(app):
    db = app.db
    marks = []
    for r in db.all("SELECT book_id, value FROM my_state WHERE key='bookmarks'"):
        got = json.loads(r["value"])
        marks += sorted(filter(None, (_mark(r["book_id"], m) for m in (got.values() if isinstance(got, dict) else ()))), key=_place)
    words = [{k: w[k] for k in ("id", "word", "ipa", "zh", "from_model", "lang", "added_at", "state", "list")} | {
        "met": [{k: c[k] for k in ("at", "book_id", "title", "chapter", "cfi", "surface", "sentence", "shown", "zh", "sense")} for c in app.words.detail(w["id"])]} for w in app.words.all()]
    saved = [{k: s[k] for k in ("id", "text", "level", "shown", "zh", "why", "same", "title", "chapter", "book_id", "cfi", "lang", "added_at")} for s in app.saved.all()]
    books = {r["id"]: {"title": r["title"], "on_shelf": bool(r["on_shelf"])} for r in db.all("SELECT id, title, on_shelf FROM my_book")}
    return {"words": words, "sentences": saved, "marks": marks, "books": books}
