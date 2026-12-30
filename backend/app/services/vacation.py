"""Vacation mode: no vacuuming and low heating while away, both back for the return.

The vacuum schedule is changed once, when the vacation is saved: the days away
become ordinary deleted-day overrides and the return gets one clean a few hours
ahead, all of which can be edited afterwards like any other override.

The heating is changed once at departure (every valve to the vacation
temperature, remembering what each was on) and once a few hours before the
return (back to what was remembered). Each step is flagged done in the database
when every valve took it, so a restart neither skips nor repeats it, and a
valve the gateway could not reach is simply tried again on the next round.

While away, the living room lights come on in the evening and go off again
(vacation_lights_on/off), so the flat looks lived in. Only the switch moments
are acted on, so the lights can still be used from the app in between; outside
a vacation the lights are never touched.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta

import aiosqlite

from app.core.config import settings
from app.services import shelly_trv, wiz_lights
from app.services.vacuum_scheduler import get_cleaning_time_for_date

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 60


def parse(at: str) -> datetime:
    return datetime.fromisoformat(at)


def restore_at(end_at: datetime) -> datetime:
    return end_at - timedelta(hours=settings.vacation_preheat_hours)


def welcome_clean_at(end_at: datetime) -> datetime:
    return end_at - timedelta(hours=settings.vacation_vacuum_lead_hours)


async def plan_vacuum(
    start_at: datetime,
    end_at: datetime,
    clean_time_for: Callable[[str], Awaitable[str | None]],
) -> list[tuple[str, str | None]]:
    """The overrides to write: (date, clean time), or (date, None) to delete the day.

    Every clean that would fall while away is deleted, and the day of the
    welcome clean gets that clean instead of its usual one. A clean on the
    departure day before leaving is left alone.
    """
    welcome = welcome_clean_at(end_at)
    plan: list[tuple[str, str | None]] = []
    day = start_at.date()
    while day <= welcome.date():
        d = day.isoformat()
        if day == welcome.date():
            if welcome >= start_at:
                plan.append((d, welcome.strftime("%H:%M")))
        else:
            clean = await clean_time_for(d)
            if clean and datetime.combine(day, datetime.strptime(clean, "%H:%M").time()) >= start_at:
                plan.append((d, None))
        day += timedelta(days=1)
    return plan


async def apply_vacuum_plan(db: aiosqlite.Connection, start_at: datetime, end_at: datetime) -> None:
    plan = await plan_vacuum(start_at, end_at, lambda d: get_cleaning_time_for_date(db, d))
    for d, clean_time in plan:
        await db.execute(
            """
            INSERT INTO vacuum_overrides (date, clean_time, deleted) VALUES (?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET clean_time=excluded.clean_time, deleted=excluded.deleted
            """,
            (d, clean_time, 0 if clean_time else 1),
        )


async def clear_vacuum_overrides(db: aiosqlite.Connection, from_date: date, to_date: date) -> None:
    """Back to the shift-based schedule for these days, as when a trip is called off."""
    await db.execute(
        "DELETE FROM vacuum_overrides WHERE date BETWEEN ? AND ?",
        (from_date.isoformat(), to_date.isoformat()),
    )


def heating_step(vacation: dict, now: datetime) -> str | None:
    """'lower', 'restore' or None for what this vacation's heating needs now."""
    start_at, end_at = parse(vacation["start_at"]), parse(vacation["end_at"])
    back_on = restore_at(end_at)
    if not vacation["lowered"]:
        return "lower" if start_at <= now < back_on else None
    if not vacation["restored"] and now >= back_on:
        return "restore"
    return None


async def _set_all(targets: dict[str, float]) -> bool:
    ok = True
    for room, target in targets.items():
        try:
            await shelly_trv.set_target(room, target)
        except (shelly_trv.TrvError, KeyError) as e:
            logger.warning("Vacation: could not set %s to %.1f °C: %s", room, target, e)
            ok = False
    return ok


async def _lower(db: aiosqlite.Connection, vacation: dict) -> None:
    snapshot = json.loads(vacation["snapshot"])
    if not snapshot:
        snapshot = {
            t["room"]: t["target_temperature"]
            for t in shelly_trv.get_thermostats()
            if t["target_temperature"] is not None
        }
        if not snapshot:
            return  # No valve status yet (just started up); next round.
        await db.execute(
            "UPDATE vacations SET snapshot = ? WHERE id = ?",
            (json.dumps(snapshot), vacation["id"]),
        )
        await db.commit()
    low = settings.vacation_low_c
    if await _set_all({room: low for room in snapshot}):
        await db.execute("UPDATE vacations SET lowered = 1 WHERE id = ?", (vacation["id"],))
        await db.commit()
        logger.info("Vacation %s: heating lowered to %.1f °C", vacation["id"], low)


async def _restore(db: aiosqlite.Connection, vacation: dict) -> None:
    snapshot = json.loads(vacation["snapshot"])
    if await _set_all(snapshot):
        await db.execute("UPDATE vacations SET restored = 1 WHERE id = ?", (vacation["id"],))
        await db.commit()
        logger.info("Vacation %s: heating restored to %s", vacation["id"], snapshot)


async def check_heating(db: aiosqlite.Connection, now: datetime) -> None:
    rows = await db.execute_fetchall("SELECT * FROM vacations WHERE restored = 0")
    for row in rows:
        vacation = dict(row)
        step = heating_step(vacation, now)
        if step == "lower":
            await _lower(db, vacation)
        elif step == "restore":
            await _restore(db, vacation)


def lights_wanted(vacations: list[dict], now: datetime) -> bool | None:
    """Whether the vacation lights should be on now, or None when nobody is away."""
    if not any(parse(v["start_at"]) <= now < parse(v["end_at"]) for v in vacations):
        return None
    on = datetime.strptime(settings.vacation_lights_on, "%H:%M").time()
    off = datetime.strptime(settings.vacation_lights_off, "%H:%M").time()
    return on <= now.time() < off


# What the lights were last switched to by this loop. Only a change is sent, so
# the lights stay usable from the app between the switch moments; after a
# restart the current state is sent once.
_lights_sent: bool | None = None


async def check_lights(db: aiosqlite.Connection, now: datetime) -> None:
    global _lights_sent
    rows = await db.execute_fetchall("SELECT start_at, end_at FROM vacations")
    wanted = lights_wanted([dict(r) for r in rows], now)
    if wanted is None or wanted == _lights_sent:
        _lights_sent = wanted
        return
    room = settings.vacation_lights_room
    try:
        await wiz_lights.set_room(room, on=wanted)
    except (wiz_lights.WizError, KeyError) as e:
        logger.warning("Vacation: could not switch the %s lights: %s", room, e)
        return  # Tried again next round.
    _lights_sent = wanted
    logger.info("Vacation: %s lights %s", room, "on" if wanted else "off")


async def run_vacation_loop() -> None:
    heating = bool(settings.shelly_gateway_host and shelly_trv.trv_rooms())
    lights = settings.vacation_lights_room in wiz_lights.light_rooms()
    if not heating and not lights:
        return
    while True:
        try:
            async with aiosqlite.connect(settings.database_path) as db:
                db.row_factory = aiosqlite.Row
                now = datetime.now()
                if heating:
                    await check_heating(db, now)
                if lights:
                    await check_lights(db, now)
        except Exception:
            logger.exception("Vacation check failed")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
