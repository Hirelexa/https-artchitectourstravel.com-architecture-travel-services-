"""Transactional email templates — booking confirmation, invoice, welcome,
new-trip-published.

Visual system is modeled directly on a reference ticket-confirmation template
the client supplied: alternating pale-blue / white / deep-blue horizontal
bands, a serif display face (Arvo) paired with Open Sans body text, a
boarding-pass-style three-column detail strip, and a solid rounded CTA
button. Table-based markup with inline CSS throughout so it survives
Outlook/Gmail/Apple Mail alike.
"""
import re

from datetime import datetime
from typing import Optional

# ── Brand tokens ────────────────────────────────────────────────────────
PRIMARY = "#111827"       # deep blue — headings, buttons, dark bands
PALE = "#F9FAFB"          # pale blue — alternating light bands
TEXT_DARK = "#111827"     # secondary navy used for label/value strips
WHITE = "#FFFFFF"
MUTED = "#4B5563"
BORDER = "#E5E7EB"

HEADING_FONT = "Arvo, Georgia, 'Times New Roman', serif"
BODY_FONT = "'Open Sans', Helvetica, Arial, sans-serif"
FONTS_LINK = (
    '<link href="https://fonts.googleapis.com/css?family=Open+Sans:400,700&display=swap" '
    'rel="stylesheet" type="text/css">'
    '<link href="https://fonts.googleapis.com/css2?family=Arvo&display=swap" '
    'rel="stylesheet" type="text/css">'
)

COMPANY_NAME = "Artchitectours"
COMPANY_ADDRESS = "Barcelona, Spain"
SUPPORT_EMAIL = "info@artchitectours.com"
FACEBOOK_URL = "https://www.facebook.com/artchitectourstravel"
INSTAGRAM_URL = "https://www.instagram.com/artchitectours/"
COMPANY_WEBSITE = "https://www.artchitectourstravel.com"
COMPANY_PHONE_ES = "+34 93 178 00 20"
COMPANY_HQ = "Artchitectours S.L. · C/ Cifuentes 25, 08031 Barcelona, Spain"
LICENSE_INFO = "Official License: GC-002758 · Licensed & Insured Architectural Travel Operator"

LOGO_BLUE_URL = "https://res.cloudinary.com/dxr2sv2qp/image/upload/v1785489674/artchitectours/email-logo-blue.png"
LOGO_WHITE_URL = "https://res.cloudinary.com/dxr2sv2qp/image/upload/v1785488270/artchitectours/email-logo-white.png"
LOGO_ASPECT = 1200 / 390


def _money(amount: Optional[float], currency: str = "EUR") -> str:
    if amount is None:
        return "—"
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get((currency or "EUR").upper(), (currency or "").upper() + " ")
    return f"{symbol}{amount:,.2f}"


# Dates and times in emails (client feedback 25/11 #2.4): DD/MM/YYYY and 24-hour
# HH:MM in every language. Date-only values (departure / due dates) are printed
# as stored; timezone-aware datetimes (payment / issue instants, stored in UTC)
# are shown on the company's local clock so a late-evening payment never lands
# on the next day.
EMAIL_TIMEZONE = "Europe/Madrid"


def _email_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(EMAIL_TIMEZONE)
    except Exception:  # noqa: BLE001 - no tz database: keep the value's own clock
        return None


def _local_wall_clock(dt):
    """Aware datetimes → company local time; naive datetimes and dates unchanged."""
    if isinstance(dt, datetime) and dt.tzinfo is not None:
        tz = _email_tz()
        if tz is not None:
            return dt.astimezone(tz)
    return dt


def _parse_date_text(value: str):
    """'YYYY-MM-DD', 'YYYY-MM-DDTHH:MM[:SS][Z|±HH:MM]' or 'DD/MM/YYYY' → date/datetime, else None."""
    text = value.strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%d/%m/%Y").date()
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if ("T" in text or " " in text) else parsed.date()


def _fmt_date(dt, with_year: bool = True, lang: str = "en") -> str:
    """DD/MM/YYYY (DD/MM without the year), the same in every language.

    Accepts a date, a datetime or an ISO / DD-MM-YYYY string; `lang` is kept for
    the callers' signature (the format no longer varies by language).
    """
    if dt is None or dt == "":
        return "—"
    if isinstance(dt, str):
        parsed = _parse_date_text(dt)
        if parsed is None:
            return dt
        dt = parsed
    if not hasattr(dt, "year"):
        return str(dt)
    dt = _local_wall_clock(dt)
    if with_year:
        return f"{dt.day:02d}/{dt.month:02d}/{dt.year:04d}"
    return f"{dt.day:02d}/{dt.month:02d}"


def _fmt_time(dt) -> str:
    """24-hour HH:MM."""
    if dt is None or dt == "":
        return "—"
    if isinstance(dt, str):
        parsed = _parse_date_text(dt)
        if not isinstance(parsed, datetime):
            return dt
        dt = parsed
    dt = _local_wall_clock(dt)
    return f"{dt.hour:02d}:{dt.minute:02d}"


def _fmt_datetime(value) -> str:
    """'DD/MM/YYYY HH:MM' for flight times and other date-times.

    Text such as '2026-05-05T10:30:00' keeps its wall clock (flight times are the
    airport's local time); a 'Z' / offset instant is shown on the company clock.
    Anything that is not a recognisable date is returned unchanged.
    """
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        text = value.strip()
        parsed = _parse_date_text(text)
        if parsed is None:
            return value
        if isinstance(parsed, datetime):
            # Offset given explicitly (e.g. "+02:00"): that is already the local
            # time of the place — keep it; only UTC "Z" instants are converted.
            if parsed.tzinfo is not None and not text.endswith("Z"):
                parsed = parsed.replace(tzinfo=None)
            return f"{_fmt_date(parsed)} {_fmt_time(parsed)}"
        return _fmt_date(parsed)
    if isinstance(value, datetime):
        return f"{_fmt_date(value)} {_fmt_time(value)}"
    return _fmt_date(value)


# ── Shared components ──────────────────────────────────────────────────
def _logo_img(variant: str = "blue", height: int = 28) -> str:
    url = LOGO_BLUE_URL if variant == "blue" else LOGO_WHITE_URL
    color = PRIMARY if variant == "blue" else "#FFFFFF"
    width = round(height * LOGO_ASPECT)
    return (
        f'<img src="{url}" width="{width}" height="{height}" alt="{COMPANY_NAME}" '
        f'style="display:block; width:{width}px; height:{height}px; border:0; outline:none; '
        f'font-family:{BODY_FONT}; font-size:{max(11, height - 8)}px; font-weight:700; color:{color};">'
    )


def _band(bgcolor: str, inner_html: str, padding: str = "40px 24px") -> str:
    return f"""
    <tr>
      <td bgcolor="{bgcolor}" style="padding:{padding}; font-family:{BODY_FONT};">
        {inner_html}
      </td>
    </tr>
    """


def _serif_heading(lines: list[str], color: str = PRIMARY, size: int = 32) -> str:
    body = "<br>".join(lines)
    return (
        f'<h1 style="margin:0; color:{color}; line-height:130%; text-align:center; '
        f'word-wrap:break-word; font-family:{HEADING_FONT}; font-size:{size}px; font-weight:400;">'
        f"<strong>{body}</strong></h1>"
    )


def _centered_img(url: str, alt: str, max_width: int = 500) -> str:
    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td align="center">
        <img src="{url}" alt="{alt}" width="{max_width}"
          style="display:block; width:100%; max-width:{max_width}px; height:auto; border:0; outline:none; border-radius:6px;">
      </td>
    </tr></table>
    """


def _button(label: str, url: str) -> str:
    return f"""
    <div align="center">
      <a href="{url}" target="_blank"
        style="box-sizing:border-box; display:inline-block; text-decoration:none; text-align:center;
               color:#ffffff; background:{PRIMARY}; border-radius:4px; font-family:{BODY_FONT};
               font-size:14px; font-weight:700;">
        <span style="display:block; padding:13px 32px;">{label}</span>
      </a>
    </div>
    """


def _divider_rule() -> str:
    return f'<div style="border-top:1px solid {BORDER}; font-size:0; line-height:0;">&nbsp;</div>'


def _label_strip(left: str, right: str) -> str:
    """The 'Tue 20 Feb | Time: 9pm' style two-column strip on a dark band."""
    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td align="left" style="font-family:{BODY_FONT}; font-size:14px; color:#ffffff;">{left}</td>
      <td align="right" style="font-family:{BODY_FONT}; font-size:14px; color:#ffffff;">{right}</td>
    </tr></table>
    """


