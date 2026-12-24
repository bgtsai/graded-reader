"""舊 iPad 的檢查：開伺服器、打開其他裝置，再叫 tests/old_webkit.js。準備工作寫在那支的開頭。
PLAYWRIGHT_CORE=<playwright-core 1.16 的資料夾> python3 tests/old_webkit.py [截圖資料夾]"""
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import fixtures as fx  # noqa: E402
from graded_reader import server as srv  # noqa: E402

if not (HERE.parent / "web-old").is_dir():
    sys.exit("還沒有 web-old，先跑 build/make_old.py")
with tempfile.TemporaryDirectory() as t:
    t = pathlib.Path(t)
    app = srv.App(t / "data")
    (t / "fake.gguf").write_bytes(b"GGUF")
    (t / "ctl.json").write_text('{"shrink": true, "delay": 0.005}')
    os.environ["FAKE_CTL"] = str(t / "ctl.json")
    app.settings.update({"model_path": str(t / "fake.gguf"), "llama_path": str(HERE / "fake_llama.py"), "setup_done": True, "dwell_ms": 0})
    path = fx.rich_epub(t / "a.epub", unique=True, short=True)
    with open(path, "rb") as f:
        book = app.books.add_file(f, os.path.getsize(path), "a.epub")["id"]
    path = fx.rich_epub(t / "cap.epub", unique=True, cap=True)
    with open(path, "rb") as f:
        cap = app.books.add_file(f, os.path.getsize(path), "cap.epub")["id"]
    for n in (book, cap):  # 測試的書很簡單，沒選過的話會直接看原文
        app.books.set_state(n, {"view": "rewrite"})
    (t / "lib").mkdir()  # 全部書籍：一般的資料夾
    fx.rich_epub(t / "lib" / "other.epub", unique=True)
    app.settings.update({"folder_path": str(t / "lib"), "shelf_lang": ""})
    app.start_engine()
    app.lan.set(True)
    shots = sys.argv[1] if len(sys.argv) > 1 else ""
    if shots:
        pathlib.Path(shots).mkdir(parents=True, exist_ok=True)
    try:
        code = subprocess.run(["node", str(HERE / "old_webkit.js"), app.lan.info()["urls"][0], app.lan.invite()["key"], str(book), str(cap), shots]).returncode
    finally:
        app.close()
sys.exit(code)
