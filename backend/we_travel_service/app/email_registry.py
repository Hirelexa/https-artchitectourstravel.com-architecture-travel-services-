"""Automatic email templates — one registry for every email the Trips site and
booking system send on their own (client feedback 02/11 #13).

Each template has a key, a description of when it is sent, its variables
({first_name}, {trip_name}, …), sample data for previews and a default
subject/body in English, Spanish and French.

Two kinds of templates:
- "native": always rendered from this registry (lead downloads, contact form,
  newsletter, participant task stages, team notification). The admin can edit
  them; without an edit the default below is sent.
- "built-in": the booking/payment emails keep their existing, richer design
  from email_templates.py until the admin customises them; a customised version
  replaces it (wrapped in the same brand layout) and "Reset" goes back.

Admin edits live in we_travel.email_template_overrides (one row per key +
language). A row with enabled = false stops that email.
"""
from __future__ import annotations

import html as html_lib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)

LANGS = ("en", "es", "fr")
DISABLED = "__disabled__"

# Variables whose value is ready-made HTML (inserted as-is, not escaped).
HTML_VARS = {
    "download_button", "trip_button", "payment_button", "tasks_button",
    "booking_details", "payment_details", "details_table", "stage_tasks",
}


def normalize_lang(lang: Optional[str]) -> str:
    code = (lang or "en").strip().lower()
    code = {"eng": "en", "english": "en", "esp": "es", "spanish": "es", "español": "es",
            "fra": "fr", "french": "fr", "français": "fr", "cat": "es"}.get(code, code)
    return code[:2] if code[:2] in LANGS else "en"


# ───────────────────────────────────────────── brand layout helpers

def _et():
    from . import email_templates as et
    return et


def button_html(label: str, url: Optional[str]) -> str:
    return _et()._button(html_lib.escape(label), html_lib.escape(url or "#", quote=True)) if url else ""


def details_table(rows: list) -> str:
    """Two-column summary table (label / value) in the email brand style."""
    et = _et()
    cells = "".join(
        f'<tr><td style="padding:8px 0; border-bottom:1px solid {et.BORDER}; color:{et.MUTED}; font-size:13px;">'
        f'{html_lib.escape(str(k))}</td><td align="right" style="padding:8px 0; border-bottom:1px solid {et.BORDER}; '
        f'color:{et.TEXT_DARK}; font-size:14px; font-weight:700;">{html_lib.escape(str(v))}</td></tr>'
        for k, v in rows if v not in (None, "")
    )
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:8px 0 18px;">{cells}</table>'


def bullet_list(items: list) -> str:
    lis = "".join(f'<li style="margin:0 0 6px;">{html_lib.escape(str(i))}</li>' for i in items if i)
    return f'<ul style="margin:0 0 16px; padding-left:20px; font-size:15px; line-height:24px;">{lis}</ul>' if lis else ""


def _style_body(body: str) -> str:
    """Inline styles for the simple tags the admin editor produces (email clients ignore <style>)."""
    et = _et()
    s = body
    s = re.sub(r"<p>", f'<p style="margin:0 0 14px; font-size:15px; line-height:24px; color:{et.TEXT_DARK};">', s)
    s = re.sub(r"<(ul|ol)>", rf'<\1 style="margin:0 0 14px; padding-left:22px; font-size:15px; line-height:24px; color:{et.TEXT_DARK};">', s)
    s = re.sub(r"<h3>", f'<h3 style="margin:18px 0 8px; font-family:{et.HEADING_FONT}; font-size:20px; color:{et.PRIMARY};">', s)
    s = re.sub(r"<h4>", f'<h4 style="margin:16px 0 6px; font-size:15px; color:{et.PRIMARY};">', s)
    s = re.sub(r'<a href="', f'<a style="color:{et.PRIMARY}; font-weight:700;" href="', s)
    return s


def substitute(text: str, variables: dict, html_mode: bool) -> str:
    def repl(m):
        name = m.group(1)
        if name not in variables:
            return m.group(0)
        value = variables[name]
        if value is None:
            return ""
        if html_mode and name not in HTML_VARS:
            return html_lib.escape(str(value))
        return str(value)

    # {var} and the legacy Brevo style {{ var }}
    text = re.sub(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}", lambda m: "{" + m.group(1) + "}", text or "")
    return re.sub(r"\{([a-z_][a-z0-9_]*)\}", repl, text)


def brand_email(subject: str, body_html: str, preheader: str = "") -> str:
    """Admin-edited (or native default) body inside the brand layout."""
    et = _et()
    logo = f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">{et._logo_img("blue", 30)}</td></tr></table>'
    # body_html is already styled (render_custom styles the admin text before
    # inserting ready-made HTML variables such as buttons, which keep their own styles).
    bands = et._band(et.WHITE, logo, "28px 24px 8px") + et._band(et.WHITE, body_html, "16px 32px 36px") + et._footer_band()
    return et._shell(html_lib.escape(preheader or subject), bands)


# ───────────────────────────────────────────── registry

