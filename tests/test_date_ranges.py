import unittest
from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytz

from src import task
from src.date_ranges import month_bounds


class _FakeTask:
    def __init__(self, description: str, due: datetime):
        self._description = description
        self._due = due

    def get_status(self):
        return task.Status.Pending

    def get_due(self):
        return self._due

    def get_description(self):
        return self._description


class _FakeReplica:
    def __init__(self, tasks: dict[str, _FakeTask]):
        self._tasks = tasks

    def all_tasks(self):
        return self._tasks

    def get_task(self, uuid_):
        return self._tasks[uuid_]


class MonthBoundsTests(unittest.TestCase):
    def test_december_includes_december_31_and_excludes_next_month(self):
        timezone = ZoneInfo("America/New_York")
        start, end = month_bounds(datetime(2026, 12, 18, 12, tzinfo=timezone))
        december_31 = datetime(2026, 12, 31, 23, 59, tzinfo=timezone)
        january_1 = datetime(2027, 1, 1, tzinfo=timezone)

        self.assertLessEqual(start, december_31)
        self.assertLess(december_31, end)
        self.assertEqual(end, january_1)

    def test_february_bounds_account_for_leap_year(self):
        timezone = ZoneInfo("America/New_York")
        start, end = month_bounds(datetime(2024, 2, 15, 12, tzinfo=timezone))
        february_29 = datetime(2024, 2, 29, 23, 59, tzinfo=timezone)

        self.assertEqual(start, datetime(2024, 2, 1, tzinfo=timezone))
        self.assertLess(february_29, end)
        self.assertEqual(end, datetime(2024, 3, 1, tzinfo=timezone))

    def test_month_bounds_use_the_timezone_offset_for_each_boundary(self):
        timezone = ZoneInfo("America/New_York")
        start, end = month_bounds(datetime(2026, 3, 15, 12, tzinfo=timezone))

        self.assertEqual(start.utcoffset().total_seconds(), -5 * 60 * 60)
        self.assertEqual(end.utcoffset().total_seconds(), -4 * 60 * 60)

    def test_month_bounds_use_pytz_offset_for_each_boundary(self):
        timezone = pytz.timezone("America/New_York")
        reference = timezone.localize(datetime(2026, 3, 15, 12))
        start, end = month_bounds(reference)

        self.assertEqual(start.utcoffset().total_seconds(), -5 * 60 * 60)
        self.assertEqual(end.utcoffset().total_seconds(), -4 * 60 * 60)

    def test_task_list_pending_uses_half_open_december_bounds(self):
        ny_tz = pytz.timezone("America/New_York")
        start, end = month_bounds(ny_tz.localize(datetime(2026, 12, 18, 12)))

        fake_tasks = {
            "nov-30-late": _FakeTask(
                "Nov 30 late EST",
                datetime(2026, 12, 1, 4, 59, 59, tzinfo=dt_timezone.utc),
            ),
            "dec-1-start": _FakeTask(
                "Dec 1 start EST",
                datetime(2026, 12, 1, 5, 0, 0, tzinfo=dt_timezone.utc),
            ),
            "dec-31-late": _FakeTask(
                "Dec 31 late EST",
                datetime(2027, 1, 1, 4, 59, 59, tzinfo=dt_timezone.utc),
            ),
            "jan-1-start": _FakeTask(
                "Jan 1 start EST",
                datetime(2027, 1, 1, 5, 0, 0, tzinfo=dt_timezone.utc),
            ),
        }

        with patch.object(task, "_new_replica", return_value=_FakeReplica(fake_tasks)):
            result = task.task_list_pending(start, end)

        self.assertEqual(
            [t.get_description() for t in result],
            ["Dec 1 start EST", "Dec 31 late EST"],
        )


if __name__ == "__main__":
    unittest.main()