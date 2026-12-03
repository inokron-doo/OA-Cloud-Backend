"""Hiding a feeding location resolves its active alerts; showing it or renaming does not."""
import asyncio
import importlib
from unittest import mock

import src.utils.db as dbmod
from src.api.base_models import FeedingLocationUpdate

# PGDB() opens a connection pool on construction; the router builds one at import.
with mock.patch.object(dbmod, "PGDB", mock.MagicMock()):
    br = importlib.import_module("src.api.barns_router")


class FakeDB:
    def __init__(self):
        self.cleared = []

    def get_feeding_location_by_id(self, fl_id):
        return {"feeding_location_id": fl_id}

    def update_feeding_location(self, feeding_location_id, name=None, is_hidden=None):
        return {"feeding_location_id": feeding_location_id, "name": name}

    def clear_alerts(self, **kw):
        self.cleared.append(kw)
        return 3


def run(coro):
    return asyncio.run(coro)


def test_visibility_hide_resolves_active_alerts():
    fake = FakeDB()
    with mock.patch.object(br, "db", fake):
        out = run(br.set_feeding_location_visibility("fl-1", hidden=True, current_user={}))
    assert fake.cleared == [{"feeding_location_id": "fl-1", "status": "active"}]
    assert out["resolved_alerts"] == 3


def test_visibility_show_resolves_nothing():
    fake = FakeDB()
    with mock.patch.object(br, "db", fake):
        out = run(br.set_feeding_location_visibility("fl-1", hidden=False, current_user={}))
    assert fake.cleared == [] and out["resolved_alerts"] == 0


def test_update_hide_resolves_and_rename_does_not():
    fake = FakeDB()
    with mock.patch.object(br, "db", fake):
        hid = run(br.update_feeding_location("fl-2", FeedingLocationUpdate(is_hidden=True), current_user={}))
        ren = run(br.update_feeding_location("fl-2", FeedingLocationUpdate(name="Jasli 1"), current_user={}))
    assert fake.cleared == [{"feeding_location_id": "fl-2", "status": "active"}]
    assert hid["resolved_alerts"] == 3 and ren["resolved_alerts"] == 0
