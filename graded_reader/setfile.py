"""設定檔：把設定存成一個檔案、拿檔案來換設定、30 天內換回來。

檔案裡 items 是一格一份。這裡管要看資料庫才知道的：提示詞、每本書自己的、外部 API；閱讀的樣子與一般設定由頁面看（web/setfile.js），
送來的一樣當成別人給的，每個值都核對過才寫。書、單字、進度不在裡面，也不會替使用者答應花錢。
每本書靠檔案內容認（大小＋SHA-256）；這台還沒有的先記著，加入書架時套用。"""
import base64
import hashlib
import hmac
import json
import os
import time

from . import who
from .books import NotFound
from .bring import STAY
from .lan import OWN
from .packs import translated
from .prompts import SENSE, SENTENCE, STORY, TEXT_MAX, WHY, kinds
from .settings import SIDES, SPEC, BadSetting, check
from .sources import BadSource
from .text import tr, use

KEEP_S = 30 * 86400
MOST = 5000                       # 一格最多看幾筆
PASS_MIN = 8
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 3}  # OWASP 列的等值組合裡記憶體較小的（32 MB），NAS 也跑得動
# 不匯出的：跟那台電腦綁在一起的（STAY）、只記到今天的、看過說明了沒、會多花錢的要自己打開
OUT = STAY | {"review_more", "tips_seen", "api_near", "story_paid", "books_waiting"}
BOOK = {"book_level": ("level", "view", "versions", "sides", "alone", "levels"), "book_prep": ("prep",), "book_lang": ("lang",)}
API = {"api": ("name", "currency", "price_in", "price_out"), "caps": ("cap", "share", "share_cap")}


class BadFile(ValueError):
    pass


# ---- 金鑰：用使用者設的密碼加密 ----
def _keys_of(password, salt, n, r, p):
    raw = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=64)
    return raw[:32], raw[32:]


