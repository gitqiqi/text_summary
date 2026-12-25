"""遍历近N个完整自然日的所有有语音聊天，逐聊天入库；不限制会话总数。"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]


def date_window(days, now):
    if days < 1:
        raise ValueError('回看天数必须大于0')
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return end - timedelta(days=days), end


def run():
    import psycopg2
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=int(os.getenv('LOOKBACK_DAYS', '3')))
    parser.add_argument('--timezone', default=os.getenv('SUMMARY_TIMEZONE', 'Asia/Shanghai'))
    parser.add_argument('--start-date')
    parser.add_argument('--end-date')
    args = parser.parse_args()
    if args.start_date or args.end_date:
        if not args.start_date or not args.end_date or args.start_date >= args.end_date:
            parser.error('--start-date 和 --end-date 必须同时提供且 start < end')
        start = datetime.fromisoformat(args.start_date).replace(tzinfo=ZoneInfo(args.timezone))
        end = datetime.fromisoformat(args.end_date).replace(tzinfo=ZoneInfo(args.timezone))
    else:
        start, end = date_window(args.days, datetime.now(ZoneInfo(args.timezone)))
    # 固定本轮窗口；跨午夜的长任务不会改变处理范围。
    print(json.dumps({'event':'start','start':start.isoformat(),'end':end.isoformat(),'write':True}),flush=True)
    with psycopg2.connect(host=os.environ['DB_HOLOGRES_HOST'], port=os.getenv('DB_HOLOGRES_PORT','80'),
                         user=os.environ['DB_HOLOGRES_USER'], password=os.environ['DB_HOLOGRES_PASSWORD'],
                         database=os.getenv('DB_HOLOGRES_DATABASE','db'),connect_timeout=20) as conn:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout='120s'")
            cur.execute("""SELECT chat_md5,min(id) AS anchor_id FROM book.we_chat_data
                WHERE msg_time >= %s AND msg_time < %s AND msg_type='voice'
                  AND coalesce(is_revoke,0)=0 AND coalesce(del_flag,0)=0
                  AND chat_md5 IS NOT NULL AND btrim(chat_md5)<>''
                GROUP BY chat_md5 ORDER BY min(msg_time),chat_md5""", (start,end))
            anchors = [row[1] for row in cur.fetchall()]
    failed = 0
    for index, anchor in enumerate(anchors, 1):
        print(json.dumps({'event':'chat_start','index':index,'total':len(anchors),'anchor_id':anchor}),flush=True)
        # 一个chat_md5一个子任务，内存上限按聊天而非全库；已入库且input_hash未变会跳过。
        command = [sys.executable, str(ROOT / 'summarize_sessions.py'),
                   '--start', start.isoformat(), '--end', end.isoformat(),
                   '--anchor-id', str(anchor), '--limit', str(2**63-1),
                   '--max-messages', os.getenv('SUMMARY_MAX_MESSAGES','20000'),
                   '--padding-hours', os.getenv('SUMMARY_PADDING_HOURS','24'),
                   '--write', '--continue-on-error']
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            failed += 1
            print(json.dumps({'event':'chat_failed','anchor_id':anchor,'exit_code':result.returncode}),flush=True)
    print(json.dumps({'event':'finished','chats':len(anchors),'failed_chats':failed}),flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(run())
    except Exception as exc:
        print(f'近日期任务失败：{type(exc).__name__}',file=sys.stderr)
        sys.exit(1)