class Template:
    def __init__(self, key: str, name: str, category: str, recipient: str, trigger: str,
                 description: str, variables: list, sample: dict, defaults: dict,
                 builtin: Optional[Callable[[str], tuple]] = None):
        self.key = key
        self.name = name
        self.category = category
        self.recipient = recipient
        self.trigger = trigger
        self.description = description
        self.variables = variables
        self.sample = sample
        self.defaults = defaults          # {lang: (subject, body_html)}
        self.builtin = builtin            # lang -> (subject, full_html) from email_templates.py

    def default(self, lang: str) -> tuple:
        return self.defaults.get(lang) or self.defaults["en"]


SITE = "https://artchitectourstravel.com"
_SAMPLE_COMMON = {"first_name": "Laura", "site_url": SITE, "company_email": "info@artchitectours.com"}
_SAMPLE_TRIP = {**_SAMPLE_COMMON, "trip_name": "Architecture trip to Japan: Tradition + Contemporary",
                "trip_url": f"{SITE}/trips/architecture-trip-to-japan", "departure_date": "17 March 2027",
                "return_date": "28 March 2027", "booking_ref": "#A1B2C3D4", "travelers": "2"}

T: dict = {}


def _add(t: Template) -> None:
    T[t.key] = t


# --- Leads & downloads -------------------------------------------------------
_add(Template(
    "catalogue_download", "Catalogue PDF delivery", "Leads & downloads", "customer",
    "A visitor leaves their email under 'Download the catalogue (PDF)' on the home page.",
    "Sends the trips catalogue PDF (attached + download button). The visitor is saved as a lead.",
    ["first_name", "download_url", "download_button"],
    {**_SAMPLE_COMMON, "download_url": f"{SITE}/catalogue.pdf",
     "download_button": None},
    {
        "en": ("Your Artchitectours trips catalogue",
               "<p>Hi {first_name},</p><p>Thank you for your interest in our architecture trips. Here is our trips catalogue — you'll also find it attached to this email.</p>{download_button}<p>Would you like to join one of our trips or receive a tailor-made proposal? Just reply to this email.</p><p>The Artchitectours team</p>"),
        "es": ("Tu catálogo de viajes Artchitectours",
               "<p>Hola {first_name}:</p><p>Gracias por tu interés en nuestros viajes de arquitectura. Aquí tienes nuestro catálogo de viajes; también lo encontrarás adjunto a este email.</p>{download_button}<p>¿Quieres unirte a uno de nuestros viajes o recibir una propuesta a medida? Responde a este email.</p><p>El equipo de Artchitectours</p>"),
        "fr": ("Votre catalogue de voyages Artchitectours",
               "<p>Bonjour {first_name},</p><p>Merci de votre intérêt pour nos voyages d'architecture. Voici notre catalogue de voyages ; vous le trouverez aussi en pièce jointe.</p>{download_button}<p>Vous souhaitez nous rejoindre ou recevoir une proposition sur mesure ? Répondez simplement à cet email.</p><p>L'équipe Artchitectours</p>"),
    },
))
_add(Template(
    "programme_download", "Trip programme PDF delivery", "Leads & downloads", "customer",
    "A visitor leaves their email under 'Download the program (PDF)' on an Open trip page.",
    "Sends that trip's programme PDF (uploaded in the trip wizard, or generated from the trip page). Saved as a lead.",
    ["first_name", "trip_name", "trip_url", "download_url", "download_button"],
    {**_SAMPLE_TRIP, "download_url": f"{SITE}/programme.pdf", "download_button": None},
    {
        "en": ("Programme: {trip_name}",
               "<p>Hi {first_name},</p><p>Here is the full programme of <strong>{trip_name}</strong> — it's also attached to this email.</p>{download_button}<p>Any questions about the trip or availability? Reply to this email and our team will help you.</p><p>The Artchitectours team</p>"),
        "es": ("Programa: {trip_name}",
               "<p>Hola {first_name}:</p><p>Aquí tienes el programa completo de <strong>{trip_name}</strong>; también va adjunto a este email.</p>{download_button}<p>¿Tienes preguntas sobre el viaje o la disponibilidad? Responde a este email y te ayudaremos.</p><p>El equipo de Artchitectours</p>"),
        "fr": ("Programme : {trip_name}",
               "<p>Bonjour {first_name},</p><p>Voici le programme complet de <strong>{trip_name}</strong> ; il est aussi joint à cet email.</p>{download_button}<p>Des questions sur le voyage ou les disponibilités ? Répondez à cet email, notre équipe vous aidera.</p><p>L'équipe Artchitectours</p>"),
    },
))

