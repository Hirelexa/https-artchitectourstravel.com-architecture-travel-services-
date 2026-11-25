import os
from datetime import datetime, timezone
from html import escape


def send_smtp_email(to_email: str, subject: str, html_body: str):
    """Delegates the actual SMTP transmission to the one shared SMTP client
    (plan Step 19 — production hardening / email-sender consolidation);
    this service's own duplicate smtplib/MIME boilerplate is gone, the
    template lookup below (_predefined_template) is unchanged."""
    from backend.brevo_services.app.integrations.smtp import SMTPClient
    ok = SMTPClient.send(to=to_email, subject=subject, body=html_body)
    if ok:
        print(f"[Email Service] Successfully sent email to {to_email}")
    else:
        print(f"[Email Service Error] Failed to send email to {to_email}")
    return ok

def _predefined_template(name: str):
    """Looks up a predefined template row from brevo.templates (shared Postgres
    instance, cross-schema — mirrors the raw-SQL pattern app.py's create_inquiry
    already uses to read/write brevo.contacts). Returns None if brevo_services
    hasn't seeded it yet or the DB call fails, so callers fall back to the
    hardcoded email below."""
    try:
        from sqlalchemy import text
        from ..db_config import SessionLocal
        db = SessionLocal()
        try:
            row = db.execute(
                text("SELECT subject, content FROM brevo.templates WHERE name = :name AND is_predefined = true LIMIT 1"),
                {"name": name},
            ).fetchone()
            return (row[0], row[1]) if row else None
        finally:
            db.close()
    except Exception as e:
        print(f"[Email Service] Failed to load predefined template {name!r}: {e}")
        return None


# cf261126 inquiries (client feedback 26/11 B2): human labels for the tours
# form types, used in the admin-editable confirmation ({inquiry_type}).
_FORM_TYPE_LABELS = {
    "contact": "Contact",
    "tour-package": "Tour package",
    "tailor-made": "Tailor-made tour",
    "talk": "Architecture talk",
    "workshop": "Architecture workshop",
}


def _registry_confirmation(email: str, lang, variables: dict):
    """Sends the admin-editable "contact_confirmation" email (Admin → Email
    templates, we_travel email_registry), the same one the trips site uses.
    True/False when the registry handled it (False = the admin switched it off
    or the send failed), None when the registry is unavailable (fallback)."""
    try:
        from backend.we_travel_service.app import email_registry as reg

        res = reg.resolve_with_session("contact_confirmation", lang, variables)
    except Exception as e:
        print(f"[Email Service] Email registry unavailable for contact_confirmation: {e}")
        return None
    if res is None:
        return None
    if isinstance(res, str):  # disabled by the admin
        print(f"[Email Service] contact_confirmation disabled in Admin → Email templates; not sent to {email}")
        return False
    subject, html_body = res
    return send_smtp_email(email, subject, html_body)


def _company_details() -> dict:
    """Company name and contact email for the fallback email footer: Admin →
    Company & email settings first, then the configured sender (env). Never a
    hardcoded third-party address."""
    company = {}
    try:
        from backend.we_travel_service.app.site_settings import company as _company_settings

        company = _company_settings() or {}
    except Exception:
        company = {}
    contact_email = company.get("email")
    if not contact_email:
        try:
            from ..config import settings

            contact_email = settings.smtp_from or settings.smtp_user
        except Exception:
            contact_email = None
        contact_email = contact_email or os.getenv("SMTP_FROM") or os.getenv("BREVO_FROM_EMAIL") or ""
    return {"name": company.get("name") or "Artchitectours", "email": contact_email}


