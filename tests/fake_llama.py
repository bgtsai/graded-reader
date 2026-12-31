#!/usr/bin/env python3
"""假的 llama-server：參數、網址、串流格式跟 b13418 一樣（2026-12-23 對照真的跑過）。
行為由環境變數 FAKE_CTL 指到的 JSON 控制，測試中途可以改；收到的請求記在旁邊的 .log。"""
import http.server
import json
import os
import re
import sys
import threading
import time

from fake_story import story

CTL = os.environ["FAKE_CTL"]


def ctl():
    try:
        with open(CTL, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:  # 剛好讀到寫一半
        time.sleep(0.02)
        return ctl()


def log(**d):
    with open(CTL + ".log", "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.time(), **d}, ensure_ascii=False) + "\n")


if "--version" in sys.argv:
    sys.exit("version: 1.2.0-dev (build 13418, commit fake)")
if "--list-devices" in sys.argv:
    print("Available devices:\n  Vulkan0: Intel(R) HD Graphics (1 MiB)\n  Vulkan1: NVIDIA GeForce GTX 1080 Ti (11264 MiB, %d MiB free)" % ctl().get("free", 10000))
    sys.exit()
arg = {a: b for a, b in zip(sys.argv, sys.argv[1:]) if a.startswith("-")}
log(start=sys.argv[1:], pid=os.getpid())
c = ctl()
if c.get("say"):
    print(c["say"], flush=True)
if c.get("die_at_start"):
    sys.exit(1)
READY = time.time() + c.get("load_s", 0.1)
dropped = {}
warm = [False]


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, d):
        raw = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        ok = time.time() > READY
        self.send(200 if ok else 503, {"status": "ok"} if ok else {"error": {"message": "Loading model"}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer " + os.environ["LLAMA_API_KEY"]:
            return self.send(401, {"error": {"message": "Invalid API Key"}})
        c = ctl()
        user = body["messages"][-1]["content"]
        system = body["messages"][0]["content"]
        level = re.search(r"CEFR level (\w\w)", system) or ["", "??"]  # 改過的提示詞裡可能沒寫
        mark = "".join(re.findall(r"MARK\d+", system))  # 測試改提示詞時放記號，看得出是哪一份做的
        chinese = "Translate these sentences:" in user
        sents = re.findall(r"^\[(\d+)\] (.*)$", re.split("(?:Rewrite|Translate) these sentences:\n", user)[-1], re.M) if chinese or "Rewrite these" in user else []
        picking = "Find words to replace in these sentences:" in user   # 練單字：ctl 的 mix＝{句子裡的詞: 換成的字}
        if picking:
            sents = re.findall(r"^\[(\d+)\] (.*)$", user.split("Find words to replace in these sentences:\n")[-1], re.M)
        given = dict(re.findall(r"^(.+?) = (.+)$", user.split("Names in these sentences", 1)[1].split("\n\n")[0], re.M)) if "Names in these sentences" in user else {}
        asked = "add one more line that starts with [0]" in user
        first = not warm[0]
        warm[0] = True
        log(request=[s for _, s in sents], check=user.partition("Check before you answer:\n")[2], mark=mark, picking=picking and user, level="ZH" if chinese else level[1] if level[0] or sents else None, names=given, asked=asked, context=re.split("\n\n(?:Rewrite|Translate|Names in) these", user)[0] if user.startswith("Context") else "",
            user=user if not sents else "", size=len(json.dumps(body["messages"])), body={k: v for k, v in body.items() if k != "messages"}, warm=first)
        if not first and any(x in s for x in c.get("fail_on", []) for _, s in sents):
            return self.send(500, {"error": {"message": "bad input"}})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if not first and c.get("hang"):
            time.sleep(60)
        if first and c.get("crash_warm"):
            os._exit(3)
        if not first and c.get("say_later"):
            print(c["say_later"], flush=True)
            time.sleep(60)
        if not first and c.get("crash"):
            os._exit(3)
        n = 0

        def out(text):
            nonlocal n
            for i in range(0, len(text), 7):  # 故意切在奇怪的地方，號碼會被切成兩半
                d = {"choices": [{"finish_reason": None, "index": 0, "delta": {"content": text[i:i + 7]}}]}
                self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
                self.wfile.flush()
                n += 1
        try:
            if not sents:
                time.sleep(c.get("ask_s", 0.05))
                system = body["messages"][0]["content"]
                if "Words to use:\n" in user:
                    if c.get("story_s"):
                        for _ in range(20):  # 慢慢寫，中途才看得到被中斷
                            time.sleep(c["story_s"] / 20)
                            out(" ")
                    out(story(user, **c.get("story", {})))
                elif "Give the meaning" in system and "meaning" in c:
                    out("\n".join(c["meaning"]))
                elif "Give the meaning" in system:  # 查字：故意混進簡體字
                    out(mark + "这个的意思" + user.rsplit("Word: ", 1)[1])
                    if "simpler version" in system:
                        out("\n" + c.get("simple", "-"))
                elif "Say what makes this sentence hard" in system:  # 收藏的句子難在哪裡：混進簡體字、項目符號
                    out(mark + "- 主语先读\n\n- 說明" + user[:20])
                elif "Translate the given" in system:
                    out(mark + "这句的中文" + user.rsplit("Sentence: ", 1)[1][:30])
                else:
                    out("ANSWER " + user[-20:])
            for num, s in sents:
                if not first:
                    time.sleep(c.get("delay", 0.01))
                k = next((x for x in c.get("drop", {}) if x in s), None)
                if k and dropped.get((k, chinese or level[1]), 0) < c["drop"][k]:
                    dropped[(k, chinese or level[1])] = dropped.get((k, chinese or level[1]), 0) + 1
                    continue
                if picking:
                    out(f"[{num}] " + ("; ".join(f"{a} = {b}" for a, b in c.get("mix", {}).items() if a in s) or "-") + "\n")
                    continue
                if s in c.get("again", {}) and "Check before you answer" in user:  # 被當成漏了、重送的那一次
                    out(f"[{num}] {c['again'][s]}\n")
                    continue
                if s in c.get("script", {}):  # README 的截圖：事先寫好的 [改寫, 中文]
                    out(f"[{num}] {c['script'][s][chinese]}\n")
                    continue
                if c.get("wrap"):  # 跟真的模型一樣：說話的中間也每一句都包起來
                    out(f"[{num}] " + (f"「第{num}句。」" if chinese else f'"{s.strip("“”")}"') + "\n")
                    continue
                if chinese and "calls" in c:  # 測人名：calls＝這個模型自己會怎麼叫；deaf＝給了譯名也不照寫（空的字＝整個漏掉）
                    deaf = {who: t for who, t in c.get("deaf", {}).items() if who in given and not (c.get("once") and dropped.get((who, s, t)))}
                    if c.get("mute") and any(dropped.get((who, s, t)) for who, t in c["deaf"].items()):  # 重送時整句漏掉
                        continue
                    say = {**c["calls"], **given, **deaf}
                    if c.get("once"):
                        dropped.update({(who, s, t): 1 for who, t in deaf.items()})
                    out(f"[{num}] 第{num}句：" + "、".join(say[who] for who in say if re.search(rf"\b{who}\b", s)) + "來了。\n")
                    continue
                if chinese:  # 故意混進簡體字；長短跟著原文，最後留一個英文名字
                    out(f"[{num}] {mark}这是第{num}句，{'中文字' * (len(s.split()) // 2)}{s.split()[0]}。\n")
                    continue
                if c.get("shrink"):  # 長短跟原文不同，排版才會真的變
                    s = " ".join(s.split()[:3 + int(num) * 5 % 17])
                out(f"[{num}] {level[1]}{mark}~{s}\n")
            if asked and sents and "calls" in c:
                out(c.get("tail", "[0] ") + "; ".join(f"{who} = {t}" for who, t in {**c["calls"], **c.get("lies", {})}.items()))
            d = {"choices": [{"finish_reason": "stop", "index": 0, "delta": {}}],
                 "timings": {"predicted_n": n, "predicted_per_second": 33.0}}
            self.wfile.write(f"data: {json.dumps(d)}\n\ndata: [DONE]\n\n".encode())
            log(finished=len(sents))
        except OSError:
            log(cancelled=len(sents))


class S(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a):
        pass


s = S((arg["--host"], int(arg["--port"])), H)
threading.Thread(target=lambda: (time.sleep(600), os._exit(9)), daemon=True).start()  # 測試中斷時不要留著
s.serve_forever()
