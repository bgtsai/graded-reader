"""模型來源：這台電腦的模型是一組（編號 0），每個外部 API 各一組。存、改、移除、記用量都在這裡。"""
import json
import time

from . import vault, who
from .db import dumps
from .remote import Remote, base_of
from .text import tr

NAME_MAX, TEXT_MAX = 40, 300
CURRENCIES = ["USD", "TWD", "CNY", "EUR", "JPY"]


KNOWN_WORDS = 1500  # 做過這麼多字，才拿實際用量來估


def month_start():
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))


class BadSource(ValueError):
    pass


class Sources:
    def __init__(self, db, journal, told=lambda person: None):
        """told(誰)：這個人剛好用完、不能再用了。"""
        self.db, self.journal, self.told = db, journal, told
        self._open = {}  # (哪一組, 誰) → 為什麼不能用，空的＝可以。排程一直問，記著；花了錢、改了設定就重算
        self._keys = {}  # 解開過的，以及不能加密的系統上只放記憶體的

    def rows(self):
        return [self._read(r) for r in self.db.all("SELECT * FROM source WHERE removed_at IS NULL ORDER BY id")]

    def row(self, number):
        r = self.db.one("SELECT * FROM source WHERE id=? AND removed_at IS NULL", (number,))
        return self._read(r) if r else None

    def _read(self, r):
        return {**r, "learned": json.loads(r["learned"]), "share": bool(r["share"])}

    def public(self):
        """給頁面看的。金鑰只說有沒有，不送出去。"""
        out = []
        for r in self.rows():
            key, locked = self.key(r)
            out.append({k: r[k] for k in ("id", "name", "url", "model", "price_in", "price_out", "currency", "cap", "share", "share_cap")} | {"has_key": bool(key), "locked": locked, "used": self.used(r["id"]), "people": self.people(r["id"]), "rates": self.rates(r["id"])})
        return out

    def key(self, r):
        """(金鑰, 解不開嗎)"""
        if r["id"] not in self._keys:
            if not r["sealed"]:
                return "", False
            try:
                self._keys[r["id"]] = vault.unseal(r["sealed"])
            except vault.Locked as e:
                self.journal.note(f"「{r['name']}」的金鑰解不開：{e}")
                return "", True
        return self._keys[r["id"]], False

    def check(self, d, old=None):
        """頁面送來的欄位 → 可以存的值。金鑰另外放在 "key"；沒填就沿用原本的。"""
        def text(name, label, size):
            v = d.get(name, old[name] if old else "")
            if not isinstance(v, str) or not v.strip():
                raise BadSource(tr("還沒填{0}。", label))
            return v.strip()[:size]

        def money(name, label):
            v = d.get(name, old[name] if old else None)
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1e9):
                raise BadSource(tr("{0}要是 0 以上的數字。", label))
            return v
        url = text("url", tr("網址"), TEXT_MAX)
        try:
            url = base_of(url)
        except ValueError as e:
            raise BadSource(str(e)) from e
        out = {"url": url, "model": text("model", tr("模型"), TEXT_MAX), "price_in": money("price_in", tr("輸入的價格")), "price_out": money("price_out", tr("輸出的價格")),
               "cap": money("cap", tr("上限")), "currency": d.get("currency", old["currency"] if old else "USD"),
               "share": d.get("share", old["share"] if old else False), "share_cap": money("share_cap", tr("每人每月的上限"))}
        out["name"] = str(d.get("name") or (old or {}).get("name") or out["model"]).strip()[:NAME_MAX]
        if out["currency"] not in CURRENCIES:
            raise BadSource(tr("幣別只能是 {0}", tr("、").join(CURRENCIES)))
        if not isinstance(out["share"], bool):
            raise BadSource(tr("{0} 要是 true 或 false", "share"))
        if out["share"] and out["share_cap"] is None:
            raise BadSource(tr("要給家裡其他人用，先填每人每月的上限。"))
        if out["share"] and (out["price_in"] is None or out["price_out"] is None):
            raise BadSource(tr("要給家裡其他人用，先填價格，才算得出每個人花了多少。"))
        key = d.get("key", "")
        if not isinstance(key, str) or not key.isascii() or not key.strip().isprintable():
            raise BadSource(tr("金鑰裡有不該有的字，重新複製一次。"))
        out["key"] = key.strip()
        if not out["key"] and old:
            if url.split("/")[2] != old["url"].split("/")[2]:
                raise BadSource(tr("網址換了一家，要重新填金鑰。"))  # 不能把這家的金鑰送到別家
            out["key"] = self.key(old)[0]
        if not out["key"]:
            raise BadSource(tr("還沒填金鑰。"))
        return out

    def save(self, d, number=None):
        old = self.row(number) if number else None
        if number and not old:
            raise BadSource(tr("這一組已經不在了。"))
        v = self.check(d, old)
        key = v.pop("key")
        v["sealed"] = vault.seal(key)
        if old and (v["url"], v["model"]) != (old["url"], old["model"]):
            v["learned"] = "{}"
        if old:
            self.db.run(f"UPDATE source SET {','.join(f'{k}=?' for k in v)} WHERE id=?", (*v.values(), number))
        else:
            v["added_at"] = time.time()
            number = self.db.run(f"INSERT INTO source({','.join(v)}) VALUES({','.join('?' * len(v))})", tuple(v.values()))
        self._keys[number] = key
        self.forget()
        return number

    # 匯入設定檔（setfile.py）：欄位已經用 check() 核對過
    def add(self, d):
        """新的一組，還沒有金鑰。"""
        v = {**d, "sealed": "", "added_at": time.time()}
        return self.db.run(f"INSERT INTO source({','.join(v)}) VALUES({','.join('?' * len(v))})", tuple(v.values()))

    def change(self, number, d):
        self.db.run(f"UPDATE source SET {','.join(f'{k}=?' for k in d)} WHERE id=?", (*d.values(), number))
        if "sealed" in d:
            self._keys.pop(number, None)
        self.forget()

    def give(self, number, key):
        self.change(number, {"sealed": vault.seal(key)})
        self._keys[number] = key

    def remove(self, number):
        """金鑰真的刪掉；其他留著，用量才知道是哪一組。"""
        self._keys.pop(number, None)
        self.db.run("UPDATE source SET sealed='', removed_at=? WHERE id=?", (time.time(), number))

    # ---- 用了多少 ----
    def used(self, number):
        """這個月與全部。cost 是 null＝那段時間沒填價格。"""
        def total(since):
            return self.db.one("SELECT count(*) AS times, coalesce(sum(tok_in),0) AS tok_in, coalesce(sum(tok_out),0) AS tok_out, sum(cost) AS cost, coalesce(sum(1-exact),0) AS guessed"
                               " FROM usage WHERE source_id=? AND at>=?", (number, since))
        return {"month": total(month_start()), "all": total(0)}

    def people(self, number):
        """這個月每個人花了多少。"""
        return self.db.all("SELECT person, count(*) AS times, sum(tok_in+tok_out) AS tokens, sum(cost) AS cost FROM usage WHERE source_id=? AND at>=? GROUP BY person ORDER BY person", (number, month_start()))

    # ---- 誰可以用 ----
    def forget(self):
        self._open = {}

    def why_not(self, number, person):
        """這個人為什麼不能用這一組；空的＝可以。主人自己另外有整組的上限（over）。"""
        month, x = month_start(), (number, person)
        if self._open.get(x, (0,))[0] != month:
            r, why = self.row(number), ""
            if r and person != r["person"]:
                if not r["share"]:
                    why = tr("主機現在用的是外部 API，沒有開放給家裡其他人。")
                elif (self.db.one("SELECT sum(cost) c FROM usage WHERE source_id=? AND person=? AND at>=?", (number, person, month))["c"] or 0) >= r["share_cap"]:
                    why = tr("這個月給你的額度用完了，下個月會重新計算。")
            self._open[x] = month, why
        return self._open[x][1]

    def rates(self, number):
        """做過之後才知道的：每個原文字實際用幾個 token。{難度: [輸入, 輸出]}。中斷的不算，字數對不上。"""
        return {r["kind"]: [r["a"] / r["w"], r["b"] / r["w"]] for r in self.db.all(
            "SELECT kind, sum(tok_in) a, sum(tok_out) b, sum(words) w FROM usage WHERE source_id=? AND exact=1 AND words>0 GROUP BY kind HAVING w>=?", (number, KNOWN_WORDS))}

    def over(self, r):
        """這個月花到上限了就回傳說明。"""
        spent = self.used(r["id"])["month"]["cost"] or 0
        return tr("這個月已經花了 {0} {1}，到了你設的上限 {2}。要繼續就到書架的〔設定〕調高。", f"{spent:.2f}", r['currency'], f"{r['cap']:g}") if r["cap"] is not None and spent >= r["cap"] else ""

    # ---- 拿來用 ----
    def remote(self, number, on_change):
        r = self.row(number)
        return Remote(r, self.key(r)[0], self.journal, on_change, lambda learned: self._learned(number, learned), self.spend, self._over) if r else None

    def trial(self, d, number=None):
        """還沒存的一組，只拿來試一次。學到的跟用量照樣記在原本那一組。"""
        v = self.check(d, self.row(number) if number else None)
        return Remote({"id": number or 0, "learned": {}, **v}, v["key"], self.journal, spend=self.spend if number else lambda *a: None)

    def _over(self, number):
        r = self.row(number)
        return self.over(r) if r else ""

    def _learned(self, number, learned):
        self.db.run("UPDATE source SET learned=? WHERE id=?", (dumps(learned), number))

    def spend(self, remote, call):
        tok_in, tok_out, exact = call.tokens()
        r = self.db.one("SELECT price_in, price_out, currency FROM source WHERE id=?", (remote.id,)) or {}
        cost = None if r.get("price_in") is None or r.get("price_out") is None else (tok_in * r["price_in"] + tok_out * r["price_out"]) / 1e6
        real = call.usage.get("cost")  # OpenRouter 會直接說這次多少美元
        if type(real) in (int, float) and r.get("currency") == "USD":
            cost = real
        person = call.note.get("person") or who.me()
        self.db.run("INSERT INTO usage(at,source_id,model,kind,book_id,words,tok_in,tok_out,exact,cost,person) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (time.time(), remote.id, remote.model, call.note.get("kind", ""), call.note.get("book_id"), call.note.get("words", 0), tok_in, tok_out, exact, cost, person))
        could = self._open.pop((remote.id, person), (0, ""))[1] == ""
        if could and self.why_not(remote.id, person):
            self.told(person)