# --- Contact form & newsletter ------------------------------------------------
_add(Template(
    "contact_confirmation", "Contact form — confirmation to the visitor", "Contact form & newsletter", "customer",
    "Someone sends the contact form ('Tell us about your trip').",
    "Confirms we received the enquiry.",
    ["first_name", "inquiry_type", "destination", "message"],
    {**_SAMPLE_COMMON, "inquiry_type": "Trips", "destination": "Japan", "message": "We are a group of 12 architects…"},
    {
        "en": ("We've received your enquiry, {first_name}!",
               "<p>Hi {first_name},</p><p>Thank you for contacting Artchitectours. We have received your enquiry and one of our architects will answer within 24–48 hours (Monday to Friday).</p><p>The Artchitectours team</p>"),
        "es": ("¡Hemos recibido tu consulta, {first_name}!",
               "<p>Hola {first_name}:</p><p>Gracias por contactar con Artchitectours. Hemos recibido tu consulta y uno de nuestros arquitectos te responderá en 24–48 horas (de lunes a viernes).</p><p>El equipo de Artchitectours</p>"),
        "fr": ("Nous avons bien reçu votre demande, {first_name} !",
               "<p>Bonjour {first_name},</p><p>Merci d'avoir contacté Artchitectours. Nous avons bien reçu votre demande et l'un de nos architectes vous répondra sous 24 à 48 heures (du lundi au vendredi).</p><p>L'équipe Artchitectours</p>"),
    },
))
_add(Template(
    "contact_team_notification", "Contact form — notification to the team", "Contact form & newsletter", "team",
    "Someone sends the contact form. Sent to the team addresses set in Admin → Company & email settings (default info@artchitectours.com).",
    "Tells the team a new enquiry arrived, with all the details.",
    ["first_name", "last_name", "email", "phone", "inquiry_type", "destination", "group_size", "language", "message", "source", "details_table"],
    {**_SAMPLE_COMMON, "last_name": "García", "email": "laura@example.com", "phone": "+34 600 000 000",
     "inquiry_type": "Trips", "destination": "Japan", "group_size": "12", "language": "Spanish",
     "message": "We are a group of 12 architects interested in the Japan trip in March.", "source": "Trips Portal Inquiry",
     "details_table": None},
    {
        "en": ("New enquiry: {first_name} {last_name} – {inquiry_type}",
               "<p>A new enquiry arrived from the website.</p>{details_table}<p><strong>Message</strong></p><p>{message}</p><p>Reply to the visitor at {email}. It is also in Admin → CRM → Inquiries.</p>"),
        "es": ("Nueva consulta: {first_name} {last_name} – {inquiry_type}",
               "<p>Ha llegado una nueva consulta desde la web.</p>{details_table}<p><strong>Mensaje</strong></p><p>{message}</p><p>Responde a {email}. También está en Admin → CRM → Consultas.</p>"),
        "fr": ("Nouvelle demande : {first_name} {last_name} – {inquiry_type}",
               "<p>Une nouvelle demande est arrivée depuis le site.</p>{details_table}<p><strong>Message</strong></p><p>{message}</p><p>Répondez à {email}. Elle figure aussi dans Admin → CRM → Demandes.</p>"),
    },
))
_add(Template(
    "newsletter_welcome", "Newsletter — subscription confirmation", "Contact form & newsletter", "customer",
    "Someone subscribes to the newsletter (newsletter form, or the opt-in box on the contact / PDF forms).",
    "Welcomes the new subscriber.",
    ["first_name"],
    dict(_SAMPLE_COMMON),
    {
        "en": ("You're subscribed, {first_name}!",
               "<p>Hi {first_name},</p><p>Thank you for subscribing to the Artchitectours newsletter. You'll be the first to hear about our new architecture trips, open departures and news.</p><p>You can unsubscribe at any time from the link at the bottom of our emails.</p><p>The Artchitectours team</p>"),
        "es": ("¡Ya estás suscrito/a, {first_name}!",
               "<p>Hola {first_name}:</p><p>Gracias por suscribirte a la newsletter de Artchitectours. Serás de los primeros en conocer nuestros nuevos viajes de arquitectura, salidas abiertas y novedades.</p><p>Puedes darte de baja en cualquier momento desde el enlace al pie de nuestros emails.</p><p>El equipo de Artchitectours</p>"),
        "fr": ("Vous êtes inscrit(e), {first_name} !",
               "<p>Bonjour {first_name},</p><p>Merci de vous être inscrit(e) à la newsletter d'Artchitectours. Vous serez parmi les premiers informés de nos nouveaux voyages d'architecture, départs ouverts et actualités.</p><p>Vous pouvez vous désinscrire à tout moment via le lien en bas de nos emails.</p><p>L'équipe Artchitectours</p>"),
    },
))

# --- Bookings & payments (built-in designs) -------------------------------------
_BOOKING_VARS = ["first_name", "trip_name", "booking_ref", "departure_date", "return_date", "travelers", "trip_url", "trip_button"]


def _sample_dt(days: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days)


def _builtin_booking(lang):
    return _et().booking_confirmation_email(
        customer_name="Laura García", trip_name=_SAMPLE_TRIP["trip_name"], destination="Japan",
        departure_date=_sample_dt(120), return_date=_sample_dt(131), duration_days=12, travelers=2,
        meeting_point=None, hero_image=None, booking_id="a1b2c3d4e5f6", amount_paid=1200.0, currency="EUR",
        payment_method="card", transaction_id="pi_123", trip_url=_SAMPLE_TRIP["trip_url"], lang=lang)


def _builtin_receipt(balance):
    def render(lang):
        return _et().payment_receipt_email(
            customer_name="Laura García", trip_name=_SAMPLE_TRIP["trip_name"], booking_id="a1b2c3d4e5f6",
            amount_paid=1200.0, currency="EUR", payment_method="card", transaction_id="pi_123",
            pending_balance=balance, paid_at=datetime.now(timezone.utc), trip_url=_SAMPLE_TRIP["trip_url"], lang=lang)
    return render


