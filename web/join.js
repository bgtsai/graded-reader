// 這台電腦怎麼用：只用這台，或連到主機；把這台的資料搬到主機。第一次使用與〔設定〕的「資料」共用（小程式那邊是 join.py）。只有在 PC 上有。
import { btn, el, reword } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { askBox } from './carry.js';
import { api } from './reader/store.js';
import { gb } from './sources.js';

const mb = (n) => (n >= 1e9 ? gb(n) : `${Math.max(1, Math.round(n / 1048576))} MB`);
const things = (d) => tr`${d.books} 本書、${d.words} 個單字`;

/** 配對的兩格。ids 不能跟「幫忙其他使用者的任務」那兩格一樣，〔設定〕裡兩邊都有。回傳 { node, send(按鈕) }；onJoin(info)＝連上了。 */
export function joinForm(onJoin) {
  const node = el('div'), wrong = el('div', 'gr-sm gr-is-bad');
  wrong.setAttribute('role', 'status');
  const field = (id, label, hint, note) => {
    const f = el('div', 'gr-field'), name = el('label', '', label), i = el('input', 'gr-input');
    name.htmlFor = i.id = id;
    i.placeholder = hint;
    i.autocomplete = 'off';
    f.append(name, i, el('div', 'gr-sm', note));
    node.append(f);
    return i;
  };
  const url = field('j-host', tr`主機的網址`, 'http://192.168.1.20:43217', tr`在主機的〔其他裝置〕裡，QR code 旁邊。`), code = field('j-code', tr`配對碼`, '123456', tr`網址下面那六個數字，十分鐘內有效。`);
  code.inputMode = 'numeric';
  node.append(wrong);
  const send = async (b) => {
    wrong.textContent = '';
    b.disabled = true;
    try { onJoin(await api('POST', '/api/host/join', { url: url.value, code: code.value })); code.value = ''; } catch (e) { wrong.textContent = e.message; }
    b.disabled = false;
  };
  return { node, send };
}

/** 把這台的資料搬到主機。回傳 { node, paint(info), event }。 */
function moving() {
  const node = el('div', 'gr-sec'), row = el('div', 'gr-row'), note = el('div', 'gr-sm'), box = askBox();
  const cancel = () => btn(tr`取消`, () => box.say(''));
  const stop = btn(tr`停止`, () => api('POST', '/api/host/stop').then((d) => paint(d.move)).catch(() => {}));
  const paint = (d) => box.paint(d, stop, () => box.say(d.message, d.state === 'error', btn(tr`知道了`, () => box.say(''))));
  const has = (d) => [d.books && tr`${d.books} 本書`, d.words && tr`${d.words} 個單字`, d.people && tr`另外 ${d.people} 個人`, d.apis && tr`${d.apis} 組外部 API`].filter(Boolean).join(tr`、`);
  const look = async () => {
    if (box.moving) return;
    try {
      const d = await api('POST', '/api/host/look');
      if (!d.empty) { box.say(tr`主機上已經有東西了：${has(d.has)}。空的才能搬，不然會蓋掉。先在主機上移除，再按一次。`, true, btn(tr`再看一次`, look), cancel()); return; }
      box.say(tr`${things(d.own)}，約 ${mb(d.own.size)}。先複製、核對過，主機才換上，主機會重開一下；這台的一樣都不刪。平板、手機要重新跟主機配對。`, false,
        btn(tr`開始搬`, async () => { try { const got = await api('POST', '/api/host/move'); box.moving = true; paint(got.move); } catch (e) { box.say(e.message, true, cancel()); } }), cancel());
    } catch (e) { box.say(e.message, true, btn(tr`再看一次`, look), cancel()); }
  };
  row.append(note, btn(tr`搬到主機`, look));
  node.append(el('h3', 'gr-t-sec', tr`把這台的資料搬到主機`), row, box.node);
  return { node, event: (e) => { if (e.type === 'joining') paint(e); }, paint(d) {
    node.hidden = !d.url || !d.own.books && !d.own.words && d.move.state !== 'running'; // 這台是空的就沒有東西可以搬
    reword(note, tr`這台有 ${things(d.own)}。主機還是空的時候可以整個搬過去。`);
    if (d.move.state === 'running') { box.moving = true; paint(d.move); }
  } };
}

/** 已經連到主機、或在〔設定〕裡。放進 sec；onChange(info)＝換了用法。回傳 { event }。 */
export function joinPart(sec, onChange = () => {}) {
  const now = el('div', 'gr-row'), said = el('div'), what = el('div'), where = el('div', 'gr-sm'), note = el('div', 'gr-sm'), wrong = el('div', 'gr-sm gr-is-bad'), move = moving(), ask = el('div');
  wrong.setAttribute('role', 'status');
  let state = null, asking = false;
  const change = async (kind) => { wrong.textContent = ''; try { paint(await api('POST', `/api/host/${kind}`, {})); onChange(state); } catch (e) { wrong.textContent = e.message; } };
  const form = joinForm((d) => { asking = false; paint(d); onChange(d); }), join = btn(tr`連上主機`, () => form.send(join)), row = el('div', 'gr-row gr-start');
  row.append(join, btn(tr`取消`, () => { asking = false; paint(state); }));
  ask.append(form.node, row);
  const swap = btn(tr`連到主機`, () => { if (state.on) change('leave'); else if (state.url) change('join'); else { asking = true; paint(state); ask.querySelector('input').focus(); } });
  said.append(what, where);
  now.append(said, swap);
  sec.append(now, note, wrong, ask, move.node);
  function paint(d) {
    state = d;
    reword(what, d.on ? tr`連到主機` : tr`只用這台`);
    reword(where, d.url ? tr`主機：${d.url.replace(/^http:\/\//, '')}` : tr`書、進度、單詞本都放在這台。`);
    reword(swap, d.on ? tr`只用這台` : tr`連到主機`);
    swap.hidden = asking;
    ask.hidden = !asking;
    reword(note, d.on ? tr`打開小程式就是主機的書架。這台自己的書架、單詞本留在原地，按〔只用這台〕就回來。` : tr`家裡有 NAS 或另一台一直開著的電腦當主機的話，可以改成看那邊的書，大家用同一份。這台的資料不會動。`);
    move.paint(d);
  }
  api('GET', '/api/host').then(paint).catch((e) => { wrong.textContent = e.message; });
  now.hidden = false;
  return { event(e) { if (e.type === 'host') paint(e); move.event(e); } };
}