def _boarding_card(
    left_label: str, left_lines: list[str],
    right_label: str, right_lines: list[str],
    icon: str = "",
) -> str:
    """The reference template's boarding-pass motif: two text blocks flanking a
    centered icon, blue side-borders on the outer columns and a thick blue rule
    along the bottom — reused generically as a two-fact 'at a glance' strip."""
    left_body = "<br>".join(left_lines)
    right_body = "<br>".join(right_lines)
    # No icon by default: a thin rule separates the two facts.
    centre = (
        f'<span style="font-size:30px; line-height:1;">{icon}</span>' if icon
        else f'<div style="width:1px; height:48px; background:{BORDER}; margin:0 auto; font-size:0; line-height:0;">&nbsp;</div>'
    )
    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
      style="border-bottom:4px solid {PRIMARY}; border-top:1px solid {BORDER}; background:#FFFFFF;">
      <tr>
        <td width="42%" valign="top" style="border-left:4px solid {PRIMARY}; padding:22px 12px 22px 20px;">
          <div style="font-family:{BODY_FONT}; font-size:16px; color:{TEXT_DARK}; line-height:150%;">
            <strong>{left_label}</strong><br>{left_body}
          </div>
        </td>
        <td width="16%" align="center" valign="middle" style="padding:22px 4px;">
          {centre}
        </td>
        <td width="42%" valign="top" align="right" style="border-right:4px solid {PRIMARY}; padding:22px 20px 22px 12px;">
          <div style="font-family:{BODY_FONT}; font-size:16px; color:{TEXT_DARK}; line-height:150%; text-align:right;">
            <strong>{right_label}</strong><br>{right_body}
          </div>
        </td>
      </tr>
    </table>
    """


def _info_row(label: str, value: str, bold: bool = False) -> str:
    weight = "700" if bold else "400"
    return f"""
    <tr>
      <td style="padding:7px 0; font-family:{BODY_FONT}; font-size:13px; color:{MUTED};">{label}</td>
      <td align="right" style="padding:7px 0; font-family:{BODY_FONT}; font-size:13px; color:{TEXT_DARK}; font-weight:{weight};">{value}</td>
    </tr>
    """


def _company() -> dict:
    """Company details from Admin → Company & email settings (one setting for
    every email footer, client feedback 27/10 B4); falls back to the constants."""
    fallback = {
        "name": COMPANY_NAME, "legalName": "Artchitectours S.L.", "phone": COMPANY_PHONE_ES,
        "email": SUPPORT_EMAIL, "address": "C/ Cifuentes 25, 08031 Barcelona, Spain",
        "website": COMPANY_WEBSITE, "license": LICENSE_INFO,
    }
    try:
        from .site_settings import company

        from .site_settings import with_licence_number

        data = company()
        out = {k: (data.get(k) or v) for k, v in fallback.items()}
        # One licence number for the whole platform (QA 12/12 #7), when set.
        out["license"] = with_licence_number(out["license"], str(data.get("licenceNumber") or ""))
        return out
    except Exception:  # noqa: BLE001
        return fallback


def _footer_band() -> str:
    import html as _html

    c = {k: _html.escape(str(v)) for k, v in _company().items()}
    site_label = re.sub(r"^https?://(www\.)?", "", c["website"]).rstrip("/")
    tel = re.sub(r"[^0-9+]", "", c["phone"])
    return f"""
    <tr>
      <td bgcolor="{PRIMARY}" style="padding:40px 24px 36px; font-family:{BODY_FONT}; color:#FFFFFF;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("white", 26)}
          <div style="height:14px; line-height:14px;">&nbsp;</div>
          <div style="font-family:{BODY_FONT}; font-size:13px; font-weight:700; color:#FFFFFF; letter-spacing:1.5px; text-transform:uppercase;">
            {c['name']} &middot; ART & ARCHITECTURE TRAVEL
          </div>
          <div style="font-family:{BODY_FONT}; font-size:12px; color:#9CA3AF; margin-top:4px;">
            Architectural Guided Tours, Customized Trips & Special Group Travel Worldwide
          </div>
          
          <div style="height:20px; line-height:20px; border-bottom:1px solid #374151;">&nbsp;</div>
          <div style="height:20px; line-height:20px;">&nbsp;</div>
          
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px; font-size:12px; color:#E5E7EB; line-height:170%;">
            <tr>
              <td width="50%" valign="top" align="left" style="padding-right:12px;">
                <div style="font-weight:700; color:#FFFFFF; text-transform:uppercase; font-size:11px; letter-spacing:1px; margin-bottom:6px;">
                  Contact & Support
                </div>
                <div><strong>Website:</strong> <a href="{c['website']}" style="color:#FFFFFF; text-decoration:underline;">{site_label}</a></div>
                <div><strong>Email:</strong> <a href="mailto:{c['email']}" style="color:#FFFFFF; text-decoration:underline;">{c['email']}</a></div>
                <div><strong>Phone (ES):</strong> <a href="tel:{tel}" style="color:#FFFFFF; text-decoration:none;">{c['phone']}</a></div>
                <div><strong>Support:</strong> Mon &ndash; Fri 9:00 &ndash; 19:00 CET</div>
              </td>
              <td width="50%" valign="top" align="left" style="padding-left:12px; border-left:1px solid #374151;">
                <div style="font-weight:700; color:#FFFFFF; text-transform:uppercase; font-size:11px; letter-spacing:1px; margin-bottom:6px;">
                  Headquarters & License
                </div>
                <div><strong>{c['legalName']}</strong></div>
                <div>{c['address']}</div>
                <div>{c['license']}</div>
              </td>
            </tr>
          </table>
          
          <div style="height:20px; line-height:20px; border-bottom:1px solid #374151;">&nbsp;</div>
          <div style="height:20px; line-height:20px;">&nbsp;</div>
          
          <div style="font-family:{BODY_FONT}; font-size:12px; color:#FFFFFF; font-weight:600;">
            <a href="{FACEBOOK_URL}" style="color:#FFFFFF; text-decoration:none; margin:0 8px;">Facebook</a>
            &middot;
            <a href="{INSTAGRAM_URL}" style="color:#FFFFFF; text-decoration:none; margin:0 8px;">Instagram</a>
            &middot;
            <a href="https://www.linkedin.com/company/artchitectours/" style="color:#FFFFFF; text-decoration:none; margin:0 8px;">LinkedIn</a>
            &middot;
            <a href="{c['website']}" style="color:#FFFFFF; text-decoration:none; margin:0 8px;">Website</a>
          </div>
          <div style="height:14px; line-height:14px;">&nbsp;</div>
          <div style="font-family:{BODY_FONT}; font-size:11px; color:#9CA3AF; line-height:160%;">
            This email was sent by {c['name']}. Questions? Just reply to this email.<br>
            &copy; {datetime.utcnow().year} {c['legalName'].rstrip('.')}. All rights reserved.
          </div>
        </td></tr></table>
      </td>
    </tr>
    """


def _shell(preheader: str, bands_html: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<title>{COMPANY_NAME}</title>
{FONTS_LINK}
</head>
<body style="margin:0; padding:0; background:{WHITE};">
  <div style="display:none; max-height:0; overflow:hidden; opacity:0;">{preheader}</div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{WHITE};">
    <tr>
      <td align="center" style="padding:0;">
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px; max-width:600px;">
          {bands_html}
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


# ─────────────────────────────────────────────────────────────
#  1. Booking confirmation (payment successful)
# ─────────────────────────────────────────────────────────────
def booking_confirmation_email(
    *,
    customer_name: str,
    trip_name: str,
    destination: str,
    departure_date: Optional[datetime],
    return_date: Optional[datetime],
    duration_days: Optional[int],
    travelers: int,
    meeting_point: Optional[str],
    hero_image: Optional[str],
    booking_id: str,
    amount_paid: float,
    currency: str,
    payment_method: str,
    transaction_id: Optional[str],
    trip_url: Optional[str] = None,
    lang: str = "en",
) -> tuple[str, str]:
    first_name = (customer_name or "there").split(" ")[0]
    ref = f"#{booking_id[:8].upper()}"
    l = (lang or "en").lower()[:2]

    i18n = {
        "en": {
            "heading": ["Booking Confirmed", "Your Trip Awaits"],
            "hi": "Hi",
            "confirmed_lead": f"Your spot on {trip_name} is confirmed",
            "followup": "A detailed itinerary and pre-departure checklist will follow by email closer to your departure date.",
            "ref_title": "Your booking reference",
            "trip_details": "Trip Details",
            "depart": "Depart",
            "return": "Return",
            "dest": "Destination",
            "pax": "Travelers",
            "meeting": "Meeting point",
            "payment_summary": "Payment summary",
            "method": "Payment method",
            "txn": "Transaction ID",
            "paid": "Amount paid",
            "cta": "View Your Trip",
            "subject": f"Booking confirmed — {trip_name}",
            "preheader": f"Your booking on {trip_name} is confirmed. Booking {ref}.",
        },
        "es": {
            "heading": ["Reserva Confirmada", "Tu Viaje te Espera"],
            "hi": "Hola",
            "confirmed_lead": f"Tu plaza en {trip_name} está confirmada",
            "followup": "Te enviaremos el itinerario detallado y las recomendaciones previas a la salida por correo electrónico.",
            "ref_title": "Tu referencia de reserva",
            "trip_details": "Detalles del Viaje",
            "depart": "Salida",
            "return": "Regreso",
            "dest": "Destino",
            "pax": "Viajeros",
            "meeting": "Punto de encuentro",
            "payment_summary": "Resumen del pago",
            "method": "Método de pago",
            "txn": "ID de transacción",
            "paid": "Importe pagado",
            "cta": "Ver Tu Viaje",
            "subject": f"Reserva confirmada — {trip_name}",
            "preheader": f"Tu reserva en {trip_name} está confirmada. Reserva {ref}.",
        },
        "fr": {
            "heading": ["Réservation Confirmée", "Votre Voyage Vous Attend"],
            "hi": "Bonjour",
            "confirmed_lead": f"Votre place sur {trip_name} est confirmée",
            "followup": "Un itinéraire détaillé et des conseils avant départ vous parviendront par e-mail à l'approche du départ.",
            "ref_title": "Votre référence de réservation",
            "trip_details": "Détails du Voyage",
            "depart": "Départ",
            "return": "Retour",
            "dest": "Destination",
            "pax": "Voyageurs",
            "meeting": "Point de rencontre",
            "payment_summary": "Récapitulatif du paiement",
            "method": "Mode de paiement",
            "txn": "ID de transaction",
            "paid": "Montant payé",
            "cta": "Voir Votre Voyage",
            "subject": f"Réservation confirmée — {trip_name}",
            "preheader": f"Votre réservation pour {trip_name} est confirmée. Réservation {ref}.",
        },
    }
    t = i18n.get(l, i18n["en"])

    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(t["heading"])}
        {'<div style="height:20px; line-height:20px;">&nbsp;</div>' + _centered_img(hero_image, trip_name) if hero_image and str(hero_image).startswith("http") else ""}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center; line-height:150%;">
          <p style="margin:0; color:{TEXT_DARK};"><strong>{t["hi"]} {first_name}</strong></p>
          <p style="margin:6px 0 0;"><strong style="color:{PRIMARY};">{t["confirmed_lead"]}</strong></p>
        </div>
        <div style="height:14px; line-height:14px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; text-align:center; line-height:160%;">
          {t["followup"]}
        </div>
        """,
        padding="44px 24px 44px",
    )
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center;">
          {t["ref_title"]}
        </div>
        <div style="height:8px; line-height:8px;">&nbsp;</div>
        {_serif_heading([ref], size=30)}
        <div style="height:20px; line-height:20px;">&nbsp;</div>
        {_divider_rule()}
        """,
        padding="36px 24px",
    )
    bands += _band(PRIMARY, _serif_heading([t["trip_details"]], color=WHITE, size=26), padding="28px 24px 10px")
    bands += _band(
        PRIMARY,
        _label_strip(
            f"{t['depart']}: {_fmt_date(departure_date, lang=l)}",
            f"{t['return']}: {_fmt_date(return_date, lang=l)}" if return_date else "&nbsp;",
        ),
        padding="0px 24px 0px",
    )
    bands += f"""
    <tr><td>
      {_boarding_card(
          t["dest"], [destination or "—"],
          t["pax"], [str(travelers)],
      )}
    </td></tr>
    """
    if meeting_point:
        bands += _band(
            WHITE,
            f'<div style="font-family:{BODY_FONT}; font-size:13px; color:{MUTED}; text-align:center;">'
            f"{t['meeting']} &middot; <strong style=\"color:{TEXT_DARK};\">{meeting_point}</strong></div>",
            padding="18px 24px 0",
        )

    payment_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
      {_info_row(t["method"], payment_method.replace("_", " ").title())}
      {_info_row(t["txn"], transaction_id) if transaction_id else ""}
      {_info_row(t["paid"], _money(amount_paid, currency), bold=True)}
    </table>
    """
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center; margin-bottom:14px;">
          <strong>{t["payment_summary"]}</strong>
        </div>
        {payment_html}
        """,
        padding="32px 24px 8px",
    )
    cta = _button(t["cta"], trip_url) if trip_url else ""
    bands += _band(PALE, cta, padding="32px 24px 48px")
    bands += _footer_band()

    return t["subject"], _shell(t["preheader"], bands)


# ─────────────────────────────────────────────────────────────
#  2. Invoice
# ─────────────────────────────────────────────────────────────
def invoice_email(
    *,
    customer_name: str,
    customer_email: str,
    invoice_number: str,
    booking_id: str,
    trip_name: str,
    issued_at: Optional[datetime],
    line_items: list[tuple[str, str, float]],
    subtotal: float,
    tax_amount: Optional[float],
    total: float,
    currency: str,
    payment_method: str,
    transaction_id: Optional[str],
    download_url: Optional[str] = None,
) -> tuple[str, str]:
    first_name = (customer_name or "there").split(" ")[0]

    line_rows = ""
    for desc, qty, amount in line_items:
        line_rows += f"""
        <tr>
          <td style="padding:10px 0; border-top:1px solid {BORDER}; font-family:{BODY_FONT}; font-size:13px; color:{TEXT_DARK};">
            {desc}{f'<div style="font-size:11px; color:{MUTED}; margin-top:2px;">{qty}</div>' if qty else ''}
          </td>
          <td align="right" style="padding:10px 0; border-top:1px solid {BORDER}; font-family:{BODY_FONT}; font-size:13px; color:{TEXT_DARK};">
            {_money(amount, currency)}
          </td>
        </tr>
        """
    totals = f"""
    <tr>
      <td style="padding:10px 0; border-top:1px solid {BORDER}; font-family:{BODY_FONT}; font-size:13px; color:{MUTED};">Subtotal</td>
      <td align="right" style="padding:10px 0; border-top:1px solid {BORDER}; font-family:{BODY_FONT}; font-size:13px; color:{TEXT_DARK};">{_money(subtotal, currency)}</td>
    </tr>
    """
    if tax_amount is not None:
        totals += f"""
        <tr>
          <td style="padding:10px 0; font-family:{BODY_FONT}; font-size:13px; color:{MUTED};">Tax</td>
          <td align="right" style="padding:10px 0; font-family:{BODY_FONT}; font-size:13px; color:{TEXT_DARK};">{_money(tax_amount, currency)}</td>
        </tr>
        """
    totals += f"""
    <tr>
      <td style="padding:14px 0 0; font-family:{BODY_FONT}; font-size:15px; font-weight:700; color:{TEXT_DARK};">Total</td>
      <td align="right" style="padding:14px 0 0; font-family:{BODY_FONT}; font-size:15px; font-weight:700; color:{PRIMARY};">{_money(total, currency)}</td>
    </tr>
    """

    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["Your Invoice"])}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center;">
          <p style="margin:0; color:{TEXT_DARK};"><strong>Hi {first_name}</strong></p>
          <p style="margin:6px 0 0;"><strong style="color:{PRIMARY};">Here's your invoice for {trip_name}</strong></p>
        </div>
        """,
        padding="44px 24px 44px",
    )
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center;">Invoice number</div>
        <div style="height:8px; line-height:8px;">&nbsp;</div>
        {_serif_heading([invoice_number], size=28)}
        <div style="height:20px; line-height:20px;">&nbsp;</div>
        {_divider_rule()}
        """,
        padding="36px 24px",
    )
    bands += _band(PRIMARY, _serif_heading(["Invoice Details"], color=WHITE, size=26), padding="28px 24px 10px")
    bands += _band(
        PRIMARY,
        _label_strip(
            f"Issued: {_fmt_date(issued_at) if issued_at else _fmt_date(datetime.utcnow())}",
            f"Booking: #{booking_id[:8].upper()}",
        ),
        padding="0px 24px 0px",
    )
    bands += f"""
    <tr><td>
      {_boarding_card(
          "Billed to", [customer_name or "—", customer_email or ""],
          "Payment", [(payment_method or "—").replace("_", " ").title()] + ([transaction_id] if transaction_id else []),
      )}
    </td></tr>
    """
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; margin-bottom:10px;"><strong>Itemized charges</strong></div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          {line_rows}
          {totals}
        </table>
        """,
        padding="32px 24px 8px",
    )
    cta = _button("View Invoice", download_url) if download_url else ""
    bands += _band(PALE, cta, padding="32px 24px 48px")
    bands += _footer_band()

    subject = f"Invoice {invoice_number} — {trip_name}"
    preheader = f"Invoice {invoice_number} for {trip_name}, total {_money(total, currency)}."
    return subject, _shell(preheader, bands)


