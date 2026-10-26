from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import PublicTourCRUD, trip_to_public_list_item, trip_to_public_detail

router = APIRouter()


def _split_csv(value: Optional[str]) -> Optional[list]:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


@router.get("", response_model=schemas.PublicTourListResponse)
def list_public_tours(
    slugs: Optional[str] = None,
    city: Optional[str] = None,
    limit: Optional[int] = None,
    page: Optional[int] = None,
    site: Optional[str] = None,
    source: Optional[str] = None,
    lang: Optional[str] = None,
    db: Session = Depends(get_db),
):
    trips, total, page, limit = PublicTourCRUD.list_public_trips(
        db, slugs=_split_csv(slugs), city=city, limit=limit, page=page, site=site, source=source
    )
    data = [
        trip_to_public_list_item(t, PublicTourCRUD.related_slugs(db, t), db)
        for t in trips
    ]
    if lang:
        from ...utils.translator import translate_trip_list_item
        from ...utils.trip_translation import get_ready_overlay
        translated = []
        for t, item in zip(trips, data):
            # Prefer the version translated once at publish time; fall back to the
            # on-the-fly translator for trips with no stored translation yet.
            overlay = get_ready_overlay(db, t.id, lang, list_only=True)
            if overlay:
                item = {**item, **overlay}
            else:
                item = translate_trip_list_item(db, item, lang)
            translated.append(item)
        data = translated
    return {"data": data, "meta": {"total": total, "page": page, "limit": limit}}


@router.get(
    "/{slug}",
    response_model=schemas.PublicTourDetail,
    responses={404: {"description": "Tour not found"}},
)
def get_public_tour(slug: str, site: Optional[str] = None, lang: Optional[str] = None, db: Session = Depends(get_db)):
    trip = PublicTourCRUD.get_public_trip_by_slug(db, slug, site=site)
    if trip is None:
        return JSONResponse(status_code=404, content={"error": "Tour not found"})
    detail = trip_to_public_detail(trip, PublicTourCRUD.related_slugs(db, trip), db)
    if lang:
        from ...utils.trip_translation import get_ready_overlay
        overlay = get_ready_overlay(db, trip.id, lang)
        if overlay:
            # Stored translation (generated once at publish); non-translatable
            # fields stay live from the trip row.
            detail = {**detail, **overlay}
            if not overlay.get("postBookingTasks") and detail.get("postBookingTasks"):
                from ...utils.translator import translate_post_booking_tasks
                detail["postBookingTasks"] = translate_post_booking_tasks(db, detail["postBookingTasks"], lang)
        else:
            from ...utils.translator import translate_trip_detail
            detail = translate_trip_detail(db, detail, lang)
    return detail

