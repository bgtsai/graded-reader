[切換中文](README.zh-TW.md)

# graded-reader

Rewrites English novels at a level you can read (CEFR A2, B1, B2 or C1), side by side with the original or a translation, with click-to-look-up words. Chinese, French and Japanese books also work (still being tried out).

Windows 10 or later, or a NAS (Docker). **[Download the latest version](https://github.com/bgtsai/graded-reader/releases/latest)**

![Left: rewritten at B1. Right: the original](docs/images/en_compare.png)

![Clicking a word shows what it means in this sentence](docs/images/en_card.png)

![The shelf: level of the original, reading progress, what is processed](docs/images/en_shelf.png)

The rewrites and word meanings in these screenshots are samples written in advance, not model output. The books are in the public domain.

## Install, update, remove

- **Install**: get `graded-reader-<version>.zip` from the [download page](https://github.com/bgtsai/graded-reader/releases/latest), unzip it into a folder and double-click `graded-reader.exe`. Your browser opens by itself, and an icon appears in the notification area. If Windows says it “protected your PC”, choose “More info”, then “Run anyway”: the program has no paid code-signing certificate.
- **Update**: on the shelf, open “Settings”, “About”, and press “Check”. It only connects when you press the button. You can also download the new version yourself: quit the program and unzip over the same folder, without deleting it first.
- **Remove**: right-click the icon, choose “Quit”, and delete the folder. Your shelf and word list are inside, so back them up first if you want to keep them. There is also a small folder at `%LOCALAPPDATA%\graded-reader` that you can delete.

## Do I need a model?

You can use it without one. Rewriting and translation need a model, either on this computer’s graphics card or through an external API. One of the two is enough.

| Feature | Neither | Model or external API |
|---|:---:|:---:|
| Read EPUBs, shelf, bookmarks, contents, reading progress | ✓ | ✓ |
| Calibre library, a folder of EPUBs, or drag an EPUB onto the shelf | ✓ | ✓ |
| Dictionary for English words (pronunciation, Chinese definitions), read aloud | ✓ | ✓ |
| Word list, reviews, importing your own word lists | ✓ | ✓ |
| Saving sentences and rereading them after a few days | ✓ | ✓ |
| Exporting words, sentences and bookmarks as a web page, CSV, Markdown or Anki cards | ✓ | ✓ |
| Estimated level of the original | ✓ | ✓ |
| Fonts, layout, light and dark, reading on a phone or tablet | ✓ | ✓ |
| For the whole family: everyone has their own shelf, progress and word list | ✓ | ✓ |
| Rewrite the text at A2, B1, B2 or C1 | – | ✓ |
| Translation (at a level you choose); any two of original, rewrite and translation side by side | – | ✓ |
| Word practice: in books or translations in your own language, some words are swapped for English words of one level | – | ✓ |
| Name list: a name is translated the same way through the whole book, and you can change it | – | ✓ |
| What a word means in this sentence, whole-sentence translation, why a sentence is hard | – | ✓ |
| Review stories: today’s words written into a short story | – | ✓ |
| Save as a rewritten or bilingual EPUB | – | ✓ |

Finished rewrites and translations stay on your computer, so you can still read them later without a model.

| | Model on this computer | External API |
|---|---|---|
| What you need | Download the model (7.0 GB) and llama.cpp inside the program; about 8.4 GB of free graphics memory | Your own key, added under “Settings”, “Model” |
| Cost | Free | You pay the provider for what you use; a monthly limit can be set |
| Text of the book | Never leaves this computer | The paragraphs you are reading and the words and sentences you look up are sent to the provider |
| Preparing a whole book | Automatic when idle | Only for books you choose |

### The model on this computer

The program downloads Google’s Gemma 4 12B (QAT, Q4_0) and runs it with the Vulkan build of llama.cpp. If there is not enough graphics memory, it does not load the model, and tells you how much is missing and which program uses the most. If memory runs out later, it closes the model by itself. On a GTX 1080 Ti (11 GB) it wrote about 33 tokens per second. You can also use your own GGUF model.

### What an external API costs

OpenAI-compatible APIs can be used. The example is *Harry Potter and the Philosopher’s Stone* (76,944 words), rewritten at one level and translated into Chinese: about 377,000 input and 277,000 output tokens. Prices are the standard rates on each provider’s site on 2026-12-25, in US dollars.

| Company | Model | Per million tokens (input / output) | One book, about |
|---|---|---:|---:|
| Anthropic | Claude Haiku 5.5 | 0.10 / 0.50 | 0.18–0.24 |
| Anthropic | Claude Sonnet 5.6 | 2 / 10 | 3.5–4.8 |
| Anthropic | Claude Opus 5.6 | 4 / 20 | 7.0–9.5 |
| OpenAI | GPT-6 Luna | 0.10 / 0.50 | 0.18–0.24 |
| OpenAI | GPT-6.1 Terra | 1 / 5 | 1.8–2.4 |
| OpenAI | GPT-6.2 Sol | 2 / 10 | 3.5–4.8 |
| OpenAI | GPT-6.3 Astra | 8 / 40 | 14–19 |
| Google | Gemini 3.1 Flash-Lite | 0.25 / 1.50 | 0.51–0.69 |
| Google | Gemini 3.8 Flash (until the end of 2026) | 0.75 / 3.75 | 1.3–1.8 |
| Google | Gemini 3.8 Flash (from 2027) | 1.50 / 7.50 | 2.6–3.6 |
| Google | Gemini 4 Carbon | 4 / 20 | 7.0–9.5 |

- These are rough estimates from the word count; the higher number adds 35%. Models that think first also bill the thinking as output, so they can cost more. Once you have used an API, “Settings”, “Model” estimates from your own usage.
- These models have not been tried one by one.
- Which online model is the local Gemma 4 12B closest to? A rough estimate is somewhere between Gemini 2.5 Flash-Lite and 2.5 Flash, based on the overall scores at [Artificial Analysis](https://artificialanalysis.ai/models/gemma-4-12b-non-reasoning) (without thinking, Gemma scores 13 and those two score 7 and 14). That measures general ability, not how well it rewrites novels, and the compressed version may be slightly weaker.

## Data and privacy

- The shelf, word list, rewrites and settings are in `data` inside the program’s folder, and models are in `models`. “Settings”, “Data” can move them.
- **Backup**: quit the program and copy the `data` folder.
- With the model on this computer, the text of your books never leaves it. With an external API, the paragraphs you are reading and the words and sentences you look up are sent to the provider.
- API keys are encrypted by Windows and can only be read by your account on this computer. On a NAS they are encrypted with the key in `data/key`, which is part of a backup, so keep backups safe.

## Phones and tablets

Press “Devices” on the shelf and scan the QR code with a phone or tablet on the same Wi-Fi. If Windows asks, choose “Allow” (private networks).

Old iPads work too: before iOS 16.4, a version of the pages written for older browsers is used automatically. It was tested with an old WebKit equivalent to iOS 15.3.

## For the whole family

Add people under “Devices”. Everyone has their own shelf, reading position, word list, reviews and settings; book files and finished rewrites and translations are shared. An external API is only for the administrator unless they open it to others, which needs a monthly limit per person.

## On a NAS

The books live on a host that is always on, and everyone uses the same copy. Use [docker/compose.yaml](docker/compose.yaml):

1. Change the folders on the left of each colon to folders on your NAS and start the container.
2. Open `http://<address of the NAS>:43217` in a browser and enter the pairing code from the container’s log. The first person to pair is the administrator.
3. Most NASes are too slow for the model. Open graded-reader on a PC with a graphics card and choose “Use a host” under “Settings”, “Data”; it helps while it is on.

The shelf, word list and rewrites from a PC can be moved to a host that is still empty. Nothing is removed from either side.

## Languages

Each language is one pack. Included:

| Language | Read books in it | Menus and translation |
|---|:---:|:---:|
| English | ✓ | ✓ |
| Traditional Chinese | trial | ✓ |
| French | trial | trial |
| Japanese | trial | trial |

The French and Japanese packs and the English menus were written by AI and have not been checked by native speakers. For other languages, install a pack someone else made or ask your AI to make one: [docs/語言包.md](docs/語言包.md).

## Known limits

- French and Japanese rewriting has only been tried on a few sentences with one model. Rewriting Chinese books, translating into French and Japanese, and word practice have not been tried with a real model yet.
- The NAS version has only been tested with Docker on Linux, not on an actual NAS.
- The name list has only been tested with a simulated model, so it is not yet known how reliably a real model reports names.
- “Why it’s hard” has only been tested with a fake model.
- The dictionary is English to Chinese only. Levels of the original are estimates; a language pack you install has to bring its own word list.
- Books with DRM cannot be opened.
- Menus are not mirrored for right-to-left languages.

## Font sources and licenses

The fonts are in `web/fonts/`, all converted to woff2.

| Font | Authors | Source and version | License | What we changed | Full license |
|---|---|---|---|---|---|
| LXGW WenKai TC | LXGW | [lxgw/LxgwWenkaiTC](https://github.com/lxgw/LxgwWenkaiTC/tree/d9836df812f20b41c40942bf42ded8657e93a517) `d9836df` | OFL-1.1 | Format only, no glyphs removed | [LXGWWenKaiTC.txt](licenses/LXGWWenKaiTC.txt) |
| Source Serif 4 | Adobe | [adobe-fonts/source-serif](https://github.com/adobe-fonts/source-serif/tree/2823e993c53fca27c5c8749f529b56a5a7c77b6b) `2823e99` | OFL-1.1 | Format only, no glyphs removed | [SourceSerif4.txt](licenses/SourceSerif4.txt) |
| TeX Gyre Schola | B. Jackowski, J. M. Nowacki (GUST) | [GUST e-foundry](https://www.gust.org.pl/projects/e-foundry/tex-gyre/schola) 2.005 | GUST Font License | Format only, no glyphs removed | [TeXGyreSchola.txt](licenses/TeXGyreSchola.txt) |
| JetBrains Maple Mono | JetBrains, Maple Mono, Space Time | [SpaceTimee/Fusion-JetBrainsMapleMono](https://github.com/SpaceTimee/Fusion-JetBrainsMapleMono/releases/tag/1.2304.79) 1.2304.79 (NR-NL-HT) | OFL-1.1 | Format; italics keep Latin glyphs only | [JetBrainsMapleMono.txt](licenses/JetBrainsMapleMono.txt) |

## Other credits and licenses

This program is under the [MIT](LICENSE) license.

- **Dictionary**: [ECDICT](https://github.com/skywind3000/ECDICT), [CMUdict](https://github.com/cmusphinx/cmudict)
- **Words by level**: [CEFR-J Wordlist 1.5](https://github.com/openlanguageprofiles/olp-en-cefrj) (Yukio Tono, Tokyo University of Foreign Studies), [Octanove Vocabulary Profile 1.0](https://github.com/openlanguageprofiles/olp-en-cefrj) (Octanove Labs, CC BY-SA 4.0)
- **Simplified and Traditional Chinese**: [OpenCC](https://github.com/BYVoid/OpenCC), [opencc-js](https://github.com/nk2028/opencc-js)
- **Reader**: [calibre-web-foliate-mod](https://github.com/bgtsai/calibre-web-foliate-mod), [foliate-js](https://github.com/johnfactotum/foliate-js), [zip.js](https://github.com/gildas-lormeau/zip.js), [fflate](https://github.com/101arrowz/fflate), [PDF.js](https://github.com/mozilla/pdf.js)
- **Icons and flags**: [Feather](https://github.com/feathericons/feather), [Lucide](https://github.com/lucide-icons/lucide), [flag-icons](https://github.com/lipis/flag-icons)
- **Program**: [Python](https://www.python.org/), [Pillow](https://github.com/python-pillow/Pillow), [certifi](https://github.com/certifi/python-certifi), [segno](https://github.com/heuer/segno), [Tcl/Tk](https://www.tcl-lang.org/), [PyInstaller](https://pyinstaller.org/)

The license and use of each item are in [THIRD_PARTY.md](THIRD_PARTY.md). llama.cpp (MIT) and the model are not in the download; you download them inside the program. Books used for tests and screenshots come from [Project Gutenberg](https://www.gutenberg.org/).

## For developers

- Structure, building and tests: [CLAUDE.md](CLAUDE.md) (Chinese)
- Interface rules: [docs/設計系統.md](docs/設計系統.md) (Chinese)
- `model-test/`: the one-off test used to choose a model. Put its three files in one folder (about 17 GB of space) and double-click `run.bat`. It downloads llama.cpp and three candidate models, rewrites two public-domain passages at three levels, and records the results, speed and graphics memory.
