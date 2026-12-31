"""主資料庫。改結構一律在 MIGRATIONS 後面加一段，不改已經發布過的段落。"""
import contextlib
import json
import os
import pathlib
import sqlite3
import threading
import time

from . import heading, quotes, who
from .text import tr

BACKUPS_KEPT = 5

MIGRATIONS = [
    # 1：設定、書、每本書的狀態（位置、書籤…）
    """
    CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE book(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      source TEXT NOT NULL,        -- calibre／file
      source_key TEXT NOT NULL,    -- calibre 的書 uuid／檔案內容的 sha256
      calibre_id INTEGER,
      title TEXT NOT NULL, author TEXT NOT NULL DEFAULT '',
      info TEXT NOT NULL DEFAULT '{}',
      file_stamp TEXT NOT NULL DEFAULT '',  -- 來源檔的大小與修改時間，變了就重抄
      on_shelf INTEGER NOT NULL DEFAULT 1,
      added_at REAL NOT NULL, read_at REAL,
      UNIQUE(source, source_key));
    CREATE TABLE book_state(
      book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
      key TEXT NOT NULL, value TEXT NOT NULL, updated_at REAL NOT NULL,
      PRIMARY KEY(book_id, key));
    """,
    # 2：改寫的存檔、每一批的紀錄、使用者的反應
    """
    CREATE TABLE rewrite(
      key TEXT NOT NULL,           -- 段落原文的雜湊
      level TEXT NOT NULL, model TEXT NOT NULL, prompt TEXT NOT NULL,
      out TEXT NOT NULL,           -- 每句一格，null＝漏句，畫面顯示原文
      at REAL NOT NULL,
      PRIMARY KEY(key, level, model, prompt));
    CREATE TABLE prompt(version TEXT PRIMARY KEY, text TEXT NOT NULL);
    CREATE TABLE model(id TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
    CREATE TABLE batch(
      id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
      book_id INTEGER, title TEXT NOT NULL, chapter TEXT NOT NULL,
      level TEXT NOT NULL, stage TEXT NOT NULL,   -- now／next／near／stock／book（背景處理）
      model TEXT NOT NULL, engine TEXT NOT NULL, prompt TEXT NOT NULL, params TEXT NOT NULL,
      source TEXT NOT NULL, context TEXT NOT NULL, attempts TEXT NOT NULL, result TEXT NOT NULL, checks TEXT NOT NULL,
      words INTEGER NOT NULL, seconds REAL NOT NULL, tok_s REAL,
      status TEXT NOT NULL, reason TEXT);         -- ok／interrupted／failed
    CREATE TABLE feedback(
      id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
      kind TEXT NOT NULL,          -- redo／retry／level／report
      book_id INTEGER, level TEXT NOT NULL, model TEXT NOT NULL, prompt TEXT NOT NULL,
      key TEXT NOT NULL, sentence INTEGER, note TEXT NOT NULL);
    """,
    # 3：單詞本、查字與整句翻譯的存檔、回報時連句子與中文一起記
    """
    CREATE TABLE word(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      key TEXT NOT NULL UNIQUE,    -- 原形，小寫
      word TEXT NOT NULL, ipa TEXT NOT NULL, zh TEXT NOT NULL,  -- zh 空的＝詞典沒有這個字
      added_at REAL NOT NULL, removed_at REAL);
    CREATE TABLE click(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      word_id INTEGER NOT NULL REFERENCES word(id) ON DELETE CASCADE,
      at REAL NOT NULL, book_id INTEGER, title TEXT NOT NULL, chapter TEXT NOT NULL, cfi TEXT NOT NULL,
      surface TEXT NOT NULL,       -- 書裡的寫法
      sentence TEXT NOT NULL,      -- 原文那一句
      shown TEXT NOT NULL,         -- 當時畫面上的那一句
      level TEXT NOT NULL,         -- 空的＝看的是原文
      zh_key TEXT NOT NULL, sense_key TEXT NOT NULL);
    CREATE INDEX click_word ON click(word_id);
    CREATE TABLE answer(
      kind TEXT NOT NULL,          -- zh 整句的中文／sense 字在句子裡的意思
      key TEXT NOT NULL, out TEXT NOT NULL, model TEXT NOT NULL, prompt TEXT NOT NULL, at REAL NOT NULL,
      PRIMARY KEY(kind, key));
    ALTER TABLE feedback ADD COLUMN text TEXT NOT NULL DEFAULT '';
    ALTER TABLE feedback ADD COLUMN zh TEXT NOT NULL DEFAULT '';
    """,
    # 4：單字複習。沒有 review 的字＝還沒開始複習
    """
    CREATE TABLE review(
      word_id INTEGER PRIMARY KEY REFERENCES word(id) ON DELETE CASCADE,
      days INTEGER NOT NULL,       -- 目前隔幾天；0＝剛忘了，這一輪再考
      due REAL NOT NULL, seen INTEGER NOT NULL,   -- 答過幾次
      known INTEGER NOT NULL,      -- 1＝使用者說已經會了，不再考
      at REAL NOT NULL);           -- 最近一次作答
    CREATE TABLE review_log(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      word_id INTEGER NOT NULL REFERENCES word(id) ON DELETE CASCADE,
      at REAL NOT NULL, way TEXT NOT NULL,        -- read 認字／type 拼字／book 讀書時又查了
      grade INTEGER NOT NULL,      -- 0 忘了／1 有點難／2 記得
      before TEXT NOT NULL);       -- 作答前的 review，null＝第一次
    CREATE INDEX review_log_word ON review_log(word_id);
    """,
    # 5：同一個 Wi-Fi 的其他裝置，以及它們各自的設定
    """
    CREATE TABLE device(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      hash TEXT NOT NULL UNIQUE,   -- cookie 的 sha256，拿到資料庫也連不進來
      name TEXT NOT NULL, added_at REAL NOT NULL, seen_at REAL NOT NULL);
    CREATE TABLE device_setting(
      device_id INTEGER NOT NULL REFERENCES device(id) ON DELETE CASCADE,
      key TEXT NOT NULL, value TEXT NOT NULL,
      PRIMARY KEY(device_id, key));
    """,
    # 6：外部 API（可以好幾組），以及每一次請求用了多少
    """
    CREATE TABLE source(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL, url TEXT NOT NULL, model TEXT NOT NULL,
      sealed TEXT NOT NULL,        -- 加密過的金鑰（vault.py），空的＝沒有存
      price_in REAL, price_out REAL,  -- 每 100 萬 token 多少錢，null＝沒填
      currency TEXT NOT NULL DEFAULT 'USD',
      cap REAL,                    -- 最多花多少，null＝不限
      learned TEXT NOT NULL DEFAULT '{}',  -- 這家不收哪些參數，試過才知道
      added_at REAL NOT NULL, removed_at REAL);  -- 移除後留著，用量才對得上是哪一組
    CREATE TABLE usage(
      id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
      source_id INTEGER NOT NULL, model TEXT NOT NULL,
      kind TEXT NOT NULL,          -- 難度／ZH／ask 查字與整句／test 試一次／STORY、STORY-ZH 複習短文
      book_id INTEGER, words INTEGER NOT NULL,
      tok_in INTEGER NOT NULL, tok_out INTEGER NOT NULL,
      exact INTEGER NOT NULL,      -- 0＝對方沒說，用字元數估的
      cost REAL);                  -- 用那時候的價格算的，null＝沒填價格
    CREATE INDEX usage_source ON usage(source_id);
    """,
    # 7：書架的回收桶。on_shelf=0 而且有 removed_at＝書檔還留著，放滿 30 天才刪；沒有 removed_at＝書檔已經刪了
    """
    ALTER TABLE book ADD COLUMN removed_at REAL;
    """,
    # 8：一般資料夾裡的 EPUB 看過的結果（folder.py）
    """
    CREATE TABLE scan(
      path TEXT PRIMARY KEY, stamp TEXT NOT NULL,  -- 大小與修改時間，變了就重看
      info TEXT NOT NULL,          -- 書名、作者、語言，空的＝讀不出來
      book_id INTEGER);            -- 加進書架的是哪一本
    CREATE INDEX scan_book ON scan(book_id);
    """,
    # 9：原文大概是哪一級（grade.py）。key：b書號＝書架上的；其他是書庫裡的
    """
    CREATE TABLE grade(key TEXT PRIMARY KEY, stamp TEXT NOT NULL, ver INTEGER NOT NULL, score REAL);  -- score 空的＝看不出來
    """,
    # 10：使用者刪掉的改寫與翻譯，放 30 天，可以復原
    """
    CREATE TABLE rewrite_bin(
      key TEXT NOT NULL, level TEXT NOT NULL, model TEXT NOT NULL, prompt TEXT NOT NULL,
      out TEXT NOT NULL, at REAL NOT NULL, gone_at REAL NOT NULL,
      PRIMARY KEY(key, level, model, prompt));
    """,
    # 11：做好的改寫拿掉多加的引號（之後新做的存檔前就會拿掉）
    quotes.repair,
    # 12：單詞本記是哪種語言的書（英文以外的 key 前面加語言代碼，兩種語言同一個拼法才不會混在一起），解釋記是哪種母語的
    """
    ALTER TABLE word ADD COLUMN lang TEXT NOT NULL DEFAULT 'en';
    ALTER TABLE answer ADD COLUMN lang TEXT NOT NULL DEFAULT 'en';
    ALTER TABLE word ADD COLUMN native TEXT NOT NULL DEFAULT 'zh-Hant';
    """,
    # 13：人名表（names.py）。tag＝翻譯存成什麼代碼（哪種母語）；mine＝使用者自己寫的；name_change 給〔復原〕用
    """
    CREATE TABLE name(book_id INTEGER NOT NULL, name TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0, gone_at REAL, PRIMARY KEY(book_id, name));
    CREATE TABLE name_said(book_id INTEGER NOT NULL, name TEXT NOT NULL, tag TEXT NOT NULL, said TEXT NOT NULL, mine INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY(book_id, name, tag));
    CREATE TABLE name_scan(book_id INTEGER PRIMARY KEY, stamp TEXT NOT NULL);
    CREATE TABLE name_change(id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL, name TEXT NOT NULL, tag TEXT NOT NULL, said TEXT NOT NULL, mine INTEGER NOT NULL, at REAL NOT NULL, places TEXT NOT NULL);
    """,
    # 14：複習短文（story.py）。paras、words 的樣子見那裡；marks＝讀到一半時點過哪幾個字。done_at＝按了〔完成〕，gone_at＝換一篇或過時了
    """
    CREATE TABLE story(
      id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
      source TEXT NOT NULL,        -- 單字從哪裡來：due＝今天要複習的
      lang TEXT NOT NULL, native TEXT NOT NULL, level TEXT NOT NULL, genre TEXT NOT NULL,
      title TEXT NOT NULL, paras TEXT NOT NULL, words TEXT NOT NULL, marks TEXT NOT NULL DEFAULT '{}',
      model TEXT NOT NULL, prompt TEXT NOT NULL, translated INTEGER NOT NULL,
      read_at REAL, done_at REAL, gone_at REAL);
    """,
    # 15：匯入的單字表（wordlist.py）。person＝是誰的，現在只有第 1 位；zh＝使用者自己附的意思，空的＝用詞典的
    """
    CREATE TABLE wordlist(
      id INTEGER PRIMARY KEY AUTOINCREMENT, person INTEGER NOT NULL DEFAULT 1, at REAL NOT NULL,
      name TEXT NOT NULL, kind TEXT NOT NULL,   -- mine＝自己匯入的、level＝自帶的某一級
      lang TEXT NOT NULL, paused_at REAL, gone_at REAL);
    CREATE TABLE wordlist_word(
      list_id INTEGER NOT NULL REFERENCES wordlist(id) ON DELETE CASCADE,
      word_id INTEGER NOT NULL REFERENCES word(id) ON DELETE CASCADE,
      n INTEGER NOT NULL, zh TEXT NOT NULL, PRIMARY KEY(list_id, word_id));
    CREATE INDEX wordlist_word_word ON wordlist_word(word_id);
    """,
    # 16：目錄、章名那幾行以前連號碼一起送，常常錯開一格：拿掉重做
    heading.repair,
    # 17：以前加入書架時就把難度記進那本書，分不出是自動記的還是使用者選的。先改名，由 Books.layer() 跟通用設定比過再決定
    """
    INSERT OR IGNORE INTO book_state(book_id, key, value, updated_at)
      SELECT book_id, 'level_old', value, updated_at FROM book_state l WHERE key='level'
        AND NOT EXISTS(SELECT 1 FROM book_state v WHERE v.book_id=l.book_id AND v.key='view');
    DELETE FROM book_state WHERE key='level'
      AND NOT EXISTS(SELECT 1 FROM book_state v WHERE v.book_id=book_state.book_id AND v.key='view');
    """,
    # 18：分人。以前的都算第 1 個人的；舊的表一張都沒有重建，抄過去的原本那份也留著（book 的 on_shelf／added_at／read_at／removed_at、
    # book_state 除了 SHARED 以外的，之後不再讀也不再寫）
    """
    CREATE TABLE person(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,          -- 空的＝還沒取名字
      admin INTEGER NOT NULL DEFAULT 0, added_at REAL NOT NULL, gone_at REAL);
    INSERT INTO person(id,name,admin,added_at) VALUES(1,'',1,CAST(strftime('%s','now') AS REAL));
    CREATE TABLE person_book(      -- 誰的書架上有哪一本。沒有這一列＝從來沒放過
      person INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
      book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
      on_shelf INTEGER NOT NULL, added_at REAL NOT NULL, read_at REAL, removed_at REAL,
      PRIMARY KEY(person, book_id));
    CREATE INDEX person_book_book ON person_book(book_id);
    CREATE TABLE person_state(     -- 讀到哪裡、書籤、用哪個難度、要處理什麼
      person INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
      book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
      key TEXT NOT NULL, value TEXT NOT NULL, updated_at REAL NOT NULL,
      PRIMARY KEY(person, book_id, key));
    CREATE TABLE person_setting(   -- 第 2 個人以後的；第 1 個人的照舊在 settings.db
      person INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
      key TEXT NOT NULL, value TEXT NOT NULL,
      PRIMARY KEY(person, key));
    CREATE TABLE helper(           -- 來幫忙跑模型的電腦
      device_id INTEGER PRIMARY KEY REFERENCES device(id) ON DELETE CASCADE,
      share INTEGER NOT NULL DEFAULT 1,  -- 1＝給全家用、0＝只給自己
      added_at REAL NOT NULL);
    CREATE TABLE rewrite_own(      -- 自己改過提示詞、自己按〔重做〕做出來的，只給自己看
      person INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
      key TEXT NOT NULL, level TEXT NOT NULL, model TEXT NOT NULL, prompt TEXT NOT NULL,
      out TEXT NOT NULL, at REAL NOT NULL,
      PRIMARY KEY(person, key, level, model, prompt));
    INSERT INTO person_book SELECT 1, id, on_shelf, added_at, read_at, removed_at FROM book;
    INSERT INTO person_state SELECT 1, book_id, key, value, updated_at FROM book_state WHERE key<>'lang';
    ALTER TABLE device ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE word ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE story ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE source ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE usage ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE feedback ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE name_change ADD COLUMN person INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE batch ADD COLUMN helper TEXT NOT NULL DEFAULT '';  -- 哪一台做的，空的＝主機自己
    CREATE INDEX word_person ON word(person);
    """,
    # 19：外部 API 要不要給別人用、每人每月最多花多少；只給自己看的改寫刪掉也放 30 天，換成大家共用之後還能換回來
    """
    ALTER TABLE source ADD COLUMN share INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE source ADD COLUMN share_cap REAL;
    ALTER TABLE rewrite_own ADD COLUMN gone_at REAL;     -- 刪掉的
    ALTER TABLE rewrite_own ADD COLUMN shared_at REAL;   -- 換成大家共用了：rewrite 裡那一份就是它
    ALTER TABLE rewrite_bin ADD COLUMN person INTEGER;   -- 空的＝使用者刪掉的；有寫＝換成這個人的那一份時換下來的
    CREATE INDEX usage_person ON usage(source_id, person, at);
    """,
    # 20：改寫紀錄寫明是不是只給一個人看的（0＝大家共用的），別人匯出紀錄時不放
    """
    ALTER TABLE batch ADD COLUMN person INTEGER NOT NULL DEFAULT 0;
    """,
    # 21：收藏的句子。內容存收藏當時的樣子：書刪掉、改寫重做、換了翻譯都不會變
    """
    CREATE TABLE saved(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      person INTEGER NOT NULL, key TEXT NOT NULL,       -- key＝原文那一句，跟 answer 的 zh 同一個
      book_id INTEGER, title TEXT NOT NULL, chapter TEXT NOT NULL, cfi TEXT NOT NULL, lang TEXT NOT NULL,
      text TEXT NOT NULL,                               -- 原文
      level TEXT NOT NULL, shown TEXT NOT NULL,         -- 改寫與它的難度；空的＝那時還沒有改寫
      zh TEXT NOT NULL, native TEXT NOT NULL,           -- 翻譯；空的＝還沒翻，模型閒著時補
      why TEXT NOT NULL DEFAULT '',                     -- 模型說明難在哪裡；空的＝沒問過
      added_at REAL NOT NULL, removed_at REAL,
      days REAL NOT NULL DEFAULT 0, due REAL, seen INTEGER NOT NULL DEFAULT 0, known INTEGER NOT NULL DEFAULT 0,  -- 跟 review 同一套；due 空的＝還沒讀過
      UNIQUE(person, key));
    CREATE TABLE saved_log(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      saved_id INTEGER NOT NULL REFERENCES saved(id) ON DELETE CASCADE,
      at REAL NOT NULL, grade INTEGER NOT NULL, before TEXT NOT NULL);
    """,
]

