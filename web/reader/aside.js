// 閱讀頁左邊的目錄與搜尋、書籤的清單與卡片，還有閱讀器會跳出來的對話框與短訊息：全部用設計系統的元件畫。
// 要做什麼（跳到哪裡、存書籤、搜尋）都是閱讀器的，它把函式交過來，見 make_reader.py 的 SWAPS。
// cwfm- 開頭的名稱是閱讀器拿來找東西的，不管外觀；外觀在 gr-ui.css「閱讀頁的側邊面板」。
import { btn, dialog, el, icon, seg, toaster } from '/ui/gr-ui.js';
import { side } from '/ui/gr-form.js';
import { tr } from '/ui/text.js';

export { askName, sure } from '/ui/gr-form.js';

const html = document.documentElement, worn = new Set(), LONG = 4; // 按鈕一格放得下四個字
const dark = () => { for (const n of worn) n.classList.toggle('gr-dark', html.dataset.cwfmScheme === 'dark'); };
const wear = (n) => { worn.add(n); dark(); return n; };
new MutationObserver(dark).observe(html, { attributes: true, attributeFilter: ['data-cwfm-scheme'] });

/** 閱讀器工具列上的圖示鈕與一組圖示鈕，用我們的元件。 */
export { tool } from '/ui/gr-ui.js';
export const tools = (node, float) => { node.classList.add('gr-tools'); if (float) { node.classList.add('gr', 'gr-float'); wear(node); } };
const picture = (node, svg) => { node.innerHTML = svg; return node; };
const button = (text, on) => btn(text, on, { wide: text.length > LONG && !html.hasAttribute('data-wide') });
const acts = (...list) => { const row = el('div', 'gr-acts'); row.append(...list); return row; };
const main = (b) => { b.dataset.main = ''; return b; };

// ---- 短訊息、對話框 ----
let toast = null;
/** 剛才做了什麼。back＝可以復原，按了就叫它。 */
export function say(text, back) {
  toast ??= toaster();
  toast.node.classList.add('gr');
  document.body.append(wear(toast.node));
  toast.say(text, back ? { button: btn(tr`復原`, () => { toast.hide(); back(); }) } : { ms: 2400 });
}
export const tell = (title, text) => new Promise((done) => {
  const d = dialog(title, done);
  d.node.classList.add('gr-slim4');
  d.node.append(el('div', 'gr-say', text), acts(main(btn(tr`知道了`, () => d.close()))));
  d.open();
});
/** 加入或編輯書籤。mark＝{ excerpt, name, note }，call(寫好的) 給沒取名時的名稱。回傳改好的，取消是 null。 */
export const markForm = (title, mark, call) => new Promise((done) => {
  let out = null, { excerpt = '' } = mark;
  const full = !!document.fullscreenElement;
  const d = dialog(title, () => {
    if (full && !document.fullscreenElement) html.requestFullscreen?.()?.catch?.((e) => console.error('[gr] 回到全螢幕', e)); // Esc 會連全螢幕一起離開
    done(out);
  });
  const field = (name, input) => { const f = el('div', 'gr-field'), l = el('label', '', name); input.id = l.htmlFor = `gr-mark-${Math.random().toString(36).slice(2)}`; f.append(l, input); return f; };
  const name = el('input', 'gr-input'), note = el('textarea', 'gr-area'), quote = el('div', 'gr-row gr-quote');
  name.type = 'text';
  name.value = mark.name || '';
  note.value = mark.note || '';
  note.placeholder = window.__gr.said.bm_placeholder_note;
  const hint = () => { name.placeholder = call({ note: note.value, excerpt }); };
  const keep = () => { out = { name: name.value.trim(), note: note.value.trim(), excerpt }; d.close(); };
  if (excerpt) {
    quote.append(el('blockquote', '', excerpt), icon('close', tr`不要這段摘錄`, () => { excerpt = ''; quote.remove(); hint(); name.focus(); }));
    d.node.append(quote);
  }
  note.addEventListener('input', hint);
  name.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); keep(); } });
  hint();
  d.node.classList.add('gr-slim4', 'read-mark');
  d.node.append(field(tr`名稱`, name), field(window.__gr.said.bm_label_note, note), acts(main(btn(tr`儲存`, keep)), btn(tr`取消`, () => d.close())));
  d.open();
  name.focus();
});
/** 從單詞本來看一眼：不動閱讀進度的那一條。 */
export function preview(text, go, on) {
  const bar = wear(el('div', 'gr gr-toast cwfm-preview-bar'));
  bar.append(el('span', '', text), button(go, on));
  return bar;
}

