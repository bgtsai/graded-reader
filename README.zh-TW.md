[Switch to English](README.md)

# graded-reader

把英文小說改寫成你讀得懂的程度（CEFR A2、B1、B2、C1），可以跟原文或中文左右對照，點單字就能查。也收中文、法文、日文的書（還在試用）。

Windows 10 以上，也可以裝在 NAS 上（Docker）。**[下載最新版](https://github.com/bgtsai/graded-reader/releases/latest)**

![左邊是改寫成 B1 的英文，右邊是中文](docs/images/zh_compare.png)

![點單字：這一句裡的意思、詞典，右邊帶出原文](docs/images/zh_card.png)

![書架：原文大概是哪一級、讀到哪裡、處理到哪裡](docs/images/zh_shelf.png)

截圖裡的改寫、翻譯與單字解釋是事先寫好的示範，不是模型做的；書是公有領域的作品。

## 安裝、更新、移除

- **安裝**：到[下載頁](https://github.com/bgtsai/graded-reader/releases/latest)拿 `graded-reader-<版本>.zip`，解壓縮到一個資料夾，雙擊 `graded-reader.exe`。瀏覽器會自己打開，右下角多一個小圖示。Windows 說「已保護您的電腦」時，按〔其他資訊〕→〔仍要執行〕：這個程式沒有買簽章。
- **更新**：書架的〔設定〕→「關於」→〔檢查更新〕，按了才會連線。也可以自己下載，先結束程式，解壓縮到同一個資料夾直接覆蓋，不要先刪。
- **移除**：在小圖示上按右鍵選〔結束〕，刪掉整個資料夾。書架與單詞本也在裡面，要留的話先備份。另外有一個小檔案夾 `%LOCALAPPDATA%\graded-reader`，可以一起刪。

## 要不要模型

不下載模型也能用。改寫與翻譯需要模型，可以用這台電腦的顯示卡跑，也可以接外部 API，選一種就好。

| 功能 | 都沒有 | 有模型或外部 API |
|---|:---:|:---:|
| 讀 EPUB 原文，書架、書籤、目錄、閱讀進度 | ✓ | ✓ |
| Calibre 書庫、自己放 EPUB 的資料夾，或直接把 EPUB 拖進書架 | ✓ | ✓ |
| 點英文單字查詞典（音標、中文解釋）、唸出來 | ✓ | ✓ |
| 單詞本、複習、匯入單字表 | ✓ | ✓ |
| 收藏句子，隔幾天再讀一次 | ✓ | ✓ |
| 把單字、句子、書籤匯出成網頁、CSV、Markdown、Anki | ✓ | ✓ |
| 標出原文大概是哪一級 | ✓ | ✓ |
| 字型、排版、深淺色、手機與平板連線閱讀 | ✓ | ✓ |
| 全家一起用：每個人自己的書架、進度、單詞本 | ✓ | ✓ |
| 把內文改寫成 A2／B1／B2／C1 | － | ✓ |
| 翻譯（可以指定難度），原文、改寫、翻譯任選兩種左右對照 | － | ✓ |
| 練單字：母語的書或翻譯裡，把一部分的詞換成某一級的英文字 | － | ✓ |
| 人名表：同一個人名整本翻成一樣，可以自己改 | － | ✓ |
| 單字在這一句裡的意思、整句翻譯、這一句難在哪裡 | － | ✓ |
| 複習短文：把今天要複習的單字寫成一篇短文 | － | ✓ |
| 另存成改寫版或中英對照的 EPUB | － | ✓ |

已經做好的改寫和翻譯存在電腦裡，之後沒有模型也看得到。

| | 這台電腦的模型 | 外部 API |
|---|---|---|
| 要準備什麼 | 在程式裡下載模型（7.0 GB）與 llama.cpp，顯示卡要空出約 8.4 GB 記憶體 | 自己申請金鑰，在〔設定〕的「模型」新增 |
| 費用 | 不用錢 | 照用量付給那一家，可以設每個月的上限 |
| 書的內文 | 不會離開這台電腦 | 正在讀的段落、查的字和句子會送給那一家 |
| 整本先做好 | 閒著時自動做 | 選了哪一本才做 |

### 這台電腦的模型

程式裡下載的是 Google 的 Gemma 4 12B（QAT，Q4_0），用 llama.cpp 的 Vulkan 版跑。記憶體不夠時不會載入，並寫出還差多少、哪個程式占用最多；跑到一半快用完會自己關掉模型。在 GTX 1080 Ti（11 GB）上實測每秒約 33 個 token。也可以換成自己的 GGUF 模型。

### 外部 API 大約多少錢

可以接 OpenAI 相容的 API。以《哈利波特：神秘的魔法石》英文版（76,944 字）整本改寫一級、加上中文翻譯為例，約輸入 37.7 萬、輸出 27.7 萬 token。單價是 2026-12-25 查各家官網的一般價，單位是美元。

| 公司 | 模型 | 每百萬 token（輸入／輸出） | 一本大約 |
|---|---|---:|---:|
| Anthropic | Claude Haiku 5.5 | 0.10／0.50 | 0.18～0.24 |
| Anthropic | Claude Sonnet 5.6 | 2／10 | 3.5～4.8 |
| Anthropic | Claude Opus 5.6 | 4／20 | 7.0～9.5 |
| OpenAI | GPT-6 Luna | 0.10／0.50 | 0.18～0.24 |
| OpenAI | GPT-6.1 Terra | 1／5 | 1.8～2.4 |
| OpenAI | GPT-6.2 Sol | 2／10 | 3.5～4.8 |
| OpenAI | GPT-6.3 Astra | 8／40 | 14～19 |
| Google | Gemini 3.1 Flash-Lite | 0.25／1.50 | 0.51～0.69 |
| Google | Gemini 3.8 Flash（2026 年底前） | 0.75／3.75 | 1.3～1.8 |
| Google | Gemini 3.8 Flash（2027 年起） | 1.50／7.50 | 2.6～3.6 |
| Google | Gemini 4 Carbon | 4／20 | 7.0～9.5 |

- 這是用字數推的粗估，高的數字多抓 35%。會先思考的模型，思考的部分也算輸出，可能更貴。用過之後，〔設定〕的「模型」會改用你實際的用量估算。
- 沒有逐一試過這些模型。
- 電腦上那個 Gemma 4 12B 大約等於哪一個線上模型：推估跟 Gemini 2.5 Flash-Lite 到 2.5 Flash 差不多。根據是 [Artificial Analysis](https://artificialanalysis.ai/models/gemma-4-12b-non-reasoning) 的綜合分數（都不開思考時，Gemma 是 13，那兩個是 7 與 14）。那是綜合能力，不是改寫小說的品質，壓縮過的版本也可能略低。

## 資料與隱私

- 書架、單詞本、改寫、設定都在程式資料夾的 `data` 裡，模型在 `models` 裡。〔設定〕的「資料」可以換位置。
- **備份**：結束程式，複製 `data` 資料夾。
- 用這台電腦的模型時，書的內文不會離開電腦。用外部 API 時，正在讀的段落、查的字和句子會送給那一家。
- 金鑰用 Windows 加密，只有這台電腦的這個帳號解得開。在 NAS 上用存在 `data/key` 的鑰匙加密，備份時會一起帶走，備份檔要收好。

## 手機、平板

書架按〔其他裝置〕，用同一個 Wi-Fi 的手機或平板掃 QR code。Windows 問要不要允許時，選〔允許〕（私人網路）。

舊 iPad 也能用：iOS 16.4 以前會自動換成另一份舊寫法的程式，用相當於 iOS 15.3 的舊版 WebKit 測過。

## 全家一起用

〔其他裝置〕可以加人。每個人有自己的書架、閱讀位置、單詞本、複習與設定；書檔與做好的改寫、翻譯大家共用。外部 API 預設只給管理者用，要開放給別人得先設每人每月的上限。

## 裝在 NAS 上

書放在一直開著的主機，大家連同一份。用 [docker/compose.yaml](docker/compose.yaml)：

1. 把冒號左邊的資料夾改成 NAS 上的，啟動容器。
2. 用瀏覽器打開 `http://<NAS 的位址>:43217`，輸入容器紀錄（日誌）裡的配對碼。第一個配對的就是管理者。
3. NAS 多半跑不動模型。在有顯示卡的 PC 上打開 graded-reader，到〔設定〕的「資料」選「連到主機」，它開著時就會幫忙跑。

PC 上原本的書架、單詞本、改寫可以搬到還是空的主機，兩邊原本的都會留著。

## 語言

一種語言一個包，自帶：

| 語言 | 讀那種語言的書 | 介面與翻譯 |
|---|:---:|:---:|
| 英文 | ✓ | ✓ |
| 繁體中文 | 試用 | ✓ |
| 法文 | 試用 | 試用 |
| 日文 | 試用 | 試用 |

法文、日文的包與英文介面是 AI 寫的，還沒有母語的人看過。別的語言可以裝別人做的包，或請你的 AI 做一個：[docs/語言包.md](docs/語言包.md)。

## 已知限制

- 法文、日文的改寫只用一個模型試過幾句；中文書的改寫、法文與日文的翻譯、練單字，還沒有用真的模型試過。
- NAS 版只在 Linux 的 Docker 上測過，還沒有裝到真的 NAS 上。
- 人名表只用假的模型測過流程，還沒有用真的模型驗證它會不會照著回報人名。
- 〔難在哪裡〕只用假的模型測過流程。
- 詞典只有英文→中文；原文分級是估計值，自己裝的語言包要附分級資料。
- 有 DRM 的書打不開。
- 從右到左的語言，介面不會翻轉。

## 字型的來源與授權

字型放在 `web/fonts/`，都換成了 woff2 格式。

| 字型 | 作者 | 來源與版本 | 授權 | 我們改了什麼 | 授權全文 |
|---|---|---|---|---|---|
| 霞鶩文楷 TC | LXGW | [lxgw/LxgwWenkaiTC](https://github.com/lxgw/LxgwWenkaiTC/tree/d9836df812f20b41c40942bf42ded8657e93a517) `d9836df` | OFL-1.1 | 只換格式，沒有裁字 | [LXGWWenKaiTC.txt](licenses/LXGWWenKaiTC.txt) |
| Source Serif 4 | Adobe | [adobe-fonts/source-serif](https://github.com/adobe-fonts/source-serif/tree/2823e993c53fca27c5c8749f529b56a5a7c77b6b) `2823e99` | OFL-1.1 | 只換格式，沒有裁字 | [SourceSerif4.txt](licenses/SourceSerif4.txt) |
| TeX Gyre Schola | B. Jackowski、J. M. Nowacki（GUST） | [GUST e-foundry](https://www.gust.org.pl/projects/e-foundry/tex-gyre/schola) 2.005 | GUST Font License | 只換格式，沒有裁字 | [TeXGyreSchola.txt](licenses/TeXGyreSchola.txt) |
| JetBrains Maple Mono | JetBrains、Maple Mono、Space Time | [SpaceTimee/Fusion-JetBrainsMapleMono](https://github.com/SpaceTimee/Fusion-JetBrainsMapleMono/releases/tag/1.2304.79) 1.2304.79（NR-NL-HT） | OFL-1.1 | 換格式；斜體只留西文 | [JetBrainsMapleMono.txt](licenses/JetBrainsMapleMono.txt) |

## 其他引用與授權

這個程式是 [MIT](LICENSE) 授權。

- **詞典**：[ECDICT](https://github.com/skywind3000/ECDICT)、[CMUdict](https://github.com/cmusphinx/cmudict)
- **分級單字**：[CEFR-J Wordlist 1.5](https://github.com/openlanguageprofiles/olp-en-cefrj)（投野由紀夫，東京外國語大學）、[Octanove Vocabulary Profile 1.0](https://github.com/openlanguageprofiles/olp-en-cefrj)（Octanove Labs，CC BY-SA 4.0）
- **簡繁轉換**：[OpenCC](https://github.com/BYVoid/OpenCC)、[opencc-js](https://github.com/nk2028/opencc-js)
- **閱讀器**：[calibre-web-foliate-mod](https://github.com/bgtsai/calibre-web-foliate-mod)、[foliate-js](https://github.com/johnfactotum/foliate-js)、[zip.js](https://github.com/gildas-lormeau/zip.js)、[fflate](https://github.com/101arrowz/fflate)、[PDF.js](https://github.com/mozilla/pdf.js)
- **圖示與國旗**：[Feather](https://github.com/feathericons/feather)、[Lucide](https://github.com/lucide-icons/lucide)、[flag-icons](https://github.com/lipis/flag-icons)
- **程式**：[Python](https://www.python.org/)、[Pillow](https://github.com/python-pillow/Pillow)、[certifi](https://github.com/certifi/python-certifi)、[segno](https://github.com/heuer/segno)、[Tcl/Tk](https://www.tcl-lang.org/)、[PyInstaller](https://pyinstaller.org/)

每一項的授權與用途在 [THIRD_PARTY.md](THIRD_PARTY.md)。llama.cpp（MIT）與模型不在下載檔裡，由你在程式裡另外下載。測試與截圖用的書來自 [Project Gutenberg](https://www.gutenberg.org/)。

## 給開發者

- 結構、怎麼建置、怎麼跑測試：[CLAUDE.md](CLAUDE.md)
- 畫面的規則：[docs/設計系統.md](docs/設計系統.md)
- `model-test/`：當初挑模型用的一次性測試。把裡面的三個檔案放進同一個資料夾（要約 17 GB 空間），雙擊 `run.bat`，會下載 llama.cpp 與三個候選模型，把兩段公版小說各改寫成三級，記錄結果、速度與顯示卡記憶體。
