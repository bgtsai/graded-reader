// 〔其他裝置〕對話框：開關、QR code、配對碼、配對過的裝置。只有在電腦上才開得到。
import { btn, dialog, el, toggle } from '/ui/gr-ui.js';
import { joined, tr } from '/ui/text.js';
import { nameOf, peoplePart } from './people.js';
import { api } from './reader/store.js';

const RENEW_MS = 240000; // 配對碼 10 分鐘失效，開著時先換新的

const ago = (t) => {
  const m = (Date.now() / 1000 - t) / 60;
  return m < 3 ? tr`剛剛用過` : m < 60 ? tr`${Math.round(m)} 分鐘前用過` : m < 1440 ? tr`${Math.round(m / 60)} 小時前用過` : tr`${Math.round(m / 1440)} 天前用過`;
};

/** onClose()：關掉時。回傳 { event } 讓外面把小程式推來的事件交給它。 */
export async function openLan(onClose) {
  let info = await api('GET', '/api/lan'), pick = 0, turn = 0, timer = 0, whose = 1; // whose＝現在這組配對碼是誰的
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
  box.node.append(el('div', 'gr-sm', tr`同一個 Wi-Fi 的平板、手機也能讀書架上的書。`), row, wrong, body);
  const family = peoplePart((now) => { info = now; draw(); }), paired = el('div', 'gr-sec'); // 家裡的人自己一塊、不跟著重畫，正在打字才不會被打斷
  box.node.append(family.node, paired);

  async function draw() {
    const mine = ++turn, here = info.people.filter((p) => !p.until), owner = (id) => nameOf(here.find((p) => p.id === id) || here[0]);
    if (!here.some((p) => p.id === whose)) whose = 1;
    family.draw(info.people, info.nas);
    row.hidden = info.nas; // 沒有螢幕的主機一直開著
    sw.set(info.on);
    if (info.error) wrong.textContent = info.error;
    let got = null;
    if (info.on && info.urls.length) {
      try { got = await api('POST', '/api/lan/invite', { person: whose }); } catch (e) { wrong.textContent = e.message; }
    }
    if (mine !== turn) return; // 等的時候又變了，或已經關掉
    const parts = [];
    if (got) {
      if (pick >= info.urls.length) pick = 0;
      if (here.length > 1) {
        const f = el('div', 'gr-field'), name = el('label', '', tr`要配對誰的裝置`), sel = el('select', 'gr-input gr-w3'), line = el('div', 'gr-row');
        name.htmlFor = sel.id = 'l-whose';
        for (const p of here) sel.append(new Option(nameOf(p), p.id, false, p.id === whose));
        sel.addEventListener('change', () => { whose = +sel.value; draw(); });
        line.append(sel);
        f.append(name, line);
        parts.push(f);
      }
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
      if (info.nas) parts.push(el('div', 'gr-sm', tr`傳送的內容沒有加密，只在自己家的 Wi-Fi 用，不要開放到外面的網路。`));
      else parts.push(el('div', 'gr-sm', tr`第一次打開時，Windows 會問要不要允許，選〔允許〕（私人網路）。連不上多半是這一步按了取消，或兩邊不在同一個 Wi-Fi。`),
        el('div', 'gr-sm', tr`傳送的內容沒有加密，只在自己家的 Wi-Fi 用。開著的時候，小程式不會自動結束。`));
      parts.push(el('div', 'gr-sm', tr`有顯示卡的另一台電腦也可以來幫忙處理書：在它的〔設定〕、「模型」的「幫忙其他使用者的任務」填上面的網址與配對碼。`));
    } else if (info.on) parts.push(el('div', 'gr-sm gr-is-bad', tr`這台電腦沒有連上網路。連上之後重新打開這裡。`));
    family.node.hidden = !info.on;
    paired.hidden = !info.devices.length;
    if (info.devices.length) {
      const list = [];
      list.push(el('h3', 'gr-t-sec', tr`配對過的裝置`));
      for (const d of info.devices) {
        const one = el('div', 'gr-row'), name = el('div');
        name.append(el('div', '', d.name), el('div', 'gr-sm', d.helper ? (d.helper.state === 'ready' ? joined(tr`正在借模型給這台用：${d.helper.model.replace(/:\d+$/, '')}`, !d.helper.share && here.length > 1 && tr`只給${owner(d.person)}自己用。`) : tr`連著，但模型現在不能用：${d.helper.message || tr`還沒準備好`}`) : here.length > 1 ? tr`${owner(d.person)}，${ago(d.seen_at)}` : ago(d.seen_at)));
        one.append(name, btn(tr`移除`, async () => {
          try { await api('DELETE', `/api/lan/devices/${d.id}`); } catch (e) { wrong.textContent = e.message; }
        }));
        list.push(one);
      }
      paired.replaceChildren(...list);
    }
    body.replaceChildren(...parts);
  }
  timer = setInterval(draw, RENEW_MS);
  await draw();
  box.open();
  return { event: async (e) => {
    if (e.type !== 'lan' && e.type !== 'engine' || turn < 0) return;
    const was = JSON.stringify([info.devices, info.people]);
    try { info = await api('GET', '/api/lan'); } catch { return; }
    if (e.type === 'engine' && JSON.stringify([info.devices, info.people]) === was) return; // 模型的狀態常常變，跟裝置無關的不重畫
    if (turn >= 0) draw();
  } };
}
