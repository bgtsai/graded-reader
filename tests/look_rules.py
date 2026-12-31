"""介面自檢的規則：真的頁面（check_pages.py）與元件展示頁（check_ui.py）用同一份。whole＝整頁都看，不是只看最上面的對話框（展示頁把對話框直接排在頁面上）。"""

# 每個東西的左緣或右緣，至少要跟別列的東西或內容的邊界在同一條線上。沒有對齊的一定要在這裡寫出理由，沒有理由就是沒做好。
FREE = {
    ".gr-tree-cat>.gr-node": "分支圖的大類接在〔全部設定〕那條線的右邊；檔案裡只有一類時，沒有別的大類可以對齊",
    ".gr-tree-leaves>.gr-leaf": "底下平均分成幾欄，同一欄的左右緣一樣；只有一類、只有一列多時，中間那一欄沒有別列可以比",
    ".w-which": "〔單字｜句子〕緊接在「單詞本」後面，標題有多寬由字決定；上下兩列沒有東西跟它同一欄。窄的時候換到自己的一列、靠左",
    ".gr-toast *": "短訊息浮在畫面下方正中央，寬度跟著字變",
    ".cwfm-toolbar-top *,.cwfm-toolbar *,.read-bar *": "閱讀器上下兩條工具列：上面中間那一組對齊書頁，下面整條就是刻度尺、從視窗最左到最右，都不是對齊別的按鈕",
    ".v-acts *,.v-grade *,.v-more *": "複習的答案按鈕置中，跟著卡片",
    ".v-done>*": "複習頁只有一段話的時候，標題、說明、按鈕整塊置中",
    ".gr-peek *": "浮出的卡片貼在書的旁邊，左右跟著那一本",
    ".read-card *": "查字卡片浮在點到的字旁邊，左右跟著那個字",
    ".gr-markcard-name>*": "書籤的名稱接在圓徽章的右邊，徽章對齊下面的字與按鈕",
    "[data-wide] .w-tongue": "同下，有兩種語言的字時多這一個，變成它在最左邊",
    "[data-wide] .w-by":"字比中文長的語言，單詞本上面只有四顆按鈕；三個篩選等寬靠右，最左這一個的上下沒有東西可以對",
    ".gr-due": "短文裡要複習的字，在句子裡面，跟著文章排",
    ".gr-sets>*": "一格一格的樣子平均分成四格（或兩格），最後一列沒排滿時，中間那幾格沒有別列可以比",
    ".r-list .gr-item>.gr-btn": "〔刪掉〕〔復原〕在開關的左邊、右邊數來第二格；只有一種時，沒有別列的同一顆可以比",
    ".gr-pick": "封面右上角的圓鈕，跟著封面的角落",
    ".gr-pair>.gr-field:nth-child(2):not(:last-child) *": "三格等寬並排（通用設定），中間那一格照三等分的格線，兩邊那兩格貼齊內容的左右",
}

# 自己沒有 gr- 的名稱、但是照設計系統畫的：元件裡面的一格，或是整個元件包著它。每一條寫是哪一個元件
BARE = {
    ".gr-seg>button": "分段選項的一格",
    ".gr-step>input": "數字框中間的輸入框",
    ".gr-trio>button": "三格合成一條的左右兩格",
    ".gr-ruler-room>input,.cwfm-progress-wrap>input": "刻度尺中間的滑桿",
    ".gr-toc [role=treeitem]": "目錄的一章：樹是閱讀器排的，樣子是 .gr-toc 畫的",
}

