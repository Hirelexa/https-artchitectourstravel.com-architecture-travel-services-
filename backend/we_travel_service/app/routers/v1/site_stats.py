from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas
from ...crud import SiteStatsCRUD
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()


# Public — the trips website fetches these unauthenticated.
@router.get("", response_model=schemas.SiteStatsResponse)
def get_site_stats(db: Session = Depends(get_db)):
    return SiteStatsCRUD.get(db)


# CRM-only — manually entered by an admin, never derived from trip/booking data.
@router.put("", response_model=schemas.SiteStatsResponse)
def update_site_stats(
    data: schemas.SiteStatsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return SiteStatsCRUD.update(db, data.model_dump(exclude_none=True))
