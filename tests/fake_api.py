"""假的外部 API（OpenAI 相容）。各家不一樣的地方用 .rules 開關，收到的請求記在 .log。只在測試裡用，不會連到外面。"""
import http.server
import json
import re
import ssl
import subprocess
import threading
import time

from fake_story import story

KEY = "sk-test-0123456789abcdef"


class Api:
    def __init__(self, tls_folder=None):
        api = self
        self.rules, self.log = {}, []

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, code, d, **headers):
                raw = json.dumps(d).encode()
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def refuse(self, code, text, kind=None, **headers):
                body = {"error": {"message": text, "type": "invalid_request_error", "code": kind}}
                self.send(code, [body] if api.rules.get("listed") else body, **headers)

            def do_GET(self):
                api.log.append({"get": self.path, "auth": self.headers.get("Authorization")})
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return self.refuse(401, "Incorrect API key provided: " + str(self.headers.get("Authorization"))[7:])
                return self.send(200, {"data": [{"id": "models/big-1"}, {"id": "small-1"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                r, system = api.rules, body["messages"][0]["content"]
                entry = {"path": self.path, "at": time.time(), "body": {k: v for k, v in body.items() if k != "messages"}, "user": body["messages"][-1]["content"], "status": 200}
                api.log.append(entry)

                def no(code, text, *a, **k):
                    entry["status"] = code
                    return self.refuse(code, text, *a, **k)
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return no(401, "Incorrect API key provided: " + str(self.headers.get("Authorization"))[7:])
                if self.path != "/v1/chat/completions" or body["model"] not in ("small-1", "big-1"):
                    return no(404, f"The model {body['model']} does not exist")
                if r.get("fail"):
                    n = r.get("times", 1e9)
                    if n > 0:
                        r["times"] = n - 1
                        code, text, *kind = r["fail"]
                        return no(code, text, *kind, **({"Retry_After": str(r["after"])} if "after" in r else {}))
                if r.get("new_limit") and "max_tokens" in body:
                    return no(400, "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.")
                if r.get("old_limit") and "max_completion_tokens" in body:
                    return no(400, "Unrecognized request argument supplied: max_completion_tokens")
                if r.get("fixed_temperature") and "temperature" in body:
                    return no(400, "Unsupported value: 'temperature' does not support 0.3 with this model. Only the default (1) value is supported.")
                if r.get("efforts") is not None and "reasoning_effort" in body and body["reasoning_effort"] not in r["efforts"]:
                    return no(400, f"Unsupported value: 'reasoning_effort' does not support '{body['reasoning_effort']}' with this model.")
                if r.get("no_usage") and "stream_options" in body:
                    return no(422, "stream_options: Extra inputs are not permitted")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                n = 0

                def out(d):
                    self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
                    self.wfile.flush()

                def say(text):
                    nonlocal n
                    for i in range(0, len(text), 9):
                        out({"choices": [{"index": 0, "delta": {"content": text[i:i + 9]}, "finish_reason": None}], "usage": None})
                        n += 1
                try:
                    self.wfile.write(b": PROCESSING\n\n")  # OpenRouter 會送這種註解行
                    out({"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}]})
                    limit = body.get("max_tokens") or body.get("max_completion_tokens")
                    if r.get("thinks", 0) > limit:
                        out({"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]})
                        out({"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": limit, "completion_tokens_details": {"reasoning_tokens": limit}}})
                        self.wfile.write(b"data: [DONE]\n\n")
                        entry["done"] = True
                        return
                    sents = re.findall(r"^\[(\d+)\] (.*)$", re.split("(?:Rewrite|Translate) these sentences:\n", entry["user"])[-1], re.M) if "these sentences" in entry["user"] else []
                    level = re.search(r"CEFR level (\w\w)", system)
                    if not sents:
                        time.sleep(r.get("ask_s", 0))
                        say(story(entry["user"], **r.get("story", {})) if "Words to use:\n" in entry["user"] else "這個意思" if "Give the meaning" in system else "這句的中文")
                    for k, (num, s) in enumerate(sents):
                        time.sleep(r.get("delay", 0))
                        if r.get("break_after") == k:
                            out({"error": {"code": 502, "message": "Provider disconnected"}, "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}]})
                            return
                        say(f"[{num}] {level[1] + '~' + s if level else f'第{num}句中文'}\n")
                    out({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                    if not r.get("no_usage"):
                        out({"choices": [], "usage": {"prompt_tokens": 100 + len(entry["user"]) // 4, "completion_tokens": n}})
                    self.wfile.write(b"data: [DONE]\n\n")
                    entry["done"] = True
                except OSError:
                    entry["cut"] = True
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *a: None
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        if tls_folder:
            crt, key = tls_folder / "t.crt", tls_folder / "t.key"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                            "-keyout", str(key), "-out", str(crt)], check=True, capture_output=True)
            c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            c.load_cert_chain(crt, key)
            self.server.socket = c.wrap_socket(self.server.socket, server_side=True)
            self.cert, self.url = crt, f"https://localhost:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def posts(self, **want):
        return [x for x in self.log if "path" in x and all(x.get(k) == v for k, v in want.items())]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