SHARED = ("lang",)   # book_state 裡全家共用的：書是哪種語言（有人改了就一起變）

# 只看得到自己的：每次連線時建在暫存區，不進資料庫檔，所以別的程式照樣打得開。要改資料時寫原本的表，條件帶 person=me()
VIEWS = f"""
CREATE TEMP VIEW my_book AS SELECT b.id, b.source, b.source_key, b.calibre_id, b.title, b.author, b.info, b.file_stamp,
  COALESCE(p.on_shelf,0) AS on_shelf, COALESCE(p.added_at,b.added_at) AS added_at, p.read_at, p.removed_at
  FROM book b LEFT JOIN person_book p ON p.book_id=b.id AND p.person=me();
CREATE TEMP VIEW my_state AS SELECT book_id, key, value, updated_at FROM person_state WHERE person=me()
  UNION ALL SELECT book_id, key, value, updated_at FROM book_state WHERE key IN ({','.join(f"'{k}'" for k in SHARED)});
CREATE TEMP VIEW our_book AS SELECT b.id, b.source, b.source_key, b.calibre_id, b.title, b.author, b.info, b.file_stamp,
  max(p.on_shelf) AS on_shelf, max(p.added_at) AS added_at, max(p.read_at) AS read_at, max(p.removed_at) AS removed_at
  FROM book b JOIN person_book p ON p.book_id=b.id GROUP BY b.id;
CREATE TEMP VIEW my_word AS SELECT * FROM word WHERE person=me();
CREATE TEMP VIEW my_list AS SELECT * FROM wordlist WHERE person=me();
CREATE TEMP VIEW my_story AS SELECT * FROM story WHERE person=me();
CREATE TEMP VIEW my_saved AS SELECT * FROM saved WHERE person=me();
"""

