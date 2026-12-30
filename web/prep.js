// 背景處理：狀態怎麼寫、開關（選書頁的〔設定〕與閱讀頁的「改寫」分組共用）、書架上控制全部的那一列。
import { btn, el, reword, setOff, teller, toggle } from '/ui/gr-ui.js';
import { native, tr } from '/ui/text.js';
import { api } from './reader/store.js';

export const span = (s) => (s >= 5400 ? tr`${(s / 3600).toFixed(1)} 小時` : s >= 90 ? tr`${Math.round(s / 60)} 分` : tr`${s} 秒`);
/** 這個模型改寫一頁大約等多久（engine.pace()）；還沒跑過是空的。 */
export const aPage = (s) => (s ? tr`一頁大約等 ${span(Math.max(1, Math.round(s)))}` : '');

/** 小程式回報的狀態 → 一句話。 */
export function prepText(p) {
  if (!p || p.state === 'off') return '';
  if (p.state === 'none') return Object.values(p.detail).some((d) => d.hold && d.kinds.length) ? tr`要處理的書都暫停著` : tr`沒有要處理的書`;
  if (p.state === 'done') return tr`都已完成`;
  const more = p.more ? tr`，後面還有 ${p.more} 本` : '';
  return tr`${p.state === 'work' ? tr`處理中` : tr`等模型：`}《${p.title}》${p.percent}%，約剩 ${span(p.eta_s)}${more}`;
}

const named = (kinds) => kinds.map((k) => (k === 'ZH' || k.startsWith('T-') ? native : k)).join(tr`、`);
const titled = (t) => tr`《${t}》`;
const OFF = { loading: tr`載入中`, warming: tr`載入中`, paused: tr`模型暫停`, stopped: tr`沒有啟動`, none: tr`沒有模型`, error: tr`模型出錯` };
const ERRAND = { ask: tr`查字`, words: tr`補單詞本的中文`, story: tr`複習短文`, other: tr`家裡其他人的` };

/** 模型現在怎樣（書架標題旁邊那顆）。engine＝模型的狀態、doing＝手上這一件（rewrite.py 的 doing）、p＝背景處理的狀態。
    回傳 { state 圓點, text 按鈕上的字, n 右邊的數字, rows: [[名稱, 第一行, 第二行]…] }。 */
export function modelState(engine, doing, p) {
  const ready = engine.state === 'ready', off = p.state === 'off', what = ready ? doing.what : '', book = p.book_id ? p : null;
  const share = (id, k) => { const [have, all] = p.detail?.[id]?.share[k] ?? [0, 1]; return have >= all ? 100 : Math.min(99, Math.floor((100 * have) / all)); };
  const left = (b) => [named((p.detail?.[b.book_id]?.kinds ?? []).filter((k) => share(b.book_id, k) < 100)), tr`約 ${span(b.eta_s)}`].filter(Boolean).join(tr`，`);
  const rows = [], mine = what === 'book' && doing.book_id === book?.book_id;
  if (what === 'book') rows.push([tr`現在：`, titled(doing.title), mine ? tr`${named([doing.level])} ${share(doing.book_id, doing.level)}%，整本約剩 ${span(book.eta_s)}` : named([doing.level])]);
  else if (what === 'near') rows.push([tr`現在：`, titled(doing.title), tr`正在讀的這幾頁，${named([doing.level])}`]);
  else if (what) rows.push([tr`現在：`, ERRAND[what], '']);
  else rows.push([tr`現在：`, ready ? tr`沒有在處理` : tr`停著`, '']);
  const line = book ? [...(mine ? [] : [book]), ...(p.next ? [p.next] : [])] : [], total = book ? p.more + (mine ? 0 : 1) : 0;
  if (line.length) rows.push([tr`接著：`, titled(line[0].title), left(line[0])]);
  if (total > 1) rows.push([tr`再來：`, tr`還有 ${total - 1} 本`, '']);
  if (off) rows.push([tr`接著：`, tr`全部暫停中`, '']);
  else if (!line.length && !mine) rows.push([tr`接著：`, prepText(p), '']);
  const text = engine.closed && !ready ? tr`不能使用` : !ready ? OFF[engine.state] ?? OFF.stopped : what ? tr`處理中` : off ? tr`已暫停` : tr`待命中`;
  return { state: engine.state === 'error' ? 'bad' : !ready || !what && off ? 'idle' : what ? 'busy' : 'ok', text, n: mine ? `${book.percent}%` : '', rows };
}

