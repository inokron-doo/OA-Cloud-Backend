from datetime import datetime, timedelta, timezone

from src.services.rules.engine import AlertEngine, PREDICTED_PAST_HOURS, PREDICTED_STALE_HOURS

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
expired = AlertEngine._predicted_expired


def test_current_prediction_is_kept():
    assert not expired({"predicted_for": NOW + timedelta(hours=5), "last_seen_at": NOW - timedelta(minutes=10)}, NOW)


def test_past_prediction_expires():
    row = {"predicted_for": NOW - timedelta(hours=PREDICTED_PAST_HOURS, minutes=1), "last_seen_at": NOW}
    assert expired(row, NOW)


def test_recently_past_prediction_is_kept():
    assert not expired({"predicted_for": NOW - timedelta(hours=1), "last_seen_at": NOW - timedelta(hours=1)}, NOW)


def test_stale_prediction_expires():
    row = {"predicted_for": NOW + timedelta(days=2), "last_seen_at": NOW - timedelta(hours=PREDICTED_STALE_HOURS, minutes=1)}
    assert expired(row, NOW)


def test_missing_times_are_kept():
    assert not expired({}, NOW)
