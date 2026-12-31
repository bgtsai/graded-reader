"""提示詞。每一種（各級改寫、翻譯、查字、整句）分成兩段：前一段來自語言包、使用者可以改；後一段固定接在後面——
程式靠它把模型的回答對回每一句，改了就讀不懂了。版本＝整段內容的雜湊，改了任何一個字會自己跟著變。"""
import hashlib
import time

from . import who
from .mix import system as mix_system
from .packs import PAIR, TEXT_MAX, aim, mixed, translated
from .segment import normal
from .text import tr

SENSE, SENTENCE = "SENSE", "SENTENCE"   # 查字、整句翻譯
STORY = "STORY"                         # 複習短文（story.py）；原本的寫在這裡，不在語言包裡
WHY = "WHY"                             # 收藏的句子難在哪裡（sentences.py）；跟短文一樣寫在這裡
CONTEXT_WORDS = 80
_LINES = ("\nOutput format: the source sentences are numbered like [1], [2]. For every source sentence, output one line that starts "
          "with the same number in brackets, followed by its {WHAT}. {MORE}Output every number, in order, and nothing else.")
REWRITE_LINES = _LINES.replace("{WHAT}", "rewrite (one or more sentences)").replace("{MORE}", "")
TRANSLATE_LINES = _LINES.replace("{WHAT}", "translation").replace("{MORE}", "Never merge or split sentences across numbers. ")
# 查字時手上有同一句的改寫才加
SIMPLER = (" You are also given a simpler version of the same sentence. After the meaning, output a second line: the word or words in the simpler version that replace the given word,"
           " copied exactly, or - if nothing replaces it.")


STORY_TEXT = """You write short, gripping fragments in {BOOK} that help language learners review words they have met in books.
Write one fragment, like a page torn out of a longer book that the reader will never find. It has no beginning and no ending: start in the middle of something already happening, do not explain who the people are or what came before, and break off while it is still going on. A factual piece is the same: start straight at the surprising thing.
Two things matter most. The fragment must hold together on its own: one place, one moment, one thing going on, every sentence following from the one before. And it must be hard to stop reading: open with something strange, tense or unexpected, use concrete details instead of general statements, keep one question open, and make the last line pull the reader towards the page that is missing. No moral, no summary, no explanation of the words.
Use every word on the list at least once, with exactly the meaning given for it. You may change its form (tense, plural and so on). Put each word where the rest of the sentence helps the reader guess its meaning, and spread the words over the whole piece; never line them up in one sentence. The example sentences only show the meaning: do not copy them.
Some words may not belong in this kind of piece. Do not leave them out and do not bend the scene around them: bring them in from the side, as part of the title of a book someone is holding, a nickname, a story heard in childhood, a sign on a wall or a comparison. In a factual piece use a comparison or an everyday example.
Apart from the listed words, use only words and grammar that suit the reader's level."""
STORY_LINES = ("\nOutput format: the first line is Kind: and the name of the kind of piece you wrote. The second line is a short title. Then an empty line, then the piece, with an empty line between paragraphs. "
               "Put ** before and after every word from the list wherever you use it, like **this**. Output nothing else.")
WHY_TEXT = """You help a reader whose native language is {NATIVE} and who is learning {BOOK}. They know every word in a sentence from a novel but cannot make sense of the whole.
Say what makes this sentence hard, in two to four short points. Explain how it is built: what the real subject and verb are, what a pronoun points to, what was moved or left out, which part to read first. Explain any words used in a sense the reader would not expect. Quote the {BOOK} words you are talking about.
Only say what you are sure of. A simpler version or a translation may be given: use it to check the meaning, and do not repeat it. Do not translate the whole sentence, and say nothing about the book or its author."""
WHY_LINES = "\nOutput format: one point per line, each line starting with \"- \". Write everything in {NATIVE}, except the {BOOK} words you quote. Output nothing else."


class BadPrompt(ValueError):
    pass


def kinds(pair):
    return [*pair.work, SENSE, SENTENCE, STORY, WHY]


def default(kind, pair):
    """語言包寫的那一段。"""
    if mixed(kind):
        return mix_system(kind, pair)
    if kind in pair.book.prompts:
        return pair.book.prompts[kind]
    if kind == STORY:
        return STORY_TEXT.replace("{BOOK}", pair.book.name)
    if kind == WHY:
        return WHY_TEXT.replace("{BOOK}", pair.book.name).replace("{NATIVE}", pair.native.name)
    if translated(kind):
        return pair.to(kind).native.prompts["translate"].replace("{BOOK}", pair.book.name) + pair.rules(kind)
    return pair.native.prompts[{SENSE: "sense", SENTENCE: "sentence"}[kind]].replace("{BOOK}", pair.book.name)


