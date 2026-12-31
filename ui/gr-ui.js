// graded-reader 元件函式。頁面只用這些產生元件，不寫 inline 顏色、不寫死間距。
import { tr } from './text.js';

/** 音標，查字卡片、單詞本、複習都用這一個。 */
export const ipa = (said) => el('span', 'gr-ipa', said ? `[${said}]` : '');

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
/** 只換字、不換文字節點：按下去到放開之間節點換掉的話，Safari 會當成沒按到。會自己更新的按鈕用這個。 */
export function reword(node, text) { if (node.firstChild?.nodeType === 3 && node.childNodes.length === 1) { if (node.firstChild.data !== text) node.firstChild.data = text; } else node.textContent = text; }
const off = (b) => b.getAttribute('aria-disabled') === 'true';

export function btn(text, onClick, { wide = false } = {}) {
  const b = el('button', 'gr-btn gr-raised' + (wide ? ' gr-btn2' : ''), text);
  b.type = 'button';
  b.addEventListener('click', (e) => { if (!off(b)) onClick?.(e); });
  return b;
}
/** 可以折疊的標題：整個標題是一顆按鈕，箭頭在字的後面（字的左緣才跟下面的東西對齊）。放在 h2／h3 裡。 */
export function fold(title, open, onChange) {
  const b = el('button', 'gr-fold', title);
  b.type = 'button';
  b.append(el('i', 'gr-chev'));
  const set = (v) => b.setAttribute('aria-expanded', String(open = v));
  b.addEventListener('click', () => { set(!open); onChange(open); });
  set(open);
  return { node: b, set };
}
/** 刻度表：names 每一段的名字，at＝落在哪一點（0～段數，整數是交界）。快到交界時說明會寫靠近哪一段。 */
export function scale(names, at, what, note = '') {
  if (at === null) { const blank = el('div', 'gr-scale'); blank.setAttribute('aria-hidden', 'true'); blank.append(...names.map((n) => el('span', '', n))); return blank; } // 還沒算好：只留位置
  const i = Math.min(names.length - 1, Math.floor(at)), part = at - i, near = part < .2 ? names[i - 1] : part > .8 ? names[i + 1] : '';
  const node = el('div', 'gr-scale'), tip = el('i'), says = tr`${what}約 ${names[i]}${near ? tr`，很靠近 ${near}` : ''}`;
  node.setAttribute('role', 'img');
  node.setAttribute('aria-label', says);
  node.title = note ? tr`${says}。${note}` : says;
  tip.style.left = `${100 * at / names.length}%`;
  node.append(tip, ...names.map((n, k) => { const e = el('span', '', n); if (k === i) e.dataset.on = ''; return e; }));
  return node;
}
/** 一種語言做到哪裡：每一級一格（色帶、名字、數字），格子不重做、只改內容。onPick(第幾格) 有給的才能按，選中的那一格用浮起來的底圈住（連數字一起）。
    set([{ state 'ok'｜'busy'｜'wait'｜'none', n 數字, say 給讀螢幕軟體的, hidden, on 選中 }], at 三角形指在第幾格的哪裡，沒有就不畫)。 */
export function rungs(names, what, onPick) {
  const node = el('div', 'gr-rungs'), tip = el('i'), cells = names.map((name, i) => {
    const cell = el(onPick ? 'button' : 'span', 'gr-rung'), n = el('span', 'gr-rung-n');
    cell.append(el('b'), el('span', '', name), n);
    if (onPick) { cell.type = 'button'; cell.setAttribute('role', 'radio'); cell.addEventListener('click', () => onPick(i)); }
    return { cell, n };
  });
  node.setAttribute('role', onPick ? 'radiogroup' : 'img');
  node.setAttribute('aria-label', what);
  node.append(tip, ...cells.map((c) => c.cell));
  return { node, set(list, at = null) {
    const shown = list.filter((x) => !x.hidden).length;
    tip.hidden = at === null;
    if (at !== null) tip.style.left = `${100 * at / shown}%`;
    list.forEach((x, i) => {
      const { cell, n } = cells[i];
      cell.hidden = !!x.hidden;
      cell.dataset.state = x.state;
      cell.toggleAttribute('data-on', !!x.on);
      reword(n, x.n);
      if (!onPick) return;
      cell.setAttribute('aria-checked', String(!!x.on));
      cell.setAttribute('aria-label', x.say);
      cell.title = x.say;
    });
    if (!onPick) { const say = list.find((x) => x.say)?.say ?? what; node.setAttribute('aria-label', say); node.title = say; }
  } };
}
/** 刻度尺：bar 整條就是一把尺，room＝中間放滑桿的那一格，slider＝第 1 頁到最後一頁（min 1、max 頁數、step 1；min 是 0 的是排隊的順序，zero＝第 0 格寫什麼）。
    刻度寫頁數，多久一條照寬度挑；只有這一段有刻度，箭頭與右邊的數字底下不畫。回傳的函式在頁數變了之後叫一次；它的 x(第幾格)＝那一格離 bar 的左邊多遠。 */
