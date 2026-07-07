from typing import List, Optional
from dotenv import load_dotenv
load_dotenv()
import uuid
from fastapi import FastAPI, Depends, HTTPException, Header, status
from sqlalchemy.orm import Session
from backend.database import init_db, get_db
from . import schemas, crud

app = FastAPI(title="Operations & Logistics Service", version="1.0.0")

@app.on_event("startup")
def startup_event():
    init_db()

def require_admin(x_user_roles: Optional[str] = Header(None)):
    if not x_user_roles or "admin" not in x_user_roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin permissions required")

@app.post("/api/v1/operations/guides", response_model=schemas.GuideResponseSchema, status_code=status.HTTP_201_CREATED)
def create_guide(
    guide: schemas.GuideSchema,
    db: Session = Depends(get_db),
    _ = Depends(require_admin)
):
    existing = crud.get_guide_by_user_id(db, guide.user_id)
    if existing:
         raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Guide already registered for user id")
    return crud.create_guide(db, guide)

@app.post("/api/v1/operations/assignments", response_model=schemas.AssignmentResponseSchema, status_code=status.HTTP_201_CREATED)
def assign_guide(
    assign: schemas.AssignmentCreateSchema,
    db: Session = Depends(get_db),
    _ = Depends(require_admin)
):
    return crud.create_assignment(db, assign)

@app.get("/api/v1/operations/assignments/guide", response_model=List[schemas.AssignmentResponseSchema])
def get_my_assignments(
    x_user_id: Optional[str] = Header(None), 
    db: Session = Depends(get_db)
):
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing user context header")
    
    guide = crud.get_guide_by_user_id(db, uuid.UUID(x_user_id))
    if not guide:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guide profile not found for active user")
        
    return crud.get_guide_assignments(db, guide.id)

@app.post("/api/v1/operations/assignments/{id}/respond", response_model=schemas.AssignmentResponseSchema)
def respond_assignment(
    id: uuid.UUID,
    accept: bool,
    db: Session = Depends(get_db)
):
    status_str = "accepted" if accept else "declined"
    assign = crud.update_assignment_status(db, id, status_str)
    if not assign:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment details not found")
    return assign