def send_inquiry_confirmation_email(inquiry: dict):
    """
    Confirmation to the visitor. Uses the admin-editable "contact_confirmation"
    template (shared with the trips site); falls back to the predefined brevo
    "Inquiry Confirmation" template, then to the branded email below.
    """
    raw_name = (inquiry.get("name") or "").strip()
    first_name = raw_name.split()[0] if raw_name else ""
    email = inquiry.get("email")
    form_type = inquiry.get("formType", "tour-package")
    form_type = getattr(form_type, "value", form_type)
    raw_city = inquiry.get("city") or ""
    raw_message = inquiry.get("message") or ""

    handled = _registry_confirmation(email, inquiry.get("language"), {
        "first_name": first_name,
        "message": raw_message,
        "inquiry_type": _FORM_TYPE_LABELS.get(form_type, form_type or ""),
        "destination": raw_city,
    })
    if handled is not None:
        return handled

    # Fallbacks insert visitor input into HTML: escape it.
    name = escape(raw_name or "Traveler")
    city = escape(raw_city) or "N/A"
    date_val = inquiry.get("date") or "Flexible"
    # DD/MM/YYYY (client feedback 25/11 #2.4): the forms send ISO "YYYY-MM-DD".
    _iso = str(date_val).strip()
    if len(_iso) >= 10 and _iso[4] == "-" and _iso[7] == "-" and _iso[:4].isdigit():
        date_val = f"{_iso[8:10]}/{_iso[5:7]}/{_iso[0:4]}"
    date_val = escape(str(date_val))
    package_type = escape(inquiry.get("packageType") or "") or "N/A"
    group_size = escape(str(inquiry.get("groupSize") or "")) or "N/A"
    message = escape(raw_message).replace("\n", "<br>") or "N/A"

    template = _predefined_template("Inquiry Confirmation")
    if template:
        tmpl_subject, tmpl_body = template
        tmpl_subject = tmpl_subject.replace("{{first_name}}", raw_name or "Traveler")
        tmpl_body = tmpl_body.replace("{{first_name}}", name).replace("{{message}}", message)
        return send_smtp_email(email, tmpl_subject, tmpl_body)

    company = _company_details()
    brand = escape(company["name"])
    brand_upper = escape(company["name"].upper())
    contact_email = company["email"]
    contact_link = (
        f' | <a href="mailto:{escape(contact_email, quote=True)}">{escape(contact_email)}</a>'
        if contact_email else ""
    )
    year = datetime.now(timezone.utc).year
    subject = f"Your Tour Request Confirmation - {company['name']}"

    html_body = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>{escape(subject)}</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      line-height: 1.6;
      color: #374151;
      background-color: #F9FAFB;
      margin: 0;
      padding: 0;
    }}
    .container {{
      max-width: 600px;
      margin: 40px auto;
      background: #ffffff;
      border-radius: 12px;
      overflow: hidden;
      box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05), 0 2px 4px -1px rgba(0, 0, 0, 0.02);
      border: 1px solid #E5E7EB;
    }}
    .header {{
      background: #0EA5B7;
      padding: 32px;
      text-align: center;
    }}
    .header h1 {{
      margin: 0;
      color: #ffffff;
      font-size: 1.5rem;
      font-weight: 700;
      letter-spacing: 0.05em;
    }}
    .content {{
      padding: 32px;
    }}
    .greeting {{
      font-size: 1.1rem;
      font-weight: 600;
      color: #111827;
      margin-bottom: 16px;
    }}
    .summary-card {{
      background: #F3F4F6;
      border-radius: 8px;
      padding: 20px;
      margin: 24px 0;
      border: 1px solid #E5E7EB;
    }}
    .summary-title {{
      font-size: 0.85rem;
      font-weight: 700;
      color: #4B5563;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      margin-bottom: 12px;
      border-bottom: 1px solid #E5E7EB;
      padding-bottom: 8px;
    }}
    .detail-row {{
      display: flex;
      justify-content: space-between;
      margin-bottom: 10px;
      font-size: 0.9rem;
    }}
    .detail-row:last-child {{
      margin-bottom: 0;
    }}
    .label {{
      font-weight: 600;
      color: #4B5563;
    }}
    .value {{
      color: #1F2937;
      text-align: right;
    }}
    .message-box {{
      background: #ffffff;
      border-radius: 6px;
      border: 1px solid #E5E7EB;
      padding: 12px;
      margin-top: 12px;
      font-style: italic;
      color: #6B7280;
      font-size: 0.88rem;
    }}
    .footer {{
      background: #F9FAFB;
      padding: 24px 32px;
      text-align: center;
      font-size: 0.78rem;
      color: #9CA3AF;
      border-top: 1px solid #E5E7EB;
    }}
    .footer a {{
      color: #0EA5B7;
      text-decoration: none;
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>{brand_upper}</h1>
    </div>
    <div class="content">
      <div class="greeting">Hi {name},</div>
      <p>Thank you for contacting {brand}! We have successfully received your tour request. Our team is reviewing it and will follow up with you within 24 hours.</p>
      
      <div class="summary-card">
        <div class="summary-title">Request Summary</div>
        
        <div class="detail-row">
          <span class="label">Destination City:</span>
          <span class="value">{city}</span>
        </div>
        <div class="detail-row">
          <span class="label">Package Option:</span>
          <span class="value">{package_type}</span>
        </div>
        <div class="detail-row">
          <span class="label">Preferred Date:</span>
          <span class="value">{date_val}</span>
        </div>
        <div class="detail-row">
          <span class="label">Group Size:</span>
          <span class="value">{group_size}</span>
        </div>
        
        {f'<div class="message-box"><strong>Message:</strong><br>{message}</div>' if message and message != 'N/A' else ''}
      </div>
      
      <p>If you need to make any changes or have urgent questions, simply reply to this email directly.</p>
      <p>Best regards,<br><strong>The {brand} Team</strong></p>
    </div>
    <div class="footer">
      This is an automated confirmation email for your request.<br>
      &copy; {year} {brand}. All rights reserved.{contact_link}
    </div>
  </div>
</body>
</html>
"""
    return send_smtp_email(email, subject, html_body)
