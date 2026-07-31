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
PRIMARY = "#185983"       # deep blue — headings, buttons, dark bands
PALE = "#E6F4FF"          # pale blue — alternating light bands
TEXT_DARK = "#22255E"     # secondary navy used for label/value strips
WHITE = "#FFFFFF"
MUTED = "#5B6B7A"
BORDER = "#BBBBBB"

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
      style="border-bottom:6px solid {PRIMARY};">
      <tr>
        <td width="42%" valign="top" style="border-left:5px solid {PRIMARY}; padding:22px 12px 22px 20px;">
          <div style="font-family:{BODY_FONT}; font-size:16px; color:{TEXT_DARK}; line-height:150%;">
            <strong>{left_label}</strong><br>{left_body}
          </div>
        </td>
        <td width="16%" align="center" valign="middle" style="padding:22px 4px;">
          <span style="font-size:30px; line-height:1;">{icon}</span>
        </td>
        <td width="42%" valign="top" align="right" style="border-right:5px solid {PRIMARY}; padding:22px 20px 22px 12px;">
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
    return _band(
        PRIMARY,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("white", 22)}
          <div style="height:18px; line-height:18px;">&nbsp;</div>
          <div style="font-family:{BODY_FONT}; font-size:13px; color:#ffffff;">
            <a href="{FACEBOOK_URL}" style="color:#ffffff; text-decoration:underline;">Facebook</a>
            &nbsp;&middot;&nbsp;
            <a href="{INSTAGRAM_URL}" style="color:#ffffff; text-decoration:underline;">Instagram</a>
            &nbsp;&middot;&nbsp;
            <a href="mailto:{SUPPORT_EMAIL}" style="color:#ffffff; text-decoration:underline;">{SUPPORT_EMAIL}</a>
          </div>
          <div style="height:16px; line-height:16px;">&nbsp;</div>
          <div style="font-family:{BODY_FONT}; font-size:12px; color:#BFD7E6; line-height:170%;">
            {COMPANY_NAME} &middot; {COMPANY_ADDRESS}<br>
            &copy; {datetime.utcnow().year} {COMPANY_NAME}. All rights reserved.
          </div>
        </td></tr></table>
        """,
        padding="40px 24px 32px",
    )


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
