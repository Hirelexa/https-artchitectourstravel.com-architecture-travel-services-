"""Inbound-reply matching. This is NOT a real mailbox integration — there is no
SMTP/IMAP listener here. Whatever receives the customer's actual email reply
(a mail-provider inbound-parse webhook, or a manual admin paste) should POST
the parsed from/subject/body here; this endpoint's job is purely to match the
sender's email to an existing Contact and store the message on their thread."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud

router = APIRouter()


@router.post("/inbound-reply", response_model=schemas.ContactMessageResponse, status_code=201)
def receive_inbound_reply(data: schemas.InboundReplyRequest, db: Session = Depends(get_db)):
    contact = crud.ContactCRUD.get_by_email(db, data.from_email)
    if not contact:
        raise HTTPException(status_code=404, detail="No contact found for this sender email")
    return crud.ContactMessageCRUD.add_inbound(db, contact.id, data)
