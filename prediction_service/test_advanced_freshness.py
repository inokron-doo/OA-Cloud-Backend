"""Advanced (plug-in) model: needs only ADVANCED_MIN_POINTS fresh readings and starts from
their mean. The simple model still needs prediction_min_points. Run: python test_advanced_freshness.py"""
import pandas as pd

from app.services import forecast_engine as fe

SETTINGS = {"prediction_forecast_hours": 6, "prediction_min_points": 30}


class FlatRate:
    name = "test"
    cross_offset_percent = 0.0

    def rate(self, level, hour_local, thi):
        return 2.0


def history(levels, newest_age_min=5, step_min=5):
    now = pd.Timestamp.now(tz="UTC")
    n = len(levels)
    return [{"time": (now - pd.Timedelta(minutes=newest_age_min + step_min * (n - 1 - i))).isoformat(),
             "numeric_value": v} for i, v in enumerate(levels)]


def test_advanced_runs_with_three_fresh_readings_from_their_mean():
    out = fe.generate_feed_forecast(history([30.0, 27.0, 24.0]), [], SETTINGS, rate_model=FlatRate())
    assert out["status"] == "success", out["status"]
    assert out["forecast"] and out["current_level_percent"] == 27.0, out.get("current_level_percent")
    assert abs(out["forecast"][0]["level_percent"] - 27.0) < 0.6, out["forecast"][0]


def test_advanced_needs_three_readings():
    out = fe.generate_feed_forecast(history([30.0, 27.0]), [], SETTINGS, rate_model=FlatRate())
    assert out["status"] == "insufficient_data"


def test_advanced_needs_the_three_within_an_hour():
    out = fe.generate_feed_forecast(history([30.0, 27.0, 24.0], step_min=40), [], SETTINGS, rate_model=FlatRate())
    assert out["status"] == "insufficient_data"
    out = fe.generate_feed_forecast(history([30.0, 27.0, 24.0], newest_age_min=70), [], SETTINGS, rate_model=FlatRate())
    assert out["status"] == "insufficient_data"


def test_simple_model_still_needs_min_points():
    out = fe.generate_feed_forecast(history([30.0, 27.0, 24.0]), [], SETTINGS)
    assert out["status"] == "insufficient_data"
    out = fe.generate_feed_forecast(history([60.0 - i for i in range(30)]), [], SETTINGS)
    assert out["status"] == "success" and out["current_level_percent"] == 31.0, (out["status"], out.get("current_level_percent"))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
