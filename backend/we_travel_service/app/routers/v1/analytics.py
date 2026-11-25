from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas
from ...services import AnalyticsService
from ...middleware.auth import require_admin, require_staff
from ...models import User

router = APIRouter()


# Client feedback 26/11 (dashboard D4): the dashboard payload keeps the legacy
# DashboardStats keys (the Reports page reads them) and adds real figures.
class DashboardRevenueByCurrency(BaseModel):
    currency: str
    total: float          # received, net of refunds
    gross: float
    refunded: float
    this_month: float     # by paid_at, current calendar month (UTC)
    today: float
    count: int


class DashboardDeparture(BaseModel):
    kind: str                       # "departure" (Tour row) | "trip" (dated trip, no departure row)
    tour_id: Optional[str] = None
    trip_id: Optional[str] = None
    title: Optional[str] = None
    destination: Optional[str] = None
    cover_image: Optional[str] = None
    departure_date: Optional[str] = None
    return_date: Optional[str] = None
    status: Optional[str] = None    # departure status (scheduled, confirmed, ...)
    trip_status: Optional[str] = None  # draft | active | past | upcoming (Catalogue)
    booked: Optional[int] = None
    capacity: Optional[int] = None


class DashboardTransaction(BaseModel):
    id: str
    source: str                     # "payment" | "mot"
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    product: Optional[str] = None
    product_kind: Optional[str] = None  # trip | tour | payment_link | mot
    amount: float
    refunded_amount: float = 0.0
    currency: str
    method: Optional[str] = None
    status: Optional[str] = None
    paid_at: Optional[str] = None


class DashboardOverview(schemas.DashboardStats):
    regular_bookings: int = 0
    mot_bookings: int = 0
    revenue_currency: Optional[str] = None
    revenue_by_currency: List[DashboardRevenueByCurrency] = []
    upcoming_departures: List[DashboardDeparture] = []
    recent_transactions: List[DashboardTransaction] = []
    generated_at: Optional[datetime] = None


@router.get("/dashboard", response_model=DashboardOverview)
def dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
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