_add(Template(
    "booking_confirmation", "Booking confirmation", "Bookings & payments", "customer",
    "A booking is confirmed (payment of the deposit or full price succeeded).",
    "Confirms the booking with the trip details and payment summary.",
    _BOOKING_VARS + ["amount_paid", "booking_details"],
    {**_SAMPLE_TRIP, "amount_paid": "€1,200.00", "booking_details": None, "trip_button": None},
    {
        "en": ("Booking confirmed — {trip_name}",
               "<p>Hi {first_name},</p><p>Your spot on <strong>{trip_name}</strong> is confirmed. Booking {booking_ref}.</p>{booking_details}<p>A detailed itinerary and pre-departure checklist will follow by email closer to your departure date.</p>{trip_button}"),
        "es": ("Reserva confirmada — {trip_name}",
               "<p>Hola {first_name}:</p><p>Tu plaza en <strong>{trip_name}</strong> está confirmada. Reserva {booking_ref}.</p>{booking_details}<p>Te enviaremos el itinerario detallado y la lista previa al viaje por email antes de la salida.</p>{trip_button}"),
        "fr": ("Réservation confirmée — {trip_name}",
               "<p>Bonjour {first_name},</p><p>Votre place pour <strong>{trip_name}</strong> est confirmée. Réservation {booking_ref}.</p>{booking_details}<p>L'itinéraire détaillé et la liste avant le départ vous seront envoyés par email avant votre départ.</p>{trip_button}"),
    },
    builtin=_builtin_booking,
))
_PAY_VARS = ["first_name", "trip_name", "booking_ref", "amount_paid", "balance_due", "payment_details", "trip_url", "trip_button"]
_PAY_SAMPLE = {**_SAMPLE_TRIP, "amount_paid": "€1,200.00", "balance_due": "€3,480.00", "payment_details": None, "trip_button": None}
_add(Template(
    "deposit_received", "Deposit received", "Bookings & payments", "customer",
    "The first payment (deposit) of a booking succeeds and a balance remains.",
    "Receipt for the deposit, with the remaining balance.",
    _PAY_VARS, _PAY_SAMPLE,
    {
        "en": ("Deposit received — {trip_name}",
               "<p>Hi {first_name},</p><p>We have received your deposit of <strong>{amount_paid}</strong> for {trip_name} (booking {booking_ref}).</p>{payment_details}<p>Remaining balance: <strong>{balance_due}</strong>. We'll remind you before it is due.</p>{trip_button}"),
        "es": ("Depósito recibido — {trip_name}",
               "<p>Hola {first_name}:</p><p>Hemos recibido tu depósito de <strong>{amount_paid}</strong> para {trip_name} (reserva {booking_ref}).</p>{payment_details}<p>Saldo pendiente: <strong>{balance_due}</strong>. Te lo recordaremos antes del vencimiento.</p>{trip_button}"),
        "fr": ("Acompte reçu — {trip_name}",
               "<p>Bonjour {first_name},</p><p>Nous avons bien reçu votre acompte de <strong>{amount_paid}</strong> pour {trip_name} (réservation {booking_ref}).</p>{payment_details}<p>Solde restant : <strong>{balance_due}</strong>. Nous vous le rappellerons avant l'échéance.</p>{trip_button}"),
    },
    builtin=_builtin_receipt(3480.0),
))
_add(Template(
    "payment_receipt", "Payment received (instalment)", "Bookings & payments", "customer",
    "A later payment (instalment) succeeds and a balance still remains.",
    "Receipt for the instalment, with the remaining balance.",
    _PAY_VARS, _PAY_SAMPLE,
    {
        "en": ("Payment receipt — {trip_name}",
               "<p>Hi {first_name},</p><p>Thank you — we have received your payment of <strong>{amount_paid}</strong> for {trip_name} (booking {booking_ref}).</p>{payment_details}<p>Remaining balance: <strong>{balance_due}</strong>.</p>{trip_button}"),
        "es": ("Recibo de pago — {trip_name}",
               "<p>Hola {first_name}:</p><p>Gracias: hemos recibido tu pago de <strong>{amount_paid}</strong> para {trip_name} (reserva {booking_ref}).</p>{payment_details}<p>Saldo pendiente: <strong>{balance_due}</strong>.</p>{trip_button}"),
        "fr": ("Reçu de paiement — {trip_name}",
               "<p>Bonjour {first_name},</p><p>Merci : nous avons bien reçu votre paiement de <strong>{amount_paid}</strong> pour {trip_name} (réservation {booking_ref}).</p>{payment_details}<p>Solde restant : <strong>{balance_due}</strong>.</p>{trip_button}"),
    },
    builtin=_builtin_receipt(2280.0),
))
_add(Template(
    "final_payment_received", "Final payment received", "Bookings & payments", "customer",
    "A payment clears the remaining balance (the booking is fully paid).",
    "Confirms the trip is fully paid.",
    [v for v in _PAY_VARS if v != "balance_due"], {**_PAY_SAMPLE, "balance_due": "€0.00"},
    {
        "en": ("Your trip is fully paid — {trip_name}",
               "<p>Hi {first_name},</p><p>We have received your final payment of <strong>{amount_paid}</strong>. Your booking {booking_ref} for <strong>{trip_name}</strong> is now fully paid.</p>{payment_details}<p>We'll be in touch with the final details before departure.</p>{trip_button}"),
        "es": ("Tu viaje está pagado — {trip_name}",
               "<p>Hola {first_name}:</p><p>Hemos recibido tu último pago de <strong>{amount_paid}</strong>. Tu reserva {booking_ref} de <strong>{trip_name}</strong> ya está totalmente pagada.</p>{payment_details}<p>Te enviaremos los últimos detalles antes de la salida.</p>{trip_button}"),
        "fr": ("Votre voyage est réglé — {trip_name}",
               "<p>Bonjour {first_name},</p><p>Nous avons bien reçu votre dernier paiement de <strong>{amount_paid}</strong>. Votre réservation {booking_ref} pour <strong>{trip_name}</strong> est entièrement réglée.</p>{payment_details}<p>Nous vous enverrons les derniers détails avant le départ.</p>{trip_button}"),
    },
    builtin=_builtin_receipt(0.0),
))


