"""Admin: site settings (company details, team notification recipients,
automatic reminders switch, reviews order) — client feedback 27/10 B2–B4.

GET /settings/reminders/upcoming?days=60
GET /settings/{key}          → {"key", "value"}
PUT /settings/{key}  {value} → {"key", "value"}
Mounted with the Admin Portal (staff) guard in app.py.
"""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import site_settings as ss

router = APIRouter()


@router.get("/reminders/upcoming")
def upcoming(days: int = 60, db: Session = Depends(get_db)):
    days = max(1, min(int(days or 60), 365))
    return {"data": ss.upcoming_reminders(db, days)}


@router.get("/{key}")
def read_setting(key: str, db: Session = Depends(get_db)):
    if key not in ss.DEFAULTS:
        raise HTTPException(status_code=404, detail="Unknown setting")
    return {"key": key, "value": ss.get_setting(db, key)}


@router.put("/{key}")
def write_setting(key: str, payload: dict = Body(...), db: Session = Depends(get_db)):
    if key not in ss.DEFAULTS:
        raise HTTPException(status_code=404, detail="Unknown setting")
    value = payload.get("value") if isinstance(payload, dict) and "value" in payload else payload
    try:
        return {"key": key, "value": ss.set_setting(db, key, value if isinstance(value, dict) else {})}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
