// 程式設定（在選書頁）：通用設定、語言、一般、書庫、模型、資料、關於七類；打字可以找。
import { btn, dialog, el, seg, sides, stepper, toggle } from '/ui/gr-ui.js';
import { finder, pointOut, settingsIn } from '/ui/gr-form.js';
import { tr } from '/ui/text.js';
import { about } from './about.js';
import { api } from './reader/store.js';
import { prepRows } from './prep.js';
import { carryModel } from './carry.js';
import { lendModel } from './lend.js';
import { modelSources } from './models.js';
import { joinPart } from './join.js';
import { dataPlace } from './place.js';
import { languages } from './packs.js';
import { openPrompts } from './prompts.js';
import { Sources } from './sources.js';
import { setShelfScheme, shelfScheme } from './theme.js';
import { setfileRows } from './setfile.js';
import { showTips } from './tips.js';

const CATS = [['usual', tr`通用設定`], ['language', tr`語言`], ['general', tr`一般`], ['library', tr`書庫`], ['model', tr`模型`], ['data', tr`資料`], ['about', tr`關於`]];

/** at＝直接打開哪一類（網址 /#set=model）。usual(元素)＝把通用設定畫進去；onLibrary()：書庫換了；engine()：現在的模型狀態。回傳 { event } 讓外面把小程式推來的事件交給它。 */
export async function openProgram({ at, usual, onLibrary, engine, prep, onClose }) {
  const [from, { spec, here }] = await Promise.all([Sources.load(), api('GET', '/api/settings')]), { values, status } = from, { nas } = status; // nas＝跑在沒有螢幕的主機上：模型、更新、搬資料這些用不到
  const family = here ? (await api('GET', '/api/lan')).people.filter((p) => !p.until) : [];
  const live = {}, models = el('div');
  const put = (d, said) => api('PUT', '/api/settings', d).then(() => { said.hidden = true; }).catch((e) => { said.textContent = tr`沒有存到：${e.message}`; said.hidden = false; });
  const box = dialog(tr`設定`, () => { live.event = null; onClose?.(); });
  box.node.classList.add('s-set');
  // 其他裝置只看得到兩三段，不分類，直接往下捲
  const side = here && sides(box, CATS, at);
  const part = (kind, title, note) => {
    const sec = el('div', 'gr-sec');
    sec.append(el('h3', 'gr-t-sec', title));
    if (note) sec.append(el('div', 'gr-sm', note));
    (side ? side.pane(kind) : box.node).append(sec);
    return sec;
  };

  // ---- 通用設定 ----
  const opens = usual && await usual(part('usual', tr`書用什麼打開`)), langs = {};

  // ---- 顏色 ----
  const look = part('general', tr`顏色`), scheme = seg([['book', tr`跟著書`], ['light', tr`淺色`], ['dark', tr`深色`]], shelfScheme(), setShelfScheme);
  scheme.node.setAttribute('aria-label', tr`書架的顏色`);
  look.append(scheme.node, el('div', 'gr-sm', tr`書架、單詞本、複習用的顏色。「跟著書」是跟上次讀書時一樣。書頁的顏色在閱讀時的〔設定〕改。`));

  // ---- 語言 ----
  if (here) Object.assign(langs, await languages(part('language', tr`語言`)));

  // ---- 書庫、模型 ----
  // 電腦上的路徑、小程式本身的設定，只有在電腦上才看得到、改得了
  if (here) {
    const books = part('library', tr`書放在哪裡`, nas ? tr`自己的 EPUB 掛進容器的 /books，Calibre 書庫掛進 /calibre，下面就找得到，可以只掛一個。裡面的書列在「全部書籍」。只讀取，不會改動你的檔案。` : tr`兩種可以只選一種。裡面的書列在「全部書籍」。只讀取，不會改動你的檔案。`);
    from.library(books, { onLibrary });
    from.folder(books, { onLibrary });
    const model = part('model', tr`模型`);
    const local = el('div', 'gr-sec m-local'), foot = el('div');
    if (nas) from.model(local, foot);
    else {
      live.carry = carryModel(() => { fields.again().catch((e) => console.error('[gr]', e)); live.place?.again(); });
      const fields = from.model(local, foot, models, () => live.place?.again(), live.carry);
      live.files = () => fields.again().catch((e) => console.error('[gr]', e));
      models.append(live.carry.node);
      local.append(el('div', 'gr-sm', tr`暫停會空出約 8 GB 的顯示卡記憶體，要玩遊戲時可以用。`));
    }
    if (family.length > 1) { // 只有一個人用的時候不用問
      const lend = el('div', 'gr-row'), wrong = el('div', 'gr-sm gr-is-bad');
      lend.append(el('div', '', tr`家裡其他人也能用`), toggle(values.share_model, (v) => put({ share_model: v }, wrong), tr`家裡其他人也能用`).node);
      wrong.hidden = true;
      local.append(lend, el('div', 'gr-sm', tr`關掉之後，這台的模型只替你處理書、回答你查的字；做好的大家照樣看得到。`), wrong);
    }
    // 換了來源，背景處理的說明也不一樣（外部 API 要錢，逐本選了才做）
    await modelSources(model, local, values, family, (e) => { if (e) from.event({ type: 'engine', ...e }); live.again?.(); live.lend?.look(); });
    model.append(local, foot);
    const row = el('div', 'gr-row s-engine'), told = el('div', 'gr-sm', tr`當機或模型停住時，把這份紀錄貼給幫你查問題的人或 AI。裡面沒有書的內文。`);
    told.setAttribute('role', 'status');
    row.append(told, btn(tr`複製紀錄`, async () => {
      try { await navigator.clipboard.writeText((await api('GET', '/api/journal')).text); told.textContent = tr`已複製，可以貼上了。`; } catch (e) { told.textContent = tr`沒有複製到：${e.message}`; }
    }));
    model.append(row);
    from.event({ type: 'engine', ...engine() });
  }

  // ---- 提示詞 ----
  {
    const say = part('model', tr`提示詞`), line = el('div', 'gr-row'), edit = btn(tr`編輯`, () => openPrompts('en', here));
    edit.setAttribute('aria-label', tr`編輯提示詞`);
    line.append(el('div', 'gr-sm', tr`寫給模型的說明：每一級要多簡單、中文怎麼翻、單字怎麼解釋。存之前可以先拿一段試。`), edit);
    say.append(line);
  }

  // ---- 背景處理 ----
  const ahead = part('model', tr`背景處理`, tr`模型閒著時，從正在讀的地方開始，把整本接著做完。翻頁和查字永遠優先。`), wrong = el('div', 'gr-sm gr-is-bad');
  const rows = prepRows(ahead, values, (d) => put(d, wrong)), awake = el('div', 'gr-row');
  live.again = () => rows.set(values);
  awake.append(el('div', '', tr`還沒做完時不讓電腦睡著`), toggle(values.prep_awake, (v) => put({ prep_awake: v }, wrong), tr`還沒做完時不讓電腦睡著`).node);
  wrong.hidden = true;
  awake.hidden = !here || nas;
  ahead.append(awake, wrong);
  rows.tell(prep());
  // ---- 幫忙主機 ----
  if (here && !nas) live.lend = lendModel(part('model', tr`幫忙其他使用者的任務`, tr`家裡的書放在另一台電腦（主機）上、大家一起用時，這台可以幫它跑模型：改寫、翻譯、查字。你在這台看書、查字永遠優先；用這台的模型幫忙時，這台自己的背景處理先停。`), () => live.files());
  /** 打開或關掉了語言（這裡、選單的〔其他語言〕、別的頁面）：通用設定與語言兩類當場跟著變。 */
  live.packs = () => { opens?.again(); langs.again?.(); };
  live.event = (e) => {
    if (here) from.event(e);
    live.lend?.event(e);
    live.place?.event(e);
    live.join?.event(e);
    if (e.type === 'carrying') live.carry?.paint(e);
    if (e.type === 'hello' || e.type === 'prep') rows.tell(e.type === 'hello' ? e.prep : e);
  };

  // ---- 只用這台，或連到主機 ----
  if (here && !nas) live.join = joinPart(part('data', tr`這台電腦怎麼用`));

  // ---- 資料放在哪裡 ----
  if (here && !nas) live.place = dataPlace(part('data', tr`資料放在哪裡`, tr`換位置時先複製、核對過才改用新的，原本的不會刪。`), models, status.can_pick, status.run, (d) => live.carry.paint(d));

  // ---- 設定檔 ----
  setfileRows(part('data', tr`設定檔`));

  // ---- 小程式 ----
  const run = part('general', tr`小程式`), said = el('div', 'gr-sm gr-is-bad');
  const row = (text, control) => { const r = el('div', 'gr-row'); r.append(el('div', '', text), control); run.append(r); };
  row(tr`模型準備好時通知`, toggle(values.notify_ready, (v) => put({ notify_ready: v }, said), tr`模型準備好時通知`).node);
  const { min, max } = spec.idle_quit_min;
  row(tr`頁面全關幾分鐘後結束`, stepper({ min, max, step: 5 }, values.idle_quit_min, (v) => put({ idle_quit_min: v }, said), tr`頁面全關幾分鐘後結束`).node);
  said.hidden = true;
  run.append(said, el('div', 'gr-sm', tr`不管設幾分鐘，這些時候都不會結束：背景處理還在做、正在下載或搬資料、開著〔其他裝置〕、正在幫忙其他使用者。做完或關掉之後才開始計時。`), el('div', 'gr-sm', tr`設成 0 就不會自動結束，要自己從右下角的小圖示按〔結束〕。`));

  // ---- 匯出 ----
  const out = part('data', tr`改寫紀錄`), exp = el('div', 'gr-row');
  const dump = btn(tr`匯出`, () => { const a = el('a'); a.href = '/api/export/records.zip'; a.download = ''; a.click(); });
  exp.append(el('div', 'gr-sm', tr`一個 zip，用來比較不同模型與提示詞的效果。裡面有書的內文，不要公開。`), dump);
  out.append(exp);
  run.hidden = !here || nas;
  out.hidden = !here;

  // ---- 關於 ----
  about((title) => part('about', title), status, () => { box.close(); showTips(values); });
  if (status.dictionary_error) part('about', tr`詞典`).append(el('div', 'gr-sm gr-is-bad', status.dictionary_error));

  if (side) {
    const all = (pane) => [...[...pane.querySelectorAll('.gr-sec>h3')].map((node) => ({ name: node.textContent, node })), ...settingsIn(pane)]; // 段的標題、裡面的每一項
    finder(side.nav, tr`找設定`, () => CATS.flatMap(([key, where]) => all(side.pane(key)).filter(({ node }) => !node.closest('[hidden]:not(.gr-sides-pane)')).map(({ name, node }) => ({ name, where, words: node.closest('.gr-sec')?.querySelector('h3')?.textContent ?? '', open: () => { side.go(key); pointOut(node); } }))));
  }
  box.open();
  return live;
}
