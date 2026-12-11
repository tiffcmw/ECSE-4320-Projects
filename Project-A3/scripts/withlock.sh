#!/bin/bash
# Run a command while holding the machine-wide benchmark lock (shared with other work on this
# machine). Waits for the lock, releases it when the command ends or is interrupted.
#   scripts/withlock.sh <command> [args...]
LOCK=/tmp/ecse4320-bench.lock
if [ "${BENCH_LOCK_HELD:-0}" = 1 ]; then exec "$@"; fi
waited=0
until mkdir "$LOCK" 2>/dev/null; do
  [ $waited = 0 ] && echo "[lock] waiting for $LOCK" >&2
  waited=$((waited + 5)); sleep 5
  if [ $waited -ge ${LOCK_TIMEOUT:-3600} ]; then echo "[lock] gave up" >&2; exit 75; fi
done
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
trap 'exit 130' INT TERM
BENCH_LOCK_HELD=1 "$@"
