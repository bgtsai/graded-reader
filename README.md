# graded-reader

用模型（這台電腦上的，或外部 API）把英文小說改寫成指定程度（CEFR A2／B1／B2／C1）的英文，可與原文對照、點字查詞。開發中。

Rewrite English novels into easier English (CEFR A2–C1) with a local model or an external API, side by side with the original. Work in progress.

## 執行

Windows 10 以上。目前還沒有正式發布；[Actions](https://github.com/bgtsai/graded-reader/actions/workflows/build.yml) 每次打包的 `graded-reader-windows` 可以試用（要登入 GitHub），解壓縮後雙擊 `graded-reader.exe`。

Windows 10 or later. No release yet; the `graded-reader-windows` artifact of each [Actions](https://github.com/bgtsai/graded-reader/actions/workflows/build.yml) run can be tried out (GitHub sign-in required).

## 語言

自帶：英文、法文、日文的書；繁體中文、英文的介面與翻譯，在書架〔設定〕最上面切換。法文、日文的改寫只用一個模型試過幾句，還沒有母語的人看過。別的語言可以裝別人做的語言包，或請你的 AI 做一個：[docs/語言包.md](docs/語言包.md)。

Books in English, French and Japanese; menus and translation in Traditional Chinese or English (switch at the top of Settings). French and Japanese have only been tried on a few sentences. Other languages can be added with [language packs](docs/語言包.md).

## 要不要模型

不下載模型也能用。改寫與翻譯需要模型，可以用這台電腦的顯示卡跑，也可以接外部 API，兩種選一種就好。

| 功能 | 都沒有 | 有模型或外部 API |
|---|:---:|:---:|
| 讀 EPUB 原文，書架、書籤、目錄、閱讀進度 | ✓ | ✓ |
| Calibre 書庫、自己放 EPUB 的資料夾，或直接把 EPUB 拖進書架 | ✓ | ✓ |
| 點單字查詞典（音標、中文解釋）、唸出來 | ✓ | ✓ |
| 單詞本、複習 | ✓ | ✓ |
| 書架上標原文大概是哪一級 | ✓ | ✓ |
| 字型、排版、手機與平板連線閱讀 | ✓ | ✓ |
| 把內文改寫成 A2／B1／B2／C1 | － | ✓ |
| 中文翻譯、原文與改寫或中文左右對照 | － | ✓ |
| 單字在這一句裡的意思、整句翻譯 | － | ✓ |
| 另存成改寫版或中英對照的 EPUB | － | ✓ |

已經做好的改寫和翻譯存在電腦裡，之後沒有模型也看得到。

| | 這台電腦的模型 | 外部 API |
|---|---|---|
| 要準備什麼 | 下載模型與 llama.cpp（小程式裡可以直接下載），要有足夠記憶體的顯示卡 | 自己申請金鑰，在〔設定〕的「模型」新增 |
| 費用 | 不用錢 | 照用量付給那一家，可以設每個月的上限 |
| 書的內文 | 不會離開這台電腦 | 正在讀的段落、查的字和句子會送給那一家 |
| 整本先做好 | 閒著時自動做 | 選了哪一本才做 |

**In short:** reading, the library, dictionary look-ups, the word list and reviews work without any model. Rewriting, Chinese translation, side-by-side view, in-sentence word meanings and exporting a rewritten EPUB need either a local model or an external API (OpenAI-compatible, billed by the provider; the text you are reading is sent to them).

用到的第三方資料與套件見 [THIRD_PARTY.md](THIRD_PARTY.md)。

## model-test/

挑模型用的一次性測試：下載 llama.cpp（Vulkan）與三個候選模型（Gemma 4 12B QAT、Qwen3.5-9B、Ministral 3 8B），把兩段公版小說各改寫成 A2／B1／B2，記錄改寫結果、速度、顯示卡記憶體，存成 `results_<時間>.json`。

把 `model-test` 裡的三個檔案放進同一個資料夾（要有約 17 GB 空間），雙擊 `run.bat`。

測試文字來自 Project Gutenberg（公有領域）。
