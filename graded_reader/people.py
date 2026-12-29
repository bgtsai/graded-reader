"""家裡的人。書檔、改寫、翻譯、譯名全家共用；書架、讀到哪裡、單詞本、設定各自一份（who.py、db.py 的 VIEWS）。

不做帳號密碼：加一個人，拿他的配對碼去配對他的裝置，那台就認得是他（lan.py）。就在這台電腦上的是第 1 個人。"""
import time

from .text import tr
from .who import FIRST, everyone

NAME_MAX = 20
MOST = 20
KEEP_S = 30 * 86400   # 移除之後多久內可以復原


class BadPerson(ValueError):
    pass


class People:
    def __init__(self, db, changed):
        """changed()：多了、少了、改名、裝置不算他的了。"""
        self.db, self.changed = db, changed

    def list(self):
        """現在的，和 30 天內移除的（until＝到什麼時候還能復原）。"""
        return [{"id": r["id"], "name": r["name"], "admin": bool(r["admin"]), "devices": r["n"], "until": r["gone_at"] + KEEP_S if r["gone_at"] else None}
                for r in self.db.all("SELECT p.*, (SELECT count(*) FROM device d WHERE d.person=p.id) AS n FROM person p WHERE gone_at IS NULL OR gone_at>? ORDER BY gone_at IS NOT NULL, id", (time.time() - KEEP_S,))]

    def here(self, person):
        return isinstance(person, int) and not isinstance(person, bool) and person in everyone(self.db)

    def _name(self, name, but=0):
        name = " ".join(name.split())[:NAME_MAX] if isinstance(name, str) else ""
        if not name:
            raise BadPerson(tr("要有名字，配對時才認得出是誰。"))
        if self.db.one("SELECT 1 FROM person WHERE name=? AND id<>? AND gone_at IS NULL", (name, but)):
            raise BadPerson(tr("已經有人叫這個名字了。"))
        return name

    def add(self, name):
        name = self._name(name)
        if len(everyone(self.db)) >= MOST:
            raise BadPerson(tr("最多 {0} 個人。", MOST))
        number = self.db.run("INSERT INTO person(name,added_at) VALUES(?,?)", (name, time.time()))
        self.changed()
        return number

    def rename(self, person, name):
        self._must(person)
        self.db.run("UPDATE person SET name=? WHERE id=?", (self._name(name, person), person))
        self.changed()

    def remove(self, person):
        """他的裝置馬上連不進來；東西都留著，復原之後重新配對就接上。"""
        self._must(person)
        if person == FIRST:
            raise BadPerson(tr("這台電腦就是他的，不能移除。"))
        self.db.run("UPDATE person SET gone_at=? WHERE id=?", (time.time(), person))
        self.changed()

    def restore(self, person):
        r = self.db.one("SELECT name FROM person WHERE id=? AND gone_at>?", (person, time.time() - KEEP_S))
        if not r:
            raise BadPerson(tr("沒有這個人了。"))
        self._name(r["name"], person)   # 他不在的時候有人用了一樣的名字
        self.db.run("UPDATE person SET gone_at=NULL WHERE id=?", (person,))
        self.changed()

    def _must(self, person):
        if not self.here(person):
            raise BadPerson(tr("沒有這個人了。"))
