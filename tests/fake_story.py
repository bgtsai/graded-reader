"""假的模型寫複習短文：把要用的字一句放一個，前後加上夠長的句子。兩個假模型（本機、外部 API）共用。"""
import re

FILL = "Nobody in the small town wanted to open the green door at the end of the street."


def story(user, drop=(), bare=False, forms=None, short=False):
    """drop＝漏寫哪幾個字；bare＝沒有標 **；forms＝{字: 換成的寫法}；short＝寫得太短。"""
    words = re.findall(r"^\d+\. (.+?)(?: = .*| \(as in: .*)?$", user.split("Words to use:\n", 1)[1], re.M)
    kind = re.search(r"Kind of piece: (.*)", user)[1]
    out = []
    for n, w in enumerate(words, 1):
        if w in drop:
            continue
        t = (forms or {}).get(w, w)
        out.append(f"On night {n} she wrote {t if bare else f'**{t}**'} on the wall.")
    if short:
        return "A Title\n\n" + out[0]
    half = -(-len(out) // 2)
    return f"**Test text: The Green Door {len(user)}**\n\n{FILL} {' '.join(out[:half])}\n\n{FILL} {' '.join(out[half:])}\n\n“Is it {kind.split()[-1]}?” she asked. {FILL}"
