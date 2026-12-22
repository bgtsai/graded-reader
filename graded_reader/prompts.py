"""改寫提示詞。改了任何一個字，版本會自己跟著變（內容的雜湊），不用記得加號碼。"""
import hashlib

from .segment import normal
from .settings import ZH

SYSTEM = (
    "You rewrite passages of English fiction into easier English for learners at CEFR level {LV}.\n"
    "Keep every event, character, detail, the order of events, cause and effect, and the tone. "
    "Do not summarize. Do not add or remove story content. Keep names of people and places unchanged. "
    "Replace old-fashioned words and phrasing with natural modern English. Keep dialogue inside quotation marks.\n"
    "Keep every concrete detail: numbers, objects, vehicles, animals, colors, places, times and who does what. You may say a detail in simpler words, but never drop it.\n"
    "Level rules: {RULES}\n"
    "Output format: the source sentences are numbered like [1], [2]. For every source sentence, output one line that starts "
    "with the same number in brackets, followed by its rewrite (one or more sentences). Output every number, in order, and nothing else.")

# A2～B2 跟 model-test/model_test.ps1 測過的一字不差；C1 是照同一個寫法加的，還沒在使用者的電腦測過
LEVELS = {
    "A2": "Use only very common words (about the 2,000 most common English words). Average sentence length 8-10 words; split any sentence longer than about 18 words. Use mostly simple sentences; avoid relative clauses and passive voice.",
    "B1": "Use common words (about the 3,500 most common English words). Average sentence length 12-14 words; split any sentence longer than about 25 words. At most one level of subordinate clause per sentence.",
    "B2": "Use everyday vocabulary (about the 5,000 most common English words), like a typical modern novel. Average sentence length 15-18 words; split any sentence longer than about 35 words.",
    "C1": "Use the full vocabulary of a modern literary novel (about the 10,000 most common English words), but replace archaic, dialect or very rare words. Average sentence length 18-22 words; split any sentence longer than about 45 words. Keep figurative language and irony.",
}
# 中文對照：從原文翻，一句對一句。人名地名留英文，跟整句卡片一樣，左右才對得起來
CHINESE = (
    "You translate passages of English fiction into Traditional Chinese as written in Taiwan (臺灣繁體中文), never Simplified Chinese.\n"
    "Translate the full meaning, tone and every detail into natural, fluent Chinese, like a published novel. Do not summarize, explain or add anything. "
    "Keep names of people and places in English. Put dialogue inside 「」.\n"
    "Output format: the source sentences are numbered like [1], [2]. For every source sentence, output one line that starts "
    "with the same number in brackets, followed by its translation. Never merge or split sentences across numbers. Output every number, in order, and nothing else.")
CONTEXT_WORDS = 80


def system(level):
    if level == ZH:
        return CHINESE
    return SYSTEM.replace("{LV}", level).replace("{RULES}", LEVELS[level])


def version(level):
    return hashlib.sha256(system(level).encode()).hexdigest()[:10]


def tail(text, count=CONTEXT_WORDS):
    """前文只取最後一小段。"""
    parts = normal(text).split(" ")
    return ("… " if len(parts) > count else "") + " ".join(parts[-count:])


def messages(level, sentences, context=""):
    verb = "translate" if level == ZH else "rewrite"
    body = f"{verb.capitalize()} these sentences:\n" + "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences, 1))
    if context:
        body = f"Context (for reference only, do not {verb}):\n{context}\n\n{body}"
    return [{"role": "system", "content": system(level)}, {"role": "user", "content": body}]


# ---- 查字、整句翻譯 ----
READER = "You help a reader in Taiwan who is reading English fiction. Always answer in Traditional Chinese as written in Taiwan (臺灣繁體中文), never in Simplified Chinese."
SENSE = (" You are given a sentence and a word or phrase from it. Give the meaning that the word has in this sentence, as short as a dictionary entry (at most 15 Chinese characters)."
         " Output only the meaning: no English, no pinyin, no explanation, no quotation marks.")
SIMPLER = (" You are also given a simpler version of the same sentence. After the meaning, output a second line: the word or words in the simpler version that replace the given word,"
           " copied exactly, or - if nothing replaces it.")
TRANSLATE = " Translate the given sentence into natural Chinese. Keep names of people and places in English. Output only the translation."


def ask_version():
    return hashlib.sha256((READER + SENSE + SIMPLER + TRANSLATE).encode()).hexdigest()[:10]


def sense(word, sentence, simpler=""):
    body = f"Sentence: {sentence}\n" + (f"Simpler version: {simpler}\n" if simpler else "") + f"Word: {word}"
    return [{"role": "system", "content": READER + SENSE + (SIMPLER if simpler else "")}, {"role": "user", "content": body}]


def translate(text, before=""):
    context = f"Context (for reference only, do not translate):\n{tail(before)}\n\n" if before.strip() else ""
    return [{"role": "system", "content": READER + TRANSLATE}, {"role": "user", "content": f"{context}Sentence: {text}"}]


# 暖機要超過 512 token：llama.cpp 一次最多處理 512 token，超過的那條路要另外編譯顯示卡程式，
# 沒走過的話第一個正式請求要等兩分鐘
WARM_UP = [{"role": "system", "content": system("B1")},
           {"role": "user", "content": "Rewrite these sentences:\n" + "\n".join(f"[{i}] The old man walked slowly along the river and looked at the grey water for a long time." for i in range(1, 31))}]
