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
    ("讓出工具列 1", "const targetHeight = Math.max(50, settings.targetContentHeightPx || 500);", "const targetHeight = Math.max(50, Math.min(settings.targetContentHeightPx || 500, settings.autoHideToolbar ? Infinity : totalHeight - 112));"),
    ("讓出工具列 2", "effectiveMarginPx = settings.topBottomPadding;", "effectiveMarginPx = settings.autoHideToolbar ? settings.topBottomPadding : Math.max(48, settings.topBottomPadding);"),
    # 照螢幕寬算，平板會到 290%，使用者在 iPad 上看是太大
    ("平板的字級", "out.fontSize = Math.max(70,", "out.fontSize = kind === 'tablet' ? 180 : Math.max(70,"),
    # 這裡用不到的介面：沒有雲端進度、教學講的是 mod 的功能、關於寫的是 Docker
    ("不要雲端開關 頭", "const autoSyncCheckbox = addCheckboxField(", "if (false) { const autoSyncCheckbox = addCheckboxField("),
    ("不要雲端開關 尾", "cloudFirstCheckbox.closest('.cwfm-field').appendChild(hint);\n        }", "cloudFirstCheckbox.closest('.cwfm-field').appendChild(hint);\n        } }"),
    ("不要教學分組", "{\n            beginGroup('group_tutorial');", "if (false) {\n            beginGroup('group_tutorial');"),
    ("不自動開始教學", "if (!noTut && ", "if (false && "),
    ("關於：版本", "row(t('about_version'), ", "row('閱讀器版本', "),
    ("關於：安裝方式", "row(t('about_install'), isDocker ? 'Docker' : t('about_tm_script'));", ""),
    ("關於：說明頁", "'https://github.com/bgtsai/calibre-web-foliate-docker'", "'https://github.com/bgtsai/graded-reader'"),
    # 「改寫」分組放第一個；內容由 web/reader/setup.js 畫
    ("改寫分組", "        beginGroup('group_theme');\n", "        beginGroup('group_rewrite');\n        window.__gr.settingsGroup(panelTarget);\n        beginGroup('group_theme');\n"),
    ("改寫分組的名稱 中", "group_about: '關於',", "group_rewrite: '改寫', group_about: '關於',"),
    ("改寫分組的名稱 英", "group_about: 'About',", "group_rewrite: 'Rewriting', group_about: 'About',"),
    ("改寫分組下面的分隔線", "CWFM_SEC_SEP_AFTER = ['group_theme',", "CWFM_SEC_SEP_AFTER = ['group_rewrite', 'group_theme',"),
    ("狀態面板開著不收工具列", "if (cwfmAutoHideHoveringBar) return;", "if (cwfmAutoHideHoveringBar || document.querySelector('.read-pop:not([hidden])')) return;"),
    ("上方工具列", "document.body.appendChild(topBgLayer);\n        document.body.appendChild(bar);", "document.body.appendChild(topBgLayer);\n        document.body.appendChild(bar);\n        window.__gr.toolbar(bar, spacer);"),
    # 對位時找「前一個字、後一個字」不能找到藏起來的原文
    ("往後找字 1", "const tw0 = " + WALK + ";\n            if (child)", "const tw0 = " + WALK_SHOWN + ";\n            if (child)"),
    ("往後找字 2", "const tw = " + WALK + ";\n        while (n) {", "const tw = " + WALK_SHOWN + ";\n        while (n) {"),
    ("往前找字", "const tw = " + WALK + ";\n        tw.currentNode = node;\n        let p;", "const tw = " + WALK_SHOWN + ";\n        tw.currentNode = node;\n        let p;"),
    ("交出閱讀器", "    // 使用者主動導覽（目錄、書內連結、進度條、書籤/位置跳轉）：先移除標記，恢復章節原本的排版。\n",
     "    window.__gr.attach({ view, removeMarker: cwfmMarkerRemove, pageStart: cwfmPageStartCfi,\n"
     "        getLock: () => cwfmLockedAnchorCfi, setLock: (cfi) => { cwfmLockedAnchorCfi = cfi; } });\n"),
]

BUNDLE = [
    # 只開 EPUB，不附 PDF 的檔案
    ("PDF 樣式 1", 'await Ac(vc("text_layer_builder.css"))', '""'),
    ("PDF 樣式 2", 'await Ac(vc("annotation_layer_builder.css"))', '""'),
    # 換章節時新的一章還沒載入，這時改視窗大小或樣式會去排一份空的文件；載入完本來就會再排一次
    # 往回看的正規表示式，舊的 Safari 一讀到就整份載不進來
    ("CSS 前綴", 'replace(/(?<=[{\\s;])-epub-/gi, "")', 'replace(/([{\\s;])-epub-/gi, "$1")'),
    # 其他裝置用 http 的區域網路網址開，沒有 crypto.subtle（web/boot.js 補）
    ("字型解密", "globalThis.crypto.subtle.digest(", "window.grDigest("),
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
    app = app.replace("__VIEWER_SELECTOR__", "#viewer")
    app = replace_once(app, "版本", '= "__CWFM_VERSION__";', "= " + json.dumps(version) + ";")
    left = set(re.findall(r"""= ['"](__[A-Z_]+__)['"];""", app)) - {"__CWFM_OPENCC__"}
    if left:
        sys.exit(f"還有沒換到的佔位字串：{left}")
    opencc = (mod / "vendor/opencc-full.js").read_text(encoding="utf-8")
    app = replace_once(app, "簡繁轉換", '= "__CWFM_OPENCC__";', "= " + json.dumps(opencc) + ";")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(bundle + "\n" + app, encoding="utf-8", newline="\n")
    print(f"閱讀器 v{version} → {out}（{out.stat().st_size / 1e6:.1f} MB）")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    folder = pathlib.Path(sys.argv[1])
    ref = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    if ref != MOD_REF:
        print(f"注意：mod 是 {ref[:7] or '未知版本'}，這裡測過的是 {MOD_REF[:7]}", file=sys.stderr)
    build(folder)
