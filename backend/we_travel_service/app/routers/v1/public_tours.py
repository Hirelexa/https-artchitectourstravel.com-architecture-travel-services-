from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import (
    PublicTourCRUD, trip_to_public_list_item, trip_to_public_detail, strip_catalogue_dates,
    is_tour_trip, stored_language_text,
)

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
    upcoming: Optional[bool] = None,
    db: Session = Depends(get_db),
):
    """Public trips. ``upcoming=true`` (client feedback 02/12 §1.4, "Next
    departures") returns only the trips with a scheduled departure after today
    (Europe/Madrid) — see app/next_departures.py — soonest first, each with
    ``nextDepartureDate`` / ``nextReturnDate`` and only its future departures.
    Without it the response is unchanged."""
    if upcoming:
        return _upcoming_tours(db, _split_csv(slugs), city, limit, page, site, source, lang)
    trips, total, page, limit = PublicTourCRUD.list_public_trips(
        db, slugs=_split_csv(slugs), city=city, limit=limit, page=page, site=site, source=source
    )
    return {"data": _list_items(db, trips, lang), "meta": {"total": total, "page": page, "limit": limit}}


def _upcoming_tours(db: Session, slugs, city, limit, page, site, source, lang):
    from ...next_departures import (
        PublicUpcomingTourListResponse, apply_to_item, company_today, select_upcoming,
    )

    # Filter (and sort) on the trip rows first, paginate after: a page never
    # holds a trip without a future departure, and only the kept trips are
    # serialized / translated.
    trips, _, _, _ = PublicTourCRUD.list_public_trips(db, slugs=slugs, city=city, site=site, source=source)
    today = company_today()
    picked = select_upcoming(trips, today)
    total = len(picked)
    if page is not None:
        page = max(page, 1)
        limit = limit or 20
        picked = picked[(page - 1) * limit: (page - 1) * limit + limit]
    elif limit is not None:
        picked = picked[:limit]
    data = _list_items(db, [trip for trip, _ in picked], lang)
    data = [apply_to_item(item, trip, nxt, today) for item, (trip, nxt) in zip(data, picked)]
    body = PublicUpcomingTourListResponse(data=data, meta={"total": total, "page": page, "limit": limit})
    return JSONResponse(content=jsonable_encoder(body))


# Prices are not text: the live values always win over a stored / on-the-fly
# translation (the stored overlay keeps the price of its publish date, and
# originalPrice / clubPrice are never translated) — client feedback 05/12 C1.
_PRICE_KEYS = ("price", "originalPrice", "clubPrice", "priceDisplay")


def _live_prices(item: dict) -> dict:
    return {k: item[k] for k in _PRICE_KEYS if k in item}


def _list_items(db: Session, trips: list, lang: Optional[str]) -> list:
    data = [
        trip_to_public_list_item(t, PublicTourCRUD.related_slugs(db, t), db)
        for t in trips
    ]
    if lang:
        from ...utils.translator import translate_trip_list_item
        from ...utils.trip_translation import get_ready_overlay
        translated = []
        for t, item in zip(trips, data):
            live_prices = _live_prices(item)
            if not is_tour_trip(t):
                # Prefer the version translated once at publish time; fall back to the
                # on-the-fly translator for trips with no stored translation yet.
                overlay = get_ready_overlay(db, t.id, lang, list_only=True)
                if overlay:
                    item = {**item, **overlay}
                else:
                    item = translate_trip_list_item(db, item, lang)
            # Original / staff-written text of this language (never a machine
            # translation) goes on top. Tours are never machine translated:
            # without such a text they keep the English one (§3.1, audit 30/11 B5).
            own = stored_language_text(t, lang, list_only=True)
            if own:
                item = {**item, **own}
            translated.append(strip_catalogue_dates({**item, **live_prices}))
        data = translated
    return data