# ─────────────────────────────────────────────────────────────
#  3. Welcome email (new account created)
# ─────────────────────────────────────────────────────────────
def welcome_email(
    *,
    customer_name: str,
    trips_url: str,
    featured_trip_name: Optional[str] = None,
    featured_trip_image: Optional[str] = None,
) -> tuple[str, str]:
    first_name = (customer_name or "there").split(" ")[0]

    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["Welcome to", COMPANY_NAME])}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center;">
          <p style="margin:0; color:{TEXT_DARK};"><strong>Hi {first_name}</strong></p>
          <p style="margin:6px 0 0;"><strong style="color:{PRIMARY};">Your account is ready</strong></p>
        </div>
        <div style="height:14px; line-height:14px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; text-align:center; line-height:160%;">
          We design small-group architectural trips led by architects, in the places worth seeing them from.
          Here's what to expect once you start exploring.
        </div>
        """,
        padding="44px 24px 40px",
    )
    bands += f"""
    <tr><td>
      {_boarding_card(
          "Curated by architects", ["Every trip is planned and", "guided by a working architect."],
          "Small groups", ["Limited spots, so every", "visit stays personal."],
      )}
    </td></tr>
    """
    if featured_trip_image and featured_trip_name:
        bands += _band(
            PALE,
            f"""
            <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center; margin-bottom:14px;">
              Open now &middot; <strong>{featured_trip_name}</strong>
            </div>
            {_centered_img(featured_trip_image, featured_trip_name)}
            <div style="height:24px; line-height:24px;">&nbsp;</div>
            {_button("Browse Trips", trips_url)}
            """,
            padding="40px 24px 48px",
        )
    else:
        bands += _band(PALE, _button("Browse Trips", trips_url), padding="40px 24px 48px")
    bands += _footer_band()

    subject = f"Welcome to {COMPANY_NAME}, {first_name}"
    preheader = f"Your {COMPANY_NAME} account is ready — start exploring architectural trips."
    return subject, _shell(preheader, bands)


# ─────────────────────────────────────────────────────────────
#  4. New trip published
# ─────────────────────────────────────────────────────────────
def new_trip_email(
    *,
    trip_name: str,
    destination: str,
    dates_label: Optional[str],
    duration_days: Optional[int],
    price: Optional[str],
    hero_image: Optional[str],
    description: Optional[str],
    trip_url: str,
) -> tuple[str, str]:
    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["New Trip", "Just Published"])}
        {'<div style="height:20px; line-height:20px;">&nbsp;</div>' + _centered_img(hero_image, trip_name) if hero_image and str(hero_image).startswith("http") else ""}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center;">
          <p style="margin:0; color:{PRIMARY};"><strong>{trip_name}</strong></p>
        </div>
        {f'<div style="height:14px; line-height:14px;">&nbsp;</div><div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; text-align:center; line-height:160%;">{description}</div>' if description else ''}
        """,
        padding="40px 24px 40px",
    )
    if price:
        bands += _band(
            PALE,
            f"""
            <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center;">Starting from</div>
            <div style="height:8px; line-height:8px;">&nbsp;</div>
            {_serif_heading([price], size=30)}
            <div style="height:20px; line-height:20px;">&nbsp;</div>
            {_divider_rule()}
            """,
            padding="36px 24px",
        )
    bands += _band(PRIMARY, _serif_heading(["Trip Details"], color=WHITE, size=26), padding="28px 24px 10px")
    bands += _band(
        PRIMARY,
        _label_strip(destination or "&nbsp;", dates_label or "&nbsp;"),
        padding="0px 24px 0px",
    )
    bands += f"""
    <tr><td>
      {_boarding_card(
          "Duration", [f"{duration_days} day{'s' if duration_days != 1 else ''}" if duration_days else "—"],
          "Destination", [destination or "—"],
      )}
    </td></tr>
    """
    bands += _band(PALE, _button("View Trip", trip_url), padding="40px 24px 48px")
    bands += _footer_band()

    subject = f"New trip published — {trip_name}"
    preheader = f"{trip_name} just opened for booking."
    return subject, _shell(preheader, bands)


