// graded-reader 元件函式。頁面只用這些產生元件，不寫 inline 顏色、不寫死間距。
import { tr } from './text.js';

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
const off = (b) => b.getAttribute('aria-disabled') === 'true';

export function btn(text, onClick, { wide = false } = {}) {
  const b = el('button', 'gr-btn gr-raised' + (wide ? ' gr-btn2' : ''), text);
  b.type = 'button';
  b.addEventListener('click', (e) => { if (!off(b)) onClick?.(e); });
  return b;
}
// 停用用 aria-disabled 不用 disabled：停用的按鈕仍要收得到滑鼠，才能顯示原因
/** 刻度表：names 每一段的名字，at＝落在哪一點（0～段數，整數是交界）。快到交界時說明會寫靠近哪一段。 */
export function scale(names, at, what, note = '') {
  const i = Math.min(names.length - 1, Math.floor(at)), part = at - i, near = part < .2 ? names[i - 1] : part > .8 ? names[i + 1] : '';
  const node = el('div', 'gr-scale'), tip = el('i'), says = tr`${what}約 ${names[i]}${near ? tr`，很靠近 ${near}` : ''}`;
  node.setAttribute('role', 'img');
  node.setAttribute('aria-label', says);
  node.title = note ? tr`${says}。${note}` : says;
  tip.style.left = `${100 * at / names.length}%`;
  node.append(tip, ...names.map((n, k) => { const e = el('span', '', n); if (k === i) e.dataset.on = ''; return e; }));
  return node;
}
export function setOff(b, on, why = '') {
  b.setAttribute('aria-disabled', String(!!on));
  b.title = on ? why : '';
}
export function pill(onClick) {
  const b = el('button', 'gr-pill gr-raised');
  b.type = 'button';
  const label = el('span');
  b.append(el('span', 'gr-dot'), label);
  b.addEventListener('click', onClick);
  return { node: b, set(state, text) { b.dataset.state = state; label.textContent = text; } };
}
export function seg(options, value, onChange) {
  const box = el('div', 'gr-seg');
  box.setAttribute('role', 'group');
  const buttons = options.map(([v, text]) => {
    const b = el('button', '', text);
    b.type = 'button';
    b.addEventListener('click', () => { if (off(b) || b.getAttribute('aria-pressed') === 'true') return; set(v); onChange(v); });
    box.append(b);
    return [v, b];
  });
  function set(v) {
    for (const [k, b] of buttons) { b.setAttribute('aria-pressed', String(k === v)); b.classList.toggle('gr-raised', k === v); }
  }
  set(value);
  return { node: box, set, button: (v) => buttons.find(([k]) => k === v)[1] };
}
export function toggle(value, onChange, label) {
  const b = el('button', 'gr-sw');
  b.type = 'button';
  b.setAttribute('role', 'switch');
  b.setAttribute('aria-label', label);
  b.append(el('span'));
  const set = (v) => b.setAttribute('aria-checked', String(!!v));
  b.addEventListener('click', () => { const v = b.getAttribute('aria-checked') !== 'true'; set(v); onChange(v); });
  set(value);
  return { node: b, set };
}

