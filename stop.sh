#!/usr/bin/env bash
# Stops the single-port app started by ./start.sh
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$ROOT/logs"
stopped=0

# Legacy vite pid (old dual-port mode) + current uvicorn
for name in backend frontend; do
  pid_file="$LOG_DIR/$name.pid"
  [[ -f "$pid_file" ]] || continue
  pid="$(cat "$pid_file")"
  if kill -0 "$pid" 2>/dev/null; then
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
    kill -KILL "$pid" 2>/dev/null || true
    echo "✓ Stopped $name (PID $pid)"
    stopped=1
  fi
  rm -f "$pid_file"
done

# Clear any leftover Vite on 5173 from older starts
if command -v fuser >/dev/null 2>&1; then
  if fuser 5173/tcp >/dev/null 2>&1; then
    fuser -k 5173/tcp >/dev/null 2>&1 || true
    echo "✓ Cleared leftover process on :5173"
    stopped=1
  fi
fi

[[ "$stopped" == 1 ]] || echo "Nothing was running."
