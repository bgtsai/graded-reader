"""跟模型講話：串流、隨時可以中斷。Call 是本機的 llama-server，外部 API 在 remote.py。"""
import http.client
import json
import re
import select
import socket
import time

from .text import tr

QUIET_S = 180  # 這麼久沒有新的字，當成當住了
LOOK_S = 0.05  # 等字的時候多久看一次有沒有被中斷


class Cancelled(Exception):
    pass


class ModelError(Exception):
    pass


class Hung(ModelError):
    pass


class Down(ModelError):
    """不是這一段文字的問題，換一段也一樣：連不上、金鑰不對、額度用完。wait＝幾秒後可以自己再試，None＝要使用者處理。"""
    def __init__(self, message, wait=None):
        super().__init__(message)
        self.wait = wait


class _Line(socket.socket):
    """等字的時候也看得到中斷。不能從別的執行緒 shutdown() 叫醒它：Linux 可以，Windows 不會醒。"""
    call = None

    def recv_into(self, *a):
        end = time.monotonic() + self.call.quiet_s
        while not self.call.cancelled:
            if select.select([self], [], [], LOOK_S)[0]:
                return super().recv_into(*a)
            if time.monotonic() > end:
                raise TimeoutError
        raise Cancelled


class Call:
    """一次請求。cancel() 可以從別的執行緒呼叫：關掉連線，llama-server 就會停止產生。"""
    def __init__(self, port, key, messages, max_tokens, temperature=0.3, quiet_s=None):
        self.port, self.key = port, key
        self.quiet_s = quiet_s or QUIET_S
        self.body = {"messages": messages, "stream": True, "max_tokens": max_tokens, "temperature": temperature,
                     "cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}}
        self.finish, self.timings, self.usage, self._con = None, {}, {}, None
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def stream(self):
        """一段一段吐出文字。"""
        try:
            r = self._response()
            while True:
                line = r.readline()
                if self.cancelled:
                    raise Cancelled
                if not line:
                    break
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                d = json.loads(data)
                if d.get("error"):
                    raise self._refused(200, d)
                self.timings = d.get("timings") or self.timings
                self.usage = d.get("usage") or self.usage
                for c in d.get("choices") or []:
                    self.finish = c.get("finish_reason") or self.finish
                    text = (c.get("delta") or {}).get("content")
                    if text:
                        yield text
            if self.finish is None:
                raise ModelError(tr("模型講到一半斷線"))
        except TimeoutError as e:
            if self.cancelled:
                raise Cancelled from e
            raise Hung(tr("模型 {0} 秒沒有回應", self.quiet_s)) from e
        except (OSError, http.client.HTTPException, ValueError) as e:
            if self.cancelled:
                raise Cancelled from e
            raise self._broken(e) from e
        finally:
            if self._con:
                self._con.close()

    # ---- 外部 API 不一樣的地方（remote.py 會換掉） ----
    def _response(self):
        """連上、送出，回傳可以開始讀的回應。"""
        con = self._con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.quiet_s)
        con.sock = _Line(socket.AF_INET, socket.SOCK_STREAM)
        con.sock.call = self
        con.sock.settimeout(self.quiet_s)
        con.sock.connect(("127.0.0.1", self.port))
        return self._send(con, "/v1/chat/completions")

    def _send(self, con, path):
        if self.cancelled:
            raise Cancelled
        con.request("POST", path, json.dumps(self.body).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        r = con.getresponse()
        if r.status != 200:
            raw = r.read(5000).decode("utf-8", "replace")
            try:
                raw = json.loads(raw)
            except ValueError:
                pass
            raise self._refused(r.status, raw, r.headers)
        return r

    def _refused(self, status, raw, headers=None):
        """raw＝回應的內容，看得懂就是物件，看不懂就是文字。"""
        return ModelError(tr("模型回應 {0}：{1}", status, said(raw)))

    def _broken(self, e):
        return ModelError(tr("跟模型的連線斷了：{0}", e))

    def text(self):
        return "".join(self.stream())


def said(raw):
    """回應裡說明錯誤的那句話。每家放的地方不太一樣：Gemini 外面多包一層清單。"""
    for key in (0, "error", "message"):
        if isinstance(raw, list) and key == 0 and raw:
            raw = raw[0]
        elif isinstance(raw, dict) and raw.get(key):
            raw = raw[key]
    return " ".join(str(raw).split())[:300]


MARK = re.compile(r"\[(\d{1,3})\]")


class Numbered:
    """邊收邊切：看到下一個 [n] 就知道上一句寫完了。"""
    def __init__(self, count, zero=False):
        """zero＝最後請它多寫一行 [0]（用到的人名），收在 self.zero。"""
        self.count, self._ask, self.zero = count, zero, ""
        self.raw = ""
        self.extra = []       # 不存在的號碼
        self._now = None
        self._from = 0        # 目前這句的文字從 raw 的哪裡開始
        self._seen = 0
        self._parts = {}

    def feed(self, piece):
        """回傳這次剛寫完的句子 {號碼: 文字}。"""
        self.raw += piece
        done = {}
        while True:
            m = MARK.search(self.raw, self._seen)
            if not m:
                # 號碼可能只收到一半
                self._seen = max(self._from, len(self.raw) - 5)
                return done
            self._close(m.start(), done)
            self._now, self._from, self._seen = int(m[1]), m.end(), m.end()

    def finish(self, complete):
        """complete＝模型自己講完的；被切斷的最後一句不算數。"""
        done = {}
        if complete:
            self._close(len(self.raw), done)
        return done

    def _close(self, end, done):
        n, text = self._now, " ".join(self.raw[self._from:end].split())
        if n is None:
            return
        if self._ask and n == 0:
            self.zero += self.raw[self._from:end]  # 換行留著，有的模型一行寫一個
            return
        if self._ask and n == self.count:  # 忘了寫 [0] 就直接列名字：不能接在最後一句後面
            text = " ".join(re.sub(r"\n[^\n=\uff1d]{1,60}[=\uff1d][^\n]*", "", self.raw[self._from:end]).split())
        if not 1 <= n <= self.count:
            self.extra.append(n)
        elif re.search(r"\w", text):
            # 同一號寫成兩行：接起來
            self._parts[n] = f"{self._parts[n]} {text}" if n in self._parts else text
            done[n] = self._parts[n]
