#!/usr/bin/env bash
set -euo pipefail
SUMMARY_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ASR_ROOT="${ASR_PROJECT_ROOT:-/home/wenba/laiqiqi/call_to_text}"
cd "$ASR_ROOT"
# 沿用原有转写任务的锁、回看窗口及参数；转写失败时不继续。
/usr/bin/flock -w 3600 /tmp/call_to_text.lock /usr/bin/env \
  LOOKBACK_DAYS="${LOOKBACK_DAYS:-3}" ASR_MODEL=sensevoice ASR_DEVICE=cuda:0 \
  RECORD_TIMEOUT_SECONDS=600 PROGRESS_EVERY=10 ./run_daily.sh
cd "$SUMMARY_ROOT"
exec bash ./run_daily.sh
