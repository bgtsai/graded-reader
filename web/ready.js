// 每本書準備了什麼：書架上封面下面那一塊，以及按下去之後決定要準備哪幾種的對話框。
import { btn, dialog, el, seg, toggle } from '/ui/gr-ui.js';
import { cost, money, tokens } from './cost.js';
import { span } from './prep.js';
import { api } from './reader/store.js';

export const KINDS = ['A2', 'B1', 'B2', 'C1', 'ZH'];
const EXAM = { A2: '英檢初級', B1: '英檢中級', B2: '英檢中高級', C1: '英檢高級' };
const short = (k) => (k === 'ZH' ? '中文' : k), long = (k) => (k === 'ZH' ? '中文翻譯' : `改寫 ${k}`);
/** 做了百分之幾；沒有全部做完就不寫 100。 */
const percent = ([have, all]) => (have >= all ? 100 : have ? Math.max(1, Math.min(99, Math.floor((100 * have) / all))) : 0);

/** prep＝小程式回報的狀態（prep.py 的 status）。回傳書架上那一塊的內容：{ text 一句話, rows: [{ kind, percent, want }] }。 */
export function readyOf(prep, id) {
  const d = prep.detail?.[id];
  if (!d) return { text: '還沒看過這本書', rows: KINDS.map((kind) => ({ kind, percent: 0, want: false })), all: false };
  const rows = KINDS.map((kind) => ({ kind, percent: percent(d.share[kind]), want: d.kinds.includes(kind) })); // 五種固定都列，每本書才對得齊
  const left = rows.filter((r) => r.want && r.percent < 100);
  const text = !d.kinds.length ? '不另外準備' : !left.length ? '都準備好了' : prep.state === 'off' ? '背景準備關著' : prep.book_id === Number(id) ? (prep.state === 'work' ? '正在準備' : '等模型') : '排隊中';
  return { text, rows, all: !left.length && d.kinds.length > 0 };
}

/** 書架上那一塊。 */
export function readyBox(title, onOpen) {
  const node = el('button', 'gr-ready'), said = el('span', 'gr-sm'), list = el('span', 'gr-ready-rows');
  node.type = 'button';
  node.addEventListener('click', onOpen);
  node.append(said, list);
  return { node, show(r) {
    said.textContent = r.text;
    node.title = '按一下決定要準備什麼';
    node.setAttribute('aria-label', `${title}：${r.text}。${r.rows.filter((x) => x.want || x.percent).map((x) => `${long(x.kind)} ${x.percent}%`).join('、')}。決定要準備什麼`);
    list.replaceChildren(...r.rows.map((x) => {
      const row = el('span', 'gr-ready-row'), bar = el('span', 'gr-bar'), full = el('span');
      row.dataset.state = x.percent === 100 ? 'ok' : x.want ? 'busy' : x.percent ? 'idle' : 'none';
      full.style.width = `${x.percent}%`;
      bar.append(full);
      row.append(el('span', '', short(x.kind)), bar, el('span', 'gr-ready-n', x.percent === 100 ? '✓' : x.want || x.percent ? `${x.percent}%` : '—'));
      return row;
    }));
  } };
}

