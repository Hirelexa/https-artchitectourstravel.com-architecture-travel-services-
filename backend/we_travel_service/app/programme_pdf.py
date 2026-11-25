"""Trip programme PDF generated from the trip's web content (client 02/11 #8).

Used when the admin has not uploaded a programme PDF for the visitor's
language: title, dates (never for Catalogue trips), "About this trip",
day-by-day itinerary with the photos linked to each day, hotels, highlights,
price and terms — in the Trips site's style (ink / coral / paper, monospace
headings). Japanese / Chinese / Korean text is rendered with reportlab's
built-in CID fonts so non-Latin characters survive.
"""
from __future__ import annotations

import html as html_lib
import io
import logging
import os
import re
import threading
import urllib.request
from collections import OrderedDict
from typing import Optional

logger = logging.getLogger(__name__)

INK = "#141414"
CORAL = "#f05d3b"
CORAL_INK = "#c0392b"
PAPER = "#fbfaf6"
PALEBLUE = "#d3e6f3"

LABELS = {
    "en": {
        "programme": "Trip programme", "destination": "Destination", "dates": "Dates",
        "duration": "Duration", "group": "Group", "price": "Price", "about": "About this trip",
        "itinerary": "Day-by-day itinerary", "day": "Day", "hotels": "Hotels", "highlights": "Highlights",
        "terms": "Price & terms", "included": "Included", "notIncluded": "Not included",
        "conditions": "Booking conditions", "cancellation": "Cancellation", "onRequest": "On request",
        "page": "Page", "termsOnly": "Terms", "transport": "Transport", "leadTime": "Book at least {n} days before departure",
    },
    "es": {
        "programme": "Programa del viaje", "destination": "Destino", "dates": "Fechas",
        "duration": "Duración", "group": "Grupo", "price": "Precio", "about": "Sobre este viaje",
        "itinerary": "Itinerario día a día", "day": "Día", "hotels": "Hoteles", "highlights": "Puntos destacados",
        "terms": "Precio y condiciones", "included": "Incluido", "notIncluded": "No incluido",
        "conditions": "Condiciones de reserva", "cancellation": "Cancelación", "onRequest": "Bajo petición",
        "page": "Página", "termsOnly": "Condiciones", "transport": "Transporte", "leadTime": "Reserva con al menos {n} días de antelación",
    },
    "fr": {
        "programme": "Programme du voyage", "destination": "Destination", "dates": "Dates",
        "duration": "Durée", "group": "Groupe", "price": "Prix", "about": "À propos de ce voyage",
        "itinerary": "Itinéraire jour par jour", "day": "Jour", "hotels": "Hôtels", "highlights": "Points forts",
        "terms": "Prix et conditions", "included": "Inclus", "notIncluded": "Non inclus",
        "conditions": "Conditions de réservation", "cancellation": "Annulation", "onRequest": "Sur demande",
        "page": "Page", "termsOnly": "Conditions", "transport": "Transport", "leadTime": "Réservez au moins {n} jours avant le départ",
    },
}

FOOTER = os.getenv(
    "PROGRAMME_PDF_FOOTER",
    "Artchitectours · architecture trips guided by architects · info@artchitectours.com · +34 935 196 690",
)

# Shrunk photo bytes by URL (shared by all PDFs; a cover reused for a day is fetched once).
_IMAGES: "OrderedDict[str, bytes]" = OrderedDict()
_cache_lock = threading.Lock()

_CJK = re.compile(r"([　-ヿ㐀-䶿一-鿿豈-﫿＀-￯가-힯]+)")
_fonts_ready = False
_fonts_lock = threading.Lock()


