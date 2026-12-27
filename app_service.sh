#!/usr/bin/env bash
# Mantiene la app web de job_agent_nuevo corriendo en 127.0.0.1:8000.
# Se invoca desde cron (cada minuto); si ya está viva no hace nada.
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1
mkdir -p logs
PIDFILE="$DIR/logs/app.pid"
LOG="$DIR/logs/app.log"

if [ -f "$PIDFILE" ]; then
    PID="$(cat "$PIDFILE" 2>/dev/null || true)"
    if [ -n "${PID:-}" ] && kill -0 "$PID" 2>/dev/null && grep -q "app.py" "/proc/$PID/cmdline" 2>/dev/null; then
        exit 0
    fi
fi

export PYTHONUNBUFFERED=1
setsid "$DIR/venv/bin/python" "$DIR/app.py" --host 0.0.0.0 --port 8000 >> "$LOG" 2>&1 < /dev/null &
echo $! > "$PIDFILE"
