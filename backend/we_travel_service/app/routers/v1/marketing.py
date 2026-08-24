import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, status
from sqlalchemy.orm import Session
from sqlalchemy import text, desc

from ...db_config import get_db, engine
from ... import models, schemas

router = APIRouter()

# ════════════════════════════════════════
#  SMS & WHATSAPP INTEGRATION CLIENTS
# ════════════════════════════════════════

class SmsClient:
    @staticmethod
    def send_sms(phone: str, message: str) -> str:
        account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        from_phone = os.getenv("TWILIO_PHONE_NUMBER")

        if account_sid and auth_token and from_phone:
            try:
                from twilio.rest import Client
                client = Client(account_sid, auth_token)
                client.messages.create(
                    body=message,
                    from_=from_phone,
                    to=phone
                )
                return "delivered"
            except Exception as e:
                err_msg = f"[Twilio SMS] Failed to send to {phone}: {e}\n"
                print(err_msg)
                try:
                    with open("twilio_errors.log", "a", encoding="utf-8") as f:
                        f.write(f"[{datetime.now().isoformat()}] {err_msg}")
                except:
                    pass
                return "failed"
        else:
            # Fallback local mock logger
            log_msg = f"[MOCK SMS] To: {phone} | Msg: {message}\n"
            print(log_msg)
            try:
                with open("mock_sms_log.txt", "a", encoding="utf-8") as f:
                    f.write(f"[{datetime.now().isoformat()}] {log_msg}")
            except:
                pass
            return "delivered"


class WhatsAppClient:
    @staticmethod
    def send_whatsapp(phone: str, message: str) -> str:
        account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        from_whatsapp = os.getenv("TWILIO_WHATSAPP_NUMBER", "whatsapp:+14155238886")

        if account_sid and auth_token and from_whatsapp:
            try:
                from twilio.rest import Client
                client = Client(account_sid, auth_token)
                to_whatsapp = phone
                if not to_whatsapp.startswith("whatsapp:"):
                    to_whatsapp = f"whatsapp:{phone}"
                client.messages.create(
                    body=message,
                    from_=from_whatsapp,
                    to=to_whatsapp
                )
                return "delivered"
            except Exception as e:
                err_msg = f"[Twilio WhatsApp] Failed to send to {phone}: {e}\n"
                print(err_msg)
                try:
                    with open("twilio_errors.log", "a", encoding="utf-8") as f:
                        f.write(f"[{datetime.now().isoformat()}] {err_msg}")
                except:
                    pass
                return "failed"
        else:
            # Fallback local mock logger
            log_msg = f"[MOCK WhatsApp] To: {phone} | Msg: {message}\n"
            print(log_msg)
            try:
                with open("mock_whatsapp_log.txt", "a", encoding="utf-8") as f:
                    f.write(f"[{datetime.now().isoformat()}] {log_msg}")
            except:
                pass
            return "delivered"


# ════════════════════════════════════════
#  HELPERS
# ════════════════════════════════════════

def get_recipient_emails(db: Session, target_list: str):
    emails = [] # List of (email, first_name, last_name, contact_id_or_none)
    if target_list == "newsletter":
        try:
            res = db.execute(text("SELECT email FROM trip.newsletter_subscriptions")).fetchall()
            for r in res:
                emails.append((r[0], "", "", None))
        except Exception as e:
            print("Failed to query newsletter subscriptions:", e)
    elif target_list == "leads":
        res = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.LEAD).all()
        for c in res:
            emails.append((c.email, c.first_name, c.last_name, c.id))
    elif target_list == "clients":
        res = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.CUSTOMER).all()
        for c in res:
            emails.append((c.email, c.first_name, c.last_name, c.id))
    return emails


