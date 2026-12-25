"""現成的分級單字（levels/<語言>/*.csv）：英文是 CEFR-J 1.5（A1～B2）與 Octanove（C1、C2），原檔照放，出處與授權見 THIRD_PARTY.md。"""
import csv
import functools

from .paths import resource_dir


@functools.lru_cache
def read(lang):
    """{級數: [單字]}，由淺到深；沒有那種語言的是空的。同一個字當名詞、動詞分在兩級的，算比較淺的那一級。"""
    first = {}
    for f in sorted((resource_dir() / "levels" / lang).glob("*.csv")) if lang.isalnum() else ():
        with f.open(encoding="utf-8-sig", newline="") as rows:
            for r in csv.DictReader(rows):
                word = r["headword"].split("/")[0].strip()      # color/colour：同一個字的兩種拼法
                if word and "." not in word:                   # a.m.：詞典會查成別的字
                    first[word] = min(first.get(word, "Z"), r["CEFR"])
    out = {level: [] for level in sorted(set(first.values()))}
    for word, level in first.items():
        out[level].append(word)
    return out
