// 背景準備：狀態怎麼寫、開關（選書頁的〔設定〕與閱讀頁的「改寫」分組共用）、書架上控制全部的那一列。
import { btn, el, setOff, toggle } from '/ui/gr-ui.js';
import { api } from './reader/store.js';

export const span = (s) => (s >= 5400 ? `${(s / 3600).toFixed(1)} 小時` : s >= 90 ? `${Math.round(s / 60)} 分` : `${s} 秒`);

/** 小程式回報的狀態 → 一句話。 */
export function prepText(p) {
  if (!p || p.state === 'off') return '';
  if (p.state === 'none') return Object.values(p.detail).some((d) => d.hold && d.kinds.length) ? '要準備的書都暫停著' : '沒有要準備的書';
  if (p.state === 'done') return '都準備好了';
  const more = p.more ? `，後面還有 ${p.more} 本` : '';
  return `${p.state === 'work' ? '正在準備' : '等模型：'}《${p.title}》${p.percent}%，約剩 ${span(p.eta_s)}${more}`;
}

/** 書架上控制全部的那一列：現在在做什麼，右邊三顆按鈕。onPrep(狀態)＝按了之後；onWrong(訊息)。 */
export function prepAll(onPrep, onWrong) {
  const node = el('div', 'gr-row s-prep'), said = el('div', 'gr-sm gr-line1'), acts = el('div', 'gr-row');
  const send = (go) => async () => { try { onPrep(await api('PUT', '/api/prep', { do: go })); } catch (e) { onWrong(e.message); } };
  const stop = btn('全部暫停', send('stop')), resume = btn('接續之前', send('resume')), start = btn('全部開始', send('start'));
  acts.setAttribute('role', 'group');
  acts.setAttribute('aria-label', '背景準備');
  said.setAttribute('role', 'status');
  acts.append(stop, resume, start);
  node.append(said, acts);
  return { node, show(p, any) { // any＝書架上有可以準備的書：先把位置留好，資料來了才不會往下跳
    const books = Object.values(p.detail ?? {}), off = p.state === 'off', held = (...how) => books.some((d) => how.includes(d.hold));
    node.hidden = !any;
    said.textContent = said.title = !books.length ? '' : off ? '準備全部暫停著' : prepText(p);
    const set = (b, bad, why, hint) => { setOff(b, bad, why); if (!bad) b.title = hint; };
    set(stop, off || !['work', 'wait'].includes(p.state), off ? '已經全部暫停了' : '現在沒有在準備', '每一本都停下來，記得哪幾本原本在做');
    set(resume, !off && !held('all'), '沒有跟著全部暫停的書', '只接著做全部暫停之前在做的，單獨暫停的繼續停著');
    set(start, !off && !held('all', 'self'), '沒有暫停中的書', '連單獨暫停的也一起開始；設成不要準備的不會');
  } };
}

/** 開關，下面是說明與現在的狀態。哪一本要準備什麼在書架上逐本決定（ready.js）。save(改了什麼)。回傳 set(設定值)、tell(狀態)。 */
export function prepRows(box, values, save) {
  const row = el('div', 'gr-row'), note = el('div', 'gr-sm'), said = el('div', 'gr-sm');
  const on = toggle(values.prep, (v) => { values.prep = v; save({ prep: v }); show(v); }, '背景準備');
  row.append(el('div', '', '空閒時先做好'), on.node);
  said.setAttribute('role', 'status');
  box.append(row, note, said);
  const show = (v) => {
    note.textContent = values.source ? '現在用外部 API，要花錢：只做你在書架上逐本選了、按過〔開始準備〕的書。' : '每本書要準備哪幾種，在書架上按封面下面那一塊決定。';
    note.hidden = said.hidden = !v;
  };
  show(values.prep);
  return {
    set(v) { on.set(v.prep); show(v.prep); },
    tell(p) { said.textContent = prepText(p) || '　'; },
  };
}
