#!/data/data/com.termux/files/usr/bin/bash
set -e
cd "$(dirname "$0")"
if ! command -v python >/dev/null 2>&1; then
  echo "Pasang Python dahulu: pkg update && pkg install python"
  exit 1
fi
if [ ! -f pyodide/pyodide.js ]; then
  echo "Menyiapkan Pyodide (perlu internet, unduhan awal cukup besar)..."
  python download_pyodide.py
fi
python server.py
