from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models, services
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


# ════════════════════════════════════════
#  WORKFLOWS (the Automation itself)
# ════════════════════════════════════════
@router.get("", response_model=List[schemas.AutomationResponse])
def list_workflows(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.AutomationCRUD.get_all(db)


@router.post("", response_model=schemas.AutomationResponse, status_code=201)
def create_workflow(
    data: schemas.AutomationCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.AutomationCRUD.create(db, data, created_by=current_user.id)


@router.get("/logs", response_model=List[schemas.AutomationLogResponse])
def list_all_logs(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.AutomationCRUD.get_logs(db)


@router.get("/{automation_id}", response_model=schemas.AutomationResponse)
def get_workflow(
    automation_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    obj = crud.AutomationCRUD.get_by_id(db, automation_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Automation not found")
    return obj


@router.put("/{automation_id}", response_model=schemas.AutomationResponse)
def update_workflow(
    automation_id: str,
    data: schemas.AutomationUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    obj = crud.AutomationCRUD.update(db, automation_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="Automation not found")
    return obj


@router.delete("/{automation_id}", status_code=204)
def delete_workflow(
    automation_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.AutomationCRUD.delete(db, automation_id):
        raise HTTPException(status_code=404, detail="Automation not found")


@router.post("/{automation_id}/trigger/{contact_id}", status_code=202)
def trigger_workflow(
    automation_id: str,
    contact_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    if not crud.AutomationCRUD.get_by_id(db, automation_id):
        raise HTTPException(status_code=404, detail="Automation not found")
    if not crud.ContactCRUD.get_by_id(db, contact_id):
        raise HTTPException(status_code=404, detail="Contact not found")
    background_tasks.add_task(services.run_automation_for_contact, automation_id, contact_id)
    return {"queued": True}


# ════════════════════════════════════════
#  MESSAGES (steps within a workflow)
# ════════════════════════════════════════
@router.get("/{automation_id}/messages", response_model=List[schemas.AutomationMessageResponse])
def list_messages(
    automation_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    obj = crud.AutomationCRUD.get_by_id(db, automation_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Automation not found")
    return obj.messages


@router.post("/{automation_id}/messages", response_model=schemas.AutomationMessageResponse, status_code=201)
def create_message(
    automation_id: str,
    data: schemas.AutomationMessageCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    if not crud.AutomationCRUD.get_by_id(db, automation_id):
        raise HTTPException(status_code=404, detail="Automation not found")
    return crud.AutomationCRUD.add_message(db, automation_id, data)


@router.put("/messages/{message_id}", response_model=schemas.AutomationMessageResponse)
def update_message(
    message_id: str,
    data: schemas.AutomationMessageUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    msg = crud.AutomationCRUD.update_message(db, message_id, data)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    return msg


@router.delete("/messages/{message_id}", status_code=204)
def delete_message(
    message_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.AutomationCRUD.delete_message(db, message_id):
        raise HTTPException(status_code=404, detail="Message not found")


# ════════════════════════════════════════
#  LOGS (scoped to one workflow)
# ════════════════════════════════════════
@router.get("/{automation_id}/logs", response_model=List[schemas.AutomationLogResponse])
def list_workflow_logs(
    automation_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    if not crud.AutomationCRUD.get_by_id(db, automation_id):
        raise HTTPException(status_code=404, detail="Automation not found")
    return crud.AutomationCRUD.get_logs(db, automation_id=automation_id)
