// 單字表：匯入一張表，每天跟讀書收藏的輪流學；看得到學過幾個、還剩幾個、大約哪天學完。從複習頁打開。
import { btn, dialog, el, icon, seg, setOff, stepper } from '/ui/gr-ui.js';
import { joined, locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { langName } from './ready.js';
import { dictText } from './hanzi.js';

const LOOK_MS = 400; // 停止打字多久之後看一次
const FILE_MAX = 5 << 20;
const when = (t) => { const d = new Date(t * 1000); return d.toLocaleDateString(locale, { ...(d.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }), month: 'numeric', day: 'numeric' }); };
const finish = (t) => (t ? tr`大約 ${when(t)} 學完` : tr`照現在的份量，十年內學不完`);

/** 檔案的字：UTF-8、UTF-16，或以前 Windows 存的中文。 */
export function decode(bytes) {
  if (bytes[0] === 0x50 && bytes[1] === 0x4b) throw new Error(tr`這是 Excel 檔。先另存成 CSV，或在 Excel 裡複製、直接貼上。`);
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes);
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder('utf-16be').decode(bytes);
  if (bytes.includes(0)) throw new Error(tr`這不是文字檔。`);
  for (const code of ['utf-8', 'big5', 'gb18030']) {
    try { return new TextDecoder(code, { fatal: true }).decode(bytes); } catch { /* 換下一種 */ }
  }
  throw new Error(tr`這不是文字檔。`);
}

