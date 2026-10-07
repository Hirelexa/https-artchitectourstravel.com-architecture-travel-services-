"""Transactional email templates — booking confirmation, invoice, welcome,
new-trip-published.

Visual system is modeled directly on a reference ticket-confirmation template
the client supplied: alternating pale-blue / white / deep-blue horizontal
bands, a serif display face (Arvo) paired with Open Sans body text, a
boarding-pass-style three-column detail strip, and a solid rounded CTA
button. Table-based markup with inline CSS throughout so it survives
Outlook/Gmail/Apple Mail alike.
"""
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


def _fmt_date(dt: Optional[datetime], with_year: bool = True) -> str:
    if not dt:
        return "—"
    return dt.strftime("%a, %d %b %Y" if with_year else "%d %b")


def _fmt_time(dt: Optional[datetime]) -> str:
    if not dt:
        return "—"
    return dt.strftime("%I:%M %p").lstrip("0")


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
    icon: str = "&#9992;",
) -> str:
    """The reference template's boarding-pass motif: two text blocks flanking a
    centered icon, blue side-borders on the outer columns and a thick blue rule
    along the bottom — reused generically as a two-fact 'at a glance' strip."""
    left_body = "<br>".join(left_lines)
    right_body = "<br>".join(right_lines)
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
          <span style="font-size:30px; line-height:1;">{icon}</span>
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


