// 對照時左右各放什麼：每種語言的書各記各的（設定 sides），沒有的照以前共用的那兩個。小程式那邊是 settings.py 的 sides_of()。
export const sidesOf = (values, code) => values.sides?.[code] ?? [values.compare_left, values.compare_right];
/** 左邊或右邊改放別的；跟另一邊一樣時，兩邊就對調。 */
export const putSide = ([a, b], side, what) => (side === 'left' ? [what, what === b ? a : b] : [what === a ? b : a, what]);
/** 書就是母語寫的：沒有翻譯，設定裡選過翻譯的這一次換成別的，不存回設定。 */
export function untranslated(settings) {
  if (settings.mode === 'zh') settings.mode = 'rewrite';
  if (settings.single === 'zh') settings.single = 'rewrite';
  for (const [k, other] of [['compare_left', 'compare_right'], ['compare_right', 'compare_left']]) if (settings[k] === 'zh') settings[k] = settings[other] === 'simple' ? 'original' : 'simple';
}
