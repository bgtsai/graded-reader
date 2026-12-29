// 把這台電腦的模型借給家裡另一台主機（hand.py）：〔設定〕模型裡的一段。只有在電腦上才有。
import { btn, el, reword } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './reader/store.js';

/** sec＝放進哪一段。回傳 { event }：小程式推 hand 事件時改寫狀態。 */
export function lendModel(sec) {
  const wrong = el('div', 'gr-sm gr-is-bad'), ask = el('div'), now = el('div', 'gr-row'), said = el('div'), says = el('div'), where = el('div', 'gr-sm');
  let state = { state: 'off', url: '' };
  wrong.setAttribute('role', 'status');
  says.setAttribute('role', 'status');
  said.append(says, where);
  const send = async (what, d = {}) => {
    wrong.textContent = '';
    try { paint(await api('POST', `/api/hand/${what}`, d)); return true; } catch (e) { wrong.textContent = e.message; return false; }
  };
  const field = (id, label, hint, note) => {
    const f = el('div', 'gr-field'), name = el('label', '', label), i = el('input', 'gr-input');
    name.htmlFor = i.id = id;
    i.placeholder = hint;
    i.autocomplete = 'off';
    f.append(name, i, el('div', 'gr-sm', note));
    ask.append(f);
    return i;
  };
  const url = field('s-host', tr`主機的網址`, 'http://192.168.1.20:43217', tr`在主機的〔其他裝置〕裡，QR code 旁邊。`), code = field('s-host-code', tr`配對碼`, '123456', tr`網址下面那六個數字，十分鐘內有效。`);
  code.inputMode = 'numeric';
  const row = el('div', 'gr-row'), join = btn(tr`連上主機`, async () => {
    join.disabled = true;
    if (await send('pair', { url: url.value, code: code.value })) code.value = '';
    join.disabled = false;
  });
  row.append(el('div'), join);
  ask.append(row);
  const stop = btn(tr`先不幫忙`, () => send(state.state === 'off' ? 'start' : 'stop')), forget = btn(tr`忘掉主機`, () => send('forget'));
  now.append(said, stop, forget);
  sec.append(ask, now, wrong);
  function paint(d) {
    state = d;
    ask.hidden = !!d.url;
    now.hidden = !d.url;
    reword(says, d.state === 'off' ? tr`沒有在幫忙` : d.state === 'ready' ? (d.working ? tr`正在幫忙` : tr`已連上，等主機的工作`) : d.message);
    says.classList.toggle('gr-is-bad', d.state === 'error');
    reword(where, tr`主機：${d.url.replace(/^http:\/\//, '')}`);
    reword(stop, d.state === 'off' ? tr`開始幫忙` : tr`先不幫忙`);
  }
  paint(state);
  api('GET', '/api/hand').then(paint).catch((e) => { wrong.textContent = e.message; });
  return { event(e) { if (e.type === 'hand') paint(e); } };
}