const ICON = { minus: 'M5 12h14', plus: 'M12 5v14M5 12h14', check: 'm5 12.5 4.5 4.5L19 7.5', close: 'M6 6l12 12M18 6 6 18', trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5', undo: 'M8 5 4 9l4 4M4 9h10a5 5 0 0 1 0 10H9' };
export function icon(name, label, onClick, cls = 'gr-raised') {
  const b = el('button', `gr-icon ${cls}`);
  b.type = 'button';
  b.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICON[name]}"/></svg>`;
  b.setAttribute('aria-label', label);
  b.title = label;
  b.addEventListener('click', (e) => { if (!off(b)) onClick?.(e); });
  return b;
}
/** 熟練程度。left：還要連續記得幾次才算熟，0＝熟了；known＝使用者說已經會了，不畫圓點。 */
export function level(left, known = false, max = 5) {
  const text = known ? tr`不再考` : left ? tr`再 ${left} 次` : tr`熟了`, box = el('span', 'gr-level gr-sm');
  if (!known) for (let i = 0; i < max; i++) box.append(el('i', i < max - left ? 'gr-on' : ''));
  box.append(el('span', '', text));
  if (!known && !left) box.dataset.full = '';
  box.title = known ? tr`標成已經會了，不再考` : left ? tr`再連續記得 ${left} 次就算熟了` : tr`熟了，之後隔很久才考一次`;
  return box;
}
/** 整數設定。unit：畫面上的 1 等於存的多少（1000 ＝ 存毫秒、顯示秒）。 */
export function stepper({ min, max, step = 1, unit = 1 }, value, onChange, label) {
  const box = el('div', 'gr-step'), input = el('input');
  input.type = 'text';
  input.inputMode = 'decimal';
  input.setAttribute('role', 'spinbutton');
  input.setAttribute('aria-label', label);
  input.setAttribute('aria-valuemin', min / unit);
  input.setAttribute('aria-valuemax', max / unit);
  // 用按鈕調時落在 step 的倍數上，不會因為手打過一個零頭就一路帶著
  const turn = (d) => put(d > 0 ? Math.floor(value / step + 1) * step : Math.ceil(value / step - 1) * step);
  const less = icon('minus', tr`${label}：減少`, () => turn(-1)), more = icon('plus', tr`${label}：增加`, () => turn(1));
  less.removeAttribute('title');
  more.removeAttribute('title');
  function set(v) {
    value = v;
    input.value = String(v / unit);
    input.setAttribute('aria-valuenow', v / unit);
    less.setAttribute('aria-disabled', String(v <= min));
    more.setAttribute('aria-disabled', String(v >= max));
  }
  function put(v) {
    const was = value;
    set(Math.min(max, Math.max(min, v)));
    if (value !== was) onChange(value);
  }
  const typed = () => { const n = Number(input.value.trim()); if (input.value.trim() && Number.isFinite(n)) put(Math.round(n * unit)); else set(value); };
  input.addEventListener('change', typed);
  input.addEventListener('focus', () => input.select());
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') typed();
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); typed(); turn(e.key === 'ArrowUp' ? 1 : -1); }
  });
  box.append(less, input, more);
  set(value);
  return { node: box, set };
}
/** 對話框。用瀏覽器內建的 dialog：焦點留在裡面、Esc 關閉、在所有東西上面。 */
export function dialog(title, onClose) {
  const d = el('dialog', 'gr-dialog'), head = el('div', 'gr-row'), html = document.documentElement;
  head.append(el('h2', 'gr-t-page', title), icon('close', tr`關閉`, () => d.close()));
  d.setAttribute('aria-label', title);
  d.append(head);
  let down = null;
  d.addEventListener('pointerdown', (e) => { down = e.target; });
  // 在框外按下並放開才關；從框裡拖選文字拖到外面不算
  d.addEventListener('click', (e) => { if (e.target === d && down === d) { const r = d.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close(); } });
  d.addEventListener('close', () => { d.remove(); if (!document.querySelector('dialog[open]')) html.style.overflow = document.body.style.paddingRight = ''; onClose?.(); }); // 對話框裡再開一個時，關掉裡面那個後面還是不能捲
  return { node: d, close: () => d.close(), open() {
    // 後面的頁面不捲動；捲軸收起來的寬度補回去，畫面才不會跳
    const bar = innerWidth - html.clientWidth;
    // 閱讀頁的 body 不是 .gr。不能放進工具列那些 .gr 裡：工具列收起來時點不到，裡面的對話框也會跟著點不到
    if (!document.body.classList.contains('gr')) { d.classList.add('gr'); d.classList.toggle('gr-dark', html.dataset.cwfmScheme === 'dark'); }
    document.body.append(d);
    html.style.overflow = 'hidden';
    if (bar > 0) document.body.style.paddingRight = `${bar}px`;
    if (d.showModal) d.showModal(); else plain(d);
  } };
}
/** 沒有 <dialog> 的瀏覽器（iOS 15.4 以前）：自己墊一層暗的、Esc 關閉、焦點留在裡面。 */
function plain(d) {
  const shade = el('div', `gr gr-shade${d.classList.contains('gr-dark') || document.body.classList.contains('gr-dark') ? ' gr-dark' : ''}`), from = document.activeElement;
  d.setAttribute('open', '');
  d.setAttribute('role', 'dialog');
  d.setAttribute('aria-modal', 'true');
  d.classList.add('gr-plain');
  d.tabIndex = -1;
  d.before(shade);
  const key = (e) => { if (e.key === 'Escape') d.close(); };
  const stay = (e) => { if (!d.contains(e.target)) d.focus(); };
  d.close = () => {
    if (!d.hasAttribute('open')) return;
    d.removeAttribute('open');
    shade.remove();
    document.removeEventListener('keydown', key);
    document.removeEventListener('focusin', stay);
    d.dispatchEvent(new Event('close'));
    from?.focus?.();
  };
  shade.addEventListener('click', () => d.close());
  document.addEventListener('keydown', key);
  document.addEventListener('focusin', stay);
  d.focus();
}
/** 畫面下方的短訊息，可以帶一顆按鈕。 */
export function toaster() {
  const node = el('div', 'gr-toast');
  let timer = 0;
  node.setAttribute('role', 'status');
  node.hidden = true;
  return { node, hide() { node.hidden = true; }, say(text, { button, ms = 6000 } = {}) {
    clearTimeout(timer);
    node.replaceChildren(el('span', '', text), ...(button ? [button] : []));
    node.hidden = false;
    if (ms) timer = setTimeout(() => { node.hidden = true; }, ms);
  } };
}