def _register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    with _fonts_lock:
        if _fonts_ready:
            return
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        import reportlab

        font_dir = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
        try:
            pdfmetrics.registerFont(TTFont("Body", os.path.join(font_dir, "Vera.ttf")))
            pdfmetrics.registerFont(TTFont("Body-Bold", os.path.join(font_dir, "VeraBd.ttf")))
            pdfmetrics.registerFont(TTFont("Body-Italic", os.path.join(font_dir, "VeraIt.ttf")))
            pdfmetrics.registerFont(TTFont("Body-BoldItalic", os.path.join(font_dir, "VeraBI.ttf")))
            pdfmetrics.registerFontFamily(
                "Body", normal="Body", bold="Body-Bold", italic="Body-Italic", boldItalic="Body-BoldItalic"
            )
        except Exception:  # noqa: BLE001 — fall back to Helvetica
            logger.exception("Vera fonts unavailable; using Helvetica")
        try:
            pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
        except Exception:  # noqa: BLE001
            logger.exception("CJK font unavailable")
        _fonts_ready = True


def _font_exists(name: str) -> bool:
    from reportlab.pdfbase import pdfmetrics

    try:
        pdfmetrics.getFont(name)
        return True
    except Exception:  # noqa: BLE001
        return False


def _cjk(markup: str) -> str:
    """Wrap CJK runs (outside tags) in the CID font so they render."""
    if not _CJK.search(markup) or not _font_exists("HeiseiKakuGo-W5"):
        return markup
    parts = re.split(r"(<[^>]+>)", markup)
    return "".join(
        p if p.startswith("<") else _CJK.sub(r'<font name="HeiseiKakuGo-W5">\1</font>', p) for p in parts
    )


def _text(value) -> str:
    """Plain text → safe Paragraph markup."""
    return _cjk(html_lib.escape(str(value or "").strip()).replace("\n", "<br/>"))


def _rich_to_flowables(rich_html: str, style, bullet_style) -> list:
    """Sanitized admin HTML (p, strong, em, u, ul/ol/li, a, h3/h4, br) →
    reportlab Paragraphs, keeping bold / italic / underline / links / lists."""
    from reportlab.platypus import Paragraph

    out = []
    blocks = re.split(r"(?is)(<ul>.*?</ul>|<ol>.*?</ol>)", rich_html or "")
    for block in blocks:
        if not block.strip():
            continue
        list_match = re.match(r"(?is)<(ul|ol)>(.*)</\1>", block)
        if list_match:
            ordered = list_match.group(1).lower() == "ol"
            items = re.findall(r"(?is)<li>(.*?)</li>", list_match.group(2))
            for i, item in enumerate(items, 1):
                bullet = f"{i}." if ordered else "•"
                out.append(Paragraph(_inline(item), bullet_style, bulletText=bullet))
            continue
        for para in re.split(r"(?is)</p>|</h3>|</h4>|</blockquote>", block):
            para = re.sub(r"(?is)<(p|h3|h4|blockquote)>", "", para).strip()
            if para:
                out.append(Paragraph(_inline(para), style))
    return out


def _inline(fragment: str) -> str:
    s = fragment
    s = re.sub(r"(?i)<(/?)strong>", r"<\1b>", s)
    s = re.sub(r"(?i)<(/?)em>", r"<\1i>", s)
    s = re.sub(r"(?i)<br\s*/?>", "<br/>", s)
    s = re.sub(r'(?i)<a href="([^"]*)"[^>]*>', lambda m: f'<link href="{m.group(1)}" color="{CORAL_INK}">', s)
    s = re.sub(r"(?i)<a>", "<link>", s)
    s = re.sub(r"(?i)</a>", "</link>", s)
    s = re.sub(r"(?i)<link>(.*?)</link>", r"\1", s)
    s = re.sub(r"(?i)<(?!/?(b|i|u|s|br/|link|font)\b)[^>]+>", "", s)
    return _cjk(s)


