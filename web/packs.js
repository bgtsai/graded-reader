// 〔設定〕的「語言」：勾選要用的、選我的語言、每種的預設難度、裝別人做的語言包。第一次使用也用這裡的清單。
import { btn, el, flag, icon, setOff, toggle } from '/ui/gr-ui.js';
import { joined, tr } from '/ui/text.js';
import { langName } from './ready.js';
import { api } from './reader/store.js';
import { tell } from './sources.js';

const HOW = 'https://github.com/bgtsai/graded-reader/blob/main/docs/%E8%AA%9E%E8%A8%80%E5%8C%85.md';

/** 選介面與翻譯的語言，換了就重新整理：畫面上的字是跟著頁面一起來的。all：沒勾選的也列（第一次使用），選了就會一起勾選。 */
export function nativeSelect(got, failed, all = false) {
  const pick = el('select', 'gr-input gr-w3');
  pick.append(...got.natives.filter((n) => all || n.chosen).map((n) => new Option(n.own, n.code)));
  pick.value = got.native;
  pick.setAttribute('aria-label', tr`我的語言`);
  pick.addEventListener('change', () => api('PUT', '/api/settings', { native: pick.value }).then(() => location.reload()).catch((e) => { pick.value = got.native; failed(e); }));
  return pick;
}

/** 語言的清單：國旗、名稱、做得到什麼、預設難度、要不要用。got＝/api/packs；books＝只列看得了書的（第一次使用）；onWrong(錯誤)。回傳 { node, draw(got) }。 */
export function langRows(got, { books = false, onChange, onWrong, onRemove }) {
  const list = el('ul', 'gr-list gr-open');
  const keep = (d) => api('PUT', '/api/settings', d).then(onChange).catch((e) => { onWrong(e); onChange(); });
  function row(l) {
    const li = el('li'), item = el('div', 'gr-item'), text = el('div', 'gr-tell'), name = langName(l.code, l.own), chosen = () => got.languages.filter((x) => x.chosen).map((x) => x.code);
    const can = books ? '' : l.book && l.native ? tr`改寫這種語言的書、介面和翻譯` : l.book ? tr`改寫這種語言的書；還沒有介面和翻譯` : tr`介面和翻譯；還不能改寫這種語言的書`;
    const more = l.source === null || books ? '' : tr`來源：${l.source}`, untold = l.book && !l.tested && l.code !== 'en' ? tr`還沒有人試過效果` : '';
    text.append(el('div', '', name === l.own ? name : `${l.own}　${name}`), ...[can, untold, more].filter(Boolean).map((t) => el('div', 'gr-sm', t)));
    item.append(flag(l.flag, l.code), text);
    if (l.source !== null && onRemove) item.append(icon('trash', tr`移除 ${l.own}`, () => onRemove(l)));
    if (!books && l.book && l.chosen) {
      const pick = el('select', 'gr-input gr-w1');
      pick.append(...l.book.levels.map((x) => new Option(x, x)));
      pick.value = l.book.level;
      pick.setAttribute('aria-label', tr`${name}書預設用哪個難度打開`);
      pick.addEventListener('change', () => keep({ levels: Object.fromEntries(got.books.map((b) => [b.code, b.code === l.code ? pick.value : b.level])) }));
      item.append(pick);
    }
    const use = toggle(l.chosen, (v) => keep({ languages: v ? [...chosen(), l.code] : chosen().filter((c) => c !== l.code) }), tr`使用${name}`);
    if (l.code === got.native && !books) setOff(use.node, true, tr`這是你現在的語言，要先換別的才能取消`);
    item.append(use.node);
    li.append(item);
    return li;
  }
  const draw = (now) => { got = now; list.replaceChildren(...got.languages.filter((l) => !books || l.book).map(row)); };
  draw(got);
  return { node: list, draw };
}

