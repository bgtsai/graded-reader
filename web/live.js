// 小程式推來的狀態。每一頁都要連著一條：小程式靠它知道還有沒有頁面開著。
import { api } from './reader/store.js';

/** onEvent(事件)；say(文字)＝在這一頁顯示短訊息。沒給 url 就用一般的連線。 */
export function live(onEvent, say, url = '/api/events') {
  const es = new EventSource(url);
  es.onmessage = ({ data }) => {
    const e = JSON.parse(data);
    if (e.type !== 'notice') { onEvent(e); return; }
    // 只有使用者正在看的這一頁顯示；都沒有人看，小程式就跳 Windows 通知
    if (document.hidden || !document.hasFocus()) return;
    say(e.text);
    api('POST', `/api/notice/${e.id}/seen`, {}).catch(() => {});
  };
  return es;
}
