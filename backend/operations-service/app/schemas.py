from datetime import datetime
from typing import List, Optional
from uuid import UUID
from pydantic import BaseModel

class GuideSchema(BaseModel):
    user_id: UUID
    first_name: str
    last_name: str
    email: str
    phone: Optional[str] = None
    bio: Optional[str] = None

class AssignmentCreateSchema(BaseModel):
    guide_id: UUID
    departure_id: UUID
    notes: Optional[str] = None

class AssignmentResponseSchema(BaseModel):
    id: UUID
    guide_id: UUID
    departure_id: UUID
    status: str
    assigned_at: datetime
    response_at: Optional[datetime]
    notes: Optional[str]

    class Config:
        from_attributes = True

class GuideResponseSchema(GuideSchema):
    id: UUID
    is_active: bool

    class Config:
        from_attributes = True
