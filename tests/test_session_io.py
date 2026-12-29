import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
from unittest.mock import MagicMock, patch

import summarize_sessions as worker


class SessionIOTests(unittest.TestCase):
    def invoke(self, batch_error=None, old=None, model_error=None):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        row = dict(id=1, chat_md5='chat1', room_id=None, from_id='staff', receive_id='customer',
                   msg_time=datetime.fromisoformat('2026-12-20T10:00:00+08:00'),
                   msg_type='text', content='孩子作业不会做', all_channel_text=None,
                   is_revoke=0, del_flag=0)
        cur.fetchone.side_effect = [row, old]
        cur.fetchall.side_effect = [[row], [{'user_id': 'staff'}]]
        logs = io.StringIO()
        with patch.object(worker, 'locate_evidence'), \
             patch.object(worker, 'upsert') as summary_write, \
             patch.object(worker, 'upsert_messages', side_effect=batch_error) as batch_write, \
             patch.object(worker, 'summarize', return_value={'summary': '咨询作业', 'quality_flags': []}) as model, \
             redirect_stdout(io.StringIO()), redirect_stderr(logs):
            if model_error is not None:
                model.side_effect = model_error
            error = None
            try:
                worker.main(['--start','2026-12-20','--end','2026-12-21','--anchor-id','1','--write'],
                            connection=conn)
            except Exception as exc:
                error = exc
        return conn, summary_write, batch_write, model, error, json.loads(logs.getvalue())

    def test_reused_connection_commits_batch_and_stays_open(self):
        conn, summary, batch, model, error, perf = self.invoke()
        self.assertIsNone(error)
        conn.commit.assert_called_once()
        conn.rollback.assert_not_called()
        conn.close.assert_not_called()
        self.assertTrue(conn.autocommit)
        details = batch.call_args.args[1]
        self.assertEqual(details[0]['source_message_id'], 1)
        self.assertEqual(details[0]['text_content'], '孩子作业不会做')
        self.assertEqual(perf['processed'], 1)
        self.assertEqual(perf['event'], 'performance')

    def test_failed_batch_rolls_back_summary_and_details(self):
        conn, summary, batch, model, error, perf = self.invoke(RuntimeError('batch failed'))
        self.assertIsInstance(error, RuntimeError)
        summary.assert_called_once()
        conn.commit.assert_not_called()
        conn.rollback.assert_called_once()
        self.assertTrue(conn.autocommit)
        conn.close.assert_not_called()
        self.assertEqual(perf['processed'], 0)

    def test_model_failure_is_queued_without_writing_success(self):
        from client import OutputLengthError
        def fail(*args, **kwargs):
            kwargs['metadata'].update(duration_ms=9000, finish_reason='length', completion_tokens=3072)
            raise OutputLengthError('truncated twice')
        with patch.object(worker, 'record_failure') as queue:
            conn, summary, batch, model, error, perf = self.invoke(model_error=fail)
        self.assertIsInstance(error, RuntimeError)
        summary.assert_not_called()
        conn.commit.assert_not_called()
        queue.assert_called_once()
        self.assertEqual(queue.call_args.kwargs['meta']['duration_ms'], 9000)
        self.assertEqual(perf['failed'], 1)

    def test_cooldown_skips_model_and_does_not_overwrite_success(self):
        with patch.object(worker, 'deferred', return_value=True):
            conn, summary, batch, model, error, perf = self.invoke()
        self.assertIsNone(error)
        model.assert_not_called()
        summary.assert_not_called()
        self.assertEqual(perf['retry_deferred'], 1)

    def test_batch_passes_bound_values_in_consistent_column_order(self):
        rows = [dict(session_id='s', summary_version='v', source_message_id=1, text_content="a'b"),
                dict(text_content='第二条', source_message_id=2, summary_version='v', session_id='s')]
        with patch.object(worker, 'execute_values') as execute:
            worker.upsert_messages(MagicMock(), rows)
        self.assertEqual(execute.call_args.args[2], [['s','v',1,"a'b"], ['s','v',2,'第二条']])
        self.assertEqual(execute.call_args.kwargs['page_size'], 200)

    def test_session_lock_is_released_after_exception(self):
        import fcntl
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, '__file__', str(Path(folder)/'worker.py')):
            with self.assertRaises(RuntimeError):
                with worker.session_lock():
                    with open(Path(folder)/'.summary_sessions.lock', 'a') as other:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    raise RuntimeError('test')
            with worker.session_lock():
                pass


class RecentConnectionTests(unittest.TestCase):
    def test_runner_reuses_connection_and_reconnects_only_after_failure(self):
        from scripts import run_recent
        from contextlib import nullcontext
        for fail_first in (False, True):
            with self.subTest(fail_first=fail_first):
                scan = MagicMock()
                scan.__enter__.return_value = scan
                scan.cursor.return_value.__enter__.return_value.fetchall.return_value = [
                    ('chat1', 1), ('chat2', 2)]
                first, second = MagicMock(), MagicMock()
                first.closed = second.closed = False
                effects = [RuntimeError('test'), None] if fail_first else [None, None]
                with patch.dict('os.environ', {'DB_HOLOGRES_HOST':'test', 'DB_HOLOGRES_USER':'test', 'DB_HOLOGRES_PASSWORD':'test'}), \
                     patch('psycopg2.connect', return_value=scan), \
                     patch.object(worker, 'connect_db', side_effect=[first, second]) as connect, \
                     patch.object(worker, 'main', side_effect=effects) as summarize, \
                     patch.object(worker, 'session_lock', side_effect=lambda: nullcontext()), \
                     patch.object(run_recent, 'model_turn', side_effect=lambda *a, **k: nullcontext()), \
                     patch('sys.argv', ['run_recent.py', '--days', '3']), \
                     redirect_stdout(io.StringIO()):
                    status = run_recent.run()
                self.assertEqual(status, int(fail_first))
                self.assertEqual(connect.call_count, 2 if fail_first else 1)
                self.assertIs(summarize.call_args_list[0].kwargs['connection'], first)
                self.assertIs(summarize.call_args_list[1].kwargs['connection'], second if fail_first else first)
                first.close.assert_called_once()
                scan.close.assert_called_once()
