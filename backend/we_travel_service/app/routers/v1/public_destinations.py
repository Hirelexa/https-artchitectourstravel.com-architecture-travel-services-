from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import PublicDestinationCRUD, destination_to_public_out

router = APIRouter()


def _split_csv(value: Optional[str]) -> Optional[list]:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


@router.get("", response_model=schemas.PublicDestinationListResponse)
def list_public_destinations(
    q: Optional[str] = None,
    country: Optional[str] = None,
    region: Optional[str] = None,
    slugs: Optional[str] = None,
    exclude: Optional[str] = None,
    limit: Optional[int] = None,
    page: Optional[int] = None,
    is_featured: Optional[bool] = None,
    destination_type: Optional[str] = None,
    lang: Optional[str] = None,
    db: Session = Depends(get_db),
):
    items, total, page, limit = PublicDestinationCRUD.list_public_destinations(
        db,
        q=q,
        country=country,
        region=region,
        slugs=_split_csv(slugs),
        exclude=exclude,
        limit=limit,
        page=page,
        is_featured=is_featured,
        destination_type=destination_type,
    )
    data = [destination_to_public_out(item) for item in items]
    if lang:
        from ...utils.translator import translate_destination
        data = [translate_destination(db, d, lang) for d in data]
    return {
        "data": data,
        "meta": {"total": total, "page": page, "limit": limit},
    }


@router.get("/regions", response_model=schemas.PublicRegionsResponse)
def list_public_regions(db: Session = Depends(get_db)):
    return {"data": PublicDestinationCRUD.list_public_regions(db)}


@router.get(
    "/{slug}",
    response_model=schemas.PublicDestinationOut,
    responses={404: {"description": "Destination not found"}},
)
def get_public_destination(slug: str, lang: Optional[str] = None, db: Session = Depends(get_db)):
    dest = PublicDestinationCRUD.get_public_destination_by_slug(db, slug)
    if dest is None:
        return JSONResponse(status_code=404, content={"error": "Destination not found"})
    detail = destination_to_public_out(dest)
    if lang:
        from ...utils.translator import translate_destination
        detail = translate_destination(db, detail, lang)
    return detail