def _builtin_reminder(lang):
    return _et().payment_reminder_email(
        customer_name="Laura García", trip_name=_SAMPLE_TRIP["trip_name"], booking_id="a1b2c3d4e5f6",
        amount_due=3480.0, due_date=_sample_dt(7), currency="EUR", pending_balance=3480.0,
        trip_url=_SAMPLE_TRIP["trip_url"], lang=lang)


_add(Template(
    "payment_reminder", "Payment reminder", "Bookings & payments", "customer",
    "7 days before a payment is due (balance due 30 days before departure). Only while the switch in Admin → Company & email settings → Automatic reminders is ON (off by default).",
    "Reminds the traveller of the amount and due date.",
    ["first_name", "trip_name", "booking_ref", "amount_due", "due_date", "trip_url", "trip_button"],
    {**_SAMPLE_TRIP, "amount_due": "€3,480.00", "due_date": "15 February 2027", "trip_button": None},
    {
        "en": ("Payment reminder — {trip_name} (due {due_date})",
               "<p>Hi {first_name},</p><p>This is a friendly reminder that a payment of <strong>{amount_due}</strong> for {trip_name} (booking {booking_ref}) is due on <strong>{due_date}</strong>.</p>{trip_button}<p>If you have already paid, please ignore this email.</p>"),
        "es": ("Recordatorio de pago — {trip_name} (vence el {due_date})",
               "<p>Hola {first_name}:</p><p>Te recordamos que el pago de <strong>{amount_due}</strong> de {trip_name} (reserva {booking_ref}) vence el <strong>{due_date}</strong>.</p>{trip_button}<p>Si ya lo has pagado, ignora este email.</p>"),
        "fr": ("Rappel de paiement — {trip_name} (échéance {due_date})",
               "<p>Bonjour {first_name},</p><p>Petit rappel : le paiement de <strong>{amount_due}</strong> pour {trip_name} (réservation {booking_ref}) est dû le <strong>{due_date}</strong>.</p>{trip_button}<p>Si vous avez déjà payé, ignorez cet email.</p>"),
    },
    builtin=_builtin_reminder,
))


def _builtin_departure(lang):
    return _et().pre_departure_reminder_email(
        customer_name="Laura García", trip_name=_SAMPLE_TRIP["trip_name"], departure_date=_sample_dt(7),
        destination="Japan", booking_id="a1b2c3d4e5f6", trip_url=_SAMPLE_TRIP["trip_url"], lang=lang)


_add(Template(
    "pre_departure_reminder", "Pre-departure reminder (7 days)", "Bookings & payments", "customer",
    "7 days before departure. Only while the switch in Admin → Company & email settings → Automatic reminders is ON (off by default).",
    "Last reminder before the trip starts.",
    ["first_name", "trip_name", "departure_date", "trip_url", "trip_button"],
    {**_SAMPLE_TRIP, "departure_date": "17 March 2027", "trip_button": None},
    {
        "en": ("Your trip starts in 7 days — {trip_name}",
               "<p>Hi {first_name},</p><p><strong>{trip_name}</strong> starts on <strong>{departure_date}</strong>. We can't wait to travel with you!</p><p>Please check your travel documents and the final details of the programme.</p>{trip_button}"),
        "es": ("Tu viaje empieza en 7 días — {trip_name}",
               "<p>Hola {first_name}:</p><p><strong>{trip_name}</strong> empieza el <strong>{departure_date}</strong>. ¡Tenemos muchas ganas de viajar contigo!</p><p>Revisa tu documentación de viaje y los últimos detalles del programa.</p>{trip_button}"),
        "fr": ("Votre voyage commence dans 7 jours — {trip_name}",
               "<p>Bonjour {first_name},</p><p><strong>{trip_name}</strong> commence le <strong>{departure_date}</strong>. Nous avons hâte de voyager avec vous !</p><p>Vérifiez vos documents de voyage et les derniers détails du programme.</p>{trip_button}"),
    },
    builtin=_builtin_departure,
))


def _builtin_invoice(lang):
    return _et().invoice_email(
        customer_name="Laura García", customer_email="laura@example.com", invoice_number="INV-2027-0042",
        booking_id="a1b2c3d4e5f6", trip_name=_SAMPLE_TRIP["trip_name"], issued_at=datetime.now(timezone.utc),
        line_items=[("Trip package", "2 travellers", 4680.0)], subtotal=4680.0, tax_amount=None, total=4680.0,
        currency="EUR", payment_method="card", transaction_id="pi_123")


