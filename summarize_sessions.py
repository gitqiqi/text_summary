"""从原始消息恢复会话上下文；默认预览，可提取文本的会话组进入总结。"""
import argparse
import json
import os
import sys
import uuid
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor, execute_values
from dotenv import load_dotenv
from conversation import split_sessions, build_context, locate_evidence, message_text, has_customer_content
from summarize import summarize
from retry_queue import load_pending, deferred, record_failure, record_success


def parse_time(value):
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=ZoneInfo('Asia/Shanghai')) if dt.tzinfo is None else dt


def beijing_naive(value):
    if value.tzinfo is None:
        raise ValueError('时间缺少时区，无法安全转换为北京时间')
    return value.astimezone(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None)


def upsert(cur, table, values, keys):
    cur.execute(sql.SQL('INSERT INTO bi.{} ({}) VALUES ({}) ON CONFLICT ({}) DO UPDATE SET {}').format(
        sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,values)),
        sql.SQL(',').join(sql.Placeholder() for _ in values),sql.SQL(',').join(map(sql.Identifier,keys)),
        sql.SQL(',').join(sql.SQL('{}=EXCLUDED.{}').format(sql.Identifier(k),sql.Identifier(k)) for k in values if k not in keys)),list(values.values()))


def upsert_messages(cur, rows):
    """同一事务内批量保存明细，避免每条消息一次数据库往返。"""
    if not rows:
        return
    columns = list(rows[0])
    keys = ('session_id', 'summary_version', 'source_message_id')
    query = sql.SQL('INSERT INTO bi.chat_session_message ({}) VALUES %s ON CONFLICT ({}) DO UPDATE SET {}').format(
        sql.SQL(',').join(map(sql.Identifier, columns)),
        sql.SQL(',').join(map(sql.Identifier, keys)),
        sql.SQL(',').join(sql.SQL('{}=EXCLUDED.{}').format(sql.Identifier(k), sql.Identifier(k))
                          for k in columns if k not in keys))
    execute_values(cur, query, [[row[k] for k in columns] for row in rows], page_size=200)


