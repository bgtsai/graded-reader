// 背景準備：狀態怎麼寫、開關。選書頁的〔設定〕與閱讀頁的「改寫」分組共用。
import { el, toggle } from '/ui/gr-ui.js';

export const span = (s) => (s >= 5400 ? `${(s / 3600).toFixed(1)} 小時` : s >= 90 ? `${Math.round(s / 60)} 分` : `${s} 秒`);

/** 小程式回報的狀態 → 一句話。 */
export function prepText(p) {
  if (!p || p.state === 'off') return '';
  if (p.state === 'none') return '沒有要準備的書';
  if (p.state === 'done') return '都準備好了';
  const more = p.more ? `，後面還有 ${p.more} 本` : '';
  return `${p.state === 'work' ? '正在準備' : '等模型：'}《${p.title}》${p.percent}%，約剩 ${span(p.eta_s)}${more}`;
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
