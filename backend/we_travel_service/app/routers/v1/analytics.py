from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas
from ...services import AnalyticsService
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


@router.get("/dashboard", response_model=schemas.DashboardStats)
def dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AnalyticsService.get_dashboard_stats(db)


@router.get("/revenue", response_model=schemas.RevenueStats)
def revenue_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return AnalyticsService.get_revenue_stats(db)


@router.get("/bookings", response_model=schemas.BookingStats)
def booking_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return AnalyticsService.get_booking_stats(db)
