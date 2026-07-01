from datetime import datetime
from typing import List, Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr

class LeadCaptureSchema(BaseModel):
    email: EmailStr
    first_name: str
    last_name: str
    source: Optional[str] = "website"
    interest_description: str
    estimated_value: Optional[float] = 0.0

class SubscriberSignupSchema(BaseModel):
    email: EmailStr
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gdpr_consent: bool

class LeadResponseSchema(BaseModel):
    id: UUID
    customer_id: UUID
    status: str
    interest_description: Optional[str]
    estimated_value: float
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class CustomerResponseSchema(BaseModel):
    id: UUID
    user_id: Optional[UUID]
    email: EmailStr
    first_name: str
    last_name: str
    phone: Optional[str]
    address: Optional[str]
    source: Optional[str]
    tags: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True
