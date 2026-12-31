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
    ("診斷紀錄關掉", "const CWFM_DEBUG = true;", "const CWFM_DEBUG = false;"),
    ("書檔網址", "const bookUrl = '/show/' + BOOK_ID + '/epub/file.epub';", "const bookUrl = '/api/books/' + BOOK_ID + '/file.epub';"),
    # 書檔就在這台電腦，不必在瀏覽器再存一份
    ("書檔不存快取", "cwfmBookCachePut(blob, etag, lastMod).catch(", "Promise.resolve().catch("),
    # 位置由 gm-set 事件存進小程式，沒有「雲端」那一份
    ("不送 Calibre-Web 的進度", "return st ? !!st.autoSyncEnabled : (INITIAL_SETTINGS ? INITIAL_SETTINGS.autoSyncEnabled !== false : true);", "return false;"),
    # 第一次使用的排版預設：書是英文，字距不能照中文介面加寬
    ("英文書的排版預設", "const isZh = CWFM_LOCALE === 'zh';\n            const out = {", "const isZh = false;\n            const out = {"),
    # 工具列一直顯示時，字不能排到它下面：iPad 的 Safari 有分頁列，視窗比螢幕矮，照螢幕算的高度會排到工具列底下、第一行被蓋掉
    ("讓出工具列 1", "const targetHeight = Math.max(50, settings.targetContentHeightPx || 500);", "const targetHeight = Math.max(50, Math.min(settings.targetContentHeightPx || 500, window.__gr.room(settings.autoHideToolbar, totalHeight, settings.targetContentHeightPx || 500)));"),
    ("讓出工具列 2", "effectiveMarginPx = settings.topBottomPadding;", "effectiveMarginPx = Math.max(window.__gr.top(settings.autoHideToolbar, settings.topBottomPadding), settings.topBottomPadding);"),
    # 點擊區原本不能比箭頭窄，留白窄的時候就沒辦法不蓋到字；箭頭會跟著縮（read.css）
    # 平板用手指點，點擊區裡的字查不到，所以第一次的寬度不能超過對照的左右邊距（48）
    ("平板的點擊區", "tapZoneWidthPx: CWFM_FIRST_RUN.sideReservePx });", "tapZoneWidthPx: kind === 'tablet' ? 45 : CWFM_FIRST_RUN.sideReservePx });"),
    # 翻頁區的色塊與翻頁時的箭頭是兩件事，各自開關；只有關掉「點左右兩側翻頁」時兩個都沒有作用（使用者定）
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
    ("不自動開始教學", "if (!noTut && ", "if (false && "),
    # 閱讀器自己只有中文與英文：照母語換掉的寫在 web/reader/said.js，沒寫的照它原本的
    ("閱讀器的話照母語", "return T[key] !== undefined ? T[key] : key;", "return window.__gr?.said?.[key] ?? (T[key] !== undefined ? T[key] : key);"),
    ("括號 2", "t('export_format') + '（' + list.length + '）';", "t('export_format') + window.__gr.said.wrap(list.length);"),
    ("括號 3", "+ '（' + r.subitems.length + '）';", "+ window.__gr.said.wrap(r.subitems.length);"),
    ("設定檔改過沒有 2", "cwfmBookTrack.baseline = JSON.stringify(values);", "cwfmBookTrack.baseline = window.__gr.type.key(values);"),
    ("翻頁鈕的名稱 1", "'aria-label', 'Previous page'", "'aria-label', window.__gr.said.page_prev"),
    ("翻頁鈕的名稱 2", "'aria-label', 'Next page'", "'aria-label', window.__gr.said.page_next"),
    # 字的排版分四組（web/reader/type.js）：設定檔存 grType，套用與存檔之前先把面板正在改的那一組抄回去
    ("排版四組：設定檔的欄位", "'fontFamily', 'fontSize', 'letterSpacing', 'lineSpacing', 'justify',\n        'hyphenate', 'disableLigatures', 'convertS2T', 'themeName'", "'grType', 'themeName'"),
    ("排版四組：內建值", "        return cwfmThemeSnapshot(base);\n", "        window.__gr.type.fresh(base);\n        return cwfmThemeSnapshot(base);\n"),
    ("排版四組：搬舊設定", "            cwfmApplyBookSettings(parsed);\n", "            window.__gr.type.migrate(parsed);\n            cwfmApplyBookSettings(parsed);\n"),
    ("排版四組：存檔", "        if (!cwfmBookTrack.ready) return settings;\n", "        if (!cwfmBookTrack.ready) return settings;\n        window.__gr.type.sync(settings);\n"),
    ("排版四組：套用", "    function applySettings(settings) {\n", "    function applySettings(settings) {\n        window.__gr.type.sync(settings);\n"),
    ("排版四組：樣式", "view.renderer.setStyles?.(getTypographyCSS(settings));", "view.renderer.setStyles?.(window.__gr.type.css(settings, getTypographyCSS));\n            document.dispatchEvent(new CustomEvent('gr:styled'));"),
    ("排版四組：頁間緩衝", "let px = 16 * (settings.fontSize || 100) / 100;", "let px = 16 * (window.__gr.type.base(settings).fontSize || 100) / 100;"),
    ("排版四組：上傳的字型", "    async function cwfmRefreshActiveFontFace(settings) {\n",
     "    async function cwfmRefreshActiveFontFace(settings) {\n        const faces = await window.__gr.type.faces(settings, cwfmLoadFontBlob, CWFM_FONT_MIME);\n"
     "        if (faces !== cwfmActiveFontFaceCSS) { cwfmActiveFontFaceCSS = faces; applySettings(settings); }\n        return;\n"),
    # 設定面板：閱讀器照原本的樣子做好全部控制項，再由 web/reader/panel.js 搬進新的分類。分類的名稱也在那裡
    # 匯入設定時新增的設定檔可能只有幾格（web/reader/share.js）：沒寫的照內建的，不然會留著上一本書的
    ("設定檔沒寫的照內建的", "return cwfmFindThemeByRef(settings, ref)?.values || cwfmBuiltinProfileValues('text');", "return { ...cwfmBuiltinProfileValues('text'), ...cwfmFindThemeByRef(settings, ref)?.values };"),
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