export async function languages(sec) {
  let got = await api('GET', '/api/packs');
  const said = el('div', 'gr-sm'), row = el('div', 'gr-row'), bad = el('ul', 'gr-list gr-open'), undo = el('div', 'gr-row'), box = el('div', 'gr-inset');
  const wrong = (e) => tell(said, e.message, true);
  said.setAttribute('role', 'status');
  undo.hidden = box.hidden = said.hidden = true;

  const again = async () => { got = await api('GET', '/api/packs'); paint(); };
  const rows = langRows(got, { onChange: () => again().catch(wrong), onWrong: wrong, onRemove: (l) => remove(l.code, l.own) });
  const paint = () => {
    row.replaceChildren(el('div', '', tr`我的語言`), nativeSelect(got, wrong));
    rows.draw(got);
    bad.replaceChildren(...Object.entries(got.wrong).map(([code, why]) => {
      const li = el('li'), item = el('div', 'gr-item'), text = el('div', 'gr-tell');
      text.append(el('div', '', code), el('div', 'gr-sm gr-is-bad', why));
      item.append(flag('', code), text, icon('trash', tr`移除 ${code}`, () => remove(code, code)));
      li.append(item);
      return li;
    }));
    bad.hidden = !bad.children.length;
  };
  async function remove(code, name) {
    try {
      await api('DELETE', `/api/packs/${code}`);
      if (code === got.native) { location.reload(); return; }
      undo.replaceChildren(el('div', 'gr-sm', tr`已移除 ${name}`), btn(tr`復原`, async () => { undo.hidden = true; try { await api('POST', `/api/packs/${code}/restore`, {}); await again(); } catch (e) { wrong(e); } }));
      undo.hidden = false;
      await again();
    } catch (e) { wrong(e); }
  }

  // ---- 裝別人做的 ----
  const field = el('div', 'gr-field'), name = el('label', '', tr`安裝語言包`), ask = el('div', 'gr-row'), url = el('input', 'gr-input'), note = el('div', 'gr-sm');
  const file = el('input');
  file.type = 'file';
  const look = btn(tr`看看`, () => see(() => api('POST', '/api/packs/look', { url: url.value.trim() }))), choose = btn(tr`選 zip`, () => file.click());
  url.id = 's-pack';
  url.placeholder = 'https://github.com/…';
  url.spellcheck = false;
  name.htmlFor = url.id;
  file.accept = '.zip';
  file.id = 's-pack-file';
  file.hidden = true;
  const ready = () => setOff(look, !url.value.trim(), tr`先貼上網址`);
  url.addEventListener('input', ready);
  url.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) look.click(); });
  file.addEventListener('change', () => {
    const f = file.files[0];
    file.value = '';
    if (f) see(async () => {
      const r = await fetch('/api/packs/look', { method: 'POST', body: f, headers: { 'Content-Type': 'application/zip', 'X-Filename': encodeURIComponent(f.name) } }), d = await r.json();
      if (!r.ok) throw new Error(d.message);
      return d;
    });
  });
  note.append(tr`貼 GitHub 的網址，或選一個 zip。先給你看裡面有什麼，按〔安裝〕才會裝。`);
  ask.append(url, look, choose, file);
  field.append(name, ask, note);

  // ---- 自己做 ----
  const make = el('div', 'gr-field'), makeName = el('label', '', tr`清單裡沒有的語言，可以請 AI 做一個`), makeRow = el('div', 'gr-row'), want = el('input', 'gr-input'), makeNote = el('div', 'gr-sm'), how = el('a', 'gr-link', tr`詳細說明`);
  want.id = 's-make';
  want.placeholder = tr`哪一種語言，例如：義大利文`;
  makeName.htmlFor = want.id;
  how.href = HOW;
  how.target = '_blank';
  how.rel = 'noreferrer';
  const copy = btn(tr`複製說明`, async () => {
    try {
      const r = await fetch('/web/make-pack.txt');
      if (!r.ok) throw new Error(r.status);
      await navigator.clipboard.writeText((await r.text()).replaceAll('<LANGUAGE>', want.value.trim()));
      told.textContent = tr`已複製。貼給你的 AI，把它做好的檔案壓成 zip，再從上面〔選 zip〕裝進來。`;
    } catch (e) { told.textContent = tr`沒有複製到：${e.message}`; }
  }), told = el('span', '', tr`先寫語言，按〔複製說明〕，貼給你常用的 AI。`);
  const askable = () => setOff(copy, !want.value.trim(), tr`先寫是哪一種語言`);
  want.addEventListener('input', askable);
  askable();
  makeNote.setAttribute('role', 'status');
  makeNote.append(told, ' ', how);
  makeRow.append(want, copy);
  make.append(makeName, makeRow, makeNote);

  const close = () => { box.hidden = true; };
  async function see(what) {
    tell(said, '');
    setOff(look, true, tr`正在看`);
    box.replaceChildren(el('div', 'gr-sm', tr`正在看裡面有什麼`));
    box.hidden = false;
    try { show(await what()); } catch (e) { close(); wrong(e); }
    ready();
  }
  const one = (title, ...lines) => { const e = el('div', 'gr-field'); e.append(el('div', '', title), ...lines); return e; };
  function show(d) {
    const good = d.packs.filter((p) => !p.wrong), acts = el('div', 'gr-acts');
    const install = btn(tr`安裝`, async () => {
      setOff(install, true, tr`正在裝`);
      try {
        const { done } = await api('POST', '/api/packs/install', { ticket: d.ticket });
        close();
        url.value = '';
        ready();
        if (done.includes(got.native)) { location.reload(); return; }
        await again();
        tell(said, tr`裝好了，已經勾選。`);
      } catch (e) { close(); wrong(e); }
    });
    setOff(install, !good.length, tr`裡面沒有可以裝的`);
    acts.append(install, btn(tr`取消`, close));
    box.replaceChildren(el('div', 'gr-sm s-path', tr`來源：${d.source}`), ...d.packs.map((p) => {
      if (p.wrong) return one(p.where, el('div', 'gr-sm gr-is-bad', tr`不能裝：${p.wrong}`));
      const book = p.levels.length ? tr`可以改寫這種語言的書，級數：${p.levels.join(' ')}` : tr`還不能改寫這種語言的書`;
      const native = !p.native ? tr`沒有介面和翻譯` : p.words ? tr`介面文字 ${p.words}／${p.all} 句，沒有的用英文` : tr`沒有介面文字，用英文`;
      return one(p.own, el('div', 'gr-sm', tr`${book}。`), el('div', 'gr-sm', tr`${native}。`),
        el('div', 'gr-sm', joined(p.by ? tr`作者：${p.by}。` : tr`沒有寫作者。`, p.tested ? tr`試過的結果：${p.tested}` : tr`還沒有人試過效果。`)),
        ...(p.have ? [el('div', 'gr-sm gr-is-warn', tr`會換掉你現在裝的那一個。`)] : p.built ? [el('div', 'gr-sm gr-is-warn', tr`會代替程式自帶的。切句或提示詞不一樣時，以前做好的可能要重做；移除就變回來。`)] : []));
    }), acts);
  }
  ready();
  paint();
  sec.append(row, el('div', 'gr-sm', tr`介面、整句翻譯、單字的解釋都用這一種。要選清單裡別的語言，先把它打開。`),
    el('h3', 'gr-t-sec', tr`要用的語言`), el('div', 'gr-sm', tr`打開的才會出現在書架的篩選、提示詞這些地方。右邊的級數是之後加入的書預設用哪個難度。`), rows.node, bad, undo,
    el('h3', 'gr-t-sec', tr`加入別的語言`), field, box, said, make);
}
