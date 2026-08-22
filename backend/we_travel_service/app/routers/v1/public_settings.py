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