/** 書架上控制全部的：said 模型現在怎樣（按了看現在在做什麼、接著做什麼）、acts 三顆按鈕，放哪裡由書架頁決定。onPrep(狀態)＝按了之後；onWrong(訊息)。 */
export function prepAll(onPrep, onWrong) {
  const status = teller(tr`模型`), message = el('div', 'gr-sm'), list = el('dl', 'gr-pairs'), said = status.node;
  let drawn = '';
  const send = (go) => async () => { try { onPrep(await api('PUT', '/api/prep', { do: go })); } catch (e) { onWrong(e.message); } };
  const stop = btn(tr`全部暫停`, send('stop')), resume = btn(tr`接續之前`, send('resume')), start = btn(tr`全部開始`, send('start'));
  const acts = [stop, resume, start];
  status.box.append(message, list);
  return { said, acts, /** 按鈕上的字與打開的那一塊。 */ tell(engine, doing, p) {
    const { state, text, n, rows } = modelState(engine, doing, p);
    status.set(state, text, n);
    const says = ['error', 'none'].includes(engine.state) || engine.closed && engine.state !== 'ready' ? engine.message : engine.source ? tr`用外部 API（${engine.model}）` : ''; // 其他的按鈕上已經寫了，不重複
    reword(message, says);
    message.hidden = !says;
    message.classList.toggle('gr-is-bad', state === 'bad');
    if (drawn === JSON.stringify(rows)) return;
    drawn = JSON.stringify(rows);
    list.replaceChildren(...rows.flatMap(([name, first, second]) => {
      const dd = el('dd');
      dd.append(el('div', '', first), ...(second ? [el('div', 'gr-sm', second)] : []));
      return [el('dt', '', name), dd];
    }));
  }, show(p, any) { // any＝書架上有可以準備的書：先把位置留好，資料來了才不會往下跳
    const books = Object.values(p.detail ?? {}), off = p.state === 'off', held = (...how) => books.some((d) => how.includes(d.hold));
    for (const x of [said, ...acts]) x.hidden = !any;
    const set = (b, bad, why, hint) => { setOff(b, bad, why); if (!bad) b.title = hint; };
    set(stop, off || !['work', 'wait'].includes(p.state), off ? tr`已經全部暫停了` : tr`現在沒有在處理`, tr`每一本都停下來，記得哪幾本原本在做`);
    set(resume, !off && !held('all'), tr`沒有跟著全部暫停的書`, tr`只接著做全部暫停之前在做的，單獨暫停的繼續停著`);
    set(start, !off && !held('all', 'self'), tr`沒有暫停中的書`, tr`連單獨暫停的也一起開始；設成不處理的不會`);
  } };
}

/** 開關，下面是說明與現在的狀態。哪一本要處理什麼在書架上逐本決定（ready.js）。save(改了什麼)。回傳 set(設定值)、tell(狀態)。 */
export function prepRows(box, values, save) {
  const row = el('div', 'gr-row'), note = el('div', 'gr-sm'), said = el('div', 'gr-sm');
  const on = toggle(values.prep, (v) => { values.prep = v; save({ prep: v }); show(v); }, tr`背景處理`);
  row.append(el('div', '', tr`空閒時先做好`), on.node);
  said.setAttribute('role', 'status');
  box.append(row, note, said);
  const show = (v) => {
    note.textContent = values.source ? tr`現在用外部 API，要花錢：只做你在書架上逐本選了、按過〔開始處理〕的書。` : tr`每本書要處理哪幾種，在書架上按封面下面那一塊決定。`;
    note.hidden = said.hidden = !v;
  };
  show(values.prep);
  return {
    set(v) { on.set(v.prep); show(v.prep); },
    tell(p) { said.textContent = prepText(p) || '　'; },
  };
}
