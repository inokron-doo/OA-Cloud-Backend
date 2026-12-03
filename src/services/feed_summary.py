"""Daily summary of one feeding location for the Analysis page.

Three parts, all computed from data already in the database:
- hours per day with the feed level below the low threshold (empty trough)
- hours per day with the barn THI at or above the heat-stress threshold
- eating rhythm: average feed-fall rate by local hour of day, with the scheduled feeding windows

`compute_summary` is pure (no database), `load_summary` fetches the inputs.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd
from psycopg2.extras import RealDictCursor

TIMEZONE = "Europe/Ljubljana"
MAX_GAP_MIN = 30          # a gap between readings longer than this counts as "no data", not as empty or full
RHYTHM_STEP_MIN = 15      # eating rhythm works on 15-min medians, so sensor noise on single readings cancels out
MAX_STEP_PCT = 15.0       # a 15-min change bigger than this is a fill or feed moved by hand, not eating
HISTORY_LEAD_DAYS = 3     # extra feed history before the window, to know the feed state at its start
DEFAULT_LOW_FEED_PCT = 20.0
DEFAULT_HEAT_THI = 72.0


def _thi(temperature: float, humidity: float) -> float:
    """NRC formula, the same as the SQL in db.py."""
    return (1.8 * temperature + 32) - (0.55 - 0.0055 * humidity) * (1.8 * temperature - 26)


def _intervals(df: pd.DataFrame, max_gap_min: float) -> pd.DataFrame:
    """Each reading with the time until the next one; gaps over max_gap_min get zero duration."""
    df = df.sort_values("time").reset_index(drop=True)
    nxt = df["time"].shift(-1)
    dt_h = (nxt - df["time"]).dt.total_seconds() / 3600.0
    df["dt_h"] = dt_h.where(dt_h <= max_gap_min / 60.0, 0.0).fillna(0.0)
    return df


def _daily_hours(df: pd.DataFrame, flag: pd.Series, tz: ZoneInfo) -> tuple[dict, dict]:
    """Hours with data and hours with the flag set, per local date of the reading."""
    local_date = df["time"].dt.tz_convert(tz).dt.date
    covered = df["dt_h"].groupby(local_date).sum().to_dict()
    flagged = df["dt_h"].where(flag, 0.0).groupby(local_date).sum().to_dict()
    return covered, flagged


def compute_summary(feed: pd.DataFrame, climate: pd.DataFrame, schedules: list[dict],
                    low_pct: float, heat_thi: float, start: datetime, end: datetime,
                    tz_name: str = TIMEZONE) -> dict:
    """feed: time (tz-aware UTC), value. climate: time, temperature, humidity, thi (any may be null).
    Readings before `start` are used only to establish the low-feed state at the start of the window."""
    tz = ZoneInfo(tz_name)
    first_day, last_day = start.astimezone(tz).date(), (end - timedelta(seconds=1)).astimezone(tz).date()
    all_days = [first_day + timedelta(days=i) for i in range((last_day - first_day).days + 1)]

    feed = feed.dropna(subset=["value"])
    feed = feed[(feed["value"] >= 0) & (feed["value"] <= 100)]
    feed = feed.groupby("time", as_index=False)["value"].mean().sort_values("time")

    win = _intervals(feed[(feed["time"] >= start) & (feed["time"] < end)].copy(), MAX_GAP_MIN)
    feed_cov, empty = _daily_hours(win, win["value"] < low_pct, tz) if len(win) else ({}, {})

    clim = climate.copy()
    if len(clim):
        clim["thi"] = clim["thi"].where(clim["thi"].notna(),
                                        _thi(clim["temperature"], clim["humidity"]))
        clim = clim.dropna(subset=["thi"])
        clim = clim[(clim["time"] >= start) & (clim["time"] < end)]
        clim = clim.groupby("time", as_index=False)["thi"].mean()
    clim = _intervals(clim, MAX_GAP_MIN) if len(clim) else clim
    clim_cov, heat = _daily_hours(clim, clim["thi"] >= heat_thi, tz) if len(clim) else ({}, {})

    days = [{
        "date": d.isoformat(),
        "empty_hours": round(float(empty.get(d, 0.0)), 2),
        "feed_data_hours": round(float(feed_cov.get(d, 0.0)), 2),
        "heat_hours": round(float(heat.get(d, 0.0)), 2),
        "climate_data_hours": round(float(clim_cov.get(d, 0.0)), 2),
    } for d in all_days]

    # Eating rhythm: net fall per 15-min step of the median level, by local hour of day, only while there is
    # feed above the low threshold. Small rises count (they are noise and cancel small falls); steps over
    # MAX_STEP_PCT (fills, push-ups) are left out.
    r = feed[(feed["time"] >= start) & (feed["time"] < end)].set_index("time")["value"]
    rhythm = []
    if len(r) > 1:
        step = r.resample(f"{RHYTHM_STEP_MIN}min").median()
        fall = step - step.shift(-1)
        ok = fall.notna() & (fall.abs() <= MAX_STEP_PCT) & (step > low_pct)  # an empty trough cannot fall
        hour = pd.Series(step.index.tz_convert(tz).hour, index=step.index)
        g = pd.DataFrame({"hour": hour[ok], "fall": fall[ok]}).groupby("hour")["fall"].agg(["sum", "count"])
        step_h = RHYTHM_STEP_MIN / 60.0
        for h in range(24):
            if h in g.index and g.loc[h, "count"] > 0:
                rate = max(0.0, float(g.loc[h, "sum"]) / (float(g.loc[h, "count"]) * step_h))
                rhythm.append({"hour": h, "rate_pct_per_h": round(rate, 2),
                               "data_hours": round(float(g.loc[h, "count"]) * step_h, 1)})
            else:
                rhythm.append({"hour": h, "rate_pct_per_h": None, "data_hours": 0.0})

    feedings = [{
        "name": s.get("schedule_name"),
        "time_start": s["time_start"].strftime("%H:%M") if s.get("time_start") else None,
        "time_end": s["time_end"].strftime("%H:%M") if s.get("time_end") else None,
    } for s in schedules if s.get("is_active", True)]

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "timezone": tz_name,
        "thresholds": {"low_feed_percent": low_pct, "heat_stress_thi": heat_thi},
        "days": days,
        "totals": {
            "empty_hours": round(sum(d["empty_hours"] for d in days), 1),
            "days_with_empty": sum(d["empty_hours"] > 0 for d in days),
            "heat_hours": round(sum(d["heat_hours"] for d in days), 1),
            "days_with_heat": sum(d["heat_hours"] > 0 for d in days),
            "days_with_feed_data": sum(d["feed_data_hours"] > 0 for d in days),
            "days_with_climate_data": sum(d["climate_data_hours"] > 0 for d in days),
        },
        "rhythm": rhythm,
        "feedings": feedings,
    }


def window(days: int, end_date: Optional[date], tz_name: str = TIMEZONE) -> tuple[datetime, datetime]:
    """[start, end) covering `days` whole local days ending with end_date (default today)."""
    tz = ZoneInfo(tz_name)
    last = end_date or datetime.now(tz).date()
    end = datetime.combine(last + timedelta(days=1), time(0), tz)
    start = datetime.combine(last - timedelta(days=days - 1), time(0), tz)
    return start, end


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_summary(db, location: dict, days: int, end_date: Optional[date]) -> dict:
    """Fetch the inputs for one feeding location and compute the summary."""
    fl_id = str(location["feeding_location_id"])
    barn_id = str(location["barn_id"]) if location.get("barn_id") else None
    start, end = window(days, end_date)
    history_from = start - timedelta(days=HISTORY_LEAD_DAYS)

    low_pct = _as_float(db.get_threshold_value("low_feed_percent", barn_id=barn_id, feeding_location_id=fl_id,
                                               default=DEFAULT_LOW_FEED_PCT), DEFAULT_LOW_FEED_PCT)
    heat_thi = _as_float(db.get_threshold_value("heat_stress_thi_threshold", barn_id=barn_id, feeding_location_id=fl_id,
                                                default=DEFAULT_HEAT_THI), DEFAULT_HEAT_THI)

    with db.get_connection_context() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT time, numeric_value AS value FROM telemetry_readings
                   WHERE feeding_location_id = %s AND reading_kind = 'feed_level_percentage'
                     AND time >= %s AND time < %s""",
                (fl_id, history_from, end))
            feed = pd.DataFrame(cur.fetchall(), columns=["time", "value"])
            climate = pd.DataFrame(columns=["time", "temperature", "humidity", "thi"])
            if barn_id:
                cur.execute(
                    """SELECT time, temperature, humidity, thi FROM telemetry_readings
                       WHERE barn_id = %s AND reading_kind = 'climate' AND temperature IS NOT NULL
                         AND time >= %s AND time < %s""",
                    (barn_id, start, end))
                climate = pd.DataFrame(cur.fetchall(), columns=["time", "temperature", "humidity", "thi"])
            cur.execute(
                """SELECT schedule_name, time_start, time_end, is_active FROM feeding_schedules
                   WHERE feeding_location_id = %s AND coalesce(array_length(days_of_week, 1), 0) > 0""",
                (fl_id,))
            schedules = cur.fetchall()

    for df in (feed, climate):
        if len(df):
            df["time"] = pd.to_datetime(df["time"], utc=True)
            for c in df.columns:
                if c != "time":
                    df[c] = pd.to_numeric(df[c], errors="coerce")
    if not len(feed):
        feed = pd.DataFrame({"time": pd.Series(dtype="datetime64[ns, UTC]"), "value": pd.Series(dtype=float)})

    out = compute_summary(feed, climate, schedules, low_pct, heat_thi, start, end)
    out.update({"feeding_location_id": fl_id, "location_name": location.get("name"), "barn_id": barn_id})
    return out
