// 設定用的元件：滑桿、一格一格的樣子、顏色、小籤、側邊面板、找設定、問一次、要名字。書架的設定與閱讀設定用同一批。
import { btn, dialog, el, icon, setOff, stepper } from './gr-ui.js';
import { tr } from './text.js';

/** 滑桿＋數字：要邊調邊看畫面的（大小、留白、濃淡）用。value 是真的值（可以有小數），usual＝預設值，拖的時候刻度尺上會標出來；by＝按 − ＋ 一次動多少（拖的時候照 step）。
    一直拖只動數字，停一下或放開才叫 onChange。回傳的 nodes 依序放進 gr-row gr-slide。 */
const SLIDE_PAUSE_MS = 280;
export function slider({ min, max, step = 1, by = step, usual }, value, onChange, label) {
  const digits = (String(step).split('.')[1] ?? '').length, k = 10 ** digits, tidy = (v) => Math.round(v * k) / k, bar = el('input', 'gr-range');
  let wait = 0, last = tidy(value);
  const tell = (v) => { clearTimeout(wait); if (v !== last) { last = v; onChange(v); } };
  const box = stepper({ min: Math.round(min * k), max: Math.round(max * k), step: Math.round(by * k), unit: k }, Math.round(value * k), (v) => { bar.value = tidy(v / k); tell(tidy(v / k)); }, label);
  Object.assign(bar, { type: 'range', min, max, step, value });
  bar.setAttribute('aria-label', label);
  const put = (v) => box.set(Math.round(v * k));
  bar.addEventListener('input', () => { put(+bar.value); clearTimeout(wait); wait = setTimeout(() => tell(tidy(+bar.value)), SLIDE_PAUSE_MS); });
  bar.addEventListener('change', () => tell(tidy(+bar.value)));
  bar.addEventListener('pointerdown', (e) => {
    if (bar.disabled || (e.pointerType === 'mouse' && e.button)) return;
    e.preventDefault();
    if (e.pointerType === 'mouse') { jump(bar, e.clientX); bar.focus({ preventScroll: true }); }
    magnify(bar, e, label, usual, digits);
  });
  bar.addEventListener('mousedown', (e) => { if (!e.button) e.preventDefault(); });
  bar.addEventListener('touchstart', (e) => { if (!bar.disabled) e.preventDefault(); }, { passive: false }); // iOS 要在這裡擋，不然原生的滑桿會跟著手指跳
  return { nodes: [bar, box.node], node: box.node, set(v) { last = tidy(v); put(v); bar.value = v; }, off(on, why) { bar.disabled = !!on; box.off(on, why); } };
}
const THUMB = 20; // 把手寬，跟 gr-ui.css 的一樣
/** 滑鼠點在滑桿的空白處：先跳過去，再從那裡開始拖。 */
function jump(bar, x) {
  const r = bar.getBoundingClientRect(), wide = r.width - THUMB, part = (+bar.value - bar.min) / (bar.max - bar.min);
  if (Math.abs(x - (r.left + THUMB / 2 + wide * part)) <= THUMB / 2 + 1) return;
  bar.value = +bar.min + (bar.max - bar.min) * Math.max(0, Math.min(1, (x - r.left - THUMB / 2) / wide));
  bar.dispatchEvent(new Event('input', { bubbles: true }));
}
/** 按住滑桿時，在原地放大成一把橫跨視窗的刻度尺：滑桿只有半格寬，一格一格拖不準。側邊面板先變淡，看得到後面的書。 */
const MAG = { edge: 16, inset: 24, step: 12, tick: 6, h: 64, near: 48 }, EVERY = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];
function magnify(bar, e, title, usual, digits) {
  const min = +bar.min, max = +bar.max, step = +bar.step, n = Math.round((max - min) / step), from = Math.round((+bar.value - min) / step), host = bar.closest('.gr-side'), r = bar.getBoundingClientRect();
  const wide = document.documentElement.clientWidth - 2 * MAG.edge, left = MAG.edge + MAG.inset, right = MAG.edge + wide - MAG.inset, x0 = Math.max(left, Math.min(right, e.clientX));
  const down = from ? Math.min(MAG.step, (x0 - left) / from) : MAG.step, up = n > from ? Math.min(MAG.step, (right - x0) / (n - from)) : MAG.step;
  const at = (i) => x0 - MAG.edge + (i - from) * (i < from ? down : up), say = (i) => String(+(min + i * step).toFixed(digits));
  const every = EVERY.find((k) => k * Math.min(from ? down : Infinity, n > from ? up : Infinity) >= MAG.tick) ?? n;
  const box = el('div', `gr gr-mag${bar.closest('.gr-dark') ? ' gr-dark' : ''}`), pin = el('i', 'gr-mag-pin'), now = el('div', 'gr-mag-now'), much = el('span');
  let svg = '', i = from;
  for (let q = 0; q <= n; q += every) { const big = q % (5 * every) === 0; svg += `<rect x="${Math.round(at(q))}" y="${MAG.h - 22 - (big ? 22 : 12)}" width="1" height="${big ? 22 : 12}"${big ? ' data-big=""' : ''}/>`; }
  box.innerHTML = `<svg width="${wide}" height="${MAG.h}" aria-hidden="true">${svg}</svg>`;
  const mark = usual === undefined ? null : Math.round((usual - min) / step), word = (q, text, cls = '') => { const w = el('span', `gr-mag-n ${cls}`, text); w.style.left = `${Math.round(at(q))}px`; box.append(w); };
  for (const q of [0, n]) if (mark === null || Math.abs(at(q) - at(mark)) >= MAG.near) word(q, say(q));
  if (mark !== null) word(mark, tr`預設 ${say(mark)}`, 'gr-is-on');
  now.append(el('span', 'gr-sm', title), much);
  box.append(pin, now);
  box.style.left = `${MAG.edge}px`;
  box.style.width = `${wide}px`;
  box.style.top = `${Math.round(r.top + r.height / 2 - MAG.h / 2)}px`;
  document.body.append(box);
  host?.setAttribute('data-peek', '');
  const draw = () => {
    pin.style.left = `${Math.round(at(i))}px`;
    much.textContent = say(i);
    now.style.left = `${Math.max(now.offsetWidth / 2, Math.min(wide - now.offsetWidth / 2, at(i)))}px`;
  };
  const move = (ev) => {
    if (ev.pointerId !== e.pointerId) return;
    const d = ev.clientX - e.clientX, to = Math.max(0, Math.min(n, Math.round(from + d / (d < 0 ? down : up))));
    if (to === i) return;
    i = to;
    bar.value = say(i);
    draw();
    bar.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const end = (ev) => {
    if (ev.type !== 'blur' && ev.pointerId !== e.pointerId) return;
    removeEventListener('pointermove', move, true);
    for (const kind of ['pointerup', 'pointercancel', 'blur']) removeEventListener(kind, end, true);
    box.remove();
    host?.removeAttribute('data-peek');
    bar.dispatchEvent(new Event('change', { bubbles: true }));
  };
  addEventListener('pointermove', move, true);
  for (const kind of ['pointerup', 'pointercancel', 'blur']) addEventListener(kind, end, true);
  draw();
}

/** 一格一格的樣子，挑一個來用：上面是那個樣子，下面是名稱。選中的那一格如果是自己加的，下面可以改名稱、移除（同一顆變成〔復原〕）。
    how＝{ all() 全部 [{ id, name, fixed 不能改名與移除, off 不能移除的原因, sample 樣子的字, dress(元素) 畫上樣子 }], used() 現在用的 id, choose(id), rename(id, 名稱),
    remove(id) 回傳復原的函式, move(從第幾格, 到第幾格) 只算自己加的, more 最後面幾格 [[字, 做什麼]…]（做完回 true＝名稱馬上可以改）, label, note 說明, two 一列兩格 }。
    回傳 { node, draw 外面改了就叫, forget 不能再復原了 }。 */
const NAME_MAX = 20;
export function kits(how) {
  const node = el('div', 'gr-kits'), grid = el('div', `gr-sets${how.two ? ' gr-sets2' : ''}`), row = el('div', 'gr-row gr-kit'), name = el('input', 'gr-input');
  let gone = null, drag = -1;
  const mine = () => how.all().find((x) => x.id === how.used());
  const drop = btn(tr`移除`, async () => {
    if (gone) { const back = gone; gone = null; await back(); } else { const x = mine(); if (x && !x.fixed) gone = await how.remove(x.id); }
    draw();
  });
  name.type = 'text';
  name.maxLength = NAME_MAX;
  name.setAttribute('aria-label', tr`名稱`);
  name.addEventListener('change', () => { const x = mine(), text = name.value.trim(); if (x && !x.fixed && text && text !== x.name) how.rename(x.id, text); draw(); });
  name.addEventListener('keydown', (e) => { if (e.key === 'Enter') name.blur(); else if (e.key === 'Escape') { e.stopPropagation(); name.value = mine()?.name ?? ''; name.blur(); } });
  grid.setAttribute('role', 'group');
  grid.setAttribute('aria-label', how.label);
  row.append(name, drop);
  node.append(grid, row, ...(how.note ? [el('div', 'gr-sm', how.note)] : []));
  const tile = (sample, text, on) => {
    const b = el('button', 'gr-set gr-raised'), show = el('span', 'gr-set-show', sample);
    b.type = 'button';
    show.dataset.user = ''; // 範例是那種文字本身，不跟著母語換
    b.append(show, el('span', 'gr-set-name', text));
    b.addEventListener('click', on);
    return [b, show];
  };
  function draw() {
    const all = how.all(), used = how.used(), x = all.find((q) => q.id === used), free = all.filter((q) => !q.fixed);
    grid.replaceChildren(...all.map((q) => {
      const [b, show] = tile(q.sample, q.name, async () => { gone = null; await how.choose(q.id); draw(); });
      b.dataset.id = q.id;
      b.setAttribute('aria-pressed', String(q.id === used));
      q.dress?.(show);
      if (how.move && !q.fixed && free.length > 1) { // 自己加的可以拖著換順序
        b.draggable = true;
        b.addEventListener('dragstart', (e) => { drag = free.indexOf(q); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', q.name); });
        b.addEventListener('dragover', (e) => { if (drag >= 0) e.preventDefault(); });
        b.addEventListener('drop', (e) => { e.preventDefault(); const to = free.indexOf(q); if (drag >= 0 && drag !== to) how.move(drag, to); drag = -1; draw(); });
      }
      return b;
    }), ...(how.more ?? []).map(([text, on]) => tile('+', text, async () => { gone = null; const fresh = await on(); draw(); if (fresh) { name.focus(); name.select(); } })[0]));
    row.hidden = !gone && (!x || !!x.fixed);
    name.value = x?.name ?? '';
    name.disabled = !x || !!x.fixed;
    drop.textContent = gone ? tr`復原` : tr`移除`;
    setOff(drop, !gone && !!x?.off, x?.off);
  }
  draw();
  return { node, draw, forget() { gone = null; } };
}

// ---- 顏色 ----
const three = (t, top) => { const n = t.match(/[\d.]+/g)?.map(Number); return n?.length === 3 && n.every((x, i) => x >= 0 && x <= top[i]) ? n : null; };
const parts = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)), two = (x) => Math.round(x).toString(16).padStart(2, '0');
const hsvOf = (hex) => {
  const [r, g, b] = parts(hex).map((x) => x / 255), v = Math.max(r, g, b), d = v - Math.min(r, g, b);
  return [d ? (60 * (v === r ? (g - b) / d : v === g ? 2 + (b - r) / d : 4 + (r - g) / d) + 360) % 360 : 0, v ? d / v : 0, v];
};
const hexOf = (h, s, v) => `#${[5, 3, 1].map((n) => { const k = (n + h / 60) % 6; return two(255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1)))); }).join('')}`;
const INKS = { // 每一種寫法：怎麼寫、怎麼讀（讀不懂是 null）
  HEX: { say: (hex) => hex.toUpperCase(), read: (t) => { const m = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(t); return m && `#${(m[1].length === 3 ? [...m[1]].map((c) => c + c).join('') : m[1]).toLowerCase()}`; } },
  RGB: { say: (hex) => parts(hex).join(', '), read: (t) => { const n = three(t, [255, 255, 255]); return n && `#${n.map(two).join('')}`; } },
  HSV: { say: (hex) => { const [h, s, v] = hsvOf(hex); return [h, s * 100, v * 100].map(Math.round).join(', '); }, read: (t) => { const n = three(t, [360, 100, 100]); return n && hexOf(n[0] % 360, n[1] / 100, n[2] / 100); } },
};
/** 顏色：色塊（按了打開選色盤）＋可以直接打的數值＋用哪一種寫法。mode＝{ now, keep(寫法) } 記住上次用的寫法；auto() 有給就多一個「自動」，值是 'AUTO'。 */
export function ink(value, onChange, label, { mode, auto, onPreview }) {
  const node = el('div', 'gr-ink'), show = el('button', 'gr-swatch'), text = el('input', 'gr-input'), kind = el('select', 'gr-input');
  let way = INKS[mode.now] ? mode.now : 'RGB', stopped = false;
  const hex = () => (value === 'AUTO' ? auto() : value);
  const paint = (h = hex()) => {
    show.style.setProperty('--gr-swatch', h);
    text.value = INKS[way].say(h);
    show.disabled = text.disabled = stopped || value === 'AUTO';
    kind.disabled = stopped;
    kind.value = value === 'AUTO' ? 'AUTO' : way;
    node.toggleAttribute('data-off', stopped);
  };
  show.type = 'button';
  show.setAttribute('aria-label', tr`${label}：選色盤`);
  text.type = 'text';
  text.spellcheck = false;
  text.setAttribute('aria-label', label);
  kind.setAttribute('aria-label', tr`${label}：寫法`);
  for (const k of [...(auto ? ['AUTO'] : []), ...Object.keys(INKS)]) kind.append(new Option(k === 'AUTO' ? tr`自動` : k, k));
  const take = (v) => { value = v; paint(); onChange(v); };
  kind.addEventListener('change', () => {
    if (kind.value === 'AUTO') { take('AUTO'); return; }
    way = kind.value;
    mode.keep(way);
    if (value === 'AUTO') take(auto()); else paint();
  });
  text.addEventListener('change', () => { const h = INKS[way].read(text.value.trim()); if (h) take(h); else paint(); });
  text.addEventListener('keydown', (e) => { if (e.key === 'Enter') text.blur(); });
  show.addEventListener('click', () => palette(label, hex(), (h) => { paint(h); onPreview?.(h); }, (h) => { if (h) take(h); else { paint(); onPreview?.(hex()); } }));
  node.append(show, text, kind);
  paint();
  return { node, set(v) { value = v; paint(); }, off(on) { stopped = !!on; paint(); } };
}
/** 選色盤：上面一塊選濃淡與明暗，下面一條選色相。後面的頁面不變暗，馬上看得到效果；〔套用〕才留下來。 */
function palette(title, from, onLook, onDone) {
  let ok = false, [h, s, v] = hsvOf(from);
  const d = dialog(title, () => onDone(ok ? hexOf(h, s, v) : null)), field = el('div', 'gr-hue'), dot = el('i'), hue = el('input', 'gr-rainbow'), both = el('div', 'gr-was');
  field.tabIndex = 0;
  field.setAttribute('role', 'slider');
  field.setAttribute('aria-label', tr`濃淡與明暗`);
  field.append(dot);
  Object.assign(hue, { type: 'range', min: 0, max: 359, step: 1, value: h });
  hue.setAttribute('aria-label', tr`色相`);
  both.append(el('span'), el('span'));
  both.children[0].style.setProperty('--gr-swatch', from);
  const draw = (tell = true) => {
    const hex = hexOf(h, s, v);
    field.style.setProperty('--gr-swatch', hexOf(h, 1, 1));
    dot.style.left = `${s * 100}%`;
    dot.style.top = `${(1 - v) * 100}%`;
    field.setAttribute('aria-valuenow', Math.round(v * 100));
    field.setAttribute('aria-valuetext', hex);
    both.children[1].style.setProperty('--gr-swatch', hex);
    if (tell) onLook(hex);
  };
  const part = (x) => Math.max(0, Math.min(1, x));
  const pull = (e) => { const r = field.getBoundingClientRect(); s = part((e.clientX - r.left) / r.width); v = 1 - part((e.clientY - r.top) / r.height); draw(); };
  field.addEventListener('pointerdown', (e) => { field.setPointerCapture(e.pointerId); pull(e); });
  field.addEventListener('pointermove', (e) => { if (field.hasPointerCapture(e.pointerId)) pull(e); });
  field.addEventListener('keydown', (e) => {
    const to = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (!to) return;
    e.preventDefault();
    [s, v] = [part(s + to[0] / 100), part(v + to[1] / 100)];
    draw();
  });
  hue.addEventListener('input', () => { h = +hue.value; draw(); });
  d.node.classList.add('gr-slim4', 'gr-clear');
  d.node.append(field, hue, both, yesNo(tr`套用`, () => { ok = true; d.close(); }, d));
  draw(false);
  d.open();
}

/** 對話框最下面那一列：要做的事在最左，〔取消〕在最右。 */
function yesNo(text, on, d) {
  const acts = el('div', 'gr-acts'), go = btn(text, on);
  go.dataset.main = '';
  acts.append(go, btn(tr`取消`, () => d.close()));
  return acts;
}
/** 真的救不回來的事先問一次。回傳 true／false。 */
export const sure = (title, text, yes) => new Promise((done) => {
  let ok = false;
  const d = dialog(title, () => done(ok));
  d.node.classList.add('gr-slim4');
  d.node.append(el('div', 'gr-say', text), yesNo(yes, () => { ok = true; d.close(); }, d));
  d.open();
});
/** 要一個名稱。取消或沒寫是空的。 */
export const askName = (title, example, yes = tr`儲存`) => new Promise((done) => {
  let ok = false;
  const box = el('input', 'gr-input'), d = dialog(title, () => done(ok ? box.value.trim() : '')), acts = yesNo(yes, () => { ok = true; d.close(); }, d);
  box.type = 'text';
  box.placeholder = example;
  box.setAttribute('aria-label', title);
  box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); acts.firstChild.click(); } });
  d.node.classList.add('gr-slim4');
  d.node.append(box, acts);
  d.open();
  box.focus();
});

