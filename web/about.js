// 「關於」：版本、檢查更新、這一版改了什麼、操作說明、原始碼。書架的〔設定〕與閱讀頁的設定畫同一份。
import { btn, el, setOff } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { askBox } from './carry.js';
import { api } from './reader/store.js';
import { gb } from './sources.js';

const REPO = 'https://github.com/bgtsai/graded-reader';
const LOST_MS = 180000; // 換新版時多久沒接回來就講一聲；換好了會整頁重新載入（live.js）

const link = (text, href) => { const a = el('a', 'gr-link', text); a.href = href; a.target = '_blank'; a.rel = 'noreferrer'; return a; };
const lines = (all) => all.map((x) => el('li', '', x));

/** part(標題)＝加一段，回傳那一段；tips()＝打開操作說明。更新要在電腦上按，其他裝置只看得到版本。 */
export function about(part, { version, released, here, nas }, tips) {
  const now = part(tr`版本`), row = el('div', 'gr-row');
  row.append(el('div', '', tr`graded-reader ${version}（${released}）`));
  now.append(row);
  if (nas) now.append(el('div', 'gr-sm', tr`更新：在 NAS 上重新下載映像檔、重建容器。書和改寫都在掛進容器的資料夾裡，不會不見。`));
  else if (here) updates(now, row, part(tr`這一版改了什麼`));

  const more = part(tr`說明與授權`), how = el('div', 'gr-row'), from = el('div', 'gr-sm');
  how.append(el('div', '', tr`閱讀頁怎麼操作`), btn(tr`操作說明`, tips));
  from.append(tr`MIT 授權　`, link(tr`原始碼`, REPO), '　', link(tr`用到的套件`, `${REPO}/blob/main/THIRD_PARTY.md`));
  more.append(how, from);
}

function updates(now, row, changed) {
  const list = el('ul', 'gr-notes'), box = askBox(), fresh = el('ul', 'gr-notes'), page = el('div', 'gr-sm');
  let n = -1, lost = 0;
  const trouble = (e) => box.say(e.message, true);
  const send = (what) => api('POST', `/api/update/${what}`, {}).then(paint).catch(trouble);
  const look = btn(tr`檢查更新`, () => send('check')), go = btn(tr`更新`, () => send('start')), stop = btn(tr`停止`, () => send('stop'));
  row.append(look);
  box.asked.after(fresh, page);
  now.append(box.node);
  changed.append(list);

  function paint(d) {
    if (d.n < n) return; // 請求的回應可能比推來的晚到
    n = d.n;
    clearTimeout(lost);
    const running = d.state === 'running', found = d.state === 'found', busy = running || ['looking', 'swap'].includes(d.state);
    list.replaceChildren(...lines(d.changes));
    changed.hidden = !d.changes.length;
    setOff(look, busy, d.state === 'looking' ? tr`正在檢查` : tr`正在更新`);
    setOff(go, !!d.why, d.why);
    box.moving = running;
    box.node.querySelector('.gr-bar>span').style.width = `${100 * d.done / Math.max(1, d.total)}%`;
    const what = { looking: tr`正在檢查`, latest: tr`已經是最新的。`, found: d.new && tr`有新版 ${d.new.version}（${d.new.released}），要下載 ${gb(d.new.size)}。更新時程式會關掉再打開，書和改寫都不會動。${d.why}` }[d.state] ?? d.message;
    const text = running && d.done < d.total ? tr`${what}　${gb(d.done)}／${gb(d.total)}` : what, act = running ? stop : found || (d.state === 'error' && d.new) ? go : null;
    if (act && box.node.contains(act)) { box.asked.textContent = text; box.asked.classList.toggle('gr-is-bad', d.state === 'error'); } else box.say(text, d.state === 'error', ...(act ? [act] : []));
    fresh.replaceChildren(...(found ? lines(d.new.changes) : []));
    page.replaceChildren(...(d.new && (d.why || d.state === 'error') ? [link(tr`自己下載`, d.new.page)] : []));
    fresh.hidden = !fresh.children.length;
    page.hidden = !page.children.length;
    if (d.state === 'swap') lost = setTimeout(() => box.say(tr`還沒有接回來。從程式資料夾再開一次 graded-reader。`, true), LOST_MS);
  }
  const heard = ({ detail: e }) => {
    if (!now.isConnected) { removeEventListener('gr:live', heard); return; }
    if (e.type === 'update') paint(e);
    else if (e.type === 'hello') { n = -1; ask(); } // 重新連上：沒換成的話，原因在這裡
  };
  const ask = () => api('GET', '/api/update').then(paint).catch(trouble);
  addEventListener('gr:live', heard);
  ask();
}