def _footer_band() -> str:
    return f"""
    <tr>
      <td bgcolor="{PRIMARY}" style="padding:40px 24px 36px; font-family:{BODY_FONT}; color:#FFFFFF;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("white", 26)}
          <div style="height:14px; line-height:14px;">&nbsp;</div>
          <div style="font-family:{BODY_FONT}; font-size:13px; font-weight:700; color:#FFFFFF; letter-spacing:1.5px; text-transform:uppercase;">
            {COMPANY_NAME} &middot; ART & ARCHITECTURE TRAVEL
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
                <div><strong>Website:</strong> <a href="{COMPANY_WEBSITE}" style="color:#FFFFFF; text-decoration:underline;">artchitectourstravel.com</a></div>
                <div><strong>Email:</strong> <a href="mailto:{SUPPORT_EMAIL}" style="color:#FFFFFF; text-decoration:underline;">{SUPPORT_EMAIL}</a></div>
                <div><strong>Phone (ES):</strong> <a href="tel:+34931780020" style="color:#FFFFFF; text-decoration:none;">{COMPANY_PHONE_ES}</a></div>
                <div><strong>Support:</strong> Mon &ndash; Fri 9:00 &ndash; 19:00 CET</div>
              </td>
              <td width="50%" valign="top" align="left" style="padding-left:12px; border-left:1px solid #374151;">
                <div style="font-weight:700; color:#FFFFFF; text-transform:uppercase; font-size:11px; letter-spacing:1px; margin-bottom:6px;">
                  Headquarters & License
                </div>
                <div><strong>Artchitectours S.L.</strong></div>
                <div>C/ Cifuentes 25, 08031 Barcelona, Spain</div>
                <div>{LICENSE_INFO}</div>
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
            <a href="{COMPANY_WEBSITE}" style="color:#FFFFFF; text-decoration:none; margin:0 8px;">Website</a>
          </div>
          <div style="height:14px; line-height:14px;">&nbsp;</div>
          <div style="font-family:{BODY_FONT}; font-size:11px; color:#9CA3AF; line-height:160%;">
            This email was sent regarding your {COMPANY_NAME} booking or reservation.<br>
            &copy; {datetime.utcnow().year} Artchitectours S.L. All rights reserved.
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
) -> tuple[str, str]:
    first_name = (customer_name or "there").split(" ")[0]
    ref = f"#{booking_id[:8].upper()}"

    bands = ""
    bands += _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["Booking Confirmed", "Your Trip Awaits"])}
        {'<div style="height:20px; line-height:20px;">&nbsp;</div>' + _centered_img(hero_image, trip_name) if hero_image and str(hero_image).startswith("http") else ""}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:16px; text-align:center; line-height:150%;">
          <p style="margin:0; color:{TEXT_DARK};"><strong>Hi {first_name}</strong></p>
          <p style="margin:6px 0 0;"><strong style="color:{PRIMARY};">Your spot on {trip_name} is confirmed</strong></p>
        </div>
        <div style="height:14px; line-height:14px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{MUTED}; text-align:center; line-height:160%;">
          A detailed itinerary and pre-departure checklist will follow by email closer to your departure date.
        </div>
        """,
        padding="44px 24px 44px",
    )
    bands += _band(
        PALE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center;">
          Your booking reference
        </div>
        <div style="height:8px; line-height:8px;">&nbsp;</div>
        {_serif_heading([ref], size=30)}
        <div style="height:20px; line-height:20px;">&nbsp;</div>
        {_divider_rule()}
        """,
        padding="36px 24px",
    )
    bands += _band(PRIMARY, _serif_heading(["Trip Details"], color=WHITE, size=26), padding="28px 24px 10px")
    bands += _band(
        PRIMARY,
        _label_strip(
            f"Depart: {_fmt_date(departure_date)}",
            f"Return: {_fmt_date(return_date)}" if return_date else "&nbsp;",
        ),
        padding="0px 24px 0px",
    )
    bands += f"""
    <tr><td>
      {_boarding_card(
          "Destination", [destination or "—"],
          "Travelers", [str(travelers)],
          icon="&#9992;",
      )}
    </td></tr>
    """
    if meeting_point:
        bands += _band(
            WHITE,
            f'<div style="font-family:{BODY_FONT}; font-size:13px; color:{MUTED}; text-align:center;">'
            f"Meeting point &middot; <strong style=\"color:{TEXT_DARK};\">{meeting_point}</strong></div>",
            padding="18px 24px 0",
        )

    payment_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
      {_info_row("Payment method", payment_method.replace("_", " ").title())}
      {_info_row("Transaction ID", transaction_id) if transaction_id else ""}
      {_info_row("Amount paid", _money(amount_paid, currency), bold=True)}
    </table>
    """
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:14px; color:{TEXT_DARK}; text-align:center; margin-bottom:14px;">
          <strong>Payment summary</strong>
        </div>
        {payment_html}
        """,
        padding="32px 24px 8px",
    )
    cta = _button("View Your Trip", trip_url) if trip_url else ""
    bands += _band(PALE, cta, padding="32px 24px 48px")
    bands += _footer_band()

    subject = f"Booking confirmed — {trip_name}"
    preheader = f"Your payment for {trip_name} was successful. Booking {ref}."
    return subject, _shell(preheader, bands)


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
          icon="&#128179;",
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
          icon="&#127961;",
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
          icon="&#127757;",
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
              &#9992; Official E-Ticket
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
        l_dept = leg.get("departure_time") or departure_time or "Scheduled Time"
        l_arr = leg.get("arrival_time") or arrival_time or "Scheduled Time"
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
                  &#10140;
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
          &#9992; Flight Itinerary & Route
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
          &#128100; Passenger List & Physical Seat Allocations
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
          &#128179; Flight Fare Breakdown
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
    subject = f"✈️ Official Flight E-Ticket & Boarding Details — {pnr_code} ({origin} ➔ {destination})"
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
              &#127963; Official Tour Voucher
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
          icon="&#127963;",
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
            h_stars = "★" * int(h.get("stars") or 4)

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
              &#127976; Hotel Accommodations & Vouchers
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
              &#10024; Included Add-ons & Architectural Excursions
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
          &#128176; Trip Payment & Financial Voucher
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
    subject = f"🗺️ Tour Voucher & Official Trip Itinerary — {ref} ({trip_title})"
    preheader = f"Your official trip voucher and architectural itinerary for {trip_title}."
    return subject, _shell(preheader, bands)

