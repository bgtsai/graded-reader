"""設定。每項都有預設值與合法範圍；資料庫只存跟使用者改過的，預設值以後調整時沒改過的人會跟著變。"""
import json

from . import who
from .db import dumps
from .text import tr

SIDES = ["simple", "original", "zh"]


def _int(default, lo, hi):
    return {"default": default, "type": "int", "min": lo, "max": hi}


def _bool(default):
    return {"default": default, "type": "bool"}


def _enum(default, options):
    return {"default": default, "type": "enum", "options": options}


def _codes():
    return {"default": [], "type": "codes"}


def _text(default=""):
    return {"default": default, "type": "text"}


SPEC = {
    # 閱讀頁
    "script": _enum("as", ["as", "hant", "hans"]),  # 看到的中文：原樣、繁體、簡體；只改顯示（web/hanzi.js）
    "native": _text("zh-Hant"),             # 母語：翻譯、查字用哪一種語言回答
    "languages": _codes(),                  # 勾選要用的語言（語言包的代碼），一定包含母語；要用時一律問 packs.chosen
    "levels": {"default": {}, "type": "json"},  # 每種語言的書平常看哪一級：{"en": "B1"}，沒有的用語言包的。書沒有單獨改過就照這個
    "mode": _enum("rewrite", ["rewrite", "zh", "original", "compare"]),  # 前三種是單頁
    "single": _enum("rewrite", ["rewrite", "zh", "original"]),  # 從對照回到單頁時看哪一種
    "pages_first": _int(2, 1, 10),          # 目前頁之後先備好幾頁
    "pages_stock": _int(6, 1, 30),          # 備到幾頁就停
    "near_levels": _int(0, 0, 3),           # 上下各幾級也預先改寫
    "near_pages": _int(1, 0, 5),
    "dwell_ms": _int(1000, 0, 10000),       # 停留多久才送
    "batch_words": _int(350, 100, 800),
    "retries": _int(1, 0, 3),
    "prep": _bool(True),                    # 背景處理：眼前的備好後，把整本做完
    "prep_awake": _bool(True),              # 還沒做完時不讓電腦睡著
    "mark_seconds": _int(4, 0, 30),
    "redo_on_back": _bool(True),
    "key_easier": _text("["), "key_harder": _text("]"),
    "key_compare": _text("\\"), "key_swap": _text("Enter"),
    "compare_left": _enum("simple", SIDES),
    "compare_right": _enum("original", SIDES),
    "versions": {"default": {}, "type": "json"},  # 每種語言的書平常看哪兩份（語言＋難度）：{"en": ["", "T-ja@N3"]}，代碼看 packs.aim()；空的＝照原本的（第 1 份是 levels 的那一級，第 2 份是母語的翻譯）。用 books.versions() 拿
    "sides": {"default": {}, "type": "json"},  # 對照時每種語言的書左右放什麼：{"en": ["simple", "zh"]}，沒有的照上面兩個（一律用 sides_of()）
    "alone": {"default": {}, "type": "json"},  # 單頁時每種語言的書看哪一份：{"en": "*"}；"original"＝原文、"*"＝改寫（照 levels 那一級），其他是代碼。沒有的照以前共用的 mode、single（一律用 books.alone()）
    "compare_ratio": _int(50, 30, 70),      # 左欄佔的 %
    "compare_gap": _int(48, 16, 160), "compare_margin": _int(48, 0, 200),
    "compare_edge": _int(0, 0, 200),        # 對照的上下留白，0＝跟單頁一樣
    "compare_dim": _int(0, 0, 60),          # 原文調淡的 %
    "compare_source": _bool(True),          # 左右都不是原文時，點句子在中文那一頁帶出原文
    "review_day": _int(40, 5, 500),         # 複習：一天總共幾個字，先排到期的，有空位才放新字（以前的 review_new 只管新字，不再用）
    "review_more": {"default": {}, "type": "json"},  # 今天多學幾個：{"day": 哪一天, "n": 幾個}，走 /api/review/more
    "review_way": _enum("read", ["read", "type", "story", "sentences"]),  # 認字／拼字／短文／句子
    "review_type": {"default": {}, "type": "json"},  # 複習用的文字，只記跟閱讀不一樣的（web/letters.js）
    "story_genres": _codes(),               # 短文的類型（story.GENRES），空的＝每一種都可以
    "story_size": _enum("medium", ["short", "medium", "long"]),  # 短文多長（story.SIZES）
    "story_ahead": _bool(True),             # 這台電腦的模型閒著時先把今天的短文寫好
    "story_paid": {"default": {}, "type": "json"},  # 外部 API 也先寫好：{哪一組: 什麼時候打開的}，走 /api/story/ahead
    "mix_ratio": _int(4, 1, 20),            # 練單字：每一百個字換幾個
    "mix_line": _bool(True),                # 練單字：換進去的字加底線
    "hover_sentence": _bool(True),          # 滑鼠移到的句子標起來
    "auto_add": _bool(True),                # 點單字自動加入單詞本
    # 程式
    "shelf_sort": _enum("added", ["added", "title", "author"]),
    "shelf_lang": _text(),                  # 選書頁只列這種語言的書（語言包的代碼），空的＝全部，none＝沒標語言的
    "shelf_fold": _bool(False), "library_fold": _bool(False),        # 我的書架、全部書籍折起來了嗎
    "shelf_rows": _int(2, 1, 10), "library_rows": _int(3, 1, 10),   # 一頁幾列
    "shelf_hide": _codes(),                 # 書卡上收起來的資訊（web/shelf.js 的 SHOWS），改放在浮出的卡片
    "library_path": _text(),                # Calibre 書庫
    "folder_path": _text(),                 # 一般的資料夾，裡面的 EPUB 也列在全部書籍
    "model_path": _text(), "llama_path": _text(),
    "source": _int(0, 0, 2 ** 31),          # 用哪個模型：0＝這台電腦的，其他＝外部 API 的編號（sources.py）
    "share_model": _bool(True),             # 這台電腦的模型家裡其他人也能用（關掉＝只給自己）
    "api_near": _bool(False),               # 用外部 API 時也預先改寫上下各一級
    "download_path": _text(),               # 空的＝資料夾裡的 models
    "notify_ready": _bool(True),
    "idle_quit_min": _int(10, 0, 240),      # 0＝不自動結束
    "load_s": _int(120, 1, 3600),           # 上次載入花幾秒，用來估剩多久；程式自己更新
    "vram": {"default": {}, "type": "json"},  # 每個模型實際占多少顯示卡記憶體（MB）；程式自己更新
    "pace": {"default": {}, "type": "json"},  # 每個模型改寫一頁大約幾秒（engine.paced()）；程式自己更新
    "setup_done": _bool(False), "tips_seen": _bool(False),
    "lan": _bool(False),                    # 讓同一個 Wi-Fi 的其他裝置連
    "helping": {"default": {}, "type": "json"},  # 這台電腦的模型借給哪台主機：{on, url, sealed 加密過的通行碼, share 給那邊全家用}，只從 hand.py 改
    "follow_host": _bool(False),            # 打開小程式就去主機的書架，只從 join.py 改
    "port": _int(0, 0, 65535),              # 0＝用預設值
    "prompts": {"default": {}, "type": "json"},  # 使用者改過的提示詞，只從 prompts.py 改
    "prompts_mine": {"default": {}, "type": "json"},  # 只有自己用的那幾種，樣子跟上面一樣；沒有的照全家的
    "brought": {"default": {}, "type": "json"},  # 上一次匯入設定之前的樣子，30 天內可以換回來；只從 setfile.py 改，不給頁面
    "books_waiting": {"default": {}, "type": "json"},  # 匯入的設定裡，這台還沒有的書：{檔案的 SHA-256: …}，加入書架時套用
    # 閱讀器（mod）自己的整包設定，內容由閱讀器管
    "reader": {"default": {}, "type": "json"},
}


