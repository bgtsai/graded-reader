// 〔設定〕的「語言」：介面與翻譯用哪一種、裝別人做的語言包。第一次使用的語言選單也在這裡。
import { btn, el, icon, setOff } from '/ui/gr-ui.js';
import { joined, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { tell } from './sources.js';

const HOW = 'https://github.com/bgtsai/graded-reader/blob/main/docs/%E8%AA%9E%E8%A8%80%E5%8C%85.md';

/** 選介面與翻譯的語言，換了就重新整理：畫面上的字是跟著頁面一起來的。 */
export function nativeSelect(got, failed) {
  const pick = el('select', 'gr-input gr-w3');
  pick.append(...got.natives.map((n) => new Option(n.own, n.code)));
  pick.value = got.native;
  pick.setAttribute('aria-label', tr`介面和翻譯的語言`);
  pick.addEventListener('change', () => api('PUT', '/api/settings', { native: pick.value }).then(() => location.reload()).catch((e) => { pick.value = got.native; failed(e); }));
  return pick;
}

export async function languages(sec) {
  let got = await api('GET', '/api/packs');
  const said = el('div', 'gr-sm'), row = el('div', 'gr-row'), have = el('div', 'gr-sm'), list = el('ul', 'gr-list gr-open'), undo = el('div', 'gr-row'), box = el('div', 'gr-inset');
  const wrong = (e) => tell(said, e.message, true);
  const kind = (k) => (k === 'book' ? tr`書的語言` : tr`介面和翻譯`);
  said.setAttribute('role', 'status');
  undo.hidden = box.hidden = said.hidden = true;

  const again = async () => { got = await api('GET', '/api/packs'); paint(); };
  const paint = () => {
    row.replaceChildren(el('div', '', tr`介面和翻譯的語言`), nativeSelect(got, wrong));
    have.textContent = tr`可以改寫的書：${got.books.map((b) => (b.tested || b.code === 'en' ? b.own : tr`${b.own}（還沒有人試過）`)).join(tr`、`)}`;
    const mine = Object.entries(got.mine), names = Object.fromEntries([...got.books.map((b) => [`book/${b.code}`, b.own]), ...got.natives.map((n) => [`native/${n.code}`, n.own])]);
    list.replaceChildren(...mine.map(([id, from]) => line(names[id], `${kind(id.split('/')[0])}　${from}`, id)), ...Object.entries(got.wrong).map(([id, why]) => line(id, why, id, true)));
    list.hidden = !list.children.length;
  };
  const line = (name, note, id, bad) => {
    const li = el('li'), item = el('div', 'gr-item'), text = el('div', 'm-name');
    text.append(el('div', '', name), el('div', `gr-sm${bad ? ' gr-is-bad' : ''}`, note));
    text.title = note;
    item.append(text, icon('trash', tr`移除 ${name}`, async () => {
      try {
        await api('DELETE', `/api/packs/${id}`);
        if (id === `native/${got.native}`) { location.reload(); return; }
        undo.replaceChildren(el('div', 'gr-sm', tr`已移除 ${name}`), btn(tr`復原`, async () => { undo.hidden = true; try { await api('POST', `/api/packs/${id}/restore`, {}); await again(); } catch (e) { wrong(e); } }));
        undo.hidden = false;
        await again();
      } catch (e) { wrong(e); }
    }));
    li.append(item);
    return li;
  };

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
  const how = el('a', 'gr-link', tr`怎麼自己做一個`);
  how.href = HOW;
  how.target = '_blank';
  how.rel = 'noreferrer';
  note.append(tr`貼 GitHub 的網址，或選一個 zip。先給你看裡面有什麼，按〔安裝〕才會裝。`, ' ', how);
  ask.append(url, look, choose, file);
  field.append(name, ask, note);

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
        if (done.some(([k, c]) => k === 'native' && c === got.native)) { location.reload(); return; }
        await again();
        tell(said, tr`裝好了。`);
      } catch (e) { close(); wrong(e); }
    });
    setOff(install, !good.length, tr`裡面沒有可以裝的`);
    acts.append(install, btn(tr`取消`, close));
    box.replaceChildren(el('div', 'gr-sm s-path', tr`來源：${d.source}`), ...d.packs.map((p) => {
      if (p.wrong) return one(p.where, el('div', 'gr-sm gr-is-bad', tr`不能裝：${p.wrong}`));
      const what = p.kind === 'book' ? tr`級數：${p.levels.join(' ')}` : p.words ? tr`介面文字 ${p.words}／${p.all} 句，沒有的用英文` : tr`沒有介面文字，用英文`;
      return one(tr`${p.own}（${kind(p.kind)}）`,
        el('div', 'gr-sm', joined(tr`${what}。`, p.by ? tr`作者：${p.by}。` : tr`沒有寫作者。`, p.tested ? tr`試過的結果：${p.tested}` : tr`還沒有人試過效果。`)),
        ...(p.have ? [el('div', 'gr-sm gr-is-warn', tr`會換掉你現在裝的那一個。`)] : p.built ? [el('div', 'gr-sm gr-is-warn', tr`會代替程式自帶的。切句或提示詞不一樣時，以前做好的可能要重做；移除就變回來。`)] : []));
    }), acts);
  }
  ready();
  paint();
  sec.append(row, el('div', 'gr-sm', tr`單字的解釋、整句翻譯也用這一種。書是哪種語言，在書架上每本各自選。`), have, list, undo, field, box, said);
}
