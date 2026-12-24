"""要告訴使用者的事：正在看我們的頁面就在頁面上說，不然跳一次系統通知。"""
import itertools
import sys
import threading

from .text import tr

SEEN_WAIT_S = 1.5  # 頁面多久沒回應，就當作使用者在別的地方


class Notice:
    def __init__(self, hub, settings):
        self.hub, self.settings = hub, settings
        self.popup = None             # popup(text)：跳系統通知；沒有小圖示時是 None
        self._ids = itertools.count(1)
        self._waiting = {}
        self._fresh = False
        self._last = ""

    def say(self, text, always=False):
        """always＝關掉通知的人也要知道（例如資料換了位置）。"""
        if always or self.settings.get("notify_ready"):
            threading.Thread(target=self._say, args=(text,), daemon=True).start()

    def _say(self, text):
        number, seen = next(self._ids), threading.Event()
        self._waiting[number] = seen
        self.hub.send("notice", id=number, text=text)
        if not seen.wait(SEEN_WAIT_S) and self.popup:
            if self.popup(text) is False:
                print(f"系統通知跳不出來：{text}", file=sys.stderr)
        del self._waiting[number]

    def seen(self, number):
        """有焦點的頁面顯示了，不用再跳通知。"""
        if number in self._waiting:
            self._waiting[number].set()

    def engine_started(self):
        self._fresh = True

    def engine(self, state, message):
        """準備好只在使用者（或開程式）啟動的那一次講；當掉後自己重開好的不講，出錯一定講。"""
        if state == self._last:
            return
        self._last = state
        if state == "ready" and self._fresh:
            self._fresh = False
            self.say(tr("模型準備好了，可以開始改寫。"))
        elif state == "error":
            self.say(message)
