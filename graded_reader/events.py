"""把狀態推給開著的頁面（Server-Sent Events）。也用來知道還有沒有頁面開著。"""
import queue
import threading
import time


class Hub:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs = {}      # queue → client
        self._left = {}      # client → 最後一條連線斷掉的時間
        self.last_page = time.monotonic()  # 最後一次有頁面開著

    def join(self, client):
        q = queue.Queue(500)
        with self._lock:
            self._subs[q] = client
            self._left.pop(client, None)
        return q

    def leave(self, q):
        with self._lock:
            client = self._subs.pop(q, None)
            if client is not None and client not in self._subs.values():
                self._left[client] = time.monotonic()
            self.last_page = time.monotonic()

    def count(self):
        with self._lock:
            return len(self._subs)

    def gone_for(self, client):
        """這個頁面離線幾秒了；在線或從沒連過是 0。"""
        with self._lock:
            t = self._left.get(client)
            return 0 if t is None else time.monotonic() - t

    def send(self, kind, to=None, **data):
        """to＝只給這一頁。"""
        with self._lock:
            subs = [q for q, client in self._subs.items() if to is None or client == to]
        for q in subs:
            try:
                q.put_nowait({"type": kind, **data})
            except queue.Full:
                # 睡著的分頁。不能只丟掉這一則：它會以為自己什麼都收到了。斷線讓它重連，重連會補齊
                while not q.empty():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                q.put_nowait(None)

    def close(self):
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass
