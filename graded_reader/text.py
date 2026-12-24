"""小程式說的話。程式裡照樣寫繁體中文，外面包 tr()：tr("做好 {0}%", p)。母語是別的語言時，換成那個語言包 ui.json 裡同一句對到的。
頁面的是 ui/text.js，兩邊用同一份 ui.json。掃描與檢查：build/make_strings.py、tests/check_strings.py。
紀錄檔、當機記錄、印在主控台的不包：那些是拿來查問題的，每種語言都要一樣。"""
import re

_words = {}
SLOT = re.compile(r"\{(\d+)(?:\|([^{}|]*)\|([^{}|]*))?\}")   # {0}＝第幾個值；{0|字|字們}＝那個值是 1 用前面的，不印數字


def use(words):
    """換一種語言。整個行程只有一種，跟著設定 native。"""
    global _words
    _words = words


def tr(key, *args):
    """key 裡有 {path} 這種有名字的，由呼叫的人再 .format()。"""
    to = _words.get(key, key)
    return SLOT.sub(lambda m: str(args[int(m[1])]) if m[2] is None else m[2] if str(args[int(m[1])]) == "1" else m[3], to) if args else to


def mark(key):
    """寫在最外層的常數：那時候還不知道是哪種語言，先標記，用的時候再 tr(常數)。"""
    return key