def send_bulk_campaign_emails(campaign_id: str):
    from sqlalchemy.orm import sessionmaker
    from backend.brevo_services.app.integrations.smtp import SMTPClient  # shared client (plan Step 19)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    try:
        campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
        if not campaign:
            return

        campaign.status = "sending"
        db.commit()

        recipients = get_recipient_emails(db, campaign.target_list)
        if not recipients:
            campaign.status = "sent"
            campaign.sent_at = datetime.utcnow()
            db.commit()
            return

        sent_count = 0
        for email, first_name, last_name, contact_id in recipients:
            # Customize HTML template
            body = campaign.content
            display_firstname = first_name if first_name else "Subscriber"
            display_lastname = last_name if last_name else ""
            
            body = body.replace("{{FIRSTNAME}}", display_firstname).replace("{{firstname}}", display_firstname)
            body = body.replace("{{LASTNAME}}", display_lastname).replace("{{lastname}}", display_lastname)

            # Send using central SMTP client
            msg_sent = False
            try:
                msg_sent = SMTPClient.send(to=email, subject=campaign.subject, body=body)
            except Exception as e:
                print(f"[Campaign Email] SMTP failed to send to {email}: {e}")

            # Log campaign send
            cs = models.CampaignSend(
                campaign_id=campaign.id,
                contact_id=contact_id,
                status="sent" if msg_sent else "failed"
            )
            db.add(cs)
            sent_count += 1

        campaign.status = "sent"
        campaign.sent_at = datetime.utcnow()
        db.commit()
        print(f"[Campaign Email] Campaign '{campaign.title}' sent to {sent_count} recipients.")
    except Exception as e:
        print(f"[Campaign Email] Error running campaign {campaign_id}: {e}")
        try:
            campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
            if campaign:
                campaign.status = "failed"
                db.commit()
        except:
            pass
    finally:
        db.close()


# ════════════════════════════════════════
#  CAMPAIGNS CRUD ROUTES
# ════════════════════════════════════════

@router.get("/campaigns", response_model=List[schemas.CampaignResponse])
def list_campaigns(db: Session = Depends(get_db)):
    return db.query(models.Campaign).order_by(desc(models.Campaign.created_at)).all()


@router.post("/campaigns", response_model=schemas.CampaignResponse, status_code=201)
def create_campaign(data: schemas.CampaignCreate, db: Session = Depends(get_db)):
    campaign = models.Campaign(
        title=data.title,
        subject=data.subject,
        content=data.content,
        target_list=data.target_list,
        scheduled_at=data.scheduled_at
    )
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return campaign


@router.get("/campaigns/{campaign_id}", response_model=schemas.CampaignResponse)
def get_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@router.put("/campaigns/{campaign_id}", response_model=schemas.CampaignResponse)
def update_campaign(campaign_id: str, data: schemas.CampaignUpdate, db: Session = Depends(get_db)):
    campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    
    if data.title is not None:
        campaign.title = data.title
    if data.subject is not None:
        campaign.subject = data.subject
    if data.content is not None:
        campaign.content = data.content
    if data.target_list is not None:
        campaign.target_list = data.target_list
    if data.scheduled_at is not None:
        campaign.scheduled_at = data.scheduled_at
    if data.status is not None:
        campaign.status = data.status

    db.commit()
    db.refresh(campaign)
    return campaign


@router.delete("/campaigns/{campaign_id}", status_code=204)
def delete_campaign(campaign_id: str, db: Session = Depends(get_db)):
    campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    db.delete(campaign)
    db.commit()
    return


