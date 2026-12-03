"""Feeding rules count a rise, not any change; a changed schedule removes the future events of its
previous version. Run from the backend root: python -m pytest -q src/services/test_feeding_changes.py"""
import asyncio
import importlib
from datetime import datetime, time, timezone
from unittest import mock
from zoneinfo import ZoneInfo

import src.utils.db as dbmod
from src.services.rules import event_rules as er

with mock.patch.object(dbmod, "PGDB", mock.MagicMock()):
    gen_mod = importlib.import_module("src.services.feeding_event_generator")

TZ = ZoneInfo("Europe/Ljubljana")


def test_feed_rise_counts_rises_only():
    assert er.feed_rise([60, 50, 40, 30, 20, 10]) == 0           # a fast fall is not a feeding
    assert er.feed_rise([10, 10, 60, 10, 10]) == 0               # one stray high reading is not either
    assert er.feed_rise([1, 1, 1, 88, 89, 90]) >= 87             # a fill
    assert er.feed_rise([5, 5, 90, 85, 80, 75]) >= 75            # a fill that is already being eaten


class FakeDB:
    def __init__(self, values): self.values = values
    def get_feed_level_window(self, *a): return [{"numeric_value": v} for v in self.values]
    def get_recent_alert_for_location(self, *a): return None


def run_unexpected(values):
    out = []
    async def emit(a): out.append(a)
    now = datetime(2026, 11, 23, 13, 0, tzinfo=timezone.utc)
    asyncio.run(er.check_unexpected_feeding(FakeDB(values), emit, {"barn_id": "b"}, {"feeding_location_id": "fl", "name": "X"},
                                            [], 25, 60, 120, now, TZ))
    return out


def test_unexpected_feeding_ignores_falls():
    assert run_unexpected([60, 50, 43, 36, 30, 27, 25, 23, 22, 20, 18, 16]) == []
    assert len(run_unexpected([1, 1, 1, 1, 88, 89, 90, 90])) == 1


def run_missed(values):
    out = []
    async def emit(a): out.append(a)
    sched = {"feeding_location_id": "fl", "is_active": True, "days_of_week": [0, 1, 2, 3, 4, 5, 6],
             "time_start": "16:30", "time_end": "19:00"}
    now = datetime(2026, 11, 23, 19, 30, tzinfo=TZ).astimezone(timezone.utc)
    asyncio.run(er.check_missed_feeding(FakeDB(values), emit, {"barn_id": "b"}, {"feeding_location_id": "fl", "name": "X"},
                                        [sched], 25, 6, now, TZ))
    return out


def test_missed_feeding_is_not_hidden_by_a_fall():
    assert len(run_missed([70, 60, 50, 40, 30, 20])) == 1        # level only fell: the feeding was missed
    assert run_missed([5, 5, 90, 88, 86, 85]) == []              # a fill happened


class FakeCursor:
    def __init__(self, rows): self.rows, self.deleted = rows, None
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params):
        if sql.strip().startswith("DELETE"): self.deleted = params[0]
    def fetchall(self): return self.rows


class FakeConn:
    def __init__(self, cur): self.cur = cur
    def cursor(self, **k): return self.cur
    def commit(self): pass
    def rollback(self): pass


def test_delete_future_feeding_events_matches_old_time_weekday_and_future_only():
    utc = timezone.utc
    rows = [
        {"id": "past", "start_datetime": datetime(2026, 11, 22, 18, 30, tzinfo=utc)},
        {"id": "today-old", "start_datetime": datetime(2026, 11, 23, 18, 30, tzinfo=utc)},
        {"id": "today-new", "start_datetime": datetime(2026, 11, 23, 16, 30, tzinfo=utc)},
        {"id": "tue-old", "start_datetime": datetime(2026, 11, 24, 18, 30, tzinfo=utc)},
    ]
    cur = FakeCursor(rows)
    fake_self = mock.Mock(); fake_self.get_connection_context = lambda: mock.MagicMock(__enter__=lambda s: FakeConn(cur), __exit__=lambda *a: False)
    n = dbmod.PGDB.delete_future_feeding_events(fake_self, "b", "t", "Feeding - Mlekarice", time(18, 30), [0, 1, 2, 3, 4, 5, 6],
                                                datetime(2026, 11, 23, 15, 56))
    assert n == 2 and cur.deleted == ["today-old", "tue-old"]
    cur2 = FakeCursor(rows)
    fake_self.get_connection_context = lambda: mock.MagicMock(__enter__=lambda s: FakeConn(cur2), __exit__=lambda *a: False)
    assert dbmod.PGDB.delete_future_feeding_events(fake_self, "b", "t", "Feeding - Mlekarice", time(18, 30), [0],   # Mondays only
                                                   datetime(2026, 11, 23, 15, 56)) == 1 and cur2.deleted == ["today-old"]


def test_remove_future_events_uses_the_previous_schedule_version():
    g = gen_mod.FeedingEventGenerator.__new__(gen_mod.FeedingEventGenerator)
    g.db = mock.Mock(); g.db.delete_future_feeding_events.return_value = 7; g.feeding_activity_type_id = "t"
    old = {"barn_id": "b", "location_name": "Mlekarice", "time_start": time(18, 30), "days_of_week": [0, 1, 2, 3, 4, 5, 6],
           "schedule_name": "Večerna runda"}
    assert asyncio.run(g.remove_future_events(old)) == 7
    args = g.db.delete_future_feeding_events.call_args.args
    assert args[:5] == ("b", "t", "Feeding - Mlekarice", time(18, 30), [0, 1, 2, 3, 4, 5, 6])
