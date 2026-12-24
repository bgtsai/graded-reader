// 設定面板裡我們自己的設定：改寫與翻譯、查字、對照的版面、快速鍵。放在哪一類由 panel.js 決定。改了馬上生效：數值寫進 flow.settings（大家讀同一個物件），再存進小程式。
import { NARROWEST } from './bridge.js';
import { btn, el, seg, setOff, stepper, toggle } from '/ui/gr-ui.js';
import { prepRows } from '../prep.js';
import { api } from './store.js';
import { LEVELS } from './flow.js';
import { showTips } from '../tips.js';
import { type } from './type.js';

const TEST = { A2: '英檢初級', B1: '英檢中級', B2: '英檢中高級', C1: '英檢高級' };
const STATS_MS = 3000;
const WIDE_WAIT_MS = 400, WIDE_STEP = 5; // 改完設定等書重排好再量；點擊區寬度每一格是 5
const NUMBERS = { // 設定名稱 → [說明, 每按一下加多少, 畫面上的 1 等於多少]
  pages_first: ['先備好幾頁', 1], pages_stock: ['最多備幾頁', 1], near_levels: ['上下各備幾級', 1], near_pages: ['相鄰難度多備幾頁', 1],
  dwell_ms: ['停留幾秒才開始', 500, 1000], batch_words: ['一批約幾個字', 50], retries: ['漏句重送幾次', 1], mark_seconds: ['句子標記留幾秒', 1],
  compare_ratio: ['左邊佔幾 %', 5], compare_gap: ['中間空隙', 8], compare_margin: ['左右邊距', 8], compare_edge: ['上下邊距', 8], compare_dim: ['原文調淡幾 %', 10],
};
const KEYS = { key_easier: '更簡單', key_harder: '更難', key_compare: '開關對照', key_swap: '換成改寫' };
const keyName = (k) => ({ ' ': '空白鍵', ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→' })[k] ?? k;

/** panel＝設定面板（panel.js），各分類的位置在 panel.boxes。 */
export function setupGroup(panel, flow, spec) {
  const { settings } = flow, controls = {}, { boxes } = panel;
  const part = (box, title) => { const s = el('div', box.children.length ? 'gr-sec' : ''); s.append(el('h4', 'gr-t-sec', title)); box.append(s); return s; };
  const row = (parent, name, control) => { const r = el('div', 'gr-row'); r.append(el('span', '', name), control); parent.append(r); return r; };

  // 存：一次送一個請求，還沒送出的合併起來，後改的一定最後到
  let chain = Promise.resolve(), waiting = null;
  const said = []; // 每一類最下面一行，最後才放
  const tell = (text) => { for (const n of said) { n.textContent = text; n.hidden = !text; } };
  const trouble = (e) => { console.error('[gr]', e); tell(`沒有存到：${e.code ? e.message : '跟小程式連不上'}`); };
  function save(changes) {
    flow.tune(changes);
    if (waiting) { Object.assign(waiting, changes); return; }
    waiting = { ...changes };
    chain = chain.then(async () => { const body = waiting; waiting = null; await api('PUT', '/api/settings', body, { keepalive: true }); tell(''); }).catch(trouble);
  }

  const number = (parent, key) => {
    const [name, step, unit] = NUMBERS[key];
    controls[key] = stepper({ ...spec[key], step, unit }, settings[key], (v) => save({ [key]: v }), name);
    row(parent, name, controls[key].node);
  };
  const onOff = (parent, key, name) => {
    controls[key] = toggle(settings[key], (v) => save({ [key]: v }), name);
    row(parent, name, controls[key].node);
  };
  /** 最下面那一列：只把這一類還原。 */
  const reset = (parent, text, keys) => {
    const last = el('div', 'gr-sec gr-row');
    last.append(el('span', 'gr-sm', text), btn('還原', () => {
      chain = chain.then(async () => {
        const { values } = await api('POST', '/api/settings/reset', { keys });
        const sides = ['compare_left', 'compare_right'];
        flow.tune(Object.fromEntries(keys.filter((k) => !sides.includes(k)).map((k) => [k, values[k]])));
        if (keys.includes(sides[0]) && sides.some((k) => values[k] !== settings[k])) flow.setSides(...sides.map((k) => values[k]));
        tell('');
        warn('');
        show();
      }).catch(trouble);
    }));
    parent.append(last);
  };

  // ---- 改寫與翻譯 ----
  const { simple } = boxes, first = el('div'), levelName = el('span', 'gr-sm'), stats = el('div', 'gr-sm read-stats');
  const level = seg(LEVELS.map((l) => [l, l]), flow.level, (l) => { flow.setLevel(l); show(); });
  level.node.setAttribute('aria-label', '難度');
  row(first, '難度', levelName);
  first.append(level.node, stats);
  onOff(first, 'redo_on_back', '往回翻也換成現在的難度');
  simple.append(first);
  const ahead = part(simple, '事先準備');
  for (const k of ['pages_first', 'pages_stock', 'near_levels', 'near_pages', 'dwell_ms']) number(ahead, k);
  if (settings.source) ahead.append(el('div', 'gr-sm', '現在用外部 API：上下各級要在書架的〔設定〕打開才會做，免得多花錢。'));
  const whole = part(simple, '背景準備'), prep = prepRows(whole, settings, save);
  controls.prep = { set: () => prep.set(settings) };
  const how = part(simple, '送給模型');
  for (const k of ['batch_words', 'retries']) number(how, k);
  how.append(outside('換模型、外部 API、費用、提示詞'));
  reset(simple, '難度以外，這一類回到預設', ['redo_on_back', 'pages_first', 'pages_stock', 'near_levels', 'near_pages', 'dwell_ms', 'prep', 'batch_words', 'retries']);

  // ---- 對照的版面 ----
  const { compare } = boxes, sides = el('div');
  for (const [key, side, name] of [['compare_left', 'left', '左邊'], ['compare_right', 'right', '右邊']]) {
    controls[key] = seg([['simple', '改寫'], ['zh', '中文'], ['original', '原文']], settings[key], (v) => { flow.setSide(side, v); show(); });
    controls[key].node.setAttribute('aria-label', `${name}放什麼`);
    row(sides, name, controls[key].node);
  }
  row(sides, '左右對調', btn('對調', () => { flow.flip(); show(); }));
  compare.append(sides);
  const room = part(compare, '寬度與留白');
  for (const k of ['compare_ratio', 'compare_gap', 'compare_margin', 'compare_edge']) number(room, k);
  room.append(el('div', 'gr-sm', '上下邊距 0＝跟單頁一樣。'));
  const faint = part(compare, '原文');
  number(faint, 'compare_dim');
  reset(compare, '對照的版面回到預設', ['compare_left', 'compare_right', 'compare_ratio', 'compare_gap', 'compare_margin', 'compare_edge', 'compare_dim']);
  boxes.colorEnd.append(panel.link('對照時把原文調淡', '版面', 'gr_layout', 'compare_dim'));
  boxes.colorEnd.lastChild.querySelector('button').addEventListener('click', () => panel.go('gr_layout', () => controls.compare_dim.node.closest('.gr-row'), 'compare'));

  // ---- 左右點擊區蓋到字 ----
  const alerts = [...panel.wide, room].map((box) => {
    const node = el('div', 'gr-alert'), text = el('div'), fix = btn('自動修正', () => narrow());
    node.setAttribute('role', 'status');
    node.hidden = true;
    node.append(text, fix);
    box.append(node);
    return { node, text, fix };
  });
  let blank = Infinity;
  function tooWide() {
    const s = panel.settings, zone = Math.min(s.tapZoneWidthPx, innerWidth / 2), b = flow.blanks();
    const over = s.tapZoneEnabled && s.flow !== 'scrolled' ? Object.entries({ 單頁: b.single, 對照: b.compare }).filter(([, w]) => w !== null && w < zone) : [];
    blank = Math.min(...over.map(([, w]) => w));
    const small = blank < NARROWEST, touch = matchMedia('(pointer: coarse)').matches;
    const what = `左右點擊區 ${Math.round(zone)} px，比旁邊的留白寬（${over.map(([k, w]) => `${k} ${w} px`).join('、')}），蓋到字了。`;
    const so = touch ? '點那裡的字會翻頁，不能查字。' : '滑鼠移到字上還是能查字，字旁邊的空白會變成翻頁。';
    for (const { node, text, fix } of alerts) {
      node.hidden = !over.length;
      text.textContent = what + (small ? `留白不到 ${NARROWEST} px，要先加大留白。` : so);
      fix.hidden = small;
    }
  }
  /** 縮到跟最窄的留白一樣寬。 */
  function narrow() {
    panel.settings.tapZoneWidthPx = Math.floor(blank / WIDE_STEP) * WIDE_STEP;
    panel.reread();
    panel.apply();
    tooWide();
  }
  let wideTimer = 0;
  const wideSoon = () => { clearTimeout(wideTimer); wideTimer = setTimeout(tooWide, WIDE_WAIT_MS); };
  for (const kind of ['input', 'change', 'click']) panel.panel.addEventListener(kind, wideSoon);
  addEventListener('resize', wideSoon);
  panel.onOpen.push(tooWide);

  // ---- 查字 ----
  const look = el('div');
  boxes.words.append(look);
  onOff(look, 'auto_add', '點單字自動加入單詞本');
  onOff(look, 'hover_sentence', '滑鼠移到的句子標起來');
  onOff(look, 'compare_source', '改寫配中文時，點句子看原文');
  number(look, 'mark_seconds');
  const book = el('div', 'gr-row'), open = el('a', 'gr-link', '打開單詞本');
  open.href = '/words';
  book.append(el('span', '', '查過的字'), open);
  look.append(book);
  reset(boxes.words, '查字回到預設', ['auto_add', 'hover_sentence', 'compare_source', 'mark_seconds']);

  // ---- 快速鍵 ----
  const keys = part(boxes.keys, '難度、對照、改寫'), hint = el('div', 'gr-sm gr-is-warn');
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
    boxes.keys.querySelector(`[data-key="${key}"]`).textContent = '按一個鍵';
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

  reset(boxes.keys, '上面這四個回到預設', Object.keys(KEYS));

  // ---- 文字：四組之間 ----
  const same = el('div', 'gr-row'), sameText = el('span', 'gr-sm'), back = el('div', 'gr-row'), backText = el('span', 'gr-sm');
  const put = (group, values) => { Object.assign(panel.settings.grType[group], values); type.load(panel.settings); panel.reread(); panel.apply(); };
  const other = () => `${panel.now[0] === 'single' ? 'compare' : 'single'}_${panel.now[1]}`;
  same.append(sameText, btn('套用', () => { put(other(), { ...panel.settings.grType[type.editing] }); sameText.textContent = '套用好了。'; }));
  back.append(backText, btn('還原', () => put(type.editing, panel.fresh()[type.editing])));
  const ends = el('div', 'read-ends');
  ends.append(same, back);
  boxes.textEnd.append(ends);
  const names = () => {
    const [view, lang] = panel.now, word = lang === 'zh' ? '中文' : '英文';
    sameText.textContent = `${view === 'single' ? '對照' : '單頁'}的${word}也用這一組`;
    backText.textContent = `${view === 'single' ? '單頁' : '對照'}的${word}回到預設`;
  };
  panel.wrap.addEventListener('gr:pick', names);

  // ---- 其他 ----
  const more = el('div'), tips = el('div', 'gr-row');
  tips.append(el('span', '', '閱讀頁怎麼操作'), btn('操作說明', () => showTips(settings)));
  more.append(tips, outside('模型、書庫、匯出'));
  boxes.moreTop.append(more);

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
    } catch (e) { if (!flow.leaving) console.error('[gr]', e); }
  }
  // 看整塊，不能只看開頭：捲到下面時開頭已經看不到了
  const watch = (box, on, off) => new IntersectionObserver(([e]) => (e.isIntersecting ? on() : off())).observe(box);
  let timer = 0;
  watch(simple, () => { clearInterval(timer); measure(); timer = setInterval(measure, STATS_MS); }, () => clearInterval(timer));
  watch(boxes.keys, () => {}, stop);
  panel.flow = flow;
  panel.onOpen.push(show);
  for (const b of Object.values(boxes)) { const n = el('div', 'gr-sm gr-is-bad'); n.setAttribute('role', 'status'); n.hidden = true; b.append(n); said.push(n); }
  names();
  show();
  return { nodes: panel.nodes, show };
}

/** 小程式本身的設定在書架上：開新分頁，書留在這裡。 */
function outside(text) {
  const r = el('div', 'gr-row'), a = el('a', 'gr-link', '在書架的〔設定〕');
  a.href = '/#set';
  a.target = '_blank';
  r.append(el('span', '', text), a);
  return r;
}
