// 家裡的人（people.py）：〔其他裝置〕裡的一段，加人、改名、移除、復原。只有在電腦上才有。
import { btn, el } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './reader/store.js';

export const nameOf = (p) => p.name || tr`我`;

/** onChange(新的 /api/lan)：改過之後。回傳 { node, draw(people, 是不是沒有螢幕的主機) }。 */
export function peoplePart(onChange) {
  const node = el('div', 'gr-sec'), list = el('ul', 'gr-list gr-open'), row = el('div', 'gr-row'), name = el('input', 'gr-input'), wrong = el('div', 'gr-sm gr-is-bad');
  let people = [], editing = 0, nas = false;
  wrong.setAttribute('role', 'status');
  name.setAttribute('aria-label', tr`名字`);
  name.placeholder = tr`名字`;
  name.autocomplete = 'off';
  name.maxLength = 20;
  const send = async (method, path, d) => {
    wrong.textContent = '';
    try { onChange(await api(method, `/api/people${path}`, d)); return true; } catch (e) { wrong.textContent = e.message; return false; }
  };
  const add = async () => { if (await send('POST', '', { name: name.value })) name.value = ''; };
  name.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) add(); });
  row.append(name, btn(tr`加入`, add));
  node.append(el('h3', 'gr-t-sec', tr`家裡的人`), el('div', 'gr-sm', tr`每個人有自己的書架、進度、單詞本和設定，彼此看不到。做好的改寫與翻譯大家共用，同一本不用做兩次；自己按〔重新改寫〕、用自己改過的提示詞做的，只有自己看得到。`), list, row, wrong);

  function edit(p) {
    const item = el('div', 'gr-item'), i = el('input', 'gr-input');
    const done = () => { editing = 0; paint(); }, save = async () => { editing = 0; if (!await send('PUT', `/${p.id}`, { name: i.value })) { editing = p.id; i.focus(); } };
    i.value = p.name;
    i.maxLength = 20;
    i.setAttribute('aria-label', tr`名字`);
    i.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing) save();
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(); } // 只收起這一列，對話框留著
    });
    item.append(i, btn(tr`儲存`, save), btn(tr`取消`, done));
    return [item, i];
  }

  function paint() {
    let field = null;
    list.replaceChildren(...people.map((p) => {
      const li = el('li');
      if (p.id === editing) {
        const [item, i] = edit(p);
        field = i;
        li.append(item);
        return li;
      }
      const item = el('div', 'gr-item'), said = el('div'), left = p.until && Math.max(1, Math.ceil((p.until - Date.now() / 1000) / 86400));
      const count = p.devices ? tr`${p.devices} 台裝置` : tr`還沒有配對裝置`;
      said.append(el('div', '', nameOf(p)), el('div', 'gr-sm', left ? tr`已移除，東西還留著 ${left} 天` : p.id === 1 ? (nas ? tr`管理者，${count}` : tr`這台電腦，管理者`) : count));
      item.append(said);
      if (left) item.append(btn(tr`復原`, () => send('POST', `/${p.id}/restore`)));
      else {
        item.append(btn(tr`改名`, () => { editing = p.id; paint(); }));
        if (p.id !== 1) item.append(btn(tr`移除`, () => send('DELETE', `/${p.id}`)));
      }
      li.append(item);
      return li;
    }));
    field?.focus();
    field?.select();
  }
  return { node, draw(now, host = false) {
    nas = host;
    if (JSON.stringify(now) === JSON.stringify(people)) return; // 沒變就不重畫，正在打的字才不會不見
    people = now;
    if (!people.some((p) => p.id === editing && !p.until)) editing = 0;
    paint();
  } };
}
