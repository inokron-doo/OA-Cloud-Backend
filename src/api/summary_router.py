import logging
import traceback
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.utils.utils import get_current_user

summary_router = APIRouter()
logger = logging.getLogger(__name__)


@summary_router.get(
    "/feed/summary",
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "feeding_location_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
                        "location_name": "North trough",
                        "thresholds": {"low_feed_percent": 20, "heat_stress_thi": 72},
                        "days": [{"date": "2026-11-10", "empty_hours": 1.5, "feed_data_hours": 24.0,
                                  "heat_hours": 0.0, "climate_data_hours": 24.0}],
                        "totals": {"empty_hours": 12.5, "days_with_empty": 6, "heat_hours": 0.0},
                        "rhythm": [{"hour": 7, "rate_pct_per_h": 4.1, "data_hours": 30.0}],
                        "feedings": [{"name": "Evening", "time_start": "18:30", "time_end": "20:00"}]
                    }
                }
            }
        }
    },
)
async def get_feed_summary(
    location_id: str = Query(..., description="feeding_location_id"),
    days: int = Query(30, ge=1, le=90, description="number of whole local days"),
    end_date: Optional[date] = Query(None, description="last day of the window (local date), default today"),
    current_user: dict = Depends(get_current_user),
):
    """Daily summary of one feeding location for the Analysis page.

    Per local day (Europe/Ljubljana): hours with the feed level below the low threshold and
    hours with the barn THI at or above the heat-stress threshold. Over the window: the average
    feed-fall rate by hour of day (eating rhythm) with the scheduled feeding windows. Thresholds come
    from the alert settings (location override, else global).
    """
    try:
        from src.utils.db import PGDB
        from src.services.feed_summary import load_summary

        db = PGDB()
        location = db.get_feeding_location_by_id(location_id)
        if not location:
            raise HTTPException(status_code=404, detail="Feeding location not found")
        return load_summary(db, location, days, end_date)
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Failed to build feed summary")
