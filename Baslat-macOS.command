#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ -f "run.py" ]; then
  TARGET="run.py"
elif [ -f "suser-unlock.pyz" ]; then
  TARGET="suser-unlock.pyz"
else
  echo "Hata: run.py veya suser-unlock.pyz bulunamadi." >&2
  exit 1
fi

PY_BIN=""
for candidate in \
  "$(command -v python3 || true)" \
  "/opt/homebrew/bin/python3" \
  "/usr/local/bin/python3" \
  "/Library/Frameworks/Python.framework/Versions/Current/bin/python3"; do
  if [ -n "${candidate}" ] && [ -x "${candidate}" ]; then
    if "${candidate}" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
      PY_BIN="${candidate}"
      break
    fi
  fi
done

if [ -z "${PY_BIN}" ]; then
  echo "Python 3.10+ bulunamadi. Homebrew ('brew install python') veya python.org ile kurun."
  read -r -p "Kapatmak icin Enter'a basin..." _
  exit 1
fi

exec "${PY_BIN}" "${TARGET}" ui