# 設定面板整個是我們自己的（web/reader/panel.js 的 build()）：閱讀器只給設定的物件、存與套用的做法
PANEL = """    function buildSettingsPanel() {
        const settings = loadSettings();
        window.__gr.type.load(settings);
        const values = (ref) => (ref.startsWith('theme:') ? cwfmFindThemeByRef(settings, ref)?.values : cwfmBuiltinProfileValues(ref.slice(8))) ?? cwfmBuiltinProfileValues('text');
        const panel = window.__gr.panel.build({
            settings, version: CWFM_VERSION, room: view.renderer.getBoundingClientRect(), narrowest: window.__gr.NARROWEST, close: closeAllPanels, combo: formatKeyCombo,
            keep: () => saveSettings(settings), apply: () => { saveSettings(settings); applySettings(settings); }, fresh: () => cwfmBuiltinProfileValues('text').grType,
            values: () => { window.__gr.type.sync(settings); return cwfmThemeSnapshot(settings); }, // 現在用的設定檔有哪些值（tests/test_share.py 也用）
            bookDirection: () => window.__cwfm.imgBook?.origDir, onMove: (fn) => view.addEventListener('relocate', fn), blank: { front: () => !!cwfmBookState.frontInsert },
            colors: { fill: (name) => cwfmFillColorTheme(settings, name), of: cwfmPresetColors, auto: () => cwfmAutoTextColorHex(settings) },
            fonts: { read: cwfmParseUploadedFontNames, keep: cwfmSaveFontBlob },
            profiles: { ref: () => cwfmBookTrack.ref, values, use: (ref) => cwfmActivateProfile(settings, ref), add: (name) => cwfmSaveCurrentAsTheme(settings, name), drop: (id) => cwfmDeleteTheme(settings, id), fresh: (kind) => cwfmNewBookRef(settings, kind),
                adjusted: () => cwfmProfAdjusted(settings), begin: () => cwfmProfMarkStart(settings), end: () => { cwfmProfStart = null; }, back: () => cwfmRestoreProfileSession(settings) },
        });
        document.body.appendChild(panel);
        applySettings(settings);
        return panel;
    }
"""


