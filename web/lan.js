// 〔其他裝置〕對話框：開關、QR code、配對碼、配對過的裝置。只有在電腦上才開得到。
import { btn, dialog, el, toggle } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './reader/store.js';

const RENEW_MS = 240000; // 配對碼 10 分鐘失效，開著時先換新的

const ago = (t) => {
  const m = (Date.now() / 1000 - t) / 60;
  return m < 3 ? tr`剛剛用過` : m < 60 ? tr`${Math.round(m)} 分鐘前用過` : m < 1440 ? tr`${Math.round(m / 60)} 小時前用過` : tr`${Math.round(m / 1440)} 天前用過`;
};

/** onClose()：關掉時。回傳 { event } 讓外面把小程式推來的事件交給它。 */
export async function openLan(onClose) {
  let info = await api('GET', '/api/lan'), pick = 0, turn = 0, timer = 0;
  const box = dialog(tr`其他裝置`, () => {
    clearInterval(timer);
    turn = -1;
    api('DELETE', '/api/lan/invite').catch((e) => console.error('[gr]', e));
    onClose();
  });
  box.node.classList.add('s-set');
  const row = el('div', 'gr-row'), wrong = el('div', 'gr-sm gr-is-bad'), body = el('div');
  const sw = toggle(info.on, async (v) => {
    wrong.textContent = '';
    try { info = await api('PUT', '/api/lan', { on: v }); } catch (e) { wrong.textContent = e.message; info = { ...info, on: !v }; }
    draw();
  }, tr`讓其他裝置連進來`);
  row.append(el('div', '', tr`讓其他裝置連進來`), sw.node);
  box.node.append(el('div', 'gr-sm', tr`同一個 Wi-Fi 的平板、手機也能讀書架上的書。改寫、進度、書籤、單詞本都跟這台電腦共用。`), row, wrong, body);

  async function draw() {
    const mine = ++turn;
    sw.set(info.on);
    if (info.error) wrong.textContent = info.error;
    let got = null;
    if (info.on && info.urls.length) {
      try { got = await api('POST', '/api/lan/invite'); } catch (e) { wrong.textContent = e.message; }
    }
    if (mine !== turn) return; // 等的時候又變了，或已經關掉
    const parts = [];
    if (got) {
      if (pick >= info.urls.length) pick = 0;
      const join = el('div', 'gr-sec l-join'), qr = el('div', 'l-qr'), text = el('div', 'l-text');
      qr.innerHTML = got.qr[pick]; // 小程式自己畫的 SVG
      qr.setAttribute('role', 'img');
      qr.setAttribute('aria-label', 'QR code');
      text.append(el('div', '', tr`用平板或手機的相機掃這個 QR code。`), el('div', 'gr-sm', tr`不能掃的話，在它的瀏覽器打開`), el('div', 'gr-t-sec l-url', info.urls[pick]),
        el('div', 'gr-sm', tr`再輸入配對碼`), el('div', 'gr-t-page l-code', got.code));
      join.append(qr, text);
      parts.push(join);
      if (info.urls.length > 1) {
        const more = el('div', 'gr-row');
        more.append(el('div', 'gr-sm', tr`這台電腦有 ${info.urls.length} 個網址，連不上就換一個試。`), btn(tr`換網址`, () => { pick += 1; draw(); }));
        parts.push(more);
      }
      parts.push(el('div', 'gr-sm', tr`第一次打開時，Windows 會問要不要允許，選〔允許〕（私人網路）。連不上多半是這一步按了取消，或兩邊不在同一個 Wi-Fi。`),
        el('div', 'gr-sm', tr`傳送的內容沒有加密，只在自己家的 Wi-Fi 用。開著的時候，小程式不會自動結束。`),
        el('div', 'gr-sm', tr`有顯示卡的另一台電腦也可以來幫忙處理書：在它的〔設定〕、「模型」的「借給另一台電腦」填上面的網址與配對碼。`));
    } else if (info.on) parts.push(el('div', 'gr-sm gr-is-bad', tr`這台電腦沒有連上網路。連上之後重新打開這裡。`));
    if (info.devices.length) {
      const sec = el('div', 'gr-sec');
      sec.append(el('h3', 'gr-t-sec', tr`配對過的裝置`));
      for (const d of info.devices) {
        const one = el('div', 'gr-row'), name = el('div');
        name.append(el('div', '', d.name), el('div', 'gr-sm', d.helper ? (d.helper.state === 'ready' ? tr`正在借模型給這台用：${d.helper.model.replace(/:\d+$/, '')}` : tr`連著，但模型現在不能用：${d.helper.message || tr`還沒準備好`}`) : ago(d.seen_at)));
        one.append(name, btn(tr`移除`, async () => {
          try { await api('DELETE', `/api/lan/devices/${d.id}`); } catch (e) { wrong.textContent = e.message; }
        }));
        sec.append(one);
      }
      parts.push(sec);
    }
    body.replaceChildren(...parts);
  }
  timer = setInterval(draw, RENEW_MS);
  await draw();
  box.open();
  return { event: async (e) => {
    if (e.type !== 'lan' && e.type !== 'engine' || turn < 0) return;
    const was = JSON.stringify(info.devices);
    try { info = await api('GET', '/api/lan'); } catch { return; }
    if (e.type === 'engine' && JSON.stringify(info.devices) === was) return; // 模型的狀態常常變，跟裝置無關的不重畫
    if (turn >= 0) draw();
  } };
}
