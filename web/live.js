// 小程式推來的狀態。每一頁都要連著一條：小程式靠它知道還有沒有頁面開著。
import { api } from './reader/store.js';

const AGAIN_MS = 1000;

/** onEvent(事件)；say(文字)＝在這一頁顯示短訊息。沒給 url 就用一般的連線；onCut()＝斷線了，會自己再連。 */
export function live(onEvent, say, url = '/api/events', onCut = () => {}) {
  let version = '', es = null;
  const connect = () => {
    es?.close();
    es = new EventSource(url);
    es.onmessage = heard;
    es.onerror = () => { onCut(); if (es.readyState === EventSource.CLOSED) setTimeout(connect, AGAIN_MS); }; // 小程式重開時，有的瀏覽器試一次就放棄
  };
  const heard = ({ data }) => {
    const e = JSON.parse(data);
    if (e.type === 'hello') { // 換了一版：開著的頁面還是舊的程式，整頁重新載入
      if (version && e.version !== version) { location.reload(); return; }
      version = e.version;
    }
    // 這個人在別的頁面匯入或復原了設定：什麼都可能變。正在匯入的那一頁自己會重新載入
    if (e.type === 'imported') { if (!document.documentElement.dataset.bringing) location.reload(); return; }
    dispatchEvent(new CustomEvent('gr:live', { detail: e }));
    if (e.type !== 'notice') { onEvent(e); return; }
    // 只有使用者正在看的這一頁顯示；都沒有人看，小程式就跳 Windows 通知
    if (document.hidden || !document.hasFocus()) return;
    say(e.text);
    api('POST', `/api/notice/${e.id}/seen`, {}).catch(() => {});
  };
  connect();
}
