// 〔設定〕的「資料放在哪裡」：看用了多少、換位置、改用別的資料夾裡的那一份。
import { btn, el, setOff } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { askBox } from './carry.js';
import { api } from './reader/store.js';
import { gb, tell } from './sources.js';

const wait = (ms) => new Promise((go) => { setTimeout(go, ms); });
const day = (s) => { const d = new Date(s * 1000); return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`; };

/** sec＝那一段；models＝放「新下載的模型」的位置，由 sources.js 填；carrying(進度)＝模型搬到哪裡了。回傳 { event }。 */
export function dataPlace(sec, models, canPick, run, carrying) {
  const field = el('div', 'gr-field'), name = el('label', '', tr`書架、單詞本、改寫`), row = el('div', 'gr-row'), input = el('input', 'gr-input');
  const usage = el('div', 'gr-row'), used = el('div', 'gr-sm'), box = askBox(), { say } = box;
  const old = el('div', 'gr-sm p-path'), size = el('div', 'gr-sm'), fixed = el('div', 'gr-sm p-path');
  let now = null;
  input.id = 's-data';
  input.spellcheck = false;
  name.htmlFor = input.id;

  const close = () => { say(''); input.value = now.data; mark(); };
  const cancel = () => btn(tr`取消`, close);
  const send = async (what, body) => { try { return await api('POST', `/api/place/${what}`, body); } catch (e) { say(e.message, true, cancel()); return null; } };
  const move = async (path, over) => { const d = await send('move', { path, over }); if (d) { box.moving = true; paint(d); } };
  const use = async (path) => {
    const d = await send('use', { path });
    if (!d) return;
    say(d.restarting ? tr`正在換過去，頁面會自己重新整理` : tr`下次開程式就是那一份。`);
    for (let i = 0; d.restarting && i < 80; i++) {
      await wait(500);
      try { if ((await api('GET', '/api/status')).run !== run) { location.href = '/'; return; } } catch { /* 還在重開 */ }
    }
    if (d.restarting) say(tr`沒有自己開回來。從程式資料夾再開一次 graded-reader，就是那一份。`, true);
  };
  const look = async (path) => {
    const d = await send('look', { path });
    if (!d) return;
    if (d.kind === 'same') { say(tr`已經在這裡了。`, false, cancel()); return; }
    const cost = d.fits ? tr`要複製 ${gb(d.need)}，那個磁碟剩 ${gb(d.free)}。` : tr`要複製 ${gb(d.need)}，那個磁碟只剩 ${gb(d.free)}，不夠放。`;
    const go = btn(tr`搬過去`, () => move(path, d.kind === 'has'));
    setOff(go, !d.fits, tr`空間不夠，換一個資料夾`);
    if (d.kind === 'has') say(tr`${d.path} 已經有一份書架：${d.books} 本書${d.at ? tr`，最後用到 ${day(d.at)}` : ''}。〔用那一份〕會換成它，現在的留在原地；〔搬過去〕是帶現在的過去，那裡的改名留著。${cost}`, false, btn(tr`用那一份`, () => use(path)), go, cancel());
    else say(tr`會放在 ${d.path}。${cost}`, !d.fits, go, cancel());
  };

  const change = btn(tr`更換`, () => look(input.value)), mark = () => setOff(change, box.moving || !now || input.value.trim() === now.data, box.moving ? tr`正在搬` : tr`沒有改過`);
  const back = btn(tr`改回預設`, () => { input.value = now.home; mark(); look(''); });
  input.addEventListener('input', mark);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing && change.getAttribute('aria-disabled') !== 'true') look(input.value); });
  row.append(input);
  if (canPick) {
    const choose = btn(tr`選擇`, async () => {
      setOff(choose, true, tr`選檔視窗開著`);
      try { const { path } = await api('POST', '/api/pick/data', {}); if (path) { input.value = path; mark(); await look(path); } } catch (e) { say(e.message, true, cancel()); }
      setOff(choose, false);
    });
    row.append(choose);
  }
  row.append(change);

  const stop = btn(tr`停止`, () => send('stop', {}));
  const paint = (d) => {
    box.paint(d, stop, () => { say(d.message, d.state === 'error', btn(tr`知道了`, close)); show(); });
    mark();
  };
  const left = () => tell(old, now.before && tr`之前的那一份還在 ${now.before}，沒有動過。不需要了可以自己刪：books、covers、backups、graded-reader.db。`);
  // 去檔案總管刪掉再回來：馬上重看，不然這句會一直留到下次打開〔設定〕。正在輸入的路徑不動
  const returned = async () => {
    if (!old.isConnected) { removeEventListener('focus', returned); return; }
    if (old.hidden) return;
    try { now.before = (await api('GET', '/api/place')).before; left(); } catch { /* 連不上時照舊，下次回來再看 */ }
  };
  addEventListener('focus', returned);
  const show = async () => {
    try { now = await api('GET', '/api/place'); } catch (e) { say(e.message, true); return; }
    if (!now) return; // 正在離開這一頁，回應被切斷
    input.value = now.data;
    tell(used, tr`用了 ${gb(now.used)}，磁碟剩 ${gb(now.free)}`);
    back.hidden = now.default;
    left();
    tell(size, tr`那裡有 ${gb(now.models.used)}，磁碟剩 ${gb(now.models.free)}。換位置時會問要不要把正在用的模型一起搬。`);
    tell(fixed, tr`設定和紀錄檔在 ${now.home}，固定跟著程式。${now.beside ? '' : tr`程式資料夾不能寫入，所以資料改放在這裡。`}`);
    paint(now.move);
    carrying(now.carry);
    mark();
  };
  usage.append(used, back);
  field.append(name, row, usage);
  sec.append(field, box.node, old, models, size, fixed);
  show();
  return { event: (e) => { if (e.type === 'moving' && now) paint(e); }, again: show };
}
