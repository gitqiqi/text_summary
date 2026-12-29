"""遍历近N个完整自然日的候选聊天，逐聊天入库；不限制会话总数。"""
import argparse
import json
import os
import sys
import time
import fcntl
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def date_window(days, now):
    if days < 1:
        raise ValueError('回看天数必须大于0')
    # 日常任务只处理已经结束的完整自然日，跳过今天不断变化的数据。
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return end - timedelta(days=days), end


@contextmanager
def model_turn(root, background=False, interval=30):
    """每日任务优先；历史每处理一个聊天让出一次资源。"""
    with open(root / '.summary_work.lock', 'a') as work:
        while True:
            if background:
                with open(root / '.summary_daily.lock', 'a') as daily:
                    try:
                        fcntl.flock(daily, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        print(json.dumps({'event':'waiting_for_daily'}), flush=True)
                        time.sleep(interval)
                        continue
                    finally:
                        fcntl.flock(daily, fcntl.LOCK_UN)
            try:
                fcntl.flock(work, fcntl.LOCK_EX | (fcntl.LOCK_NB if background else 0))
            except BlockingIOError:
                time.sleep(interval)
                continue
            if background:
                # 获得执行锁后再次确认，避免排队期间日常任务已启动。
                with open(root / '.summary_daily.lock', 'a') as daily:
                    try:
                        fcntl.flock(daily, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        fcntl.flock(work, fcntl.LOCK_UN)
                        time.sleep(interval)
                        continue
                    finally:
                        fcntl.flock(daily, fcntl.LOCK_UN)
            break
        try:
            yield
        finally:
            fcntl.flock(work, fcntl.LOCK_UN)


def run():
    import psycopg2
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=int(os.getenv('LOOKBACK_DAYS', '3')))
    parser.add_argument('--timezone', default=os.getenv('SUMMARY_TIMEZONE', 'Asia/Shanghai'))
    parser.add_argument('--background', action='store_true', help='历史任务让日常任务优先')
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
    scan_started = time.monotonic()
    with psycopg2.connect(host=os.environ['DB_HOLOGRES_HOST'], port=os.getenv('DB_HOLOGRES_PORT','80'),
                         user=os.environ['DB_HOLOGRES_USER'], password=os.environ['DB_HOLOGRES_PASSWORD'],
                         database=os.getenv('DB_HOLOGRES_DATABASE','db'),connect_timeout=20) as conn:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout='120s'")
            cur.execute("""SELECT w.chat_md5,
                       min(w.id) AS anchor_id,
                       max(CASE WHEN e.user_id IS NULL AND w.from_id IS NOT NULL
                                THEN w.msg_time END) AS last_customer_time,
                       max(CASE WHEN e.user_id IS NULL AND w.from_id IS NOT NULL
                                THEN 1 ELSE 0 END) AS has_customer_message
                FROM book.we_chat_data w
                LEFT JOIN (SELECT DISTINCT user_id FROM book.we_user WHERE user_id IS NOT NULL) e
                  ON e.user_id=w.from_id
                WHERE w.msg_time >= %s AND w.msg_time < %s
                  AND w.msg_type NOT IN ('image','emoticon','file','video','location','card','system','revoke')
                  AND coalesce(w.is_revoke,0)=0 AND coalesce(w.del_flag,0)=0
                  AND w.chat_md5 IS NOT NULL AND btrim(w.chat_md5)<>''
                GROUP BY w.chat_md5
                ORDER BY has_customer_message DESC,
                         last_customer_time DESC NULLS LAST,
                         min(w.msg_time),w.chat_md5""", (start,end))
            anchors = [row[1] for row in cur.fetchall()]
    conn.close()
    print(json.dumps({'event':'candidate_scan','chats':len(anchors),
        'elapsed_ms':round((time.monotonic()-scan_started)*1000)}), flush=True)
    from summarize_sessions import main as summarize_chat, connect_db, session_lock
    failed = 0
    from retry_queue import load_pending
    pending = load_pending()
    worker_conn = None
    try:
        for index, anchor in enumerate(anchors, 1):
            print(json.dumps({'event':'chat_start','index':index,'total':len(anchors),'anchor_id':anchor}),flush=True)
            # 复用进程和数据库连接；仍逐聊天加锁，历史任务每个聊天后让出。
            command = [
                       '--start', start.isoformat(), '--end', end.isoformat(),
                       '--anchor-id', str(anchor), '--limit', str(2**63-1),
                       '--max-messages', os.getenv('SUMMARY_MAX_MESSAGES','20000'),
                       '--padding-hours', os.getenv('SUMMARY_PADDING_HOURS','24'),
                       '--write', '--continue-on-error']
            chat_started = time.monotonic()
            try:
                with model_turn(ROOT, background=args.background), session_lock():
                    acquired = time.monotonic()
                    connect_ms = 0
                    if worker_conn is None or worker_conn.closed:
                        connect_started = time.monotonic()
                        worker_conn = connect_db()
                        connect_ms = round((time.monotonic()-connect_started)*1000)
                    summarize_chat(command, connection=worker_conn, failure_state=pending)
                print(json.dumps({'event':'chat_done','anchor_id':anchor,
                    'wait_ms':round((acquired-chat_started)*1000), 'connect_ms':connect_ms,
                    'elapsed_ms':round((time.monotonic()-chat_started)*1000)}), flush=True)
            except Exception as exc:
                detail = getattr(getattr(exc, 'diag', None), 'message_primary', None)
                failed += 1
                print(json.dumps({'event':'chat_failed','anchor_id':anchor,
                    'error_type':type(exc).__name__,
                    'error':detail or (str(exc) if isinstance(exc, (ValueError, RuntimeError)) else '请检查连接或会话日志'),
                    'elapsed_ms':round((time.monotonic()-chat_started)*1000)}), flush=True)
                # 错误后丢弃连接，下个聊天重新建立；不自动重跑，避免重复模型调用。
                if worker_conn is not None:
                    worker_conn.close()
                    worker_conn = None
    finally:
        if worker_conn is not None:
            worker_conn.close()
    print(json.dumps({'event':'finished','chats':len(anchors),'failed_chats':failed}),flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(run())
    except Exception as exc:
        # 数据库诊断正文用于定位不支持的SQL；不输出连接参数。
        detail = getattr(getattr(exc, 'diag', None), 'message_primary', None)
        print(f'近日期任务失败：{type(exc).__name__}: {detail or "请检查连接、配置或子任务日志"}',file=sys.stderr)
        sys.exit(1)