// ---- 側邊面板 ----
function panel(title, close, name) {
  const { node, head } = side(title, 'left', close);
  node.classList.add('cwfm-panel', name);
  node.dataset.cwfmOwned = 'true';
  head.classList.add('cwfm-panel-header');
  return wear(node);
}
/** 目錄。tree＝閱讀器畫好的樹（沒有目錄就沒有給）。 */
export function contents(close, tree) {
  const node = panel(tr`目錄`, close, 'read-toc');
  if (!tree) { node.append(el('div', 'gr-sm gr-none cwfm-empty-hint', window.__gr.said.txt_no_toc)); return node; }
  tree.classList.add('cwfm-toc-view', 'gr-toc');
  // 沒有可以展開的章節：字直接從最左邊開始；有的話最左邊那一欄留給三角形
  const flat = () => tree.classList.toggle('gr-flat', !tree.querySelector('[role=treeitem]>svg'));
  flat();
  new MutationObserver(flat).observe(tree, { childList: true });
  node.append(tree);
  return node;
}
/** 目錄上面那一排：要列出哪幾種，最後是匯出。kinds＝[代號, 名稱, 圖示]。 */
export function filter(kinds, onPick, exportText, onExport) {
  const node = el('div', 'gr-picks gr-toc-picks');
  for (const [key, name, svg] of kinds) {
    const b = picture(btn('', () => onPick(key, name)), svg);
    b.dataset.key = key;
    b.title = name;
    b.setAttribute('aria-label', name);
    b.append(el('span', 'cwfm-chip-count'));
    node.append(b);
  }
  node.append(btn(exportText, onExport));
  return node;
}
/** 目錄裡的一個書籤：按了跳過去，右邊那顆打開卡片。 */
export function markRow({ id, type, name, when, svg, on }, go, open) {
  const row = el('div', 'cwfm-bm-row gr-markrow'), b = el('button', 'gr-hit'), more = icon('right', tr`展開`, (e) => { e.stopPropagation(); open(); }, '');
  Object.assign(row.dataset, { type, id });
  row.classList.toggle('cwfm-bm-active', on);
  more.classList.add('cwfm-bm-exp');
  b.type = 'button';
  b.append(picture(el('i', 'gr-badge'), svg), el('span', 'gr-line1', name), el('span', 'gr-sm', when));
  b.addEventListener('click', go);
  row.append(b, more);
  return row;
}
/** 書籤的卡片。按鈕跟整句、單字的卡片一樣：〔移除〕永遠在右下角。 */
export function markCard({ type, svg, name, about, excerpt, note, when }, close, { go, edit, link, drop }) {
  const said = window.__gr.said, node = wear(el('div', 'gr cwfm-bm-card gr-markcard')), box = el('div', 'gr-markcard-in'), head = el('div', 'gr-row'), what = el('div', 'gr-markcard-name'), body = el('div', 'cwfm-card-body');
  node.dataset.type = type;
  node.dataset.cwfmOwned = 'true';
  what.append(el('div', 'gr-t-sec', name), el('div', 'gr-sm', about));
  head.append(picture(el('i', 'gr-badge'), svg), what, icon('close', tr`關閉`, close));
  if (excerpt) body.append(el('blockquote', '', excerpt));
  if (note) body.append(el('div', 'gr-say', note));
  body.append(el('div', 'gr-sm', when));
  const last = button(said.bm_delete, drop);
  last.classList.add('gr-end');
  box.append(head, body, acts(main(button(said.bm_go, go)), button(said.bm_edit, edit), button(said.bm_copy_link, link), last));
  node.append(el('i'), box);
  return node;
}
/** 箭頭指著哪裡：閱讀器算好位置，at＝{ edge: left／top／bottom, pos }。 */
export function arrow(node, at) {
  const i = node?.querySelector(':scope>i');
  if (!i || !at) return;
  i.dataset.edge = at.edge;
  i.style.left = at.edge === 'left' ? '' : `${at.pos}px`;
  i.style.top = at.edge === 'left' ? `${at.pos}px` : '';
}

// ---- 搜尋 ----
/** 搜尋的面板。閱讀器自己填結果與筆數，要用到的元素照它的名稱交回去。 */
export function search(close, { onType, onEnter, onStep, onScope }) {
  const said = window.__gr.said, node = panel(tr`搜尋`, close, 'cwfm-search-panel'), top = el('div', 'gr-find-top');
  const input = el('input', 'gr-input'), found = el('div', 'gr-found'), count = el('span', 'gr-sm'), status = el('div', 'gr-sm'), scope = seg([['all', said.search_all], ['text', said.search_text], ['bm', said.search_bm]], 'all', onScope), scopeBtns = {}, results = el('div', 'gr-found-list');
  input.type = 'search';
  input.placeholder = said.search_placeholder;
  input.setAttribute('aria-label', tr`搜尋`);
  input.addEventListener('input', () => onType(input.value));
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !input.value) return; // 空的再按一次才關面板
    if (e.key === 'Enter' && !e.isComposing) onEnter(input.value, e.shiftKey ? -1 : 1);
    if (e.key === 'Escape') { e.preventDefault(); input.value = ''; onType(''); }
    e.stopPropagation();
  });
  scope.node.classList.add('gr-full');
  scope.node.setAttribute('aria-label', tr`找哪裡`);
  for (const k of ['all', 'text', 'bm']) { scopeBtns[k] = scope.button(k); scopeBtns[k].append(el('span', 'cwfm-chip-count')); }
  const prev = btn(said.search_prev, () => onStep(-1)), next = btn(said.search_next, () => onStep(1));
  status.setAttribute('role', 'status');
  found.append(count, prev, next, status); // 三欄跟上面的三個選項同寬，共幾筆自己一行
  top.append(input, scope.node, found);
  node.append(top, results);
  document.body.append(node);
  return { panel: node, input, prev, next, count, status, results, scopeBtns, emptyEl: el('div', 'gr-sm gr-none') };
}
/** 搜尋結果的一筆。words 是閱讀器已經處理過的 HTML（書的字都跳脫過，只有 <mark>）。 */
export function hit(cls, words, meta, on) {
  const b = el('button', `gr-hit cwfm-search-hit ${cls}`), text = el('span');
  b.type = 'button';
  text.innerHTML = words;
  b.append(text, ...(meta ? [el('span', 'gr-sm', meta)] : []));
  b.addEventListener('click', on);
  return b;
}
