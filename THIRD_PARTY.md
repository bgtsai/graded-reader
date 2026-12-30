# 第三方資料與套件

放在這個 repo 或打包進下載檔的東西。打包時 `build/pack.py` 會把右欄的授權檔放進 `licenses` 資料夾，少一個就停下來。

| 名稱 | 用途 | 授權 | 授權檔 |
|---|---|---|---|
| graded-reader | 這個程式 | MIT | `licenses/graded-reader.txt` |
| [ECDICT](https://github.com/skywind3000/ECDICT) | 英漢詞典、詞頻、變化形（建置時轉成繁體） | MIT | `licenses/ECDICT.txt` |
| [CMUdict](https://github.com/cmusphinx/cmudict) | 補 ECDICT 沒有的音標 | BSD 2-Clause 樣式 | `licenses/CMUdict.txt` |
| [CEFR-J Wordlist 1.5](https://github.com/openlanguageprofiles/olp-en-cefrj) | 英文分級單字 A1～B2（`levels/en/`，原檔）。投野由紀夫，東京外國語大學 | 註明出處就可以用，包括商業用途 | `licenses/CEFR-J.txt` |
| [Octanove Vocabulary Profile 1.0](https://github.com/openlanguageprofiles/olp-en-cefrj) | 英文分級單字 C1、C2（`levels/en/`，原檔）。Octanove Labs | CC BY-SA 4.0 | `licenses/Octanove-Vocabulary-Profile.txt` |
| [wordfreq 3.1.1](https://github.com/rspeer/wordfreq) | 法文、日文、中文的常用程度（`packs/*/common.txt`：取常用的 8 萬個詞、只留排名；中文用 OpenCC 轉成繁體）。Robyn Speer；含 SUBTLEX 詞頻表（Marc Brysbaert 等人，資料可自由取得）、OpenSubtitles、維基百科等來源 | CC BY-SA 4.0，這三個檔也照這個授權 | `licenses/wordfreq.txt` |
| [OpenCC](https://github.com/BYVoid/OpenCC) | 簡繁對照的資料（詞典建置時、閱讀器裡） | Apache-2.0 | `licenses/OpenCC.txt` |
| [opencc-js](https://github.com/nk2028/opencc-js) | 閱讀器的簡繁轉換 | MIT | `licenses/opencc-js.txt` |
| [calibre-web-foliate-mod](https://github.com/bgtsai/calibre-web-foliate-mod) | 閱讀器的介面（同一個作者） | MIT | `licenses/calibre-web-foliate-mod.txt` |
| [Feather](https://github.com/feathericons/feather) | 閱讀器工具列的圖示 | MIT | `licenses/Feather.txt` |
| [Lucide](https://github.com/lucide-icons/lucide) | 閱讀器設定面板的圖示 | ISC | `licenses/Lucide.txt` |
| [flag-icons](https://github.com/lipis/flag-icons) | 語言旁邊的國旗（`ui/flags/`，西班牙那一面是自己畫的） | MIT | `licenses/flag-icons.txt` |
| [foliate-js](https://github.com/johnfactotum/foliate-js) | 閱讀器的排版引擎 | MIT | `licenses/foliate-js.txt` |
| [zip.js](https://github.com/gildas-lormeau/zip.js) | foliate-js 用來讀 EPUB | BSD 3-Clause | `licenses/zip.js.txt` |
| [fflate](https://github.com/101arrowz/fflate) | foliate-js 附的解壓縮 | MIT | `licenses/fflate.txt` |
| [PDF.js](https://github.com/mozilla/pdf.js) | foliate-js 附的，這裡沒有用到 | Apache-2.0 | `licenses/pdf.js.txt` |
| [霞鶩文楷 TC](https://github.com/lxgw/LxgwWenkaiTC) | 中文的預設字型（原檔換成 woff2，沒有裁字） | OFL-1.1 | `licenses/LXGWWenKaiTC.txt` |
| [TeX Gyre Schola](https://www.gust.org.pl/projects/e-foundry/tex-gyre/schola) | 英文可以選的字型（原檔換成 woff2，沒有裁字） | GUST Font License（LPPL 1.3c） | `licenses/TeXGyreSchola.txt` |
| [Source Serif 4](https://github.com/adobe-fonts/source-serif) | 英文的預設字型（原檔換成 woff2，沒有裁字） | OFL-1.1 | `licenses/SourceSerif4.txt` |
| [JetBrains Maple Mono](https://github.com/SpaceTimee/Fusion-JetBrainsMapleMono) | 中英文都可以選的等寬字型（NR-NL-HT 版換成 woff2；斜體只留西文） | OFL-1.1 | `licenses/JetBrainsMapleMono.txt` |
| [Pillow](https://github.com/python-pillow/Pillow) | 封面縮圖 | MIT-CMU | `licenses/Pillow.txt` |
| [certifi](https://github.com/certifi/python-certifi) | 連外部 API 時用的根憑證 | MPL-2.0 | `licenses/certifi.txt` |
| [segno](https://github.com/heuer/segno) | 畫 QR code | BSD 3-Clause | `licenses/segno.txt` |
| [Python](https://www.python.org/) | 執行環境，含它附的 OpenSSL、SQLite 等 | PSF License 等 | `licenses/Python.txt` |
| [Tcl/Tk](https://www.tcl-lang.org/) | 選檔視窗 | BSD 樣式 | `licenses/Tcl-Tk.txt` |
| [PyInstaller](https://pyinstaller.org/) | 打包；exe 開頭那一小段是它的 | GPL-2.0，附例外：打包出來的程式可以用任何授權 | `licenses/PyInstaller.txt` |

ECDICT 附的 `lemma.en.txt` 限研究與教育用途，沒有使用。

llama.cpp（MIT）與模型不在下載檔裡，第一次使用時由使用者自己選或另外下載。
容器版（Docker）的映像檔裡有 llama.cpp，授權在 `/opt/llama/LICENSE`；底下的 Python 與 Debian 套件照各自的授權（`/usr/share/doc`）。模型不在裡面。