def _fetch_image(url: str, max_px: int = 1400) -> Optional[io.BytesIO]:
    """Downloads (or reads from the local uploads dir) and shrinks a photo."""
    if not url:
        return None
    key = f"{url}@{max_px}"
    with _cache_lock:
        cached = _IMAGES.get(key)
    if cached:
        return io.BytesIO(cached)
    try:
        data = None
        m = re.search(r"/uploads/([^?#]+)$", url)
        if m:
            local = os.path.join(os.getcwd(), "uploads", os.path.basename(m.group(1)))
            if os.path.isfile(local):
                with open(local, "rb") as fh:
                    data = fh.read()
        if data is None:
            req = urllib.request.Request(url, headers={"User-Agent": "artchitectours-programme-pdf"})
            with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 — admin-provided image URLs
                data = resp.read(15 * 1024 * 1024)
        from PIL import Image

        img = Image.open(io.BytesIO(data))
        img = img.convert("RGB")
        img.thumbnail((max_px, max_px))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=72, optimize=True)
        with _cache_lock:
            _IMAGES[key] = out.getvalue()
            while len(_IMAGES) > 48:
                _IMAGES.popitem(last=False)
        out.seek(0)
        return out
    except Exception:  # noqa: BLE001
        logger.info("programme pdf: image skipped %s", url)
        return None


def _image_flowable(url: str, width: float, max_height: float):
    from reportlab.platypus import Image as RLImage
    from reportlab.lib.utils import ImageReader

    buf = _fetch_image(url)
    if not buf:
        return None
    iw, ih = ImageReader(buf).getSize()
    buf.seek(0)
    scale = min(width / iw, max_height / ih)
    return RLImage(buf, width=iw * scale, height=ih * scale)