def _mix(key, nonce, data):
    pad = b"".join(hmac.digest(key, nonce + i.to_bytes(4, "big"), "sha256") for i in range(len(data) // 32 + 1))
    return bytes(a ^ b for a, b in zip(data, pad))


def lock(password, what):
    if not isinstance(password, str) or len(password) < PASS_MIN:
        raise BadFile(tr("密碼至少要 {0} 個字。", PASS_MIN))
    salt, nonce = os.urandom(16), os.urandom(16)
    key, sign = _keys_of(password, salt, **SCRYPT)
    body = nonce + _mix(key, nonce, json.dumps(what).encode())
    return {"salt": salt.hex(), **SCRYPT, "data": base64.b64encode(hmac.digest(sign, body, "sha256") + body).decode()}


def unlock(password, box):
    """打不開就丟 BadFile。參數照檔案寫的，但只收合理的大小：別人給的檔案不能讓這台忙很久。"""
    try:
        salt, n, r, p, raw = bytes.fromhex(box["salt"]), box["n"], box["r"], box["p"], base64.b64decode(box["data"], validate=True)
        if not (type(n) is type(r) is type(p) is int and 2 ** 14 <= n <= 2 ** 17 and n & (n - 1) == 0 and r == 8 and 1 <= p <= 5 and 48 <= len(raw) < 1 << 20):
            raise ValueError
    except (KeyError, TypeError, ValueError) as e:
        raise BadFile(tr("檔案裡的金鑰壞了。把金鑰那一格改成忽略，其他的照樣能匯入。")) from e
    key, sign = _keys_of(password if isinstance(password, str) else "", salt, n, r, p)
    if not hmac.compare_digest(raw[:32], hmac.digest(sign, raw[32:], "sha256")):
        raise BadFile(tr("密碼不對。忘記的話把金鑰那一格改成忽略，其他的照樣能匯入。"))
    return json.loads(_mix(key, raw[32:48], raw[48:]))


# ---- 誰能動哪些 ----
def can(app, req):
    """這個頁面改得了哪些設定。"""
    if req.admin:
        return {k for k in SPEC if k not in OUT}
    return {k for k in SPEC if k not in OUT and app.lan.split([k])[0] is None}


def outside(req):
    """外部 API 只有管理者看得到、改得了。"""
    return req.admin and who.me() == who.FIRST


def _rows(d):
    return [x for x in d[:MOST] if isinstance(x, dict)] if isinstance(d, list) else []


# ---- 提示詞 ----
def _slots(app):
    """{哪一格: (種類, 哪種書, 那種書的 Pair)}：現在的語言包有的。"""
    out = {}
    for code in app.packs.books:
        pair = app.packs.pair(code)
        for k in [*kinds(pair), *app.packs.tags(pair)]:
            out.setdefault(pair.slot(k), (k, code, pair))
    return out


def _slot_name(kind, code, app):
    name = {SENSE: tr("單字"), SENTENCE: tr("整句"), STORY: tr("短文"), WHY: tr("難在哪裡")}.get(kind) or (tr("翻譯") if translated(kind) else kind)
    return f"{app.packs.all[code].own} {name}"


def _prompts(app):
    """{"all": 全家的, "mine": 自己的}，只留改過的內容；要不要重做是這台的事，不帶。"""
    out = {}
    for name, key in (("all", "prompts"), ("mine", "prompts_mine")):
        if name == "all" and who.me() != who.FIRST:
            continue
        got = {k: v["text"] for k, v in app.settings.get(key).items() if isinstance(v, dict) and isinstance(v.get("text"), str) and v["text"]}
        if got:
            out[name] = got
    return out


def _look_prompts(app, d):
    d, slots, now, good, said = d if isinstance(d, dict) else {}, _slots(app), _prompts(app), {}, {"a": [], "c": []}
    for name in ("all", "mine") if who.me() == who.FIRST else ("mine",):
        got = d.get(name)
        for slot, text in (got.items() if isinstance(got, dict) else ()):
            if slot not in slots or not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
                continue
            good.setdefault(name, {})[slot] = text
            was = now.get(name, {}).get(slot)
            if was != text:
                said["c" if was else "a"].append(_slot_name(*slots[slot][:2], app))
    say = [tr("這台沒改過、檔案裡改過的：{0}", tr("、").join(dict.fromkeys(said["a"])))] if said["a"] else []
    say += [tr("兩邊改的不一樣：{0}", tr("、").join(dict.fromkeys(said["c"])))] if said["c"] else []
    return good, "c" if said["c"] else "a" if said["a"] else "s", say


def prompts_changed(app):
    for pair in {app.packs.pair(c) for c in app.packs.books}:
        for level in [*pair.work, *(k for t in app.packs.tags(pair) for k in pair.family(t))]:
            app.rewriter.edited(level, pair)


# ---- 每本書自己的 ----
def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1 << 20):
            h.update(part)
    return h.hexdigest()


def _own(state, leaf):
    """這本書在這一格記了什麼。"""
    out = {k: state[k] for k in BOOK[leaf] if state.get(k) not in (None, {}, "")}
    if "prep" in out:   # paid＝答應花錢，不帶
        out["prep"] = {"mode": out["prep"].get("mode"), "kinds": out["prep"].get("kinds", [])}
    return out


def _on_shelf(app):
    return app.db.all("SELECT id, title FROM my_book WHERE on_shelf=1 ORDER BY id")


def _books(app, leaves):
    out = {leaf: [] for leaf in leaves}
    for b in _on_shelf(app):
        state = app.books.state(b["id"])
        mine = {leaf: x for leaf in leaves if (x := _own(state, leaf))}
        if mine:
            try:
                path = app.books.file(b["id"])
                who_ = {"size": os.path.getsize(path), "sha": _sha(path), "title": b["title"]}
            except (OSError, NotFound):
                continue   # 書檔不在了，換一台也認不出是哪一本
            for leaf, x in mine.items():
                out[leaf].append({**who_, **x})
    return {k: v for k, v in out.items() if v}


def _find(app, rows):
    """{檔案的 SHA-256: 這台的書號}。先比大小，一樣大的才整個讀過。"""
    want, out = {(r["size"], r["sha"]) for r in rows}, {}
    sizes = {s for s, _ in want}
    for b in _on_shelf(app) if want else ():
        try:
            path = app.books.file(b["id"])
            if os.path.getsize(path) in sizes and (sha := _sha(path)) in {s for _, s in want}:
                out[sha] = b["id"]
        except (OSError, NotFound):
            continue
    return out


def _fit(app, book_id, leaf, x):
    """這台這本書收得下的：沒有那種語言、那一級的不收。"""
    pair, out = app.books.pair(book_id), {}
    if leaf == "book_lang":
        return {"lang": x["lang"]} if x.get("lang") in app.packs.books else {}
    if leaf == "book_prep":
        p = x.get("prep") if isinstance(x.get("prep"), dict) else {}
        listed = [k for k in p.get("kinds", []) if pair.can(k)] if isinstance(p.get("kinds"), list) else []
        ok = p.get("mode") in ("auto", "off") or p.get("mode") == "pick" and listed
        return {"prep": {"mode": p["mode"], "kinds": listed}} if ok else {}
    if x.get("level") in pair.levels:
        out["level"] = x["level"]
    if x.get("view") in ("original", "rewrite", "rows"):
        out["view"] = x["view"]
    two = x.get("versions")
    if isinstance(two, list) and len(two) == 2 and all(v in ("", "*")[:2 - i] or i == 1 and v == "-" or pair.can(v) for i, v in enumerate(two)):
        out["versions"] = two
    sides = x.get("sides")
    if isinstance(sides, list) and len(sides) == 2 and sides[0] != sides[1] and all(isinstance(v, str) and v in SIDES for v in sides):
        out["sides"] = sides
    if x.get("alone") in ("original", "*") or pair.can(x.get("alone")):
        out["alone"] = x["alone"]
    levels = x.get("levels")
    if isinstance(levels, dict) and (levels := {c: v for c, v in levels.items() if c in app.packs.books and v in app.packs.books[c].levels}):
        out["levels"] = levels
    return out


def _good_books(d):
    return [r for r in _rows(d) if isinstance(r.get("sha"), str) and len(r["sha"]) == 64 and type(r.get("size")) is int and isinstance(r.get("title"), str)]


def _look_books(app, leaf, d, here):
    rows, new, other, away = _good_books(d), [], [], 0
    for r in rows:
        if r["sha"] not in here:
            away += 1
            continue
        got, was = _fit(app, here[r["sha"]], leaf, r), _own(app.books.state(here[r["sha"]]), leaf)
        if got and any(was.get(k) != v for k, v in got.items()):
            (other if any(k in was for k in got) else new).append(r["title"][:60])
    say = [tr("{0} 本不同：{1}", len(other), tr("、").join(other[:8]))] if other else []
    say += [tr("{0} 本這台沒設過：{1}", len(new), tr("、").join(new[:8]))] if new else []
    say += [tr("{0} 本還不在這台的書架上，加入時會自動套用。", away)] if away else []
    return rows, "c" if other else "a" if new or away else "s", say


def _set_book(app, book_id, leaf, got):
    if leaf == "book_lang":
        app.books.speak(book_id, got["lang"])
    elif leaf == "book_prep":
        app.books.set_state(book_id, {"prep": {**got["prep"], "paid": False}})
    else:
        app.books.set_state(book_id, got)


def arrived(app, book_id):
    """書加進書架了：匯入設定時還沒有這一本的話，現在套用。"""
    waiting = app.settings.get("books_waiting")
    if not waiting:
        return
    path = app.books.file(book_id)
    if not any(x.get("size") == os.path.getsize(path) for x in waiting.values()):
        return
    x = waiting.get(sha := _sha(path))
    if not x:
        return
    for leaf in ("book_lang", "book_level", "book_prep"):   # 先換語言，級數才照新的看
        if leaf in x and (got := _fit(app, book_id, leaf, x[leaf])):
            _set_book(app, book_id, leaf, got)
    app.settings.update({"books_waiting": {k: v for k, v in waiting.items() if k != sha}})


# ---- 外部 API ----
def _name(r):
    return r["name"] or r["model"]


def _apis(app):
    return {(r["url"], r["model"]): r for r in app.sources.rows()}


def _good_apis(app, leaf, d):
    out = []
    for r in _rows(d):
        try:
            v = app.sources.check({**{k: r.get(k) for k in ("url", "model", *API[leaf]) if k != "share"}, "currency": r.get("currency", "USD"), "key": "x"})
        except BadSource:
            continue
        if leaf == "caps":
            v["share"] = r.get("share") is True
        out.append({k: v[k] for k in ("url", "model", *API[leaf])})
    return out


def _look_apis(app, leaf, d, coming):
    """coming＝檔案裡的外部 API 有哪幾組：這台還沒有、檔案也沒帶的，上限沒有地方放。"""
    have, good, say, state = _apis(app), [], [], "s"
    for r in _good_apis(app, leaf, d):
        old = have.get((r["url"], r["model"]))
        if not old and leaf == "caps" and (r["url"], r["model"]) not in coming:
            continue
        good.append(r)
        name, cap = _name(old or {"name": r.get("name", ""), "model": r["model"]}), lambda x: tr("沒有上限") if x is None else f"{x:g}"
        if leaf == "api" and not old:
            say.append(tr("這台沒有：{0}", name))
        elif leaf == "api" and any(old[k] != r[k] for k in API["api"]):
            say.append(tr("名稱或價格不同：{0}", name))
        elif leaf == "caps" and not old and any(r[k] for k in API["caps"]):
            say.append(f"{name} {cap(r['cap'])}")
        elif leaf == "caps" and old and any(old[k] != r[k] for k in API["caps"]):
            say.append(f"{name} {cap(old['cap'])} → {cap(r['cap'])}")
        else:
            continue
        state = "c" if old or state == "c" else "a"
    return good, state, say


# ---- 三件事：給、看、寫 ----
def have(app, req):
    """匯出前頁面要知道的。"""
    has = [*(["prompts"] if _prompts(app) else [])]
    states = [app.books.state(b["id"]) for b in _on_shelf(app)]
    has += [leaf for leaf in BOOK if any(_own(s, leaf) for s in states)]
    rows = app.sources.rows() if outside(req) else []
    has += ["api"] if rows else []
    has += ["caps"] if any(r["cap"] is not None or r["share"] for r in rows) else []
    keys = sum(bool(app.sources.key(r)[0]) for r in rows)
    back = _back(app)
    return {"can": sorted(can(app, req)), "has": has + (["keys"] if keys else []), "keys": keys, "outside": outside(req), "min": PASS_MIN,
            "undo": {"at": back["at"], "name": back["name"]} if back else None, "waiting": len(app.settings.get("books_waiting"))}


def take(app, req, leaves, password):
    if not isinstance(leaves, list) or any(x not in ("prompts", "keys", *BOOK, *API) for x in leaves):
        raise BadFile(tr("要匯出的不對"))
    out = _books(app, [x for x in BOOK if x in leaves])
    if "prompts" in leaves and (p := _prompts(app)):
        out["prompts"] = p
    if outside(req):
        rows = app.sources.rows()
        for leaf in API:
            if leaf in leaves and rows:
                out[leaf] = [{k: r[k] for k in ("url", "model", *API[leaf])} for r in rows]
        if "keys" in leaves and (keys := [{"url": r["url"], "model": r["model"], "key": k} for r in rows if (k := app.sources.key(r)[0])]):
            out["keys"] = lock(password, keys)
    return out


def clean(app, req, d):
    """一般設定：只留改得了、值也對的。(留下的, 看不懂的)。"""
    ours, good, wrong, books = can(app, req), {}, [], app.packs.books
    for k, v in d.items() if isinstance(d, dict) else ():
        if k not in ours or k in ("reader", "prompts", "prompts_mine"):
            continue
        try:
            check(k, v)
            if k == "native" and v not in app.packs.natives:
                raise BadSetting(k)
        except BadSetting:
            wrong.append(k)
            continue
        if k == "languages":
            v = [c for c in v if c in app.packs.all]
        elif k == "levels":
            v = {c: x for c, x in v.items() if c in books and x in books[c].levels}
        elif k == "versions":
            v = {c: two for c, two in v.items() if c in books and isinstance(two, list) and len(two) == 2 and all(x == "" or app.packs.pair(c).can(x) for x in two)}
        elif k == "alone":
            v = {c: x for c, x in v.items() if c in books and (x in ("original", "*") or app.packs.pair(c).can(x))}
        elif k == "sides":
            v = {c: two for c, two in v.items() if isinstance(two, list) and len(two) == 2 and two[0] != two[1] and all(x in SIDES for x in two)}
        good[k] = v
    return good, wrong


def look(app, req, items, settings):
    """每一格跟這台比：c 不同、a 這台沒有、s 一樣，加上要寫給使用者看的幾行。"""
    items = items if isinstance(items, dict) else {}
    out, here = {}, _find(app, [r for leaf in BOOK for r in _good_books(items.get(leaf))])
    if "prompts" in items:
        out["prompts"] = _look_prompts(app, items["prompts"])
    for leaf in BOOK:
        if leaf in items:
            out[leaf] = _look_books(app, leaf, items[leaf], here)
    if outside(req):
        coming = {(r["url"], r["model"]) for r in _good_apis(app, "api", items.get("api"))}
        for leaf in API:
            if leaf in items:
                out[leaf] = _look_apis(app, leaf, items[leaf], coming)
        if isinstance(items.get("keys"), dict):
            out["keys"] = items["keys"], "a", [tr("檔案裡有金鑰，要輸入匯出時設的密碼。")]
    good, wrong = clean(app, req, settings)
    return {"items": {k: {"state": state, "say": say} for k, (d, state, say) in out.items() if d}, "settings": good, "wrong": wrong}


def _write(app, req, values):
    """寫設定；值是 None＝回到沒設過。這台裝置自己的記在裝置那一份。"""
    device = {k: v for k, v in values.items() if req.device and k in OWN}
    rest = {k: v for k, v in values.items() if k not in device}
    for some, save, reset in ((device, lambda d: app.lan.put(req.device, d), lambda ks: app.lan.reset(req.device, ks)), (rest, app.settings.update, app.settings.reset)):
        if new := {k: v for k, v in some.items() if v is not None}:
            save(new)
        if gone := [k for k, v in some.items() if v is None]:
            reset(gone)


def _was(app, req, keys):
    """這幾個設定原本的值，沒設過的是 None。"""
    mine = {r["key"]: json.loads(r["value"]) for r in app.db.all("SELECT key, value FROM device_setting WHERE device_id=?", (req.device,))} if req.device else {}
    return {k: mine.get(k) if req.device and k in OWN else app.settings.get(k) if app.settings.has(k) else None for k in keys}


def put(app, req, d):
    """寫進來。先全部核對過才開始寫；原本的收在設定 brought，30 天內可以換回來。"""
    items = d.get("items") if isinstance(d.get("items"), dict) else {}
    reader, back = d.get("reader"), d.get("back")
    if reader is not None and not (isinstance(reader, dict) and isinstance(back, dict)):
        raise BadFile(tr("閱讀的設定不對"))
    keys = unlock(d.get("password"), items["keys"]) if outside(req) and isinstance(items.get("keys"), dict) else []
    good, _ = clean(app, req, d.get("settings"))
    now = {**app.settings.all(), **(app.lan.settings(req.device, True) if req.device else {})}
    for k in good.keys() & {"levels", "versions", "sides", "alone"}:
        good[k] = {**now[k], **good[k]}
    if good.keys() & {"native", "languages"}:   # 原本勾的留著，母語一定在裡面
        native = good.get("native", now["native"])
        good["languages"] = list(dict.fromkeys([*good.get("languages", app.packs.chosen), native]))
    good = {k: v for k, v in good.items() if v != now[k]}   # 本來就一樣的不記，之後另外改過的，復原時才不會蓋掉
    undo = {"at": time.time(), "name": str(d.get("name") or "")[:200], "device": req.device or 0, "settings": _was(app, req, good), "books": [], "sources": {"new": [], "old": []}}
    if reader is not None:
        undo["reader"], good["reader"] = back, reader
    _write(app, req, good)
    if good.keys() & {"native", "languages"}:
        app.packs.look()

    if "prompts" in items:
        for name, texts in _look_prompts(app, items["prompts"])[0].items():
            key = "prompts" if name == "all" else "prompts_mine"
            undo["settings"][key] = _was_one(app, key)
            app.settings.update({key: {**app.settings.get(key), **{slot: {"text": t} for slot, t in texts.items()}}})
    rows = {leaf: _good_books(items[leaf]) for leaf in BOOK if leaf in items}
    here, waiting = _find(app, [r for rs in rows.values() for r in rs]), {}
    for leaf in ("book_lang", "book_level", "book_prep"):   # 先換語言，級數才照新的看
        for r in rows.get(leaf, ()):
            if r["sha"] not in here:
                waiting.setdefault(r["sha"], {"size": r["size"]})[leaf] = {k: r[k] for k in BOOK[leaf] if k in r}
                continue
            book, got = here[r["sha"]], _fit(app, here[r["sha"]], leaf, r)
            state = app.books.state(book)
            if got and any(state.get(k) != v for k, v in got.items()):
                kept = {*got, *(("level", "levels", "versions", "sides", "alone") if leaf == "book_lang" else ())}   # 換語言會連級數一起換
                undo["books"].append([book, {k: state.get(k) for k in kept}])
                _set_book(app, book, leaf, got)
    if waiting:
        undo["settings"]["books_waiting"] = _was_one(app, "books_waiting")
        app.settings.update({"books_waiting": {**app.settings.get("books_waiting"), **waiting}})
    if outside(req):
        _put_apis(app, items, keys, undo["sources"])
    app.settings.update({"brought": undo})
    _told(app, bool(undo["sources"]["new"] or undo["sources"]["old"]))


def _was_one(app, key):
    return app.settings.get(key) if app.settings.has(key) else None


def _put_apis(app, items, keys, undo):
    kept = set()

    def keep(r):
        if r["id"] not in kept and r["id"] not in undo["new"]:
            kept.add(r["id"])
            undo["old"].append({k: r[k] for k in ("id", "name", "price_in", "price_out", "currency", "cap", "share", "share_cap", "sealed")})
    for r in _good_apis(app, "api", items.get("api")):
        if old := _apis(app).get((r["url"], r["model"])):
            keep(old)
            app.sources.change(old["id"], {k: r[k] for k in API["api"]})
        else:
            undo["new"].append(app.sources.add(r))
    for r in _good_apis(app, "caps", items.get("caps")):
        if old := _apis(app).get((r["url"], r["model"])):
            keep(old)
            # 給家裡其他人用要有價格與每人上限，少了就先不開放
            share = r["share"] and None not in (r["share_cap"], old["price_in"], old["price_out"])
            app.sources.change(old["id"], {"cap": r["cap"], "share": share, "share_cap": r["share_cap"]})
    for r in _rows(keys):
        old = _apis(app).get((r.get("url"), r.get("model")))
        if old and isinstance(r.get("key"), str) and r["key"].isascii() and r["key"].strip():
            keep(old)
            app.sources.give(old["id"], r["key"].strip())


def _back(app):
    """上一次匯入前的樣子；太久了就丟掉（裡面可能有換掉的金鑰）。"""
    x = app.settings.get("brought")
    if x and time.time() - x.get("at", 0) > KEEP_S:
        app.settings.reset(["brought"])
        return None
    return x or None


def undo(app, req):
    """換回匯入之前的。匯入沒動到的、之後另外改的別的設定都留著。"""
    x = _back(app)
    if not x:
        raise BadFile(tr("沒有可以復原的匯入。"))
    if x["device"] != (req.device or 0) and ("reader" in x or x["settings"].keys() & OWN):
        raise BadFile(tr("排版是每台裝置各記各的，要在當時匯入的那一台復原。"))
    _write(app, req, x["settings"])
    if x["settings"].keys() & {"native", "languages"}:
        app.packs.look()
    if "reader" in x:
        now = app.lan.settings(req.device, True)["reader"] if req.device else app.settings.get("reader")
        _write(app, req, {"reader": reader_back(now, x["reader"])})
    for book, was in reversed(x["books"]):
        try:
            if "lang" in was:
                app.books.speak(book, was["lang"])
            app.books.set_state(book, {k: v for k, v in was.items() if k != "lang"})
        except NotFound:
            pass
    for r in x["sources"]["old"]:
        if app.sources.row(r["id"]):
            app.sources.change(r["id"], {k: v for k, v in r.items() if k != "id"})
    for number in x["sources"]["new"]:
        if app.settings.get("source") == number:
            app.use_source(0)
        app.sources.remove(number)
    app.settings.reset(["brought"])
    _told(app, bool(x["sources"]["new"] or x["sources"]["old"]))
    return {"fonts": x.get("reader", {}).get("fonts", [])}


def reader_back(reader, back):
    """閱讀器那一包：只有匯入動過的換回去。back 是頁面寫的（web/reader/share.js 的 put）。"""
    out, gone = {**reader}, set(back.get("gone") or [])
    themes = [t for t in out.get("savedThemes") or [] if t.get("id") not in gone]
    for t in themes:
        for k, v in (back.get("themes") or {}).get(t.get("id"), {}).items():
            if v is None:
                t.get("values", {}).pop(k, None)
            else:
                t.setdefault("values", {})[k] = v
    out["savedThemes"] = themes
    if "new" in back:
        out["newBookProfile"] = back["new"] or {}
    if back.get("book"):
        book, was = back["book"]
        entry = (out.get("bookSettings") or {}).get(book)
        if entry:
            entry["profile"] = was
    out["uploadedFonts"] = [f for f in out.get("uploadedFonts") or [] if f.get("id") not in set(back.get("fonts") or [])]
    return out


def _told(app, sources):
    """很多東西一起變了：做好的照舊，這個人開著的頁面重新載入。"""
    use(app.packs.words)
    app.books.layer()
    app.books.changed()
    prompts_changed(app)
    source = app.settings.get("source")
    if sources and source:
        app.use_source(source)
    app.permits_changed()
    app.rewriter.wake()
    app.prep.changed()
    app.grades.changed()
    app.names.changed()
    app.hub.send("packs")
    app.hub.send("imported", person=who.me())
