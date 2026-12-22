"""開發用：python3 -m graded_reader [--port N] [--data 資料夾]。正式的啟動流程（小圖示、單一執行個體）在第 7 批。"""
import argparse
import pathlib

from . import __version__
from .paths import data_dir
from .server import App, make_server


def main():
    a = argparse.ArgumentParser(prog="graded-reader")
    a.add_argument("--port", type=int)
    a.add_argument("--data", type=pathlib.Path)
    args = a.parse_args()
    app = App(args.data or data_dir())
    app.engine.start()
    server = make_server(app, args.port)
    print(f"graded-reader {__version__}  http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()


if __name__ == "__main__":
    main()