const RULER_PAD = 20, RULER_NEAREST = 6, RULER_WORDS = 24, RULER_STEPS = [1, 2, 5].flatMap((k) => [k, k * 10, k * 100, k * 1000, k * 1e4]).sort((a, b) => a - b); // PAD＝第 1 頁離格線多遠，樣式裡把手寬的一半
export function ruler(bar, room, slider, zero = '') {
  const pen = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), pin = el('i', 'gr-ruler-pin'), now = el('span', 'gr-ruler-now');
  pen.setAttribute('aria-hidden', 'true');
  bar.prepend(pen);
  room.append(pin, now);
  let on = false; // 還不知道有幾頁之前什麼都不畫
  pin.hidden = true;
  const draw = () => {
    if (!on) return;
    const left = room.offsetLeft + RULER_PAD, wide = room.offsetWidth - 2 * RULER_PAD, h = bar.offsetHeight, first = +slider.min, all = +slider.max, page = +slider.value;
    if (wide <= 0 || !h) return;
    const px = all > first ? wide / (all - first) : 0, x = (q) => Math.round(left + px * (q - first) - 0.5), digit = 8, say = (q) => (q ? String(q) : zero), long = (q) => (q ? String(q).length * digit : zero.length * 14), need = String(all).length * digit + RULER_WORDS;
    const big = RULER_STEPS.find((k) => px * k >= need) ?? all, small = RULER_STEPS.find((k) => big % k === 0 && px * k >= RULER_NEAREST) ?? big, at = x(page) + 0.5;
    draw.x = (q) => x(q) + 0.5;
    now.textContent = say(page);
    const mine = now.offsetWidth;
    pin.style.left = `${at - room.offsetLeft}px`;
    now.style.left = `${Math.max(0, Math.min(room.offsetWidth - mine, at - room.offsetLeft - mine / 2))}px`; // 頭尾往內推，不超出這一格
    const out = [], ends = [first, all], put = (q, kind) => out.push(`<rect x="${x(q)}" y="${h - { small: 9, big: 18 }[kind]}" width="1" height="${{ small: 9, big: 18 }[kind]}" data-${kind}=""/>`);
    const word = (q) => { const c = x(q) + 0.5, half = long(q) / 2 + 2; if (Math.abs(c - at) > half) out.push(`<text x="${c}" y="24">${say(q)}</text>`); };
    for (let q = small; px && q <= all; q += small) if (x(q) - x(first) >= RULER_NEAREST - 1 && x(all) - x(q) >= RULER_NEAREST - 1) put(q, q % big ? 'small' : 'big'); // 太靠近頭尾的不畫，不然黏成一條粗的
    for (let q = big; px && q < all; q += big) if (q > first && ends.every((e) => Math.abs(x(e) - x(q)) >= (long(e) + long(q)) / 2 + (first ? 12 : 6))) word(q);
    for (const q of new Set(ends)) { put(q, 'big'); word(q); }
    pen.innerHTML = out.join('');
  };
  new ResizeObserver(draw).observe(bar);
  // 滑鼠指著指標、或按著拖的時候才寫第幾頁。放開時手指已經離開，滑鼠還在就留著
  let held = false, near = false, keyed = false; // keyed：不看 :focus-visible，Firefox 點過之後再按方向鍵不算
  const tell = () => bar.toggleAttribute('data-told', on && (held || near || keyed));
  room.addEventListener('pointerdown', () => { held = true; keyed = false; tell(); });
  slider.addEventListener('keydown', () => { keyed = true; tell(); });
  slider.addEventListener('blur', () => { keyed = false; tell(); });
  for (const kind of ['pointerup', 'pointercancel']) addEventListener(kind, () => { held = false; tell(); });
  room.addEventListener('pointermove', (e) => { near = e.pointerType === 'mouse' && Math.abs(e.clientX - pin.getBoundingClientRect().left) <= RULER_PAD; tell(); });
  room.addEventListener('pointerleave', () => { near = false; tell(); });
  const again = () => { on = true; pin.hidden = false; draw(); };
  again.x = (q) => draw.x?.(q) ?? 0;
  return again;
}
/** 排第幾：對話框裡一把刻度尺（第 0 格＝現在做的），拖到第幾格就排第幾，放開才算。
    前一本的書名在尺的上面、後一本的在下面，各用一條細線接到自己那一格，不用另外寫「前」「後」。
    title＝這本的書名，words＝{ zero 第 0 格, slider 滑桿的名稱, prev, next 兩顆箭頭, at(n) 排第幾, top 排到最前面時上面寫什麼, end 排到最後面時下面寫什麼 }；
    now()＝[排第幾, [照順序的書名]]，不在排隊了給 null；onMove(n)＝放開之後。回傳 { event }，順序變了叫它重畫。 */
