from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import SupplierCRUD
from ...services import SupplierService
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


@router.post("", response_model=schemas.SupplierResponse, status_code=201)
def create_supplier(
    data: schemas.SupplierCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return SupplierService.create_supplier(db, data)


@router.get("", response_model=List[schemas.SupplierResponse])
def list_suppliers(
    skip: int = 0,
    limit: int = 100,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    suppliers = SupplierCRUD.get_all(db, skip=skip, limit=limit)
    if lang:
        from ...utils.translator import translate_supplier
        data = []
        for s in suppliers:
            s_dict = {
                "id": s.id,
                "name": s.name,
                "type": s.type,
                "contact_email": s.contact_email,
                "contact_phone": s.contact_phone,
                "country": s.country,
            }
            data.append(translate_supplier(db, s_dict, lang))
        return data
    return suppliers


@router.get("/{supplier_id}", response_model=schemas.SupplierResponse)
def get_supplier(
    supplier_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    supplier = SupplierCRUD.get_by_id(db, supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
    if lang:
        from ...utils.translator import translate_supplier
        s_dict = {
            "id": supplier.id,
            "name": supplier.name,
            "type": supplier.type,
            "contact_email": supplier.contact_email,
            "contact_phone": supplier.contact_phone,
            "country": supplier.country,
        }
        return translate_supplier(db, s_dict, lang)
    return supplier


@router.post("/{supplier_id}/services", response_model=schemas.SupplierServiceResponse, status_code=201)
def add_service(
    supplier_id: str,
    data: schemas.SupplierServiceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return SupplierService.add_service(db, supplier_id, data)


@router.get("/{supplier_id}/services", response_model=List[schemas.SupplierServiceResponse])
def list_services(
    supplier_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not SupplierCRUD.get_by_id(db, supplier_id):
        raise HTTPException(status_code=404, detail="Supplier not found")
    services = SupplierCRUD.get_services(db, supplier_id)
    if lang:
        from ...utils.translator import translate_supplier_service
        data = []
        for s in services:
            s_dict = {
                "id": s.id,
                "supplier_id": s.supplier_id,
                "name": s.name,
                "description": s.description,
                "unit_price": s.unit_price,
                "currency": s.currency,
            }
            data.append(translate_supplier_service(db, s_dict, lang))
        return data
    return services