def locked(kind, pair):
    if mixed(kind):
        return ""
    if kind in pair.book.prompts:
        return REWRITE_LINES
    if translated(kind):
        return TRANSLATE_LINES
    if kind == STORY:
        return STORY_LINES
    if kind == WHY:
        return WHY_LINES.replace("{BOOK}", pair.book.name).replace("{NATIVE}", pair.native.name)
    only = pair.native.only["sense" if kind == SENSE else "sentence"]
    if pair.same:   # 書就是母語寫的：用同一種語言解釋，不能說「不准寫那種語言」
        only = only.replace("no {BOOK}, ", "")
    return " " + only.replace("{BOOK}", pair.book.name)


class Prompts:
    """使用者改過的存在設定 prompts（全家的，只有主人能改）與 prompts_mine（只有自己用的）：{哪一格: {"text": 改過的內容, "only": 版本, "at": 什麼時候說要重做的}}，哪一格＝Pair.slot()。
    查的順序：自己的 → 全家的 → 語言包的。whose＝照誰的：0 全家的、編號是那個人的、沒寫是現在這個人。
    改過的只用在那一種語言的書：使用者看到、改到的是已經填好書的語言的整段，拿去做別種書會寫錯語言。
    only＝按了〔重做〕：只有這個版本做的才算做好，舊的照樣顯示到新的出來為止。沒有 only＝哪一版做的都算。"""
    def __init__(self, settings):
        self.settings = settings
        old = settings.get("prompts")
        if any("/" not in k for k in old):  # 以前只有英文書和繁體中文
            settings.update({"prompts": {k if "/" in k else PAIR.slot(k): v for k, v in old.items()}})

    def _all(self, whose):
        if not whose:
            return self.settings.get("prompts")
        with who.acting(whose):
            return self.settings.get("prompts_mine")

    def _entry(self, kind, pair, whose):
        v = self._all(whose).get(pair.slot(kind))
        return v if isinstance(v, dict) else {}

    def text(self, kind, pair, whose=None):
        for x in dict.fromkeys((who.me() if whose is None else whose, 0)):
            t = self._entry(kind, pair, x).get("text")
            if isinstance(t, str) and t:
                return t + (pair.rules(kind) if translated(kind) else "")
        return default(kind, pair)

    def system(self, kind, pair, text=None, whose=None):
        return (self.text(kind, pair, whose) if text is None else text) + locked(kind, pair)

    def version(self, kind, pair, text=None, whose=None):
        return version_of(self.system(kind, pair, text, whose))

    def _only(self, kind, pair, whose):
        """要重做時，算數的版本。原本的提示詞換了新版時，以前按的〔重做〕就不算了，不然永遠做不完。"""
        v, (tag, level) = self._entry(kind, pair, whose).get("only"), aim(kind)
        if level:   # 各級共用一格，記的是難度自動的版本：那一份要重做，指定難度的也要
            return self.version(kind, pair, whose=whose) if v and v == self.version(tag, pair, whose=whose) else None
        return v if v and v == self.version(kind, pair, whose=whose) else None

    def apart(self, kind, pair, person):
        """這個人有沒有自己的規矩：(有自己的內容, 自己說要重做的版本)。都沒有就照全家的。"""
        return bool(self._entry(kind, pair, person).get("text")), self._only(kind, pair, person)

    def only(self, kind, pair, whose=None):
        """這個人的（沒有自己的就照全家的）哪個版本才算做好；None＝都算。"""
        person = who.me() if whose is None else whose
        return self._only(kind, pair, person if person and any(self.apart(kind, pair, person)) else 0)

    def since(self, kind, pair):
        """全家的是什麼時候說要重做的。"""
        return self._entry(kind, pair, 0).get("at") or 0

    def check(self, kind, pair, text):
        if kind not in kinds(pair) and not (translated(kind) and not mixed(kind) and not aim(kind)[1] and pair.can(kind)) or not isinstance(text, str):
            raise BadPrompt(tr("提示詞的種類或內容不對"))
        text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
        if not text:
            raise BadPrompt(tr("提示詞是空的。要用原本的就按〔還原〕。"))
        if len(text) > TEXT_MAX:
            raise BadPrompt(tr("太長了，最多 {0} 個字，現在 {1} 個。", TEXT_MAX, len(text)))
        return text

    def save(self, kind, pair, text, redo, whose=None):
        """whose 沒寫：主人改的是全家的，其他人改的是自己的。改全家的時候，主人自己那一份讓開，不然他自己看不到。"""
        if whose is None:
            whose = 0 if who.me() == who.FIRST else who.me()
        base = self.text(kind, pair, 0) if whose else default(kind, pair)
        self._put(kind, pair, whose, ({} if text == base else {"text": text}) | ({"only": self.version(kind, pair, text), "at": time.time()} if redo else {}))
        if not whose:
            self._put(kind, pair, who.FIRST, {})

    def _put(self, kind, pair, whose, new):
        slot, old = pair.slot(kind), self._all(whose)
        all_ = {**{k: v for k, v in old.items() if k != slot}, **({slot: new} if new else {})}
        if all_ == old:
            return
        with who.acting(whose or who.FIRST):
            self.settings.update({"prompts_mine" if whose else "prompts": all_})

    def public(self, pair, whose=None, others=()):
        """default＝按〔還原〕填回去的：改自己的是全家的那一份，改全家的是語言包的。mine＝現在用的是自己的。others＝還可以翻成的別種語言。"""
        me = who.me() if whose is None else whose
        out = {}
        for k in [*pair.work, *others, *kinds(pair)[len(pair.work):]]:
            mine = bool(self._entry(k, pair, me).get("text"))
            out[k] = {"text": self.text(k, pair, me), "default": self.text(k, pair, 0) if mine or me != who.FIRST else default(k, pair), "locked": locked(k, pair).strip(), "mine": mine}
        return out


