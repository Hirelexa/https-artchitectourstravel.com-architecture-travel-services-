from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from .. import crud, schemas
from ..db_config import get_db

router = APIRouter()

# --- Contacts ---
@router.post("/contacts", response_model=schemas.ContactResponse)
def create_contact(contact: schemas.ContactCreate, db: Session = Depends(get_db)):
    return crud.create_contact(db=db, contact=contact)

@router.get("/contacts", response_model=List[schemas.ContactResponse])
def read_contacts(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return crud.get_contacts(db, skip=skip, limit=limit)

# --- Pipeline Stages ---
@router.post("/pipeline-stages", response_model=schemas.PipelineStageResponse)
def create_pipeline_stage(stage: schemas.PipelineStageCreate, db: Session = Depends(get_db)):
    return crud.create_pipeline_stage(db=db, stage=stage)

@router.get("/pipeline-stages", response_model=List[schemas.PipelineStageResponse])
def read_pipeline_stages(db: Session = Depends(get_db)):
    return crud.get_pipeline_stages(db)

# --- Opportunities ---
@router.post("/opportunities", response_model=schemas.OpportunityResponse)
def create_opportunity(opp: schemas.OpportunityCreate, db: Session = Depends(get_db)):
    return crud.create_opportunity(db=db, opp=opp)

@router.get("/opportunities", response_model=List[schemas.OpportunityResponse])
def read_opportunities(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return crud.get_opportunities(db, skip=skip, limit=limit)

@router.put("/opportunities/{opp_id}/stage", response_model=schemas.OpportunityResponse)
def update_opportunity_stage(opp_id: str, stage_id: str, db: Session = Depends(get_db)):
    opp = crud.update_opportunity_stage(db=db, opp_id=opp_id, stage_id=stage_id)
    if opp is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return opp
