// 其他裝置第一次連進來：掃 QR 來的（網址 # 後面有鑰匙）自動配對，不然輸入配對碼。
import { btn, el } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { followScheme } from './theme.js';

const app = document.getElementById('app'), said = el('div', 'p-said gr-sm'), touch = navigator.maxTouchPoints > 1;
said.setAttribute('role', 'status');
followScheme(document.body);

async function send(body) {
  said.classList.remove('gr-is-bad');
  said.textContent = tr`配對中`;
  let d = null;
  try {
    const r = await fetch('/api/pair', { method: 'POST', body: JSON.stringify({ ...body, touch }) });
    d = await r.json();
    if (r.ok) { location.replace('/'); return; }
  } catch (e) { console.error('[gr]', e); }
  said.textContent = d?.message ?? tr`連不上電腦，確認它開著、在同一個 Wi-Fi。`;
  said.classList.add('gr-is-bad');
}

const form = el('form', 'p-code'), field = el('input', 'gr-input gr-big');
field.type = 'text';
field.inputMode = 'numeric';
field.maxLength = 7;
field.autocomplete = 'one-time-code';
field.setAttribute('aria-label', tr`配對碼`);
const go = btn(tr`配對`, () => form.requestSubmit ? form.requestSubmit() : submit());
go.classList.add('gr-big');
form.append(field, go);
const submit = () => { const code = field.value.replace(/\D/g, ''); if (code.length === 6) send({ code }); else { said.textContent = tr`配對碼是 6 個數字`; said.classList.add('gr-is-bad'); field.focus(); } };
form.addEventListener('submit', (e) => { e.preventDefault(); submit(); });
const { nas } = document.body.dataset; // 沒有螢幕的主機：first＝還沒有管理者，more＝有了
app.append(el('h1', 'gr-t-page', nas === 'first' ? tr`第一次使用` : nas ? tr`配對` : tr`跟電腦配對`), el('p', '', nas === 'first' ? tr`管理者的配對碼寫在容器的紀錄裡。在 NAS 的 Container Manager 打開 graded-reader 這個容器的「日誌」，輸入裡面的 6 位數。`
  : nas ? tr`請管理者打開書架的〔其他裝置〕，輸入上面的 6 位數配對碼。` : tr`電腦的書架按〔其他裝置〕，輸入上面的 6 位數配對碼。`), form, said);

async function scanned() {
  const key = location.hash.slice(1);
  if (!key) return;
  history.replaceState(null, '', '/pair'); // 鑰匙只能用一次，不留在網址與歷史裡
  if (!key.startsWith('~')) { send({ key }); return; }
  // 家裡的電腦打開主機的書架（web/host.js）：這個瀏覽器配對過就直接過去，不要每次都多一台裝置
  const known = await fetch('/api/status').then((r) => r.ok, () => false);
  if (known) location.replace('/'); else send({ key: key.slice(1) });
}
addEventListener('hashchange', scanned); // 停在這一頁時又掃了一次
scanned();
