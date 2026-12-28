"""固定已入库原文对比single/compact，结果仅写本地JSONL，不更新数据库。"""
import argparse
import json
import os
import random
import sys
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import psycopg2
    from psycopg2.extras import RealDictCursor
    from dotenv import load_dotenv
    from summarize import summarize
    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=10)
    parser.add_argument('--output', default='benchmark_compact.jsonl')
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error('limit应为1至100')
    samples = []
    conn = psycopg2.connect(host=os.environ['DB_HOLOGRES_HOST'], port=os.getenv('DB_HOLOGRES_PORT', '80'),
                            user=os.environ['DB_HOLOGRES_USER'], password=os.environ['DB_HOLOGRES_PASSWORD'],
                            database=os.getenv('DB_HOLOGRES_DATABASE', 'db'), connect_timeout=20)
    try:
        conn.set_session(readonly=True)
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET statement_timeout='120s'")
            cur.execute("""SELECT session_id,summary_version,result_json,duration_ms FROM bi.chat_session_summary
                           WHERE status='success' ORDER BY processed_at DESC,session_id LIMIT %s""", (args.limit,))
            for record in cur.fetchall():
                cur.execute('''SELECT * FROM bi.chat_session_message WHERE session_id=%s AND summary_version=%s
                               ORDER BY msg_time,source_message_id''', (record['session_id'], record['summary_version']))
                messages = cur.fetchall()
                channels, timeline = {}, []
                for m in messages:
                    timeline.append(f'[message_id={m["source_message_id"]} time={m["msg_time"].isoformat()} speaker={m["speaker_label"]} type={m["msg_type"]}]\n{m["text_content"]}')
                    if m['text_status'] in ('text', 'transcript'):
                        channels.setdefault(m['speaker_label'], []).append(m['text_content'])
                if channels:
                    samples.append((record, '\n'.join(timeline), {k: '\n'.join(v) for k, v in channels.items()}))
    finally:
        conn.close()
    # 两种模式交错运行，降低固定顺序造成的负载偏差。GPU共享负载仍会影响结果。
    with open(args.output, 'x', encoding='utf-8') as out:
        for record, timeline, channels in samples:
            modes = ['single', 'compact']
            random.Random(record['session_id']).shuffle(modes)
            for mode in modes:
                os.environ['SUMMARY_PIPELINE'] = mode
                meta, start = {}, monotonic()
                row = dict(session_id=record['session_id'], mode=mode, historical_duration_ms=record['duration_ms'])
                try:
                    result = summarize(timeline, msg_type='conversation', speaker_sources=channels,
                                       speaker_roles=json.loads(record['result_json']).get('speaker_roles', {}), metadata=meta)
                    row.update(status='success', result=result, usage=meta)
                except Exception as exc:
                    row.update(status='failed', error_type=type(exc).__name__)
                row['elapsed_ms'] = round((monotonic()-start)*1000)
                out.write(json.dumps(row, ensure_ascii=False, default=str)+'\n')
                out.flush()
                print(json.dumps({k: row[k] for k in ('session_id', 'mode', 'status', 'elapsed_ms')}), flush=True)


if __name__ == '__main__':
    # 与正式任务共用内部锁，避免测速挤占同一总结任务；不要外层再加flock。
    import fcntl
    with open(ROOT / '.summary_sessions.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
