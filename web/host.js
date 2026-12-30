// 連到主機的那台 PC 打開小程式：連得上就直接去主機的書架，連不上才停在這一頁，一直試到連上（join.py）。
import { btn, el, reword } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { live } from './live.js';
import { api } from './reader/store.js';
import { followScheme } from './theme.js';

const SAY_MS = 600, AGAIN_MS = 3000; // 一下子就連上的不閃一塊出來；連不上隔多久再試
const box = el('section', 'gr-box u-box'), title = el('h1', 'gr-t-sec', tr`正在打開主機的書架`), said = el('p', 'gr-sm', tr`連上之後會自己過去。`), acts = el('div', 'gr-acts gr-far');
let timer = 0, turn = 0;
followScheme(document.body);
said.setAttribute('role', 'status');
acts.append(btn(tr`再試一次`, () => go()), btn(tr`先用這台`, () => { turn = -1; location.href = '/here'; }), btn(tr`設定`, () => { turn = -1; location.href = '/here#set=data'; }));
box.append(title, said, acts);
box.hidden = true;
document.getElementById('app').append(box);
setTimeout(() => { box.hidden = false; }, SAY_MS);
live(() => {}, () => {});

async function go() {
  if (turn < 0) return;
  const mine = turn += 1;
  clearTimeout(timer);
  try {
    const { url } = await api('POST', '/api/host/open');
    if (mine === turn) location.replace(url);
  } catch (e) {
    if (mine !== turn) return;
    reword(title, tr`連不上主機`);
    reword(said, e.message);
    said.classList.add('gr-is-bad');
    timer = setTimeout(go, AGAIN_MS);
  }
}
go();
