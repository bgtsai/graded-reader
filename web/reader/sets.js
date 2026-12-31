// 設定面板「文字」裡的「這一頁用哪一套」：每一套畫一格，用那一套的字型與大小寫幾個字；點了就換，最後一格是另存一套。
// 做法都在 type.js（choose／add／rename／remove），這裡只有畫面。
import { el } from '/ui/gr-ui.js';
import { kits } from '/ui/gr-form.js';
import { tr } from '/ui/text.js';
import { type } from './type.js';

export const SAMPLE = { zh: '桃樂絲', ja: 'ドロシー', ko: '도로시' };
export const WEST = 'Dorothy';
const FIT = { from: 12, to: 24 }; // 格子裡的字多大（px）：照那一套的大小，太大太小收在這中間
const nameOf = ({ id, name }) => name || { single: tr`平常`, compare: tr`對照` }[id] || tr`另一套`;

export function sets(box, panel, redo) {
  const here = () => { const [view, lang] = panel.now; return { lang, group: `${view}_${lang}`, settings: panel.settings }; };
  const kit = kits({
    label: tr`這一頁用哪一套`, note: tr`下面改的就是現在選的這一套，用到它的頁面一起變。`,
    all: () => {
      if (!panel.now) return [];
      const { lang, settings } = here(), all = type.sets(settings, lang), biggest = Math.max(...all.map((x) => x.values.fontSize));
      return all.map((x) => ({ id: x.id, name: nameOf(x), sample: SAMPLE[lang] ?? WEST, off: all.length < 2 ? tr`只剩這一套，不能移除` : '', dress: (e) => {
        e.lang = lang;
        e.style.setProperty('--gr-set-font', x.values.fontFamily ? JSON.stringify(x.values.fontFamily) : 'inherit');
        e.style.setProperty('--gr-set-size', `${Math.max(FIT.from, Math.min(FIT.to, 20 * x.values.fontSize / biggest))}px`);
        e.style.setProperty('--gr-set-space', `${x.values.letterSpacing}em`);
      } }));
    },
    used: () => { if (!panel.now) return ''; const { settings, group } = here(); return type.using(settings, group); },
    choose: (id) => { const { settings, group } = here(); type.choose(settings, group, id); redo(); },
    rename: (id, name) => { const { settings, lang } = here(); type.rename(settings, lang, id, name); panel.apply(); },
    remove: (id) => {
      const { settings, lang } = here(), set = settings.grType.sets[lang][id];
      const groups = Object.entries(settings.grType.use).filter(([g, used]) => used === id && g.endsWith(`_${lang}`)).map(([g]) => g);
      if (!type.remove(settings, lang, id)) return null;
      redo();
      return () => { type.restore(settings, lang, id, set, groups); redo(); };
    },
    more: [[tr`另存一套`, () => { const { settings, lang, group } = here(); type.add(settings, group, tr`第 ${type.sets(settings, lang).length + 1} 套`); redo(); return true; }]],
  });
  let lang = null;
  box.append(el('h4', 'gr-t-sec', tr`這一頁用哪一套`), kit.node);
  panel.wrap.addEventListener('gr:pick', () => { if (panel.now[1] !== lang) { [, lang] = panel.now; kit.forget(); } kit.draw(); });
  panel.wrap.addEventListener('change', (e) => { if (!kit.node.contains(e.target)) queueMicrotask(kit.draw); }); // 改了字型、大小，格子裡的字跟著變
}
