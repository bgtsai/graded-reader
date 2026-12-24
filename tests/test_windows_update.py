"""打包好的 exe 自動更新：真的 exe、真的簽章，從按〔檢查更新〕到換好、換回舊版。github.com 暫時指到這台電腦上假的網站（改 hosts、裝一張自己的根憑證）。
python tests/test_windows_update.py build ＝先包一份「下一版」（99.0.0，多一段資料庫升級）到 ../later/out
python tests/test_windows_update.py <graded-reader 資料夾> <下一版的資料夾> <假的 llama-server 的資料夾> [--shots 資料夾]
只在 Actions 的 Windows 上跑：會改系統的 hosts 與憑證。私鑰在 RELEASE_SIGNING_KEY，沒有就不跑（別人的 fork）。"""
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "build")]
NEXT = "99.0.0"


def build():
    later = ROOT.parent / "later"
    shutil.copytree(ROOT, later, ignore=shutil.ignore_patterns(".git", "out", "fake", "shots"))
    (later / "build/out").mkdir(parents=True)
    shutil.copy(ROOT / "build/out/dict.db", later / "build/out")
    from graded_reader import __version__

    def edit(name, a, b):
        p = later / "graded_reader" / name
        s = p.read_text(encoding="utf-8")
        assert s.count(a) == 1, (name, a)
        p.write_text(s.replace(a, b), encoding="utf-8")
    edit("__init__.py", f'"{__version__}"', f'"{NEXT}"')
    edit("db.py", "\nSETTING_MIGRATIONS = [", "\nMIGRATIONS.append('CREATE TABLE later(x)')\nSETTING_MIGRATIONS = [")
    edit("server.py", "        self.words = Words(", "        if (resource_dir() / 'broken').exists():\n            raise RuntimeError('壞掉了')\n        self.words = Words(")
    subprocess.run([sys.executable, "build/pack.py", "out"], cwd=later, check=True)


