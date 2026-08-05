from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import LibraryBlockCRUD
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()


def _fmt(db: Session, block, lang: Optional[str] = None) -> dict:
    owner = block.owner
    owner_name = owner.full_name if owner else None
    if owner_name:
        initial = owner_name[0].upper()
    elif owner:
        initial = owner.email[0].upper()
    else:
        initial = "?"
    item = {
        "id": block.id,
        "name": block.name,
        "block_type": block.block_type,
        "content": block.content,
        "owner_id": block.owner_id,
        "owner_name": owner_name,
        "owner_initial": initial,
        "created_at": block.created_at.isoformat() if block.created_at else None,
        "updated_at": block.updated_at.isoformat() if block.updated_at else None,
    }
    if lang:
        from ...utils.translator import translate_library_block
        item = translate_library_block(db, item, lang)
    return item


@router.get("")
def list_blocks(
    search: Optional[str] = Query(None),
    block_type: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 200,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    blocks = LibraryBlockCRUD.get_all(db, block_type=block_type, search=search, skip=skip, limit=limit)
    return [_fmt(db, b, lang) for b in blocks]


@router.post("", status_code=201)
def create_block(
    data: schemas.LibraryBlockCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    block = LibraryBlockCRUD.create(db, data.model_dump(), current_user.id)
    return _fmt(db, block)


@router.get("/{block_id}")
def get_block(
    block_id: str,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    block = LibraryBlockCRUD.get_by_id(db, block_id)
    if not block:
        raise HTTPException(status_code=404, detail="Library block not found")
    return _fmt(db, block, lang)


@router.put("/{block_id}")
def update_block(
    block_id: str,
    data: schemas.LibraryBlockUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    block = LibraryBlockCRUD.get_by_id(db, block_id)
    if not block:
        raise HTTPException(status_code=404, detail="Library block not found")
    block = LibraryBlockCRUD.update(db, block, data.model_dump(exclude_none=True))
    return _fmt(db, block)


@router.delete("/{block_id}", status_code=204)
def delete_block(
    block_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    block = LibraryBlockCRUD.get_by_id(db, block_id)
    if not block:
        raise HTTPException(status_code=404, detail="Library block not found")
    LibraryBlockCRUD.delete(db, block)


@router.post("/{block_id}/duplicate", status_code=201)
def duplicate_block(
    block_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    block = LibraryBlockCRUD.get_by_id(db, block_id)
    if not block:
        raise HTTPException(status_code=404, detail="Library block not found")
    new_block = LibraryBlockCRUD.duplicate(db, block)
    return _fmt(db, new_block)