@router.post("/campaigns/{campaign_id}/send", response_model=schemas.CampaignResponse)
def send_campaign(campaign_id: str, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    
    if campaign.status in ["sending", "sent"]:
        raise HTTPException(status_code=400, detail=f"Campaign is already {campaign.status}")

    # Queue background task
    background_tasks.add_task(send_bulk_campaign_emails, campaign.id)
    
    campaign.status = "sending"
    db.commit()
    db.refresh(campaign)
    return campaign


# ════════════════════════════════════════
#  SMS & WHATSAPP SENDS AND LOGS ROUTES
# ════════════════════════════════════════

@router.post("/sms/send", status_code=status.HTTP_201_CREATED)
def send_sms_endpoint(data: schemas.SMSSendRequest, db: Session = Depends(get_db)):
    status_res = SmsClient.send_sms(data.phone, data.message)
    
    # Save log
    log = models.SMSLog(
        contact_id=data.contact_id,
        phone=data.phone,
        message=data.message,
        status=status_res
    )
    db.add(log)
    db.commit()
    return {"status": status_res, "log_id": log.id}


@router.get("/sms/logs", response_model=List[schemas.SMSLogResponse])
def get_sms_logs(contact_id: Optional[str] = None, db: Session = Depends(get_db)):
    query = db.query(models.SMSLog)
    if contact_id:
        query = query.filter(models.SMSLog.contact_id == contact_id)
    return query.order_by(desc(models.SMSLog.sent_at)).all()


@router.post("/whatsapp/send", status_code=status.HTTP_201_CREATED)
def send_whatsapp_endpoint(data: schemas.WhatsAppSendRequest, db: Session = Depends(get_db)):
    status_res = WhatsAppClient.send_whatsapp(data.phone, data.message)
    
    # Save log
    log = models.WhatsAppLog(
        contact_id=data.contact_id,
        phone=data.phone,
        message=data.message,
        status=status_res
    )
    db.add(log)
    db.commit()
    return {"status": status_res, "log_id": log.id}


@router.get("/whatsapp/logs", response_model=List[schemas.WhatsAppLogResponse])
def get_whatsapp_logs(contact_id: Optional[str] = None, db: Session = Depends(get_db)):
    query = db.query(models.WhatsAppLog)
    if contact_id:
        query = query.filter(models.WhatsAppLog.contact_id == contact_id)
    return query.order_by(desc(models.WhatsAppLog.sent_at)).all()


@router.get("/lists")
def get_marketing_lists(db: Session = Depends(get_db)):
    # 1. Fetch counts
    try:
        leads_count = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.LEAD).count()
    except Exception:
        leads_count = 0
        
    try:
        clients_count = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.CUSTOMER).count()
    except Exception:
        clients_count = 0
        
    try:
        newsletter_count = db.execute(text("SELECT COUNT(*) FROM trip.newsletter_subscriptions")).scalar() or 0
    except Exception:
        newsletter_count = 0

    # 2. Check if database has seeded lists
    db_lists = db.query(models.MarketingList).all()
    if not db_lists:
        # Seed default lists
        l1 = models.MarketingList(id="5", name="Clients", folder="Your First Folder")
        l2 = models.MarketingList(id="4", name="Leads", folder="Your First Folder")
        l3 = models.MarketingList(id="3", name="Newsletter", folder="Your First Folder")
        db.add_all([l1, l2, l3])
        db.commit()
        db_lists = [l1, l2, l3]

    response_data = []
    for l in db_lists:
        count = 0
        if l.id == "5":
            count = clients_count
        elif l.id == "4":
            count = leads_count
        elif l.id == "3":
            count = newsletter_count

        response_data.append({
            "id": f"#{l.id}",
            "name": l.name,
            "folder": l.folder,
            "contacts_count": count,
            "created_at": l.created_at
        })

    return response_data


@router.put("/lists/{id}")
def update_marketing_list(id: str, data: schemas.MarketingListUpdateRequest, db: Session = Depends(get_db)):
    clean_id = id.lstrip("#")
    db_list = db.query(models.MarketingList).filter(models.MarketingList.id == clean_id).first()
    if not db_list:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="List not found")

    db_list.name = data.name
    if data.folder:
        db_list.folder = data.folder
    db.commit()
    db.refresh(db_list)
    return {"message": "List updated successfully"}


@router.get("/lists/{name}/members")
def get_list_members(name: str, db: Session = Depends(get_db)):
    target = name.lower()
    members = []
    if target == "newsletter":
        try:
            res = db.execute(text("SELECT id, email FROM trip.newsletter_subscriptions")).fetchall()
            for r in res:
                members.append({
                    "id": str(r[0]),
                    "first_name": "Subscriber",
                    "last_name": "",
                    "email": r[1],
                    "phone": "-"
                })
        except Exception as e:
            print("Error fetching newsletter members:", e)
    elif target == "leads":
        res = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.LEAD).all()
        for c in res:
            members.append({
                "id": c.id,
                "first_name": c.first_name,
                "last_name": c.last_name,
                "email": c.email,
                "phone": c.phone or "-"
            })
    elif target == "clients":
        res = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.CUSTOMER).all()
        for c in res:
            members.append({
                "id": c.id,
                "first_name": c.first_name,
                "last_name": c.last_name,
                "email": c.email,
                "phone": c.phone or "-"
            })
    return members


# Reload Trigger Comments