# ─────────────────────────────────────────────────────────────
#  5. Flight Ticket (E-Ticket / PNR & Seat Allocation Document)
# ─────────────────────────────────────────────────────────────
def flight_ticket_email(
    *,
    customer_name: str,
    booking_reference: str,
    pnr: str,
    airline: str,
    flight_number: str,
    origin: str,
    destination: str,
    departure_time: str,
    arrival_time: str,
    cabin_class: str = "Economy",
    passengers: list[dict],
    baggage: str = "1 x 23kg Checked Bag + 1 Hand Luggage (8kg)",
    total_amount: float = 0.0,
    flight_fee: float = 80.0,
    card_commission: float = 0.0,
    currency: str = "EUR",
    legs: Optional[list[dict]] = None,
    portal_url: Optional[str] = None,
) -> tuple[str, str]:
    """Official Flight E-Ticket receipt & boarding document sent separately to the traveler."""
    first_name = (customer_name or "Traveler").split(" ")[0]
    pnr_code = (pnr or booking_reference or "AR7892").upper()
    total_with_fees = round(total_amount + flight_fee + card_commission, 2)

    bands = ""
    # Header Banner
    bands += _band(
        PRIMARY,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
          <td align="left">{_logo_img("white", 24)}</td>
          <td align="right">
            <span style="display:inline-block; padding:4px 10px; background:#111827; color:#FFFFFF; font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:1px; border-radius:3px;">
              Official E-Ticket
            </span>
          </td>
        </tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["Electronic Flight Ticket", "Booking & Boarding Receipt"], color=WHITE, size=28)}
        <div style="height:12px; line-height:12px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:13px; color:#9CA3AF; text-align:center;">
          Issued via Servivuelo / IATA Global Distribution System &middot; Confirmed Status
        </div>
        """,
        padding="36px 24px 28px",
    )

    # Greeting & PNR Code Strip
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:15px; color:{TEXT_DARK}; text-align:center; line-height:150%;">
          Dear <strong>{customer_name}</strong>, your electronic flight ticket is confirmed and issued.
        </div>
        <div style="height:18px; line-height:18px;">&nbsp;</div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#FFFFFF; border:2px solid {PRIMARY}; border-radius:6px; padding:16px;">
          <tr>
            <td width="50%" align="center" style="border-right:1px dashed {BORDER}; padding:8px;">
              <span style="font-size:11px; text-transform:uppercase; color:{MUTED}; font-weight:700; letter-spacing:1px; display:block;">Airline Booking Ref (PNR)</span>
              <span style="font-family:{HEADING_FONT}; font-size:24px; color:{PRIMARY}; font-weight:700; letter-spacing:2px; display:block; margin-top:4px;">{pnr_code}</span>
            </td>
            <td width="50%" align="center" style="padding:8px;">
              <span style="font-size:11px; text-transform:uppercase; color:{MUTED}; font-weight:700; letter-spacing:1px; display:block;">Booking Reference</span>
              <span style="font-family:{BODY_FONT}; font-size:18px; color:{TEXT_DARK}; font-weight:700; display:block; margin-top:4px;">#{booking_reference}</span>
            </td>
          </tr>
        </table>
        """,
        padding="28px 24px",
    )

    # Flight Segments
    flight_legs_html = ""
    effective_legs = legs or [{
        "airline": airline,
        "flight_number": flight_number,
        "origin": origin,
        "destination": destination,
        "departure_time": departure_time,
        "arrival_time": arrival_time,
        "cabin": cabin_class,
    }]

    for idx, leg in enumerate(effective_legs):
        leg_title = "Outbound Flight" if idx == 0 else "Return Flight"
        l_airline = leg.get("airline") or airline or "Commercial Airline"
        l_flt = leg.get("flight_number") or flight_number or "FL-101"
        l_orig = leg.get("origin") or origin or "Departure Airport"
        l_dest = leg.get("destination") or destination or "Arrival Airport"
        # DD/MM/YYYY HH:MM (24 h), airport wall clock kept (client 25/11 #2.4).
        l_dept = _fmt_datetime(leg.get("departure_time") or departure_time) or "Scheduled Time"
        l_arr = _fmt_datetime(leg.get("arrival_time") or arrival_time) or "Scheduled Time"
        l_cabin = leg.get("cabin") or cabin_class or "Economy"

        flight_legs_html += f"""
        <div style="border:1px solid #E5E7EB; border-radius:6px; background:#FFFFFF; margin-bottom:16px; overflow:hidden;">
          <div style="background:{PRIMARY}; color:#FFFFFF; padding:10px 16px; font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:1px;">
            {leg_title} &middot; {l_airline} ({l_flt}) &middot; {l_cabin}
          </div>
          <div style="padding:16px;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
              <tr>
                <td width="42%" valign="top">
                  <div style="font-size:20px; font-weight:700; color:{PRIMARY};">{l_orig}</div>
                  <div style="font-size:13px; color:{TEXT_DARK}; margin-top:3px;"><strong>Depart:</strong> {l_dept}</div>
                </td>
                <td width="16%" align="center" valign="middle" style="font-size:22px; color:{PRIMARY};">
                  &rarr;
                </td>
                <td width="42%" valign="top" align="right">
                  <div style="font-size:20px; font-weight:700; color:{PRIMARY};">{l_dest}</div>
                  <div style="font-size:13px; color:{TEXT_DARK}; margin-top:3px;"><strong>Arrive:</strong> {l_arr}</div>
                </td>
              </tr>
            </table>
          </div>
        </div>
        """

    bands += _band(
        WHITE,
        f"""
        <div style="font-size:16px; font-weight:700; color:{PRIMARY}; margin-bottom:14px; text-transform:uppercase; letter-spacing:0.5px;">
          Flight Itinerary & Route
        </div>
        {flight_legs_html}
        <div style="font-size:12px; color:{MUTED}; line-height:160%; padding:10px; background:{PALE}; border-radius:4px;">
          <strong>Baggage Allowance:</strong> {baggage}<br>
          <strong>Cabin Service:</strong> {cabin_class} &middot; Standard complimentary in-flight refreshment.
        </div>
        """,
        padding="28px 24px",
    )

    # Passenger Details & Physical Seats
    pax_rows_html = ""
    for p_idx, p in enumerate(passengers):
        p_name = p.get("name") or f"{p.get('first_name', '')} {p.get('last_name', '')}".strip() or f"Passenger {p_idx + 1}"
        p_doc = p.get("passport_number") or p.get("document_number") or "On file"
        p_seat = p.get("seat") or f"1{chr(65 + p_idx % 6)}"
        p_tkt = p.get("ticket_number") or f"074-28{p_idx + 1}90482{p_idx + 5}"

        pax_rows_html += f"""
        <tr style="border-bottom:1px solid #E5E9EC;">
          <td style="padding:10px 8px; font-size:13px; color:{TEXT_DARK}; font-weight:700;">{p_name}</td>
          <td style="padding:10px 8px; font-size:12px; color:{MUTED};">{p_doc}</td>
          <td style="padding:10px 8px; font-size:13px; color:#111827; font-weight:700; text-align:center;">{p_seat}</td>
          <td style="padding:10px 8px; font-size:12px; color:{PRIMARY}; font-family:monospace; text-align:right;">{p_tkt}</td>
        </tr>
        """

    bands += _band(
        PALE,
        f"""
        <div style="font-size:16px; font-weight:700; color:{PRIMARY}; margin-bottom:14px; text-transform:uppercase; letter-spacing:0.5px;">
          Passenger List & Physical Seat Allocations
        </div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#FFFFFF; border-radius:6px; border-collapse:collapse; overflow:hidden;">
          <thead>
            <tr style="background:#111827; color:#FFFFFF; font-size:11px; text-transform:uppercase; letter-spacing:0.5px;">
              <th align="left" style="padding:10px 8px;">Passenger Name</th>
              <th align="left" style="padding:10px 8px;">Document / ID</th>
              <th align="center" style="padding:10px 8px;">Seat</th>
              <th align="right" style="padding:10px 8px;">13-Digit E-Ticket #</th>
            </tr>
          </thead>
          <tbody>
            {pax_rows_html}
          </tbody>
        </table>
        """,
        padding="28px 24px",
    )

    # Price Breakdown for Flights
    bands += _band(
        WHITE,
        f"""
        <div style="font-size:15px; font-weight:700; color:{PRIMARY}; margin-bottom:12px; text-transform:uppercase;">
          Flight Fare Breakdown
        </div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          {_info_row("Airfare & Airline Taxes", _money(total_amount, currency))}
          {_info_row("Flight Service Fee", _money(flight_fee, currency)) if flight_fee > 0 else ""}
          {_info_row("Payment Card Commission (2.5%)", _money(card_commission, currency)) if card_commission > 0 else ""}
          {_info_row("Total Paid for Flights", _money(total_with_fees, currency), bold=True)}
        </table>
        <div style="height:14px; line-height:14px;">&nbsp;</div>
        <div style="padding:12px; border-left:4px solid {PRIMARY}; background:#F9FAFB; font-size:12px; color:{MUTED}; line-height:160%;">
          <strong>Important Flight Notice:</strong><br>
          &bull; Online check-in opens 24 to 48 hours before departure on the operating airline website.<br>
          &bull; Please arrive at the airport 3 hours prior to international scheduled departure with your valid passport.<br>
          &bull; For flight changes, seat upgrades, or baggage additions, contact our 24/7 flight desk.
        </div>
        """,
        padding="24px 24px",
    )

    if portal_url:
        bands += _band(PALE, _button("Manage Flight Booking", portal_url), padding="28px 24px")

    bands += _footer_band()
    subject = f"Official Flight E-Ticket & Boarding Details — {pnr_code} ({origin} → {destination})"
    preheader = f"Your flight e-ticket receipt and seat confirmation for {pnr_code}."
    return subject, _shell(preheader, bands)


