"""Optional rate-model plug-in for the feed forecast.

The open-source service forecasts with the simple day/night rate model in
forecast_engine.py. A deployment can mount a folder with its own rate model and
enable it for selected feeding locations:

    ADVANCED_MODEL_DIR=/models/advanced          folder containing model.py
    ADVANCED_MODEL_LOCATIONS=<id>,<id>           feeding_location_ids, or "*" for all

model.py must define `load(model_dir) -> model`, where the returned object has
    rate(level_percent, hour_local, thi) -> float   consumption rate in %/h
    cross_offset_percent: float                     low_at is read where the curve
                                                    reaches threshold + this offset
    name: str                                       short label for logs/responses

If the folder is missing, the module fails to load, or the location is not
listed, the simple model is used. Nothing in this module depends on what the
plug-in contains.
"""

from __future__ import annotations

import importlib.util
import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

MODEL_DIR_ENV = "ADVANCED_MODEL_DIR"
MODEL_LOCATIONS_ENV = "ADVANCED_MODEL_LOCATIONS"
MODEL_FILE = "model.py"

_cache: dict[str, Any] = {}


def _enabled_locations() -> set[str]:
    raw = os.getenv(MODEL_LOCATIONS_ENV, "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def _load(model_dir: str) -> Optional[Any]:
    if model_dir in _cache:
        return _cache[model_dir]

    model = None
    path = os.path.join(model_dir, MODEL_FILE)
    try:
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("advanced_rate_model", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            model = module.load(model_dir)
            logger.info("Advanced rate model loaded from %s (%s)", model_dir, getattr(model, "name", "?"))
        else:
            logger.warning("%s set but %s not found; using the simple model", MODEL_DIR_ENV, path)
    except Exception as exc:  # a broken plug-in must never break forecasting
        logger.error("Advanced rate model failed to load from %s: %s", model_dir, exc)
        model = None

    _cache[model_dir] = model
    return model


def get_rate_model(feeding_location_id: Optional[str]) -> Optional[Any]:
    """The plug-in model for this feeding location, or None for the simple model."""
    model_dir = os.getenv(MODEL_DIR_ENV, "").strip()
    if not model_dir or not feeding_location_id:
        return None
    locations = _enabled_locations()
    if "*" not in locations and str(feeding_location_id) not in locations:
        return None
    return _load(model_dir)