const LINE_STEP = 14, LINE_SLACK = 10; // 每一格至少多寬（放得下的話）、細線離指標至少多遠
export function lineup(title, words, now, onMove, onClose) {
  const d = dialog(title, () => { removeEventListener('resize', place); onClose?.(); }), said = el('div', 'gr-line-t'), bar = el('div', 'gr gr-ruler'), room = el('div', 'gr-ruler-room'), pick = el('input'), near = [el('div', 'gr-line-near'), el('div', 'gr-line-near')];
  let [at, names] = now(), held = false;
  d.node.classList.add('gr-line');
  Object.assign(pick, { type: 'range', min: 0, max: names.length - 1, step: 1, value: at });
  pick.setAttribute('aria-label', words.slider);
  const to = (n) => {
    n = Math.max(0, Math.min(names.length - 1, n));
    held = false;
    pick.value = n;
    if (n !== at) { names = [...names]; names.splice(n, 0, ...names.splice(at, 1)); at = n; onMove(n); } // 先照新的順序畫，不等回應
    paint();
  };
  const turn = (name, says, step) => { const b = icon(name, says, () => to(+pick.value + step)); b.className = 'gr-ruler-turn'; return b; };
  const prev = turn('left', words.prev, -1), next = turn('right', words.next, 1);
  for (const x of near) x.append(el('i'), el('span', 'gr-line1'));
  room.append(pick);
  bar.append(prev, room, next);
  d.node.append(said, near[0], bar, near[1]);
  const draw = ruler(bar, room, pick, words.zero);
  function paint() {
    const n = +pick.value, others = names.filter((_, i) => i !== at), last = names.length - 1;
    bar.classList.toggle('gr-dark', !!document.querySelector('body.gr-dark'));
    pick.setAttribute('aria-valuetext', [words.at(n), others[n - 1] ?? words.top, others[n] ?? words.end].join(', '));
    reword(said, words.at(n));
    setOff(prev, !n);
    setOff(next, n === last);
    draw();
    [[n - 1, others[n - 1], words.top], [n + 1, others[n], words.end]].forEach(([q, name, none], i) => {
      const [lead, text] = near[i].children, x = i ? Math.max(draw.x(q), draw.x(n) + LINE_SLACK) : Math.min(draw.x(q), draw.x(n) - LINE_SLACK);
      lead.hidden = name === undefined;
      text.toggleAttribute('data-none', name === undefined);
      text.textContent = name === undefined ? none : `${q || words.zero}\u2002${name}`;
      const want = name === undefined ? draw.x(n) - text.offsetWidth / 2 : x - LINE_SLACK;
      if (name !== undefined) lead.style.left = `${x}px`;
      text.style.left = `${Math.max(0, Math.min(near[i].offsetWidth - text.offsetWidth, want))}px`; // 靠右邊時往左推，線還是接在那一格
    });
  }
  /** 一格夠寬才拖得準：排的書多就拉長，最長到視窗。 */
  function place() { d.node.style.minWidth = `min(100vw - 32px, ${(names.length - 1) * LINE_STEP + 160}px)`; paint(); }
  addEventListener('resize', place);
  pick.addEventListener('input', () => { held = true; paint(); });
  pick.addEventListener('change', () => to(+pick.value));
  d.open();
  pick.focus({ preventScroll: true }); // 方向鍵馬上能用
  place();
  return { event() {
    const got = now();
    if (!got) { d.close(); return; } // 剛好做完，或在別的地方暫停了
    if (held) return; // 還在拖，等放開
    [at, names] = got;
    pick.max = names.length - 1;
    pick.value = at;
    place();
  } };
}
/** 提示：滑鼠移上去、鍵盤移到、或手指點一下就跳出來，點別的地方就收起來。回傳的函式設定要寫什麼。
    瀏覽器自己的 title 在手機、平板上叫不出來，所以自己畫；觸控點過之後瀏覽器會當成滑鼠一直停在上面，所以不能只靠 :hover。 */
let bubble = null, bubbleOf = null;
const hideHint = () => { bubble?.remove(); bubbleOf = null; };
export function hint(node) {
  let text = '';
  const show = () => {
    if (!text) return;
    if (!bubble) {
      bubble = el('div', 'gr-hint');
      bubble.setAttribute('role', 'tooltip');
      addEventListener('scroll', hideHint, true);
      addEventListener('keydown', (e) => { if (e.key === 'Escape') hideHint(); });
      document.addEventListener('pointerdown', (e) => { if (bubbleOf && !bubbleOf.contains(e.target)) hideHint(); });
    }
    bubble.textContent = text;
    bubbleOf = node;
    (node.closest('dialog') ?? node.closest('.gr')).append(bubble); // 顏色跟著那一塊的深淺
    const a = node.getBoundingClientRect(), b = bubble.getBoundingClientRect(), gap = 8;
    bubble.style.left = `${Math.max(gap, Math.min(innerWidth - b.width - gap, a.left + a.width / 2 - b.width / 2))}px`;
    bubble.style.top = `${a.top - b.height - gap >= gap ? a.top - b.height - gap : a.bottom + gap}px`;
  };
  node.classList.add('gr-hinted');
  node.tabIndex = 0;
  let finger = -Infinity; // 手指剛點過：接著來的 focus 是同一下，不能又打開一次
  node.addEventListener('pointerdown', (e) => { if (e.pointerType === 'mouse') return; finger = performance.now(); if (bubbleOf === node) hideHint(); else show(); });
  node.addEventListener('pointerenter', (e) => { if (e.pointerType === 'mouse') show(); });
  node.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') hideHint(); });
  node.addEventListener('focus', () => { if (performance.now() - finger > 700 && bubbleOf !== node) show(); });
  node.addEventListener('blur', () => { if (bubbleOf === node) hideHint(); });
  return (t) => { text = t; node.setAttribute('aria-label', t); if (bubbleOf === node) show(); };
}
/** 浮出的卡片：放平常收起來的東西，貼在 host 旁邊、箭頭指著 cover。滑鼠在 cover 上停一下、鍵盤移到 cover、或按 opener 就打開；
    離開 host（卡片算在裡面）、點外面、Esc 就收起來。內容放進 box；has()＝現在有沒有東西可以看，沒有就不打開；top()＝上面黏著的頁首到哪裡。
    收起來時是 display:none：最右邊那一本的卡片只是看不見的話，整頁還是會多出一截可以左右捲。 */
