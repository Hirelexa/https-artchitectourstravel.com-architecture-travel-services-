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
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return SupplierCRUD.get_all(db, skip=skip, limit=limit)


@router.get("/{supplier_id}", response_model=schemas.SupplierResponse)
def get_supplier(
    supplier_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    supplier = SupplierCRUD.get_by_id(db, supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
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
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not SupplierCRUD.get_by_id(db, supplier_id):
        raise HTTPException(status_code=404, detail="Supplier not found")
    return SupplierCRUD.get_services(db, supplier_id)