# 目錄、搜尋、書籤、對話框、短訊息：做什麼照閱讀器的，畫面換成 web/reader/aside.js。左邊是閱讀器的函式，整個換掉
A = "window.__gr.aside"
SWAPS = {
    "cwfmConfirmDialog": f"""    function cwfmConfirmDialog(title, message, label) {{ return {A}.sure(title, message, label || t('dlg_confirm_delete')); }}\n""",
    "cwfmPromptDialog": f"""    function cwfmPromptDialog(title, placeholder) {{ return {A}.askName(title, placeholder || '').then((x) => x || null); }}\n""",
    "cwfmAlertDialog": f"""    function cwfmAlertDialog(title, message) {{ return {A}.tell(title, message); }}\n""",
    "cwfmToast": f"""    function cwfmToast(msg) {{ {A}.say(msg); }}\n""",
    "buildTOCPanel": f"""    function buildTOCPanel() {{
        const toc = book?.toc;
        let tree = null;
        if (toc?.length) {{
            const made = window.__cwfm.createTOCView(toc, (href) => {{
                try {{ cwfmNewCorr('TOC'); cwfmNavHistory('toc').record(); view.goTo(href); }} catch (e) {{ console.error(t('err_toc_jump'), e); }}
            }});
            tree = made.element;
            view.addEventListener('relocate', (e) => {{ try {{ made.setCurrentHref(e.detail?.tocItem?.href); }} catch (err) {{ /* 只是標出現在這一章 */ }} }});
        }}
        const panel = {A}.contents(closeAllPanels, tree);
        document.body.appendChild(panel);
        return panel;
    }}\n""",
    "cwfmBookmarkDialog": f"""    function cwfmBookmarkDialog(bm, isNew) {{
        return {A}.markForm(t(isNew ? 'bm_dialog_add' : 'bm_dialog_edit'), bm, ({{ note, excerpt }}) => cwfmBmName({{ note, excerpt, created: bm.created }}) + window.__gr.said.wrap(t('bm_placeholder_name'))).then((x) => x && Object.assign({{}}, bm, x));
    }}\n""",
    "cwfmDeleteBookmark": f"""    async function cwfmDeleteBookmark(bm) {{ cwfmCloseCard(); cwfmBookmarkRemove(bm.id); {A}.say(t('toast_bm_deleted'), () => cwfmBookmarkPut(bm)); }}\n""",
    "cwfmBuildBmRow": f"""    function cwfmBuildBmRow(bm) {{
        const type = cwfmBmType(bm), name = type === 'excerpt' && !bm.name ? t('quote_open') + cwfmBmClip(bm.excerpt, 40) + t('quote_close') : cwfmBmName(bm);
        const row = {A}.markRow({{ id: bm.id, type, name, when: cwfmFmtTime(bm.created), svg: cwfmBmIcon(type), on: cwfmCard.id === bm.id }}, () => {{ cwfmNavHistory('toc').record(); cwfmGoToBookmark(bm); }}, () => {{
            if (cwfmCard.id === bm.id && !cwfmCard.pinned) {{ cwfmCard.pinned = true; cwfmCancelCardTimers(); return; }}
            if (cwfmCard.id === bm.id) cwfmCloseCard(); else cwfmOpenCard(bm.id);
        }});
        row.addEventListener('pointerenter', (e) => {{
            if (e.pointerType !== 'mouse') return;
            cwfmCancelCardTimers();
            if (cwfmCard.id !== bm.id) cwfmCard.openTimer = setTimeout(() => cwfmOpenCard(bm.id, false, true), CWFM_CARD_HOVER_OPEN_MS);
        }});
        row.addEventListener('pointerleave', (e) => {{ if (e.pointerType === 'mouse') cwfmScheduleCardHoverClose(); }});
        return row;
    }}\n""",
    "cwfmOpenCard": f"""    function cwfmOpenCard(id, keepScroll, hover) {{
        const bm = cwfmBD.bookmarks.find((b) => b.id === id);
        if (!bm) {{ cwfmCloseCard(); return; }}
        cwfmCancelCardTimers();
        if (!keepScroll) cwfmCard.pinned = !hover;
        const at = keepScroll && cwfmCard.el ? cwfmCard.el.querySelector('.cwfm-card-body').scrollTop : 0, type = cwfmBmType(bm);
        if (cwfmCard.el && cwfmCardResizeObs) cwfmCardResizeObs.unobserve(cwfmCard.el);
        cwfmCard.el?.remove();
        cwfmCard.id = id;
        tocPanel?.querySelectorAll('.cwfm-bm-row').forEach((r) => r.classList.toggle('cwfm-bm-active', r.dataset.id === id));
        const card = {A}.markCard({{ type, svg: cwfmBmIcon(type), name: cwfmBmName(bm), about: [cwfmBmTypeLabel(type), bm.chapter, Math.round((bm.fraction || 0) * 100) + '%'].filter(Boolean).join(' · '), excerpt: bm.excerpt, note: bm.note,
            when: t('bm_created') + ' ' + cwfmFmtTime(bm.created) + (bm.modified && bm.modified !== bm.created ? '　' + t('bm_modified') + ' ' + cwfmFmtTime(bm.modified) : '') }}, cwfmCloseCard,
        {{ go: () => {{ cwfmNavHistory('toc').record(); cwfmGoToBookmark(bm); }}, edit: () => cwfmEditBookmark(bm), link: () => cwfmCopyLink(bm.cfi), drop: () => cwfmDeleteBookmark(bm) }});
        card.addEventListener('pointerenter', (e) => {{ if (e.pointerType === 'mouse') cwfmCancelCardTimers(); }});
        card.addEventListener('pointerleave', (e) => {{ if (e.pointerType === 'mouse') cwfmScheduleCardHoverClose(); }});
        card.addEventListener('click', () => {{ cwfmCard.pinned = true; cwfmCancelCardTimers(); }});
        document.body.appendChild(card);
        cwfmCard.el = card;
        cwfmCardResizeObs?.observe(card);
        if (at) card.querySelector('.cwfm-card-body').scrollTop = at;
        cwfmPlaceCard();
    }}\n""",
    "cwfmDrawCardOutline": f"""    function cwfmDrawCardOutline(card) {{ {A}.arrow(card, card?._cwfmArrow); }}\n""",
    "cwfmBuildSearchPanel": f"""    function cwfmBuildSearchPanel() {{
        let timer = null;
        Object.assign(cwfmSearch, {A}.search(closeAllPanels, {{
            onType: (v) => {{ clearTimeout(timer); timer = setTimeout(() => cwfmRunSearch(v), v ? 450 : 0); }},
            onEnter: (v, d) => {{ clearTimeout(timer); if (v !== cwfmSearch.query) cwfmRunSearch(v); else cwfmSearchStep(d); }},
            onStep: cwfmSearchStep, onScope: (k) => {{ cwfmSearch.scope = k; cwfmSearchRenderScope(); }},
        }}));
        cwfmSearchRenderScope();
        cwfmSearchUpdateCount();
        return cwfmSearch.panel;
    }}\n""",
    "cwfmHitEl": f"""    function cwfmHitEl(cls, html, meta, onClick) {{ return {A}.hit(cls, html, meta, onClick); }}\n""",
}

