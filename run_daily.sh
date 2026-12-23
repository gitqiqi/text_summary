#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs
# 全批次锁，与逐会话进程内部锁分开，防止两个日常任务交错运行。
exec 9>.summary_daily.lock
if ! /usr/bin/flock -n 9; then
  echo "$(date -Is) SKIP summary daily task already running"
  exit 75
fi
export LOOKBACK_DAYS="${LOOKBACK_DAYS:-3}"
SUMMARY_LOG="logs/summary_daily_$(date +%F).log"
echo "$(date -Is) START LOOKBACK_DAYS=$LOOKBACK_DAYS" >> "$SUMMARY_LOG"
set +e
.venv/bin/python -u scripts/run_recent.py >> "$SUMMARY_LOG" 2>&1
summary_status=$?
set -e
echo "$(date -Is) END status=$summary_status" >> "$SUMMARY_LOG"
exit "$summary_status"
