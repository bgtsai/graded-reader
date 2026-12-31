"""組出閱讀器 web/vendor/reader.js：python3 build/make_reader.py <calibre-web-foliate-mod 的資料夾>

閱讀器的原始碼只在 mod repo（這裡不留副本，產生的檔也不進 repo）。要接上小程式的地方全部用字串替換，
每一處都要剛好命中 1 次，mod 那邊改了寫法就在這裡停下來，不會產出壞掉的檔。"""
import json
import pathlib
import re
import subprocess
import sys

MOD_REF = "149df727b8770966c21e58ee0961ac04232bccb6"  # v1.93.1，跟著 mod 改版時一起換
OUT = pathlib.Path(__file__).resolve().parents[1] / "web" / "vendor" / "reader.js"

WALK = "doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT)"
WALK_SHOWN = "doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT, window.__gr.shownText)"

APP = [
    ("書號", "const BOOK_ID = '__BOOK_ID__';", "const BOOK_ID = String(window.__cwfmBoot.bookId);"),
    ("設定", '= "__INITIAL_SETTINGS__";', "= window.__cwfmBoot.settings;"),
    ("位置", '= "__INITIAL_POSITION__";', "= window.__cwfmBoot.position;"),
    ("書籤", '= "__INITIAL_BOOKDATA__";', "= null;"),
    ("介面語言沒有另外選的", "const CWFM_UI_LANG_PREF = INITIAL_SETTINGS && (", "const CWFM_UI_LANG_PREF = false && ("),
    ("介面語言跟著母語", "((navigator.language || '').toLowerCase()", "((document.documentElement.lang || navigator.language || '').toLowerCase()"),
    ("英文介面的冒號", "t('group_new_book') + '：' + labelText", "t('group_new_book') + (CWFM_LOCALE === 'zh' ? '：' : ': ') + labelText"),
    ("診斷紀錄關掉", "const CWFM_DEBUG = true;", "const CWFM_DEBUG = false;"),
    ("書檔網址", "const bookUrl = '/show/' + BOOK_ID + '/epub/file.epub';", "const bookUrl = '/api/books/' + BOOK_ID + '/file.epub';"),
    # 書檔就在這台電腦，不必在瀏覽器再存一份
    ("書檔不存快取", "cwfmBookCachePut(blob, etag, lastMod).catch(", "Promise.resolve().catch("),
    # 位置由 gm-set 事件存進小程式，沒有「雲端」那一份
    ("不送 Calibre-Web 的進度", "return st ? !!st.autoSyncEnabled : (INITIAL_SETTINGS ? INITIAL_SETTINGS.autoSyncEnabled !== false : true);", "return false;"),
    ("沒有伺服器錯誤紀錄", "if (CWFM_API) {\n            beginGroup('group_errlog');", "if (false) {\n            beginGroup('group_errlog');"),
    # 第一次使用的排版預設：書是英文，字距不能照中文介面加寬
    ("英文書的排版預設", "const isZh = CWFM_LOCALE === 'zh';\n            const out = {", "const isZh = false;\n            const out = {"),
    # 工具列一直顯示時，字不能排到它下面：iPad 的 Safari 有分頁列，視窗比螢幕矮，照螢幕算的高度會排到工具列底下、第一行被蓋掉
    ("讓出工具列 1", "const targetHeight = Math.max(50, settings.targetContentHeightPx || 500);", "const targetHeight = Math.max(50, Math.min(settings.targetContentHeightPx || 500, window.__gr.room(settings.autoHideToolbar, totalHeight, settings.targetContentHeightPx || 500)));"),
    ("讓出工具列 2", "effectiveMarginPx = settings.topBottomPadding;", "effectiveMarginPx = Math.max(window.__gr.top(settings.autoHideToolbar, settings.topBottomPadding), settings.topBottomPadding);"),
    # 點擊區原本不能比箭頭窄，留白窄的時候就沒辦法不蓋到字；箭頭會跟著縮（read.css）
    ("點擊區可以更窄", "const _tapZoneMinW = Math.ceil((_tapBmpW * 2) / 2) * 2;", "const _tapZoneMinW = window.__gr.NARROWEST;"),
    # 平板用手指點，點擊區裡的字查不到，所以第一次的寬度不能超過對照的左右邊距（48）
    ("平板的點擊區", "tapZoneWidthPx: CWFM_FIRST_RUN.sideReservePx });", "tapZoneWidthPx: kind === 'tablet' ? 45 : CWFM_FIRST_RUN.sideReservePx });"),
    # 翻頁區的色塊與翻頁時的箭頭是兩件事，各自開關；只有關掉「點左右兩側翻頁」時兩個都沒有作用（使用者定）
    ("箭頭不跟色塊綁在一起 1", "const animDisabled = scrolledMode || tapVisibleOn;", "const animDisabled = scrolledMode || !tapZoneEnabledCheckbox.checked;"),
    ("箭頭不跟色塊綁在一起 2", "if (tapZone?.classList.contains('cwfm-tap-visible')) return;", "if (!settings.tapZoneEnabled) return;"),
    ("箭頭的畫布跟著視窗換大小", "        if (cwfmPageAnimCanvas) return;\n", "        if (cwfmPageAnimCanvas?.style.width === window.innerWidth + 'px' && cwfmPageAnimCanvas.style.height === window.innerHeight + 'px') return;\n        cwfmPageAnimCanvas?.remove();\n"),
    # 箭頭看的是內文旁邊的留白，跟點擊區多寬無關（使用者定）。原本停在點擊區中央偏外 20 單位（畫布是算上滑動的距離置中的）
    ("翻頁時的箭頭：放在留白裡", "            let cx, cy;\n            if (tapZone) {", "            let cx, cy;\n            const at = window.__gr.flow?.arrowAt(dir);\n            cwfmPageAnimRoom = at?.room;\n            if (at) {\n                cx = at.x;\n                cy = at.y;\n            } else if (tapZone) {"),
    ("翻頁時的箭頭：大小跟著留白", "const scale    = CWFM_PAGE_ANIM_SIZE / CANIM_SVG_H;", "const scale    = window.__gr.arrow(CWFM_PAGE_ANIM_SIZE / CANIM_SVG_H, cwfmPageAnimRoom ?? 2 * Math.min(cwfmPageAnimCX, window.innerWidth - cwfmPageAnimCX), CANIM_P2_TIP - CANIM_P2_BACK + CANIM_SVG_H * CANIM_STROKE_W / 24);"),
    ("翻頁時的箭頭：重心停在留白正中央", "const cx = cwfmPageAnimCX;", "const cx = window.__gr.arrowX(cwfmPageAnimCX, cwfmPageAnimDir, cwfmPageAnimCanvas.width, P2tip - P2back, svgH_px / 2, halfSW) - (cwfmPageAnimDir === 'right' ? 1 : -1) * ((backTgt + tipTgt) / 2 - bmpW / 2);"),
    ("翻頁時的箭頭：比較窄的那一邊有多寬", "    let cwfmPageAnimCX     = 0;", "    let cwfmPageAnimRoom   = null;\n    let cwfmPageAnimCX     = 0;"),
    ("有翻頁時的箭頭就不用固定的箭頭", "zone.classList.toggle('cwfm-tap-visible', visible && enabled);", "zone.classList.toggle('cwfm-tap-visible', visible && enabled);\n            zone.classList.toggle('gr-no-arrow', !!settings.pageFlipAnimEnabled);"),
    # 照螢幕寬算，平板會到 290%，使用者在 iPad 上看是太大
    ("平板的字級", "out.fontSize = Math.max(70,", "out.fontSize = kind === 'tablet' ? 180 : Math.max(70,"),
    # 這裡用不到的介面：沒有雲端進度、教學講的是 mod 的功能、關於寫的是 Docker
    ("不要雲端開關 頭", "const autoSyncCheckbox = addCheckboxField(", "if (false) { const autoSyncCheckbox = addCheckboxField("),
    ("不要雲端開關 尾", "cloudFirstCheckbox.closest('.cwfm-field').appendChild(hint);\n        }", "cloudFirstCheckbox.closest('.cwfm-field').appendChild(hint);\n        } }"),
    ("不要教學分組", "{\n            beginGroup('group_tutorial');", "if (false) {\n            beginGroup('group_tutorial');"),
    ("不自動開始教學", "if (!noTut && ", "if (false && "),
    ("關於：版本", "row(t('about_version'), ", "row(CWFM_LOCALE === 'zh' ? '閱讀器版本' : 'Reader version', "),
    ("關於：安裝方式", "row(t('about_install'), isDocker ? 'Docker' : t('about_tm_script'));", ""),
    ("關於：說明頁", "'https://github.com/bgtsai/calibre-web-foliate-docker'", "'https://github.com/bgtsai/graded-reader'"),
    # 閱讀器自己只有中文與英文：照母語換掉的寫在 web/reader/said.js，沒寫的照它原本的
    ("閱讀器的話照母語", "return T[key] !== undefined ? T[key] : key;", "return window.__gr?.said?.[key] ?? (T[key] !== undefined ? T[key] : key);"),
    ("括號 1", "+ '（' + t('bm_placeholder_name') + '）';", "+ window.__gr.said.wrap(t('bm_placeholder_name'));"),
    ("可以選的籤片", "chip.className = 'cwfm-keychip' + (opts.extraClass", "chip.className = 'cwfm-keychip' + (opts.onSelect ? ' cwfm-keychip-option' : '') + (opts.extraClass"),
    ("匯出走我們自己的視窗", "exportBtn.addEventListener('click', () => cwfmExportDialog());", "exportBtn.addEventListener('click', () => window.__gr.exportStudy());"),
    ("括號 2", "t('export_format') + '（' + list.length + '）';", "t('export_format') + window.__gr.said.wrap(list.length);"),
    ("括號 3", "+ '（' + r.subitems.length + '）';", "+ window.__gr.said.wrap(r.subitems.length);"),
    ("設定檔改過沒有 1", "const js = JSON.stringify(snap);", "const js = window.__gr.type.key(snap);"),
    ("設定檔改過沒有 2", "cwfmBookTrack.baseline = JSON.stringify(values);", "cwfmBookTrack.baseline = window.__gr.type.key(values);"),
    ("翻頁鈕的名稱 1", "'aria-label', 'Previous page'", "'aria-label', window.__gr.said.page_prev"),
    ("翻頁鈕的名稱 2", "'aria-label', 'Next page'", "'aria-label', window.__gr.said.page_next"),
    # 字的排版分四組（web/reader/type.js）：設定檔存 grType，套用與存檔之前先把面板正在改的那一組抄回去
    ("排版四組：設定檔的欄位", "'fontFamily', 'fontSize', 'letterSpacing', 'lineSpacing', 'justify',\n        'hyphenate', 'disableLigatures', 'convertS2T', 'themeName'", "'grType', 'themeName'"),
    ("排版四組：內建值", "        return cwfmThemeSnapshot(base);\n", "        window.__gr.type.fresh(base);\n        return cwfmThemeSnapshot(base);\n"),
    ("排版四組：搬舊設定", "            cwfmApplyBookSettings(parsed);\n", "            window.__gr.type.migrate(parsed);\n            cwfmApplyBookSettings(parsed);\n"),
    ("排版四組：打開面板", "    function buildSettingsPanel() {\n        const settings = loadSettings();\n", "    function buildSettingsPanel() {\n        const settings = loadSettings();\n        window.__gr.type.load(settings);\n"),
    ("排版四組：存檔", "        if (!cwfmBookTrack.ready) return settings;\n", "        if (!cwfmBookTrack.ready) return settings;\n        window.__gr.type.sync(settings);\n"),
    ("排版四組：套用", "    function applySettings(settings) {\n", "    function applySettings(settings) {\n        window.__gr.type.sync(settings);\n"),
    ("排版四組：樣式", "view.renderer.setStyles?.(getTypographyCSS(settings));", "view.renderer.setStyles?.(window.__gr.type.css(settings, getTypographyCSS));\n            document.dispatchEvent(new CustomEvent('gr:styled'));"),
    ("排版四組：頁間緩衝", "let px = 16 * (settings.fontSize || 100) / 100;", "let px = 16 * (window.__gr.type.base(settings).fontSize || 100) / 100;"),
    ("排版四組：上傳的字型", "    async function cwfmRefreshActiveFontFace(settings) {\n",
     "    async function cwfmRefreshActiveFontFace(settings) {\n        const faces = await window.__gr.type.faces(settings, cwfmLoadFontBlob, CWFM_FONT_MIME);\n"
     "        if (faces !== cwfmActiveFontFaceCSS) { cwfmActiveFontFaceCSS = faces; applySettings(settings); }\n        return;\n"),
    ("內建的字型", "                    onSelect: () => selectFont(''),\n                }));\n",
     "                    onSelect: () => selectFont(''),\n                }));\n"
     "                window.__gr.type.builtin.forEach(({ name }) => wrap.appendChild(cwfmBuildChip(name, { extraClass: 'cwfm-keychip-builtin' + (settings.fontFamily === name ? ' cwfm-keychip-selected' : ''), onSelect: () => selectFont(name) })));\n"),
    # 設定面板：閱讀器照原本的樣子做好全部控制項，再由 web/reader/panel.js 搬進新的分類。分類的名稱也在那裡
    ("設定面板：控制項寫上是哪個設定", "        beginGroup('group_theme');\n",
     "        const grKeyed = (make) => (...a) => { const made = make(...a); panelTarget.lastElementChild.dataset.setting = a[1]; return made; };\n"
     "        addRangeField = grKeyed(addRangeField); addNumberField = grKeyed(addNumberField); addCheckboxField = grKeyed(addCheckboxField); addSelectField = grKeyed(addSelectField);\n"
     "        beginGroup('group_theme');\n"),
    ("設定面板：分隔線", "CWFM_SEC_SEP_AFTER = ['group_theme', 'group_layout', 'group_keybindings'];", "CWFM_SEC_SEP_AFTER = window.__gr.panel.LINES;"),
    ("設定面板：分類的名稱 1", "heading.textContent = t(key);", "heading.textContent = window.__gr.panel.nameOf(key) ?? t(key);"),
    ("設定面板：分類的名稱 2", "item.appendChild(document.createTextNode(t(key)));", "item.appendChild(document.createTextNode(window.__gr.panel.nameOf(key) ?? t(key)));"),
    # 匯入設定時新增的設定檔可能只有幾格（web/reader/share.js）：沒寫的照內建的，不然會留著上一本書的
    ("設定檔沒寫的照內建的", "return cwfmFindThemeByRef(settings, ref)?.values || cwfmBuiltinProfileValues('text');", "return { ...cwfmBuiltinProfileValues('text'), ...cwfmFindThemeByRef(settings, ref)?.values };"),
    ("設定面板：重新分類", "        document.body.appendChild(panel);\n\n        // v1.93.0：二級面板取代分欄排版",
     "        window.__gr.panel.arrange({ panel, nav: secNav, wrap: fieldsWrap, sections, settings, select: selectSection,\n"
     "            begin: (key) => { beginGroup(key); return panelTarget; }, reread: () => panelRefreshers.forEach((fn) => fn()),\n"
     "            apply: () => { saveSettings(settings); applySettings(settings); }, fresh: () => cwfmBuiltinProfileValues('text').grType,\n"
     # 現在用的設定檔有哪些值：測試拿來對每一項都分到了沒（tests/test_share.py）
     "            profile: { values: () => { window.__gr.type.sync(settings); return cwfmThemeSnapshot(settings); } },\n"
     "            ruler: { show: cwfmSliderMagnify, jump: cwfmSliderJumpTo, peek: cwfmPanelPeek } });\n"
     "        document.body.appendChild(panel);\n\n        // v1.93.0：二級面板取代分欄排版"),
    ("狀態面板開著不收工具列", "if (cwfmAutoHideHoveringBar) return;", "if (cwfmAutoHideHoveringBar || window.__gr.held() || document.querySelector('.read-pop:not([hidden])')) return;"),
    # 手指還按著（例如拖進度條）就不收，放開後重新數（web/reader/hold.js）
    ("按著不收工具列", "            if (!bar) return;\n            // [cwfm] 只認真正的滑鼠", "            if (!bar) return;\n            window.__gr.watchHold(bar, cwfmScheduleAutoHide);\n            // [cwfm] 只認真正的滑鼠"),
    # 進度條畫成刻度尺，右邊多一列第幾頁（web/reader/counter.js）
    ("進度條", "        document.body.appendChild(bgLayer);\n        document.body.appendChild(bar);\n", "        document.body.appendChild(bgLayer);\n        document.body.appendChild(bar);\n        window.__gr.counter.dress({ prev: prevBtn, room: progressWrap, slider, next: nextBtn, label: progressLabel });\n"),
    ("頁數", "                progressLabel.textContent = Math.round(fraction * 100) + '%';\n", "                progressLabel.textContent = Math.round(fraction * 100) + '%';\n                window.__gr.counter.show();\n"),
    ("首字的大小", "const n = detail?.doc ? cwfmRelativizeInlineFontSize(detail.doc) : 0;", "const n = detail?.doc ? cwfmRelativizeInlineFontSize(detail.doc) : 0;\n            if (detail?.doc) window.__gr.scaleCapitals(detail.doc);"),
    ("上方工具列", "document.body.appendChild(topBgLayer);\n        document.body.appendChild(bar);", "document.body.appendChild(topBgLayer);\n        document.body.appendChild(bar);\n        window.__gr.toolbar(bar, spacer);"),
    # 對位時找「前一個字、後一個字」不能找到藏起來的原文
    ("往後找字 1", "const tw0 = " + WALK + ";\n            if (child)", "const tw0 = " + WALK_SHOWN + ";\n            if (child)"),
    ("往後找字 2", "const tw = " + WALK + ";\n        while (n) {", "const tw = " + WALK_SHOWN + ";\n        while (n) {"),
    ("往前找字", "const tw = " + WALK + ";\n        tw.currentNode = node;\n        let p;", "const tw = " + WALK_SHOWN + ";\n        tw.currentNode = node;\n        let p;"),
    # 簡繁由 web/hanzi.js 換：一個設定管內文、翻譯、詞典，段落身分照原本的字
    ("簡繁：要不要換", "cwfmS2TOn = !cwfmImg.active && cwfmConvertKey(!!cwfmEarlySetting('convertS2T', 'text'), (INITIAL_SETTINGS || {}).convertMode);\n            if (cwfmS2TOn) {\n                cwfmS2TConverter();\n", "cwfmS2TOn = !cwfmImg.active && window.__gr.script.on;\n            if (cwfmS2TOn) {\n"),
    ("簡繁：換一章", "    function cwfmConvertDocS2T(doc) {\n", "    function cwfmConvertDocS2T(doc) {\n        return window.__gr.script.doc(doc);\n"),
    ("簡繁：不看閱讀器自己的開關", "const cwfmConvWant = cwfmConvertKey(!!settings?.convertS2T, settings?.convertMode);", "const cwfmConvWant = cwfmS2TOn;"),
    ("簡繁：轉換表另外放", '= "__CWFM_OPENCC__";', '= "";'),
    ("交出閱讀器", "    // 使用者主動導覽（目錄、書內連結、進度條、書籤/位置跳轉）：先移除標記，恢復章節原本的排版。\n",
     "    window.__gr.attach({ view, restyle: () => applySettings(window.__cwfm.settings), removeMarker: cwfmMarkerRemove, pageStart: cwfmPageStartCfi, turnLeft: cwfmGoLeft, turnRight: cwfmGoRight,\n"
     "        css: () => window.__gr.type.css(window.__cwfm.settings, getTypographyCSS), dressDoc: (doc, index) => { for (const f of [cwfmRelativizeInlineFontSize, window.__gr.scaleCapitals, (d) => cwfmS2TOn && cwfmConvertDocS2T(d), cwfmApplyDocDir, (d) => cwfmTextInsertsApply(d, index)]) try { f(doc); } catch (e) { console.error('[gr] 背景算頁數：準備這一章時出錯', e); } },\n"
     "        getLock: () => cwfmLockedAnchorCfi, setLock: (cfi) => { cwfmLockedAnchorCfi = cfi; } });\n"),
]

