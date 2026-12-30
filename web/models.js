// 模型來源：這台電腦的一組、每個外部 API 各一組。清單、新增與編輯、現在用外部 API 時的說明。
import { btn, dialog, el, setOff, toggle } from '/ui/gr-ui.js';
import { joined, tr } from '/ui/text.js';
import { bookText, money, tokens } from './cost.js';
import { api } from './reader/store.js';
import { nameOf } from './people.js';
import { tell } from './sources.js';

/** 常見的幾家：名稱 → 網址。都是 OpenAI 相容的格式。 */
const KNOWN = {
  Claude: 'https://api.anthropic.com/v1', OpenAI: 'https://api.openai.com/v1', Gemini: 'https://generativelanguage.googleapis.com/v1beta/openai', OpenRouter: 'https://openrouter.ai/api/v1',
  DeepSeek: 'https://api.deepseek.com/v1', Groq: 'https://api.groq.com/openai/v1',
};
const CURRENCY = { USD: tr`美元`, TWD: tr`台幣`, CNY: tr`人民幣`, EUR: tr`歐元`, JPY: tr`日圓` };
const host = (url) => { try { return new URL(url).host; } catch { return url; } };

/** sec＝設定裡「模型」那一段。local＝只有用這台電腦的模型時才顯示的東西。values＝設定值。family＝家裡的人。onSwitch()＝換了來源。 */
export async function modelSources(sec, local, values, family, onSwitch) {
  let got = await api('GET', '/api/sources');
  const box = el('div'), list = el('ul', 'gr-list gr-open m-list'), said = el('div', 'gr-sm'), more = el('div', 'gr-row'), out = el('div', 'gr-sec m-out');
  said.setAttribute('role', 'status');
  said.hidden = true;
  more.append(el('div', 'gr-sm', tr`外部 API 不用顯示卡，但要自己申請金鑰、照用量付錢給那一家。`), btn(tr`新增`, () => edit(null)));
  box.append(list, said, more);

  const use = async (id) => {
    try { got = await api('POST', `/api/sources/${id}/use`, {}); values.source = got.now; tell(said, ''); paint(); onSwitch(got.engine); } catch (e) { tell(said, e.message, true); }
  };
  const item = (id, name, note, change) => {
    const li = el('li'), row = el('div', 'gr-item'), text = el('div', 'm-name');
    text.append(el('div', '', name), el('div', 'gr-sm', note));
    row.append(text);
    if (change) { const b = btn(tr`編輯`, change); b.setAttribute('aria-label', tr`編輯 ${name}`); row.append(b); }
    if (id === got.now) { const now = el('span', 'm-now gr-sm gr-is-on', tr`使用中`); row.append(now); li.setAttribute('aria-current', 'true'); } else {
      const b = btn(tr`使用`, () => use(id));
      b.setAttribute('aria-label', tr`使用 ${name}`);
      row.append(b);
    }
    li.append(row);
    return li;
  };
  const paint = () => {
    const file = values.model_path.split(/[\\/]/).at(-1), now = got.sources.find((s) => s.id === got.now);
    list.replaceChildren(item(0, tr`這台電腦`, file || tr`還沒選模型`), ...got.sources.map((s) => item(s.id, s.name, s.locked ? tr`金鑰解不開，要重新填` : s.has_key ? tr`${s.model}（${host(s.url)}）` : tr`還沒有金鑰`, () => edit(s))));
    local.hidden = !!now;
    out.hidden = !now;
    if (now) outside(now);
  };

  /** 正在用外部 API：內文送到哪裡、花了多少、要不要多做。 */
  function outside(s) {
    const { month, all } = s.used, used = (u) => tr`${u.times.toLocaleString()} 次，${tokens(u.tok_in + u.tok_out)} token${u.cost === null ? '' : tr`，${money(u.cost, s.currency)}`}`;
    const row = (name, value) => { const r = el('div', 'gr-row'); r.append(el('div', '', name), typeof value === 'string' ? el('div', 'm-num', value) : value); return r; };
    const save = (d) => api('PUT', '/api/settings', d).then(() => Object.assign(values, d)).catch((e) => tell(said, tr`沒有存到：${e.message}`, true));
    out.replaceChildren(
      el('div', 'gr-sm', tr`正在讀的那幾頁、查的字和句子會送到 ${host(s.url)}。`),
      row(tr`這個月用了`, used(month)), row(tr`全部用了`, used(all)),
      ...(s.cap === null ? [] : [row(tr`一個月的上限`, money(s.cap, s.currency))]),
      ...(family.length > 1 ? family.map((p) => { const u = s.people.find((x) => x.person === p.id); return row(tr`${nameOf(p)}這個月用了`, u ? (u.cost === null ? tr`${tokens(u.tokens)} token` : money(u.cost, s.currency)) : p.id === 1 || s.share ? tr`沒有用` : tr`沒有開放`); }) : []),
      el('div', 'gr-sm', joined(bookText(s, values.levels.en ?? 'B1'), all.guessed && tr`中途停掉的對方沒有回報用量，那幾次是估的。`, s.price_in !== null && tr`實際收多少以那一家的帳單為準。`)),
      row(tr`上下各一級也先改寫`, toggle(values.api_near, (v) => save({ api_near: v }), tr`上下各一級也先改寫`).node),
      el('div', 'gr-sm', tr`關著的時候只做你選的那一級，換難度要等一下。打開大約是三倍的錢。`),
    );
  }

  // ---- 新增、編輯 ----
  function edit(s) {
    const d = dialog(s ? tr`編輯外部 API` : tr`新增外部 API`, () => {}), box = d.node, input = {};
    box.classList.add('s-set', 'm-edit');
    const field = (key, label, value, more = {}) => {
      const f = el('div', 'gr-field'), name = el('label', '', label), i = input[key] = el('input', 'gr-input');
      Object.assign(i, { id: `m-${key}`, value: value ?? '', spellcheck: false, autocomplete: 'off', ...more });
      name.htmlFor = i.id;
      f.append(name, i);
      box.append(f);
      return f;
    };
    if (!s) {
      const f = el('div', 'gr-field'), name = el('label', '', tr`哪一家`), pick = el('select', 'gr-input');
      pick.id = 'm-known';
      name.htmlFor = pick.id;
      pick.append(Object.assign(el('option', '', tr`自己填網址`), { value: '' }), ...Object.keys(KNOWN).map((k) => Object.assign(el('option', '', k), { value: k })));
      pick.addEventListener('change', () => {
        input.url.value = KNOWN[pick.value] ?? '';
        if (!input.name.value || KNOWN[input.name.value]) input.name.value = pick.value;
      });
      f.append(name, pick);
      box.append(f, el('div', 'gr-sm', tr`選一家會填好網址。沒列到的，只要是 OpenAI 相容的格式都可以用。`));
    }
    field('url', tr`網址`, s?.url, { placeholder: 'https://…/v1', inputMode: 'url' });
    field('key', tr`金鑰`, '', { type: 'password', placeholder: s?.has_key ? tr`已經存好，不換就留空` : '', autocomplete: 'new-password' });
    box.append(el('div', 'gr-sm', got.can_keep ? tr`用 Windows 加密，只有這台電腦的這個帳號解得開；不會出現在匯出和當機紀錄裡。` : tr`這個系統不能加密，只放在記憶體，小程式重開要再填一次。`));
    const names = el('datalist'), pick = field('model', tr`模型`, s?.model, { placeholder: tr`例如 claude-haiku-5-5` }), line = el('div', 'gr-row');
    names.id = 'm-models';
    input.model.setAttribute('list', names.id);
    line.append(input.model, btn(tr`列出`, async (e) => {
      const b = e.currentTarget;
      setOff(b, true, tr`正在問`);
      try {
        const { models } = await api('POST', '/api/sources/models', { ...typed(), id: s?.id });
        names.replaceChildren(...models.map((m) => Object.assign(el('option'), { value: m })));
        tell(told, tr`有 ${models.length} 個模型，在「模型」那一格打字就會列出來。`);
        input.model.focus();
      } catch (x) { tell(told, x.message, true); }
      setOff(b, false);
    }));
    pick.append(line, names);
    field('name', tr`名稱`, s?.name, { placeholder: tr`清單上顯示的，可以不填`, maxLength: 40 });

    // 價格
    const price = el('div', 'gr-sec');
    price.append(el('h3', 'gr-t-sec', tr`價格`), el('div', 'gr-sm', tr`每 100 萬個 token 多少錢，抄那一家的價目表。可以不填，只是看不到花了多少。`));
    box.append(price);
    const num = (key, label) => { const f = field(key, label, s?.[key] ?? '', { inputMode: 'decimal' }); f.classList.add('m-half'); input[key].addEventListener('input', guess); return f; };
    const both = el('div', 'gr-pair'), last = el('div', 'gr-pair');
    both.append(num('price_in', tr`輸入`), num('price_out', tr`輸出`));
    const cur = el('div', 'gr-field'), sel = el('select', 'gr-input'), label = el('label', '', tr`幣別`);
    sel.id = 'm-currency';
    label.htmlFor = sel.id;
    for (const c of got.currencies) sel.append(Object.assign(el('option', '', tr`${CURRENCY[c]}（${c}）`), { value: c }));
    sel.value = s?.currency ?? 'USD';
    sel.addEventListener('change', guess);
    cur.append(label, sel);
    last.append(cur, num('cap', tr`一個月最多花`));
    input.cap.placeholder = tr`不限`;
    const about = el('div', 'gr-sm');
    price.append(both, last, about);

    // 給家裡其他人用。只有自己一個人的時候不用問
    let share = s?.share ?? false;
    if (family.length > 1) {
      const part = el('div', 'gr-sec'), row = el('div', 'gr-row'), most = field('share_cap', tr`每人每月最多花`, s?.share_cap ?? '', { inputMode: 'decimal' });
      most.classList.add('m-half');
      row.append(el('div', '', tr`家裡其他人也能用`), toggle(share, (v) => { share = v; most.hidden = !v; }, tr`家裡其他人也能用`).node);
      most.hidden = !share;
      part.append(el('h3', 'gr-t-sec', tr`給家裡的人`), row, el('div', 'gr-sm', tr`錢都是你付。要先填價格，才算得出每個人花了多少；到了上限，那個人這個月就不能再用。`), most);
      box.append(part);
    }
    const value = (key) => { const t = input[key].value.trim().replace(/,/g, ''); return t === '' ? null : Number(t); };
    function guess() { const p = { rates: s?.rates, price_in: value('price_in'), price_out: value('price_out'), currency: sel.value }; about.textContent = [p.price_in, p.price_out].some(Number.isNaN) ? tr`價格要是數字。` : bookText(p, values.levels.en ?? 'B1'); }
    guess();

    const told = el('div', 'gr-sm m-told'), acts = el('div', 'gr-acts');
    told.setAttribute('role', 'status');
    told.hidden = true;
    const typed = () => {
      const o = { url: input.url.value, model: input.model.value, key: input.key.value, name: input.name.value, currency: sel.value, share };
      for (const k of ['price_in', 'price_out', 'cap', ...(input.share_cap ? ['share_cap'] : [])]) { o[k] = value(k); if (Number.isNaN(o[k])) throw new Error(tr`價格和上限要是數字。`); }
      return o;
    };
    const busy = async (b, text, go) => {
      setOff(b, true, text);
      tell(told, text);
      try { await go(); } catch (e) { tell(told, e.message, true); }
      setOff(b, false);
    };
    const save = btn(tr`儲存`, () => busy(save, tr`正在存`, async () => {
      const fresh = !s;
      got = await api('POST', `/api/sources${s ? `/${s.id}` : ''}`, typed());
      d.close();
      paint();
      if (fresh) await use(got.id ?? got.sources.at(-1).id); else onSwitch();
    }));
    const attempt = btn(tr`試一次`, () => busy(attempt, tr`正在改寫兩句話`, async () => {
      const r = await api('POST', '/api/sources/try', { ...typed(), id: s?.id });
      tell(told, tr`可以用，${r.seconds} 秒，用了 ${r.tok_in + r.tok_out} token。改寫成：${r.text}`);
    }));
    acts.append(save, attempt);
    if (s) acts.append(btn(tr`移除`, () => {
      const ask = dialog(tr`移除這一組？`, () => {}), row = el('div', 'gr-acts');
      ask.node.append(el('p', '', tr`「${s.name}」的金鑰會刪掉，要用得重新填。改寫好的內容都會留著。`), row);
      row.append(btn(tr`移除`, async () => {
        ask.close();
        try { got = await api('DELETE', `/api/sources/${s.id}`); values.source = got.now; d.close(); paint(); onSwitch(); } catch (e) { tell(told, e.message, true); }
      }), btn(tr`取消`, () => ask.close()));
      ask.open();
    }));
    acts.append(btn(tr`取消`, () => d.close()));
    box.append(told, acts, el('div', 'gr-sm', tr`〔試一次〕會真的送出兩句話，不到 500 個 token。`));
    d.open();
  }

  sec.append(box, out);
  paint();
  return { paint, async again() { got = await api('GET', '/api/sources'); paint(); } };
}