# 設定自己一個檔，固定跟著程式；主資料庫裡的 setting 表是以前的，第一次開時抄過來（Settings.split），之後不再用
SETTING_MIGRATIONS = [
    """
    CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE about(key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- split＝舊的抄過了、program＝上次的程式資料夾
    """,
]


class TooNew(Exception):
    pass


class Database:
    def __init__(self, path, migrations=None):
        self.path, self.migrations = pathlib.Path(path), MIGRATIONS if migrations is None else migrations
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # 伺服器一個請求一條執行緒；全部共用一條連線、用鎖排隊，不會有「資料庫被鎖住」
        self._con = _connect(self.path)
        try:
            self._migrate()
            _tune(self._con)
            self._views(self._con)
        except BaseException:
            self._con.close()
            raise

    def move(self, path, commit):
        """換到別的地方。抄好、核對過才 commit()（記下新位置），再改用新的；中間任何一步失敗都還是用原本的。
        全程握著鎖，別的執行緒等一下就好，不會有東西寫進舊的那份。"""
        with self._lock:
            copy_db(self._con, path)
            new = _connect(path)
            try:
                _tune(new)
                self._views(new)
                commit()
            except BaseException:
                new.close()
                raise
            old, self._con, self.path = self._con, new, pathlib.Path(path)
        old.close()

    def copy(self, path):
        """抄一份到別處，自己照樣用原本的。"""
        with self._lock:
            copy_db(self._con, path)

    def _views(self, con):
        if self.migrations is MIGRATIONS:   # 設定那一個檔沒有這些表；測試開的舊版也沒有
            con.executescript(VIEWS)

    @property
    def version(self):
        # 這條連線一定要握著鎖才能碰，唯讀的也是：查詢中會回頭叫 me()，兩條執行緒同時用會互相等，整個程式都不動
        with self._lock:
            return self._con.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self):
        now, target = self.version, len(self.migrations)
        if now > target:
            raise TooNew(tr("資料是較新版的程式建立的（資料版本 {0}，這個程式只認得到 {1}），請用新版程式開啟。", now, target))
        if now == target:
            return
        if now > 0:
            self._backup(now)
        for i in range(now, target):
            # user_version 跟結構在同一個交易裡：中途斷電不會停在改一半的狀態
            try:
                step = self.migrations[i]
                if callable(step):  # 要看內容才知道怎麼改的
                    self._con.execute("BEGIN")
                    step(self._con)
                    self._con.execute(f"PRAGMA user_version={i + 1}")  # executescript 會先替前面的 COMMIT，不能用
                    self._con.execute("COMMIT")
                else:
                    self._con.executescript(f"BEGIN;{step};PRAGMA user_version={i + 1};COMMIT;")
            except BaseException:
                if self._con.in_transaction:
                    self._con.execute("ROLLBACK")
                raise

    def _backup(self, version):
        folder = self.path.parent / "backups"
        folder.mkdir(exist_ok=True)
        out = folder / f"{self.path.stem}_v{version}_{time.strftime('%Y%m%d-%H%M%S')}.db"
        dst = sqlite3.connect(out)
        try:
            self._con.backup(dst)
        finally:
            dst.close()
        for old in sorted(folder.glob(f"{self.path.stem}_v*.db"), key=lambda p: p.stat().st_mtime)[:-BACKUPS_KEPT]:
            old.unlink(missing_ok=True)

    def all(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self._con.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.all(sql, args)
        return rows[0] if rows else None

    def run(self, sql, args=()):
        with self._lock:
            return self._con.execute(sql, args).lastrowid

    @contextlib.contextmanager
    def tx(self):
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            self._con.execute("COMMIT")

    def close(self):
        with self._lock:
            self._con.close()


def _connect(path):
    con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.create_function("me", 0, who.me)
    return con


def _tune(con):
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")


def _count(con):
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return con.execute("PRAGMA user_version").fetchone()[0], {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}


def copy_db(con, path):
    """把開著的資料庫抄成一個檔。不能直接複製檔案：最近寫的還在 -wal 裡。打得開、每張表筆數都一樣才換上名字。"""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    dst = sqlite3.connect(part)
    try:
        con.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok" or _count(dst) != _count(con):
            raise sqlite3.DatabaseError(tr("抄過去的資料庫跟原本的不一樣，那個磁碟可能有問題"))
    finally:
        dst.close()
    with open(part, "r+b") as f:
        os.fsync(f.fileno())
    for tail in ("-wal", "-shm"):  # 以前留下的，跟新的檔對不上
        path.with_name(path.name + tail).unlink(missing_ok=True)
    os.replace(part, path)


def dumps(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
