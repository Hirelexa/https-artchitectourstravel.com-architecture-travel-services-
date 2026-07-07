from typing import List, Optional
from dotenv import load_dotenv
load_dotenv()
from fastapi import FastAPI, Depends, HTTPException, Header, status
from sqlalchemy.orm import Session
from backend.database import init_db, get_db
from . import schemas, crud

app = FastAPI(title="CRM Service", version="1.0.0")

@app.on_event("startup")
def startup_event():
    init_db()

def require_admin(x_user_roles: Optional[str] = Header(None)):
    if not x_user_roles or "admin" not in x_user_roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin permissions required")

@app.post("/api/v1/crm/subscribers", status_code=status.HTTP_201_CREATED)
def subscribe(sub: schemas.SubscriberSignupSchema, db: Session = Depends(get_db)):
    crud.create_subscriber(db, sub)
    return {"detail": "Subscribed successfully"}

@app.post("/api/v1/crm/leads", response_model=schemas.LeadResponseSchema, status_code=status.HTTP_201_CREATED)
def create_lead(lead: schemas.LeadCaptureSchema, db: Session = Depends(get_db)):
    return crud.create_lead(db, lead)

@app.get("/api/v1/crm/customers", response_model=List[schemas.CustomerResponseSchema])
def list_customers(db: Session = Depends(get_db), _ = Depends(require_admin)):
    return crud.get_customers(db)