BUNDLE = [
    # 換過簡繁的書字數會差幾個字：以前存的位置可能比現在的節點長，停在最後就好，不能丟例外（那樣整章載不進來）
    ("位置超過長度 1", ": l.setStart(a.node, a.offset),", ": l.setStart(a.node, Math.min(a.offset, a.node.data?.length ?? a.node.childNodes.length)),"),
    ("位置超過長度 2", ": l.setEnd(o.node, o.offset),", ": l.setEnd(o.node, Math.min(o.offset, o.node.data?.length ?? o.node.childNodes.length)),"),
    # 同一章載入兩次（畫面上一次、背景算頁數一次）：原本第三次起只減不加，會把還在用的圖片收掉
    ("一章被用了幾次", "i?.includes(t) || (this.#G.set(t, this.#G.get(t) + 1), i ? i.push(t) : this.#V.set(e, [t])),", "e === undefined ? this.#G.set(t, this.#G.get(t) + 1) : i?.includes(t) || (this.#G.set(t, this.#G.get(t) + 1), i ? i.push(t) : this.#V.set(e, [t])),"),
    # 只開 EPUB，不附 PDF 的檔案
    ("PDF 樣式 1", 'await Ac(vc("text_layer_builder.css"))', '""'),
    ("PDF 樣式 2", 'await Ac(vc("annotation_layer_builder.css"))', '""'),
    # 換章節時新的一章還沒載入，這時改視窗大小或樣式會去排一份空的文件；載入完本來就會再排一次
    # 往回看的正規表示式，舊的 Safari 一讀到就整份載不進來
    ("CSS 前綴", 'replace(/(?<=[{\\s;])-epub-/gi, "")', 'replace(/([{\\s;])-epub-/gi, "$1")'),
    # 其他裝置用 http 的區域網路網址開，沒有 crypto.subtle（web/boot.js 補）
    ("字型解密", "globalThis.crypto.subtle.digest(", "window.grDigest("),
    # 換樣式時下一格畫面才讀書頁的底色，那時可能剛好在換章節：新的一章還沒有內文，或整個拿掉了。那一章載入完會自己再換一次
    ("還沒載入不讀底色", "requestAnimationFrame(() => (this.#kd.style.background = dd(this.#Os.document)))", "requestAnimationFrame(() => { if (this.#Os?.document?.body) this.#kd.style.background = dd(this.#Os.document); })"),
    ("已經拿掉的不重排", "this.#Os?.document?.fonts?.ready?.then(() => this.#Os.expand())", "this.#Os?.document?.fonts?.ready?.then(() => this.#Os?.expand())"),
    ("還沒載入不排版", "  render() {\n    this.cwfmLayoutChangedAt = Date.now();\n", "  render() {\n    if (this.#Os && !this.#Os.document?.body) return;\n    this.cwfmLayoutChangedAt = Date.now();\n"),
    ("已經拿掉的不排版", "  expand() {\n    this.cwfmLayoutChangedAt = Date.now();\n", "  expand() {\n    if (!this.document?.body) return;\n    this.cwfmLayoutChangedAt = Date.now();\n"),
]