# 上面那一排與「上一步、下一步」的按鈕：做什麼照閱讀器的，按鈕換成設計系統的 tool()
TOOLS = {
    "cwfmBuildNavGroup": [("document.createElement('button')", f"{A}.tool()", 1), ("            b.type = 'button';\n            b.className = 'cwfm-nav-btn';\n", "", 1), ("group.dataset.navKind = kind;", f"group.dataset.navKind = kind;\n        {A}.tools(group, float);", 1)],
    "buildTopToolbar": [("document.createElement('button')", f"{A}.tool()", 5), ("            fullscreenBtn.style.opacity = '0.35';\n            fullscreenBtn.style.cursor = 'not-allowed';\n", "", 1)],
}

FILTER = f"""            cwfmTocFilterBar = {A}.filter([['chapters', t('toc_filter_chapters'), ICONS.list], ['pos', t('bm_type_pos'), ICONS.pin], ['excerpt', t('bm_type_excerpt'), ICONS.quote], ['note', t('bm_type_note'), ICONS.pencil]],
                (key, label) => {{ const on = !cwfmTocFilter()[key]; cwfmSetTocFilter(key, on); cwfmToast(t(on ? 'toast_filter_shown' : 'toast_filter_hidden').replace('{{x}}', label)); }}, t('export_btn'), () => window.__gr.exportStudy());\n"""


