"""提示詞。每一種（四個難度、中文、查字、整句）分成兩段：TEXT 使用者可以改，LOCKED 固定接在後面——
程式靠它把模型的回答對回每一句，改了就讀不懂了。版本＝整段內容的雜湊，改了任何一個字會自己跟著變。"""
import hashlib

from .segment import normal
from .settings import LEVELS, ZH

SENSE, SENTENCE = "SENSE", "SENTENCE"   # 查字、整句翻譯
KINDS = [*LEVELS, ZH, SENSE, SENTENCE]
TEXT_MAX = 3000  # 模型一次最多看 8192 token，要留給原文和回答
CONTEXT_WORDS = 80

_REWRITE = (
    "You rewrite passages of English fiction into easier English for learners at CEFR level {LV}.\n"
    "Keep every event, character, detail, the order of events, cause and effect, and the tone. "
    "Do not summarize. Do not add or remove story content. Keep names of people and places unchanged. "
    "Replace old-fashioned words and phrasing with natural modern English. Keep dialogue inside quotation marks.\n"
    "Keep every concrete detail: numbers, objects, vehicles, animals, colors, places, times and who does what. You may say a detail in simpler words, but never drop it.\n"
    "Level rules: {RULES}")

# A2～B2 跟 model-test/model_test.ps1 測過的一字不差；C1 是照同一個寫法加的，還沒在使用者的電腦測過
_RULES = {
    "A2": "Use only very common words (about the 2,000 most common English words). Average sentence length 8-10 words; split any sentence longer than about 18 words. Use mostly simple sentences; avoid relative clauses and passive voice.",
    "B1": "Use common words (about the 3,500 most common English words). Average sentence length 12-14 words; split any sentence longer than about 25 words. At most one level of subordinate clause per sentence.",
    "B2": "Use everyday vocabulary (about the 5,000 most common English words), like a typical modern novel. Average sentence length 15-18 words; split any sentence longer than about 35 words.",
    "C1": "Use the full vocabulary of a modern literary novel (about the 10,000 most common English words), but replace archaic, dialect or very rare words. Average sentence length 18-22 words; split any sentence longer than about 45 words. Keep figurative language and irony.",
}
_READER = "You help a reader in Taiwan who is reading English fiction. Always answer in Traditional Chinese as written in Taiwan (臺灣繁體中文), never in Simplified Chinese."
TEXT = {
    **{lv: _REWRITE.replace("{LV}", lv).replace("{RULES}", _RULES[lv]) for lv in LEVELS},
    # 中文對照：從原文翻，一句對一句。人名地名留英文，跟整句卡片一樣，左右才對得起來
    ZH: ("You translate passages of English fiction into Traditional Chinese as written in Taiwan (臺灣繁體中文), never Simplified Chinese.\n"
         "Translate the full meaning, tone and every detail into natural, fluent Chinese, like a published novel. Do not summarize, explain or add anything. "
         "Keep names of people and places in English. Put dialogue inside 「」."),
    SENSE: _READER + " You are given a sentence and a word or phrase from it. Give the meaning that the word has in this sentence, as short as a dictionary entry (at most 15 Chinese characters).",
    SENTENCE: _READER + " Translate the given sentence into natural Chinese. Keep names of people and places in English.",
}
_LINES = ("\nOutput format: the source sentences are numbered like [1], [2]. For every source sentence, output one line that starts "
          "with the same number in brackets, followed by its {WHAT}. {MORE}Output every number, in order, and nothing else.")
LOCKED = {
    **dict.fromkeys(LEVELS, _LINES.replace("{WHAT}", "rewrite (one or more sentences)").replace("{MORE}", "")),
    ZH: _LINES.replace("{WHAT}", "translation").replace("{MORE}", "Never merge or split sentences across numbers. "),
    SENSE: " Output only the meaning: no English, no pinyin, no explanation, no quotation marks.",
    SENTENCE: " Output only the translation.",
}
# 查字時手上有同一句的改寫才加
SIMPLER = (" You are also given a simpler version of the same sentence. After the meaning, output a second line: the word or words in the simpler version that replace the given word,"
           " copied exactly, or - if nothing replaces it.")


class BadPrompt(ValueError):
    pass


class Prompts:
    """使用者改過的存在設定 prompts：{種類: {"text": 改過的內容, "only": 版本}}。
    only＝按了〔重做〕：只有這個版本做的才算做好，舊的照樣顯示到新的出來為止。沒有 only＝哪一版做的都算。"""
    def __init__(self, settings):
        self.settings = settings

    def _mine(self, kind):
        v = self.settings.get("prompts").get(kind)
        return v if isinstance(v, dict) else {}

    def text(self, kind):
        t = self._mine(kind).get("text")
        return t if isinstance(t, str) and t else TEXT[kind]

    def system(self, kind, text=None):
        return (self.text(kind) if text is None else text) + LOCKED[kind]

    def version(self, kind, text=None):
        return version_of(self.system(kind, text))

    def only(self, kind):
        """要重做時，算數的版本。原本的提示詞換了新版時，以前按的〔重做〕就不算了，不然永遠做不完。"""
        v = self._mine(kind).get("only")
        return v if v and v == self.version(kind) else None

    def check(self, kind, text):
        if kind not in KINDS or not isinstance(text, str):
            raise BadPrompt("提示詞的種類或內容不對")
        text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
        if not text:
            raise BadPrompt("提示詞是空的。要用原本的就按〔還原〕。")
        if len(text) > TEXT_MAX:
            raise BadPrompt(f"太長了，最多 {TEXT_MAX} 個字，現在 {len(text)} 個。")
        return text

    def save(self, kind, text, redo):
        mine = {k: v for k, v in self.settings.get("prompts").items() if k != kind}
        new = ({} if text == TEXT[kind] else {"text": text}) | ({"only": self.version(kind, text)} if redo else {})
        self.settings.update({"prompts": {**mine, **({kind: new} if new else {})}})

    def public(self):
        return {k: {"text": self.text(k), "default": TEXT[k], "locked": LOCKED[k].strip()} for k in KINDS}


def version_of(system):
    return hashlib.sha256(system.encode()).hexdigest()[:10]


def tail(text, count=CONTEXT_WORDS):
    """前文只取最後一小段。"""
    parts = normal(text).split(" ")
    return ("… " if len(parts) > count else "") + " ".join(parts[-count:])


def messages(level, sentences, context="", system=None):
    """system 沒給＝原本的提示詞。"""
    verb = "translate" if level == ZH else "rewrite"
    body = f"{verb.capitalize()} these sentences:\n" + "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences, 1))
    if context:
        body = f"Context (for reference only, do not {verb}):\n{context}\n\n{body}"
    return [{"role": "system", "content": system or TEXT[level] + LOCKED[level]}, {"role": "user", "content": body}]


def sense(system, word, sentence, simpler=""):
    body = f"Sentence: {sentence}\n" + (f"Simpler version: {simpler}\n" if simpler else "") + f"Word: {word}"
    return [{"role": "system", "content": system + (SIMPLER if simpler else "")}, {"role": "user", "content": body}]


def translate(system, text, before=""):
    context = f"Context (for reference only, do not translate):\n{tail(before)}\n\n" if before.strip() else ""
    return [{"role": "system", "content": system}, {"role": "user", "content": f"{context}Sentence: {text}"}]


# 暖機要超過 512 token：llama.cpp 一次最多處理 512 token，超過的那條路要另外編譯顯示卡程式，
# 沒走過的話第一個正式請求要等兩分鐘
WARM_UP = messages("B1", ["The old man walked slowly along the river and looked at the grey water for a long time."] * 30)
