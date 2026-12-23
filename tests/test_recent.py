import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from scripts.run_recent import date_window


class RecentWindowTests(unittest.TestCase):
    def test_three_complete_days_excludes_today(self):
        start, end = date_window(3, datetime(2026,12,23,19,30,tzinfo=ZoneInfo('Asia/Shanghai')))
        self.assertEqual(start.isoformat(), '2026-12-20T00:00:00+08:00')
        self.assertEqual(end.isoformat(), '2026-12-23T00:00:00+08:00')
        self.assertEqual(end-start,timedelta(days=3))

    def test_invalid_window_rejected(self):
        with self.assertRaises(ValueError):
            date_window(0,datetime.now())
