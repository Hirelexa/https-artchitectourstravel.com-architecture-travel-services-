import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from ..config import settings

def send_smtp_email(to_email: str, subject: str, html_body: str):
    """
    Sends an email using standard library smtplib with TLS.
    """
    try:
        from_sender = settings.smtp_from or settings.smtp_user or "info@hirelexa.com"
        
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = from_sender
        msg["To"] = to_email

        # Attach HTML content
        part = MIMEText(html_body, "html")
        msg.attach(part)

        # Connect to server
        host = settings.smtp_host or "smtp.gmail.com"
        port = settings.smtp_port or 587
        server = smtplib.SMTP(host, port, timeout=15)
        
        # Start TLS if required/supported
        if port == 587 or not settings.smtp_secure:
            server.starttls()
            
        # Log in if user/pass are provided
        if settings.smtp_user and settings.smtp_pass:
            server.login(settings.smtp_user, settings.smtp_pass)
            
        server.sendmail(from_sender, to_email, msg.as_string())
        server.quit()
        print(f"[Email Service] Successfully sent email to {to_email}")
        return True
    except Exception as e:
        print(f"[Email Service Error] Failed to send email to {to_email}: {e}")
        return False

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


def send_inquiry_confirmation_email(inquiry: dict):
    """
    Formulates a premium confirmation email template and sends it.
    """
    name = inquiry.get("name", "Traveler")
    email = inquiry.get("email")
    form_type = inquiry.get("formType", "tour-package")
    city = inquiry.get("city") or "N/A"
    date_val = inquiry.get("date") or "Flexible"
    package_type = inquiry.get("packageType") or "N/A"
    group_size = inquiry.get("groupSize") or "N/A"
    message = inquiry.get("message") or "N/A"

    template = _predefined_template("Inquiry Confirmation")
    if template:
        tmpl_subject, tmpl_body = template
        tmpl_subject = tmpl_subject.replace("{{first_name}}", name)
        tmpl_body = tmpl_body.replace("{{first_name}}", name).replace("{{message}}", message)
        return send_smtp_email(email, tmpl_subject, tmpl_body)

    subject = f"Your Tour Request Confirmation - We Travel"

    html_body = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>{subject}</title>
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
      <h1>WE TRAVEL</h1>
    </div>
    <div class="content">
      <div class="greeting">Hi {name},</div>
      <p>Thank you for reaching out to We Travel! We have successfully received your tour package request. Our booking agents are currently reviewing your custom selection and will follow up with you within 24 hours.</p>
      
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
      <p>Best regards,<br><strong>We Travel Booking Team</strong></p>
    </div>
    <div class="footer">
      This is an automated confirmation email for your request.<br>
      © 2026 We Travel. All rights reserved. | <a href="mailto:info@hirelexa.com">info@hirelexa.com</a>
    </div>
  </div>
</body>
</html>
"""
    return send_smtp_email(email, subject, html_body)