const PEEK_MS = 300, PEEK_EDGE = 8, PEEK_TIP = 20; // TIP＝箭頭離卡片上下緣至少多遠
let peeking = null, keyed = false;
export function peek(host, cover, opener, { has, top = () => 0 }) {
  const node = el('div', 'gr-peek'), box = el('div', 'gr-peek-in'), tip = el('i');
  let timer = 0;
  node.hidden = true;
  node.append(tip, box);
  host.append(node);
  const place = () => {
    const h = host.getBoundingClientRect(), c = cover.getBoundingClientRect(), w = node.offsetWidth, tall = node.offsetHeight, gap = 16;
    node.toggleAttribute('data-left', h.right + gap + w > document.documentElement.clientWidth - PEEK_EDGE && h.left - gap - w >= 0);
    const at = Math.max(top() + PEEK_EDGE, Math.min(h.top, innerHeight - PEEK_EDGE - tall)), mid = (Math.max(c.top, top()) + Math.min(c.bottom, innerHeight)) / 2; // 箭頭指著封面看得見的那一段的中間
    node.style.top = `${Math.round(at - h.top)}px`;
    tip.style.top = `${Math.round(Math.max(PEEK_TIP, Math.min(tall - PEEK_TIP, mid - at)))}px`;
  };
  const me = { host, close() { clearTimeout(timer); if (peeking === me) peeking = null; node.hidden = true; opener.setAttribute('aria-expanded', 'false'); }, open() {
    clearTimeout(timer);
    if (peeking === me || !has()) return;
    peeking?.close();
    peeking = me;
    node.hidden = false;
    opener.setAttribute('aria-expanded', 'true');
    place();
  } };
  for (const x of [cover, opener]) {
    x.addEventListener('pointerenter', (e) => { if (e.pointerType !== 'mouse') return; clearTimeout(timer); timer = setTimeout(me.open, PEEK_MS); });
    x.addEventListener('pointerleave', () => clearTimeout(timer));
  }
  host.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') me.close(); });
  cover.addEventListener('focus', () => { if (keyed) me.open(); });
  host.addEventListener('focusout', (e) => { if (e.relatedTarget && !host.contains(e.relatedTarget) && !e.relatedTarget.closest('dialog')) me.close(); });
  opener.addEventListener('click', () => { if (peeking === me) me.close(); else me.open(); });
  return { box, close: me.close, /** 內容變了：沒東西就收起來，長短變了重新放。 */ look() { if (peeking === me) { if (has()) place(); else me.close(); } } };
}
const beside = (e) => peeking && !document.querySelector('dialog[open]') && !(e.target instanceof Node && peeking.host.contains(e.target));
addEventListener('keydown', (e) => { keyed = true; if (e.key === 'Escape' && !document.querySelector('dialog[open]')) peeking?.close(); }, true);
addEventListener('pointerdown', (e) => { keyed = false; if (beside(e)) peeking.close(); }, true);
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
/** 狀態鈕：圓點＋現在怎樣＋右邊一個數字，按下去在下面打開一塊寫細節的（box）。點外面、Esc、焦點移開就收起來；打開著的時候內容照樣會更新，所以只改 box 裡面、不重做整塊。
    放在自己一格的 node 裡，多寬由頁面的格線決定。 */
export function teller(label) {
  const node = el('div', 'gr-teller'), b = el('button', 'gr-btn gr-raised'), text = el('span', 'gr-line1'), tail = el('span', 'gr-teller-n'), box = el('div', 'gr-panel');
  b.type = 'button';
  b.setAttribute('aria-haspopup', 'dialog');
  b.append(el('span', 'gr-dot'), text, tail);
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', label);
  node.append(b, box);
  const open = (on) => { box.hidden = !on; b.setAttribute('aria-expanded', String(on)); };
  open(false);
  b.addEventListener('click', () => open(box.hidden));
  addEventListener('pointerdown', (e) => { if (!box.hidden && !(e.target instanceof Node && node.contains(e.target))) open(false); }, true);
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && !box.hidden && !document.querySelector('dialog[open]')) { open(false); b.focus(); } }, true);
  node.addEventListener('focusout', (e) => { if (e.relatedTarget && !node.contains(e.relatedTarget)) open(false); });
  return { node, box, set(state, says, n = '') { b.dataset.state = state; reword(text, says); reword(tail, n); b.setAttribute('aria-label', [label, says, n].filter(Boolean).join(' ')); } };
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
  return { node: box, set, button: (v) => buttons.find(([k]) => k === v)[1], off(on, why = '') { for (const [, b] of buttons) setOff(b, on, why); } };
}
/** 可以選好幾個的一組：options＝[[值, 字]…]，chosen＝選了哪幾個。字比分段選項長、數量多時用。 */
export function several(options, chosen, onChange, label) {
  const box = el('div', 'gr-picks'), on = new Set(chosen);
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', label);
  for (const [v, text] of options) {
    const b = btn(text, () => { if (on.has(v)) on.delete(v); else on.add(v); b.setAttribute('aria-pressed', String(on.has(v))); onChange(options.map(([k]) => k).filter((k) => on.has(k))); });
    b.setAttribute('aria-pressed', String(on.has(v)));
    box.append(b);
  }
  return { node: box };
}
/** 打勾的清單，分大項：一次選好、按了下面的按鈕才算數時用（馬上生效的用 toggle）。
    groups＝[{ name, items: [{ key, name, notes 下面的說明一句一格, off 不能勾的原因 }] }]；只有一項而且同名的不另外寫大項。勾大項＝底下全部。 */