LOOK = r"""([FREE, BARE, whole = false]) => {
  const out = [], css = (e) => getComputedStyle(e), box = (e) => e.getBoundingClientRect();
  const name = (e) => `${e.localName}.${[...e.classList].join('.')}「${(e.getAttribute('aria-label') || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 14)}」`;
  const shown = (e) => { const r = box(e); return r.width > 0 && r.height > 0 && css(e).visibility !== 'hidden' && e.checkVisibility?.({ opacityProperty: true }) !== false; };
  // 很長的清單自己捲：捲到外面的、只露出一半的不算，捲過去就好了
  const cut = (e) => { const s = e.parentElement?.closest('.gr-scroll,.gr-found-list'); if (!s) return false; const a = box(e), b = box(s); return a.top < b.top || a.bottom > b.bottom; };
  const top = whole ? undefined : [...document.querySelectorAll('.cwfm-panel.cwfm-open,.cwfm-bm-card,dialog[open]')].at(-1); // 有對話框時只看對話框，後面的頁面本來就被蓋住
  const all = [...(top ?? document).querySelectorAll('*')].filter((e) => e.closest('.gr') && !e.closest('svg,.cwfm-panel:not(.cwfm-open)') && shown(e) && !cut(e));
  const solid = (e) => { const c = css(e).backgroundColor; return !/, 0\)$|^transparent$/.test(c); };
  const width = (e) => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect().width; };
  const say = (rule, e, more = '') => out.push(`${rule}：${name(e)} ${more}`);

  // 1. 浮起來的框，四邊外面 4px 內不能緊貼別的不透明的東西（框線與陰影會被蓋掉）
  for (const e of all.filter((x) => x.matches('.gr-box,.gr-panel,.gr-toast'))) {
    const r = box(e);
    for (const x of document.querySelectorAll('.gr *')) {
      if (x.contains(e) || e.contains(x) || x.closest('.read-card') || !shown(x) || !solid(x) || !['sticky', 'fixed', 'absolute'].includes(css(x).position)) continue;
      const q = box(x);
      if (q.right <= r.left || q.left >= r.right) continue;
      if (!x.closest('.gr-toast') && q.bottom > r.top - 4 && q.top < r.top) say('上緣被蓋住', e, `← ${name(x)}`);
      if (q.top < r.bottom + 4 && q.bottom > r.bottom && css(x).position !== 'fixed') say('下緣被蓋住', e, `← ${name(x)}`);
    }
  }
  // 2. 分段選項：字的兩側至少留 10，同一組的字數最多差一個
  for (const g of all.filter((x) => x.matches('.gr-seg'))) {
    const parts = [...g.children].filter(shown);
    if (parts.length && (box(parts[0]).left - box(g).left > 6 || box(g).right - box(parts.at(-1)).right > 6)) say('格子沒有填滿外框', g, `${(box(g).right - box(parts.at(-1)).right).toFixed(0)}`);
    for (const b of parts) if (!(document.documentElement.lang === 'eo' && css(b).textOverflow === 'ellipsis')) { const free = (box(b).width - width(b)) / 2; if (free < 10) say('格子太滿', b, `兩側只剩 ${free.toFixed(1)}`); }
    const wide = document.documentElement.hasAttribute('data-wide'), n = parts.map((b) => (wide ? Math.round(box(b).width) : b.textContent.trim().length - (b.querySelector('.cwfm-chip-count')?.textContent.length ?? 0))); // 後面的筆數不算
    if (Math.max(...n) - Math.min(...n) > 1 && g.getAttribute('aria-label') !== '哪一種語言') say('同一組字數差太多', g, n.join());
  }
  // 2d. 可以選的小格：選中的立體（有陰影），沒選的是平的。字型的籤片換了樣式以後看不出選了哪一個，真的發生過
  for (const b of [...document.querySelectorAll('.gr-picks>[aria-pressed],.gr-set[aria-pressed],.gr-choice')].filter(shown)) { const on = b.matches('[aria-pressed="true"]'); if (on === (css(b).boxShadow === 'none')) say(on ? '選中的不立體' : '沒選的不是平的', b); }
  // 2c. 閱讀頁上面那一排：每一顆之間要有空隙（法文的〔Réécriture〕壓在〔−〕上，真的發生過）
  { const row = [...document.querySelectorAll('.cwfm-toolbar-top :is(.gr-btn,.gr-pill,.gr-icon,.gr-seg,.gr-input,.gr-tool)')].filter((x) => shown(x) && !x.parentElement.closest('.gr-seg')).map((x) => [x, box(x)]).sort((a, b) => a[1].left - b[1].left);
    row.slice(1).forEach(([e, r], i) => { const [p, q] = row[i]; if (!p.contains(e) && !e.contains(p) && r.left < q.right - 0.5) say('工具列疊到', e, `壓到 ${name(p)} ${(q.right - r.left).toFixed(0)}`); }); }
  // 3. 按鈕：字的兩側至少留 6
  for (const b of all.filter((x) => x.matches('input.gr-input'))) if (css(b).borderTopLeftRadius === '0px' || css(b).borderTopWidth !== '0px') say('輸入框跟別的不一樣', b, `圓角 ${css(b).borderTopLeftRadius}、邊框 ${css(b).borderTopWidth}`);
  // 2b. 按鈕被拉寬、字擠在一邊（書籤卡片的〔刪除〕真的發生過）：字要在正中間
  for (const b of all.filter((x) => x.matches('.gr-btn') && x.textContent.trim() && !x.querySelector('*'))) { const t = document.createRange(); t.selectNodeContents(b); const r = t.getBoundingClientRect(), q = box(b), off = Math.abs(r.left + r.right - q.left - q.right) / 2; if (off > 4 && r.width <= q.width && !(css(b).textOverflow === 'ellipsis' && b.scrollWidth > b.clientWidth)) say('字不在按鈕中間', b, `偏 ${off.toFixed(0)}`); }
  for (const b of all.filter((x) => x.matches('.gr-btn,.gr-pill') && !(document.documentElement.lang === 'eo' && (css(x).textOverflow === 'ellipsis' || x.querySelector(':scope>.gr-line1'))))) { const free = (box(b).width - width(b)) / 2; if (free < 6) say('按鈕太滿', b, `兩側只剩 ${free.toFixed(1)}`); }
  // 4. 字被切掉：放不下又沒有「…」
  for (const e of all) {
    const s = css(e);
    if (!/hidden|clip/.test(s.overflowX) || s.textOverflow === 'ellipsis' || s.webkitLineClamp !== 'none' || e.matches('input,.gr-cover,.gr-bar,.gr-list') || !e.textContent.trim()) continue;
    if (e.scrollWidth > e.clientWidth + 1) say('字被切掉', e, `${e.scrollWidth} > ${e.clientWidth}`);
  }
  // 4b. 淺底圓角的一塊（按鈕以外）要有一圈邊：淺底跟頁面的底色太接近，沒有邊看起來是平的
  for (const e of all.filter((x) => !x.closest('button,[role=menuitem],[role=option],[role=menuitemradio],[role=progressbar],.gr-bar,.gr-sw,.gr-cover') && box(x).width >= 73 && box(x).height >= 36)) {
    const s = css(e);
    if (/^rgba\(.*, 0?\.\d+\)$/.test(s.backgroundColor) && parseFloat(s.borderTopLeftRadius) >= 6 && s.boxShadow === 'none' && !parseFloat(s.borderTopWidth)) say('淺底沒有邊', e, s.backgroundColor);
  }
  // 5. 同一段裡，靠右的控制項右緣要對齊
  for (const sec of all.filter((x) => x.matches('.gr-sec,.gr-sides-pane>div:first-child'))) {
    const ends = [...sec.querySelectorAll('.gr-row')].filter((r) => shown(r) && r.closest('.gr-sec,.gr-sides-pane>div:first-child') === sec && r.children.length > 1 && css(r).justifyContent === 'space-between').map((r) => [...r.children].filter(shown).at(-1)).filter((x) => x?.matches('.gr-btn,.gr-seg,.gr-sw,.gr-step,.gr-icon'));
    const right = ends.map((x) => Math.round(box(x).right));
    if (new Set(right).size > 1) say('右緣沒對齊', sec, right.join());
  }
  // 5b. 控制項跟下面的說明至少隔 8（量控制項自己的下緣，不是那一列的）；說明接說明至少隔 4
  for (const e of all.filter((x) => x.matches('.gr-sm') && css(x).display !== 'inline' && css(x).position === 'static')) {
    let was = e.previousElementSibling;
    while (was && !shown(was)) was = was.previousElementSibling;
    if (!was || !e.textContent.trim() || !['block', 'flow-root'].includes(css(e.parentElement).display)) continue;
    const row = was.matches('.gr-row,.gr-acts,.gr-pair'), least = row ? 8 : was.matches('.gr-sm') && was.textContent.trim() ? 4 : 0;
    const low = row ? Math.max(...[...was.children].filter(shown).map((x) => box(x).bottom)) : box(was).bottom, gap = box(e).top - low;
    if (gap < least - .5) say('說明太貼近', e, `離上面 ${gap.toFixed(1)}`);
  }
  for (const e of all.filter((x) => x.matches('.gr-pair'))) if (new Set([...e.children].map((x) => Math.round(box(x).top))).size > 1) say('並排的沒對齊', e);
  // 5b2. 左右並排、說好置中的，正中央要在同一條線上（國旗看 5b7）；刻度表前面的名稱對著色帶
  for (const e of all.filter((x) => css(x).display.endsWith('flex') && css(x).flexDirection === 'row' && css(x).alignItems === 'center' && css(x).flexWrap === 'nowrap')) {
    const s = css(e), n = (k) => parseFloat(s[k]), at = box(e).top + n('borderTopWidth') + n('paddingTop') + (box(e).height - ['borderTopWidth', 'borderBottomWidth', 'paddingTop', 'paddingBottom'].reduce((a, k) => a + n(k), 0)) / 2;
    const mid = (x) => box(x).top + box(x).height / 2, off = [...e.children].filter((x) => shown(x) && !x.matches('.gr-flag') && !['absolute', 'fixed'].includes(css(x).position)).find((x) => Math.abs(mid(x) - at) > 1);
    if (off) say('上下沒對齊', off, `差 ${(mid(off) - at).toFixed(1)}`);
  }
  for (const e of all.filter((x) => x.matches('.gr-scale'))) {
    const was = e.previousElementSibling, bar = box(e.querySelector('span')).top + 2;
    if (was && shown(was) && !was.matches('.gr-lang') && Math.abs(box(was).top + box(was).height / 2 - bar) > 1) say('上下沒對齊', was, `離色帶 ${(box(was).top + box(was).height / 2 - bar).toFixed(1)}`);
  }
  // 5b3. 名稱對內容：名稱左緣一條線，內容左右兩緣各一條線
  for (const e of all.filter((x) => x.matches('.gr-facts'))) {
    const rows = [...e.children].filter((x) => x.children.length === 2), at = (f) => new Set(rows.map((x) => Math.round(f(x)))).size > 1;
    if (at((x) => box(x.children[0]).left) || at((x) => box(x.children[1]).left) || at((x) => box(x.children[1]).right)) say('名稱與內容沒對齊', e);
  }
  // 5b4. 封面下面一塊一塊的（gr-tile）：裡面的東西左右各一條線；塊跟上面的字要分得開
  for (const b of all.filter((x) => x.matches('.gr-book'))) {
   for (const card of [false, true]) { // 浮出的卡片自己一組，不跟封面下面的比
    const tiles = [...b.querySelectorAll('.gr-tile')].filter((x) => shown(x) && !!x.closest('.gr-peek') === card);
    if (tiles.length < (card ? 1 : 2)) continue;
    const rows = tiles.flatMap((t) => [...t.querySelectorAll('.gr-fact,.gr-row,.gr-lang')].filter((r) => r.children.length > 1 || r.firstElementChild?.matches('.gr-trio')).map((r) => ({ children: [...r.children].filter(shown) })).filter((r) => r.children.length));
    const full = rows.filter((r) => r.children.length > 1 || r.children[0].matches('.gr-trio')), off = (list, f) => new Set(list.map((r) => Math.round(f(r)))).size > 1; // 右邊是空的那一列只看左邊
    if (off(rows, (r) => box(r.children[0]).left) || off(full, (r) => box(r.children.at(-1)).right)) say('上下兩塊沒對齊', b);
    if (card) continue;
    const gap = box(tiles[0]).top - box(b.querySelector('.gr-name')).bottom;
    if (gap < 7.5) say('離上面的字太近', tiles[0], gap.toFixed(1));
   }
  }
  // 5b4b. 浮出的卡片：整張在畫面裡、在書的旁邊隔 16、箭頭碰得到卡片又指著那一本的封面
  for (const e of all.filter((x) => x.matches('.gr-peek') && x.parentElement.querySelector('.gr-cover'))) {
    const r = box(e), h = box(e.parentElement), t = box(e.querySelector('i')), c = box(e.parentElement.querySelector('.gr-cover')), left = r.left < h.left;
    if (r.left < 0 || r.right > innerWidth || r.top < 0 || r.bottom > innerHeight && r.height < innerHeight - 200) say('浮出的卡片超出畫面', e, [r.left, r.top, r.right, r.bottom].map(Math.round).join());
    if (Math.abs((left ? h.left - r.right : r.left - h.right) - 16) > 1) say('浮出的卡片離書不對', e);
    const mid = (t.top + t.bottom) / 2;
    if (mid < Math.max(r.top, c.top) || mid > Math.min(r.bottom, c.bottom) || (left ? t.right <= r.right : t.left >= r.left)) say('箭頭沒有指著封面', e, `${mid.toFixed(0)}`);
  }
  // 5b5. 對齊：左緣或右緣至少有一邊，跟別列的東西或內容的邊界同一條線。理由寫在 FREE。只比看得見的邊：說明文字的框會撐滿，右緣是空的，所以只用字的左緣
  // 能操作的不列名單：看得見的 button、input、select… 全部都量，不分自己做的還是閱讀器原本的（拉霸旁邊的數字框歪了很久，就是名單裡沒有它、也沒有人說）。不量的寫進 FREE，要附理由
  const GROUP = '.gr-seg,.gr-step,.gr-trio,.gr-rungs,.gr-ruler,.gr-ink,.gr-tag,.cwfm-progress-wrap,.cwfm-bm-row'; // 合成一塊的，整塊一起量
  const free = (e) => Object.keys(FREE).some((k) => e.matches(k)), mine = (e) => !e.closest('.cwfm-panel:not(.cwfm-open)') || e.closest('.cwfm-panel') === top, inside = (e) => { let g = null; for (let n = e.parentElement?.closest(GROUP); n; n = n.parentElement?.closest(GROUP)) g = n; return g; }; // 組裡還有組時算最外面那一組
  const every = [...(top ?? document).querySelectorAll('button,input:not([type=hidden],[type=file]),select,textarea,[role=button],[role=radio],[role=switch],[role=slider]')].filter((e) => mine(e) && shown(e) && !cut(e));
  const parts = [...new Set([...all.filter((x) => x.matches('.gr-pill,.gr-t-page,.gr-t-sec,.gr-choice,.gr-tile,.gr-flag,.gr-item>.gr-tell') && !inside(x) && !x.closest('.gr-cover')), ...every.map((e) => inside(e) ?? e)])];
  // 5b11. 拉霸與數字框各佔一半：數字框的左緣在那一類的正中央（右半邊），外面有框、往內縮的也一樣；上面的分段選項右半那一格也從那裡開始
  for (const e of top?.querySelectorAll('.gr-slide') ?? []) {
    const step = e.querySelector('.gr-step'), bar = e.querySelector('input[type=range]'), room = e.closest('.gr-sides-pane');
    if (!step || !bar || !room || !shown(step)) continue;
    const mid = (box(room).left + box(room).right) / 2;
    if (Math.abs(box(step).left - mid - 4) > 1.5 || Math.abs(box(bar).right - mid + 4) > 1.5) say('拉霸和數字框沒有各佔一半', step, `${box(bar).right.toFixed(0)}｜${box(step).left.toFixed(0)}，中央 ${mid.toFixed(0)}`);
  }
  // 5b12. 同一區裡，每一列最後面的數字框、分段選項、選單、輸入框要一樣寬：右邊切齊、左邊參差的不算對齊（使用者看出來的：「最多幾欄」比上下的窄 39）。開關與按鈕跟著自己的樣子，不比；工具列跳出來的小面板裡，語言、難度兩格跟下面的拉霸是各自的一組；字比中文長的語言，分段選項跟著字變寬
  for (const room of (top ?? document).querySelectorAll('.gr-sides-pane,.gr-dialog:not(.gr-sided),.gr-panel,main')) {
    const ends = [...room.querySelectorAll(room.matches('.gr-panel') ? '.gr-row,.gr-field' : '.gr-row,.gr-which,.gr-field')].filter((r) => r.closest('.gr-sides-pane,.gr-dialog,.gr-panel,main') === room).map((r) => [...r.children].filter(shown).at(-1)).filter((x) => x?.matches(document.documentElement.hasAttribute('data-wide') ? '.gr-step,select,.gr-input' : '.gr-step,.gr-seg,select,.gr-input') && box(x).left > box(x.parentElement).left + 1);
    const widest = {};
    for (const e of ends) { const k = Math.round(box(e).right); if (!widest[k] || box(e).left < box(widest[k]).left - 1) widest[k] = e; }
    for (const e of ends) { const w = widest[Math.round(box(e).right)]; if (box(e).left > box(w).left + 1.5) say('右邊切齊、左邊沒有', e, `${box(e).left.toFixed(0)}～${box(e).right.toFixed(0)}，${name(w)} 是 ${box(w).left.toFixed(0)}`); }
  }
  const wide = document.documentElement.hasAttribute('data-wide'); // 字比中文長的語言，按鈕寬度跟著字變（規則 23）：各列本來就切不齊，只量列尾往左一格的那條線
  // 看得見的邊：有底、有框、有陰影的是外框；只有字或圖示的是字和圖示的左右，外框（滑鼠移上去才有底）切齊也算
  const bare = (e) => { const c = css(e); return e.matches('button,[role=button]') && !solid(e) && c.boxShadow === 'none' && !parseFloat(c.borderLeftWidth); };
  const words = (e) => e.matches('.gr-tell,.gr-t-page,.gr-t-sec,.w-book'), ink = (e) => { const t = document.createRange(); t.selectNodeContents(e); return t.getBoundingClientRect(); };
  const edges = (e) => { const r = box(e); return words(e) ? [ink(e).left, NaN] : [r.left, r.right]; }, sides = (e) => bare(e) && e.childNodes.length ? [edges(e), [ink(e).left, ink(e).right]] : [edges(e)];
  const ROOM = 'main,.cwfm-toolbar,.cwfm-toolbar-top,.gr-book,.gr-box,.gr-sec,.gr-list,.gr-dialog,.gr-sides-room,.gr-inset,.gr-tile,.gr-alert,.gr-item,.gr-panel,.cwfm-panel,.cwfm-bm-card', holds = [top, ...(top ?? document).querySelectorAll('*')].filter((x) => x?.matches(ROOM) && mine(x) && shown(x)).map((e) => { const r = box(e), s = css(e); return { e, l: r.left + parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth), r: r.right - parseFloat(s.paddingRight) - parseFloat(s.borderRightWidth) }; });
  const near = (a, b) => Math.abs(a - b) <= 1.01, off = [], refs = [...parts, ...[...(top ?? document).querySelectorAll('.cwfm-field,.gr-sides-item,.m-now,.w-book')].filter(shown)]; // 拿來比的還有閱讀器自己的欄位與分類、佔一格的〔使用中〕、單詞本書名那一欄的字
  for (const e of parts) {
    if (free(e) || !top && document.querySelector('.gr-books') && e.matches('.gr-four .gr-btn,.gr-four .gr-input')) continue; // 書架上面那幾列由 5b6 量：左右兩緣都要在書的格線上，比這一條嚴
    const r = box(e), other = refs.filter((x) => x !== e && !x.contains(e) && !e.contains(x) && (box(x).bottom <= r.top + 1 || box(x).top >= r.bottom - 1));
    const room = holds.filter((h) => h.e !== e && h.e.contains(e));
    const hit = ([left, right]) => [...other.map(edges).flatMap(([l, q]) => [[l, left], [q, right]]), ...room.flatMap((h) => [[h.l, left], [h.r, right], ...(h.e.matches('.gr-list,.cwfm-panel,.cwfm-bm-card') ? [[h.l + 16, left], [h.r - 16, right]] : []), ...(wide ? [[h.r - 81, right]] : [])])].some(([a, b]) => near(a, b));
    if (!sides(e).some(hit)) off.push(e); // 清單框、閱讀器的面板與卡片裡的內容自己縮進 16
  }
  // 一組按鈕緊接著排的（間隔 8）：最外面那一顆對齊就算。只有按鈕接按鈕算一組，選單接開關不算
  const button = '.gr-btn,.gr-icon.gr-raised,.cwfm-close-btn';
  for (let more = true; more;) { more = false; for (const e of off) { const r = box(e), next = e.matches(button) && refs.find((x) => x !== e && x.matches(`${button},.m-now`) && !off.includes(x) && box(x).top < r.bottom && box(x).bottom > r.top && (near(box(x).left - r.right, 8) || near(r.left - box(x).right, 8))); if (next) { off.splice(off.indexOf(e), 1); more = true; break; } } }
  for (const e of off) say('沒有對齊', e, `${box(e).left.toFixed(0)}～${box(e).right.toFixed(0)}`);
  // 5b8. 錯開：同一區裡上下兩個控制項左右只重疊一部分，看起來就是歪的，至少要有一緣切齊。一個把另一個整個包在裡面的（寬的欄位下面的按鈕）、
  // 一個從最左邊開始而另一個到最右邊為止的（兩邊各自貼著內容的邊界）不算
  const area = (e) => e.closest('.gr-scroll,.gr-inset,.gr-alert,.gr-tile,.gr-book,.gr-sec,.gr-sides-pane,.gr-dialog,.gr-box,.gr-panel,.cwfm-settings-panel,main') ?? document.body;
  const ctrl = parts.filter((x) => !free(x) && x.matches('.gr-btn,.gr-icon.gr-raised,.gr-pill,.gr-seg,.gr-step,.gr-sw,.gr-input,textarea'));
  if (!wide) ctrl.forEach((a, i) => { for (const b of ctrl.slice(i + 1)) {
    const r = box(a), q = box(b);
    if (area(a) !== area(b) || !(r.bottom <= q.top + 1 || q.bottom <= r.top + 1) || near(r.left, q.left) || near(r.right, q.right)) continue;
    const [p, n] = r.left < q.left ? [r, q] : [q, r];
    const room = holds.filter((h) => h.e.contains(a) && h.e.contains(b));
    if (p.right > n.left + 1 && p.right < n.right && !(room.some((h) => near(h.l, p.left)) && room.some((h) => near(h.r, n.right)))) say('上下錯開', a, `${r.left.toFixed(0)}～${r.right.toFixed(0)}；${name(b)} ${q.left.toFixed(0)}～${q.right.toFixed(0)}`);
  } });
  // 5b8a. 熟練程度的字不能比自己那一格寬，會貼到旁邊的垃圾桶（法文 Encore 5 fois）
  for (const e of all.filter((x) => x.matches('.gr-level'))) if (e.scrollWidth > e.clientWidth + 1) say('字比格子寬', e, `${e.scrollWidth}，格子 ${e.clientWidth}`);
  // 5b8b. 寫了幾格寬的欄位真的是那麼寬（gr-w3 直接放在 gr-field 裡沒有作用，寬度變成瀏覽器決定，本機剛好過、Actions 上歪掉）
  for (const e of all.filter((x) => x.matches('.gr-input:is(.gr-w1,.gr-w2,.gr-w3,.gr-w5)') && !css(x.parentElement).display.includes('flex'))) {
    const n = +e.className.match(/gr-w([1235])/)[1], up = css(e.parentElement), px = (k) => parseFloat(css(e).getPropertyValue(k));
    const want = Math.min(px('--gr-col') * n + px('--gr-s2') * (n - 1), e.parentElement.clientWidth - parseFloat(up.paddingLeft) - parseFloat(up.paddingRight));
    if (!near(box(e).width, want)) say('幾格寬沒有作用', e, `${box(e).width.toFixed(0)}，要 ${want.toFixed(0)}`);
  }
  // 5b9. 清單裡每一行字都從最左邊開始，跟畫面其他的字同一條線（語言頁的說明縮進去過）
  for (const e of all.filter((x) => x.matches('.gr-open .gr-item>:first-child .gr-sm') && css(x).display === 'block' && x.textContent.trim())) {
    const t = document.createRange(), item = e.closest('.gr-item'), at = box(item).left + parseFloat(css(item).paddingLeft);
    t.selectNodeContents(e);
    if (Math.abs(t.getBoundingClientRect().left - at) > 1.5) say('說明縮進去', e, (t.getBoundingClientRect().left - at).toFixed(1));
  }
  // 5b7. 國旗：跟名稱那一行對齊（中線差不到 1）
  for (const e of all.filter((x) => x.matches('.gr-flag'))) {
    const next = e.nextElementSibling, name = next?.matches('.gr-tell') ? next.firstElementChild : next;
    if (!name) continue;
    const one = document.createRange(); one.selectNodeContents(name);
    const line = one.getClientRects()[0], off = (line.top + line.bottom) / 2 - (box(e).top + box(e).bottom) / 2;
    if (Math.abs(off) > 1.01) say('國旗沒有跟名稱對齊', e, off.toFixed(1));
  }
  // 5b6. 書架：每個東西的左右兩緣都要在下面那幾欄書的格線上（一欄再分兩格）
  const shelf = document.querySelector('.gr-books');
  if (shelf && !top) {
    const s = css(shelf), wide = s.gridTemplateColumns.split(' ').map(parseFloat), first = box(shelf).left, room = box(shelf).width, gap = wide.length > 1 ? (room - wide.reduce((a, b) => a + b)) / (wide.length - 1) : 0, lines = [];
    wide.forEach((w, i) => { const at = first + i * (w + gap), cell = (w - 8) / 2; lines.push(at, at + cell, at + cell + 8, at + w); });
    for (const e of all.filter((x) => x.matches('.gr-four .gr-btn,.gr-four .gr-input,.gr-cols>.gr-seg,.gr-cols>.gr-input,.gr-book'))) {
      const r = box(e), on = (x) => lines.some((l) => Math.abs(l - x) <= 1.01);
      if (!on(r.left) || !on(r.right)) say('不在書架的格線上', e, `${r.left.toFixed(1)}～${r.right.toFixed(1)}；格線 ${lines.map((l) => l.toFixed(0)).join(' ')}`);
    }
  }
  // 5b10. 分段選項不能只量外框：上面或下面緊鄰（48 以內）一排兩個以上的控制項時，那一排的每一個都要從某一格的左緣開始、到某一格的右緣為止（可以跨幾格）（選中的那一格比外框縮進 4，所以容許 5）
  const single = all.filter((x) => x.matches('.gr-btn,.gr-icon.gr-raised:not(.gr-pick),.gr-seg,.gr-step,.gr-input') && !x.parentElement.closest('.gr-seg,.gr-step,.gr-cover,.gr-trio')), across = (r, q) => q.left < r.right && q.right > r.left;
  if (!wide) for (const g of all.filter((x) => x.matches('.gr-seg'))) for (const up of [true, false]) {
    const r = box(g), rows = single.filter((x) => x !== g && area(x) === area(g) && across(r, box(x)) && (up ? r.top - box(x).bottom : box(x).top - r.bottom) >= 0 && (up ? r.top - box(x).bottom : box(x).top - r.bottom) <= 48);
    const near = rows.filter((x) => Math.abs(box(x).top - (up ? Math.max(...rows.map((y) => box(y).top)) : Math.min(...rows.map((y) => box(y).top)))) < 4);
    if (near.length < 2) continue;
    const cells = [...g.children].filter(shown), bad = near.find((x) => !cells.some((c) => Math.abs(box(x).left - box(c).left) <= 5) || !cells.some((c) => Math.abs(box(x).right - box(c).right) <= 5));
    if (bad) say('選項裡面沒對齊', bad, `${box(bad).left.toFixed(0)}～${box(bad).right.toFixed(0)}；${name(g)}的每一格是 ${cells.map((x) => `${box(x).left.toFixed(0)}～${box(x).right.toFixed(0)}`).join('、')}`);
  }
  // 5b11. 並排的控制項一樣高（正中央在同一條線上、一左一右的）
  single.forEach((a, i) => { for (const b of single.slice(i + 1)) {
    const r = box(a), q = box(b);
    if (area(a) !== area(b) || across(r, q) || Math.min(r.bottom, q.bottom) - Math.max(r.top, q.top) < Math.min(r.height, q.height) / 2) continue;
    if (Math.abs(r.height - q.height) > 1) { say('並排的不一樣高', b, `${r.height.toFixed(0)}、${q.height.toFixed(0)}；旁邊是 ${name(a)}`); return; }
  } });
  // 5c. 上下兩個能按的東西至少隔 6（同一個元件裡的不算）
  const press = all.filter((x) => x.matches('.gr-btn,.gr-icon.gr-raised,.gr-seg,.gr-step,.gr-sw,select.gr-input,input.gr-input') && !x.parentElement.closest('.gr-seg,.gr-step'));
  for (const a of press) for (const b of press) {
    const r = box(a), q = box(b), gap = q.top - r.bottom;
    if (a !== b && a.closest('.s-head,.w-head,.read-card') === b.closest('.s-head,.w-head,.read-card') && q.left < r.right && q.right > r.left && gap > -2 && gap < 5.5) say('兩個按鈕太近', b, `離上面的「${a.textContent.trim().slice(0, 10)}」 ${gap.toFixed(1)}`);
  }
  // 5d. 能按、能填的都要是設計系統的元件：自己有 gr- 的名稱，或是哪個元件裡面的一格。沒有的會照瀏覽器或閱讀器原本的樣子，改設計系統也不會跟著變
  const STATE = ['gr', 'gr-dark', 'gr-paper', 'gr-paper-dark', 'gr-is-on', 'gr-is-warn', 'gr-is-bad', 'gr-sm', 'gr-end', 'gr-line1'], made = (e) => [...e.classList].some((c) => c.startsWith('gr-') && !STATE.includes(c));
  for (const e of [...(top ?? document).querySelectorAll('button,input:not([type=hidden],[type=file]),select,textarea,summary,a[href],[role=button],[role=checkbox],[role=radio],[role=switch],[role=slider],[role=option],[role=treeitem],[tabindex="0"]')].filter((x) => shown(x) && !x.closest('.cwfm-panel:not(.cwfm-open)'))) if (!made(e) && !Object.keys(BARE).some((k) => e.matches(k))) say('沒有用元件', e);
  // 6. 超出視窗、整頁可以左右捲
  if (document.documentElement.scrollWidth > innerWidth + 1) out.push(`整頁可以左右捲：${document.documentElement.scrollWidth} > ${innerWidth}`);
  const edge = top ? box(top) : { left: 0, right: innerWidth };
  for (const e of all.filter((x) => x.matches('button,input,select'))) { const r = box(e); if ((r.left < edge.left - 1 || r.right > edge.right + 1) && r.bottom > 0 && r.top < innerHeight) say('超出邊界', e, `${Math.round(r.left)}～${Math.round(r.right)}`); }
  // 7. 蓋在上面：控制項的正中間要點得到自己
  // 短文的查字卡片會蓋到上面的按鈕或下面〔這一篇的字〕：它浮在點到的字旁邊，點外面就關，不算
  for (const e of all.filter((x) => x.matches('button,input,select,a[href]') && css(x).pointerEvents !== 'none')) { // 封面上的圓圈沒有東西可以打開時只是記號，故意讓手指點到封面
    const r = box(e), x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
    const inner = e.closest('.gr-sides-room,.gr-found-list,.gr-toc'), seen = inner && box(inner);
    if (seen && (y < seen.top || y >= seen.bottom)) continue; // 捲在外面的，look() 會捲到再量一次
    const hit = document.elementFromPoint(x, y);
    if (hit && !e.contains(hit) && !hit.contains(e) && !hit.closest('label')?.contains(e) && css(hit).position !== 'sticky' && !hit.closest('.w-head,.s-head,.read-head,.gr-toast,.gr-menu') && !(hit.closest('.gr-peek') && !e.closest('.gr-peek')) && !(hit.closest('.gr-teller>.gr-panel') && !e.closest('.gr-teller')) && !(hit.closest('.read-card') && document.querySelector('.v-text'))) say('被蓋住點不到', e, `← ${name(hit)}`);
  }
  // 7b. 說明的字不能疊在按鈕上（單詞本的「6 個」疊在〔回收桶〕後面，真的發生過）
  for (const e of all.filter((x) => x.matches('.gr-sm') && !x.closest('button,.gr-peek,.gr-toast,.read-card') && x.textContent.trim() && !x.querySelector('button,input,select'))) {
    const t = document.createRange(); t.selectNodeContents(e); const r = t.getBoundingClientRect();
    for (const b of all.filter((x) => x.matches('.gr-btn,.gr-seg') && x.parentElement === e.parentElement)) { const q = box(b); if (r.left < q.right - 1 && r.right > q.left + 1 && r.top < q.bottom - 1 && r.bottom > q.top + 1) say('字疊在按鈕上', e, `← ${name(b)}`); }
  }
  // 8. 深色時字色要跟著換（<dialog> 不繼承頁面的字色）
  const lum = (c) => { const [r, g, b] = c.match(/[\d.]+/g).map(Number); return .3 * r + .6 * g + .1 * b; };
  for (const e of all.filter((x) => x.matches('.gr-t-page,.gr-t-sec,.gr-dialog'))) {
    const dark = !!e.closest('.gr-dark');
    if (dark !== lum(css(e).color) > 128) say('字色跟主題相反', e, css(e).color);
  }
  return [...new Set(out)];
}"""
