// 閱讀頁怎麼操作。第一次開書時出現一次，之後在選書頁的〔設定〕可以再看。
import { btn, dialog, el } from '/ui/gr-ui.js';

const key = (k) => ({ Enter: 'Enter', ' ': '空白鍵', ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓' }[k] ?? k);
export function showTips(settings, onClose) {
  const box = dialog('操作說明', onClose), list = el('dl', 'gr-tips');
  for (const [what, how] of [
    ['翻頁', '點書的左邊或右邊空白，也可以用方向鍵或滾輪。'],
    ['工具列', '平常會收起來。滑鼠移到視窗最上面或最下面就出現，目錄、搜尋、書籤、設定都在那裡。'],
    ['改寫', `四周的藍圈是進度。變成綠色時點一下書頁，或按 ${key(settings.key_swap)}，這一頁就換成改寫版。之後翻的頁，準備好了會直接是改寫版。`],
    ['難度', `上方改寫旁邊的〔−〕〔＋〕，減是更簡單、加是更難。也可以按 ${key(settings.key_easier)}、${key(settings.key_harder)}。`],
    ['看哪一種', '單頁時，上方正中央選改寫、中文或原文。對照時，那裡左邊的按鈕是左頁、右邊的是右頁。'],
    ['對照', `上方選〔對照〕，或按 ${key(settings.key_compare)}，左右並排看。`],
    ['查字', `點一下單字看意思${settings.auto_add ? '，並且加入單詞本' : ''}。點兩下看整句中文。拖曳選幾個字，可以查片語。`],
  ]) list.append(el('dt', 'gr-sm', what), el('dd', '', how));
  const acts = el('div', 'gr-acts');
  acts.append(btn('知道了', () => box.close()));
  box.node.append(list, acts);
  box.node.addEventListener('keydown', (e) => e.stopPropagation()); // 不要在說明後面翻頁、換難度
  box.open();
}