def connect_db():
    conn = psycopg2.connect(host=os.environ['DB_HOLOGRES_HOST'], port=os.getenv('DB_HOLOGRES_PORT', '80'),
        user=os.environ['DB_HOLOGRES_USER'], password=os.environ['DB_HOLOGRES_PASSWORD'],
        database=os.getenv('DB_HOLOGRES_DATABASE', 'db'), connect_timeout=20)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout='120s'")
            cur.execute("SET TIME ZONE 'Asia/Shanghai'")
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def session_lock():
    import fcntl
    with open(Path(__file__).with_name('.summary_sessions.lock'), 'a') as lock:
        deadline = time.monotonic() + max(0, float(os.getenv('SUMMARY_LOCK_WAIT_SECONDS', '0')))
        announced = False
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('其他会话任务正在运行；可设置 SUMMARY_LOCK_WAIT_SECONDS 等待，不要在外层重复 flock') from None
                if not announced:
                    print('其他会话任务正在运行，等待执行锁……', file=sys.stderr, flush=True)
                    announced = True
                time.sleep(min(1, max(0, deadline-time.monotonic())))
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def main(argv=None, connection=None, failure_state=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start',required=True,type=parse_time)
    p.add_argument('--end',required=True,type=parse_time)
    p.add_argument('--gap-minutes',type=int,default=30)
    p.add_argument('--padding-hours',type=int,default=24)
    p.add_argument('--max-messages',type=int,default=20000)
    p.add_argument('--limit',type=int,default=10)
    p.add_argument('--anchor-id',type=int,help='只处理该消息所属私聊/群聊，首次验证推荐使用')
    p.add_argument('--write',action='store_true')
    p.add_argument('--retry-failed', action='store_true', help='忽略长度超限失败的冷却期，手动补跑')
    p.add_argument('--continue-on-error',action='store_true',help='模型处理失败时记录并继续其他会话，最终以非零退出')
    p.add_argument('--summary-version',default='session-v6-education-two-stage')
    a=p.parse_args(argv)
    if a.end<=a.start or min(a.gap_minutes,a.padding_hours,a.max_messages,a.limit)<=0:
        p.error('时间区间和数量参数必须有效')
    if a.padding_hours*60<=a.gap_minutes:
        p.error('上下文扩展范围必须大于分组间隔')
    load_dotenv(Path(__file__).with_name('.env'))
    task_started = time.monotonic()
    read_started = task_started
    read_seconds = model_seconds = write_seconds = 0.0
    read_complete = False
    processed = failed = inactive_skipped = unchanged_skipped = boundary_skipped = 0
    rows = []
    retry_deferred = 0
    pending = failure_state if failure_state is not None else (load_pending() if a.write else {})
    owns_connection = connection is None
    conn = connection if connection is not None else connect_db()
    start=a.start-timedelta(hours=a.padding_hours);end=a.end+timedelta(hours=a.padding_hours)
    batch=str(uuid.uuid4())
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            extra_filter=''
            extra_params=[]
            if a.anchor_id is not None:
                cur.execute('SELECT chat_md5,room_id,from_id,receive_id FROM book.we_chat_data WHERE id=%s AND msg_time >= %s AND msg_time < %s',
                            (a.anchor_id,start,end))
                anchor=cur.fetchone()
                if not anchor:
                    raise ValueError('anchor-id不在读取时间范围内')
                if not anchor['chat_md5'] or not anchor['chat_md5'].strip():
                    raise ValueError('anchor消息缺少chat_md5，无法确定学生与员工的会话')
                extra_filter=' AND chat_md5=%s'
                extra_params=[anchor['chat_md5']]
            else:
                # chat_md5 标识同一个学生和员工的完整聊天记录。
                cur.execute("""SELECT chat_md5,min(msg_time) AS first_message
                    FROM book.we_chat_data
                    WHERE msg_time >= %s AND msg_time < %s
                      AND msg_type NOT IN ('image','emoticon','file','video','location','card','system','revoke')
                      AND coalesce(is_revoke,0)=0 AND coalesce(del_flag,0)=0
                      AND chat_md5 IS NOT NULL AND btrim(chat_md5)<>''
                    GROUP BY chat_md5 ORDER BY first_message,chat_md5 LIMIT %s""",
                    (a.start,a.end,a.limit))
                candidates=cur.fetchall()
                if not candidates:
                    print(json.dumps(dict(processed=0,boundary_skipped=0,scanned_messages=0)))
                    return
                extra_filter=' AND chat_md5 IN ('+','.join(['%s']*len(candidates))+')'
                extra_params=[candidate['chat_md5'] for candidate in candidates]
            # 仅对选中对象扩展上下文，再按消息ID关联转写。

            cur.execute(f'''WITH source AS (
                SELECT id,chat_md5,room_id,from_id,receive_id,msg_time,msg_type,content,is_revoke,del_flag
                FROM book.we_chat_data
                WHERE msg_time >= %s AND msg_time < %s {extra_filter} ORDER BY msg_time,id LIMIT %s
            ) SELECT s.*, c.all_channel_text FROM source s
              LEFT JOIN bi.call_to_text c ON c.id=s.id AND s.msg_type='voice'
              ORDER BY s.msg_time,s.id''',[start,end]+extra_params+[a.max_messages+1])
            rows=cur.fetchall()
            if len(rows)>a.max_messages:
                raise ValueError('选中会话对象的上下文超过max-messages，未截断；请减小padding-hours或limit，或提高上限')
            # 不过滤离职/停用员工：历史消息的员工身份不应因当前在职状态丢失。
            participant_ids=sorted({value for row in rows for value in
                                    (row.get('from_id'),row.get('receive_id')) if value})
            employee_ids=set()
            if participant_ids:
                cur.execute('SELECT DISTINCT user_id FROM book.we_user WHERE user_id=ANY(%s)', (participant_ids,))
                employee_ids={row['user_id'] for row in cur.fetchall()}
            read_seconds += time.monotonic() - read_started
            read_complete = True
            sessions=split_sessions(rows,a.gap_minutes)
            processed=0;boundary_skipped=0;failed=0;inactive_skipped=0;unchanged_skipped=0
            for key,messages in sessions:
                # 只处理目标范围内至少有一条可提取文字的消息的组。
                if not any(a.start <= m['msg_time'] < a.end
                           and message_text(m)[1] in ('text', 'transcript')
                           for m in messages):
                    continue
                if messages[0]['msg_time']<=start+timedelta(minutes=a.gap_minutes) or messages[-1]['msg_time']>=end-timedelta(minutes=a.gap_minutes):
                    boundary_skipped+=1
                    continue
                context=build_context(key,messages,a.gap_minutes,employee_ids=employee_ids)
                if os.getenv('SUMMARY_CUSTOMER_CONTENT_ONLY', '0') == '1' and not has_customer_content(messages, employee_ids):
                    inactive_skipped += 1
                    continue
                base=dict(session_id=context['session_id'],summary_version=a.summary_version,
                    conversation_key=key,session_start=beijing_naive(messages[0]['msg_time']),
                    session_end=beijing_naive(messages[-1]['msg_time']),gap_minutes=a.gap_minutes,
                    message_count=len(messages),voice_count=sum(m['msg_type']=='voice' for m in messages),
                    missing_count=context['missing_count'],input_hash=context['input_hash'])
                if a.write:
                    lookup_started = time.monotonic()
                    cur.execute('SELECT input_hash,status FROM bi.chat_session_summary WHERE session_id=%s AND summary_version=%s',
                                (context['session_id'],a.summary_version))
                    old=cur.fetchone()
                    read_seconds += time.monotonic() - lookup_started
                    if old and old['status']=='success' and old['input_hash']==context['input_hash']:
                        unchanged_skipped += 1
                        continue
                if a.write and not a.retry_failed and deferred(pending, context['session_id'], context['input_hash']):
                    retry_deferred += 1
                    continue
                meta={}
                try:
                    model_started = time.monotonic()
                    try:
                        result=summarize(context['timeline'],msg_type='conversation',speaker_sources=context['channels'],speaker_roles=context['speaker_roles'],metadata=meta)
                    finally:
                        model_seconds += time.monotonic() - model_started
                    if '未知' in context['speaker_roles'].values():
                        result['quality_flags']=list(dict.fromkeys(result['quality_flags']+['role_uncertain']))
                    # 身份映射由程序附加，随 result_json 持久化，不让模型改写。
                    result['speaker_roles']=context['speaker_roles']
                    locate_evidence(result, context['messages'])
                    if context['missing_count']:
                        result['quality_flags']=list(dict.fromkeys(result['quality_flags']+['unparsed_messages']))
                except Exception as exc:
                    failed += 1
                    queue_saved = False
                    if a.write:
                        try:
                            record_failure(pending, session_id=context['session_id'], input_hash=context['input_hash'],
                                anchor_id=a.anchor_id, start=a.start, end=a.end, meta=meta, error_type=type(exc).__name__)
                            queue_saved = True
                        except OSError:
                            print(json.dumps({'event':'retry_queue_write_failed','session_id':context['session_id']}),
                                  file=sys.stderr, flush=True)
                    print(json.dumps({'session_id':context['session_id'], 'status':'failed',
                          'error_type':type(exc).__name__,
                          'error':str(exc) if isinstance(exc,ValueError) else '接口调用失败',
                          'duration_ms':meta.get('duration_ms'), 'finish_reason':meta.get('finish_reason'),
                          'prompt_tokens':meta.get('prompt_tokens'), 'completion_tokens':meta.get('completion_tokens'),
                          'total_tokens':meta.get('total_tokens'), 'queued_for_retry':queue_saved,
                          'request_params':json.loads(meta.get('request_params_json') or '{}'),
                          'attempt_usage':json.loads(meta.get('usage_json') or '{}')},ensure_ascii=False),flush=True)
                    if a.continue_on_error:
                        continue
                    # 本轮不覆盖旧成功结果。
                    raise RuntimeError(f'session={context["session_id"]} {type(exc).__name__}: {str(exc) if isinstance(exc,ValueError) else "接口调用失败"}') from None
                if a.write:
                    write_started = time.monotonic()
                    values=dict(base,**meta,summary_text=result['summary'],result_json=json.dumps(result,ensure_ascii=False),
                        status='success',error_code=None,run_id=str(uuid.uuid4()),batch_id=batch,
                        model_name=os.getenv('LLM_MODEL','qwen3-8b'),model_id=os.getenv('LLM_MODEL_ID'),
                        model_revision=os.getenv('LLM_MODEL_REVISION'),quantization=os.getenv('LLM_QUANTIZATION'),
                        serving_engine_version=os.getenv('LLM_ENGINE_VERSION'),
                        prompt_version={'compact': 'education-v8-compact', 'single': 'education-v7-single'}.get(
                            os.getenv('SUMMARY_PIPELINE'), 'education-v6-two-stage'))
                    conn.autocommit=False
                    try:
                        upsert(cur,'chat_session_summary',values,('session_id','summary_version'))
                        cur.execute('DELETE FROM bi.chat_session_message WHERE session_id=%s AND summary_version=%s',
                                    (context['session_id'],a.summary_version))
                        details = []
                        for detail in context['messages']:
                            detail=dict(detail)
                            detail['text_content']=detail.pop('text')
                            detail['msg_time']=beijing_naive(datetime.fromisoformat(detail['msg_time']))
                            details.append(dict(detail,session_id=context['session_id'],summary_version=a.summary_version))
                        upsert_messages(cur, details)
                        conn.commit()
                    except Exception:
                        conn.rollback();raise
                    finally:
                        conn.autocommit=True
                        write_seconds += time.monotonic() - write_started
                    try:
                        record_success(pending, context['session_id'], context['input_hash'])
                    except OSError:
                        print(json.dumps({'event':'retry_queue_write_failed','session_id':context['session_id']}),
                              file=sys.stderr, flush=True)
                print(json.dumps(dict(session_id=context['session_id'],message_count=len(messages),missing_count=context['missing_count'],
                    source_ids=[m['id'] for m in messages],speaker_roles=context['speaker_roles'],summary=result,usage={k:v for k,v in meta.items() if k not in ('request_params_json','usage_json')},written=a.write),ensure_ascii=False,default=str),flush=True)
                processed+=1
                if processed>=a.limit:break
            print(json.dumps(dict(processed=processed,boundary_skipped=boundary_skipped,
                inactive_skipped=inactive_skipped,unchanged_skipped=unchanged_skipped,
                scanned_messages=len(rows),failed=failed,retry_deferred=retry_deferred)))
            if failed:
                raise RuntimeError(f'本轮有{failed}个会话失败，已继续其他会话；失败结果未保存')
    finally:
        if not read_complete:
            read_seconds += time.monotonic() - read_started
        total_seconds = time.monotonic() - task_started
        print(json.dumps(dict(event='performance', anchor_id=a.anchor_id,
            read_ms=round(read_seconds*1000), model_ms=round(model_seconds*1000),
            write_ms=round(write_seconds*1000),
            other_ms=round(max(0, total_seconds-read_seconds-model_seconds-write_seconds)*1000),
            total_ms=round(total_seconds*1000), processed=processed, failed=failed,
            inactive_skipped=inactive_skipped, unchanged_skipped=unchanged_skipped,
            scanned_messages=len(rows),retry_deferred=retry_deferred)), file=sys.stderr, flush=True)
        if owns_connection:
            conn.close()


if __name__=='__main__':
    try:
        with session_lock():
            main()
    except Exception as exc:
        print(f'会话处理停止：{type(exc).__name__}: {exc}',file=sys.stderr)
        sys.exit(1)