def version_of(system):
    return hashlib.sha256(system.encode()).hexdigest()[:10]


def tail(text, count=CONTEXT_WORDS):
    """前文只取最後一小段。"""
    parts = normal(text).split(" ")
    return ("… " if len(parts) > count else "") + " ".join(parts[-count:])


def messages(level, sentences, pair, context="", system=None, names="", ask=""):
    """system 沒給＝原本的提示詞。names＝用得到的人名怎麼寫、ask＝請它多寫一行回報（names.py）；放在這裡，提示詞的版本才不會變。"""
    verb = "translate" if translated(level) else "rewrite"
    # 長句拆成幾句時跑到下一個號碼，後面整串都錯行。寫在這裡，提示詞的版本才不會變
    body = f"{verb.capitalize()} these sentences:\n" + "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences, 1)) + "\n\nIf one sentence becomes two or more, keep them all on one line after its own number." + ask
    if names:
        body = f"{names}\n\n{body}"
    if translated(level) and pair.book.hints:
        body = f"{pair.book.hints}\n\n{body}"
    if context:
        body = f"Context (for reference only, do not {verb}):\n{context}\n\n{body}"
    return [{"role": "system", "content": system or default(level, pair) + locked(level, pair)}, {"role": "user", "content": body}]


def sense(system, word, sentence, simpler="", same=False):
    """same＝書就是母語寫的：意思要用更簡單的話說，不能把那個字再寫一次。"""
    body = ("The word is in the same language as your answer: explain it in other, simpler words and never just repeat it.\n\n" if same else "")\
        + f"Sentence: {sentence}\n" + (f"Simpler version: {simpler}\n" if simpler else "") + f"Word: {word}"
    return [{"role": "system", "content": system + (SIMPLER if simpler else "")}, {"role": "user", "content": body}]


def translate(system, text, before="", names="", hints=""):
    context = f"Context (for reference only, do not translate):\n{tail(before)}\n\n" if before.strip() else ""
    return [{"role": "system", "content": system}, {"role": "user", "content": f"{context}{hints + chr(10) * 2 if hints else ''}{names + chr(10) * 2 if names else ''}Sentence: {text}"}]


# 暖機要超過 512 token：llama.cpp 一次最多處理 512 token，超過的那條路要另外編譯顯示卡程式，
# 沒走過的話第一個正式請求要等兩分鐘
WARM_UP = messages("B1", ["The old man walked slowly along the river and looked at the grey water for a long time."] * 30, PAIR)


def why(system, text, shown="", zh=""):
    """收藏的句子難在哪裡。"""
    more = "".join(f"\n{name}: {v}" for name, v in (("Simpler version", shown), ("Translation", zh)) if v)
    return [{"role": "system", "content": system}, {"role": "user", "content": f"Sentence: {text}{more}"}]
