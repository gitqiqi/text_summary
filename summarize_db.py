"""串行总结数据库记录；默认预览 10 条，--write 时写回原表。"""
import argparse
import json
import os
import sys
from datetime import datetime

import psycopg2
from dotenv import load_dotenv
from summarize import summarize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-date', default='2026-09-01', type=datetime.fromisoformat)
    parser.add_argument('--limit', default=10, type=int, help='本次最多条数，必须为正整数')
    parser.add_argument('--write', action='store_true', help='写回原表；不指定时仅预览')
    parser.add_argument('--init-schema', action='store_true', help='在原表新增总结字段')
    parser.add_argument('--model', default='qwen3-8b')
    args = parser.parse_args()
    if args.limit <= 0:
        parser.error('--limit 必须为正整数')
    load_dotenv()
    os.environ['LLM_MODEL'] = args.model
    # 先验证模型可运行，再连接和修改数据库。
    summarize('客服：您好。客户：暂时没有需求。')
    conn = psycopg2.connect(
        host=os.environ['DB_HOLOGRES_HOST'],
        port=int(os.getenv('DB_HOLOGRES_PORT', '80')),
        user=os.environ['DB_HOLOGRES_USER'],
        password=os.environ['DB_HOLOGRES_PASSWORD'],
        database=os.getenv('DB_HOLOGRES_DATABASE', 'db'),
        connect_timeout=20, application_name='call_summary',
    )
    conn.autocommit = True
    completed = 0
    last_id = None
    try:
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = '120s'")
            if args.init_schema and not args.write:
                raise ValueError('--init-schema 必须与 --write 一起使用')
            if args.init_schema:
                for column, kind in [('call_summary_json', 'text'),
                                     ('call_summary_model', 'text'),
                                     ('call_summary_time', 'timestamp')]:
                    cur.execute(f'ALTER TABLE bi.call_to_text ADD COLUMN IF NOT EXISTS {column} {kind}')
            cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='bi' AND table_name='call_to_text'")
            columns = {r[0] for r in cur.fetchall()}
            if args.write and not {'call_summary_json', 'call_summary_model', 'call_summary_time'} <= columns:
                raise ValueError('总结字段缺失，首次写入请加 --init-schema')
            summary_filter = 'AND call_summary_json IS NULL' if 'call_summary_json' in columns else ''
            while completed < args.limit:
                cur.execute(f'''SELECT id, all_channel_text, msg_type, left_channel_text, right_channel_text FROM bi.call_to_text
                    WHERE msg_time >= %s AND nullif(trim(all_channel_text), '') IS NOT NULL
                      {summary_filter}
                      AND (%s::bigint IS NULL OR id > %s::bigint)
                    ORDER BY id LIMIT 1''', (args.start_date, last_id, last_id))
                row = cur.fetchone()
                if row is None:
                    break
                record_id, text, msg_type, left_text, right_text = row
                try:
                    result = summarize(text, msg_type=msg_type, left_text=left_text, right_text=right_text)
                except Exception:
                    print(f'总结失败 id={record_id}，任务停止，已写入结果保留。', file=sys.stderr)
                    raise
                if not args.write:
                    print(json.dumps({'id': record_id, 'summary': result}, ensure_ascii=False), flush=True)
                    completed += 1
                    last_id = record_id
                    continue
                # 仅在原文未发生变化、尚无总结时更新。
                cur.execute('''UPDATE bi.call_to_text
                    SET call_summary_json=%s, call_summary_model=%s, call_summary_time=now()
                    WHERE id=%s AND all_channel_text=%s AND call_summary_json IS NULL''',
                    (json.dumps(result, ensure_ascii=False), args.model, record_id, text))
                completed += 1
                last_id = record_id
                print(f'id={record_id} updated={cur.rowcount} completed={completed}', flush=True)
    finally:
        conn.close()
    print(f'本次处理 {completed} 条，write={args.write}；写入成功的记录会自动跳过。')


if __name__ == '__main__':
    try:
        import fcntl
        from pathlib import Path
        lock = open(Path(__file__).with_name('.summary_db.lock'), 'a')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
    except Exception as exc:
        print(f'任务停止：{type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
