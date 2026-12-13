from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas
from ... import models

router = APIRouter()


@router.get("/bank-transfer", response_model=schemas.BankTransferSettings)
def get_bank_transfer_settings(db: Session = Depends(get_db)):
    settings = db.query(models.CompanySettings).first()
    if not settings:
        return schemas.BankTransferSettings()
    return schemas.BankTransferSettings(
        bankAccountHolder=settings.bank_account_holder,
        bankIban=settings.bank_iban,
        bankSwift=settings.bank_swift,
        bankName=settings.bank_name,
    )


@router.get("/payment-methods", response_model=schemas.PublicPaymentMethodsResponse)
def get_public_payment_methods(db: Session = Depends(get_db)):
    """Which payment methods the public sites may offer (client feedback 26/11):
    a gateway is enabled only when its admin switch is on AND its credentials
    are configured. Bank details come from Admin → Payment methods; they are
    never invented — when bank_details_configured is false the sites say the
    team will send them by email. No secrets."""
    from ... import payment_settings
    return payment_settings.public_view(payment_settings.get_row(db))


@router.get("/site-urls")
def get_site_urls():
    """Public website origins, from the server's environment (QA 12/12 #7):
    the Admin shows the trip URL prefix with the same domain the emails use
    (TRIPS_SITE_URL), instead of a hard-coded preview host. null = not
    configured (the Admin then shows only the path)."""
    import os
    from ...public_urls import trips_site_base

    tours = (os.getenv("TOURS_SITE_URL") or os.getenv("TOURS_FRONTEND_URL") or "").strip().rstrip("/") or None
    return {"tripsSiteUrl": trips_site_base(), "toursSiteUrl": tours}


@router.get("/company")
def get_public_company(db: Session = Depends(get_db)):
    """Public company details for the websites (QA 12/12 #7): the travel
    agency licence number set once in Admin → Company & email settings.
    null = not set (each page keeps the number it shows today)."""
    from ...site_settings import licence_number

    return {"licenceNumber": licence_number(db) or None}