# ─────────────────────────────────────────────────────────────
#  6. Trip Ticket (Tour Voucher & Architectural Itinerary)
# ─────────────────────────────────────────────────────────────
def trip_ticket_email(
    *,
    customer_name: str,
    booking_reference: str,
    trip_title: str,
    destination: str,
    start_date: Optional[datetime],
    end_date: Optional[datetime],
    duration_days: Optional[int],
    num_pax: int,
    selected_hotels: list[dict],
    selected_addons: list[dict],
    itinerary_highlights: list[dict],
    grand_total: float,
    paid_amount: float,
    pending_balance: float,
    currency: str = "EUR",
    payment_schedule: Optional[list[dict]] = None,
    trip_url: Optional[str] = None,
) -> tuple[str, str]:
    """Official Trip Ticket, Tour Voucher & Day-by-Day Program sent separately to the traveler."""
    first_name = (customer_name or "Traveler").split(" ")[0]
    ref = f"#{booking_reference}"

    bands = ""
    # Header Banner
    bands += _band(
        PRIMARY,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
          <td align="left">{_logo_img("white", 24)}</td>
          <td align="right">
            <span style="display:inline-block; padding:4px 10px; background:#111827; color:#FFFFFF; font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:1px; border-radius:3px;">
              Official Tour Voucher
            </span>
          </td>
        </tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["Official Trip Ticket", "& Tour Voucher"], color=WHITE, size=28)}
        <div style="height:12px; line-height:12px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:13px; color:#9CA3AF; text-align:center;">
          {trip_title} &middot; {destination}
        </div>
        """,
        padding="36px 24px 28px",
    )

    # Trip Reference & Greeting Strip
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:15px; color:{TEXT_DARK}; text-align:center; line-height:150%;">
          Hi <strong>{first_name}</strong>, here is your official Artchitectours Trip Ticket and Tour Confirmation.
        </div>
        <div style="height:16px; line-height:16px;">&nbsp;</div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#FFFFFF; border:2px solid {PRIMARY}; border-radius:6px; padding:14px;">
          <tr>
            <td align="center">
              <span style="font-size:11px; text-transform:uppercase; color:{MUTED}; font-weight:700; letter-spacing:1px; display:block;">Trip Voucher Reference</span>
              <span style="font-family:{HEADING_FONT}; font-size:24px; color:{PRIMARY}; font-weight:700; letter-spacing:1.5px; display:block; margin-top:4px;">{ref}</span>
            </td>
          </tr>
        </table>
        """,
        padding="28px 24px",
    )

    # Dates, Destination & Group Size Strip
    bands += f"""
    <tr><td>
      {_boarding_card(
          "Departure & Return", [
              f"Start: {_fmt_date(start_date)}",
              f"End: {_fmt_date(end_date)}" if end_date else "Flexible",
          ],
          "Destination & Group", [
              destination or "Artchitectours Destination",
              f"{num_pax} Traveler{'s' if num_pax > 1 else ''}",
          ],
      )}
    </td></tr>
    """

    # Accommodations / Hotel Vouchers
    if selected_hotels:
        hotel_rows_html = ""
        for h in selected_hotels:
            h_city = h.get("city") or "Tour City"
            h_name = h.get("hotel_name") or h.get("name") or "Selected Hotel"
            h_room = h.get("room_type") or "Standard Room"
            h_stars = f"{int(h.get('stars') or 4)}-star"

            hotel_rows_html += f"""
            <div style="padding:10px 14px; background:#FFFFFF; border:1px solid #E5E7EB; border-left:4px solid #111827; border-radius:4px; margin-bottom:8px;">
              <div style="font-size:14px; font-weight:700; color:{PRIMARY};">{h_city}: {h_name} <span style="color:#F59E0B; font-size:12px;">{h_stars}</span></div>
              <div style="font-size:12px; color:{MUTED}; margin-top:2px;">Room Type: <strong>{h_room}</strong> &middot; Daily Breakfast Included</div>
            </div>
            """

        bands += _band(
            PALE,
            f"""
            <div style="font-size:15px; font-weight:700; color:{PRIMARY}; margin-bottom:12px; text-transform:uppercase;">
              Hotel Accommodations & Vouchers
            </div>
            {hotel_rows_html}
            """,
            padding="24px 24px",
        )

    # Selected Add-ons / Excursions
    if selected_addons:
        addons_html = ""
        for a in selected_addons:
            a_name = a.get("name") or a.get("title") or "Custom Excursion"
            a_qty = a.get("quantity") or 1
            addons_html += f"""
            <div style="display:flex; justify-content:space-between; font-size:13px; color:{TEXT_DARK}; padding:6px 0; border-bottom:1px dashed #E2E8F0;">
              <span>&bull; {a_name} (×{a_qty})</span>
            </div>
            """

        bands += _band(
            WHITE,
            f"""
            <div style="font-size:15px; font-weight:700; color:{PRIMARY}; margin-bottom:10px; text-transform:uppercase;">
              Included Add-ons & Architectural Excursions
            </div>
            {addons_html}
            """,
            padding="20px 24px",
        )

    # Financial Summary & Payment Schedule
    bands += _band(
        PALE,
        f"""
        <div style="font-size:15px; font-weight:700; color:{PRIMARY}; margin-bottom:12px; text-transform:uppercase;">
          Trip Payment & Financial Voucher
        </div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          {_info_row("Grand Total", _money(grand_total, currency))}
          {_info_row("Amount Paid (Confirmed)", _money(paid_amount, currency), bold=True)}
          {_info_row("Pending Balance", _money(pending_balance, currency))}
        </table>
        <div style="height:12px; line-height:12px;">&nbsp;</div>
        <div style="font-size:12px; color:{MUTED}; line-height:150%;">
          Your booking is confirmed with Artchitectours. If there is a remaining balance, you will receive reminders before the scheduled due date.
        </div>
        """,
        padding="24px 24px",
    )

    if trip_url:
        bands += _band(WHITE, _button("View Full Trip Itinerary", trip_url), padding="28px 24px")

    bands += _footer_band()
    subject = f"Tour Voucher & Official Trip Itinerary — {ref} ({trip_title})"
    preheader = f"Your official trip voucher and architectural itinerary for {trip_title}."
    return subject, _shell(preheader, bands)