_add(Template(
    "invoice", "Invoice", "Bookings & payments", "customer",
    "An invoice is issued for a booking (Admin → bookings → send invoice).",
    "Sends the invoice with its download link.",
    ["first_name", "trip_name", "invoice_number", "amount", "invoice_url", "download_button"],
    {**_SAMPLE_TRIP, "invoice_number": "INV-2027-0042", "amount": "€4,680.00", "invoice_url": f"{SITE}/invoice.pdf", "download_button": None},
    {
        "en": ("Invoice {invoice_number} — {trip_name}",
               "<p>Hi {first_name},</p><p>Please find your invoice <strong>{invoice_number}</strong> for {trip_name} ({amount}).</p>{download_button}"),
        "es": ("Factura {invoice_number} — {trip_name}",
               "<p>Hola {first_name}:</p><p>Aquí tienes tu factura <strong>{invoice_number}</strong> de {trip_name} ({amount}).</p>{download_button}"),
        "fr": ("Facture {invoice_number} — {trip_name}",
               "<p>Bonjour {first_name},</p><p>Voici votre facture <strong>{invoice_number}</strong> pour {trip_name} ({amount}).</p>{download_button}"),
    },
    builtin=_builtin_invoice,
))

# --- Participant tasks ----------------------------------------------------------
_TASK_VARS = ["first_name", "trip_name", "departure_date", "tasks_link", "tasks_button", "stage_tasks"]
_TASK_SAMPLE = {**_SAMPLE_TRIP, "tasks_link": f"{SITE}/my-trip/tasks/abc123", "tasks_button": None,
                "stage_tasks": None}
_add(Template(
    "participant_tasks_registration", "Participant tasks — registration", "Participant tasks", "customer",
    "Right after a booking is made, if the trip has Registration tasks.",
    "Invites the booking contact to the private 'My trip tasks' page to complete the registration tasks.",
    _TASK_VARS, _TASK_SAMPLE,
    {
        "en": ("Complete your registration — {trip_name}",
               "<p>Hi {first_name},</p><p>Thank you for booking <strong>{trip_name}</strong>. To prepare your trip we need a few details from each traveller:</p>{stage_tasks}{tasks_button}<p>The link is private to your booking — you can come back to it at any time to complete or update your answers.</p>"),
        "es": ("Completa tu registro — {trip_name}",
               "<p>Hola {first_name}:</p><p>Gracias por reservar <strong>{trip_name}</strong>. Para preparar el viaje necesitamos algunos datos de cada viajero:</p>{stage_tasks}{tasks_button}<p>El enlace es privado de tu reserva: puedes volver a él cuando quieras para completar o actualizar tus respuestas.</p>"),
        "fr": ("Complétez votre inscription — {trip_name}",
               "<p>Bonjour {first_name},</p><p>Merci d'avoir réservé <strong>{trip_name}</strong>. Pour préparer le voyage, nous avons besoin de quelques informations pour chaque voyageur :</p>{stage_tasks}{tasks_button}<p>Ce lien est privé et propre à votre réservation : revenez-y à tout moment pour compléter ou modifier vos réponses.</p>"),
    },
))
_add(Template(
    "participant_tasks_post_deposit", "Participant tasks — after the deposit (incl. health & medical)", "Participant tasks", "customer",
    "When the deposit is received, if the trip has Post-deposit or Health & Medical tasks.",
    "Asks for the post-deposit and health & medical information on the 'My trip tasks' page.",
    _TASK_VARS, _TASK_SAMPLE,
    {
        "en": ("Next steps for {trip_name}",
               "<p>Hi {first_name},</p><p>We have received your deposit — thank you! The next tasks for <strong>{trip_name}</strong> are now open:</p>{stage_tasks}{tasks_button}"),
        "es": ("Próximos pasos para {trip_name}",
               "<p>Hola {first_name}:</p><p>Hemos recibido tu depósito, ¡gracias! Ya están disponibles las siguientes tareas de <strong>{trip_name}</strong>:</p>{stage_tasks}{tasks_button}"),
        "fr": ("Prochaines étapes pour {trip_name}",
               "<p>Bonjour {first_name},</p><p>Nous avons bien reçu votre acompte, merci ! Les prochaines tâches pour <strong>{trip_name}</strong> sont disponibles :</p>{stage_tasks}{tasks_button}"),
    },
))
_add(Template(
    "participant_tasks_pre_departure", "Participant tasks — pre-departure", "Participant tasks", "customer",
    "30 days before departure, if the trip has Pre-departure tasks.",
    "Asks for the final documents / checklist on the 'My trip tasks' page.",
    _TASK_VARS, _TASK_SAMPLE,
    {
        "en": ("Almost time to travel — {trip_name}",
               "<p>Hi {first_name},</p><p><strong>{trip_name}</strong> departs on {departure_date}. Please complete these last pre-departure tasks:</p>{stage_tasks}{tasks_button}"),
        "es": ("Ya casi es hora de viajar — {trip_name}",
               "<p>Hola {first_name}:</p><p><strong>{trip_name}</strong> sale el {departure_date}. Completa estas últimas tareas antes de la salida:</p>{stage_tasks}{tasks_button}"),
        "fr": ("Bientôt le départ — {trip_name}",
               "<p>Bonjour {first_name},</p><p><strong>{trip_name}</strong> part le {departure_date}. Merci de compléter ces dernières tâches avant le départ :</p>{stage_tasks}{tasks_button}"),
    },
))

