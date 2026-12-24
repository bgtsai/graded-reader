"""打包後 exe 的進入點。"""
import sys

if sys.argv[1:2] == ["--replace"]:  # 更新時換檔的那一份：先走這裡，不碰程式的其他部分
    from graded_reader.swap import run
    sys.exit(run(sys.argv[2]))

from graded_reader.__main__ import start  # noqa: E402

start()
