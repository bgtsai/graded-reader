// 閱讀器設定面板裡的「改寫」分組。改了馬上生效：數值寫進 flow.settings（大家讀同一個物件），再存進小程式。
import { btn, el, seg, setOff, stepper, toggle } from '/ui/gr-ui.js';
import { prepRows } from '../prep.js';
import { api } from './store.js';
import { LEVELS } from './flow.js';

const TEST = { A2: '英檢初級', B1: '英檢中級', B2: '英檢中高級', C1: '英檢高級' };
const STATS_MS = 3000;
const NUMBERS = { // 設定名稱 → [說明, 每按一下加多少, 畫面上的 1 等於多少]
  pages_first: ['先備好幾頁', 1], pages_stock: ['最多備幾頁', 1], near_levels: ['上下各備幾級', 1], near_pages: ['相鄰難度多備幾頁', 1],
  dwell_ms: ['停留幾秒才開始', 500, 1000], batch_words: ['一批約幾個字', 50], retries: ['漏句重送幾次', 1], mark_seconds: ['句子標記留幾秒', 1],
  compare_ratio: ['左邊佔幾 %', 5], compare_gap: ['中間空隙', 8], compare_margin: ['左右邊距', 8], compare_dim: ['原文調淡幾 %', 10],
};
const KEYS = { key_easier: '更簡單', key_harder: '更難', key_compare: '開關對照', key_swap: '換成改寫' };
const RESET = [...Object.keys(NUMBERS), ...Object.keys(KEYS), 'prep', 'prep_scope', 'redo_on_back', 'auto_add', 'compare_source', 'compare_left', 'compare_right'];
const keyName = (k) => ({ ' ': '空白鍵', ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→' })[k] ?? k;

/** box＝閱讀器面板裡這一組的內容區。 */
export function setupGroup(box, flow, spec) {
  const node = el('div', 'gr read-set'), { settings } = flow, controls = {};
  box.append(node);
  const part = (title) => { const s = el('div', 'gr-sec'); s.append(el('h4', 'gr-t-sec', title)); node.append(s); return s; };
  const row = (parent, name, control) => { const r = el('div', 'gr-row'); r.append(el('span', '', name), control); parent.append(r); return r; };

  // 存：一次送一個請求，還沒送出的合併起來，後改的一定最後到
  let chain = Promise.resolve(), waiting = null;
  const said = el('div', 'gr-sm gr-is-bad');
  said.setAttribute('role', 'status');
  said.hidden = true;
  const trouble = (e) => { console.error('[gr]', e); said.textContent = `沒有存到：${e.code ? e.message : '跟小程式連不上'}`; said.hidden = false; };
  function save(changes) {
    flow.tune(changes);
    if (waiting) { Object.assign(waiting, changes); return; }
    waiting = { ...changes };
    chain = chain.then(async () => { const body = waiting; waiting = null; await api('PUT', '/api/settings', body, { keepalive: true }); said.hidden = true; }).catch(trouble);
  }

  // ---- 難度與現況 ----
  const first = el('div'), levelName = el('span', 'gr-sm'), stats = el('div', 'gr-sm');
  const level = seg(LEVELS.map((l) => [l, l]), flow.level, (l) => { flow.setLevel(l); show(); });
  level.node.setAttribute('aria-label', '難度');
  row(first, '難度', levelName);
  first.append(level.node, stats);
  node.append(first);

  const number = (parent, key) => {
    const [name, step, unit] = NUMBERS[key];
    controls[key] = stepper({ ...spec[key], step, unit }, settings[key], (v) => save({ [key]: v }), name);
    row(parent, name, controls[key].node);
  };
  const ahead = part('事先準備');
  for (const k of ['pages_first', 'pages_stock', 'near_levels', 'near_pages', 'dwell_ms']) number(ahead, k);
  const whole = part('背景準備'), prep = prepRows(whole, settings, save);
  controls.prep = { set: () => prep.set(settings) };
  const how = part('改寫');
  for (const k of ['batch_words', 'retries', 'mark_seconds']) number(how, k);
  const onOff = (parent, key, name) => {
    controls[key] = toggle(settings[key], (v) => save({ [key]: v }), name);
    row(parent, name, controls[key].node);
  };
  onOff(how, 'redo_on_back', '往回翻也換成現在的難度');

  // ---- 對照 ----
  const both = part('對照');
  for (const [key, side, name] of [['compare_left', 'left', '左邊'], ['compare_right', 'right', '右邊']]) {
    controls[key] = seg([['simple', '改寫'], ['zh', '中文'], ['original', '原文']], settings[key], (v) => { flow.setSide(side, v); show(); });
    controls[key].node.setAttribute('aria-label', `${name}放什麼`);
    row(both, name, controls[key].node);
  }
  for (const k of ['compare_ratio', 'compare_gap', 'compare_margin', 'compare_dim']) number(both, k);

  const look = part('查字');
  onOff(look, 'auto_add', '點單字自動加入單詞本');
  onOff(look, 'compare_source', '改寫配中文時，點句子看原文');

  // ---- 快速鍵 ----
  const keys = part('改寫的快速鍵'), hint = el('div', 'gr-sm gr-is-warn');
  hint.setAttribute('role', 'status');
  hint.hidden = true;
  let listening = null;
  for (const [key, name] of Object.entries(KEYS)) {
    const b = btn('', () => (listening === key ? stop() : listen(key)));
    controls[key] = { set(v) { b.textContent = keyName(v); b.setAttribute('aria-label', `${name}：${keyName(v)}，按一下可以改`); } };
    b.dataset.key = key;
    row(keys, name, b);
  }
  keys.append(hint);
  const warn = (text) => { hint.textContent = text; hint.hidden = !text; };
  function listen(key) {
    stop();
    listening = key;
    warn('');
    node.querySelector(`[data-key="${key}"]`).textContent = '按一個鍵';
    addEventListener('keydown', onKey, true);
    addEventListener('pointerdown', away, true);
  }
  function stop() {
    if (!listening) return;
    controls[listening].set(settings[listening]);
    listening = null;
    removeEventListener('keydown', onKey, true);
    removeEventListener('pointerdown', away, true);
  }
  const away = (e) => { if (e.target.dataset?.key !== listening) stop(); };
  function onKey(e) {
    if (['Control', 'Alt', 'Shift', 'Meta'].includes(e.key) || e.isComposing || e.key === 'Process') return;
    e.preventDefault(); // 選空白鍵、Enter 時不要又變成按這顆按鈕
    const key = listening, reader = window.__cwfm.settings;
    if (e.key === 'Escape' || e.key === 'Tab') { stop(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey) { warn('只能用單獨一個鍵，不能加 Ctrl、Alt。'); return; }
    const own = Object.keys(KEYS).find((k) => k !== key && settings[k] === e.key);
    const theirs = [['往前翻頁', reader.pagingKeys?.prev], ['往後翻頁', reader.pagingKeys?.next], ['加入書籤', reader.bookmarkKeys]].find(([, list]) => list?.includes(e.key));
    if (own || theirs) { warn(`「${keyName(e.key)}」已經是${own ? KEYS[own] : theirs[0]}，換一個。`); return; }
    warn('');
    save({ [key]: e.key });
    stop();
  }

  // ---- 恢復預設 ----
  const last = el('div', 'gr-sec gr-row');
  const reset = btn('恢復預設', () => {
    chain = chain.then(async () => {
      const { values } = await api('POST', '/api/settings/reset', { keys: RESET });
      const { compare_left: a, compare_right: b } = values;
      flow.tune(Object.fromEntries(RESET.filter((k) => !k.startsWith('compare_l') && k !== 'compare_right').map((k) => [k, values[k]])));
      if (a !== settings.compare_left || b !== settings.compare_right) flow.setSides(a, b);
      said.hidden = true;
      warn('');
      show();
    }).catch(trouble);
  });
  last.append(el('span', 'gr-sm', '難度以外，這一組全部回到預設值'), reset);
  node.append(last, said);

  /** 工具列與面板也能改難度和左右，打開時照現在的畫。 */
  function show() {
    level.set(flow.level);
    levelName.textContent = TEST[flow.level];
    for (const l of LEVELS) setOff(level.button(l), flow.blocked, flow.blocked);
    for (const [k, c] of Object.entries(controls)) if (k !== listening) c.set(settings[k]);
  }
  async function measure() {
    try {
      const { batch_s: s, waits } = await api('GET', '/api/rewrite/stats'), n = flow.progress?.ahead;
      stats.textContent = [flow.told && n !== undefined ? `往後備好 ${n} 頁` : '', s ? `每批約 ${Math.round(s)} 秒` : '', `翻到還沒好的頁 ${waits} 次`].filter(Boolean).join('　');
      prep.tell(await api('GET', '/api/prep'));
    } catch (e) { console.error('[gr]', e); }
  }
  let timer = 0;
  new IntersectionObserver(([e]) => {
    clearInterval(timer);
    if (!e.isIntersecting) { stop(); return; }
    show();
    measure();
    timer = setInterval(measure, STATS_MS);
  }).observe(node); // 看整組，不能只看開頭：捲到下面選快速鍵時開頭已經看不到了
  show();
  return { node, show };
}
