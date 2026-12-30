"""外部 API（OpenAI 相容的格式）。對外的樣子跟 engine.Engine 一樣，所以改寫、查字、頁面都不用知道模型在哪裡。

每家收的參數不同（max_tokens 或 max_completion_tokens、temperature 能不能改、思考能不能關），文件也常變，
所以不寫死哪一家要怎麼送：先送最完整的，被退回來就照它說的那個參數調整，再把學到的記下來。"""
import functools
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse

from .llm import LOOK_S, Call, Cancelled, Down, Hung, ModelError, said
from .text import tr

QUIET_S = 90
CONNECT_S = 15
FIX_MAX = 6                # 一次請求最多照退回來的說明調整幾次
AGAIN_S = (15, 60, 300)    # 連不上時隔多久再試，越來越久
LIMITED_WAIT_S = 60        # 太快被擋，對方叫我們等不超過這麼久就在原地等
LIMITED_TURNS = 3
THINK_ROOM = 6000          # 關不掉思考的模型，思考也算在輸出裡，要多留這麼多
EFFORTS = ["none", "minimal", "low", ""]  # 思考越少越好；空的＝不送這個參數
CHARS_PER_TOKEN = 4        # 對方沒有回報用量時估用的


class BadUrl(ValueError):
    pass


def base_of(url):
    """整理使用者貼的網址；貼成完整的 …/chat/completions 也可以。"""
    url = re.sub(r"/(chat/completions|models)?/*$", "", url.strip())
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.query or u.fragment or u.username:
        raise BadUrl(tr("網址要像 https://api.openai.com/v1 這樣。"))
    if u.scheme == "http" and not _near(u.hostname):
        raise BadUrl(tr("外面的網址要用 https，不然金鑰和書的內文會被看到。"))
    return url


def _near(host):
    """自己的電腦或家裡網路的，才可以不加密。"""
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return host == "localhost" or host.endswith((".local", ".lan"))


def _patient(kind):
    """等字的時候一樣看得到中斷。不能像本機那樣用 select：加密的資料可能已經讀進來、還在解密的那一層裡。"""
    def recv_into(self, *a):
        if not self.call:
            return kind.recv_into(self, *a)
        end = time.monotonic() + self.call.quiet_s
        self.settimeout(LOOK_S)
        try:
            while not self.call.cancelled:
                try:
                    return kind.recv_into(self, *a)
                except TimeoutError:
                    if time.monotonic() > end:
                        raise
            raise Cancelled
        finally:
            self.settimeout(self.call.quiet_s)
    return recv_into


class _Secure(ssl.SSLSocket):
    call = None
    recv_into = _patient(ssl.SSLSocket)


class _Plain(socket.socket):
    call = None
    recv_into = _patient(socket.socket)


@functools.cache
def _context():
    c = ssl.create_default_context()
    c.sslsocket_class = _Secure
    try:
        # Windows 的根憑證是用到才下載的，沒用過的 Python 看不到；補上一份常見的
        import certifi
        c.load_verify_locations(certifi.where())
    except ImportError:
        pass
    return c


def connect(base, call):
    u = urllib.parse.urlsplit(base)
    secure = u.scheme == "https"
    port = u.port or (443 if secure else 80)
    con = (http.client.HTTPSConnection if secure else http.client.HTTPConnection)(u.hostname, port, timeout=CONNECT_S)
    raw = socket.create_connection((u.hostname, port), CONNECT_S)
    try:
        if secure:
            sock = _context().wrap_socket(raw, server_hostname=u.hostname)
        else:
            sock = _Plain(raw.family, raw.type, raw.proto, raw.detach())
    except BaseException:
        raw.close()
        raise
    sock.call = call
    sock.settimeout(call.quiet_s)
    con.sock = sock
    return con, u.path


