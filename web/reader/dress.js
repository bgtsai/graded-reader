// 閱讀器自己開的東西（對話框、目錄與書籤、搜尋、書籤卡片、下方短訊息、預覽列）換成設計系統的元件：
// 只換 class 與排列，按下去做的事都還是閱讀器原本的（它拿的是變數，不是用 class 找）。外觀在 ui/gr-ui.css 最後一段。
import { el } from '/ui/gr-ui.js';

const LONG = 4; // 按鈕一格放得下四個字，多的用兩格

function button(b, main) {
  b.className = `gr-btn gr-raised${b.textContent.trim().length > LONG && !document.documentElement.hasAttribute('data-wide') ? ' gr-btn2' : ''}`;
  b.querySelector('svg')?.remove(); // 對話框的按鈕只寫字
  if (main) b.dataset.main = '';
  return b;
}

/** 對話框：標題、一格一格的欄位、最下面一排按鈕（主要的在最左，取消在最右）。 */
function box(overlay) {
  const node = overlay.querySelector('.cwfm-confirm-box');
  if (!node) return;
  node.className = 'gr-dialog';
  node.setAttribute('role', 'dialog');
  const title = node.querySelector('h4');
  title.className = 'gr-t-page';
  node.setAttribute('aria-label', title.textContent);
  for (const p of node.querySelectorAll(':scope>p')) p.className = 'gr-say';
  for (const i of node.querySelectorAll('input[type=text]')) i.className = 'gr-input';
  for (const t of node.querySelectorAll('textarea')) t.className = 'gr-area';
  for (const f of node.querySelectorAll('.cwfm-export-formats')) { f.classList.add('gr-picks'); f.querySelectorAll('button').forEach((b) => { b.className = 'gr-btn gr-raised'; }); }
  for (const name of [...node.querySelectorAll(':scope>label')]) {
    const field = el('div', 'gr-field'), what = name.nextElementSibling;
    name.className = '';
    name.before(field);
    field.append(name, what);
    if (what.matches('input,textarea')) name.htmlFor = what.id ||= `gr-${Math.random().toString(36).slice(2)}`;
  }
  const row = node.querySelector('.cwfm-confirm-buttons');
  row.className = node.querySelector('.cwfm-export-formats') ? 'gr-acts gr-thirds' : 'gr-acts'; // 按鈕對著上面那三格
  const [later, first] = [[...row.querySelectorAll('.cwfm-confirm-cancel')].reverse(), [...row.querySelectorAll('.cwfm-confirm-ok')]];
  row.append(...first.map((b) => button(b, true)), ...later.map((b) => button(b)));
}

/** 幾個選一個：選中的那一格由 aria-pressed 決定，閱讀器自己會改。 */
function seg(node) {
  node.classList.add('gr-seg', 'gr-full', 'gr-live');
  for (const b of node.querySelectorAll('button')) b.className = '';
}

/** 目錄：上面是要列出哪幾種＋匯出，下面是章節與書籤。 */
function contents(panel) {
  const filter = panel.querySelector('.cwfm-toc-filter'), view = panel.querySelector('.cwfm-toc-view');
  if (filter) {
    filter.classList.add('gr-picks');
    for (const b of filter.querySelectorAll('.cwfm-chip-toggle')) b.dataset.key ? b.className = 'gr-btn gr-raised' : button(b);
  }
  // 沒有可以展開的章節：字直接從最左邊開始；有的話最左邊那一欄留給三角形
  const flat = () => view.classList.toggle('gr-flat', !view.querySelector('[role=treeitem]>svg'));
  if (view) { flat(); new MutationObserver(flat).observe(view, { childList: true }); }
}

/** 搜尋：一列輸入框、一列找哪裡、一列第幾筆與上一個下一個。 */
function search(panel) {
  const top = panel.querySelector('.cwfm-search-top'), row = top.querySelector('.cwfm-search-row'), scope = top.querySelector('.cwfm-search-scope');
  const found = el('div', 'cwfm-search-found'), told = scope.querySelector('.cwfm-search-status'), [, prev, count, next] = row.children;
  row.querySelector('input').className = 'gr-input';
  for (const b of [prev, next]) { b.className = 'gr-btn gr-raised'; b.textContent = b.getAttribute('aria-label'); }
  told.className = 'gr-sm';
  found.append(count, prev, next, told); // 三欄跟上面的三個選項同寬，共幾筆自己一行
  scope.after(found);
  seg(scope);
}

function card(node) {
  node.querySelector('.cwfm-card-close').className = 'gr-icon gr-raised';
  const acts = node.querySelector('.cwfm-card-actions');
  acts.classList.add('gr-acts');
  for (const b of [...acts.children]) { const main = b.matches('.cwfm-card-primary'), away = b.matches('.cwfm-card-danger'); button(b, main).classList.toggle('gr-end', away); }
}

const KINDS = [['.cwfm-panel:not(.cwfm-settings-panel)', (n) => { n.classList.add('gr-dress'); n.matches('.cwfm-search-panel') ? search(n) : contents(n); }], ['.cwfm-confirm-overlay', box], ['.cwfm-bm-card', card], ['.cwfm-toast'], ['.cwfm-preview-bar', (n) => n.querySelectorAll('button').forEach((b) => button(b))]];

export function dressReader() {
  const html = document.documentElement, all = new Set();
  const dark = () => { for (const n of all) if (n.isConnected) n.classList.toggle('gr-dark', html.dataset.cwfmScheme === 'dark'); else all.delete(n); };
  const wear = (n, how) => { if (n.classList.contains('gr')) return; n.classList.add('gr'); all.add(n); how?.(n); dark(); };
  const look = (n) => { if (n.nodeType === 1) for (const [what, how] of KINDS) if (n.matches(what)) wear(n, how); };
  [...document.body.children].forEach(look);
  new MutationObserver((list) => { for (const m of list) m.addedNodes.forEach(look); }).observe(document.body, { childList: true });
  new MutationObserver(dark).observe(html, { attributes: true, attributeFilter: ['data-cwfm-scheme'] });
}
