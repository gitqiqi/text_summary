import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from retry_queue import record_failure, record_success, load_pending, deferred


class RetryQueueTests(unittest.TestCase):
    def test_persistent_cooldown_is_input_specific_and_resolved_after_success(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ', {
            'SUMMARY_RETRY_FILE':str(Path(folder)/'queue.jsonl'), 'SUMMARY_FAILURE_COOLDOWN_HOURS':'24'}):
            pending = {}
            now = datetime.now(timezone.utc)
            with patch('retry_queue.time.time', return_value=100):
                record_failure(pending, session_id='s', input_hash='h', anchor_id=123,
                    start=now, end=now, meta={'finish_reason':'length', 'duration_ms':5000}, error_type='OutputLengthError')
            with patch('retry_queue.time.time', return_value=200):
                self.assertTrue(deferred(load_pending(), 's', 'h'))
                self.assertFalse(deferred(load_pending(), 's', 'new-input'))
            with patch('retry_queue.time.time', return_value=100+86401):
                self.assertFalse(deferred(load_pending(), 's', 'h'))
            record_success(pending, 's', 'h')
            self.assertEqual(load_pending()[('s','h')]['status'], 'resolved')
            self.assertFalse(deferred(load_pending(), 's', 'h'))
