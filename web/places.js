// 書架、單詞本、複習三頁最上面、最右邊的三格：順序永遠一樣，現在這一頁的那一格是按下去的樣子。
// 每一頁自己決定放進哪幾格（格線不同），這裡只管是哪三顆、按了去哪裡。
import { btn } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './reader/store.js';

/** now＝現在這一頁（shelf／words／review）；to＝某一格要去別的網址時的函式 { words() }。回傳三顆按鈕，從左到右。 */
export function places(now, to = {}) {
  const make = (key, name, path) => {
    const b = btn(name, () => { if (key !== now) location.href = to[key]?.() ?? path; });
    if (key === now) b.setAttribute('aria-current', 'page');
    return b;
  };
  const all = [make('shelf', tr`書架`, '/'), make('words', tr`單詞本`, '/words'), make('review', tr`複習`, '/review')], [, , review] = all;
  /** 還有幾個要複習，寫在按鈕上。 */
  const count = () => { if (now !== 'review') api('GET', '/api/review/count').then(({ due, new: fresh }) => { review.textContent = due + fresh ? tr`複習 ${due + fresh}` : tr`複習`; }).catch(() => {}); }; // 只是按鈕上的數字；換頁時會被瀏覽器切斷
  return { all, count };
}