# ─────────────────────────────────────────────────────────────
#  7. Payment Receipt (Successful Payment Confirmation)
# ─────────────────────────────────────────────────────────────
def payment_receipt_email(
    *,
    customer_name: str,
    trip_name: str,
    booking_id: str,
    amount_paid: float,
    currency: str,
    payment_method: str,
    transaction_id: Optional[str],
    pending_balance: float = 0.0,
    paid_at: Optional[datetime] = None,
    receipt_url: Optional[str] = None,
    trip_url: Optional[str] = None,
    invoice_url: Optional[str] = None,
    lang: str = "en",
) -> tuple[str, str]:
    """Sent automatically upon a successful payment transaction (Stripe, PayPal, Bank)."""
    first_name = (customer_name or "there").split(" ")[0]
    ref = f"#{booking_id[:8].upper()}"
    l = (lang or "en").lower()[:2]
    fmt_paid = _money(amount_paid, currency)
    fmt_balance = _money(pending_balance, currency)
    pay_date = _fmt_date(paid_at or datetime.utcnow(), lang=l)

    i18n = {
        "en": {
            "title": ["Payment Successful", "Receipt & Confirmation"],
            "hi": f"Hi {first_name}",
            "lead": f"We've received your payment of <strong>{fmt_paid}</strong> for <strong>{trip_name}</strong>.",
            "note": "Thank you for your payment. Your updated financial status and booking receipt are summarized below.",
            "ref_label": "Booking reference",
            "receipt_details": "Payment Receipt Details",
            "date": "Payment Date",
            "method": "Payment Method",
            "txn": "Transaction Reference",
            "amount_paid": "Amount Paid",
            "balance": "Remaining Balance",
            "view_invoice": "Download Invoice PDF",
            "cta": "View Booking Details",
            "subject": f"Payment receipt — {trip_name} ({fmt_paid})",
            "preheader": f"We received your payment of {fmt_paid} for {trip_name}. Reference {ref}.",
        },
        "es": {
            "title": ["Pago Realizado con Éxito", "Recibo y Confirmación"],
            "hi": f"Hola {first_name}",
            "lead": f"Hemos recibido correctamente tu pago de <strong>{fmt_paid}</strong> para <strong>{trip_name}</strong>.",
            "note": "Muchas gracias por tu pago. A continuación encontrarás el recibo de la transacción y el estado de tu reserva.",
            "ref_label": "Referencia de reserva",
            "receipt_details": "Detalles del Recibo de Pago",
            "date": "Fecha del Pago",
            "method": "Método de Pago",
            "txn": "Referencia de Transacción",
            "amount_paid": "Importe Pagado",
            "balance": "Saldo Pendiente",
            "view_invoice": "Descargar Factura en PDF",
            "cta": "Ver Detalles de la Reserva",
            "subject": f"Recibo de pago — {trip_name} ({fmt_paid})",
            "preheader": f"Hemos recibido tu pago de {fmt_paid} para {trip_name}. Referencia {ref}.",
        },
        "fr": {
            "title": ["Paiement Réussi", "Reçu et Confirmation"],
            "hi": f"Bonjour {first_name}",
            "lead": f"Nous avons bien reçu votre règlement de <strong>{fmt_paid}</strong> pour <strong>{trip_name}</strong>.",
            "note": "Nous vous remercions pour votre paiement. Retrouvez ci-dessous le reçu de votre transaction et l'état de votre réservation.",
            "ref_label": "Référence de réservation",
            "receipt_details": "Détails du Reçu de Paiement",
            "date": "Date du Paiement",
            "method": "Mode de Paiement",
            "txn": "Référence de Transaction",
            "amount_paid": "Montant Payé",
            "balance": "Solde Restant",
            "view_invoice": "Télécharger la Facture PDF",
            "cta": "Voir les Détails de la Réservation",
            "subject": f"Reçu de paiement — {trip_name} ({fmt_paid})",
            "preheader": f"Nous avons bien reçu votre paiement de {fmt_paid} pour {trip_name}. Référence {ref}.",
        },
    }
    t = i18n.get(l, i18n["en"])

    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(t["title"])}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center; line-height:150%;">
          <p style="margin:0; color:{TEXT_DARK}; font-weight:700;">{t["hi"]}</p>
          <p style="margin:8px 0 0; color:{PRIMARY};">{t["lead"]}</p>
        </div>
        <div style="height:12px; line-height:12px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; text-align:center; line-height:160%;">
          {t["note"]}
        </div>
        """,
        padding="36px 24px 36px",
    )
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center;">
          {t["ref_label"]}
        </div>
        <div style="height:8px; line-height:8px;">&nbsp;</div>
        {_serif_heading([ref], size=28)}
        <div style="height:14px; line-height:14px;">&nbsp;</div>
        {_divider_rule()}
        """,
        padding="28px 24px",
    )

    bands += _band(PRIMARY, _serif_heading([t["receipt_details"]], color=WHITE, size=24), padding="24px 24px 10px")
    bands += _band(
        PRIMARY,
        _label_strip(f"{t['date']}: {pay_date}", f"{ref}"),
        padding="0px 24px 14px",
    )

    rows = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
      {_info_row(t["method"], (payment_method or "card").replace("_", " ").title())}
      {_info_row(t["txn"], transaction_id or f"TXN-{booking_id[:8].upper()}")}
      {_info_row(t["date"], pay_date)}
      {_info_row(t["amount_paid"], fmt_paid, bold=True)}
      {_info_row(t["balance"], fmt_balance) if pending_balance > 0 else ""}
    </table>
    """
    bands += _band(WHITE, rows, padding="28px 24px")

    actions_html = ""
    if invoice_url:
        actions_html += f'<div style="text-align:center; margin-bottom:14px;"><a href="{invoice_url}" target="_blank" style="color:{PRIMARY}; font-family:{BODY_FONT}; font-size:14px; font-weight:700; text-decoration:underline;">{t["view_invoice"]} &rarr;</a></div>'
    if trip_url:
        actions_html += _button(t["cta"], trip_url)

    if actions_html:
        bands += _band(PALE, actions_html, padding="28px 24px 40px")

    bands += _footer_band()
    return t["subject"], _shell(t["preheader"], bands)


# ─────────────────────────────────────────────────────────────
#  8. Payment Reminder Email (1 Week Before Due Date)
# ─────────────────────────────────────────────────────────────
def payment_reminder_email(
    *,
    customer_name: str,
    trip_name: str,
    booking_id: str,
    amount_due: float,
    due_date: Optional[datetime],
    currency: str = "EUR",
    installment_name: Optional[str] = None,
    is_auto_charge: bool = False,
    pending_balance: Optional[float] = None,
    trip_url: Optional[str] = None,
    lang: str = "en",
) -> tuple[str, str]:
    """Sent automatically 1 week (7 days) before the next scheduled payment or balance is due."""
    first_name = (customer_name or "there").split(" ")[0]
    ref = f"#{booking_id[:8].upper()}"
    l = (lang or "en").lower()[:2]
    fmt_amount = _money(amount_due, currency)
    due_str = _fmt_date(due_date, lang=l) if due_date else "soon"
    inst_label = installment_name or "upcoming installment"

    i18n = {
        "en": {
            "title": ["Payment Reminder", "Upcoming Installment"],
            "hi": f"Hi {first_name}",
            "msg": f"This is a friendly reminder that a payment of <strong>{fmt_amount}</strong> for your trip <strong>{trip_name}</strong> is due in one week (<strong>{due_str}</strong>).",
            "auto_yes": f"This amount will be charged automatically to your saved card on <strong>{due_str}</strong>. Please ensure your card has sufficient funds.",
            "auto_no": f"Please make sure your payment of <strong>{fmt_amount}</strong> is completed on or before <strong>{due_str}</strong> to keep your booking secured.",
            "ref_label": "Booking reference",
            "due_label": "Amount Due Now",
            "summary_title": "Installment Summary",
            "row_inst": "Installment",
            "row_due_date": "Due Date",
            "row_amount": "Amount Due",
            "row_total_balance": "Total Pending Balance",
            "cta": "View Trip & Payment Details",
            "subject": f"Payment reminder — {trip_name} (Due {due_str})",
            "preheader": f"A payment of {fmt_amount} for {trip_name} is due on {due_str}. Reference {ref}.",
        },
        "es": {
            "title": ["Recordatorio de Pago", "Próximo Vencimiento"],
            "hi": f"Hola {first_name}",
            "msg": f"Te recordamos que un pago de <strong>{fmt_amount}</strong> para tu viaje <strong>{trip_name}</strong> vence en una semana (<strong>{due_str}</strong>).",
            "auto_yes": f"Este importe se cargará automáticamente en tu tarjeta guardada el <strong>{due_str}</strong>. Por favor, asegúrate de que tu tarjeta dispone de fondos suficientes.",
            "auto_no": f"Por favor, realiza el pago de <strong>{fmt_amount}</strong> antes del <strong>{due_str}</strong> para mantener confirmada tu plaza.",
            "ref_label": "Referencia de reserva",
            "due_label": "Importe Debido",
            "summary_title": "Resumen del Pago",
            "row_inst": "Concepto",
            "row_due_date": "Fecha de Vencimiento",
            "row_amount": "Importe Debido",
            "row_total_balance": "Saldo Total Pendiente",
            "cta": "Ver Viaje y Detalles de Pago",
            "subject": f"Recordatorio de pago — {trip_name} (Vence el {due_str})",
            "preheader": f"Un pago de {fmt_amount} para {trip_name} vence el {due_str}. Referencia {ref}.",
        },
        "fr": {
            "title": ["Rappel de Paiement", "Prochaine Échéance"],
            "hi": f"Bonjour {first_name}",
            "msg": f"Nous vous rappelons qu'un paiement de <strong>{fmt_amount}</strong> pour votre voyage <strong>{trip_name}</strong> arrive à échéance dans une semaine (<strong>{due_str}</strong>).",
            "auto_yes": f"Ce montant sera prélevé automatiquement sur votre carte bancaire le <strong>{due_str}</strong>. Merci de vérifier la provision de votre compte.",
            "auto_no": f"Merci de bien vouloir effectuer votre règlement de <strong>{fmt_amount}</strong> au plus tard le <strong>{due_str}</strong> afin de maintenir votre réservation garantie.",
            "ref_label": "Référence de réservation",
            "due_label": "Montant Dû",
            "summary_title": "Récapitulatif de l'Échéance",
            "row_inst": "Échéance",
            "row_due_date": "Date d'Échéance",
            "row_amount": "Montant Dû",
            "row_total_balance": "Solde Total Restant",
            "cta": "Voir le Voyage et Payer",
            "subject": f"Rappel de paiement — {trip_name} (Échéance le {due_str})",
            "preheader": f"Un paiement de {fmt_amount} pour {trip_name} arrive à échéance le {due_str}. Référence {ref}.",
        },
    }
    t = i18n.get(l, i18n["en"])

    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(t["title"])}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center; line-height:150%;">
          <p style="margin:0; color:{TEXT_DARK}; font-weight:700;">{t["hi"]}</p>
          <p style="margin:10px 0 0; color:{PRIMARY}; font-size:15px;">{t["msg"]}</p>
        </div>
        <div style="height:16px; line-height:16px;">&nbsp;</div>
        <div style="background:{PALE}; border-left:4px solid {PRIMARY}; border-radius:4px; padding:14px 18px; font-family:{BODY_FONT}; font-size:13px; color:{TEXT_DARK}; line-height:160%;">
          {t["auto_yes"] if is_auto_charge else t["auto_no"]}
        </div>
        """,
        padding="36px 24px 32px",
    )
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:13px; color:{MUTED}; text-align:center; text-transform:uppercase; letter-spacing:1px;">
          {t["due_label"]}
        </div>
        <div style="height:8px; line-height:8px;">&nbsp;</div>
        {_serif_heading([fmt_amount], size=32)}
        <div style="height:6px; line-height:6px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:12px; color:{MUTED}; text-align:center;">
          {t["ref_label"]}: <strong>{ref}</strong> &middot; {t["row_due_date"]}: <strong>{due_str}</strong>
        </div>
        """,
        padding="32px 24px",
    )

    rows = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
      {_info_row(t["row_inst"], inst_label)}
      {_info_row(t["row_due_date"], due_str)}
      {_info_row(t["row_amount"], fmt_amount, bold=True)}
      {_info_row(t["row_total_balance"], _money(pending_balance, currency)) if pending_balance is not None and pending_balance > 0 else ""}
    </table>
    """
    bands += _band(WHITE, rows, padding="24px 24px")

    if trip_url:
        bands += _band(PALE, _button(t["cta"], trip_url), padding="28px 24px 44px")

    bands += _footer_band()
    return t["subject"], _shell(t["preheader"], bands)