@router.get(
    "/{slug}",
    response_model=schemas.PublicTourDetail,
    responses={404: {"description": "Tour not found"}},
)
def get_public_tour(
    slug: str,
    site: Optional[str] = None,
    lang: Optional[str] = None,
    preview: Optional[str] = None,
    db: Session = Depends(get_db),
):
    if preview:
        # Signed admin preview link (platform tests 25/11 #1.5): also returns a
        # draft / private trip, but only the trip the token was issued for.
        trip = _preview_trip(db, slug, preview)
        if trip is not None:
            detail = public_detail_for(db, trip, lang)
            detail["isPreview"] = True
            return JSONResponse(
                content=jsonable_encoder(schemas.PublicTourDetail(**detail)),
                headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
            )
    trip = PublicTourCRUD.get_public_trip_by_slug(db, slug, site=site)
    if trip is None:
        return JSONResponse(status_code=404, content={"error": "Tour not found"})
    return public_detail_for(db, trip, lang)


def _preview_trip(db: Session, slug: str, token: str):
    from ...trip_preview import verify_preview_token
    from ... import models

    trip_id = verify_preview_token(token)
    if not trip_id:
        return None
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if trip is None or (trip.slug and trip.slug != slug and trip.id != slug):
        return None
    return trip


def public_detail_for(db: Session, trip, lang: Optional[str] = None) -> dict:
    """Public trip payload, translated when ``lang`` is given (shared by the
    trip page and the generated programme PDF)."""
    detail = trip_to_public_detail(trip, PublicTourCRUD.related_slugs(db, trip), db)
    overlay = None
    if lang:
        live_prices = _live_prices(detail)
        if not is_tour_trip(trip):
            from ...utils.trip_translation import get_ready_overlay
            overlay = get_ready_overlay(db, trip.id, lang)
            if overlay:
                # Stored translation (generated once at publish); non-translatable
                # fields stay live from the trip row. (postBookingTasks is no
                # longer served publicly, so it isn't translated here — B6.)
                detail = {**detail, **overlay}
            else:
                from ...utils.translator import translate_trip_detail
                detail = translate_trip_detail(db, detail, lang)
            # Rich text and custom paragraphs are not part of older stored
            # overlays: translate them here (text between tags, markup kept).
            if detail.get("descriptionHtml") and not (overlay or {}).get("descriptionHtml"):
                from ...utils.rich_text import translate_html
                detail["descriptionHtml"] = translate_html(db, detail["descriptionHtml"], lang)
            if detail.get("customParagraphs") and not (overlay or {}).get("customParagraphs"):
                from ...utils.translator import translate_custom_paragraphs
                detail["customParagraphs"] = translate_custom_paragraphs(db, detail["customParagraphs"], lang)
        # Original / staff-written text of this language on top; tours without
        # one keep the English text, never a machine translation (§3.1, B5).
        own = stored_language_text(trip, lang)
        if own:
            detail = {**detail, **own}
        detail = strip_catalogue_dates({**detail, **live_prices})
    return detail


def _pdf_lang(lang: Optional[str]) -> str:
    code = (lang or "en").strip().lower()
    return {"esp": "es", "spanish": "es", "fra": "fr", "french": "fr", "eng": "en", "english": "en"}.get(code, code[:2] or "en")


def programme_pdf_bytes(db: Session, slug: str, lang: Optional[str] = None, site: Optional[str] = "trip") -> Optional[bytes]:
    """Generated programme PDF for a public trip, or None if the trip isn't public."""
    from ...programme_pdf import cached_programme_pdf

    trip = PublicTourCRUD.get_public_trip_by_slug(db, slug, site=site)
    if trip is None:
        return None
    code = _pdf_lang(lang)
    detail = public_detail_for(db, trip, None if code == "en" else code)
    stamp = getattr(trip, "updated_at", None)
    key = f"{trip.id}:{code}:{stamp.isoformat() if stamp else ''}"
    return cached_programme_pdf(key, detail, code)


@router.get("/{slug}/programme.pdf", responses={404: {"description": "Tour not found"}})
def get_public_programme_pdf(slug: str, lang: Optional[str] = None, site: Optional[str] = "trip", db: Session = Depends(get_db)):
    """Programme PDF generated from the trip page content (used when no PDF was
    uploaded for the language). Linked from the email-gated download."""
    from fastapi.responses import Response

    data = programme_pdf_bytes(db, slug, lang, site)
    if data is None:
        return JSONResponse(status_code=404, content={"error": "Tour not found"})
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{slug}-programme-{_pdf_lang(lang)}.pdf"',
            "Cache-Control": "public, max-age=900",
        },
    )

