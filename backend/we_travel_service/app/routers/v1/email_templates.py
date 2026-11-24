"""Admin: automatic email templates (client feedback 02/11 #13).

GET    /email-templates                       list (per-language state)
GET    /email-templates/{key}?template_lang=  one template (subject/body/default/variables)
PUT    /email-templates/{key}?template_lang=  save the admin version  {subject, bodyHtml, enabled}
DELETE /email-templates/{key}?template_lang=  reset to the default
POST   /email-templates/{key}/preview         rendered with sample data {subject?, bodyHtml?}
POST   /email-templates/{key}/test            send a test {to, subject?, bodyHtml?}

The admin API client appends ``lang`` (its UI language) to every request, so
the template language may also be sent as ``template_lang``, which wins.
"""
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...db_config import get_db
from ...middleware.auth import get_current_user
from ...models import User
from ... import email_registry as reg

router = APIRouter()


def _lang(lang: Optional[str], template_lang: Optional[str]) -> str:
    return reg.normalize_lang(template_lang or lang)


def _template(key: str) -> reg.Template:
    t = reg.T.get(key)
    if t is None:
        raise HTTPException(status_code=404, detail="Unknown email template")
    return t


@router.get("")
def list_email_templates(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return {"data": reg.list_templates(db)}


@router.get("/{key}")
def get_email_template(
    key: str,
    lang: Optional[str] = Query(None),
    template_lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _template(key)
    return reg.template_state(db, key, _lang(lang, template_lang))


@router.put("/{key}")
def save_email_template(
    key: str,
    payload: dict = Body(...),
    lang: Optional[str] = Query(None),
    template_lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _template(key)
    return reg.save(
        db, key, _lang(lang, template_lang),
        subject=str(payload.get("subject") or ""),
        body_html=str(payload.get("bodyHtml") or ""),
        enabled=payload.get("enabled", True) is not False,
    )


@router.delete("/{key}")
def reset_email_template(
    key: str,
    lang: Optional[str] = Query(None),
    template_lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _template(key)
    return reg.reset(db, key, _lang(lang, template_lang))


@router.post("/{key}/preview")
def preview_email_template(
    key: str,
    payload: Optional[dict] = Body(None),
    lang: Optional[str] = Query(None),
    template_lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _template(key)
    payload = payload or {}
    return reg.preview(db, key, _lang(lang, template_lang), payload.get("subject"), payload.get("bodyHtml"))


@router.post("/{key}/test")
def send_test_email_template(
    key: str,
    payload: dict = Body(...),
    lang: Optional[str] = Query(None),
    template_lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _template(key)
    to = str(payload.get("to") or getattr(current_user, "email", "") or "").strip()
    if "@" not in to:
        raise HTTPException(status_code=400, detail="A valid 'to' address is required")
    rendered = reg.preview(db, key, _lang(lang, template_lang), payload.get("subject"), payload.get("bodyHtml"))
    from ...services import EmailService

    sent = EmailService._send(to, f"[TEST] {rendered['subject']}", rendered["html"])
    return {"sent": bool(sent), "detail": f"Test sent to {to}" if sent else "Email delivery is not configured or failed (see server log)."}
