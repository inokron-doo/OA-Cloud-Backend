Prediction service for feed forecasts.

This is a **pure forecaster**: it returns the projected feed-level timeline
(`result.forecast`: `[{time, level_percent}]`), applied refills, and
`estimated_empty_at`. It no longer computes alerts — the main backend's unified
rule engine runs the same thresholds over this forecast timeline to emit predicted
alerts (`result.alerts` is always empty and is retained only for response-shape
compatibility).

Run locally:
- Create a .env with DATABASE_URL
- Install requirements
- Start: uvicorn app.main:app --host 0.0.0.0 --port 8015

The main backend should call this service internally.

## Rate model plug-in

The open-source forecast uses a simple model: day and night consumption rates from
the recent feed-level history, with a heat-stress (THI) multiplier. A deployment can
replace the per-step rate with its own model for selected feeding locations, without
changing this code:

- `ADVANCED_MODEL_DIR`: a mounted folder with `model.py`, which defines
  `load(model_dir)` returning an object with `rate(level_percent, hour_local, thi)`
  in %/h, `cross_offset_percent` and `name`.
- `ADVANCED_MODEL_LOCATIONS`: comma-separated `feeding_location_id`s that use it
  (`*` for all).

If the folder or the module is missing or fails to load, or a location is not
listed, the simple model is used. Refills, horizon and the response shape stay the
same. The response adds `model` (`simple` or `advanced`), `low_threshold_percent`
(from the request's optional `low_threshold_percent`, default 20), `low_offset_percent`
and `low_at`, the time the curve first reaches threshold + offset (offset 0 for the
simple model). The rule engine reads predicted low-feed alerts of `advanced`
locations at that offset and uses `low_at` as the predicted time.
