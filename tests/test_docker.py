"""真的容器：python3 tests/test_docker.py <映像檔> [小模型.gguf]。模型一次要讀得下 4 千字以上（SmolLM2-135M 可以）。給了模型就真的載入（用處理器）。只在有 Docker 的地方跑（Actions）。"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

import fixtures as fx
from test_lan import ask
from test_nas import code_in
from test_position import BAD, check

NAME, PORT = "gr-test", 43555


def docker(*a, ok=True):
    r = subprocess.run(["docker", *a], capture_output=True, text=True, encoding="utf-8")
    if ok and r.returncode:
        raise SystemExit(f"docker {' '.join(a)}\n{r.stdout}{r.stderr}")
    return (r.stdout + r.stderr).strip()


def go(token, method, path, body=None, host=f"192.168.1.20:{PORT}"):
    s, d, h = ask("127.0.0.1", PORT, method, path, body, cookie=token, headers={"Host": host})
    try:
        return s, json.loads(d), h
    except ValueError:
        return s, d, h


def up():
    end = time.time() + 40
    while time.time() < end:
        try:
            if go("", "GET", "/pair")[0] == 200:
                return True
        except OSError:
            pass
        time.sleep(0.3)
    return False


def main(tmp, image, gguf=None):
    (tmp / "books/小說").mkdir(parents=True)
    fx.library(tmp / "cal")
    fx.epub(tmp / "books/小說/b.epub", title="Loose Book")
    for name in ("data", "backups", "models"):
        (tmp / name).mkdir()
        (tmp / name).chmod(0o777)
    docker("rm", "-f", NAME, ok=False)
    docker("run", "-d", "--name", NAME, "-p", f"{PORT}:43217", "-e", "TZ=Asia/Taipei", "--user", "1026:100", "-v", f"{tmp}/data:/data", "-v", f"{tmp}/books:/books:ro", "-v", f"{tmp}/cal:/calibre:ro", "-v", f"{tmp}/backups:/data/backups", "-v", f"{tmp}/models:/models", image)
    try:
        check("開得起來（不是 root 也可以）", up(), docker("logs", NAME)[-1500:])
        code = code_in(docker("logs", NAME))
        s, _, h = go("", "POST", "/api/pair", {"code": code})
        boss = h.get("Set-Cookie", "").split(";")[0].partition("=")[2]
        check("紀錄裡的配對碼可以用，對外的埠跟裡面不一樣也行", s == 200 and boss, (s, code))
        check("網址是外面看到的", go(boss, "GET", "/api/lan")[1]["urls"] == [f"http://192.168.1.20:{PORT}/"])
        check("掛進去的書找得到", (lambda d: (d["found"], d["folders"]) == (["/calibre"], ["/books", "/books/小說"]))(go(boss, "GET", "/api/calibre/libraries")[1]), go(boss, "GET", "/api/calibre/libraries")[1])
        s, d, _ = go(boss, "PUT", "/api/settings", {"library_path": "/calibre", "folder_path": "/books/小說", "setup_done": True})
        end, n = time.time() + 15, 0
        while time.time() < end and n < 3:   # 一般的資料夾在背景看
            n = len(go(boss, "GET", "/api/calibre/books")[1].get("books", []))
            time.sleep(0.3)
        check("唯讀掛進去的書庫也讀得到", n >= 3, n)
        s, d, _ = go(boss, "GET", "/api/status")
        check("詞典、頁面都在", s == 200 and d["dictionary"] and go(boss, "GET", "/")[0] == 200 and go(boss, "GET", "/web/vendor/reader.js")[0] == 200 and go(boss, "GET", "/old/web/vendor/reader.js")[0] == 200, d)
        s, d, _ = go(boss, "POST", "/api/shelf", {"calibre_id": 1})
        check("加進書架", s == 200, d)
        check("備份可以放到另一顆硬碟", docker("exec", NAME, "python", "-c", "import pathlib; from graded_reader import db; db.copy_db(__import__('sqlite3').connect('/data/graded-reader.db'), pathlib.Path('/data/backups/t.db'))") == "" and (tmp / "backups/t.db").stat().st_size > 0)
        check("時區照設定的", docker("exec", NAME, "python", "-c", "import time; print(time.strftime('%z'))") == "+0800")
        d = go(boss, "GET", "/api/download")[1]
        check("模型：放在掛進去的資料夾、要下載的只有模型檔、llama.cpp 打得開", d["folder"] == "/models" and d["missing"] == ["model"] and d["files"] == [] and d["cards"] == [] and "version" in docker("exec", NAME, "/opt/llama/llama-server", "--version"), d)
        if gguf:
            shutil.copy(gguf, tmp / "models/small.gguf")
            check("自己放進去的模型馬上看得到", go(boss, "GET", "/api/download")[1]["files"][0]["path"] == "/models/small.gguf")
            go(boss, "PUT", "/api/settings", {"model_path": "/models/small.gguf"})
            go(boss, "POST", "/api/engine/start", {})
            end, e = time.time() + 120, {}
            while time.time() < end and e.get("state") not in ("ready", "error"):
                time.sleep(0.5)
                e = go(boss, "POST", "/api/engine/start", {})[1] if not e else go(boss, "PUT", "/api/rewrite/plan", {"client": "x", "level": "B1", "paras": [], "pages": [[]]})[1]["engine"]
            check("真的載得起來（用處理器）", e.get("state") == "ready", e)
        t = time.time()
        docker("stop", "-t", "10", NAME)
        took = time.time() - t
        log = docker("logs", NAME)
        check("停得乾淨：自己結束，不是等到被砍掉", took < 9 and docker("inspect", "-f", "{{.State.ExitCode}}", NAME) == "0" and "Traceback" not in log, (round(took, 1), log[-800:]))
        docker("start", NAME)
        check("重開之後資料、配對都還在", up() and go(boss, "GET", "/api/settings")[1]["values"]["library_path"] == "/calibre")
        time.sleep(2)
        check("健康檢查的指令沒錯", docker("exec", NAME, "python", "-c", "import urllib.request as u; print(u.urlopen('http://127.0.0.1:43217/pair', timeout=8).status)") == "200")
    finally:
        docker("rm", "-f", NAME, ok=False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        main(pathlib.Path(t), *sys.argv[1:3])
    print(f"{len(BAD)} 項沒過" if BAD else "全部通過")
    sys.exit(bool(BAD))
