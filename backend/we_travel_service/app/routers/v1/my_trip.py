"""Public: a booking's private itinerary page data (QA 12/12 #1).

GET /api/v1/public/my-trip/{token}?lang=es → see app/my_trip.py.
No login: the signed token in the emailed link is the credential.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ...db_config import get_db
from ...my_trip import itinerary_for_token

router = APIRouter()

_NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex, nofollow"}


@router.get("/{token}")
def get_my_trip(token: str, lang: Optional[str] = Query(None, max_length=8), db: Session = Depends(get_db)):
    data = itinerary_for_token(db, token, lang)
    if data is None:
        return JSONResponse(status_code=404, content={"detail": "This trip link is not valid."}, headers=_NO_STORE)
    return JSONResponse(content=data, headers=_NO_STORE)