# --- Account & marketing ---------------------------------------------------------


def _builtin_welcome(lang):
    return _et().welcome_email(customer_name="Laura García", trips_url=f"{SITE}/trips")


def _builtin_new_trip(lang):
    return _et().new_trip_email(
        trip_name=_SAMPLE_TRIP["trip_name"], destination="Japan", dates_label="17–28 March 2027", duration_days=12,
        price="€4,680", hero_image=None, description="From Ito, Kuma, Ando, Ishigami…", trip_url=_SAMPLE_TRIP["trip_url"])


_add(Template(
    "account_welcome", "Account welcome", "Account & marketing", "customer",
    "A traveller account is created.",
    "Welcomes the new account holder.",
    ["first_name", "site_url", "trip_button"],
    {**_SAMPLE_COMMON, "trip_button": None},
    {
        "en": ("Welcome to Artchitectours, {first_name}", "<p>Hi {first_name},</p><p>Welcome to Artchitectours! Discover our architecture trips guided by architects.</p>{trip_button}"),
        "es": ("Bienvenido/a a Artchitectours, {first_name}", "<p>Hola {first_name}:</p><p>¡Bienvenido/a a Artchitectours! Descubre nuestros viajes de arquitectura guiados por arquitectos.</p>{trip_button}"),
        "fr": ("Bienvenue chez Artchitectours, {first_name}", "<p>Bonjour {first_name},</p><p>Bienvenue chez Artchitectours ! Découvrez nos voyages d'architecture guidés par des architectes.</p>{trip_button}"),
    },
    builtin=_builtin_welcome,
))
_add(Template(
    "new_trip_published", "New trip published (to subscribers)", "Account & marketing", "customer",
    "A trip is published and people asked to be notified.",
    "Announces the new trip.",
    ["trip_name", "trip_url", "trip_button"],
    {**_SAMPLE_TRIP, "trip_button": None},
    {
        "en": ("New trip published — {trip_name}", "<p>A new architecture trip is open: <strong>{trip_name}</strong>.</p>{trip_button}"),
        "es": ("Nuevo viaje publicado — {trip_name}", "<p>Hay un nuevo viaje de arquitectura: <strong>{trip_name}</strong>.</p>{trip_button}"),
        "fr": ("Nouveau voyage publié — {trip_name}", "<p>Un nouveau voyage d'architecture est ouvert : <strong>{trip_name}</strong>.</p>{trip_button}"),
    },
    builtin=_builtin_new_trip,
))


# ───────────────────────────────────────────── storage + rendering

def _override(db: Session, key: str, lang: str) -> Optional[models.EmailTemplateOverride]:
    try:
        return (
            db.query(models.EmailTemplateOverride)
            .filter(models.EmailTemplateOverride.key == key, models.EmailTemplateOverride.language == lang)
            .first()
        )
    except Exception:  # noqa: BLE001 — table missing on an old DB: behave as "not customised"
        db.rollback()
        return None


def sample_variables(key: str, lang: str = "en") -> dict:
    t = T[key]
    data = dict(t.sample)
    labels = {
        "en": ("View your trip", "Download the PDF", "Open my trip tasks", "Pay now"),
        "es": ("Ver tu viaje", "Descargar el PDF", "Abrir mis tareas del viaje", "Pagar ahora"),
        "fr": ("Voir votre voyage", "Télécharger le PDF", "Ouvrir mes tâches", "Payer maintenant"),
    }[lang]
    data.setdefault("trip_url", _SAMPLE_TRIP["trip_url"])
    if "trip_button" in t.variables:
        data["trip_button"] = button_html(labels[0], data.get("trip_url"))
    if "download_button" in t.variables:
        data["download_button"] = button_html(labels[1], data.get("download_url") or data.get("invoice_url"))
    if "tasks_button" in t.variables:
        data["tasks_button"] = button_html(labels[2], data.get("tasks_link"))
    if "stage_tasks" in t.variables:
        data["stage_tasks"] = bullet_list(["Passport details", "Emergency contact", "Room preference"])
    if "booking_details" in t.variables:
        data["booking_details"] = details_table([("Trip", data.get("trip_name")), ("Departure", data.get("departure_date")),
                                                 ("Return", data.get("return_date")), ("Travellers", data.get("travelers")),
                                                 ("Booking", data.get("booking_ref")), ("Paid", data.get("amount_paid"))])
    if "payment_details" in t.variables:
        data["payment_details"] = details_table([("Booking", data.get("booking_ref")), ("Amount", data.get("amount_paid")),
                                                 ("Balance", data.get("balance_due"))])
    if "details_table" in t.variables:
        data["details_table"] = details_table([("Name", f"{data.get('first_name')} {data.get('last_name')}"),
                                               ("Email", data.get("email")), ("Phone", data.get("phone")),
                                               ("Type", data.get("inquiry_type")), ("Destination", data.get("destination")),
                                               ("Group size", data.get("group_size")), ("Language", data.get("language")),
                                               ("Source", data.get("source"))])
    return data


