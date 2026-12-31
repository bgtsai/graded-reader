import { btn, el } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { Bar } from './reader/bar.js';
import { counter } from './reader/counter.js';
import { Measurer } from './reader/measure.js';
import { attached, install } from './reader/bridge.js';
import { enter, Flow } from './reader/flow.js';
import { Panel } from './reader/panel.js';
import { setupGroup } from './reader/setup.js';
import { Card } from './reader/card.js';
import { MIN_WIDTH } from './reader/compare.js';
import { useScript } from './hanzi.js';
import { opensPlain } from './plain.js';
import { sidesOf, untranslated } from './sides.js';
import { rewritten as isRewrite, twoOf } from './two.js';
import { dressReader } from './reader/dress.js';
import { attachInput } from './reader/input.js';
import { api, saver } from './reader/store.js';
import { Together } from './reader/together.js';
import { type } from './reader/type.js';
import { saidBefore } from './setfile.js';
import { showTips } from './tips.js';
import { openExport } from './export.js';

const id = Number(location.pathname.split('/')[2]);

function fail(message) {
  document.getElementById('cwfm-loading')?.remove();
  const box = el('div', 'gr read-failed');
  box.append(el('p', 'gr-t-sec', message), btn(tr`回書架`, () => { location.href = '/'; }));
  document.body.append(box);
}

async function main() {
  try {
    const [book, settings] = await Promise.all([api('POST', `/api/books/${id}/open`, {}), api('GET', '/api/settings')]);
    document.title = book.title;
    if (book.info.kind === 'drm') throw Object.assign(new Error(tr`這本書有加密（DRM），打不開。`), { code: 'drm' });
    const { reader, script } = settings.values, tag = book.tag;
    await useScript(script, tag);
    window.__cwfmBoot = {
      bookId: id,
      settings: Object.keys(reader).length ? reader : null, // null＝閱讀器照這台裝置算第一次的預設
      position: book.state.position ?? null,
      api: '/api/reader',
    };
    const saveSettings = saver('PUT', '/api/settings'), saveState = saver('PUT', `/api/books/${id}/state`);
    const both = new Together({ id, saved: book.state.position ?? null, save: (position) => saveState({ position }), stage: (node) => document.body.append(node) });
    document.addEventListener('cwfm:gm-set', ({ detail: { key, value } }) => {
      if (key === 'cwfm-settings') saveSettings({ reader: value });
      else if (key === `cwfm-position-${id}`) both.keep(value);
      // 書籤與跳轉紀錄閱讀器會逐筆送 /api/reader，這裡不用再存
    });
    const bar = new Bar();
    const panel = new Panel();
    [settings.values.compare_left, settings.values.compare_right] = sidesOf(settings.values, book.pack?.code);
    const { values } = settings, level = book.pack?.levels.includes(book.state.level) ? book.state.level : book.pack?.level;
    const two = book.pack ? twoOf(book.pack, level, book.state.versions) : null;
    if (two && !two[1]) untranslated(values);
    const rewritten = isRewrite(two?.[0]) && (values.mode === 'rewrite' || (values.mode === 'compare' && [values.compare_left, values.compare_right].includes('simple')));
    const plain = rewritten && opensPlain({ pack: book.pack, grade: book.grade, level, view: book.state.view, choice: book.state.prep });
    enter(values, plain ? 'original' : book.state.view);
    let hint = plain ? tr`原文大約是 ${book.grade.level}，不用改寫，直接看原文` : '';
    // 第一次排版就用對的那一組，不用等改寫接上再重排
    if (settings.values.mode === 'compare' && innerWidth >= MIN_WIDTH) type.view = 'compare';
    install((...a) => bar.toolbar(...a), panel);
    let card = null;
    attached.then((mod) => {
      const flow = new Flow(mod, { bookId: id, title: book.title, settings: settings.values, pack: book.pack, tag, level, two, plain, onState: (s) => { bar.show(s); if (hint) { bar.say(hint); hint = ''; } card?.setEngine(s.engineState); } });
      card = new Card(flow, mod.view);
      bar.setCard(card);
      bar.flow = flow;
      flow.onMove = () => { bar.closePops(); both.moved(); };
      both.client = flow.client;
      both.view = mod.view;
      flow.onEvent = (e) => both.event(e);
      flow.say = (text) => bar.say(text);
      const before = saidBefore(); // 匯入設定之後重新載入的
      if (before) flow.say(before);
      const paint = () => { const c = mod.view.renderer.getContents()[0]; if (c) bar.paint(c.doc); };
      mod.view.addEventListener('load', () => setTimeout(paint));
      document.addEventListener('cwfm:gm-set', () => setTimeout(paint)); // 使用者改了配色
      setTimeout(paint);
      bar.setGroup(setupGroup(panel, flow, settings.spec));
      dressReader();
      attachInput(flow, bar, mod.view, card);
      flow.start();
      counter.connect(flow, new Measurer(flow));
      Object.assign(window.__gr, { flow, card, exportStudy: () => openExport({ what: ['marks'], book: { id: flow.bookId, title: flow.title } }) }); // flow：閱讀器問箭頭放哪裡；card：測試用
      if (!settings.values.tips_seen) showTips(settings.values, () => api('PUT', '/api/settings', { tips_seen: true }).catch((e) => console.error('[gr]', e)));
    }).catch((e) => console.error('[gr] 改寫接不上', e));
    await import('./vendor/reader.js');
  } catch (e) {
    console.error(e);
    fail(e.code ? e.message : tr`閱讀器打不開，請重新整理再試一次。`);
  }
}
main();
