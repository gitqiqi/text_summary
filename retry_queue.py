"""本地失败补跑记录；不保存原文、不修改数据库表结构。"""
import json
import os
import time
from pathlib import Path


def queue_path():
    return Path(os.getenv('SUMMARY_RETRY_FILE', str(Path(__file__).parent/'logs'/'summary_retry.jsonl')))


def load_pending():
    pending = {}
    try:
        with queue_path().open() as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                    pending[(entry['session_id'], entry['input_hash'])] = entry
                except (ValueError, KeyError, TypeError):
                    continue
    except FileNotFoundError:
        pass
    return pending


def deferred(pending, session_id, input_hash):
    entry = pending.get((session_id, input_hash), {})
    hours = float(os.getenv('SUMMARY_FAILURE_COOLDOWN_HOURS', '24'))
    return (entry.get('status') == 'pending' and entry.get('finish_reason') == 'length'
            and time.time() - entry.get('failed_at', 0) < max(0, hours)*3600)


def record_failure(pending, *, session_id, input_hash, anchor_id, start, end, meta, error_type):
    entry = dict(session_id=session_id, input_hash=input_hash, anchor_id=anchor_id,
                 start=start.isoformat(), end=end.isoformat(), status='pending', failed_at=time.time(),
                 error_type=error_type, duration_ms=meta.get('duration_ms'),
                 finish_reason=meta.get('finish_reason'), completion_tokens=meta.get('completion_tokens'))
    path = queue_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        stream.write(json.dumps(entry, ensure_ascii=False)+'\n')
    pending[(session_id, input_hash)] = entry


def record_success(pending, session_id, input_hash):
    key = (session_id, input_hash)
    if key not in pending or pending[key].get('status') != 'pending':
        return
    entry = dict(pending[key], status='resolved', resolved_at=time.time())
    with queue_path().open('a') as stream:
        stream.write(json.dumps(entry, ensure_ascii=False)+'\n')
    pending[key] = entry