export function ticks(groups, chosen, onChange, label) {
  const box = el('div', 'gr-ticks'), on = new Set(chosen), heads = [];
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', label);
  const row = (name, notes, press) => {
    const b = el('button', 'gr-tick'), text = el('span');
    b.type = 'button';
    b.setAttribute('role', 'checkbox');
    text.append(el('span', '', name));
    if (notes.length) { const more = el('span', 'gr-sm'); more.append(...notes.map((x) => el('span', '', x))); text.append(more); }
    b.append(el('i'), text);
    b.addEventListener('click', () => { if (off(b)) return; press(); for (const paint of heads) paint(); onChange([...on]); });
    return b;
  };
  for (const { name, items } of groups) {
    const part = el('div'), free = items.filter((x) => !x.off), rows = [], all = () => free.length > 0 && free.every((x) => on.has(x.key));
    if (items.length > 1 || items[0].name !== name) {
      const head = row(name, [], () => { const v = !all(); for (const x of free) if (v) on.add(x.key); else on.delete(x.key); });
      if (!free.length) setOff(head, true, items[0].off);
      heads.push(() => head.setAttribute('aria-checked', all() ? 'true' : free.some((x) => on.has(x.key)) ? 'mixed' : 'false'));
      part.append(head);
    }
    for (const x of items) {
      const b = row(x.name, x.off ? [x.off] : x.notes ?? [], () => { if (on.has(x.key)) on.delete(x.key); else on.add(x.key); });
      b.dataset.key = x.key;
      if (part.firstChild) b.classList.add('gr-under');
      if (x.off) setOff(b, true, x.off);
      heads.push(() => b.setAttribute('aria-checked', String(on.has(x.key))));
      rows.push(b);
    }
    part.append(...rows);
    box.append(part);
  }
  for (const paint of heads) paint();
  return { node: box };
}
const DO = { c: 'M4 8h14l-4-4M20 16H6l4 4', a: 'M12 5v14M5 12h14', s: 'M6 9h12M6 15h12', x: 'M6 6l12 12M18 6 6 18' };
const doing = (k) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${DO[k]}"/></svg>`;
/** 分支圖：全部 → 大類 → 一格一格，每一層都能勾，勾上面的一次管底下全部。groups＝[{ name, items: [{ key, name, off 不能勾的原因, state, say }] }]。
    有 state（c 不同、a 這台沒有、s 一樣）的是匯入：每一格寫出會怎樣，按一下改成忽略；words＝{ c, a, s, x } 每一種 [格子裡的字, 圖例的說明]，回傳的 key 是圖例。onAt(那一格)＝指著、按了哪一格。 */
export function tree(title, groups, onChange, label, { words = null, onAt = () => {} } = {}) {
  const box = el('div', `gr-tree${words ? ' gr-tree-in' : ''}`), cats = el('div', 'gr-tree-cats'), free = groups.flatMap((g) => g.items).filter((x) => !x.off), on = new Set(free.map((x) => x.key)), paints = [];
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', label);
  const node = (name, cls, press, off) => {
    const b = el('button', cls);
    b.type = 'button';
    b.setAttribute('role', 'checkbox');
    b.append(el('i'), el('span', '', name));
    if (off) setOff(b, true, off);
    b.addEventListener('click', () => { if (b.getAttribute('aria-disabled') === 'true') return; press(); for (const paint of paints) paint(); onChange([...on]); });
    return b;
  };
  const many = (name, items, cls) => {
    const some = items.filter((x) => !x.off), all = () => some.length > 0 && some.every((x) => on.has(x.key));
    const b = node(name, cls, () => { const v = !all(); for (const x of some) if (v) on.add(x.key); else on.delete(x.key); }, some.length ? '' : items[0].off);
    paints.push(() => { b.setAttribute('aria-checked', all() ? 'true' : some.some((x) => on.has(x.key)) ? 'mixed' : 'false'); });
    return b;
  };
  for (const { name, items } of groups) {
    const cat = el('div', 'gr-tree-cat'), leaves = el('div', 'gr-tree-leaves');
    for (const x of items) {
      const b = node(x.name, 'gr-leaf', () => { if (on.has(x.key)) on.delete(x.key); else on.add(x.key); }, x.off), told = words && el('em');
      b.dataset.key = x.key;
      if (told) b.append(told);
      for (const kind of ['pointerenter', 'focus', 'click']) b.addEventListener(kind, () => onAt(x));
      paints.push(() => {
        const mine = on.has(x.key), now = words && (mine || x.off ? x.state : 'x');
        b.setAttribute('aria-checked', String(mine));
        if (words && b.dataset.state !== now) { b.dataset.state = now; told.innerHTML = doing(now); told.append(words[now][0]); }
      });
      leaves.append(b);
    }
    cat.append(many(name, items, 'gr-node'), leaves);
    paints.push(() => { cat.dataset.off = String(!items.some((x) => on.has(x.key))); });
    cats.append(cat);
  }
  const root = el('div', 'gr-tree-root');
  root.append(many(title, free.length ? free : groups[0].items, 'gr-node'));
  box.append(root, cats);
  const key = el('div', 'gr-key');
  for (const [k, [, text]] of Object.entries(words ?? {})) {
    const s = el('span'), n = el('span');
    s.dataset.state = k;
    s.innerHTML = doing(k);
    s.append(text, n);
    paints.push(() => reword(n, String(box.querySelectorAll(`.gr-leaf[data-state=${k}]`).length)));
    key.append(s);
  }
  for (const paint of paints) paint();
  return { node: box, key };
}
export function toggle(value, onChange, label) {
  const b = el('button', 'gr-sw');
  b.type = 'button';
  b.setAttribute('role', 'switch');
  b.setAttribute('aria-label', label);
  b.append(el('span'));
  const set = (v) => b.setAttribute('aria-checked', String(!!v));
  b.addEventListener('click', () => { if (off(b)) return; const v = b.getAttribute('aria-checked') !== 'true'; set(v); onChange(v); });
  set(value);
  return { node: b, set, off: (on, why) => setOff(b, on, why) };
}

