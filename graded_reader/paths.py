"""資料與程式檔放哪裡。使用者的東西全部在 data_dir()，程式資料夾可以整個換掉。"""
import os
import pathlib
import sys


def data_dir():
    env = os.environ.get("GRADED_READER_DATA")
    if env:
        return pathlib.Path(env)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return pathlib.Path(local) / "graded-reader"
    return pathlib.Path.home() / ".local" / "share" / "graded-reader"


def resource_dir():
    """打包後是 _internal，開發時是 repo 根目錄。"""
    return pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parents[1]))


def dict_path():
    env = os.environ.get("GRADED_READER_DICT")
    if env:
        return pathlib.Path(env)
    return resource_dir() / "build" / "out" / "dict.db"
