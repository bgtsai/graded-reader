// graded-reader 元件函式。頁面只用這些產生元件，不寫 inline 顏色、不寫死間距。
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
