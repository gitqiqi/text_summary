"""读取本地失败队列，默认只列出；--write 才补跑。"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    from retry_queue import load_pending
    from summarize_sessions import main as summarize_chat, session_lock, connect_db
    from scripts.run_recent import model_turn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=10, help='最多重跑多少个聊天对象')
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    if args.limit < 1:
        parser.error('--limit 必须为正整数')
    pending = load_pending()
    chats = {}
    for entry in pending.values():
        if entry['status'] == 'pending' and entry.get('anchor_id') is not None:
            chats[(entry['anchor_id'],entry['start'],entry['end'])] = entry
    failed = 0
    conn = None
    try:
        for entry in list(chats.values())[:args.limit]:
            print(json.dumps(dict(event='retry_candidate', anchor_id=entry['anchor_id'],
                                  start=entry['start'], end=entry['end'], write=args.write)), flush=True)
            if not args.write:
                continue
            try:
                # 手动补跑也让日常任务优先，每个聊天结束释放锁。
                with model_turn(ROOT, background=True), session_lock():
                    if conn is None or conn.closed:
                        conn = connect_db()
                    summarize_chat(['--start',entry['start'], '--end',entry['end'],
                                    '--anchor-id',str(entry['anchor_id']), '--limit',str(2**63-1),
                                    '--write','--continue-on-error','--retry-failed'],
                                   connection=conn, failure_state=pending)
            except Exception as exc:
                failed += 1
                print(json.dumps(dict(event='retry_failed', anchor_id=entry['anchor_id'],
                                      error_type=type(exc).__name__)), flush=True)
                if conn is not None:
                    conn.close()
                    conn = None
    finally:
        if conn is not None:
            conn.close()
    return int(failed > 0)


if __name__ == '__main__':
    sys.exit(main())
