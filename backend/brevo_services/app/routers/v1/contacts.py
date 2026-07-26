from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models, services
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


# ════════════════════════════════════════
#  FOLDERS — admin can create/delete
# ════════════════════════════════════════
@router.get("/folders", response_model=List[schemas.ContactFolderResponse])
def list_folders(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.ContactFolderCRUD.get_all(db)


@router.post("/folders", response_model=schemas.ContactFolderResponse, status_code=201)
def create_folder(
    data: schemas.ContactFolderCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.ContactFolderCRUD.create(db, data, created_by=current_user.id)


@router.put("/folders/{folder_id}", response_model=schemas.ContactFolderResponse)
def update_folder(
    folder_id: str,
    data: schemas.ContactFolderCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    folder = crud.ContactFolderCRUD.update(db, folder_id, data)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")
    return folder


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(
    folder_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    try:
        deleted = crud.ContactFolderCRUD.delete(db, folder_id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Folder contains a list that's still used by a campaign — delete or reassign that campaign first",
        )
    if not deleted:
        raise HTTPException(status_code=404, detail="Folder not found")


# ════════════════════════════════════════
#  ATTRIBUTES — admin can create/delete
# ════════════════════════════════════════
@router.get("/attributes", response_model=List[schemas.ContactAttributeResponse])
def list_attributes(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.ContactAttributeCRUD.get_all(db)


@router.post("/attributes", response_model=schemas.ContactAttributeResponse, status_code=201)
def create_attribute(
    data: schemas.ContactAttributeCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.ContactAttributeCRUD.create(db, data, created_by=current_user.id)


@router.delete("/attributes/{attribute_id}", status_code=204)
def delete_attribute(
    attribute_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.ContactAttributeCRUD.delete(db, attribute_id):
        raise HTTPException(status_code=404, detail="Attribute not found")


# ════════════════════════════════════════
#  LISTS
# ════════════════════════════════════════
def _to_list_response(db: Session, obj) -> schemas.ContactListResponse:
    item = schemas.ContactListResponse.model_validate(obj)
    item.contact_count = crud.ContactListCRUD.contact_count(db, obj.id)
    return item


@router.get("/lists", response_model=List[schemas.ContactListResponse])
def list_lists(
    folder_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    return [_to_list_response(db, l) for l in crud.ContactListCRUD.get_all(db, folder_id=folder_id)]


@router.post("/lists", response_model=schemas.ContactListResponse, status_code=201)
def create_list(
    data: schemas.ContactListCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return _to_list_response(db, crud.ContactListCRUD.create(db, data))


@router.put("/lists/{list_id}", response_model=schemas.ContactListResponse)
def update_list(
    list_id: str,
    data: schemas.ContactListUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    obj = crud.ContactListCRUD.update(db, list_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="List not found")
    return _to_list_response(db, obj)


@router.delete("/lists/{list_id}", status_code=204)
def delete_list(
    list_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    try:
        deleted = crud.ContactListCRUD.delete(db, list_id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="List is still used by one or more campaigns")
    if not deleted:
        raise HTTPException(status_code=404, detail="List not found")


@router.post("/lists/{list_id}/members/{contact_id}", status_code=204)
def add_member(
    list_id: str,
    contact_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    crud.ContactCRUD.add_to_list(db, contact_id, list_id)
    # Fire any automations set up to trigger when a contact joins this list.
    triggered = crud.AutomationCRUD.get_active_by_trigger(
        db, models.AutomationTriggerType.CONTACT_ADDED_TO_LIST, list_id
    )
    for automation in triggered:
        background_tasks.add_task(services.run_automation_for_contact, automation.id, contact_id)


@router.delete("/lists/{list_id}/members/{contact_id}", status_code=204)
def remove_member(
    list_id: str,
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    crud.ContactCRUD.remove_from_list(db, contact_id, list_id)


# ════════════════════════════════════════
#  CONTACTS
#  NOTE: keep this section last — "" and "/{contact_id}" must not shadow the
#  more specific /folders, /attributes, /lists routes registered above.
# ════════════════════════════════════════
@router.get("", response_model=schemas.PaginatedContacts)
def list_contacts(
    skip: int = 0,
    limit: int = 50,
    list_id: Optional[str] = None,
    folder_id: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    items, total = crud.ContactCRUD.get_all(
        db, skip=skip, limit=limit, list_id=list_id, folder_id=folder_id, search=search
    )
    return schemas.PaginatedContacts(items=items, total=total, skip=skip, limit=limit)


@router.post("", response_model=schemas.ContactResponse, status_code=201)
def create_contact(
    data: schemas.ContactCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    if crud.ContactCRUD.get_by_email(db, data.email):
        raise HTTPException(status_code=400, detail="Contact with this email already exists")
    return crud.ContactCRUD.create(db, data)


@router.get("/{contact_id}", response_model=schemas.ContactResponse)
def get_contact(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    contact = crud.ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


@router.put("/{contact_id}", response_model=schemas.ContactResponse)
def update_contact(
    contact_id: str,
    data: schemas.ContactUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    contact = crud.ContactCRUD.update(db, contact_id, data)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


@router.delete("/{contact_id}", status_code=204)
def delete_contact(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.ContactCRUD.delete(db, contact_id):
        raise HTTPException(status_code=404, detail="Contact not found")
