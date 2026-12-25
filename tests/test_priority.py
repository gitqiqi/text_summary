import fcntl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.run_recent import model_turn


class PriorityTests(unittest.TestCase):
    def test_history_waits_for_daily_and_releases_execution_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with open(root / '.summary_daily.lock', 'a') as daily:
                fcntl.flock(daily, fcntl.LOCK_EX)
                def release(_):
                    fcntl.flock(daily, fcntl.LOCK_UN)
                with patch('scripts.run_recent.time.sleep', side_effect=release) as sleep:
                    with model_turn(root, background=True):
                        sleep.assert_called_once()
                        with open(root / '.summary_work.lock', 'a') as other:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with open(root / '.summary_work.lock', 'a') as other:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_exception_releases_execution_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(RuntimeError):
                with model_turn(root):
                    raise RuntimeError('test')
            with open(root / '.summary_work.lock', 'a') as other:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
