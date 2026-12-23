// 背景準備：狀態怎麼寫、開關。選書頁的〔設定〕與閱讀頁的「改寫」分組共用。
import { el, seg, toggle } from '/ui/gr-ui.js';

export const span = (s) => (s >= 5400 ? `${(s / 3600).toFixed(1)} 小時` : s >= 90 ? `${Math.round(s / 60)} 分` : `${s} 秒`);

/** 小程式回報的狀態 → 一句話。 */
export function prepText(p) {
  if (!p || p.state === 'off') return '';
  if (p.state === 'none') return '沒有要準備的書';
  if (p.state === 'done') return '都準備好了';
  const more = p.more ? `，後面還有 ${p.more} 本` : '';
  return `${p.state === 'work' ? '正在準備' : '等模型：'}《${p.title}》${p.percent}%，約剩 ${span(p.eta_s)}${more}`;
}

/** 兩列：開關、範圍；下面是說明與現在的狀態。save(改了什麼)。回傳 set(設定值)、tell(狀態)。 */
export function prepRows(box, values, save) {
  const row = (name, control) => { const r = el('div', 'gr-row'); r.append(el('div', '', name), control); box.append(r); return r; };
  const on = toggle(values.prep, (v) => { save({ prep: v }); show(v); }, '背景準備');
  row('空閒時把整本做完', on.node);
  const scope = seg([['current', '目前'], ['shelf', '全部']], values.prep_scope, (v) => save({ prep_scope: v }));
  scope.node.setAttribute('aria-label', '準備哪些書');
  const which = row('準備哪些書', scope.node), told = el('div', 'gr-sm', '目前＝最後讀的那一本，全部＝沒讀完的都做。'), said = el('div', 'gr-sm');
  said.setAttribute('role', 'status');
  box.append(told, said);
  const show = (v) => { which.hidden = told.hidden = said.hidden = !v; };
  show(values.prep);
  return {
    set(v) { on.set(v.prep); scope.set(v.prep_scope); show(v.prep); },
    tell(p) { said.textContent = prepText(p) || '　'; },
  };
}
