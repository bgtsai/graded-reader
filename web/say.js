// 單字的共用小東西：唸出來、在句子裡標出那個字。查字卡片、單詞本、複習共用。
import { el } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';

const SPEAKER = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
  + '<path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 5.5a9 9 0 0 1 0 13"/></svg>';

/** 那種語言的語音；電腦沒有就不顯示喇叭。清單要先問過一次，瀏覽器才開始載。 */
export function voice(lang = 'en-US') {
  const all = window.speechSynthesis?.getVoices() ?? [];
  for (const want of [lang, ...(lang.startsWith('en') ? ['en-GB'] : []), lang.split('-')[0]]) {
    const same = all.filter((v) => v.lang.replace('_', '-').startsWith(want));
    if (same.length) return same.find((v) => v.localService) ?? same[0];
  }
  return null;
}
/** 喇叭按鈕；沒有那種語音回傳 null。 */
export function speaker(word, lang) {
  const said = voice(lang);
  if (!said) return null;
  const b = el('button', 'gr-icon gr-raised');
  b.type = 'button';
  b.innerHTML = SPEAKER;
  b.title = tr`唸出來`;
  b.setAttribute('aria-label', tr`唸出來`);
  b.addEventListener('click', () => {
    const u = new SpeechSynthesisUtterance(word);
    u.voice = said;
    u.lang = said.lang;
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  });
  return b;
}

/** 句子裡這個字（或片語）的每一處：[起, 迄]。前後不能還是字母。舊的 Safari 不認得往回看的寫法，所以自己看前一個字。 */
export function spots(text, word) {
  const out = [], find = new RegExp(`${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{M}])`, 'giu');
  for (const m of text.matchAll(find)) if (m[0] && !/[\p{L}\p{M}]$/u.test(text.slice(0, m.index))) out.push([m.index, m.index + m[0].length]);
  return out;
}
/** 把句子放進 node，那個字用 make(字) 換掉。 */
export function dressed(node, text, word, make, every = false) {
  let from = 0;
  for (const [a, b] of spots(text, word).slice(0, every ? undefined : 1)) {
    node.append(text.slice(from, a), make(text.slice(a, b)));
    from = b;
  }
  node.append(text.slice(from));
}