def swap(text, name, new):
    """整個函式換掉：從它的第一行到同一層的 }。"""
    found = [m for m in re.finditer(rf"^    (?:async )?function {name}\(", text, re.M)]
    if len(found) != 1:
        sys.exit(f"閱讀器的 {name} 應該剛好 1 個，現在是 {len(found)} 個")
    end = text.index("\n    }\n", found[0].start()) + len("\n    }\n")
    return text[:found[0].start()] + new + text[end:]


def touch(text, name, changes):
    """一個函式裡面換幾個地方，每一處出現幾次要跟寫的一樣。"""
    a = text.index(f"\n    function {name}(")
    b = text.index("\n    }\n", a)
    part = text[a:b]
    for old, new, n in changes:
        if part.count(old) != n:
            sys.exit(f"閱讀器的 {name} 裡「{old[:50]}」應該 {n} 處，現在是 {part.count(old)} 處")
        part = part.replace(old, new)
    return text[:a] + part + text[b:]


def replace_function(text, name, following, new):
    """從 function name 到 function following 之前，整段換掉。"""
    a, b = f"    function {name}(", f"    function {following}("
    if text.count(a) != 1 or text.count(b) != 1 or text.index(a) > text.index(b):
        sys.exit(f"閱讀器的 {name} 或 {following} 改了位置")
    return text[:text.index(a)] + new + text[text.index(b):]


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
    app = replace_function(app, "buildSettingsPanel", "buildTOCPanel", PANEL)
    for name, new in SWAPS.items():
        app = swap(app, name, new)
    for name, changes in TOOLS.items():
        app = touch(app, name, changes)
    # 卡片、快速鍵看有沒有對話框開著：對話框換成瀏覽器內建的
    app = app.replace(".cwfm-confirm-overlay')", "dialog[open]')").replace(".cwfm-confirm-overlay, .cwfm-cp'", "dialog'")
    a, b = app.index("            cwfmTocFilterBar = document.createElement('div');"), app.index("            header.insertAdjacentElement('afterend', cwfmTocFilterBar);")
    app = app[:a] + FILTER + app[b:]
    a, b = app.index("        cwfmPreviewBar = document.createElement('div');"), app.index("        document.body.appendChild(cwfmPreviewBar);")
    app = app[:a] + f"        cwfmPreviewBar = {A}.preview(t('preview_text'), t('preview_btn'), cwfmEndPreview);\n" + app[b:]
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