def replace_once(text, label, old, new):
    n = text.count(old)
    if n != 1:
        sys.exit(f"接點「{label}」應該剛好 1 處，實際 {n} 處：{old[:80]!r}")
    return text.replace(old, new)


def build(mod, out=OUT):
    app = (mod / "src/app-ui.js").read_text(encoding="utf-8")
    bundle = (mod / "foliate-src/bundle.js").read_text(encoding="utf-8")
    head = (mod / "calibre-web-foliate-mod.user.js").open(encoding="utf-8")
    version = next(m[1] for m in (re.match(r"// @version\s+(\S+)", line) for line in head) if m)
    for label, old, new in BUNDLE:
        bundle = replace_once(bundle, label, old, new)
    for label, old, new in APP:
        app = replace_once(app, label, old, new)
    # 設定檔改過沒有：四處都比同一串，用到才自動補上的排版不算改過（type.js 的 key()）
    snap = "JSON.stringify(cwfmThemeSnapshot(settings))"
    if app.count(snap) != 4:
        sys.exit(f"比設定檔的地方要剛好四處，現在是 {app.count(snap)} 處")
    app = app.replace(snap, "window.__gr.type.key(cwfmThemeSnapshot(settings))")
    app = app.replace("__VIEWER_SELECTOR__", "#viewer")
    app = replace_once(app, "版本", '= "__CWFM_VERSION__";', "= " + json.dumps(version) + ";")
    left = set(re.findall(r"""= ['"](__[A-Z_]+__)['"];""", app))
    if left:
        sys.exit(f"還有沒換到的佔位字串：{left}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(bundle + "\n" + app, encoding="utf-8", newline="\n")
    # 簡繁的轉換表（opencc-js）：約 1 MB，要用到才載，包成一般的模組
    opencc = (mod / "vendor/opencc-full.js").read_text(encoding="utf-8")
    (out.parent / "opencc.js").write_text(f"const exports = {{}}, module = {{}};\n{opencc}\nexport const {{ Converter }} = exports;\n", encoding="utf-8", newline="\n")
    print(f"閱讀器 v{version} → {out}（{out.stat().st_size / 1e6:.1f} MB）")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    folder = pathlib.Path(sys.argv[1])
    ref = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    if ref != MOD_REF:
        print(f"注意：mod 是 {ref[:7] or '未知版本'}，這裡測過的是 {MOD_REF[:7]}", file=sys.stderr)
    build(folder)