// 進度光圈：從上方正中間順時針。路徑照視窗大小重畫，線寬 4 整條在畫面內（中心離邊 2px）。
const NS = 'http://www.w3.org/2000/svg';
export function ring() {
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('class', 'gr-ring');
  svg.setAttribute('aria-hidden', 'true');
  const id = 'gr-ring-mask';
  const make = (cls, parent) => {
    const p = document.createElementNS(NS, 'path');
    p.setAttribute('class', cls);
    p.setAttribute('pathLength', '100');
    parent.append(p);
    return p;
  };
  const mask = document.createElementNS(NS, 'mask');
  mask.id = id;
  mask.setAttribute('maskUnits', 'userSpaceOnUse');
  svg.append(mask);
  const m = make('gr-ring-m', mask);
  const t = make('gr-ring-t', svg);
  const p = make('gr-ring-p', svg);
  const g = make('gr-ring-g', svg);
  g.setAttribute('mask', `url(#${id})`); // 流動光只出現在已經亮的那一段
  function layout() {
    const w = document.documentElement.clientWidth, h = window.innerHeight, a = 2, r = 8;
    const d = `M${w / 2} ${a}H${w - a - r}Q${w - a} ${a} ${w - a} ${a + r}V${h - a - r}Q${w - a} ${h - a} ${w - a - r} ${h - a}`
      + `H${a + r}Q${a} ${h - a} ${a} ${h - a - r}V${a + r}Q${a} ${a} ${a + r} ${a}Z`;
    for (const q of [m, t, p, g]) q.setAttribute('d', d);
  }
  function set(state, done = 0) { // state：off／busy／ok；done：0～1
    const v = state === 'ok' ? 100 : Math.max(0, Math.min(1, done)) * 100;
    svg.dataset.state = state;
    // 0 時整條藏掉：長度 0 的虛線在部分瀏覽器會留一個點
    for (const q of [p, m]) { q.style.strokeDasharray = `${v} 200`; q.style.visibility = v ? 'visible' : 'hidden'; }
  }
  window.addEventListener('resize', layout);
  layout();
  set('off');
  return { node: svg, set, layout };
}
