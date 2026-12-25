#!/usr/bin/env bash
set -u
cd "$(dirname "$0")/.."
mkdir -p logs
exec 9>.summary_backfill.lock
flock -n 9 || { echo "$(date -Is) backfill already running"; exit 75; }
STATE_FILE="${BACKFILL_STATE_FILE:-.summary_backfill.state}"
START_DATE="${BACKFILL_START_DATE:-2026-01-01}"
END_DATE="${BACKFILL_END_DATE:-$(date -d 'today' +%F)}"
BATCH_DAYS="${BACKFILL_BATCH_DAYS:-3}"
if [[ -f "$STATE_FILE" ]]; then START_DATE=$(cat "$STATE_FILE"); fi
while [[ "$START_DATE" < "$END_DATE" ]]; do
  BATCH_END=$(date -d "$START_DATE + $BATCH_DAYS days" +%F)
  [[ "$BATCH_END" > "$END_DATE" ]] && BATCH_END="$END_DATE"
  echo "$(date -Is) backfill $START_DATE -> $BATCH_END" | tee -a logs/summary_backfill.log
  .venv/bin/python -u scripts/run_recent.py --background --start-date "$START_DATE" --end-date "$BATCH_END" >> logs/summary_backfill.log 2>&1
  status=$?
  if (( status != 0 )); then echo "$(date -Is) failed status=$status, cursor stays $START_DATE" | tee -a logs/summary_backfill.log; exit $status; fi
  printf '%s' "$BATCH_END" > "$STATE_FILE"
  START_DATE="$BATCH_END"
done
echo "$(date -Is) backfill complete" | tee -a logs/summary_backfill.log
