from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import require_auth
from app.core.database import get_db
from app.models.vacation import VacationCreate, VacationResponse
from app.services.vacation import apply_vacuum_plan, clear_vacuum_overrides, parse

router = APIRouter(prefix="/vacations", tags=["vacations"])

COLUMNS = "id, start_at, end_at"


@router.get("", response_model=list[VacationResponse])
async def list_vacations(start: str, end: str, db=Depends(get_db)):
    """Vacations overlapping the days start..end."""
    rows = await db.execute_fetchall(
        f"SELECT {COLUMNS} FROM vacations WHERE substr(start_at, 1, 10) <= ? "
        "AND substr(end_at, 1, 10) >= ? ORDER BY start_at",
        (end, start),
    )
    return [dict(r) for r in rows]


@router.post("", response_model=VacationResponse, status_code=201)
async def create_vacation(body: VacationCreate, db=Depends(get_db), _=Depends(require_auth)):
    overlap = await db.execute_fetchall(
        "SELECT id FROM vacations WHERE start_at < ? AND end_at > ?",
        (body.end_at, body.start_at),
    )
    if overlap:
        raise HTTPException(409, "Overlaps another vacation")
    cursor = await db.execute(
        "INSERT INTO vacations (start_at, end_at) VALUES (?, ?)", (body.start_at, body.end_at)
    )
    await apply_vacuum_plan(db, parse(body.start_at), parse(body.end_at))
    await db.commit()
    return {"id": cursor.lastrowid, "start_at": body.start_at, "end_at": body.end_at}


@router.delete("/{vacation_id}", status_code=204)
async def delete_vacation(vacation_id: int, db=Depends(get_db), _=Depends(require_auth)):
    rows = await db.execute_fetchall("SELECT * FROM vacations WHERE id = ?", (vacation_id,))
    if not rows:
        raise HTTPException(404, "Vacation not found")
    vacation = rows[0]
    now = datetime.now()
    end_at = parse(vacation["end_at"])
    if end_at > now:
        # Called off: the vacuum goes back to its usual schedule from today.
        start_day = max(parse(vacation["start_at"]).date(), date.today())
        await clear_vacuum_overrides(db, start_day, end_at.date())
    if vacation["lowered"] and not vacation["restored"]:
        # Away right now: end the trip here, and the vacation loop puts the
        # heating back on its next round.
        await db.execute(
            "UPDATE vacations SET end_at = ? WHERE id = ?",
            (now.strftime("%Y-%m-%dT%H:%M"), vacation_id),
        )
    else:
        await db.execute("DELETE FROM vacations WHERE id = ?", (vacation_id,))
    await db.commit()
