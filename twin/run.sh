#!/usr/bin/env bash
# Local one-command start (no Docker): creates the Python venv, builds the web portal once and starts
# the twin on http://localhost:8000.   Usage: ./run.sh [--dev]   (--dev also starts Vite with hot reload on :5173)
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
command -v $PY >/dev/null || { echo "Python 3.11+ not found. Ubuntu: sudo apt install python3 python3-venv python3-pip"; exit 1; }
if [ ! -x backend/.venv/bin/python ]; then
  echo "▶ creating Python environment (backend/.venv, first run only)"
  $PY -m venv backend/.venv || { echo "venv failed. Ubuntu: sudo apt install python3-venv"; exit 1; }
  backend/.venv/bin/pip install -q --upgrade pip
fi
# department data folder: /data/pushkaralu (or PDT_INBOX) if present, else the bundled pushkaralu_data folder
if [ -z "${PDT_INBOX:-}" ]; then
  if [ -d /data/pushkaralu ]; then export PDT_INBOX=/data/pushkaralu; else export PDT_INBOX="$(pwd)/pushkaralu_data"; fi
fi
echo "▶ data folder: $PDT_INBOX"
backend/.venv/bin/pip install -q -r backend/requirements.txt || { echo "pip failed - behind a proxy? export HTTPS_PROXY=http://proxy:port and run again"; exit 1; }
if [ ! -d frontend/node_modules ] && { [ "${1:-}" = "--dev" ] || [ ! -f frontend/dist/index.html ]; }; then
  echo "▶ installing web dependencies"
  (cd frontend && npm install --no-audit --no-fund)
fi
if [ "${1:-}" = "--dev" ]; then
  (cd frontend && npx vite --host) &
  trap 'kill 0' EXIT
  cd backend && exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
fi
if [ ! -f frontend/dist/index.html ]; then
  echo "▶ building web portal"
  (cd frontend && npm run build)
fi
echo "▶ starting Pushkaralu Digital Twin on http://localhost:8000  (first start builds the twin on the real map ≈1 min; login operator / pushkaralu123)"
cd backend && exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