def build_programme_pdf(detail: dict, lang: str = "en") -> bytes:
    """``detail`` is the public trip payload (crud.trip_to_public_detail, translated)."""
    _register_fonts()
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle,
    )

    L = LABELS.get((lang or "en")[:2], LABELS["en"])
    body_font = "Body" if _font_exists("Body") else "Helvetica"
    bold_font = "Body-Bold" if _font_exists("Body-Bold") else "Helvetica-Bold"
    mono = "Courier-Bold"

    ink, coral, coral_ink = colors.HexColor(INK), colors.HexColor(CORAL), colors.HexColor(CORAL_INK)
    paper, paleblue = colors.HexColor(PAPER), colors.HexColor(PALEBLUE)

    st = {
        "title": ParagraphStyle("title", fontName=bold_font, fontSize=22, leading=26, textColor=ink, spaceAfter=6),
        "eyebrow": ParagraphStyle("eyebrow", fontName=mono, fontSize=8.5, leading=11, textColor=coral_ink, spaceAfter=4),
        "h2": ParagraphStyle("h2", fontName=mono, fontSize=11.5, leading=15, textColor=ink, spaceBefore=12, spaceAfter=6, keepWithNext=1),
        "day": ParagraphStyle("day", fontName=mono, fontSize=10, leading=13, textColor=ink, spaceBefore=8, spaceAfter=3, keepWithNext=1),
        "body": ParagraphStyle("body", fontName=body_font, fontSize=9.5, leading=14, textColor=ink, alignment=TA_LEFT, spaceAfter=5),
        "bullet": ParagraphStyle("bullet", fontName=body_font, fontSize=9.5, leading=13.5, textColor=ink, leftIndent=12, bulletIndent=2, spaceAfter=2),
        "fact": ParagraphStyle("fact", fontName=body_font, fontSize=8.5, leading=11, textColor=ink),
        "price": ParagraphStyle("price", fontName=bold_font, fontSize=15, leading=19, textColor=coral_ink, spaceAfter=6),
    }

    title = str(detail.get("title") or "")
    is_catalogue = detail.get("tripType") == "catalogue"

    def on_page(canvas, doc):
        w, h = A4
        canvas.saveState()
        canvas.setFillColor(paper)
        canvas.rect(0, 0, w, h, stroke=0, fill=1)
        canvas.setFillColor(coral)
        canvas.rect(0, h - 11 * mm, w, 11 * mm, stroke=0, fill=1)
        canvas.setFillColor(ink)
        canvas.setFont(mono, 8.5)
        canvas.drawString(14 * mm, h - 7 * mm, "ARTCHITECTOURS")
        canvas.drawRightString(w - 14 * mm, h - 7 * mm, L["programme"].upper())
        canvas.setStrokeColor(ink)
        canvas.setLineWidth(0.6)
        canvas.line(14 * mm, 13 * mm, w - 14 * mm, 13 * mm)
        canvas.setFont(body_font, 7)
        canvas.drawString(14 * mm, 8.5 * mm, FOOTER[:150])
        canvas.drawRightString(w - 14 * mm, 8.5 * mm, f"{L['page']} {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=17 * mm, bottomMargin=18 * mm,
        title=f"{title} — {L['programme']}", author="Artchitectours",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="main")
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=on_page)])
    width = doc.width
    story: list = []

    story.append(Paragraph(_text(f"{detail.get('country') or ''}".upper()), st["eyebrow"]))
    story.append(Paragraph(_text(title), st["title"]))

    facts = [
        (L["destination"], detail.get("country") or detail.get("city")),
        (L["dates"], None if is_catalogue else detail.get("dates")),
        (L["duration"], detail.get("duration")),
        (L["group"], next((m.get("value") for m in detail.get("meta") or [] if str(m.get("label", "")).lower() == "group size"), None)),
        # Catalogue trips: no price line at all (platform tests 25/11 #1.3).
        (L["price"], None if is_catalogue else (detail.get("price") or L["onRequest"])),
    ]
    cells = [Paragraph(f"<b>{_text(k).upper()}</b><br/>{_text(v)}", st["fact"]) for k, v in facts if v]
    if cells:
        t = Table([cells], colWidths=[width / len(cells)] * len(cells))
        t.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.8, ink), ("INNERGRID", (0, 0), (-1, -1), 0.5, ink),
            ("BACKGROUND", (0, 0), (-1, -1), paleblue), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story += [Spacer(1, 4), t, Spacer(1, 8)]

    gallery = [g for g in (detail.get("galleryItems") or []) if g.get("url")] or [
        {"url": u, "day": None} for u in (detail.get("gallery") or [])
    ]
    cover_url = detail.get("heroImage") or (gallery[0]["url"] if gallery else None)
    cover = _image_flowable(cover_url, width, 95 * mm) if cover_url and "data:image" not in str(cover_url) else None
    if cover:
        story += [cover, Spacer(1, 8)]

    about_html = detail.get("descriptionHtml")
    about_lines = detail.get("description") or []
    if about_html or about_lines:
        story.append(Paragraph(_text(L["about"]).upper(), st["h2"]))
        if about_html:
            story += _rich_to_flowables(about_html, st["body"], st["bullet"])
        else:
            story += [Paragraph(_text(line), st["body"]) for line in about_lines if str(line).strip()]
    for cp in detail.get("customParagraphs") or []:
        if cp.get("title"):
            story.append(Paragraph(_text(cp["title"]).upper(), st["day"]))
        if cp.get("contentHtml"):
            story += _rich_to_flowables(cp["contentHtml"], st["body"], st["bullet"])
        elif cp.get("content"):
            story.append(Paragraph(_text(cp["content"]), st["body"]))

    program = detail.get("program") or []
    if program:
        day_photo = {}
        for g in gallery:
            if isinstance(g.get("day"), int) and g["day"] not in day_photo:
                day_photo[g["day"]] = g["url"]
        story.append(Paragraph(_text(L["itinerary"]).upper(), st["h2"]))
        photos_used = 0
        for i, day in enumerate(program):
            label = str(day.get("date") or f"{L['day']} {i + 1}")
            day_title = str(day.get("title") or "").strip()
            head = Paragraph(
                f'<font color="{CORAL_INK}">{_text(label).upper()}</font>'
                + (f" — {_text(day_title).upper()}" if day_title else ""),
                st["day"],
            )
            block = [head]
            photo_url = day_photo.get(i) or ((day.get("images") or [None])[0])
            if photo_url and photos_used < 12:
                img = _image_flowable(photo_url, width * 0.62, 55 * mm)
                if img:
                    photos_used += 1
                    block += [img, Spacer(1, 4)]
            paras = [p for p in re.split(r"\n{2,}", str(day.get("body") or "")) if p.strip()]
            first = [Paragraph(_text(paras[0]), st["body"])] if paras else []
            story.append(KeepTogether(block + first))
            story += [Paragraph(_text(p), st["body"]) for p in paras[1:]]

    def bullet_list(heading: str, items) -> None:
        items = [x for x in (items or []) if str(x or "").strip()]
        if not items:
            return
        story.append(Paragraph(_text(heading).upper(), st["h2"]))
        for item in items:
            story.append(Paragraph(_text(item), st["bullet"], bulletText="•"))

    hotels = []
    for h in detail.get("hotels") or []:
        if isinstance(h, dict):
            hotels.append(" · ".join(str(x) for x in (h.get("title"), h.get("location")) if x))
        elif h:
            hotels.append(str(h))
    bullet_list(L["hotels"], hotels)
    bullet_list(L["highlights"], detail.get("highlights"))

    # Trip-level transport options (wizard → Trip Page → Transport, #2.16).
    transport = []
    for tr in detail.get("transport") or []:
        if isinstance(tr, dict) and tr.get("mode"):
            bits = [str(tr.get("mode")).title(), str(tr.get("departureCity") or "")]
            if tr.get("price") and not is_catalogue:
                bits.append(str(tr["price"]))
            transport.append(" · ".join(b for b in bits if b))
    bullet_list(L["transport"], transport)

    # Catalogue trips: "Terms" without any price (platform tests 25/11 #1.3).
    story.append(Paragraph(_text(L["termsOnly"] if is_catalogue else L["terms"]).upper(), st["h2"]))
    if not is_catalogue:
        story.append(Paragraph(_text(detail.get("price") or L["onRequest"]), st["price"]))
    if detail.get("bookingLeadDays") and not is_catalogue:
        story.append(Paragraph(_text(L["leadTime"].format(n=detail["bookingLeadDays"])), st["body"]))
    if not is_catalogue:
        for dep in detail.get("departures") or []:
            when = dep.get("date")
            if dep.get("returnDate"):
                when = f"{when} → {dep['returnDate']}"
            story.append(Paragraph(_text(when), st["bullet"], bulletText="•"))
    bullet_list(L["included"], detail.get("included"))
    bullet_list(L["notIncluded"], detail.get("notIncluded"))
    bullet_list(L["conditions"], detail.get("bookingConditions"))
    cancellation = detail.get("cancellation") or []
    if not cancellation:
        # Booking defaults / the trip's own policy (#2.15).
        cancellation = [
            f"{row.get('period')}: {row.get('charge')}" for row in detail.get("cancellationTerms") or []
            if isinstance(row, dict) and row.get("period")
        ]
        if detail.get("cancellationNote"):
            cancellation.append(str(detail["cancellationNote"]))
    bullet_list(L["cancellation"], cancellation)

    doc.build(story)
    return buf.getvalue()


# Small in-memory cache: key → bytes (generation fetches photos, so reuse it).
_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_CACHE_MAX = 24


def cached_programme_pdf(cache_key: str, detail: dict, lang: str) -> bytes:
    with _cache_lock:
        if cache_key in _CACHE:
            _CACHE.move_to_end(cache_key)
            return _CACHE[cache_key]
    data = build_programme_pdf(detail, lang)
    with _cache_lock:
        _CACHE[cache_key] = data
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return data
