# graded-reader

本機英文小說改寫閱讀器（Windows、Python 小程式＋瀏覽器介面＋llama.cpp）。
完整規格與進度放在擁有者的私人知識庫 handoff 分支（ai-reader），不搬進這個公開 repo。

- `ui/`：設計系統，規則見 `docs/設計系統.md`。畫任何畫面先用它。
- `model-test/`：挑模型用的測試；改寫提示詞以 `model_test.ps1` 的 `$SystemTpl`、`$Levels` 為起點。
- `tests/`：`check_ui.py` 檢查設計系統。

書的內文、改寫紀錄、單詞本都只留在使用者電腦，不進 repo，測試只用公版書。