/** 一個一個的小籤，每個可以拿掉，最後一格新增（快速鍵用）。 */
export function tags(items, onDrop, addText, onAdd) {
  const node = el('div', 'gr-tags'), add = btn(addText, () => onAdd(add));
  for (const [i, text] of items.entries()) {
    const t = el('span', 'gr-tag');
    t.append(el('span', 'gr-line1', text), icon('close', tr`移除「${text}」`, () => onDrop(i), ''));
    node.append(t);
  }
  node.append(add);
  return node;
}

/** 側邊面板：從閱讀頁的工具列往下長出來，跟工具列同一層。where＝left／right。標題列跟對話框一樣。 */
export function side(title, where, onClose) {
  const node = el('aside', 'gr gr-side'), head = el('div', 'gr-row gr-side-head');
  node.dataset.side = where;
  node.setAttribute('aria-label', title);
  head.append(el('h2', 'gr-t-page', title), icon('close', tr`關閉`, onClose));
  node.append(head);
  return { node, head };
}

/** 找設定：放在分類上面，打字就列出在哪一類，按了直接到那一項。items() 給 [{ name, where, words, open() }]。回傳 { node, clear() }。 */
export function finder(nav, label, items) {
  const box = el('div', 'gr-find'), input = el('input', 'gr-input'), list = el('div', 'gr-find-list');
  input.type = 'search';
  input.placeholder = label;
  input.setAttribute('aria-label', label);
  list.setAttribute('role', 'status');
  const look = () => {
    const want = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    for (const n of nav.children) if (n !== box) n.hidden = want.length > 0;
    if (!want.length) { list.replaceChildren(); return; }
    const got = items().map((x) => ({ ...x, words: `${x.name} ${x.words} ${x.where}`.toLowerCase() })).filter((x) => want.every((w) => x.words.includes(w)));
    got.sort((a, b) => b.name.toLowerCase().startsWith(want[0]) - a.name.toLowerCase().startsWith(want[0]));
    list.replaceChildren(...got.map((x) => {
      const b = el('button', 'gr-hit');
      b.type = 'button';
      b.append(el('span', '', x.name), el('span', 'gr-sm', x.where));
      b.addEventListener('click', x.open);
      return b;
    }), ...(got.length ? [] : [el('div', 'gr-sm', tr`找不到，換個說法試試。`)]));
  };
  const clear = () => { input.value = ''; look(); };
  input.addEventListener('input', look);
  box.addEventListener('keydown', (e) => {
    const all = [input, ...list.querySelectorAll('button')], at = all.indexOf(document.activeElement);
    if (e.key === 'Escape' && input.value) { clear(); input.focus(); } else if (e.key === 'Escape') return;
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') all[Math.min(all.length - 1, Math.max(0, at + (e.key === 'ArrowDown' ? 1 : -1)))].focus();
    else if (e.key === 'Enter' && at === 0) all[1]?.click();
    else { e.stopPropagation(); return; }
    e.preventDefault();
    e.stopPropagation();
  });
  box.append(input, list);
  nav.prepend(box);
  return { node: box, clear };
}
/** 一塊裡每一項設定的名稱，給 finder 用：每一列（gr-row、gr-which）的第一格、每個欄位（gr-field）的名稱。說明、連結、按鈕不算。 */
export function settingsIn(pane) {
  const out = [], seen = new Set();
  for (const r of pane.querySelectorAll('.gr-row,.gr-which,.gr-field')) {
    if (r.closest('[data-nofind]') || r.parentElement.closest('.gr-row,.gr-item') || r.querySelector('button.gr-link')) continue;
    const own = r.matches('.gr-field') ? r.querySelector('label') : r.firstElementChild;
    const name = own && !own.matches('.gr-sm,input,button,select') && own.textContent.replace(/\s+/g, ' ').replace(/\(.*\)$/, '').trim();
    if (!name || seen.has(name)) continue;
    seen.add(name);
    out.push({ name, node: r });
  }
  return out;
}
/** 到那一項：捲到看得見，框閃一下。 */
export function pointOut(e) {
  if (!e) return;
  e.scrollIntoView({ block: 'center' });
  e.classList.remove('gr-found');
  void e.offsetWidth; // 連點兩次也要再閃一次
  e.classList.add('gr-found');
  e.addEventListener('animationend', () => e.classList.remove('gr-found'), { once: true });
}
