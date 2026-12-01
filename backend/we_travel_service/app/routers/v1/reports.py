"""Unified reports (client feedback 26/11, plan items R2 and R3).

All endpoints are read-only, staff-only (`require_staff`: Master and Staff
users) and paged on the server (`skip` / `limit`, no fixed row cap).

GET /reports/transactions  ONE table for every money movement (R2)
GET /reports/bookings      regular + MOT bookings with customer and balances (R3)
GET /reports/travelers     one row per traveller (participants + MOT passengers) (R3)
GET /reports/packages      package and add-on sales counted from real bookings (R3)

Transactions: how the rows are built
------------------------------------
The table is a UNION ALL of four kinds of rows:

(a) `payments` rows (website payments, admin "record payment", payment-link
    payments), joined to bookings -> tours -> trips, trip_packages, users and
    payment_links. Customer = payment.customer_name/email, else the booking's
    customer (full_name, else first + last name), else the payment link's
    client (same fallback as services.PaymentAdminView._base).
    status: paid (crud.PAID_STATUSES) / failed (failed, cancelled, expired, or
    still pending on a cancelled booking) / pending.
    due_date: the payment link's expiry date, else the date the payment was
    requested (created_at); the deposit is due at booking.
(b) the OUTSTANDING balance of each regular booking that is not cancelled, as
    one scheduled row (this replaces "Upcoming Payments"):
        outstanding = total_price - collected - open pending payments
        collected   = paid payments net of refunds (bookings.deposit_paid
                      when the booking has no paid payment row)
    The open pending payments are left out because they already have their
    own row in (a). due_date = bookings.balance_due_date; status "overdue"
    once that date is past, otherwise "pending". Only rows with outstanding > 0.
(c) Make Your Own Trip installments: mot_payment_schedules joined to
    mot_bookings and mot_trip_configs (MOT money is not in `payments`).
    WAIVED rows are skipped, and so are unpaid rows of cancelled / draft MOT
    bookings. status: PAID -> paid, OVERDUE or past due -> overdue, else pending.
    method: open banking when mot_bookings.payment_provider says so, PayPal
    when a provider order id is stored, else bank transfer (MOT does not store
    the method the customer picked, so this is the best available guess).
(d) refunds, as NEGATIVE rows with status "refunded": one per `refunds` row
    (except failed / cancelled ones), or, for a payment with refunded_amount >
    0 and no refunds rows (refunds recorded by the Stripe webhook), one row for
    payments.refunded_amount. Refund date: refunds.created_at (added by
    reports_migrations; NULL for refunds made before it existed), else the
    payment's paid_at / created_at. `payments` has no updated_at column, so
    for older refunds the date shown is the payment date, not the refund date.

No double counting (bank transfers)
-----------------------------------
A website bank-transfer booking leaves a "pending" payment row; when the money
arrives the admin records it with "record payment", which creates a second,
"completed" row. A pending payment row is therefore HIDDEN when
  * the same booking has a paid payment with the same amount and currency
    created at the same time or later (the pending + completed pair), or
  * the booking is already fully collected (collected >= total_price).
The same rule decides which pending payments count as "open" in (b).
Paid rows keep their gross amount; refunds are separate negative rows, so
net collected = paid - refunded.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import (
    Date,
    DateTime,
    Float,
    Integer,
    String,
    and_,
    case,
    cast,
    column,
    distinct,
    exists,
    func,
    literal,
    not_,
    null,
    or_,
    select,
    table,
    type_coerce,
    union_all,
)
from sqlalchemy.orm import Session

from ... import models
from ...crud import PAID_STATUSES
from ...db_config import get_db
from ...middleware.auth import require_staff
from ...models import User

router = APIRouter()

EPS = 0.005
MAX_LIMIT = 1000
FAILED_PAYMENT_STATUSES = ("failed", "cancelled", "canceled", "expired")
FAILED_REFUND_STATUSES = ("failed", "cancelled", "canceled")
TX_STATUSES = ("paid", "pending", "overdue", "failed", "refunded")
TX_SOURCES = ("booking", "mot", "payment_link")
BOOKING_SOURCES = ("booking", "mot")

# `refunds.created_at` is added by reports_migrations and is not on the ORM
# model, so the refunds table is described here for the report query only.
_REFUNDS = table(
    "refunds",
    column("id", String),
    column("payment_id", String),
    column("amount", Float),
    column("status", String),
    column("created_at", DateTime(timezone=True)),
    schema=models.Refund.__table__.schema,
)


# ─── SQL helpers (Postgres in production, SQLite in the local test harness) ──
class _Sql:
    def __init__(self, db: Session):
        self.pg = db.get_bind().dialect.name == "postgresql"

    def as_date(self, expr):
        return cast(expr, Date) if self.pg else type_coerce(func.date(expr), Date)

    def month(self, expr):
        return func.to_char(expr, "YYYY-MM") if self.pg else func.strftime("%Y-%m", expr)


def _s(value: str):
    return literal(value, String)


def _lower_text(col):
    """Enum or text column as lower-case text (works for both enum labels)."""
    return func.lower(func.coalesce(cast(col, String), ""))


def _pstat(p):
    return func.lower(func.coalesce(p.c.status, ""))


def _user_name(u):
    full = func.nullif(func.trim(func.coalesce(u.c.full_name, "")), "")
    parts = func.nullif(
        func.trim(func.coalesce(u.c.first_name, "") + _s(" ") + func.coalesce(u.c.last_name, "")), ""
    )
    return func.coalesce(full, parts)


def _booking_ref(b):
    return _s("BK-") + func.upper(func.substr(b.c.id, 1, 8))


def _participant_count(b):
    bp = models.BookingParticipant.__table__.alias()
    return func.nullif(
        select(func.count(bp.c.id)).where(bp.c.booking_id == b.c.id).scalar_subquery(), 0
    )


def _has_paid_twin(p):
    """The pending half of a pending + completed pair (see module docstring)."""
    p2 = models.Payment.__table__.alias()
    return exists().where(
        p2.c.booking_id == p.c.booking_id,
        p2.c.id != p.c.id,
        _pstat(p2).in_(PAID_STATUSES),
        func.abs(func.coalesce(p2.c.amount, 0.0) - func.coalesce(p.c.amount, 0.0)) < EPS,
        func.upper(func.coalesce(p2.c.currency, "EUR")) == func.upper(func.coalesce(p.c.currency, "EUR")),
        p2.c.created_at >= p.c.created_at,
    )


def _pay_agg():
    """Per booking: money collected (net of refunds), open pending payments,
    and the currency / customer the payments were made with."""
    p = models.Payment.__table__.alias()
    ps = _pstat(p)
    is_paid = ps.in_(PAID_STATUSES)
    is_open = and_(not_(is_paid), not_(ps.in_(FAILED_PAYMENT_STATUSES)), not_(_has_paid_twin(p)))
    return (
        select(
            p.c.booking_id.label("booking_id"),
            func.sum(
                case(
                    (is_paid, func.coalesce(p.c.amount, 0.0) - func.coalesce(p.c.refunded_amount, 0.0)),
                    else_=0.0,
                )
            ).label("paid_net"),
            func.sum(case((is_open, func.coalesce(p.c.amount, 0.0)), else_=0.0)).label("open_pending"),
            func.sum(case((is_paid, 1), else_=0)).label("paid_count"),
            func.max(func.upper(func.nullif(p.c.currency, ""))).label("currency"),
            func.max(func.nullif(p.c.customer_name, "")).label("customer_name"),
            func.max(func.nullif(p.c.customer_email, "")).label("customer_email"),
        )
        .where(p.c.booking_id.isnot(None))
        .group_by(p.c.booking_id)
        .subquery()
    )


def _collected(b, pa):
    """Money kept for a booking: its paid payments net of refunds; for a
    booking with no paid payment row, the bookings.deposit_paid figure."""
    return case(
        (func.coalesce(pa.c.paid_count, 0) > 0, func.coalesce(pa.c.paid_net, 0.0)),
        else_=func.coalesce(b.c.deposit_paid, 0.0),
    )


def _booking_joins(base, b):
    t = models.Tour.__table__.alias()
    tr = models.Trip.__table__.alias()
    pk = models.TripPackage.__table__.alias()
    u = models.User.__table__.alias()
    pa = _pay_agg()
    frm = (
        base.outerjoin(t, t.c.id == b.c.tour_id)
        .outerjoin(tr, tr.c.id == t.c.trip_id)
        .outerjoin(pk, pk.c.id == b.c.package_id)
        .outerjoin(u, u.c.id == b.c.customer_id)
        .outerjoin(pa, pa.c.booking_id == b.c.id)
    )
    return frm, t, tr, pk, u, pa


def _payment_joins(p, base=None):
    """payments -> payment_links -> bookings -> tours/trips/packages/users."""
    l = models.PaymentLink.__table__.alias()
    b = models.Booking.__table__.alias()
    start = (base if base is not None else p).outerjoin(l, l.c.id == p.c.payment_link_id)
    start = start.outerjoin(b, b.c.id == func.coalesce(p.c.booking_id, l.c.booking_id))
    frm, t, tr, pk, u, pa = _booking_joins(start, b)
    return frm, l, b, tr, pk, u, pa


def _payment_common(p, l, b, tr, pk, u):
    return {
        "source": case((p.c.payment_link_id.isnot(None), _s("payment_link")), else_=_s("booking")),
        "customer_name": func.coalesce(func.nullif(p.c.customer_name, ""), _user_name(u), func.nullif(l.c.client_name, "")),
        "customer_email": func.coalesce(func.nullif(p.c.customer_email, ""), u.c.email, l.c.client_email),
        "product": func.coalesce(tr.c.title, func.nullif(l.c.tour_reference, ""), l.c.description),
        "package": pk.c.name,
        "pax": func.coalesce(b.c.pax_count, _participant_count(b)),
        "method": func.nullif(p.c.method, ""),
        "currency": func.upper(func.coalesce(func.nullif(p.c.currency, ""), "EUR")),
        "booking_ref": case((b.c.id.isnot(None), _booking_ref(b)), else_=func.nullif(l.c.tour_reference, "")),
        "booking_id": b.c.id,
        "trip_id": tr.c.id,
        "extra_json": null(),
    }


# ─── Transactions (R2) ────────────────────────────────────────────────────
TX_COLUMNS = {
    "id": String, "source": String, "customer_name": String, "customer_email": String,
    "product": String, "package": String, "pax": Integer, "method": String,
    "amount": Float, "currency": String, "status": String, "due_date": Date,
    "paid_date": DateTime(timezone=True), "booking_ref": String, "booking_id": String,
    "trip_id": String, "created_at": DateTime(timezone=True), "refunded_amount": Float,
    "extra_json": String,
}


def _arm(columns: dict, values: dict):
    return [type_coerce(values[k], typ).label(k) for k, typ in columns.items()]


def _transactions_union(sql: _Sql, today: date):
    arms = []

    # (a) payments
    p = models.Payment.__table__.alias()
    frm, l, b, tr, pk, u, pa = _payment_joins(p)
    ps = _pstat(p)
    is_paid = ps.in_(PAID_STATUSES)
    is_failed = ps.in_(FAILED_PAYMENT_STATUSES)
    booking_cancelled = _lower_text(b.c.status) == "cancelled"
    fully_collected = and_(
        func.coalesce(b.c.total_price, 0.0) > 0,
        _collected(b, pa) >= func.coalesce(b.c.total_price, 0.0) - EPS,
    )
    hidden = and_(
        not_(is_paid), not_(is_failed), b.c.id.isnot(None),
        or_(_has_paid_twin(p), fully_collected),
    )
    vals = _payment_common(p, l, b, tr, pk, u)
    vals.update({
        "id": p.c.id,
        "amount": func.coalesce(p.c.amount, 0.0),
        "status": case(
            (is_paid, _s("paid")),
            (is_failed, _s("failed")),
            (booking_cancelled, _s("failed")),
            else_=_s("pending"),
        ),
        "due_date": func.coalesce(sql.as_date(l.c.expires_at), sql.as_date(p.c.created_at)),
        "paid_date": case((is_paid, func.coalesce(p.c.paid_at, p.c.created_at)), else_=null()),
        "created_at": p.c.created_at,
        "refunded_amount": p.c.refunded_amount,
    })
    arms.append(select(*_arm(TX_COLUMNS, vals)).select_from(frm).where(not_(hidden)))

    # (b) outstanding balance of regular bookings (scheduled rows)
    b = models.Booking.__table__.alias()
    frm, t, tr, pk, u, pa = _booking_joins(b, b)
    outstanding = (
        func.coalesce(b.c.total_price, 0.0) - _collected(b, pa) - func.coalesce(pa.c.open_pending, 0.0)
    )
    vals = {
        "id": _s("balance-") + b.c.id,
        "source": _s("booking"),
        "customer_name": func.coalesce(_user_name(u), pa.c.customer_name),
        "customer_email": func.coalesce(u.c.email, pa.c.customer_email),
        "product": tr.c.title,
        "package": pk.c.name,
        "pax": func.coalesce(b.c.pax_count, _participant_count(b)),
        "method": null(),
        "amount": outstanding,
        "currency": func.coalesce(pa.c.currency, "EUR"),
        "status": case(
            (and_(b.c.balance_due_date.isnot(None), b.c.balance_due_date < today), _s("overdue")),
            else_=_s("pending"),
        ),
        "due_date": b.c.balance_due_date,
        "paid_date": null(),
        "booking_ref": _booking_ref(b),
        "booking_id": b.c.id,
        "trip_id": tr.c.id,
        "created_at": b.c.created_at,
        "refunded_amount": null(),
        "extra_json": null(),
    }
    arms.append(
        select(*_arm(TX_COLUMNS, vals)).select_from(frm).where(
            _lower_text(b.c.status) != "cancelled", outstanding > EPS
        )
    )

    # (c) MOT installments
    ms = models.MOTPaymentSchedule.__table__.alias()
    mb = models.MOTBooking.__table__.alias()
    mc = models.MOTTripConfig.__table__.alias()
    mu = models.User.__table__.alias()
    frm = (
        ms.join(mb, mb.c.id == ms.c.mot_booking_id)
        .outerjoin(mc, mc.c.id == mb.c.config_id)
        .outerjoin(mu, mu.c.id == mb.c.user_id)
    )
    ss = _lower_text(ms.c.status)
    mbs = _lower_text(mb.c.status)
    vals = {
        "id": _s("mot-") + ms.c.id,
        "source": _s("mot"),
        "customer_name": func.coalesce(func.nullif(mb.c.customer_name, ""), _user_name(mu)),
        "customer_email": func.coalesce(func.nullif(mb.c.customer_email, ""), mu.c.email),
        "product": func.coalesce(mc.c.title, _s("Make Your Own Trip")),
        "package": null(),
        "pax": mb.c.num_pax,
        "method": case(
            (mb.c.payment_provider == "globalpay_openbanking", _s("openbank")),
            (mb.c.stripe_payment_intent_id.isnot(None), _s("paypal")),
            else_=_s("bank"),
        ),
        "amount": func.coalesce(ms.c.amount, 0.0),
        "currency": func.upper(func.coalesce(func.nullif(ms.c.currency, ""), mb.c.currency, "EUR")),
        "status": case(
            (ss == "paid", _s("paid")),
            (ss == "overdue", _s("overdue")),
            (and_(ms.c.due_date.isnot(None), ms.c.due_date < today), _s("overdue")),
            else_=_s("pending"),
        ),
        "due_date": ms.c.due_date,
        "paid_date": case((ss == "paid", ms.c.paid_at), else_=null()),
        "booking_ref": mb.c.reference,
        "booking_id": mb.c.id,
        "trip_id": mb.c.config_id,
        "created_at": mb.c.created_at,
        "refunded_amount": null(),
        "extra_json": mb.c.selected_package_json,
    }
    arms.append(
        select(*_arm(TX_COLUMNS, vals)).select_from(frm).where(
            ss != "waived",
            or_(ss == "paid", not_(mbs.in_(("cancelled", "draft")))),
        )
    )

    # (e) payment links sent but not paid yet (a paid link has a payments row,
    # arm (a)). A link for an existing booking is left out: that money is
    # already the booking's outstanding balance, arm (b). Cancelled links are
    # withdrawn by the team, so they are not transactions.
    l = models.PaymentLink.__table__.alias()
    lb = models.Booking.__table__.alias()
    frm = l.outerjoin(lb, lb.c.id == l.c.booking_id)
    ls = _lower_text(l.c.status)
    link_due = sql.as_date(l.c.expires_at)
    vals = {
        "id": _s("link-") + l.c.id,
        "source": _s("payment_link"),
        "customer_name": func.nullif(l.c.client_name, ""),
        "customer_email": func.nullif(l.c.client_email, ""),
        "product": func.coalesce(func.nullif(l.c.tour_reference, ""), l.c.description),
        "package": null(),
        "pax": null(),
        "method": null(),
        "amount": func.coalesce(l.c.amount, 0.0),
        "currency": func.upper(func.coalesce(func.nullif(l.c.currency, ""), "EUR")),
        "status": case(
            (and_(ls == "pending", or_(link_due.is_(None), link_due >= today)), _s("pending")),
            else_=_s("failed"),
        ),
        "due_date": link_due,
        "paid_date": null(),
        "booking_ref": func.nullif(l.c.tour_reference, ""),
        "booking_id": null(),
        "trip_id": null(),
        "created_at": l.c.created_at,
        "refunded_amount": null(),
        "extra_json": null(),
    }
    arms.append(
        select(*_arm(TX_COLUMNS, vals)).select_from(frm).where(
            l.c.payment_id.is_(None),
            ls.in_(("pending", "expired", "failed")),
            lb.c.id.is_(None),
        )
    )

    # (d1) refunds rows
    r = _REFUNDS.alias()
    p = models.Payment.__table__.alias()
    frm, l, b, tr, pk, u, pa = _payment_joins(p, base=r.join(p, p.c.id == r.c.payment_id))
    refund_date = func.coalesce(r.c.created_at, p.c.paid_at, p.c.created_at)
    vals = _payment_common(p, l, b, tr, pk, u)
    vals.update({
        "id": _s("refund-") + r.c.id,
        "amount": -func.coalesce(r.c.amount, 0.0),
        "status": _s("refunded"),
        "due_date": null(),
        "paid_date": refund_date,
        "created_at": refund_date,
        "refunded_amount": null(),
    })
    arms.append(
        select(*_arm(TX_COLUMNS, vals)).select_from(frm).where(
            not_(func.lower(func.coalesce(r.c.status, "")).in_(FAILED_REFUND_STATUSES))
        )
    )

    # (d2) refunded_amount without refunds rows (e.g. Stripe webhook refunds)
    p = models.Payment.__table__.alias()
    r2 = _REFUNDS.alias()
    frm, l, b, tr, pk, u, pa = _payment_joins(p)
    refund_date = func.coalesce(p.c.paid_at, p.c.created_at)
    vals = _payment_common(p, l, b, tr, pk, u)
    vals.update({
        "id": _s("refund-p-") + p.c.id,
        "amount": -func.coalesce(p.c.refunded_amount, 0.0),
        "status": _s("refunded"),
        "due_date": null(),
        "paid_date": refund_date,
        "created_at": refund_date,
        "refunded_amount": null(),
    })
    arms.append(
        select(*_arm(TX_COLUMNS, vals)).select_from(frm).where(
            func.coalesce(p.c.refunded_amount, 0.0) > EPS,
            not_(
                exists().where(
                    r2.c.payment_id == p.c.id,
                    not_(func.lower(func.coalesce(r2.c.status, "")).in_(FAILED_REFUND_STATUSES)),
                )
            ),
        )
    )

    return union_all(*arms).subquery("tx")


def _csv(value: Optional[str]) -> list:
    return [v.strip().lower() for v in (value or "").split(",") if v.strip()]


def _date_conds(col, date_from: Optional[date], date_to: Optional[date], is_date: bool) -> list:
    conds = []
    if is_date:
        if date_from:
            conds.append(col >= date_from)
        if date_to:
            conds.append(col <= date_to)
    else:
        if date_from:
            conds.append(col >= datetime.combine(date_from, time.min))
        if date_to:
            conds.append(col < datetime.combine(date_to + timedelta(days=1), time.min))
    return conds


def _search_cond(q: Optional[str], *cols):
    q = (q or "").strip()
    if not q:
        return None
    # "/" as the LIKE escape character: no backslash quoting differences
    # between Postgres and SQLite.
    pattern = "%" + q.replace("/", "//").replace("%", "/%").replace("_", "/_") + "%"
    return or_(*[c.ilike(pattern, escape="/") for c in cols])


def _order(sort: Optional[str], sorts: dict, default: str, tiebreak):
    key = (sort or default).strip()
    desc = key.startswith("-")
    key = key.lstrip("-")
    if key not in sorts:
        key, desc = default.lstrip("-"), default.startswith("-")
    expr = sorts[key]
    first = expr.desc().nulls_last() if desc else expr.asc().nulls_last()
    return [first, tiebreak.desc() if desc else tiebreak.asc()]


def _iso(value):
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _money(value) -> float:
    return round(float(value or 0.0), 2)


def _json_name(raw) -> Optional[str]:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if isinstance(data, dict):
        name = data.get("name") or data.get("title")
        return str(name) if name else None
    return None


@router.get("/transactions")
def transactions_report(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    date_field: str = Query("due", pattern="^(due|paid|created)$"),
    status: Optional[str] = Query(None, description="Comma separated: paid,pending,overdue,failed,refunded"),
    method: Optional[str] = None,
    trip_id: Optional[str] = None,
    q: Optional[str] = Query(None, description="Customer name / email, booking reference or product"),
    source: str = Query("all", pattern="^(all|booking|mot|payment_link)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    sort: Optional[str] = Query(None, description="date, due_date, paid_date, created_at, amount, customer_name, product, status, method; prefix - for descending"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    sql = _Sql(db)
    tx = _transactions_union(sql, date.today())
    x = tx.c

    conds = []
    if source != "all":
        conds.append(x.source == source)
    statuses = [s for s in _csv(status) if s in TX_STATUSES]
    if statuses:
        conds.append(x.status.in_(statuses))
    if method and method.strip():
        conds.append(func.lower(func.coalesce(x.method, "")) == method.strip().lower())
    if trip_id:
        conds.append(x.trip_id == trip_id)
    search = _search_cond(q, x.customer_name, x.customer_email, x.booking_ref, x.product)
    if search is not None:
        conds.append(search)
    date_col = {"due": x.due_date, "paid": x.paid_date, "created": x.created_at}[date_field]
    conds += _date_conds(date_col, date_from, date_to, is_date=(date_field == "due"))

    sorts = {
        "date": func.coalesce(x.paid_date, x.due_date, x.created_at),
        "due_date": x.due_date, "paid_date": x.paid_date, "created_at": x.created_at,
        "amount": x.amount, "customer_name": func.lower(x.customer_name), "product": func.lower(x.product),
        "status": x.status, "method": x.method,
    }

    total = db.execute(select(func.count()).select_from(tx).where(*conds)).scalar() or 0
    rows = db.execute(
        select(*x).where(*conds).order_by(*_order(sort, sorts, "-date", x.id)).offset(skip).limit(limit)
    ).mappings().all()

    by_currency: dict = {}
    for cur, st, amount, count in db.execute(
        select(x.currency, x.status, func.sum(x.amount), func.count()).where(*conds).group_by(x.currency, x.status)
    ).all():
        bucket = by_currency.setdefault(cur or "EUR", {"paid": 0.0, "pending": 0.0, "overdue": 0.0, "refunded": 0.0, "failed": 0.0, "count": 0})
        if st in bucket:
            bucket[st] = _money(abs(amount or 0.0) if st == "refunded" else amount)
        bucket["count"] += int(count or 0)

    methods = sorted({
        m for (m,) in db.execute(select(distinct(x.method)).where(x.method.isnot(None))).all() if m
    }, key=str.lower)

    items = []
    for r in rows:
        items.append({
            "id": r["id"],
            "source": r["source"],
            "customer_name": r["customer_name"],
            "customer_email": r["customer_email"],
            "product": r["product"],
            "package": r["package"] or _json_name(r["extra_json"]),
            "pax": int(r["pax"]) if r["pax"] is not None else None,
            "method": r["method"],
            "amount": _money(r["amount"]),
            "currency": r["currency"] or "EUR",
            "status": r["status"],
            "due_date": _iso(r["due_date"]),
            "paid_date": _iso(r["paid_date"]),
            "booking_ref": r["booking_ref"],
            "booking_id": r["booking_id"],
            "trip_id": r["trip_id"],
            "created_at": _iso(r["created_at"]),
            "refunded_amount": _money(r["refunded_amount"]) if r["refunded_amount"] else 0.0,
        })

    return {"items": items, "total": int(total), "totals": {"by_currency": by_currency}, "methods": methods}


# ─── Bookings (R3) ────────────────────────────────────────────────────────
BOOKING_COLUMNS = {
    "id": String, "source": String, "booking_ref": String, "customer_name": String,
    "customer_email": String, "product": String, "trip_id": String, "package": String,
    "pax": Integer, "total": Float, "deposit": Float, "paid": Float, "balance": Float,
    "balance_due_date": Date, "currency": String, "status": String,
    "departure_date": DateTime(timezone=True), "created_at": DateTime(timezone=True),
    "extra_json": String,
}
_ACTIVE_BOOKING_STATUSES = ("confirmed", "completed", "paid_deposit", "fully_paid")


def _bookings_union():
    # regular bookings
    b = models.Booking.__table__.alias()
    frm, t, tr, pk, u, pa = _booking_joins(b, b)
    total = func.coalesce(b.c.total_price, 0.0)
    paid = _collected(b, pa)
    pd = models.Payment.__table__.alias()
    first_amount = (
        select(pd.c.amount)
        .where(pd.c.booking_id == b.c.id, not_(_pstat(pd).in_(FAILED_PAYMENT_STATUSES)))
        .order_by(pd.c.created_at.asc())
        .limit(1)
        .scalar_subquery()
    )
    regular = {
        "id": b.c.id,
        "source": _s("booking"),
        "booking_ref": _booking_ref(b),
        "customer_name": func.coalesce(_user_name(u), pa.c.customer_name),
        "customer_email": func.coalesce(u.c.email, pa.c.customer_email),
        "product": tr.c.title,
        "trip_id": tr.c.id,
        "package": pk.c.name,
        "pax": func.coalesce(b.c.pax_count, _participant_count(b)),
        "total": total,
        "deposit": first_amount,
        "paid": paid,
        "balance": case((total - paid > 0, total - paid), else_=0.0),
        "balance_due_date": b.c.balance_due_date,
        "currency": func.coalesce(pa.c.currency, "EUR"),
        "status": _lower_text(b.c.status),
        "departure_date": t.c.departure_date,
        "created_at": b.c.created_at,
        "extra_json": null(),
    }

    # Make Your Own Trip bookings
    mb = models.MOTBooking.__table__.alias()
    mc = models.MOTTripConfig.__table__.alias()
    mu = models.User.__table__.alias()
    ms = models.MOTPaymentSchedule.__table__.alias()
    next_due = (
        select(func.min(ms.c.due_date))
        .where(ms.c.mot_booking_id == mb.c.id, not_(_lower_text(ms.c.status).in_(("paid", "waived"))))
        .scalar_subquery()
    )
    mtotal = func.coalesce(mb.c.grand_total, 0.0)
    mpaid = func.coalesce(mb.c.paid_amount, 0.0)
    mot = {
        "id": mb.c.id,
        "source": _s("mot"),
        "booking_ref": mb.c.reference,
        "customer_name": func.coalesce(func.nullif(mb.c.customer_name, ""), _user_name(mu)),
        "customer_email": func.coalesce(func.nullif(mb.c.customer_email, ""), mu.c.email),
        "product": func.coalesce(mc.c.title, _s("Make Your Own Trip")),
        "trip_id": mb.c.config_id,
        "package": null(),
        "pax": mb.c.num_pax,
        "total": mtotal,
        "deposit": mb.c.deposit_amount,
        "paid": mpaid,
        "balance": case((mtotal - mpaid > 0, mtotal - mpaid), else_=0.0),
        "balance_due_date": next_due,
        "currency": func.upper(func.coalesce(func.nullif(mb.c.currency, ""), "EUR")),
        "status": _lower_text(mb.c.status),
        "departure_date": mb.c.start_date,
        "created_at": mb.c.created_at,
        "extra_json": mb.c.selected_package_json,
    }
    mfrm = mb.outerjoin(mc, mc.c.id == mb.c.config_id).outerjoin(mu, mu.c.id == mb.c.user_id)

    return union_all(
        select(*_arm(BOOKING_COLUMNS, regular)).select_from(frm),
        select(*_arm(BOOKING_COLUMNS, mot)).select_from(mfrm),
    ).subquery("bk")


@router.get("/bookings")
def bookings_report(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    date_field: str = Query("created", pattern="^(created|departure)$"),
    status: Optional[str] = Query(None, description="Comma separated booking statuses"),
    trip_id: Optional[str] = None,
    q: Optional[str] = None,
    source: str = Query("all", pattern="^(all|booking|mot)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    sort: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    sql = _Sql(db)
    bk = _bookings_union()
    x = bk.c

    conds = []
    if source != "all":
        conds.append(x.source == source)
    statuses = _csv(status)
    if statuses:
        conds.append(x.status.in_(statuses))
    if trip_id:
        conds.append(x.trip_id == trip_id)
    search = _search_cond(q, x.customer_name, x.customer_email, x.booking_ref, x.product)
    if search is not None:
        conds.append(search)
    date_col = x.created_at if date_field == "created" else x.departure_date
    conds += _date_conds(date_col, date_from, date_to, is_date=False)

    sorts = {
        "created_at": x.created_at, "departure_date": x.departure_date, "total": x.total,
        "paid": x.paid, "balance": x.balance, "balance_due_date": x.balance_due_date,
        "customer_name": func.lower(x.customer_name), "product": func.lower(x.product),
        "status": x.status, "booking_ref": x.booking_ref, "pax": x.pax,
    }
    total_count = db.execute(select(func.count()).select_from(bk).where(*conds)).scalar() or 0
    rows = db.execute(
        select(*x).where(*conds).order_by(*_order(sort, sorts, "-created_at", x.id)).offset(skip).limit(limit)
    ).mappings().all()

    by_status = {
        st: int(n) for st, n in db.execute(
            select(x.status, func.count()).where(*conds).group_by(x.status)
        ).all()
    }
    by_currency = {}
    for cur, n, tot, paid, bal in db.execute(
        select(x.currency, func.count(), func.sum(x.total), func.sum(x.paid), func.sum(x.balance))
        .where(*conds, x.status != "cancelled")
        .group_by(x.currency)
    ).all():
        by_currency[cur or "EUR"] = {"count": int(n or 0), "total": _money(tot), "paid": _money(paid), "balance": _money(bal)}

    month = sql.month(x.created_at)
    by_month = [
        {"month": m, "count": int(n)}
        for m, n in db.execute(
            select(month, func.count()).where(*conds, x.created_at.isnot(None)).group_by(month).order_by(month.desc()).limit(12)
        ).all()
        if m
    ][::-1]

    items = [{
        "id": r["id"],
        "source": r["source"],
        "booking_ref": r["booking_ref"],
        "customer_name": r["customer_name"],
        "customer_email": r["customer_email"],
        "product": r["product"],
        "trip_id": r["trip_id"],
        "package": r["package"] or _json_name(r["extra_json"]),
        "pax": int(r["pax"]) if r["pax"] is not None else None,
        "total": _money(r["total"]),
        "deposit": _money(r["deposit"]) if r["deposit"] is not None else None,
        "paid": _money(r["paid"]),
        "balance": _money(r["balance"]),
        "balance_due_date": _iso(r["balance_due_date"]),
        "currency": r["currency"] or "EUR",
        "status": r["status"],
        "departure_date": _iso(r["departure_date"]),
        "created_at": _iso(r["created_at"]),
    } for r in rows]

    return {
        "items": items,
        "total": int(total_count),
        "totals": {
            "by_currency": by_currency,
            "by_status": by_status,
            "active": sum(n for st, n in by_status.items() if st in _ACTIVE_BOOKING_STATUSES),
            "cancelled": by_status.get("cancelled", 0),
        },
        "by_month": by_month,
    }


# ─── Travelers (R3) ───────────────────────────────────────────────────────
def _str_date(value) -> Optional[str]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def _contains(q: str, *values) -> bool:
    return any(q in str(v).lower() for v in values if v)


def _traveller_extras(r, departure) -> dict:
    """Form fields 01/12: age (at departure), VAT number and address columns."""
    from ...person_fields import age_on, format_address, parse_date

    get = (r.get if hasattr(r, "get") else (lambda k, d=None: None))
    dep = parse_date(departure)
    address = {k: get(k) for k in ("address_street", "address_number", "address_floor",
                                    "postal_code", "city", "province", "country")}
    return {
        "age": age_on(parse_date(get("dob")), dep) if get("dob") else None,
        "vat_number": get("vat_number"),
        **address,
        "address": format_address(address),
    }


@router.get("/travelers")
def travelers_report(
    trip_id: Optional[str] = None,
    q: Optional[str] = Query(None, description="Traveller / customer name or email, booking reference or trip"),
    source: str = Query("all", pattern="^(all|booking|mot)$"),
    include_cancelled: bool = False,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    sort: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """One row per traveller. Regular bookings: booking_participants. A booking
    without participant details gives ONE row for its lead customer, flagged
    `details_missing` (pax_count says how many travellers it is for). MOT:
    the passengers stored on the MOT booking."""
    rows = []

    if source in ("all", "booking"):
        b = models.Booking.__table__.alias()
        t = models.Tour.__table__.alias()
        tr = models.Trip.__table__.alias()
        u = models.User.__table__.alias()
        bp = models.BookingParticipant.__table__.alias()
        base = (
            select(
                b.c.id.label("booking_id"), b.c.status.label("status"), b.c.pax_count, b.c.created_at,
                tr.c.id.label("trip_id"), tr.c.title.label("trip"), t.c.departure_date,
                u.c.email.label("customer_email"), _user_name(u).label("customer_name"),
                u.c.first_name.label("customer_first"), u.c.last_name.label("customer_last"),
                bp.c.id.label("participant_id"), bp.c.first_name, bp.c.last_name, bp.c.email, bp.c.phone,
                bp.c.dob, bp.c.nationality, bp.c.passport_number,
                # Form fields 01/12
                b.c.departure_date.label("booking_departure"),
                bp.c.vat_number, bp.c.address_street, bp.c.address_number, bp.c.address_floor,
                bp.c.postal_code, bp.c.city, bp.c.province, bp.c.country,
            )
            .select_from(
                b.outerjoin(t, t.c.id == b.c.tour_id)
                .outerjoin(tr, tr.c.id == t.c.trip_id)
                .outerjoin(u, u.c.id == b.c.customer_id)
                .outerjoin(bp, bp.c.booking_id == b.c.id)
            )
        )
        if trip_id:
            base = base.where(tr.c.id == trip_id)
        for r in db.execute(base).mappings().all():
            status_val = r["status"]
            status_txt = (getattr(status_val, "value", status_val) or "").lower() or None
            has_participant = r["participant_id"] is not None
            name_first = r["first_name"] if has_participant else r["customer_first"]
            name_last = r["last_name"] if has_participant else r["customer_last"]
            if not has_participant and not (name_first or name_last) and r["customer_name"]:
                name_first = r["customer_name"]
            rows.append({
                "id": r["participant_id"] or f"lead-{r['booking_id']}",
                "source": "booking",
                "first_name": name_first,
                "last_name": name_last,
                "email": r["email"] if has_participant else r["customer_email"],
                "phone": r["phone"] if has_participant else None,
                "dob": _str_date(r["dob"]) if has_participant else None,
                "nationality": r["nationality"] if has_participant else None,
                "passport_number": r["passport_number"] if has_participant else None,
                **_traveller_extras(r if has_participant else {}, r["booking_departure"] or r["departure_date"]),
                "details_missing": not has_participant,
                "booking_pax": r["pax_count"],
                "trip_id": r["trip_id"],
                "trip": r["trip"],
                "departure_date": _iso(r["booking_departure"] or r["departure_date"]),
                "booking_id": r["booking_id"],
                "booking_ref": f"BK-{(r['booking_id'] or '')[:8].upper()}",
                "booking_status": status_txt,
                "customer_name": r["customer_name"],
                "customer_email": r["customer_email"],
                "created_at": _iso(r["created_at"]),
            })

    if source in ("all", "mot"):
        mb = models.MOTBooking.__table__.alias()
        mc = models.MOTTripConfig.__table__.alias()
        mq = select(
            mb.c.id, mb.c.reference, mb.c.status, mb.c.num_pax, mb.c.created_at, mb.c.start_date,
            mb.c.customer_name, mb.c.customer_email, mb.c.customer_phone, mb.c.passenger_details_json,
            mb.c.config_id, mc.c.title,
        ).select_from(mb.outerjoin(mc, mc.c.id == mb.c.config_id))
        if trip_id:
            mq = mq.where(mb.c.config_id == trip_id)
        # Form fields 01/12: travellers from mot_booking_passengers (one column
        # per field); older bookings fall back to passenger_details_json.
        passenger_rows = {}
        for prow in db.query(models.MOTBookingPassenger).order_by(models.MOTBookingPassenger.sort_order).all():
            passenger_rows.setdefault(prow.mot_booking_id, []).append({
                c: getattr(prow, c) for c in (
                    "first_name", "last_name", "email", "phone", "passport_number", "date_of_birth",
                    "nationality", "address_street", "address_number", "address_floor", "postal_code",
                    "city", "province", "country",
                )
            })
        for r in db.execute(mq).mappings().all():
            status_val = r["status"]
            status_txt = (getattr(status_val, "value", status_val) or "").lower() or None
            passengers = passenger_rows.get(r["id"])
            if not passengers:
                try:
                    passengers = json.loads(r["passenger_details_json"] or "[]")
                except (TypeError, ValueError):
                    passengers = []
            passengers = [p for p in passengers if isinstance(p, dict)] if isinstance(passengers, list) else []
            common = {
                "source": "mot",
                "booking_pax": r["num_pax"],
                "trip_id": r["config_id"],
                "trip": r["title"] or "Make Your Own Trip",
                "departure_date": _iso(r["start_date"]),
                "booking_id": r["id"],
                "booking_ref": r["reference"],
                "booking_status": status_txt,
                "customer_name": r["customer_name"],
                "customer_email": r["customer_email"],
                "created_at": _iso(r["created_at"]),
            }
            if not passengers:
                rows.append({
                    "id": f"lead-{r['id']}", "first_name": r["customer_name"], "last_name": None,
                    "email": r["customer_email"], "phone": r["customer_phone"], "dob": None,
                    "nationality": None, "passport_number": None, **_traveller_extras({}, None),
                    "details_missing": True, **common,
                })
            for i, p in enumerate(passengers):
                rows.append({
                    "id": f"{r['id']}-{i}",
                    "first_name": p.get("first_name"),
                    "last_name": p.get("last_name"),
                    "email": p.get("email"),
                    "phone": p.get("phone"),
                    "dob": _str_date(p.get("date_of_birth")),
                    "nationality": p.get("nationality"),
                    "passport_number": p.get("passport_number"),
                    **_traveller_extras({**p, "dob": p.get("date_of_birth")}, r["start_date"]),
                    "details_missing": False,
                    **common,
                })

    if not include_cancelled:
        rows = [r for r in rows if r["booking_status"] != "cancelled"]
    needle = (q or "").strip().lower()
    if needle:
        rows = [
            r for r in rows
            if _contains(needle, r["first_name"], r["last_name"], r["email"], r["customer_name"],
                         r["customer_email"], r["booking_ref"], r["trip"],
                         f"{r['first_name'] or ''} {r['last_name'] or ''}")
        ]

    key = (sort or "-departure_date").strip()
    desc = key.startswith("-")
    key = key.lstrip("-")
    if key not in ("last_name", "first_name", "trip", "departure_date", "booking_ref", "created_at", "nationality", "dob"):
        key, desc = "departure_date", True
    present = [r for r in rows if r.get(key)]
    missing = [r for r in rows if not r.get(key)]
    present.sort(key=lambda r: str(r[key]).lower(), reverse=desc)
    rows = present + missing

    summary = {
        "travelers": len(rows),
        "bookings": len({r["booking_id"] for r in rows}),
        "details_missing": sum(1 for r in rows if r["details_missing"]),
        "nationalities": len({(r["nationality"] or "").strip().lower() for r in rows if r["nationality"]}),
    }
    return {"items": rows[skip: skip + limit], "total": len(rows), "totals": summary}


# ─── Packages & add-ons (R3) ──────────────────────────────────────────────
@router.get("/packages")
def packages_report(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    trip_id: Optional[str] = None,
    source: str = Query("all", pattern="^(all|booking|mot)$"),
    kind: str = Query("all", pattern="^(all|package|addon)$"),
    q: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    sort: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Package and add-on sales counted from real, non-cancelled bookings
    (filtered by booking date).

    * Regular packages: bookings.package_id -> trip_packages. amount = the
      bookings' total_price; quantity = travellers.
    * Regular add-ons: the add-on names stored on each participant
      (booking_participants.extra_data). The website does not store add-on
      prices per booking, so amount is null (unknown), never estimated.
    * MOT packages: mot_bookings.selected_package_json; amount = grand_total.
    * MOT add-ons: mot_booking_addons (quantity, line_total)."""
    groups: dict = {}

    def bucket(kind_, src, trip_id_, trip_title, item, currency):
        key = (kind_, src, trip_id_, item, currency)
        if key not in groups:
            groups[key] = {
                "kind": kind_, "source": src, "trip_id": trip_id_, "trip": trip_title, "item": item,
                "currency": currency, "bookings": set(), "quantity": 0, "amount": 0.0 if kind_ == "package" or src == "mot" else None,
            }
        return groups[key]

    if source in ("all", "booking"):
        b = models.Booking.__table__.alias()
        frm, t, tr, pk, u, pa = _booking_joins(b, b)
        bq = select(
            b.c.id, b.c.total_price, b.c.pax_count, tr.c.id.label("trip_id"), tr.c.title.label("trip"),
            pk.c.name.label("package"), pa.c.currency.label("currency"),
            _participant_count(b).label("participants"),
        ).select_from(frm).where(_lower_text(b.c.status) != "cancelled")
        bq = bq.where(*_date_conds(b.c.created_at, date_from, date_to, is_date=False))
        if trip_id:
            bq = bq.where(tr.c.id == trip_id)
        booking_rows = db.execute(bq).mappings().all()
        currency_by_booking = {}
        for r in booking_rows:
            cur = (r["currency"] or "EUR").upper()
            currency_by_booking[r["id"]] = (cur, r["trip_id"], r["trip"])
            if kind in ("all", "package"):
                g = bucket("package", "booking", r["trip_id"], r["trip"], r["package"] or None, cur)
                g["bookings"].add(r["id"])
                g["quantity"] += int(r["pax_count"] or r["participants"] or 0)
                g["amount"] += float(r["total_price"] or 0.0)
        if kind in ("all", "addon") and currency_by_booking:
            bp = models.BookingParticipant.__table__
            ids = list(currency_by_booking)
            for i in range(0, len(ids), 500):
                for pid, bid, extra in db.execute(
                    select(bp.c.id, bp.c.booking_id, bp.c.extra_data).where(
                        bp.c.booking_id.in_(ids[i:i + 500]), bp.c.extra_data.isnot(None)
                    )
                ).all():
                    try:
                        addons = (json.loads(extra) or {}).get("addons") or []
                    except (TypeError, ValueError, AttributeError):
                        addons = []
                    cur, tid, ttitle = currency_by_booking[bid]
                    for name in addons:
                        label = name.get("name") if isinstance(name, dict) else name
                        if not label:
                            continue
                        g = bucket("addon", "booking", tid, ttitle, str(label), cur)
                        g["bookings"].add(bid)
                        g["quantity"] += 1

    if source in ("all", "mot"):
        mb = models.MOTBooking.__table__.alias()
        mc = models.MOTTripConfig.__table__.alias()
        mq = select(
            mb.c.id, mb.c.grand_total, mb.c.num_pax, mb.c.currency, mb.c.selected_package_json,
            mb.c.config_id, mc.c.title,
        ).select_from(mb.outerjoin(mc, mc.c.id == mb.c.config_id)).where(
            not_(_lower_text(mb.c.status).in_(("cancelled", "draft")))
        )
        mq = mq.where(*_date_conds(mb.c.created_at, date_from, date_to, is_date=False))
        if trip_id:
            mq = mq.where(mb.c.config_id == trip_id)
        mot_rows = db.execute(mq).mappings().all()
        mot_info = {}
        for r in mot_rows:
            cur = (r["currency"] or "EUR").upper()
            title = r["title"] or "Make Your Own Trip"
            mot_info[r["id"]] = (cur, r["config_id"], title)
            if kind in ("all", "package"):
                g = bucket("package", "mot", r["config_id"], title, _json_name(r["selected_package_json"]), cur)
                g["bookings"].add(r["id"])
                g["quantity"] += int(r["num_pax"] or 0)
                g["amount"] += float(r["grand_total"] or 0.0)
        if kind in ("all", "addon") and mot_info:
            ma = models.MOTBookingAddon.__table__
            ids = list(mot_info)
            for i in range(0, len(ids), 500):
                for bid, title, qty, line_total in db.execute(
                    select(ma.c.mot_booking_id, ma.c.title, ma.c.quantity, ma.c.line_total).where(
                        ma.c.mot_booking_id.in_(ids[i:i + 500])
                    )
                ).all():
                    cur, cid, ctitle = mot_info[bid]
                    g = bucket("addon", "mot", cid, ctitle, title or None, cur)
                    g["bookings"].add(bid)
                    g["quantity"] += int(qty or 0)
                    g["amount"] += float(line_total or 0.0)

    items = []
    for g in groups.values():
        items.append({
            **g,
            "bookings": len(g["bookings"]),
            "amount": _money(g["amount"]) if g["amount"] is not None else None,
        })
    needle = (q or "").strip().lower()
    if needle:
        items = [i for i in items if _contains(needle, i["item"], i["trip"])]

    totals = {"packages_by_currency": {}, "addons_by_currency": {}, "packages": 0, "addons": 0}
    for i in items:
        key = "packages_by_currency" if i["kind"] == "package" else "addons_by_currency"
        cur = totals[key].setdefault(i["currency"], {"bookings": 0, "quantity": 0, "amount": 0.0, "amount_unknown": 0})
        cur["bookings"] += i["bookings"]
        cur["quantity"] += i["quantity"]
        if i["amount"] is None:
            cur["amount_unknown"] += i["quantity"]
        else:
            cur["amount"] = _money(cur["amount"] + i["amount"])
        totals["packages" if i["kind"] == "package" else "addons"] += 1

    key = (sort or "-bookings").strip()
    desc = key.startswith("-")
    key = key.lstrip("-")
    if key not in ("bookings", "quantity", "amount", "item", "trip", "kind", "currency"):
        key, desc = "bookings", True
    numeric = key in ("bookings", "quantity", "amount")
    present = [i for i in items if i.get(key) is not None]
    missing = [i for i in items if i.get(key) is None]
    present.sort(key=(lambda i: i[key]) if numeric else (lambda i: str(i[key]).lower()), reverse=desc)
    items = present + missing

    return {"items": items[skip: skip + limit], "total": len(items), "totals": totals}
