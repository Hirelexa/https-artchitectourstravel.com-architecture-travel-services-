from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, services
from ...middleware.auth import get_current_user, CurrentUser

router = APIRouter()


@router.get("", response_model=schemas.DashboardResponse)
def get_dashboard(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return services.build_dashboard(db)
