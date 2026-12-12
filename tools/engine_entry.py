"""冻结版引擎入口：lynx-engine <port>，和 python -m skillmanager.api <port> 等价。由 tools/build_engine.sh 打包。"""
import sys

from skillmanager.api import serve

if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