/** 決定這本書要準備什麼。prep()、engine()＝現在的狀態；onPrep(狀態)＝改了之後小程式回的。回傳 { event } 讓外面在進度變了時叫它重畫。 */
export async function openReady(book, { prep, engine, here, onPrep, onClose }) {
  const outside = !!engine().source, source = outside && here ? (await api('GET', '/api/sources')).sources.find((s) => s.id === engine().source) : null;
  const d = dialog('要準備什麼', onClose), node = d.node, now = () => prep().detail[book.id];
  node.classList.add('s-set', 'r-set');
  const said = el('div', 'gr-sm gr-is-bad'), what = el('div', 'gr-sm'), total = el('div', 'r-total'), paused = el('div', 'gr-alert');
  said.setAttribute('role', 'status');
  said.hidden = true;
  let mode = now().mode, picked = new Set(mode === 'pick' ? now().kinds : outside ? [now().level] : now().kinds), draft = false;

  const send = async () => {
    try { onPrep(await api('PUT', `/api/books/${book.id}/prep`, { mode, kinds: mode === 'pick' ? [...picked] : [] })); draft = false; said.hidden = true; } catch (e) { said.textContent = e.message; said.hidden = false; }
    paint();
  };
  // 要花錢的先算給人看，按了〔開始準備〕才算數
  const changed = () => { if (mode === 'pick' && !picked.size) { mode = 'off'; modes.set('off'); } if (outside && mode === 'pick') { draft = true; paint(); } else send(); };
  const modes = seg([...(outside ? [] : [['auto', '自動']]), ['pick', '自己選'], ['off', '不要']], mode, (v) => { mode = v; if (v === 'pick' && !picked.size) picked.add(now().level); changed(); });
  modes.node.setAttribute('aria-label', '怎麼決定');
  const head = el('div', 'gr-row');
  head.append(el('div', 'r-title', book.title), modes.node);
  node.append(head, what);

  const list = el('ul', 'gr-list r-list'), rows = KINDS.map((kind) => {
    const li = el('li'), row = el('div', 'gr-item'), text = el('div'), name = el('div', '', long(kind)), bar = el('div', 'gr-bar'), full = el('span'), note = el('div', 'gr-sm');
    if (EXAM[kind]) name.append(el('span', 'gr-sm', `　${EXAM[kind]}`));
    const sw = toggle(false, (v) => {
      if (mode !== 'pick') { mode = 'pick'; modes.set('pick'); }
      if (v) picked.add(kind); else picked.delete(kind);
      changed();
    }, long(kind));
    bar.append(full);
    text.append(name, bar, note);
    row.append(text, sw.node);
    li.append(row);
    list.append(li);
    return { kind, li, full, note, sw };
  });
  const go = btn('開始準備', send, { wide: true }), foot = el('div', 'gr-row');
  foot.append(total, go);
  paused.append(el('div', '', '背景準備現在關著，選了也不會開始。'), btn('打開', async () => {
    try { await api('PUT', '/api/settings', { prep: true }); onPrep(await api('GET', '/api/prep')); } catch (e) { said.textContent = e.message; said.hidden = false; }
    paint();
  }));
  node.append(list, foot, paused, said);

  /** 還沒做的要多久、多少錢。 */
  const need = (kind, words) => {
    if (outside) return source ? cost(source, kind, words) : { tokens: 0, cost: null };
    return { s: words * prep().rate[kind === 'ZH' ? 'zh' : 'simple'] };
  };
  const write = (n) => (outside ? (source ? `約 ${n.cost === null ? '' : `${money(n.cost, source.currency)}，`}${tokens(Math.round(n.tokens))} token` : '') : `約 ${span(Math.max(1, Math.round(n.s)))}`);
  function paint() {
    const it = now();
    if (!it) return;
    if (!draft && mode !== 'pick') picked = new Set(it.kinds);
    const want = mode === 'off' ? new Set() : picked, sum = { s: 0, tokens: 0, cost: 0 };
    let left = 0;
    for (const r of rows) {
      const [have, all] = it.share[r.kind], words = all - have, on = want.has(r.kind), p = percent([have, all]), n = need(r.kind, words);
      r.sw.set(on);
      r.full.style.width = `${p}%`;
      r.li.dataset.state = p === 100 ? 'ok' : on ? 'busy' : 'idle';
      r.note.textContent = p === 100 ? '準備好了' : `做好 ${p}%，還要${write(n) || `做 ${words.toLocaleString()} 字`}`;
      if (!on || !words) continue;
      left++;
      sum.s += n.s ?? 0;
      sum.tokens += n.tokens ?? 0;
      sum.cost = n.cost == null || sum.cost === null ? null : sum.cost + n.cost;
    }
    what.textContent = mode === 'auto' ? `跟著你讀的樣子：這本的難度是 ${it.level}，看得到中文的時候也做中文。換了難度就改做新的。` : mode === 'off' ? '只在你讀的時候做那幾頁。已經做好的都留著。' : outside ? '選好之後按〔開始準備〕才會送出去、開始花錢。' : '只做你打開的這幾種。已經做好的都留著。';
    total.textContent = !want.size ? '' : !left ? '選的都準備好了' : `選的還要${write(sum) || '一些時間'}`;
    go.hidden = !draft || !left;
    paused.hidden = prep().state !== 'off' || !want.size || !left;
  }
  paint();
  d.open();
  return { event: paint };
}
