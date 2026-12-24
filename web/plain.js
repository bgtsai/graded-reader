// 原文本來就夠簡單的書：不用改寫。小程式那邊的背景準備用同一個判斷（prep.py 的 plain）。
/** 原文的級數跟想看的一樣、或更簡單。grade＝小程式估的（只有英文書有）；pack＝這本書的語言。 */
export function enough(pack, grade, level) {
  const at = pack?.code === 'en' && grade ? pack.levels.indexOf(grade.level) : -1;
  return at >= 0 && at <= pack.levels.indexOf(level);
}
/** 自己選了要準備這一級＝就是要改寫。choice：{ mode, kinds }。 */
export const forced = (choice, level) => choice?.mode === 'pick' && !!choice.kinds?.includes(level);
/** 打開時直接看原文嗎。view＝使用者在這本書選過的（original／rewrite），選過就照他的。 */
export const opensPlain = ({ pack, grade, level, view, choice }) => !view && enough(pack, grade, level) && !forced(choice, level);
