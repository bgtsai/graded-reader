// 跟小程式存取資料。同一項資料還在存時又變了，只留最新的一份，等前一份存完再送，不會後到的蓋掉先到的。
import { tr } from '/ui/text.js';

export async function api(method, url, body, opts = {}) {
  const r = await fetch(url, { method, body: body === undefined ? undefined : JSON.stringify(body), ...opts });
  const data = await r.json().catch(() => null);
  if (r.status === 401) location.href = '/pair'; // 這台裝置在電腦上被移除了
  if (!r.ok) throw Object.assign(new Error(data?.message || tr`小程式回應 ${r.status}`), { code: data?.error, status: r.status });
  return data;
}

export function saver(method, url) {
  let waiting = null, busy = false;
  async function pump() {
    if (busy || !waiting) return;
    busy = true;
    const body = waiting;
    waiting = null;
    // keepalive：關掉頁面時正在送的也送得完；瀏覽器限制 64 KB，太大的（設定裡有字型檔）就照一般送
    try { await api(method, url, body, { keepalive: JSON.stringify(body).length < 60000 }); } catch (e) {
      console.error('[gr] 沒有存到', url, e);
      waiting ??= body; // 還沒有更新的就留著，下次存或離開頁面時再送一次
      busy = false;
      return;
    }
    busy = false;
    pump();
  }
  // 關頁面時還沒送出的
  addEventListener('pagehide', () => {
    if (waiting) fetch(url, { method, body: JSON.stringify(waiting), keepalive: true }).catch(() => {});
  });
  return (body) => { waiting = body; pump(); };
}
