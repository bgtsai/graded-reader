# graded-reader

用本地模型把英文小說改寫成指定程度（CEFR A2／B1／B2／C1）的英文，可與原文對照、點字查詞。開發中。

Rewrite English novels into easier English (CEFR A2–C1) with a local model, side by side with the original. Work in progress.

## 執行

Windows 10 以上。目前還沒有正式發布；[Actions](https://github.com/bgtsai/graded-reader/actions/workflows/build.yml) 每次打包的 `graded-reader-windows` 可以試用（要登入 GitHub），解壓縮後雙擊 `graded-reader.exe`。

Windows 10 or later. No release yet; the `graded-reader-windows` artifact of each [Actions](https://github.com/bgtsai/graded-reader/actions/workflows/build.yml) run can be tried out (GitHub sign-in required).

用到的第三方資料與套件見 [THIRD_PARTY.md](THIRD_PARTY.md)。

## model-test/

挑模型用的一次性測試：下載 llama.cpp（Vulkan）與三個候選模型（Gemma 4 12B QAT、Qwen3.5-9B、Ministral 3 8B），把兩段公版小說各改寫成 A2／B1／B2，記錄改寫結果、速度、顯示卡記憶體，存成 `results_<時間>.json`。

把 `model-test` 裡的三個檔案放進同一個資料夾（要有約 17 GB 空間），雙擊 `run.bat`。

測試文字來自 Project Gutenberg（公有領域）。
