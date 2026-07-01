from typing import List, Optional
import uuid
from sqlalchemy.orm import Session
from . import models, schemas

def get_customer_by_email(db: Session, email: str) -> Optional[models.Customer]:
    return db.query(models.Customer).filter(models.Customer.email == email).first()

def get_or_create_customer(
    db: Session,
    email: str,
    first_name: str,
    last_name: str,
    phone: Optional[str] = None,
    source: Optional[str] = None
) -> models.Customer:
    db_cust = get_customer_by_email(db, email)
    if not db_cust:
        db_cust = models.Customer(
            email=email,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            source=source,
            tags="leads"
        )
        db.add(db_cust)
        db.commit()
        db.refresh(db_cust)
    return db_cust

def create_lead(db: Session, lead_data: schemas.LeadCaptureSchema) -> models.Lead:
    customer = get_or_create_customer(
        db=db,
        email=lead_data.email,
        first_name=lead_data.first_name,
        last_name=lead_data.last_name,
        source=lead_data.source
    )
    db_lead = models.Lead(
        customer_id=customer.id,
        status="new",
        interest_description=lead_data.interest_description,
        estimated_value=lead_data.estimated_value
    )
    db.add(db_lead)
    db.commit()
    db.refresh(db_lead)
    return db_lead

def create_subscriber(db: Session, sub_data: schemas.SubscriberSignupSchema) -> models.Subscriber:
    db_sub = db.query(models.Subscriber).filter(models.Subscriber.email == sub_data.email).first()
    if not db_sub:
        db_sub = models.Subscriber(
            email=sub_data.email,
            first_name=sub_data.first_name,
            last_name=sub_data.last_name,
            gdpr_consent=sub_data.gdpr_consent
        )
        db.add(db_sub)
    else:
        db_sub.is_active = True
        db_sub.gdpr_consent = sub_data.gdpr_consent
    db.commit()
    db.refresh(db_sub)
    return db_sub

def get_customers(db: Session) -> List[models.Customer]:
    return db.query(models.Customer).all()