const ICON = { bang: 'M12 4.5V14M12 19v.01', left: 'm14 7-5 5 5 5', right: 'm10 7 5 5-5 5', minus: 'M5 12h14', plus: 'M12 5v14M5 12h14', check: 'm5 12.5 4.5 4.5L19 7.5', close: 'M6 6l12 12M18 6 6 18', trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5', undo: 'M8 5 4 9l4 4M4 9h10a5 5 0 0 1 0 10H9', tune: 'M4 8h8M18 8h2M4 16h2M12 16h8M15 5.5v5M9 13.5v5', play: 'M8 5.5v13l10.5-6.5z', pause: 'M8.5 6v12M15.5 6v12' };
const FULL = new Set(['play']), BOLD = { bang: 2.6 }; // 實心的、線條要粗一點才看得清楚的
const picture = (name) => `<svg viewBox="0 0 24 24" width="16" height="16" fill="${FULL.has(name) ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="${BOLD[name] ?? 2}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICON[name]}"/></svg>`;
export function icon(name, label, onClick, cls = 'gr-raised') {
  const b = el('button', `gr-icon ${cls}`);
  b.type = 'button';
  b.innerHTML = picture(name);
  b.setAttribute('aria-label', label);
  b.title = label;
  b.addEventListener('click', (e) => { if (!off(b)) onClick?.(e); });
  return b;
}
/** 閱讀頁工具列上的圖示鈕：沒有框，滑鼠移上去才有淺底。svg＝整張圖（20×20）；閱讀器自己的那幾顆先拿空的（圖示、名稱、做什麼由它填）。 */
export function tool(svg = '', label = '', onClick) {
  const b = el('button', 'gr-tool');
  b.type = 'button';
  b.innerHTML = svg;
  if (label) { b.setAttribute('aria-label', label); b.title = label; }
  if (onClick) b.addEventListener('click', onClick);
  return b;
}
/** 圖示鈕換一張圖（▶ ⇄ ⏸）。元素留著只改內容，按下去到放開之間換掉的話不算按到。 */
export function reicon(b, name, label) {
  const path = b.querySelector('path');
  if (path.getAttribute('d') !== ICON[name]) { path.setAttribute('d', ICON[name]); path.parentNode.setAttribute('fill', FULL.has(name) ? 'currentColor' : 'none'); }
  b.dataset.icon = name;
  b.setAttribute('aria-label', label);
  if (!off(b)) b.title = label;
}
/** 三格合成一條（書架上的狀態）：左邊設定、中間現在怎樣（能調整的時候才按得動）、右邊開始或暫停。位置固定，每一本都對得齊。 */
export function trio(set, go, onNow) {
  const node = el('div', 'gr-trio gr-raised'), b = el('button', 'gr-trio-now'), text = el('span', 'gr-line1');
  b.type = 'button';
  b.append(text);
  b.addEventListener('click', () => { if (!off(b)) onNow(); });
  set.className = 'gr-trio-set';
  go.className = 'gr-trio-go';
  node.append(set, b, go);
  return { node, now: b, text };
}
/** 讀到哪裡：封面底邊的色帶。沒讀過的不畫。 */
export function readBand(percent) {
  const node = el('span', 'gr-band-read'), bar = el('i');
  node.hidden = !percent;
  bar.style.width = `${percent}%`;
  node.append(bar);
  return node;
}
/** 國旗，放在語言名稱前面。country＝國碼（ui/flags/ 裡有的），沒有就寫語言代碼。Windows 的 Chrome 不畫國旗表情符號，所以用圖檔。 */
export function flag(country, code) {
  const e = country ? el('img', 'gr-flag') : el('span', 'gr-flag', code.slice(0, 2).toUpperCase());
  if (country) { e.src = `/ui/flags/${country}.svg`; e.alt = ''; }
  return e;
}
/** 清單裡名稱那一行，前面帶國旗；下面的說明跟國旗一樣從最左邊開始。 */
export function named(mark, text) {
  const e = el('div', 'gr-named');
  e.append(mark, el('span', '', text));
  return e;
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
  let stopped = false;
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
    less.setAttribute('aria-disabled', String(stopped || v <= min));
    more.setAttribute('aria-disabled', String(stopped || v >= max));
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
  return { node: box, set, /** 停用：滑鼠移上去看得到原因。 */ off(on, why = '') { stopped = !!on; input.disabled = stopped; box.toggleAttribute('data-off', stopped); box.title = stopped ? why : ''; set(value); } };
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
/** 分類多的對話框：寬的時候左邊分類、右邊內容；窄的時候先列分類，點進去看內容。names：[[代碼, 名稱]…]，null 是一條分隔線。box.node 是對話框或側邊面板。
    pane(代碼) 是那一類的內容；全部都留在頁面上，只藏起來，所以看不見的那幾類照樣可以更新。 */
export function sides(box, names, at) {
  const d = box.node, body = el('div', 'gr-sides'), nav = el('nav', 'gr-sides-nav'), room = el('div', 'gr-sides-room'), panes = {}, buttons = {}, slim = matchMedia(NARROW);
  const back = el('button', 'gr-sides-back'), title = d.querySelector('h2'), all = title.textContent;
  nav.setAttribute('aria-label', all);
  back.type = 'button';
  back.append(el('i', 'gr-chev'), el('span', '', all));
  for (const one of names) {
    if (!one) { nav.append(el('i', 'gr-sides-line')); continue; }
    const [key, name] = one, b = buttons[key] = el('button', 'gr-sides-item');
    b.type = 'button';
    b.dataset.at = key;
    b.append(el('span', '', name), el('i', 'gr-chev'));
    b.addEventListener('click', () => go(key));
    nav.append(b);
    panes[key] = el('div', 'gr-sides-pane');
    room.append(panes[key]);
  }
  room.prepend(back);
  body.append(nav, room);
  d.append(body);
  d.classList.add('gr-sided');
  /** 窄的時候進到哪一類，標題就寫那一類。 */
  function name() {
    const k = d.hasAttribute('data-in') && slim.matches && Object.keys(panes).find((x) => !panes[x].hidden);
    title.textContent = k ? buttons[k].textContent : all;
  }
  slim.addEventListener?.('change', name);
  /** inside＝窄的時候要不要直接進到內容。 */
  function go(key, inside = true) {
    for (const k in panes) { panes[k].hidden = k !== key; buttons[k].setAttribute('aria-current', String(k === key)); }
    d.toggleAttribute('data-in', inside);
    name();
    room.scrollTop = 0;
    if (inside && slim.matches) back.focus({ preventScroll: true });
  }
  back.addEventListener('click', () => { const k = Object.keys(panes).find((x) => !panes[x].hidden); d.removeAttribute('data-in'); name(); buttons[k].focus(); });
  go(panes[at] ? at : names[0][0], !!panes[at]);
  return { nav, pane: (key) => panes[key], go, get at() { return Object.keys(panes).find((x) => !panes[x].hidden); }, /** 窄的時候回到分類那一頁。 */ top() { d.removeAttribute('data-in'); name(); } };
}
const NARROW = '(max-width:719px)'; // 跟 gr-ui.css 的 .gr-sided 同一個寬度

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

// 下拉選單：頁面照樣放 <select>（標籤、鍵盤、讀值都是它），只有展開的清單換成自己畫的——瀏覽器畫的那一塊改不了外框與顏色。
// 掛一次就對所有 .gr 裡的有效，閱讀器自己的選單也是。清單放在最上層（對話框裡就放進那個對話框）。
const TAP_PX = 10, JUMP_MS = 700, EDGE = 8;
let menu = null;
const picks = (t) => { const s = t instanceof Element ? t.closest('select') : null; return s && !s.disabled && !s.multiple && s.closest('.gr') ? s : null; };
function openMenu(from) {
  closeMenu();
  const box = el('div', 'gr gr-menu'), home = from.closest('dialog[open]') ?? document.body, items = [];
  box.setAttribute('role', 'listbox');
  box.setAttribute('aria-label', from.getAttribute('aria-label') || from.labels?.[0]?.textContent || '');
  box.classList.toggle('gr-dark', !!from.closest('.gr-dark'));
  box.tabIndex = -1;
  const add = (o) => {
    if (o.hidden) return;
    const e = el('div', 'gr-menu-item', o.label);
    e.id = `gr-menu-${items.length}`;
    e.setAttribute('role', 'option');
    e.setAttribute('aria-selected', String(o.selected));
    if (o.disabled || o.parentElement.disabled) e.setAttribute('aria-disabled', 'true');
    if (o.title) e.title = o.title;
    items.push({ o, e });
    box.append(e);
  };
  for (const c of from.children) if (c.tagName === 'OPTGROUP') { box.append(el('div', 'gr-menu-name', c.label)); [...c.children].forEach(add); } else add(c);
  const m = menu = { from, box, items, at: -1, typed: '', when: 0 };
  home.append(box);
  // 至少跟按鈕一樣寬；往下放，下面放不下而上面比較空就往上；太多就在裡面捲
  const r = from.getBoundingClientRect(), w = document.documentElement.clientWidth, h = innerHeight, below = h - r.bottom - 4 - EDGE, above = r.top - 4 - EDGE;
  box.style.minWidth = `${r.width}px`;
  const size = box.getBoundingClientRect(), up = size.height > below && above > below;
  box.style.maxHeight = `${Math.max(80, up ? above : below)}px`;
  box.style.left = `${Math.max(EDGE, Math.min(r.left, w - EDGE - size.width))}px`;
  box.style.top = `${up ? Math.max(EDGE, r.top - 4 - size.height) : r.bottom + 4}px`;
  from.setAttribute('aria-expanded', 'true');
  box.focus({ preventScroll: true });
  walk(m, Math.max(0, items.findIndex((x) => x.o.selected)));
}
function closeMenu(back = true) {
  const m = menu;
  if (!m) return;
  menu = null;
  m.box.remove();
  m.from.removeAttribute('aria-expanded');
  if (back && m.from.isConnected) m.from.focus({ preventScroll: true });
}
const dead = (x) => x.e.getAttribute('aria-disabled') === 'true';
function walk(m, i) {
  if (!m.items[i]) return;
  m.items[m.at]?.e.classList.remove('gr-at');
  m.at = i;
  const { e } = m.items[i], b = m.box;
  e.classList.add('gr-at');
  b.setAttribute('aria-activedescendant', e.id);
  if (e.offsetTop < b.scrollTop) b.scrollTop = i ? e.offsetTop : 0;
  else if (e.offsetTop + e.offsetHeight > b.scrollTop + b.clientHeight) b.scrollTop = e.offsetTop + e.offsetHeight - b.clientHeight + 4;
}
/** 往 d 的方向找下一個能選的。 */
const step = (m, i, d) => { for (let k = i + d; m.items[k]; k += d) if (!dead(m.items[k])) return walk(m, k); };
function take(m, i) {
  const x = m.items[i];
  if (!x || dead(x)) return;
  const { from } = m, was = from.selectedIndex;
  closeMenu();
  if (!from.isConnected || x.o.index === was) return;
  from.selectedIndex = x.o.index;
  from.dispatchEvent(new Event('input', { bubbles: true }));
  from.dispatchEvent(new Event('change', { bubbles: true }));
}
function menuKey(e) {
  const m = menu, k = e.key;
  if (k === 'Tab') return closeMenu(); // 焦點先回到選單，再照原本的順序往下一個
  if (e.ctrlKey || e.metaKey) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  if (k === 'Escape' || e.altKey && k === 'ArrowUp') closeMenu();
  else if (k === 'Enter' || k === ' ' && !(m.typed && e.timeStamp - m.when < JUMP_MS)) take(m, m.at);
  else if (k === 'ArrowDown') step(m, m.at, 1);
  else if (k === 'ArrowUp') step(m, m.at, -1);
  else if (k === 'Home') step(m, -1, 1);
  else if (k === 'End') step(m, m.items.length, -1);
  else if (k.length === 1) {
    m.typed = (e.timeStamp - m.when < JUMP_MS ? m.typed : '') + k.toLowerCase();
    m.when = e.timeStamp;
    const n = m.items.length, one = m.typed.length === 1 ? 1 : 0; // 同一個字母一直按：往下一個
    for (let j = one; j < n + one; j++) { const i = (m.at + j) % n; if (!dead(m.items[i]) && m.items[i].o.label.trim().toLowerCase().startsWith(m.typed)) return walk(m, i); }
  }
}
// 清單上的事件不讓別人聽到（閱讀器看到面板外的點擊會把面板關掉）；清單開著時點外面只關清單
let finger = null, eaten = false;
const on = (type, fn) => addEventListener(type, fn, { capture: true, passive: false });
const mine = (e) => menu && e.target instanceof Node && menu.box.contains(e.target);
const row = (e) => menu.items.findIndex((x) => x.e.contains(e.target));
const eat = (e) => { e.preventDefault(); e.stopImmediatePropagation(); };
on('pointerdown', (e) => {
  eaten = false;
  if (!menu) return;
  if (mine(e)) return e.stopImmediatePropagation();
  eaten = true;
  e.stopImmediatePropagation();
});
on('mousedown', (e) => {
  if (mine(e)) return eat(e);
  if (eaten) { eat(e); return closeMenu(); }
  const s = e.button ? null : picks(e.target);
  if (s) { e.preventDefault(); openMenu(s); }
});
on('gr:open', (e) => { const s = picks(e.target); if (s) openMenu(s); }); // 選了一項之後換了內容，馬上再打開讓人接著選
on('pointerup', (e) => { if (mine(e) || eaten) e.stopImmediatePropagation(); });
on('mouseup', (e) => { if (mine(e) || eaten) e.stopImmediatePropagation(); });
on('click', (e) => {
  if (mine(e)) { eat(e); return take(menu, row(e)); }
  if (eaten) { eaten = false; eat(e); closeMenu(); }
});
on('pointermove', (e) => { if (mine(e) && e.pointerType === 'mouse') { const i = row(e); if (i >= 0 && i !== menu.at && !dead(menu.items[i])) walk(menu, i); } });
// 手指：iOS 在點完之後才開系統的選單，攔住 touchend 就不會開；滑動的不算
on('touchstart', (e) => { const t = e.touches[0]; finger = e.touches.length === 1 && !eaten && picks(e.target) ? { x: t.clientX, y: t.clientY } : null; if (mine(e) || eaten) e.stopImmediatePropagation(); });
on('touchmove', (e) => { const t = e.touches[0]; if (finger && Math.hypot(t.clientX - finger.x, t.clientY - finger.y) > TAP_PX) finger = null; if (mine(e)) e.stopImmediatePropagation(); });
on('touchend', (e) => {
  if (mine(e)) return e.stopImmediatePropagation();
  if (eaten) { eat(e); eaten = false; return closeMenu(); }
  const s = finger && picks(e.target);
  finger = null;
  if (s) { e.preventDefault(); openMenu(s); }
});
on('keydown', (e) => {
  if (menu) return menuKey(e);
  const s = picks(e.target);
  if (s && !e.ctrlKey && !e.metaKey && (['Enter', ' ', 'ArrowDown', 'ArrowUp', 'F4'].includes(e.key))) { eat(e); openMenu(s); }
});
on('keyup', (e) => { if (menu || picks(e.target) && e.key === ' ') eat(e); });
on('cancel', (e) => { if (menu) { eat(e); closeMenu(); } });
on('scroll', (e) => { if (menu && !mine(e)) closeMenu(false); });
addEventListener('resize', () => closeMenu(false));
addEventListener('blur', (e) => { if (e.target === window) closeMenu(false); });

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
