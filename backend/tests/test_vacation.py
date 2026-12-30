"""Vacation mode: which vacuum days change, and when the heating is lowered and restored."""

import asyncio
import json
from datetime import datetime

import aiosqlite
import pytest

from app.core.database import SCHEMA_SQL
from app.services import shelly_trv, vacation


def plan(start: str, end: str, clean: str | None = "21:30"):
    async def clean_time_for(_d: str) -> str | None:
        return clean

    return asyncio.run(
        vacation.plan_vacuum(datetime.fromisoformat(start), datetime.fromisoformat(end), clean_time_for)
    )


def test_days_away_are_deleted_and_the_return_gets_a_clean_three_hours_ahead():
    assert plan("2026-12-20T10:00", "2026-12-23T17:00") == [
        ("2026-12-20", None),
        ("2026-12-21", None),
        ("2026-12-22", None),
        ("2026-12-23", "14:00"),
    ]


def test_a_clean_before_leaving_is_kept():
    assert plan("2026-12-20T22:00", "2026-12-22T17:00")[0] == ("2026-12-21", None)


def test_an_early_return_cleans_the_evening_before():
    # Home at 01:00: the clean is at 22:00 the day before, and the return
    # day keeps its usual clean.
    assert plan("2026-12-20T10:00", "2026-12-22T01:00") == [
        ("2026-12-20", None),
        ("2026-12-21", "22:00"),
    ]


def test_a_day_with_no_clean_is_left_alone():
    assert plan("2026-12-20T10:00", "2026-12-22T17:00", clean=None) == [("2026-12-22", "14:00")]


def step(lowered: int, restored: int, now: str) -> str | None:
    v = {
        "start_at": "2026-12-20T10:00",
        "end_at": "2026-12-23T17:00",
        "lowered": lowered,
        "restored": restored,
    }
    return vacation.heating_step(v, datetime.fromisoformat(now))


def test_heating_steps():
    assert step(0, 0, "2026-12-20T09:59") is None
    assert step(0, 0, "2026-12-20T10:00") == "lower"
    assert step(1, 0, "2026-12-23T12:59") is None
    assert step(1, 0, "2026-12-23T13:00") == "restore"
    assert step(1, 1, "2026-12-23T13:00") is None


def test_ending_a_trip_early_restores_at_once():
    # "End now" sets end_at to now, so the preheat point is already past.
    v = {"start_at": "2026-12-20T10:00", "end_at": "2026-12-21T10:00", "lowered": 1, "restored": 0}
    assert vacation.heating_step(v, datetime.fromisoformat("2026-12-21T10:00")) == "restore"


def test_a_trip_too_short_to_lower_never_touches_the_heating():
    assert step(0, 0, "2026-12-23T13:00") is None


@pytest.fixture
def valves(monkeypatch):
    targets = {"Living room": 20.0, "Bedroom": 17.0}
    unreachable: set[str] = set()

    async def set_target(room, target_c):
        if room in unreachable:
            raise shelly_trv.TrvError("connect_failed")
        targets[room] = target_c

    monkeypatch.setattr(shelly_trv, "set_target", set_target)
    monkeypatch.setattr(
        shelly_trv,
        "get_thermostats",
        lambda: [{"room": r, "target_temperature": t} for r, t in targets.items()],
    )
    return targets, unreachable


def run_checks(*nows: str) -> dict:
    async def go():
        async with aiosqlite.connect(":memory:") as db:
            db.row_factory = aiosqlite.Row
            await db.executescript(SCHEMA_SQL)
            await db.execute(
                "INSERT INTO vacations (start_at, end_at) VALUES ('2026-12-20T10:00', '2026-12-23T17:00')"
            )
            for now in nows:
                await vacation.check_heating(db, datetime.fromisoformat(now))
            return dict((await db.execute_fetchall("SELECT * FROM vacations"))[0])

    return asyncio.run(go())


def test_lowers_then_restores_what_each_room_was_on(valves):
    targets, _ = valves
    row = run_checks("2026-12-20T10:00")
    assert targets == {"Living room": 12.0, "Bedroom": 12.0}
    assert row["lowered"] == 1 and json.loads(row["snapshot"]) == {"Living room": 20.0, "Bedroom": 17.0}

    targets.update({"Living room": 20.0, "Bedroom": 17.0})
    row = run_checks("2026-12-20T10:00", "2026-12-21T10:00", "2026-12-23T13:00")
    assert targets == {"Living room": 20.0, "Bedroom": 17.0}
    assert row["restored"] == 1


def test_an_unreachable_valve_is_tried_again_without_retaking_the_snapshot(valves):
    targets, unreachable = valves
    unreachable.add("Bedroom")

    async def go():
        async with aiosqlite.connect(":memory:") as db:
            db.row_factory = aiosqlite.Row
            await db.executescript(SCHEMA_SQL)
            await db.execute(
                "INSERT INTO vacations (start_at, end_at) VALUES ('2026-12-20T10:00', '2026-12-23T17:00')"
            )
            await vacation.check_heating(db, datetime(2026, 12, 20, 10, 0))
            first = dict((await db.execute_fetchall("SELECT * FROM vacations"))[0])
            unreachable.clear()
            await vacation.check_heating(db, datetime(2026, 12, 20, 10, 1))
            second = dict((await db.execute_fetchall("SELECT * FROM vacations"))[0])
            return first, second

    first, second = asyncio.run(go())
    assert first["lowered"] == 0
    assert second["lowered"] == 1
    # Living room was already at 12 by the second round; the snapshot still has 20.
    assert json.loads(second["snapshot"]) == {"Living room": 20.0, "Bedroom": 17.0}
    assert targets == {"Living room": 12.0, "Bedroom": 12.0}


def test_vacation_lights_are_on_from_eight_to_eleven_while_away():
    trip = [{"start_at": "2026-12-20T10:00", "end_at": "2026-12-23T17:00"}]
    wanted = lambda at: vacation.lights_wanted(trip, datetime.fromisoformat(at))
    assert wanted("2026-12-19T21:00") is None  # not away yet: lights left alone
    assert wanted("2026-12-21T19:59") is False
    assert wanted("2026-12-21T20:00") is True
    assert wanted("2026-12-21T22:59") is True
    assert wanted("2026-12-21T23:00") is False
    assert wanted("2026-12-23T21:00") is None  # back home
