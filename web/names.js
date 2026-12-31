// 人名：這本書的每個名字在譯文裡怎麼寫。書架的「要處理什麼」、閱讀設定、查字卡片都用這一份。
import { btn, dialog, el, icon, setOff } from '/ui/gr-ui.js';
import { native, tr } from '/ui/text.js';
import { langName } from './two.js';
import { api } from './reader/store.js';

const SEARCH_FROM = 12, PAGE = 60; // 多到這樣才有搜尋；一次先畫這麼多列

export const namesDo = (book, what) => api('POST', `/api/books/${book}/names`, what);
/** 改了之後那句話。 */
export const swapped = (n) => (n ? tr`已經換掉 ${n.toLocaleString()} 處` : tr`記好了，翻好的裡面沒有要換的`);

/** 一格譯名：打字，按 Enter 或旁邊的打勾才存，Esc 放回原本的。 */
function box(name, value, onSave) {
  const input = el('input', 'gr-input gr-w2');
  Object.assign(input, { value, placeholder: tr`還沒有`, autocomplete: 'off', spellcheck: false, maxLength: 60 });
  input.setAttribute('aria-label', tr`${name} 的譯名`);
  input.dataset.user = '';
  input.addEventListener('keydown', (e) => {
    if (e.isComposing) return; // 注音選字的 Enter
    if (e.key === 'Enter') { e.preventDefault(); onSave(); }
    if (e.key === 'Escape' && input.value !== input.defaultValue) { e.preventDefault(); e.stopPropagation(); input.value = input.defaultValue; input.dispatchEvent(new Event('input')); }
  });
  input.defaultValue = value;
  return input;
}

