"""默认预览10条；--write 写总结新表和运行表，不修改转写原表。"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2 import sql
from dotenv import load_dotenv
from summarize import summarize


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def insert(cur, table, values):
    cur.execute(sql.SQL('INSERT INTO bi.{} ({}) VALUES ({})').format(
        sql.Identifier(table), sql.SQL(',').join(map(sql.Identifier, values)),
        sql.SQL(',').join(sql.Placeholder() for _ in values)), list(values.values()))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start-date', type=datetime.fromisoformat, default='2026-09-01')
    p.add_argument('--limit', type=int, default=10)
    p.add_argument('--write', action='store_true')
    p.add_argument('--model', default='qwen3-8b')
    p.add_argument('--summary-version', default='education-v3-channels-audit1')
    a = p.parse_args()
    if a.limit <= 0:
        p.error('--limit 必须为正数')
    load_dotenv(Path(__file__).with_name('.env'))
    os.environ['LLM_MODEL'] = a.model
    conn = psycopg2.connect(host=os.environ['DB_HOLOGRES_HOST'],
        port=os.getenv('DB_HOLOGRES_PORT', '80'), user=os.environ['DB_HOLOGRES_USER'],
        password=os.environ['DB_HOLOGRES_PASSWORD'],
        database=os.getenv('DB_HOLOGRES_DATABASE', 'db'), connect_timeout=20)
    conn.autocommit = True
    batch_id = str(uuid.uuid4())
    revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=Path(__file__).parent,
                              capture_output=True, text=True).stdout.strip() or None
    last_id = None
    try:
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout='120s'")
            # 两张新表必须已手动建立。预览也核对成功结果以便断点续跑。
            cur.execute('SELECT run_id FROM bi.call_text_summary_run LIMIT 0')
            for _ in range(a.limit):
                cur.execute('''SELECT t.id,t.all_channel_text,t.msg_type,
                    t.left_channel_text,t.right_channel_text,t.msg_time
                    FROM bi.call_to_text t
                    WHERE t.msg_time >= %s AND t.transcribe_status='success'
                      AND nullif(trim(t.all_channel_text),'') IS NOT NULL
                      AND (%s::bigint IS NULL OR t.id>%s::bigint)
                      AND NOT EXISTS (SELECT 1 FROM bi.call_text_summary s
                        WHERE s.source_id=t.id AND s.summary_version=%s AND s.status='success')
                    ORDER BY t.id LIMIT 1''', (a.start_date,last_id,last_id,a.summary_version))
                row = cur.fetchone()
                if not row:
                    break
                record_id,text,typ,left,right,msg_time = row
                digest = hashlib.sha256(json.dumps([typ,text,left,right],ensure_ascii=False).encode()).hexdigest()
                run_id = str(uuid.uuid4())
                cur.execute('SELECT coalesce(max(attempt_no),0)+1 FROM bi.call_text_summary_run WHERE source_id=%s AND summary_version=%s', (record_id,a.summary_version))
                attempt = cur.fetchone()[0]
                run = dict(run_id=run_id,batch_id=batch_id,source_id=record_id,
                    summary_version=a.summary_version,attempt_no=attempt,model_name=a.model,
                    model_id=os.getenv('LLM_MODEL_ID'), model_revision=os.getenv('LLM_MODEL_REVISION'),
                    quantization=os.getenv('LLM_QUANTIZATION'),serving_engine='vllm',
                    serving_engine_version=os.getenv('LLM_ENGINE_VERSION'),
                    service_instance=os.getenv('LLM_SERVICE_INSTANCE'),prompt_version='education-v3',
                    code_revision=revision,source_text_hash=digest,started_at=now(),status='running')
                if a.write:
                    insert(cur,'call_text_summary_run',run)
                meta = {}
                try:
                    result = summarize(text,msg_type=typ,left_text=left,right_text=right,metadata=meta)
                except Exception as exc:
                    if a.write:
                        # 不存异常全文，避免API或数据库错误泄漏原文或密钥。
                        changes = dict(meta,status='failed',error_code=type(exc).__name__,
                                       error_message='请求或输出校验失败，请按source_id排查')
                        changes.setdefault('finished_at',now())
                        update_run(cur,run_id,changes)
                    raise RuntimeError(f'id={record_id} 失败：{type(exc).__name__}') from None
                if not a.write:
                    print(json.dumps(dict(id=record_id,summary=result,usage=meta),ensure_ascii=False,default=str),flush=True)
                else:
                    summary = {k:v for k,v in dict(run,**meta).items() if k not in
                               {'run_id','attempt_no','source_id','source_text_hash','status'}}
                    summary.update(source_id=record_id,source_text_hash=digest,source_chars=len(text),
                        source_msg_type=typ,source_msg_time=msg_time,
                        summary_kind='call' if typ=='meeting_voice_call' else 'voice',
                        successful_run_id=run_id,summary_text=result['summary'],
                        result_json=json.dumps(result,ensure_ascii=False),
                        quality_flags_json=json.dumps(result['quality_flags']),status='success')
                    conn.autocommit = False
                    try:
                        # 主结果和成功运行状态同一事务提交。
                        insert(cur,'call_text_summary',summary)
                        update_run(cur,run_id,dict(meta,status='success'))
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        conn.autocommit = True
                        update_run(cur,run_id,dict(meta,status='persistence_failed',error_code='database_write_failed'))
                        raise
                    finally:
                        conn.autocommit = True
                    print(f'id={record_id} run_id={run_id} total_tokens={meta.get("total_tokens")}',flush=True)
                last_id=record_id
    finally:
        conn.close()


def update_run(cur,run_id,changes):
    cur.execute(sql.SQL('UPDATE bi.call_text_summary_run SET {} WHERE run_id=%s').format(
        sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(k)) for k in changes)),
        list(changes.values())+[run_id])


if __name__=='__main__':
    try:
        import fcntl
        with open(Path(__file__).with_name('.summary_db.lock'),'a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            main()
    except Exception as exc:
        print(f'任务停止：{type(exc).__name__}: {exc}',file=sys.stderr)
        sys.exit(1)
