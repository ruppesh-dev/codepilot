#!/usr/bin/env bash
# Single-port app: build UI, FastAPI serves API + UI on PORT (default 8000).
#
#   ./start.sh
#   ./stop.sh
#
# Invite emails use PUBLIC_BASE_URL from backend/.env (must be http://<host>:PORT — not :5173).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$ROOT/logs"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VENV="$BACKEND/.venv"
mkdir -p "$LOG_DIR"

# Ignore legacy args (dev/prod) — there is only one mode.
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "Usage: ./start.sh"; exit 0
fi

# Prefer Node 20 from nvm if the system node is older than Vite requires.
if [[ -d "$HOME/.nvm/versions/node" ]]; then
  NODE20="$(ls -d "$HOME"/.nvm/versions/node/v20* 2>/dev/null | tail -1 || true)"
  [[ -n "$NODE20" ]] && export PATH="$NODE20/bin:$PATH"
fi
command -v node >/dev/null || { echo "✗ Node.js is not installed"; exit 1; }
command -v python3 >/dev/null || { echo "✗ Python 3 is not installed"; exit 1; }

for pid_file in "$LOG_DIR/backend.pid" "$LOG_DIR/frontend.pid"; do
  if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
    echo "✗ Already running (PID $(cat "$pid_file")). Run ./stop.sh first."; exit 1
  fi
  rm -f "$pid_file"
done

# ---- Backend: venv + deps + .env ---------------------------------------------
if [[ ! -x "$VENV/bin/python" ]]; then
  echo "→ Creating Python virtualenv…"
  if command -v uv >/dev/null; then uv venv "$VENV" -q --python 3.12; else python3 -m venv "$VENV"; fi
fi
if ! "$VENV/bin/python" -c "import fastapi, sqlalchemy, openai, openpyxl, msal" 2>/dev/null; then
  echo "→ Installing backend dependencies…"
  if command -v uv >/dev/null; then uv pip install -q --python "$VENV/bin/python" -r "$BACKEND/requirements.txt"
  else "$VENV/bin/pip" install -q -r "$BACKEND/requirements.txt"; fi
fi
if [[ ! -f "$BACKEND/.env" ]]; then
  echo "→ No backend/.env found; creating one from .env.example with generated secrets."
  sed -e "s/^JWT_SECRET=.*/JWT_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(32))')/" \
      -e "s/^APP_ENCRYPTION_KEY=.*/APP_ENCRYPTION_KEY=$(python3 -c 'import secrets;print(secrets.token_hex(32))')/" \
      -e "s|^AZURE_OPENAI_ENDPOINT=.*|AZURE_OPENAI_ENDPOINT=|" \
      "$BACKEND/.env.example" > "$BACKEND/.env"
fi

PORT="$(grep -E '^PORT=' "$BACKEND/.env" | tail -1 | cut -d= -f2 | tr -d '[:space:]"' || true)"
export PORT="${PORT:-8000}"

# Invite links always match this single port (fix any old :5173 value).
if grep -qE '^PUBLIC_BASE_URL=.*:5173' "$BACKEND/.env" 2>/dev/null; then
  sed -i -E "s|^PUBLIC_BASE_URL=.*|PUBLIC_BASE_URL=http://localhost:${PORT}|" "$BACKEND/.env"
fi

# ---- Frontend deps + build ---------------------------------------------------
if [[ ! -d "$FRONTEND/node_modules" ]]; then
  echo "→ Installing frontend dependencies…"
  (cd "$FRONTEND" && npm install --no-fund --no-audit)
fi

echo "→ Building frontend…"
(cd "$FRONTEND" && npm run build --silent)

# ---- Start (one process, one port) -------------------------------------------
cd "$BACKEND"
nohup "$VENV/bin/uvicorn" main:app --host 0.0.0.0 --port "$PORT" > "$LOG_DIR/backend.out" 2>&1 &
echo $! > "$LOG_DIR/backend.pid"

echo "→ Starting on port ${PORT}…"
for _ in $(seq 1 60); do
  if curl -fs "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    echo "✓ App: http://localhost:${PORT}"
    echo "  Invite links in mail: http://localhost:${PORT}/?invite=…"
    echo "  Open that URL in a browser on this VM (incognito / remote desktop)."
    echo "  Stop: ./stop.sh"
    exit 0
  fi
  if ! kill -0 "$(cat "$LOG_DIR/backend.pid")" 2>/dev/null; then
    echo "✗ Failed to start. Last output:"; tail -20 "$LOG_DIR/backend.out"; rm -f "$LOG_DIR/backend.pid"; exit 1
  fi
  sleep 0.5
done
echo "✗ No response after 30s. Last output (use ./stop.sh):"
tail -20 "$LOG_DIR/backend.out"
exit 1