export async function openNames(book, title, onClose) {
  const d = dialog(tr`人名`, onClose), { node } = d, list = el('ul', 'gr-list gr-open'), find = el('input', 'gr-input'), empty = el('div', 'gr-sm'), more = btn(tr`顯示更多`, () => { shown += PAGE; paint(); });
  let names = [], shown = PAGE, last = null, tag = '';
  const line = el('div', 'gr-row'), said = el('span', 'gr-sm'), undo = icon('undo', tr`復原`, () => act({ do: 'undo', change: last }, () => tr`已經換回來了`));
  said.setAttribute('role', 'status');
  line.append(said, undo);
  find.type = 'search';
  find.placeholder = tr`找人名或譯名`;
  find.setAttribute('aria-label', find.placeholder);
  find.addEventListener('input', () => { shown = PAGE; paint(); });
  const top = el('div', 'gr-row');
  top.append(find);
  const say = (text, bad = false) => { said.textContent = text; said.classList.toggle('gr-is-bad', bad); };

  /** 做一件事、整份重畫。tell(回應)＝說什麼；回傳有沒有成功。 */
  async function act(what, tell) {
    try {
      const got = await namesDo(book, { ...what, tag });
      names = got.names;
      last = got.change;
      setOff(undo, !last, tr`沒有可以復原的`);
      say(tell(got));
      paint();
      return true;
    } catch (e) { say(e.message, true); return false; }
  }

  const drafts = new Map(); // 改到一半的：整份重畫時還在
  function item(n) {
    const li = el('li'), row = el('div', 'gr-item'), text = el('div', 'gr-tell'), name = el('div', '', n.name), note = el('div', 'gr-sm', n.gone ? tr`不當成人名` : n.mine ? tr`${n.seen.toLocaleString()} 次，你寫的` : tr`${n.seen.toLocaleString()} 次`);
    name.dataset.user = '';
    text.append(name, note);
    row.append(text);
    li.append(row);
    const again = () => list.querySelector(`[data-name="${CSS.escape(n.name)}"] input`)?.focus();
    li.dataset.name = n.name;
    if (n.gone) {
      row.append(icon('undo', tr`把 ${n.name} 放回來`, () => act({ do: 'restore', name: n.name }, () => tr`${n.name} 放回來了`), 'gr-raised gr-good'));
      return li;
    }
    const save = async () => { if (input.value.trim() !== n.said) { drafts.delete(n.name); if (await act({ do: 'set', name: n.name, said: input.value }, (r) => (input.value.trim() ? tr`${n.name}：${swapped(r.n)}` : tr`${n.name}：翻譯時再決定`))) again(); else drafts.set(n.name, input.value); } };
    const input = box(n.name, n.said, save), ok = icon('check', tr`存 ${n.name} 的譯名`, save, 'gr-raised gr-good'), drop = icon('trash', tr`${n.name} 不是人名`, () => act({ do: 'remove', name: n.name }, () => tr`${n.name} 以後不當成人名`));
    // 打勾與垃圾桶在同一個位置：改到一半露出打勾
    const typed = () => { const now = input.value.trim() !== n.said; ok.hidden = !now; drop.hidden = now; if (now) drafts.set(n.name, input.value); else drafts.delete(n.name); };
    if (drafts.has(n.name)) input.value = drafts.get(n.name);
    input.addEventListener('input', typed);
    typed();
    row.append(input, ok, drop);
    return li;
  }
  function paint() {
    const q = find.value.trim().toLowerCase(), hits = q ? names.filter((n) => n.name.toLowerCase().includes(q) || n.said.toLowerCase().includes(q)) : names;
    top.hidden = names.length < SEARCH_FROM;
    list.replaceChildren(...hits.slice(0, shown).map(item));
    list.hidden = !hits.length;
    empty.hidden = !!hits.length;
    empty.textContent = names.length ? tr`沒有找到` : tr`還沒有。翻譯時會自動記下來，也可以自己先加。`;
    more.hidden = hits.length <= shown;
  }

  const add = el('div', 'gr-sec'), row = el('div', 'gr-row'), fresh = el('input', 'gr-input');
  Object.assign(fresh, { autocomplete: 'off', spellcheck: false, maxLength: 60, placeholder: tr`書裡的寫法` });
  fresh.setAttribute('aria-label', fresh.placeholder);
  const put = async () => { if (await act({ do: 'add', name: fresh.value, said: how.value }, (r) => (r.change ? swapped(r.n) : tr`加好了`))) { fresh.value = how.value = ''; fresh.focus(); } }, how = box(tr`新的人名`, '', put);
  how.placeholder = tr`譯名`;
  fresh.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); how.focus(); } });
  row.append(fresh, how, icon('plus', tr`加入`, put)); // 跟上面每一列同樣三格
  add.append(el('h3', 'gr-t-sec', tr`加一個`), row);

  setOff(undo, true, tr`沒有可以復原的`);
  say(tr`改了按 Enter，翻好的也一起換`);
  // 翻成好幾種語言的書：一種語言一份譯名，一次看一種
  const which = el('div', 'gr-row'), whose = el('label', '', tr`翻成哪種語言`), lang = el('select', 'gr-input gr-w3'), about = el('div', 'gr-sm');
  whose.htmlFor = lang.id = 'names-lang';
  which.append(whose, lang);
  which.hidden = true;
  lang.addEventListener('change', () => { tag = lang.value; drafts.clear(); last = null; setOff(undo, true, tr`沒有可以復原的`); say(tr`改了按 Enter，翻好的也一起換`); load(); });
  const load = async () => {
    try {
      const got = await api('GET', `/api/books/${book}/names${tag && `?tag=${encodeURIComponent(tag)}`}`), it = got.langs.find((l) => l.tag === got.tag);
      if (tag && tag !== got.tag) return; // 已經又換了一種
      ({ names } = got);
      tag = got.tag ?? '';
      lang.replaceChildren(...got.langs.map((l) => new Option(langName(l.code, l.own), l.tag)));
      lang.value = tag;
      which.hidden = got.langs.length < 2;
      about.textContent = tr`${title}：每個名字在${it && !which.hidden ? tr`「${langName(it.code, it.own)}」` : native}裡怎麼寫。翻譯時照這一份，整本才會一樣。`;
    } catch (e) { say(e.message, true); }
    paint();
  };
  about.textContent = tr`${title}：每個名字在${native}裡怎麼寫。翻譯時照這一份，整本才會一樣。`;
  node.append(about, which, top, line, list, empty, more, add);
  about.dataset.user = '';
  paint();
  d.open();
  await load();
}

/** 一列：人名幾個、〔打開〕。書架與閱讀設定共用；named＝上面已經有小標題了。 */
export function namesRow(book, title, named = false) {
  const row = el('div', 'gr-row'), text = el('div'), note = el('div', 'gr-sm', tr`每個名字怎麼翻`);
  const look = () => api('GET', `/api/books/${book}/names`).then(({ names, langs }) => { row.hidden = !langs.length; const n = names.filter((x) => !x.gone).length; note.textContent = n ? tr`${n.toLocaleString()} 個，可以改譯名` : tr`翻譯時會自動記下來`; }).catch(() => {});
  text.append(...(named ? [] : [el('div', '', tr`人名`)]), note);
  row.append(text, btn(tr`打開`, () => openNames(book, title, look)));
  return { node: row, look };
}
