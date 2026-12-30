"""匯出改寫紀錄：一個 zip，給 Claude 或別的程式讀，比較換模型、改提示詞前後的差別。"""
import json
import re
import zipfile

from .text import mark, tr

MINE = "(book_id IS NULL OR book_id NOT IN (SELECT book_id FROM person_book WHERE person<>me()) OR book_id IN (SELECT book_id FROM person_book WHERE person=me()))"   # 紀錄裡有書名與內文：只有別人有的書不匯出
OURS = f"{MINE} AND person IN (0, me())"   # 別人自己重做、用他自己的提示詞做的也不匯出
NOTE = mark("""batches.jsonl　一行一批：原文（段落, 第幾句, 文字）、每次送出後模型的原始輸出、檢查結果、秒數、模型、提示詞版本
feedback.jsonl 使用者按過的重新改寫、換難度、回報
prompts.json　 提示詞版本 → 全文
models.json　　模型 → 檔案的 SHA-256
summary.json　 各難度（ZH＝中文對照）、各模型、各提示詞的批數、漏句率、超字率、平均秒數、回報數；doubted＝看起來漏了的句子、again_share＝為了它們重送多花的時間
裡面有書的內文，請不要放到公開的地方。
""")


def rows(db, sql, last=0, size=200):
    """分批讀，紀錄很多時不會一次全部放進記憶體，也不會一直佔著資料庫。"""
    while True:
        part = db.all(sql, (last, size))
        if not part:
            return
        yield from part
        last = part[-1]["id"]


def batches(db):
    for r in rows(db, f"SELECT * FROM batch WHERE id>? AND {OURS} ORDER BY id LIMIT ?"):
        for k in ("params", "source", "attempts", "result", "checks"):
            r[k] = json.loads(r[k])
        yield r


def summary(db):
    groups = {}
    for r in batches(db):
        g = groups.setdefault((r["level"], r["model"], r["prompt"]), {"batches": 0, "interrupted": 0, "failed": 0, "sentences": 0, "missing": 0, "retried": 0,
                                                                     "words": 0, "seconds": 0.0, "over": [], "tok": [], "doubt": {}, "doubted": 0, "fixed": 0, "again": 0.0, "lost_names": 0, "lost_numbers": 0})
        if r["status"] != "ok":
            g[r["status"]] += 1
            continue
        c = r["checks"]
        g["batches"] += 1
        g["sentences"] += c["sentences"]
        g["missing"] += len(c["missing"])
        g["retried"] += len(r["attempts"]) > 1
        g["words"] += r["words"]
        g["seconds"] += r["seconds"]
        g["lost_names"] += len(c["lost_names"])
        g["again"] += sum(a.get("seconds") or 0 for a in r["attempts"][1:] if a.get("doubt"))
        last = {(k, j): d for a in r["attempts"] for k, j, d in a.get("doubt", ())}        # 同一句兩次都有記，後面的比較完整
        g["doubted"] += len(last)
        g["fixed"] += sum(d.get("left") == [] for d in last.values())
        for d in last.values():
            for why, _ in d["why"]:
                one = g["doubt"].setdefault(why, {"found": 0, "fixed": 0})
                one["found"] += 1
                one["fixed"] += "left" in d and why not in [w for w, _ in d["left"]]
        g["lost_numbers"] += len(c.get("lost_numbers", ()))
        if "over_level" in c:
            g["over"].append(c["over_level"])
        if r["tok_s"]:
            g["tok"].append(r["tok_s"])

    def mean(v):
        return round(sum(v) / len(v), 3) if v else None
    said = {}
    for f in db.all("SELECT level, model, prompt, kind, count(*) n FROM feedback WHERE person=me() GROUP BY 1,2,3,4"):
        said.setdefault((f["level"], f["model"], f["prompt"]), {})[f["kind"]] = f["n"]
    out = []
    for k in sorted(groups.keys() | said.keys(), key=lambda k: k):
        g = groups.get(k)
        row = {"level": k[0], "model": k[1], "prompt": k[2], "feedback": said.get(k, {})}
        if g:
            row |= {n: g[n] for n in ("batches", "interrupted", "failed", "sentences", "missing", "retried", "words", "lost_names", "lost_numbers")}
            row |= {"missing_rate": round(g["missing"] / max(1, g["sentences"]), 4), "over_level": mean(g["over"]), "tok_s": mean(g["tok"]),
                    "doubted": g["doubted"], "doubted_rate": round(g["doubted"] / max(1, g["sentences"]), 4), "doubt_fixed": g["fixed"], "doubt_reasons": g["doubt"],
                    "again_seconds": round(g["again"], 1), "again_share": round(g["again"] / max(0.1, g["seconds"]), 4),
                    "seconds_per_batch": round(g["seconds"] / max(1, g["batches"]), 1)}
        out.append(row)
    return out


def write(db, path):
    def line(r):
        return (json.dumps(r, ensure_ascii=False) + "\n").encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(tr("說明.txt"), tr(NOTE))
        with z.open("batches.jsonl", "w", force_zip64=True) as f:
            for r in batches(db):
                f.write(line(r))
        with z.open("feedback.jsonl", "w") as f:
            for r in rows(db, "SELECT * FROM feedback WHERE id>? AND person=me() ORDER BY id LIMIT ?"):
                f.write(line(r))
        for name, sql in (("prompts.json", "SELECT version, text FROM prompt WHERE version NOT IN (SELECT prompt FROM batch WHERE person NOT IN (0, me())) OR version IN (SELECT prompt FROM batch WHERE person IN (0, me()))"), ("models.json", "SELECT id, sha256 FROM model")):
            z.writestr(name, json.dumps(dict(tuple(r.values()) for r in db.all(sql)), ensure_ascii=False, indent=1))
        z.writestr("summary.json", json.dumps(summary(db), ensure_ascii=False, indent=1))


RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.I)


def file_name(title):
    """書名變成 Windows 收的檔名，不含副檔名。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]', " ", title)
    name = " ".join(name.split())[:120].strip(" .") or "book"
    return f"_{name}" if RESERVED.fullmatch(name) else name
