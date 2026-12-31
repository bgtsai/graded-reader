// 閱讀頁怎麼操作。第一次開書時出現一次，之後在選書頁的〔設定〕可以再看。
import { btn, dialog, el } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';

const key = (k) => ({ Enter: 'Enter', ' ': tr`空白鍵`, ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓' }[k] ?? k);
export function showTips(settings, onClose) {
  const box = dialog(tr`操作說明`, onClose), list = el('dl', 'gr-tips');
  for (const [what, how] of [
    [tr`翻頁`, tr`點書的左邊或右邊空白，也可以用方向鍵或滾輪。`],
    [tr`工具列`, tr`平常會收起來。滑鼠移到視窗最上面或最下面就出現，目錄、搜尋、書籤、設定都在那裡。`],
    [tr`改寫`, tr`四周的藍圈是進度。變成綠色時點一下書頁，或按 ${key(settings.key_swap)}，這一頁就換成改寫版。之後翻的頁，處理好了會直接是改寫版。`],
    [tr`難度`, tr`上方改寫旁邊的〔−〕〔＋〕，減是更簡單、加是更難。也可以按 ${key(settings.key_easier)}、${key(settings.key_harder)}。`],
    [tr`看哪一種`, tr`單頁時，上方正中央選語言和難度，書自己的語言第一格是原文。對照時，那裡左邊的按鈕是左頁、右邊的是右頁。`],
    [tr`對照`, tr`上方選〔對照〕，或按 ${key(settings.key_compare)}，左右並排看。`],
    [tr`查字`, tr`點一下單字看意思${settings.auto_add ? tr`，並且加入單詞本` : ''}。點兩下看整句中文。拖曳選幾個字，可以查片語。`],
  ]) list.append(el('dt', 'gr-sm', what), el('dd', '', how));
  const acts = el('div', 'gr-acts');
  acts.append(btn(tr`知道了`, () => box.close()));
  box.node.append(list, acts);
  box.node.addEventListener('keydown', (e) => e.stopPropagation()); // 不要在說明後面翻頁、換難度
  box.open();
}