def certificates(folder):
    """自己的根憑證，和它簽的 github.com。"""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    now = datetime.datetime.now(datetime.timezone.utc)

    def one(name, issuer, sign, ca):
        key = ec.generate_private_key(ec.SECP256R1())
        who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
        b = (x509.CertificateBuilder().subject_name(who).issuer_name(issuer or who).public_key(key.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2)).add_extension(x509.BasicConstraints(ca=ca, path_length=None), True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False).add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key((sign or key).public_key()), False)
             .add_extension(x509.KeyUsage(not ca, False, False, False, False, ca, ca, False, False), True))
        if not ca:
            b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False).add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), False)
        return key, b.sign(sign or key, hashes.SHA256()), who
    root_key, root, who = one("graded-reader test", None, None, True)
    key, cert, _ = one("github.com", who, root_key, False)
    pem = serialization.Encoding.PEM
    (folder / "root.cer").write_bytes(root.public_bytes(pem))
    (folder / "site.pem").write_bytes(cert.public_bytes(pem) + key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def main(now, later, fake, tmp):
    import functools
    import http.server
    import json
    import sqlite3
    import ssl
    import threading

    import psutil

    import release
    from graded_reader import __version__, update
    from test_windows import Exe, check, shot, until

    class Site(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def translate_path(self, path):  # …/releases/latest/download/update.json 與 …/releases/download/v99.0.0/檔名，都在同一個資料夾
            return super().translate_path("/" + path.rsplit("/", 1)[-1])
    web = tmp / "site"
    web.mkdir()
    certificates(tmp)
    subprocess.run(["certutil", "-addstore", "-f", "Root", str(tmp / "root.cer")], check=True, stdout=subprocess.DEVNULL)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 443), functools.partial(Site, directory=str(web)))
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(tmp / "site.pem")
    server.socket = c.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    hosts = pathlib.Path(os.environ["SystemRoot"]) / "System32/drivers/etc/hosts"
    before = hosts.read_bytes()
    program = tmp / "程式 資料夾" / "graded-reader"
    shutil.copytree(now, program)
    (program / "我的筆記.txt").write_text("別動我", encoding="utf-8")
    data = program / "data"
    data.mkdir()
    os.environ.pop("GRADED_READER_DATA", None)
    (tmp / "ctl.json").write_text("{}")  # 假的 llama-server 要有這個檔才開得起來
    os.environ["FAKE_CTL"] = str(tmp / "ctl.json")
    (tmp / "open.cmd").write_text('@echo %1>>"%~dp0opened"\n', encoding="ascii")  # 路徑有中文，英文的 Windows 寫不進批次檔，由它自己找旁邊

    class Mine(Exe):
        """資料就在程式資料夾裡，跟使用者一樣。"""
        def __init__(self):
            self.data, self.info, self.port = data, data / "running.json", None
            self.proc = subprocess.Popen([str(program / "graded-reader.exe")], env={**os.environ, "LOCALAPPDATA": str(tmp / "local"), "BROWSER": (tmp / "open.cmd").as_posix() + " %s"}, cwd=tmp)

        def update(self):
            return self("GET", "/api/update")[1]
    alive = lambda: [p for p in psutil.process_iter() if p.name().lower() == "graded-reader.exe"]
    log = lambda: "".join(f.read_text(encoding="utf-8", errors="replace")[-1200:] for f in (program / "update/log.txt", data / "logs/graded-reader.log") if f.exists())

    def version():
        con = sqlite3.connect(data / "graded-reader.db")
        try:
            return con.execute("PRAGMA user_version").fetchone()[0]
        finally:
            con.close()

    def state(want, seconds=60):
        def look():
            try:
                x.port = json.loads(x.info.read_text(encoding="utf-8"))["port"]
                s = x.update()
                return s if s["state"] in want else None
            except (OSError, ValueError, KeyError):  # 正在重開
                return None
        return until(look, seconds)

    def publish(broken):
        mark = later / "_internal/broken"
        mark.write_text("x") if broken else mark.unlink(missing_ok=True)
        for f in web.iterdir():
            f.unlink()
        release.make(later, web, None, NEXT, "2099-01-01", {"zh-Hant": ["下一版"], "en": ["Next"]})
    try:
        hosts.write_bytes(before + b"\r\n127.0.0.1 github.com\r\n")
        x = Mine()
        check("資料在程式資料夾裡的開得起來", x.ready(), log())
        model = tmp / "模型.gguf"
        model.write_bytes(b"GGUF" + b"0" * 100)
        x("PUT", "/api/settings", {"native": "zh-Hant", "setup_done": True, "idle_quit_min": 0, "llama_path": str(fake), "model_path": str(model)})
        x("POST", "/api/engine/start", {})
        check("模型開著", until(lambda: x.state() == "ready", 30), x.engine())
        opened, was, port = len((tmp / "opened").read_text().split()), version(), x.port

        publish(broken=True)
        x("POST", "/api/update/check", {})
        s = state(("found", "error", "latest"))
        check("從 GitHub 的網址拿到清單、簽章對", s and s["state"] == "found" and s["new"]["version"] == NEXT and s["why"] == "", s)
        x("POST", "/api/update/start", {})
        x.proc.wait(120)
        s = state(("error", "idle"), 180)
        check("新版開不起來：換回舊版，講原因", s and s["state"] == "error" and "壞掉了" in s["message"] and s["version"] == __version__, (s, log()))
        check("用原本的埠接回來", x.port == port, (x.port, port))
        check("資料庫換回升級前的", version() == was, (version(), was))
        shot("update_back")

        publish(broken=False)
        x("POST", "/api/update/check", {})
        check("再檢查一次", state(("found",)), x.update())
        x("POST", "/api/update/start", {})
        s = until(lambda: (state(("idle",), 5) or {}).get("version") == NEXT, 180)
        check("換成新版", s, log())
        shot("update_done")
        check("新版用原本的埠", x.port == port, (x.port, port))
        check("資料庫升級了", version() == was + 1, version())
        check("設定跟著", x("GET", "/api/settings")[1]["values"]["idle_quit_min"] == 0)
        check("模型也接著載入", until(lambda: x.state() == "ready", 30), x.engine())
        check("別的檔案沒有動", (program / "我的筆記.txt").read_text(encoding="utf-8") == "別動我")
        check("說明檔是新的", NEXT in (program / "先看這裡.txt").read_text(encoding="utf-8-sig"))
        check("沒有另外開瀏覽器", len((tmp / "opened").read_text().split()) == opened)
        check("用過的檔案清掉了", until(lambda: {p.name for p in (program / "update").iterdir()} <= {"log.txt"}, 60), [p.name for p in (program / "update").iterdir()])
        check("只有一份在執行", len(alive()) == 1, alive())
        check("用的是我們的金鑰", (ROOT / "build/release_key.sha256").read_text().split()[0] == update.KEY)
    finally:
        hosts.write_bytes(before)
        for p in psutil.process_iter():
            if p.name().lower() in ("graded-reader.exe", "llama-server.exe"):
                p.kill()
        server.shutdown()


if __name__ == "__main__":
    if sys.argv[1] == "build":
        build()
    elif not os.environ.get("RELEASE_SIGNING_KEY"):
        print("沒有 RELEASE_SIGNING_KEY，跳過")
    else:
        import faulthandler
        import tempfile

        import test_windows
        faulthandler.dump_traceback_later(600, exit=True)
        where = pathlib.Path(tempfile.mkdtemp(prefix="gr 更新 "))
        try:
            main(*(pathlib.Path(a).resolve() for a in sys.argv[1:4]), where)
        finally:
            shutil.rmtree(where, ignore_errors=True)
        print("全部通過" if not test_windows.BAD else f"{len(test_windows.BAD)} 項沒過：{test_windows.BAD}")
        sys.exit(bool(test_windows.BAD))