# 每個人各自的；其他的（母語、勾選的語言、模型、書庫、要備幾頁、提示詞…）全家同一份，由管理者決定
PERSONAL = {k for k in SPEC if k.startswith(("compare_", "key_", "review_", "story_", "shelf_", "library_")) and k != "library_path"} | {
    "script", "levels", "versions", "mode", "single", "sides", "alone", "mark_seconds", "redo_on_back", "mix_ratio", "mix_line", "hover_sentence", "auto_add", "tips_seen", "reader", "prep", "prompts_mine", "brought", "books_waiting"}


def sides_of(values, code):
    """這種語言的書對照時左右放什麼。頁面那邊是 web/sides.js。"""
    return tuple(values["sides"].get(code) or (values["compare_left"], values["compare_right"]))


class BadSetting(ValueError):
    pass


def check(key, value):
    if key not in SPEC:
        raise BadSetting(tr("沒有這個設定：{0}", key))
    s = SPEC[key]
    kind = s["type"]
    if kind == "int":
        # bool 是 int 的子類別，要先擋掉
        if isinstance(value, bool) or not isinstance(value, int) or not s["min"] <= value <= s["max"]:
            raise BadSetting(tr("{0} 要是 {1}～{2} 的整數", key, s['min'], s['max']))
    elif kind == "bool" and not isinstance(value, bool):
        raise BadSetting(tr("{0} 要是 true 或 false", key))
    elif kind == "enum" and value not in s["options"]:
        raise BadSetting(tr("{0} 只能是 {1}", key, tr("、").join(s['options'])))
    elif kind == "text" and not isinstance(value, str):
        raise BadSetting(tr("{0} 要是文字", key))
    elif kind == "codes" and not (isinstance(value, list) and len(value) <= 200 and all(isinstance(x, str) and 0 < len(x) <= 30 for x in value)):
        raise BadSetting(tr("{0} 要是語言代碼的清單", key))
    elif kind == "json" and not isinstance(value, dict):
        raise BadSetting(tr("{0} 要是物件", key))
    return value


