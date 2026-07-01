from datetime import datetime
from typing import List, Optional
import uuid
from sqlalchemy.orm import Session
from . import models, schemas

def get_guide_by_user_id(db: Session, user_id: uuid.UUID) -> Optional[models.Guide]:
    return db.query(models.Guide).filter(models.Guide.user_id == user_id).first()

def create_guide(db: Session, guide_data: schemas.GuideSchema) -> models.Guide:
    db_guide = models.Guide(
        user_id=guide_data.user_id,
        first_name=guide_data.first_name,
        last_name=guide_data.last_name,
        email=guide_data.email,
        phone=guide_data.phone,
        bio=guide_data.bio
    )
    db.add(db_guide)
    db.commit()
    db.refresh(db_guide)
    return db_guide

def create_assignment(db: Session, assign_data: schemas.AssignmentCreateSchema) -> models.Assignment:
    db_assign = models.Assignment(
        guide_id=assign_data.guide_id,
        departure_id=assign_data.departure_id,
        status="assigned",
        notes=assign_data.notes
    )
    db.add(db_assign)
    db.commit()
    db.refresh(db_assign)
    return db_assign

def get_guide_assignments(db: Session, guide_id: uuid.UUID) -> List[models.Assignment]:
    return db.query(models.Assignment).filter(models.Assignment.guide_id == guide_id).all()

def update_assignment_status(db: Session, assignment_id: uuid.UUID, status: str) -> Optional[models.Assignment]:
    db_assign = db.query(models.Assignment).filter(models.Assignment.id == assignment_id).first()
    if not db_assign:
        return None
    db_assign.status = status
    db_assign.response_at = datetime.utcnow()
    db.commit()
    db.refresh(db_assign)
    return db_assign
