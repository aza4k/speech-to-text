#!/usr/bin/env bash
# AI Protokol — root huquqisiz ishga tushirish (gunicorn + worker).
# Foydalanish: ./run.sh start|stop|restart|status|logs
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
RUN="$ROOT/data/run"; LOG="$ROOT/data/logs"
mkdir -p "$RUN" "$LOG"
set -a; source "$ROOT/.env"; set +a
PY="$ROOT/venv/bin/python"
BIND="${AIP_BIND:-127.0.0.1:18090}"

start() {
  if [ -f "$RUN/web.pid" ] && kill -0 "$(cat "$RUN/web.pid")" 2>/dev/null; then echo "web allaqachon ishlayapti"; else
    nohup "$ROOT/venv/bin/gunicorn" config.wsgi:application --chdir "$ROOT/backend" --bind "$BIND" \
      --workers 2 --threads 8 --worker-class gthread --timeout 300 --pid "$RUN/web.pid" \
      --access-logfile "$LOG/access.log" --error-logfile "$LOG/web.log" --capture-output >/dev/null 2>&1 &
    echo "web: $BIND"
  fi
  if [ -f "$RUN/worker.pid" ] && kill -0 "$(cat "$RUN/worker.pid")" 2>/dev/null; then echo "worker allaqachon ishlayapti"; else
    cd "$ROOT/backend"
    nohup "$PY" manage.py run_worker >> "$LOG/worker.log" 2>&1 &
    echo $! > "$RUN/worker.pid"
    cd "$ROOT"
    echo "worker ishga tushdi"
  fi
  if [ -f "$RUN/live.pid" ] && kill -0 "$(cat "$RUN/live.pid")" 2>/dev/null; then echo "live allaqachon ishlayapti"; else
    cd "$ROOT/backend"
    nohup "$PY" manage.py run_live >> "$LOG/live.log" 2>&1 &
    echo $! > "$RUN/live.pid"
    cd "$ROOT"
    echo "jonli rejim ishga tushdi"
  fi
}
stop() {
  for n in web worker live; do
    if [ -f "$RUN/$n.pid" ]; then kill "$(cat "$RUN/$n.pid")" 2>/dev/null && echo "$n to'xtatildi" || true; rm -f "$RUN/$n.pid"; fi
  done
}
status() {
  for n in web worker live; do
    if [ -f "$RUN/$n.pid" ] && kill -0 "$(cat "$RUN/$n.pid")" 2>/dev/null; then echo "$n: ishlayapti (pid $(cat "$RUN/$n.pid"))"; else echo "$n: to'xtagan"; fi
  done
}
case "${1:-}" in
  start) start ;; stop) stop ;; restart) stop; sleep 2; start ;; status) status ;;
  logs) tail -n 50 -f "$LOG/worker.log" "$LOG/live.log" "$LOG/web.log" ;;
  *) echo "Foydalanish: $0 start|stop|restart|status|logs"; exit 1 ;;
esac