def old_script(reader):
    """以前的〔簡體書轉成繁體〕開關與 5 種方式存在閱讀器的設定檔裡，照方向換成現在的 script；沒開過是 None。"""
    try:
        used = str((reader.get("newBookProfile") or {}).get("text") or "").removeprefix("theme:")
        values = next((t["values"] for t in reader.get("savedThemes") or [] if t["id"] == used), {})
        if values.get("convertS2T"):
            return "hans" if str(reader.get("convertMode") or "").startswith("t") else "hant"
    except (AttributeError, KeyError, TypeError):
        pass  # 看不懂的舊設定當成沒開過
    return None


class Settings:
    def __init__(self, db):
        self.db, self.main = db, None     # main：書架那個資料庫，其他人的設定在那裡（split 接上）

    def split(self, main):
        """設定以前跟書架放在同一個資料庫。第一次開時抄過來，舊的那張表留著不動。"""
        self.main = main
        with self.db.tx():
            if self.db.one("SELECT 1 FROM about WHERE key='split'"):
                return
            for r in main.all("SELECT key, value FROM setting"):
                self.db.run("INSERT OR IGNORE INTO setting VALUES(?,?)", (r["key"], r["value"]))
            self.db.run("INSERT INTO about VALUES('split','1')")

    def renew(self):
        """以前只有英文書，難度是一個值。"""
        with self.db.tx():
            r = self.db.one("SELECT value FROM setting WHERE key='level'")
            if r:
                self.db.run("INSERT OR IGNORE INTO setting VALUES('levels',?)", (dumps({"en": json.loads(r["value"])}),))
                self.db.run("DELETE FROM setting WHERE key='level'")
            # 書架的語言以前用三個字母的代碼，沒選過就是英文
            r = self.db.one("SELECT value FROM setting WHERE key='shelf_lang'")
            if r is None and self.get("setup_done") or r and json.loads(r["value"]) == "eng":
                self.update_one("shelf_lang", "en")
            script = None if self.has("script") else old_script(self.get("reader"))
            if script:
                self.update_one("script", script)

    def _rows(self, key=None):
        """這個人的設定。第 1 個人全部在 settings.db；其他人自己的在 person_setting，全家共用的照 settings.db。"""
        only, args = (" AND key=?", (key,)) if key else ("", ())
        rows = self.db.all(f"SELECT key, value FROM setting WHERE 1{only}", args)
        if who.me() != who.FIRST:
            rows = [r for r in rows if r["key"] not in PERSONAL] + self.main.all(f"SELECT key, value FROM person_setting WHERE person=me(){only}", args)
        return rows

    def _mine(self, key):
        """這一項要不要寫在自己那一份。"""
        return who.me() != who.FIRST and key in PERSONAL

    def all(self):
        out = {k: s["default"] for k, s in SPEC.items()}
        for r in self._rows():
            try:
                out[r["key"]] = check(r["key"], json.loads(r["value"]))
            except ValueError:
                pass  # 舊版留下、現在不合法的值：當成沒設定，用預設值
        return out

    def get(self, key):
        return self.all()[key]

    def update(self, changes):
        for k, v in changes.items():
            check(k, v)  # 全部合法才寫，不寫一半
        for tx, keys in self._split(changes):
            with tx():
                for k in keys:
                    self.update_one(k, changes[k])
        return self.all()

    def _split(self, keys):
        """[(哪個資料庫的交易, 要寫在那裡的)]。兩個分開做、不能一個包著另一個：存書時是先握著書架的鎖再來問設定，順序相反就會互相等。"""
        mine = [k for k in keys if self._mine(k)]
        ours = [k for k in keys if k not in mine]
        return [x for x in ((self.db.tx, ours), (self.main.tx if mine else None, mine)) if x[1]]

    def update_one(self, k, v):
        if self._mine(k):
            self.main.run("INSERT INTO person_setting VALUES(me(),?,?) ON CONFLICT(person,key) DO UPDATE SET value=excluded.value", (k, dumps(v)))
        else:
            self.db.run("INSERT INTO setting VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, dumps(v)))

    def has(self, key):
        """使用者（或程式）定過，不是預設值。"""
        return bool(self._rows(key))

    def reset(self, keys):
        for k in keys:
            if k not in SPEC:
                raise BadSetting(tr("沒有這個設定：{0}", k))
        for tx, some in self._split(keys):
            with tx():
                for k in some:
                    if self._mine(k):
                        self.main.run("DELETE FROM person_setting WHERE person=me() AND key=?", (k,))
                    else:
                        self.db.run("DELETE FROM setting WHERE key=?", (k,))
        return self.all()
