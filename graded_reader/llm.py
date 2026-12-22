"""跟 llama-server 講話：串流、隨時可以中斷。"""
import http.client
import json
import re
import select
import socket
import time

QUIET_S = 180  # 這麼久沒有新的字，當成當住了
LOOK_S = 0.05  # 等字的時候多久看一次有沒有被中斷


class Cancelled(Exception):
    pass


class ModelError(Exception):
    pass


class Hung(ModelError):
    pass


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
        self.finish, self.timings = None, {}
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def stream(self):
        """一段一段吐出文字。"""
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.quiet_s)
        try:
            con.sock = _Line(socket.AF_INET, socket.SOCK_STREAM)
            con.sock.call = self
            con.sock.settimeout(self.quiet_s)
            con.sock.connect(("127.0.0.1", self.port))
            if self.cancelled:
                raise Cancelled
            con.request("POST", "/v1/chat/completions", json.dumps(self.body).encode(),
                        {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
            r = con.getresponse()
            if r.status != 200:
                raw = r.read(2000).decode("utf-8", "replace")
                try:
                    raw = json.loads(raw)["error"]["message"]
                except (ValueError, KeyError, TypeError):
                    pass
                raise ModelError(f"模型回應 {r.status}：{raw}")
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
                if "error" in d:
                    raise ModelError(f"模型出錯：{d['error']}")
                self.timings = d.get("timings") or self.timings
                for c in d.get("choices", []):
                    self.finish = c.get("finish_reason") or self.finish
                    text = (c.get("delta") or {}).get("content")
                    if text:
                        yield text
            if self.finish is None:
                raise ModelError("模型講到一半斷線")
        except TimeoutError as e:
            if self.cancelled:
                raise Cancelled from e
            raise Hung(f"模型 {self.quiet_s} 秒沒有回應") from e
        except (OSError, http.client.HTTPException, ValueError) as e:
            if self.cancelled:
                raise Cancelled from e
            raise ModelError(f"跟模型的連線斷了：{e}") from e
        finally:
            con.close()

    def text(self):
        return "".join(self.stream())


MARK = re.compile(r"\[(\d{1,3})\]")


class Numbered:
    """邊收邊切：看到下一個 [n] 就知道上一句寫完了。"""
    def __init__(self, count):
        self.count = count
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
        if not 1 <= n <= self.count:
            self.extra.append(n)
        elif re.search(r"\w", text):
            # 同一號寫成兩行：接起來
            self._parts[n] = f"{self._parts[n]} {text}" if n in self._parts else text
            done[n] = self._parts[n]
