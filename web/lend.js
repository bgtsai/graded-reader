// 用這台電腦幫忙其他使用者的任務：連到家裡當主機的那一台（hand.py）：〔設定〕模型裡的一段。只有在電腦上才有。
import { btn, el, reword, toggle } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { aPage } from './prep.js';
import { gb } from './sources.js';

/** sec＝放進哪一段。onModel()＝這台自己的模型也換了。回傳 { event, look }：小程式推 hand 事件時改寫狀態；look()＝能用的模型變了，重新列。 */
export function lendModel(sec, onModel) {
  const wrong = el('div', 'gr-sm gr-is-bad'), ask = el('div'), now = el('div', 'gr-row'), said = el('div'), says = el('div'), where = el('div', 'gr-sm');
  let state = { state: 'off', url: '' }, none = false;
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
  const which = el('div', 'gr-field'), list = el('ul', 'gr-list gr-open'), about = el('div', 'gr-sm');
  which.append(el('div', '', tr`用哪一個模型幫忙`), list, about);
  /** 能用的直接列出來，按了就換。 */
  const rows = (choices) => list.replaceChildren(...choices.map((c) => {
    const li = el('li'), item = el('div', 'gr-item'), text = el('div', 'm-name');
    text.append(el('div', '', c.name), el('div', 'gr-sm', c.source ? tr`外部 API，照用量付錢　${c.model}` : [tr`這台電腦的模型，不用錢　${gb(c.size)}`, aPage(c.pace)].filter(Boolean).join('　')));
    item.append(text);
    if (c.now) { item.append(el('span', 'm-now gr-sm gr-is-on', tr`使用中`)); li.setAttribute('aria-current', 'true'); } else {
      const b = btn(tr`使用`, async () => { if (await send('use', { source: c.source, model: c.source ? '' : c.model }) && !c.source) onModel(); });
      b.setAttribute('aria-label', tr`用 ${c.name} 幫忙`);
      item.append(b);
    }
    li.append(item);
    return li;
  }));
  const row = el('div', 'gr-row'), join = btn(tr`連上主機`, async () => {
    join.disabled = true;
    if (await send('pair', { url: url.value, code: code.value })) code.value = '';
    join.disabled = false;
  });
  row.append(el('div'), join);
  ask.append(row);
  const stop = btn(tr`先不幫忙`, () => send(state.state === 'off' ? 'start' : 'stop')), forget = btn(tr`忘掉主機`, () => send('forget'));
  now.append(said, stop, forget);
  const share = el('div', 'gr-row'), on = toggle(true, (v) => send('share', { share: v }), tr`主機上每個人的書都幫忙`), note = el('div', 'gr-sm', tr`關掉就只處理你自己的書。主機看配對碼就知道這台是誰的。`);
  share.append(el('div', '', tr`主機上每個人的書都幫忙`), on.node);
  sec.append(ask, now, which, share, note, wrong);
  function paint(d) {
    state = d;
    ask.hidden = !!d.url;
    now.hidden = !d.url;
    share.hidden = note.hidden = !d.url || !!d.source;
    if (d.choices) { which.hidden = false; rows(d.choices); none = !d.choices.length; }
    about.textContent = none ? tr`還沒有可以用的模型。先在上面下載或選好這台電腦的模型，或新增一組外部 API。` : d.source ? tr`外部 API 只處理你自己的書，別人用不到，錢從你的帳戶付。金鑰留在這台電腦，不會給主機。主機有不用錢的模型時會先用那個；整本書要你在書架上選過才會處理。` : tr`換成另一個模型檔，這台自己看書也會跟著換。`;
    on.set(d.share !== false);
    reword(says, d.state === 'off' ? tr`沒有在幫忙` : d.state === 'ready' ? (d.working ? tr`正在幫忙` : tr`已連上，等主機的工作`) : d.message);
    says.classList.toggle('gr-is-bad', d.state === 'error');
    reword(where, tr`主機：${d.url.replace(/^http:\/\//, '')}`);
    reword(stop, d.state === 'off' ? tr`開始幫忙` : tr`先不幫忙`);
  }
  which.hidden = true; // 還沒問到有哪些之前不佔位置
  paint(state);
  const look = () => api('GET', '/api/hand').then(paint).catch((e) => { wrong.textContent = e.message; });
  look();
  return { look, event(e) { if (e.type === 'hand') paint(e); } };
}