/** day：每天總共幾個字；spec：它的範圍；lang：先選好哪種語言；onDay(幾個) 存好了；onClose(有沒有改過)。 */
export function openLists({ day, spec, lang, onDay, onClose, start = '' }) {
  let changed = false, view = 0, importing = false; // view：換到哪一個畫面，等回應時已經換走就不畫
  const box = dialog(tr`單字表`, () => onClose(changed)), head = box.node.firstChild, wrong = el('div', 'gr-sm gr-is-bad');
  wrong.setAttribute('role', 'status');
  const sorry = (e) => { wrong.textContent = e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`; };
  const show = (...parts) => box.node.replaceChildren(head, ...parts, wrong); // 直接放在對話框裡，上下的間距才由設計系統給

  // ---- 有哪些表 ----
  async function lists(focus = null) {
    const mine = ++view;
    importing = false;
    let got, levels;
    try { ({ lists: got, levels } = await api('GET', '/api/lists')); } catch (e) { sorry(e); return; }
    if (mine !== view) return;
    const top = el('div', 'gr-row'), rows = el('ul', 'gr-list gr-open'), acts = el('div', 'gr-acts');
    const step = stepper({ ...spec, step: 5 }, day, async (v) => {
      try { await api('PUT', '/api/settings', { review_day: v }); day = v; changed = true; onDay(v); if (!importing) await lists('step'); } catch (e) { sorry(e); }
    }, tr`每天總共幾個字`);
    top.append(el('span', '', tr`每天總共`), step.node);
    const act = async (ask, l) => {
      wrong.textContent = '';
      try { await ask(); changed = true; if (!importing) await lists(l.id); } catch (e) { sorry(e); }
    };
    rows.append(...got.map((l) => {
      const li = el('li'), item = el('div', 'gr-item'), text = el('div', 'gr-tell'), bar = el('div', 'gr-bar'), full = el('span'), url = `/api/lists/${l.id}`;
      li.dataset.list = l.id;
      full.style.width = `${l.total ? (l.learned / l.total) * 100 : 0}%`;
      bar.append(full);
      const days = l.until ? Math.max(1, Math.ceil((l.until - Date.now() / 1000) / 86400)) : 0;
      text.append(el('div', '', l.name), bar, el('div', 'gr-sm', l.until ? tr`已移除，${days} 天內可以復原` : l.left ? tr`學過 ${l.learned} 個，還剩 ${l.left} 個` : tr`${l.total} 個都學過了，之後照常複習`));
      if (!l.until && l.left) text.append(el('div', 'gr-sm', l.paused ? tr`已暫停，不會排新的字進來` : finish(l.done)));
      item.append(text);
      if (l.until) item.append(icon('undo', tr`復原 ${l.name}`, () => act(() => api('POST', `${url}/restore`, {}), l), 'gr-raised gr-good')); // 跟〔移除〕同一個位置
      else {
        if (l.left) item.append(btn(l.paused ? tr`繼續` : tr`暫停`, () => act(() => api('PUT', url, { paused: !l.paused }), l)));
        item.append(icon('trash', tr`移除 ${l.name}`, () => act(() => api('DELETE', url), l)));
      }
      li.append(item);
      return li;
    }));
    acts.append(btn(tr`匯入`, () => load()), ...(Object.keys(levels).length ? [btn(tr`某一級`, () => graded(levels))] : []));
    const live = got.some((l) => !l.until && !l.paused && l.left);
    show(top, el('div', 'gr-sm', tr`先考到期的，有空位才放新字；新字由讀書收藏的和單字表的輪流。`),
      ...(got.length ? [rows] : [el('div', 'gr-sm', tr`還沒有單字表。貼上一張表、選一個檔案，或直接學某一級的字，每天會排幾個進來。`)]),
      ...(live ? [el('div', 'gr-sm', tr`日期是估計的：照每個字都記得算，常忘就會晚一點。`)] : []), acts);
    if (focus === 'step') step.node.querySelector('input').focus({ preventScroll: true });
    else if (focus) rows.querySelector(`[data-list="${focus}"] button`)?.focus({ preventScroll: true });
  }

  /** 會放進哪些字：told 寫幾個、意思哪來的、哪天學完；some 放前幾個。 */
  function describe(got, told, some) {
    const lines = [got.count ? tr`共 ${got.count} 個字。` : tr`沒有看到單字。一行寫一個字，意思寫在後面。`];
    if (got.own && got.own < got.count) lines.push(tr`${got.own} 個用你寫的意思。`);
    if (got.dict && got.dict < got.count) lines.push(tr`${got.dict} 個用詞典的意思。`);
    if (got.model) lines.push(tr`${got.model} 個詞典查不到，要請模型解釋。`);
    if (got.had) lines.push(tr`${got.had} 個已經在單詞本裡，進度照舊。`);
    if (got.again) lines.push(tr`重複的 ${got.again} 個只算一次。`);
    const rest = [];
    if (got.wrong) rest.push(tr`有 ${got.wrong} 行看不懂，不會匯入：${got.bad.join(' / ')}`);
    if (got.done) rest.push(tr`每天總共 ${day} 個字，${finish(got.done)}（估計）。`);
    else if (got.had < got.count) rest.push(tr`每天總共 ${day} 個字，十年內學不完。`);
    told.replaceChildren(...[joined(...lines), ...rest].map((x) => el('div', '', x)));
    some.replaceChildren(...got.sample.flatMap((w) => [el('dt', '', w.word), el('dd', '', dictText(w.zh) || tr`要請模型解釋`)]));
    some.hidden = !got.count;
  }

  // ---- 某一級的字 ----
  function graded(levels) {
    view += 1;
    importing = true;
    wrong.textContent = '';
    const langs = Object.keys(levels), field = el('div', 'gr-field'), told = el('div', 'gr-sm'), some = el('dl', 'gr-tips'), acts = el('div', 'gr-acts'), spoken = el('div', 'gr-field'), tongue = el('select', 'gr-input');
    let code = langs.includes(lang) ? lang : langs[0], at = '', turn = 0;
    told.setAttribute('role', 'status');
    const put = btn(tr`開始學`, async () => {
      setOff(put, true, tr`正在匯入`);
      try {
        const { id } = await api('POST', '/api/lists', { lang: code, level: at });
        changed = true;
        await lists(id);
      } catch (e) { sorry(e); setOff(put, false); }
    });
    async function look() {
      const mine = ++turn;
      setOff(put, true, tr`正在看有哪些字`);
      let got;
      try { got = await api('POST', '/api/lists/look', { lang: code, level: at }); } catch (e) { if (mine === turn) sorry(e); return; }
      if (mine !== turn) return;
      describe(got, told, some);
      setOff(put, false);
    }
    function draw() {
      const all = levels[code], free = all.filter((l) => !l.on);
      at = (free.find((l) => l.id === 'B1') ?? free[0])?.id ?? '';
      const which = seg(all.map((l) => [l.id, l.id]), at, (v) => { at = v; look(); });
      which.node.classList.add('gr-full');
      which.node.setAttribute('aria-label', tr`哪一級的字`);
      for (const l of all) if (l.on) setOff(which.button(l.id), true, tr`已經在學了`);
      field.replaceChildren(el('label', '', tr`哪一級的字`), which.node, el('div', 'gr-sm', tr`常用的先學。已經收藏、學過的照原本的進度，不會重來。`));
      told.replaceChildren();
      some.hidden = true;
      if (at) look(); else { told.textContent = tr`每一級都在學了。`; setOff(put, true, tr`每一級都在學了。`); }
    }
    const which = el('label', '', tr`哪種語言的字`);
    which.htmlFor = tongue.id = 'l-lang';
    tongue.append(...langs.map((c) => new Option(langName(c), c)));
    tongue.value = code;
    tongue.addEventListener('change', () => { code = tongue.value; draw(); });
    spoken.append(which, tongue);
    acts.append(put, btn(tr`取消`, () => lists()));
    draw();
    show(...(langs.length > 1 ? [spoken] : []), field, told, some, el('div', 'gr-sm', tr`分級來自 CEFR-J Wordlist 1.5（東京外國語大學投野研究室，A1～B2）與 Octanove Vocabulary Profile（C1、C2）。`), acts);
    put.focus();
  }

  // ---- 匯入 ----
  async function load() {
    const mine = ++view;
    importing = true;
    wrong.textContent = '';
    let books = [];
    try { books = (await api('GET', '/api/packs')).books; } catch (e) { importing = false; sorry(e); return; }
    if (mine !== view) return;
    const pair = el('div', 'gr-pair'), called = el('div', 'gr-field'), name = el('input', 'gr-input'), spoken = el('div', 'gr-field'), tongue = el('select', 'gr-input');
    const field = el('div', 'gr-field'), label = el('label', '', tr`要匯入的字`), area = Object.assign(el('textarea', 'gr-area'), { rows: 8, spellcheck: false }), row = el('div', 'gr-row');
    const file = el('input');
    file.type = 'file';
    const told = el('div', 'gr-sm'), some = el('dl', 'gr-tips'), acts = el('div', 'gr-acts');
    const today = `${new Date().getMonth() + 1}/${new Date().getDate()}`;
    name.type = 'text';
    name.id = 'l-name';
    name.maxLength = 80;
    name.placeholder = tr`單字表 ${today}`;
    const named = el('label', '', tr`名稱`);
    named.htmlFor = name.id;
    called.append(named, name);
    tongue.id = 'l-lang';
    tongue.append(...books.map((b) => new Option(langName(b.code, b.name), b.code)));
    tongue.value = books.some((b) => b.code === lang) ? lang : books.some((b) => b.code === 'en') ? 'en' : books[0].code;
    const which = el('label', '', tr`哪種語言的字`);
    which.htmlFor = tongue.id;
    spoken.append(which, tongue);
    pair.append(called, spoken);
    area.id = 'l-text';
    area.placeholder = 'abandon\nreluctant';
    label.htmlFor = area.id;
    file.accept = '.txt,.csv,.tsv,text/plain,text/csv';
    file.id = 'l-file';
    file.hidden = true;
    row.append(el('div', 'gr-sm', tr`一行一個字。意思可以寫在字的後面，沒寫就用詞典的。`), btn(tr`選檔案`, () => file.click()), file);
    field.append(label, area, row);
    told.setAttribute('role', 'status');
    some.hidden = true;

    let timer = 0, turn = 0;
    const put = btn(tr`匯入`, async () => {
      setOff(put, true, tr`正在匯入`);
      try {
        const { id } = await api('POST', '/api/lists', { name: name.value.trim() || name.placeholder, lang: tongue.value, text: area.value });
        changed = true;
        await lists(id);
      } catch (e) { sorry(e); setOff(put, false); }
    });
    const empty = () => setOff(put, true, tr`先貼上單字，或選一個檔案`);
    /** 先看會匯入什麼。只收最後問的那一次。 */
    async function look() {
      const mine = ++turn;
      wrong.textContent = '';
      if (!area.value.trim()) { told.textContent = ''; some.hidden = true; empty(); return; }
      let got;
      try { got = await api('POST', '/api/lists/look', { lang: tongue.value, text: area.value }); } catch (e) { if (mine === turn) { sorry(e); told.textContent = ''; some.hidden = true; empty(); } return; }
      if (mine !== turn) return;
      describe(got, told, some);
      if (got.count) setOff(put, false); else empty();
    }
    const soon = () => { clearTimeout(timer); turn += 1; setOff(put, true, tr`正在看有哪些字`); timer = setTimeout(look, LOOK_MS); };
    area.addEventListener('input', soon);
    tongue.addEventListener('change', soon);
    file.addEventListener('change', async () => {
      const f = file.files[0];
      file.value = '';
      if (!f) return;
      wrong.textContent = '';
      try {
        if (f.size > FILE_MAX) throw new Error(tr`檔案太大了，分成幾個再匯入。`);
        area.value = decode(new Uint8Array(await f.arrayBuffer()));
        name.value = f.name.replace(/\.\w+$/, '').slice(0, 80);
        look();
      } catch (e) { wrong.textContent = e.message; }
    });
    empty();
    acts.append(put, btn(tr`取消`, () => lists()));
    show(books.length > 1 ? pair : called, field, told, some, acts);
    area.focus();
  }

  box.open();
  if (start === 'load') load(); else lists();
}