# ─────────────────────────────────────────────────────────────
#  9. Pre-Departure Reminder Email (Exactly 7 Days Before Departure)
# ─────────────────────────────────────────────────────────────
def pre_departure_reminder_email(
    *,
    customer_name: str,
    trip_name: str,
    departure_date: Optional[datetime],
    destination: Optional[str] = None,
    booking_id: Optional[str] = None,
    whatsapp_url: Optional[str] = None,
    meeting_url: Optional[str] = None,
    trip_url: Optional[str] = None,
    lang: str = "en",
) -> tuple[str, str]:
    """Sent automatically when a trip is exactly 7 days away from its departure date
    to all confirmed participants of that trip."""
    first_name = (customer_name or "Traveler").split(" ")[0]
    ref = f"#{booking_id[:8].upper()}" if booking_id else ""
    l = (lang or "en").lower()[:2]
    dep_str = _fmt_date(departure_date, lang=l) if departure_date else "in one week"

    if l == "es":
        subject = f"¡Nuestra aventura comienza en 7 días! — {trip_name}"
        preheader = f"¡Solo queda una semana para nuestro viaje a {destination or trip_name}! Recordatorios importantes antes de la salida."
        greeting = f"¡Hola a todos!"
        intro = (
            f"¡Nuestra aventura está a solo una semana! Estamos ultimando los últimos detalles "
            f"y esperamos que ya estéis emocionados y preparando las maletas. ¡Estamos deseando "
            f"emprender este viaje juntos!"
        )
        sec1_title = "Cosas importantes a recordar antes de la salida:"
        sec1_b1 = "<strong>¡No olvides tu pasaporte!</strong> Asegúrate de llevarlo contigo y de que cumpla con los requisitos de vigencia."
        sec1_b2 = (
            "<strong>¡Es hora de hacer la maleta!</strong> Te recomendamos consultar la previsión meteorológica "
            "en nuestro destino y llevar ropa adecuada y calzado cómodo para nuestras visitas y actividades."
        )
        sec1_b3 = "<strong>Comprueba los detalles de tu vuelo</strong> y la franquicia de equipaje permitida por tu aerolínea."
        sec2_title = "¡Conectémonos!"
        sec2_intro = "En los próximos días, os enviaremos dos enlaces muy importantes:"
        sec2_b1 = (
            "<strong>Grupo de WhatsApp:</strong> Para conectar con los demás participantes y compartir "
            "información práctica antes y durante el viaje."
        )
        sec2_b2 = (
            "<strong>Reunión informativa online:</strong> Para repasar los detalles finales del itinerario, "
            "resolver cualquier duda de última hora y conocernos antes de partir."
        )
        help_text = "Si tienes alguna pregunta o necesitas ayuda con algo antes de la salida, siempre estaremos encantados de ayudarte."
        closing = (
            "¡Prepara las maletas, trae tu curiosidad y tu entusiasmo por descubrir! "
            "Nos espera un viaje emocionante lleno de arquitectura, nuevos lugares y maravillosas experiencias compartidas."
        )
        see_you = "¡Nos vemos muy pronto!"
        regards = "Un cordial saludo,<br><strong>El equipo de Artchitectours</strong>"
        cta_text = "Ver Itinerario y Documentación"
    elif l == "fr":
        subject = f"Notre aventure commence dans 7 jours ! — {trip_name}"
        preheader = f"Plus qu'une semaine avant notre voyage à {destination or trip_name} ! Rappels importants avant le départ."
        greeting = f"Bonjour à tous !"
        intro = (
            f"Notre aventure n'est plus qu'à une semaine ! Nous mettons la touche finale aux préparatifs "
            f"et nous espérons que vous commencez à être enthousiastes et à préparer vos valises. "
            f"Nous avons hâte de partir ensemble pour ce voyage !"
        )
        sec1_title = "Quelques points importants à retenir avant le départ :"
        sec1_b1 = "<strong>N'oubliez pas votre passeport !</strong> Assurez-vous qu'il est en cours de validité pour toute la durée du séjour."
        sec1_b2 = (
            "<strong>C'est le moment de faire vos valises !</strong> Nous vous recommandons de vérifier les prévisions météo "
            "à notre destination et d'emporter des vêtements adaptés ainsi que des chaussures confortables pour nos visites et activités."
        )
        sec1_b3 = "<strong>Vérifiez les détails de votre vol</strong> ainsi que la franchise bagages autorisée par votre compagnie aérienne."
        sec2_title = "Restons connectés !"
        sec2_intro = "Dans les prochains jours, nous vous enverrons deux liens importants :"
        sec2_b1 = (
            "<strong>Groupe WhatsApp :</strong> Pour échanger avec les autres participants et partager "
            "des informations pratiques avant et pendant le voyage."
        )
        sec2_b2 = (
            "<strong>Réunion d'information en ligne :</strong> Pour passer en revue les derniers détails de l'itinéraire, "
            "répondre à vos éventuelles questions et faire connaissance avant le départ !"
        )
        help_text = "Si vous avez la moindre question ou besoin d'aide avant le départ, nous sommes toujours à votre disposition."
        closing = (
            "Préparez vos valises, apportez votre curiosité et votre enthousiasme pour la découverte ! "
            "Un voyage passionnant fait d'architecture, de nouveaux horizons et de magnifiques expériences partagées nous attend."
        )
        see_you = "À très bientôt !"
        regards = "Bien chaleureusement,<br><strong>L'équipe Artchitectours</strong>"
        cta_text = "Consulter l'Itinéraire et les Documents"
    else:
        subject = f"Your adventure starts in 7 days! — {trip_name}"
        preheader = f"Our adventure is just one week away! Important pre-departure reminders for {trip_name}."
        greeting = f"Hello everyone!"
        intro = (
            f"Our adventure is just one week away! We’re putting the final details together, "
            f"and we hope you’re starting to get excited and prepare your suitcases. "
            f"We can’t wait to set off on this journey together!"
        )
        sec1_title = "A few things to remember before departure:"
        sec1_b1 = "<strong>Don’t forget your passport!</strong> Make sure it's valid and easily accessible for travel."
        sec1_b2 = (
            "<strong>It’s time to start packing!</strong> We recommend checking the weather forecast at our destination "
            "and bringing suitable clothing and comfortable shoes for our visits and activities."
        )
        sec1_b3 = "<strong>Don’t forget to check your flight details</strong> and your airline’s luggage allowance."
        sec2_title = "Let’s get connected!"
        sec2_intro = "In the coming days, we’ll send you two important links:"
        sec2_b1 = (
            "<strong>WhatsApp group:</strong> To connect with the other participants and share "
            "practical information before and during the trip."
        )
        sec2_b2 = (
            "<strong>Online information meeting:</strong> To go over the final itinerary details, "
            "answer any last-minute questions, and get to know each other before we set off!"
        )
        help_text = "If you have any questions or need help with anything before departure, we’re always happy to assist."
        closing = (
            "Get your suitcases ready, bring your curiosity and your enthusiasm for discovery! "
            "An exciting journey filled with architecture, new places, and wonderful shared experiences awaits us."
        )
        see_you = "See you very soon!"
        regards = "Warm regards,<br><strong>Artchitectours team</strong>"
        cta_text = "View Trip & Itinerary"

    bands = ""
    # Header
    bands += _band(
        PRIMARY,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
          <td align="left">{_logo_img("white", 24)}</td>
          <td align="right">
            <span style="display:inline-block; padding:4px 10px; background:#1E293B; color:#FFFFFF; font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:1px; border-radius:3px;">
              7 Days To Departure
            </span>
          </td>
        </tr></table>
        <div style="height:22px; line-height:22px;">&nbsp;</div>
        {_serif_heading(["Countdown to Departure", "One Week to Go!"], color=WHITE, size=28)}
        <div style="height:10px; line-height:10px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:#D1D5DB; text-align:center;">
          {trip_name} &middot; Departure: <strong>{dep_str}</strong>
        </div>
        """,
        padding="36px 24px 28px",
    )

    # Greeting & Opening
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:18px; color:{PRIMARY}; font-weight:700; line-height:140%;">
          {greeting}
        </div>
        <div style="height:12px; line-height:12px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:15px; color:{TEXT_DARK}; line-height:165%;">
          {intro}
        </div>
        """,
        padding="32px 24px 16px",
    )

    # Section 1: Suitcases & Checklist
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; font-weight:700; color:{PRIMARY}; margin-bottom:12px;">
          {sec1_title}
        </div>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; line-height:165%;">
          <tr>
            <td width="24" valign="top" style="padding:6px 0; font-size:18px;">&bull;</td>
            <td style="padding:6px 0;">{sec1_b1}</td>
          </tr>
          <tr>
            <td width="24" valign="top" style="padding:6px 0; font-size:18px;">&bull;</td>
            <td style="padding:6px 0;">{sec1_b2}</td>
          </tr>
          <tr>
            <td width="24" valign="top" style="padding:6px 0; font-size:18px;">&bull;</td>
            <td style="padding:6px 0;">{sec1_b3}</td>
          </tr>
        </table>
        """,
        padding="24px 24px",
    )

    # Section 2: Getting Connected
    whatsapp_btn = f'<div style="margin-top:10px;"><a href="{whatsapp_url}" target="_blank" style="display:inline-block; padding:8px 16px; background:#25D366; color:#FFFFFF; text-decoration:none; font-weight:700; border-radius:4px; font-size:13px;">Join WhatsApp Group &rarr;</a></div>' if whatsapp_url else ""
    meeting_btn = f'<div style="margin-top:10px;"><a href="{meeting_url}" target="_blank" style="display:inline-block; padding:8px 16px; background:{PRIMARY}; color:#FFFFFF; text-decoration:none; font-weight:700; border-radius:4px; font-size:13px;">Join Online Meeting &rarr;</a></div>' if meeting_url else ""

    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; font-weight:700; color:{PRIMARY}; margin-bottom:8px;">
          {sec2_title}
        </div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; margin-bottom:14px;">
          {sec2_intro}
        </div>
        <div style="border-left:4px solid #10B981; background:{PALE}; padding:14px 16px; border-radius:4px; margin-bottom:12px;">
          <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; line-height:150%;">
            {sec2_b1}
          </div>
          {whatsapp_btn}
        </div>
        <div style="border-left:4px solid #3B82F6; background:{PALE}; padding:14px 16px; border-radius:4px;">
          <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; line-height:150%;">
            {sec2_b2}
          </div>
          {meeting_btn}
        </div>
        """,
        padding="24px 24px",
    )

    # Closing & Warm Regards
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; line-height:160%; margin-bottom:16px;">
          {help_text}
        </div>
        <div style="font-family:{BODY_FONT}; font-size:15px; color:{TEXT_DARK}; line-height:165%; margin-bottom:18px;">
          {closing}
        </div>
        <div style="font-family:{HEADING_FONT}; font-size:18px; color:{PRIMARY}; font-weight:700; margin-bottom:12px;">
          {see_you}
        </div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; line-height:150%;">
          {regards}
        </div>
        """,
        padding="28px 24px",
    )

    if trip_url:
        bands += _band(WHITE, _button(cta_text, trip_url), padding="24px 24px 40px")

    bands += _footer_band()
    return subject, _shell(preheader, bands)



def manual_payment_receipt_email(
    *,
    payment_id: str,
    amount: float,
    currency: str,
    method: str,
    status: str,
    provider_ref: Optional[str] = None,
) -> tuple[str, str]:
    """Receipt for a payment staff record by hand (Admin → Payments → Record
    payment). Moved unchanged from routers/v1/payments.py so Admin → Email
    templates can preview it and replace it (audit 30/11 B2)."""
    import html as _html

    ref_line = (
        f'<p style="margin: 4px 0;"><strong>Reference No:</strong> {_html.escape(str(provider_ref))}</p>'
        if provider_ref else ''
    )
    subject = f"Payment Receipt: {currency} {amount} received"
    body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
              <h2 style="color: #22C55E;">Payment Received!</h2>
              <p>Hello,</p>
              <p>This email confirms we have received your payment. Thank you for booking with us!</p>
              <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 20px; margin: 20px 0; max-width: 400px;">
                <p style="margin: 4px 0;"><strong>Payment ID:</strong> {payment_id}</p>
                <p style="margin: 4px 0;"><strong>Amount Paid:</strong> {currency} {amount:.2f}</p>
                <p style="margin: 4px 0;"><strong>Payment Method:</strong> {str(method or '').upper()}</p>
                <p style="margin: 4px 0;"><strong>Status:</strong> {str(status or '').upper()}</p>
                {ref_line}
              </div>
              <p>Warm regards,<br/><strong>Artchitectours Travel Team</strong></p>
            </body>
            </html>
            """
    return subject, body
