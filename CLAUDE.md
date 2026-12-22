# graded-reader

本機英文小說改寫閱讀器（Windows、Python 小程式＋瀏覽器介面＋llama.cpp）。
完整規格與進度放在擁有者的私人知識庫 handoff 分支（ai-reader），不搬進這個公開 repo。

## 結構
- `graded_reader/`：小程式，執行時只用標準函式庫＋Pillow。
  - `server.py`：伺服器與全部網址（`@route`）。只聽 127.0.0.1，`_guard()` 擋別的網站；新增網址不用另外處理安全。錯誤一律回 `{error, message}`，message 是可以直接顯示的中文。
  - `db.py`：改資料庫結構只能在 `MIGRATIONS` 後面加一段。
  - `settings.py`：所有設定的預設值與範圍（`SPEC`），新設定加在這裡。
  - `calibre.py`：書庫唯讀；`books.py`：書架、書檔、封面、每本書的狀態（`book_state`，位置與書籤都放這）。
  - `dictionary.py`：查字與分級排名 `rank()`。
- `build/make_dict.py`：產生 `build/out/dict.db`（不進 repo）。
- `ui/`：設計系統，規則見 `docs/設計系統.md`。畫任何畫面先用它。
- `model-test/`：挑模型用的測試；改寫提示詞以 `model_test.ps1` 的 `$SystemTpl`、`$Levels` 為起點。

## 開發
```
pip install -r requirements-dev.txt
git clone --depth 1 https://github.com/skywind3000/ECDICT ../src/ecdict
git clone --depth 1 https://github.com/cmusphinx/cmudict ../src/cmudict
python3 build/make_dict.py ../src/ecdict ../src/cmudict     # 約 12 秒
python3 -m graded_reader --data /tmp/gr                     # 開伺服器
```
測試：`tests/test_backend.py`（加 `--mutants` 跑反證）、`tests/test_browser_guard.py`（三種瀏覽器）、`tests/check_ui.py`（改過 `ui/` 才要跑）。
新的 Playwright 要先 `python3 -m playwright install firefox webkit`。

書的內文、改寫紀錄、單詞本都只留在使用者電腦，不進 repo，測試只用公版書。
