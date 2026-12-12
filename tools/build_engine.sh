#!/usr/bin/env bash
# 把 Python 引擎冻结成单文件 sidecar，随 app 一起分发：用户机器不需要装 Python。
# 产物：src-tauri/binaries/lynx-engine-<rust target triple>，由 src-tauri/tauri.release.conf.json 的 externalBin 打进安装包。
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
PY="$ROOT/.venv/bin/python"
"$PY" -m PyInstaller --version >/dev/null 2>&1 || "$PY" -m pip install -q pyinstaller
TRIPLE=$(rustc -vV | sed -n 's/^host: //p')
EXT=""
[[ "$TRIPLE" == *windows* ]] && EXT=".exe"
"$PY" -m PyInstaller --noconfirm --clean --onefile --name lynx-engine \
  --paths "$ROOT" --distpath "$ROOT/build/engine" --workpath "$ROOT/build/pyinstaller" --specpath "$ROOT/build" \
  "$ROOT/tools/engine_entry.py"
mkdir -p src-tauri/binaries
cp "build/engine/lynx-engine$EXT" "src-tauri/binaries/lynx-engine-$TRIPLE$EXT"
echo "sidecar: src-tauri/binaries/lynx-engine-$TRIPLE$EXT"