def render_custom(subject: str, body_html: str, variables: dict) -> tuple:
    # Admin bodies are restricted to the editor's tags; the ready-made HTML
    # variables are inserted after sanitizing so their table/button markup stays.
    safe_body = _style_body(_protect_vars(body_html))
    subj = substitute(subject, variables, html_mode=False)
    body = substitute(safe_body, variables, html_mode=True)
    return subj, brand_email(subj, body)


def _protect_vars(body_html: str) -> str:
    from .utils.rich_text import sanitize_rich_html

    return sanitize_rich_html(body_html or "")


def resolve(db: Session, key: str, lang: Optional[str], variables: dict):
    """What to send for ``key``:

    - DISABLED → the admin switched this email off: don't send.
    - (subject, html) → send this (admin version, or the native default).
    - None → built-in template not customised: the caller sends its built-in email.
    """
    lang = normalize_lang(lang)
    t = T.get(key)
    if t is None:
        return None
    row = _override(db, key, lang)
    if row is not None:
        if not row.enabled:
            return DISABLED
        return render_custom(row.subject, row.body_html, variables)
    if t.builtin is not None:
        return None
    subject, body = t.default(lang)
    return render_custom(subject, body, variables)


def resolve_with_session(key: str, lang: Optional[str], variables: dict):
    """``resolve`` with its own short-lived session (for callers without one)."""
    from .db_config import SessionLocal

    db = SessionLocal()
    try:
        return resolve(db, key, lang, variables)
    finally:
        db.close()


def template_state(db: Session, key: str, lang: str) -> dict:
    t = T[key]
    lang = normalize_lang(lang)
    row = _override(db, key, lang)
    d_subject, d_body = t.default(lang)
    return {
        "key": key,
        "lang": lang,
        "subject": row.subject if row else d_subject,
        "bodyHtml": row.body_html if row else d_body,
        "defaultSubject": d_subject,
        "defaultBodyHtml": d_body,
        "customized": row is not None,
        "enabled": bool(row.enabled) if row else True,
        "builtinDesign": t.builtin is not None,
        "variables": t.variables,
        "sampleData": {k: v for k, v in t.sample.items() if k not in HTML_VARS},
        "name": t.name,
        "description": t.description,
        "trigger": t.trigger,
        "recipient": t.recipient,
        "category": t.category,
    }


def list_templates(db: Session) -> list:
    out = []
    for t in T.values():
        langs = {}
        for lang in LANGS:
            row = _override(db, t.key, lang)
            langs[lang] = {
                "customized": row is not None,
                "enabled": bool(row.enabled) if row else True,
                "subject": row.subject if row else t.default(lang)[0],
            }
        out.append({
            "key": t.key, "name": t.name, "category": t.category, "description": t.description,
            "trigger": t.trigger, "recipient": t.recipient, "variables": t.variables,
            "builtinDesign": t.builtin is not None, "languages": langs,
        })
    return out


def preview(db: Session, key: str, lang: str, subject: Optional[str] = None, body_html: Optional[str] = None) -> dict:
    """Rendered email with sample data. With subject/body: the draft being edited.
    Without: what is sent today (admin version, native default, or built-in design)."""
    t = T[key]
    lang = normalize_lang(lang)
    variables = sample_variables(key, lang)
    if subject is not None or body_html is not None:
        st = template_state(db, key, lang)
        s, h = render_custom(subject if subject is not None else st["subject"],
                             body_html if body_html is not None else st["bodyHtml"], variables)
        return {"subject": s, "html": h, "source": "draft"}
    row = _override(db, key, lang)
    if row is None and t.builtin is not None:
        try:
            s, h = t.builtin(lang)
            return {"subject": s, "html": h, "source": "built-in"}
        except Exception:  # noqa: BLE001
            logger.exception("built-in preview failed for %s", key)
    res = resolve(db, key, lang, variables)
    if res == DISABLED:
        s, h = render_custom(row.subject, row.body_html, variables)
        return {"subject": s, "html": h, "source": "disabled"}
    s, h = res if isinstance(res, tuple) else render_custom(*t.default(lang), variables)
    return {"subject": s, "html": h, "source": "custom" if row else "default"}


def save(db: Session, key: str, lang: str, subject: str, body_html: str, enabled: bool = True) -> dict:
    from .utils.rich_text import sanitize_rich_html

    lang = normalize_lang(lang)
    row = _override(db, key, lang)
    if row is None:
        row = models.EmailTemplateOverride(key=key, language=lang, subject="", body_html="")
        db.add(row)
    row.subject = (subject or "").strip() or T[key].default(lang)[0]
    row.body_html = sanitize_rich_html(body_html) or T[key].default(lang)[1]
    row.enabled = bool(enabled)
    db.commit()
    return template_state(db, key, lang)


def reset(db: Session, key: str, lang: str) -> dict:
    lang = normalize_lang(lang)
    row = _override(db, key, lang)
    if row is not None:
        db.delete(row)
        db.commit()
    return template_state(db, key, lang)
