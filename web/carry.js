// 換位置時的那一塊問答（askBox，資料與模型共用），以及「新下載的模型」換位置時問要不要把正在用的一起搬。
import { btn, el, setOff } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { gb, tell } from './sources.js';

/** 一塊問答：一句話、進度、幾顆按鈕。paint(d, stop, over)＝照小程式說的進度畫；做完或沒做成時呼叫 over(d)。
 *  請求的回應可能比推來的還晚到，所以看 d.n，舊的不畫；按了開始先設 moving，一下子就做完的才會說。 */
export function askBox() {
  const node = el('div', 'gr-inset s-get'), asked = el('div', 'gr-sm'), bar = el('div', 'gr-bar'), full = el('span'), acts = el('div', 'gr-row gr-start p-acts');
  const box = { node, asked, moving: false, n: 0 };
  asked.setAttribute('role', 'status');
  bar.append(full);
  node.append(asked, bar, acts);
  box.say = (text, bad, ...buttons) => {
    tell(asked, text, bad);
    acts.replaceChildren(...buttons);
    acts.hidden = !buttons.length;
    bar.hidden = !box.moving;
    node.hidden = !text;
  };
  box.paint = (d, stop, over) => {
    if (d.n < box.n) return;
    const was = box.moving, fresh = acts.firstChild !== stop;
    box.n = d.n;
    box.moving = d.state === 'running';
    if (box.moving) {
      full.style.width = `${100 * d.done / Math.max(1, d.total)}%`;
      if (fresh) box.say(d.message, false, stop);
      else { tell(asked, tr`${d.message}　${gb(d.done)}／${gb(d.total)}`); bar.hidden = false; }
    } else if (was) over(d);
  };
  box.say('');
  return box;
}

/** 「新下載的模型」那一格用。回傳 { node, ask, paint }；ask(新位置, 只換位置的那個動作, 恢復原狀)。 */
export function carryModel(done) {
  const box = askBox(), send = (what, body) => api('POST', `/api/carry/${what}`, body);
  let reset = () => {};
  const close = () => { box.say(''); reset(); };
  const stop = btn(tr`停止`, async () => { try { box.paint(await send('stop', {}), stop, over); } catch (e) { box.say(e.message, true); } });
  const over = (d) => { box.say(d.message, d.state === 'error', btn(tr`知道了`, close)); done(); };
  const paint = (d) => box.paint(d, stop, over);
  const ask = async (folder, only, back) => {
    if (box.moving) return;
    reset = back;
    const no = btn(tr`取消`, close), wrong = (e) => box.say(e.message, true, no);
    let d;
    try { d = await send('look', { folder }); } catch (e) { wrong(e); return; }
    if (!d.items.length) { box.say(''); await only(); return; }
    const go = btn(tr`一起搬`, async () => { try { const got = await send('move', { folder }); box.moving = true; paint(got); } catch (e) { wrong(e); } });
    const stay = btn(tr`不搬`, async () => { box.say(''); await only(); });
    const why = d.clash ? tr`那裡已經有一個不一樣的 ${d.clash}，不能一起搬。` : !d.fits ? tr`要 ${gb(d.need)}，那個磁碟只剩 ${gb(d.free)}，放不下。` : '';
    setOff(go, !!why, why);
    const what = d.items.length > 1 ? tr`模型和 llama.cpp` : d.items[0] === 'model_path' ? tr`模型` : 'llama.cpp';
    box.say(tr`正在用的${what}（${gb(d.size)}）在 ${d.from}，要一起搬到 ${d.folder} 嗎？${why || (d.need ? tr`會先複製、核對過，再刪掉原本的，這段時間可以照常看書。` : tr`搬的時候模型會停一下，搬好自己再載入。`)}`
      + `${d.left ? tr`llama.cpp 會留在 ${d.left}，那個資料夾裡還有別的東西。` : ''}${d.theirs ? tr`別的程式也在用這個檔案的話，選〔不搬〕。` : ''}`, !!why, go, stay, no);
  };
  return { node: box.node, ask, paint };
}
