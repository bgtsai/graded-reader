// 跟小程式存取資料。同一項資料還在存時又變了，只留最新的一份，等前一份存完再送，不會後到的蓋掉先到的。
import { tr } from '/ui/text.js';

const KEEPALIVE_MAX = 60000; // 瀏覽器限制 64 KB，太大的（設定裡有字型檔）就照一般送

export async function api(method, url, body, opts = {}) {
  const text = body === undefined ? undefined : JSON.stringify(body);
  // 使用者選的東西（設定、這本書的狀態）：按完馬上離開這一頁，也要送得完
  const keepalive = method === 'PUT' && /\/(settings|state)$/.test(url) && text.length < KEEPALIVE_MAX;
  const r = await fetch(url, { method, body: text, keepalive, ...opts });
  const data = await r.json().catch(() => null);
  if (r.status === 401) location.href = '/pair'; // 這台裝置在電腦上被移除了
  if (!r.ok) throw Object.assign(new Error(data?.message || tr`小程式回應 ${r.status}`), { code: data?.error, status: r.status });
  return data;
}

const savers = [];
/** 還在存的都存完（最多等 3 秒）。要整包讀出來改的（匯入設定）先等這個。 */
export async function settled() { for (let i = 0; i < 60 && savers.some((busy) => busy()); i += 1) await new Promise((r) => setTimeout(r, 50)); }

export function saver(method, url) {
  let waiting = null, busy = false;
  savers.push(() => busy || !!waiting);
  async function pump() {
    if (busy || !waiting) return;
    busy = true;
    const body = waiting;
    waiting = null;
    // keepalive：關掉頁面時正在送的也送得完
    try { await api(method, url, body, { keepalive: JSON.stringify(body).length < KEEPALIVE_MAX }); } catch (e) {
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