class RemoteCall(Call):
    def __init__(self, remote, messages, max_tokens, temperature=0.3, note=None):
        super().__init__(None, remote.key, messages, max_tokens, temperature, QUIET_S)
        self.remote, self.max_tokens, self.temperature, self.note = remote, max_tokens, temperature, note or {}
        self.got = 0           # 收到幾個字元，對方沒說用量時估用
        self.sent = False
        self._shape()

    def _shape(self):
        """照這家收的參數組出內容。"""
        k = self.remote.learned
        room = self.max_tokens + (THINK_ROOM if k.get("thinks") else 0)
        self.body = {"model": self.remote.name_of_model, "messages": self.body["messages"], "stream": True, k.get("limit", "max_tokens"): room}
        if not k.get("no_temperature"):
            self.body["temperature"] = self.temperature
        if not k.get("no_usage"):
            self.body["stream_options"] = {"include_usage": True}
        effort = EFFORTS[k.get("effort", 0)]
        if effort:
            self.body["reasoning_effort"] = effort

    def _response(self):
        fixes = waits = 0
        while True:
            self._con, path = connect(self.remote.base, self)
            try:
                r = self._send(self._con, f"{path}/chat/completions")
                self.sent = True
                return r
            except _Fix as e:
                fixes += 1
                if fixes > FIX_MAX:
                    raise Down(tr("這個模型不收我們的請求：{0}", e)) from e
                self.remote.learn(e.change)
                self._shape()
            except _Slow as e:
                waits += 1
                if waits > LIMITED_TURNS or e.wait > LIMITED_WAIT_S:
                    raise Down(tr("用得太快，被限制了：{0}", e), max(e.wait, AGAIN_S[1])) from e
                end = time.monotonic() + e.wait
                while time.monotonic() < end:
                    if self.cancelled:
                        raise Cancelled from e
                    time.sleep(LOOK_S)
            self._con.close()

    def _refused(self, status, raw, headers=None):
        text = said(raw).replace(self.key, tr("（金鑰）")) if self.key else said(raw)
        low = text.lower()
        code = raw["error"].get("code") if isinstance(raw, dict) and isinstance(raw.get("error"), dict) else None
        if status == 200 and isinstance(code, int):  # 講到一半才出錯，真正的代碼寫在裡面
            status = code
        if status in (400, 422):
            change = self._change(low)
            if change:
                return _Fix(text, change)
            if re.search(r"context|too long|maximum.*token|token.*(limit|exceed)", low):
                return ModelError(tr("這一段太長：{0}", text))
            return ModelError(tr("模型回應 {0}：{1}", status, text)) if self.remote.worked else Down(tr("請求被退回來：{0}", text))
        if status in (401, 403):
            return Down(tr("金鑰不對，或這把金鑰不能用這個模型：{0}", text))
        if status == 402 or "insufficient_quota" in (low + str(code)) or "credit" in low:
            return Down(tr("帳戶的額度用完了：{0}", text))
        if status == 404:
            return Down(tr("找不到這個模型或網址：{0}", text))
        if status == 429:
            return _Slow(text, _seconds((headers or {}).get("Retry-After")))
        if status >= 500:
            return Down(tr("對方的伺服器出錯（{0}）：{1}", status, text), AGAIN_S[0])
        return ModelError(tr("模型回應 {0}：{1}", status, text))

    def _change(self, low):
        """退回來的說明提到哪個參數，就改那一個。"""
        k = self.remote.learned
        if "max_completion_tokens" in self.body and "max_completion_tokens" in low and "max_tokens" in low.replace("max_completion_tokens", ""):
            return None  # 兩種都不收，不要來回換
        if "max_tokens" in self.body and re.search(r"max_tokens|max_completion_tokens", low) and not re.search(r"at most|less than|maximum", low):
            return {"limit": "max_completion_tokens"}
        if "max_completion_tokens" in self.body and "max_completion_tokens" in low and k.get("limit") and not re.search(r"at most|less than|maximum", low):
            return {"limit": "max_tokens"}
        if "reasoning_effort" in self.body and re.search(r"reason|think|effort", low):
            return {"effort": k.get("effort", 0) + 1, "thinks": True}
        if "temperature" in self.body and "temperature" in low:
            return {"no_temperature": True}
        if "stream_options" in self.body and re.search(r"stream_options|include_usage", low):
            return {"no_usage": True}
        return None

    def _broken(self, e):
        if isinstance(e, ssl.SSLCertVerificationError):
            return Down(tr("網站的憑證有問題，不能放心送出去：{0}", e.verify_message))
        if isinstance(e, socket.gaierror):
            return Down(tr("找不到這個網址，或現在沒有網路。"), AGAIN_S[0])
        return Down(tr("連線斷了：{0}", e), AGAIN_S[0])

    def stream(self):
        try:
            for text in super().stream():
                self.got += len(text)
                yield text
            think = (self.usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            if think and not self.remote.learned.get("thinks"):
                self.remote.learn({"thinks": True})
            if self.finish == "length" and not self.got:
                if not self.remote.learned.get("thinks"):
                    self.remote.learn({"thinks": True})
                raise ModelError(tr("模型光是思考就把長度用完了，沒有寫出內容。"))
            self.remote.fine()
        except Hung as e:
            raise Down(tr("{0} 秒沒有回應", QUIET_S), AGAIN_S[0]) from e
        finally:
            if self.sent:  # 中斷的也要記：對方照樣算錢
                self.remote.spent(self)

    def tokens(self):
        """(輸入, 輸出, 是不是對方說的)"""
        a, b = self.usage.get("prompt_tokens"), self.usage.get("completion_tokens")
        if isinstance(a, int) and isinstance(b, int):
            return a, b, True
        return sum(len(m["content"]) for m in self.body["messages"]) // CHARS_PER_TOKEN, _guess(self.got, self.note), False


def _guess(chars, note):
    return round(chars * (0.75 if note.get("kind") in ("ZH", "STORY-ZH") else 1 / CHARS_PER_TOKEN))  # 一個中文字大約 0.75 個 token


def _seconds(text):
    try:
        return max(1, min(3600, float(text)))
    except (TypeError, ValueError):
        return 10


class _Fix(ModelError):
    def __init__(self, text, change):
        super().__init__(text)
        self.change = change


class _Slow(ModelError):
    def __init__(self, text, wait):
        super().__init__(text)
        self.wait = wait


class Remote:
    """一組外部 API。row＝source 那一列，key＝解開的金鑰。"""
    outside = True      # 要錢、書的內文會送出去；查字可以跟改寫同時做，不用插隊
    port = None

    def __init__(self, row, key, journal, on_change=lambda: None, keep=lambda learned: None, spend=lambda remote, call: None, over=lambda number: ""):
        self.id, self.name, self.base, self.name_of_model, self.key = row["id"], row["name"], row["url"], row["model"], key
        self.model = f"{urllib.parse.urlsplit(self.base).hostname}:{self.name_of_model}"  # 紀錄用：同一家的同一個模型算同一個
        self.version = self.name
        self.journal, self.on_change, self._keep, self._spend, self._over = journal, on_change, keep, spend, over
        self.learned = dict(row["learned"])
        self.worked = False
        self.state, self.message = "stopped", tr("模型沒有啟動")
        self._lock, self._turn, self._again = threading.RLock(), 0, 0

    ready = property(lambda self: self.state == "ready")

    def snapshot(self):
        return {"state": self.state, "message": self.message, "model": self.model, "source": self.id}

    def call(self, messages, max_tokens, note=None):
        return RemoteCall(self, messages, max_tokens, (note or {}).get("temperature", 0.3), note=note)

    # ---- 控制：跟 Engine 同樣的名稱 ----
    def start(self):
        self._again = 0
        if not self.key:
            return self._set("error", tr("「{0}」還沒有金鑰，到書架的〔設定〕填。", self.name))
        full = self._over(self.id)
        return self._set("error", full) if full else self._set("ready", tr("使用「{0}」", self.name))

    def pause(self):
        self._set("paused", tr("模型已暫停"))

    def stop(self):
        self._set("stopped", tr("模型沒有啟動"))

    def hold(self, message):
        self._set("error", message)

    def say_none(self, *_):
        pass

    def hung(self):
        pass

    def down(self, e):
        """整組不能用了。暫時的過一陣子自己再試，其他的停住等使用者處理，不要一直送。"""
        with self._lock:
            if self.state != "ready":
                return
            if e.wait is None:
                return self._set("error", tr("「{0}」{1}", self.name, e))
            wait = max(e.wait, AGAIN_S[min(self._again, len(AGAIN_S) - 1)])
            self._again += 1
            self._set("error", tr("「{0}」{1} 約 {2} 秒後再試。", self.name, e, round(wait)))
            turn = self._turn
        t = threading.Timer(wait, self._retry, (turn,))
        t.daemon = True
        t.start()

    def _retry(self, turn):
        with self._lock:
            if turn == self._turn:
                self._set("ready", tr("使用「{0}」", self.name))

    def fine(self):
        self.worked, self._again = True, 0

    def learn(self, change):
        self.learned.update(change)
        self._keep(self.learned)

    def spent(self, call):
        self._spend(self, call)
        full = self._over(self.id)
        if full and self.state == "ready":
            self.hold(full)

    def _set(self, state, message):
        with self._lock:
            self._turn += 1
            if state != self.state or state == "error":
                self.journal.note(f"模型狀態：{state}　{message}")
            self.state, self.message = state, message
        self.on_change()


def models(base, key):
    """這把金鑰可以用哪些模型。不用錢。"""
    con = None
    try:
        con, path = connect(base, Call(None, key, [], 0, quiet_s=CONNECT_S))
        con.request("GET", f"{path}/models", headers={"Authorization": f"Bearer {key}"})
        r = con.getresponse()
        raw = r.read(4 << 20)
        d = json.loads(raw) if raw.strip()[:1] in (b"{", b"[") else {}
        if r.status in (401, 403):
            raise ModelError(tr("金鑰不對，或還沒開通：{0}", said(d or raw.decode('utf-8', 'replace'))).replace(key or "\0", tr("（金鑰）")))
        if r.status != 200:
            raise ModelError(tr("回應 {0}：{1}", r.status, said(d or raw.decode('utf-8', 'replace'))).replace(key or "\0", tr("（金鑰）")))
        return sorted(re.sub(r"^models/", "", str(m["id"])) for m in d.get("data") or [] if isinstance(m, dict) and m.get("id"))
    except socket.gaierror as e:
        raise ModelError(tr("找不到這個網址，或現在沒有網路。")) from e
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise ModelError(tr("連不上：{0}", e)) from e
    finally:
        if con:
            con.close()
