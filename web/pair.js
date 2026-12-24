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
app.append(el('h1', 'gr-t-page', tr`跟電腦配對`), el('p', '', tr`電腦的書架按〔其他裝置〕，輸入上面的 6 位數配對碼。`), form, said);

function scanned() {
  const key = location.hash.slice(1);
  if (!key) return;
  history.replaceState(null, '', '/pair'); // 鑰匙只能用一次，不留在網址與歷史裡
  send({ key });
}
addEventListener('hashchange', scanned); // 停在這一頁時又掃了一次
scanned();
