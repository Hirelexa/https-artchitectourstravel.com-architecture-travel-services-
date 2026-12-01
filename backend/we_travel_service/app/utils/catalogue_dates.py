"""Catalogue trips never show dates (client 02/11 #6) — free text included.

``crud.strip_catalogue_dates`` already removes the structured dates. The texts
of many catalogue trips (imported from the old WordPress site) still announce a
past or next edition: "NEXT EDITION MARCH 17-28 2027", "September 1-9, 2025",
"4-day travel program from September 11 to 14", "DAY 1 - September 1st, 2025 -
Arrival in Seattle", "Deadline to register for the trip: June 18th 2024"…

``strip_text_dates`` removes only those edition / departure phrases (audit
30/11 B7, measured on the live catalogue trips): every rule needs a day + month
(or a dd/mm/yy date) and is anchored to an announcement — "next edition", the
start of a text block, a "From …" sentence, an "N-day programme from …", an
itinerary day heading, a date in brackets — so a year in prose ("the 2025
Architecture Biennale", "built in 2008") and event dates inside a sentence
("will be held from April 20 to November 24") are left alone. English,
Spanish and French (the stored translations are applied before this runs).
"""
from __future__ import annotations

import re

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|"
    "janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[uû]t|septembre|octobre|novembre|d[ée]cembre"
)
_WEEKDAYS = (
    "monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    "lunes|martes|mi[ée]rcoles|jueves|viernes|s[áa]bado|domingo|"
    "lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche"
)
_DAY = r"\d{1,2}(?:st|nd|rd|th|º|ª|er|[èe]me)?"
_YEAR = r"(?:19|20)\d{2}"
_NUMERIC = r"\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})\b"
_WD = rf"(?:(?:{_WEEKDAYS})\b\s*[,\-–]?\s*)"
_YEAR_TAIL = rf"(?:\s*,?\s*(?:de\s+|del\s+)?{_YEAR}\b)"
_MD = rf"(?:{_MONTHS})\.?\s+{_DAY}\b"                         # September 1st / janvier 4ème
_DM = rf"{_DAY}\s+(?:of\s+|de\s+)?(?:{_MONTHS})\b"            # 28 December / 11th of September / 1 de septiembre
_DATE = rf"(?:{_WD}?(?:{_MD}|{_DM}){_YEAR_TAIL}?|{_WD}?{_NUMERIC})"
_SEP = r"\s*(?:-|–|—|to|until|al|au|and|y|et)\s*(?:el\s+|le\s+)?"
_RANGE = (
    rf"(?:{_DATE}{_SEP}{_DATE}"                                            # December 28, 2024 to January 5, 2025
    rf"|(?:{_MONTHS})\.?\s+{_DAY}{_SEP}{_DAY}\b{_YEAR_TAIL}?"              # September 1-9, 2025 / MARCH 17-28 2027
    rf"|{_WD}?{_DAY}{_SEP}{_WD}?{_DAY}\s+(?:of\s+|de\s+)?(?:{_MONTHS})\b{_YEAR_TAIL}?"  # 21th - 30th of January 2027
    rf"|{_DATE})"
)
_FROM = r"(?:from|between|del|desde\s+el|entre\s+el|du|entre\s+le)"
_TRAIL = r"\s*[:.,\-–—]*\s*"
_I = re.IGNORECASE

# "NEXT EDITION MARCH 17-28 2027" (whole phrase) and "… Edition 21th - 30th of January 2027" (the dates).
_NEXT_EDITION = re.compile(
    rf"\b(?:(?:next|upcoming)\s+edition|pr[óo]xima\s+edici[óo]n|prochaine\s+[ée]dition)\s*:?\s*{_RANGE}{_TRAIL}", _I)
_EDITION_DATES = re.compile(rf"(\b(?:edition|edici[óo]n|[ée]dition))\s*:?\s*{_RANGE}", _I)
# "4-day travel program from September 11 to 14", "(4 days between April 20 and November 24, 2024)",
# "Programa de 7 días del 11 al 17 de septiembre de 2023" → keep the length, drop the dates.
_PROGRAM_DATES = re.compile(
    rf"(\b\d+\s*-?\s*(?:days?|d[íi]as?|jours?)\b[^.\n<\[]{{0,30}}?)\s*[-–—:]?\s*{_FROM}\s+{_RANGE}", _I)
# Itinerary day headings: "DAY 1 - September 1st, 2025 - Arrival" → "DAY 1 - Arrival".
_DAY_HEADING = re.compile(
    rf"\b((?:day|d[íi]a|jour)\s*\d{{1,2}})(\s*[:.\-–—]\s*|\s+)(?:{_WD}?(?:{_DATE}))(?:\s*[:.\-–—,]+\s*|\s+)", _I)
# A dated range / date with a year opening a text block, or a "From … to …" sentence.
_BLOCK_START = re.compile(rf"(^|[>\]\n])(\s*)(?:{_FROM}\s+)?{_RANGE}{_TRAIL}", _I)
_FROM_SENTENCE = re.compile(rf"(^|[>\]\n.!?¡]\s*)(?:{_FROM})\s+{_RANGE}{_TRAIL}", _I)
_SCHEDULED = re.compile(
    rf"\b(?:trip scheduled for|viaje programado para|voyage pr[ée]vu)[^.<\n]{{0,30}}?\b{_YEAR}\b\.?"
    r"(?:\s*(?:dates to be confirmed soon|fechas (?:por|a) confirmar[^.<\n]{0,20}|dates [àa] confirmer[^.<\n]{0,20})\.?)?\s*", _I)
_BRACKETED = re.compile(rf"\s*\(\s*{_RANGE}\s*\)", _I)
_LEADING_DATE = re.compile(rf"^\s*{_WD}?(?:{_RANGE}){_TRAIL}", _I)
_DATE_ONLY = re.compile(rf"^\s*{_RANGE}\s*\.?\s*$", _I)
_LABEL_DATE = re.compile(rf"^[^:]{{1,80}}:\s*{_RANGE}\s*\.?\s*$", _I)
_HAS_YEAR = re.compile(rf"\b{_YEAR}\b|{_NUMERIC}")


def _block_start(m: re.Match) -> str:
    text = m.group(0)
    # Outside a "From …" phrase, only a date that carries a year is removed.
    if not re.search(rf"{_FROM}\s", text, _I) and not _HAS_YEAR.search(text):
        return text
    return m.group(1) + m.group(2)


def _day_heading(m: re.Match) -> str:
    sep = m.group(2)
    return m.group(1) + (sep if sep.strip() else " - ")


def strip_text_dates(text: str) -> str:
    """Remove edition / departure date phrases from one plain-text block."""
    if not text or not isinstance(text, str):
        return text
    s = _NEXT_EDITION.sub("", text)
    s = _EDITION_DATES.sub(r"\1", s)
    s = _SCHEDULED.sub("", s)
    s = _PROGRAM_DATES.sub(r"\1", s)
    s = _DAY_HEADING.sub(_day_heading, s)
    s = _BLOCK_START.sub(_block_start, s)
    s = _FROM_SENTENCE.sub(lambda m: m.group(1), s)
    s = _BRACKETED.sub("", s)
    return s


def strip_html_dates(html: str) -> str:
    """Same as strip_text_dates on the text between tags (attributes untouched;
    each text node counts as the start of a block)."""
    if not html or not isinstance(html, str):
        return html
    parts = re.split(r"(<[^>]+>)", html)
    return "".join(p if p.startswith("<") else strip_text_dates(p) for p in parts)


def strip_heading_date(text: str) -> str:
    """An itinerary day title / body that opens with its date: "September 1st,
    2025 - Arrival in Seattle" → "Arrival in Seattle"."""
    if not text or not isinstance(text, str):
        return text
    return strip_text_dates(_LEADING_DATE.sub("", text, count=1))


def strip_condition_lines(lines: list) -> list:
    """Booking conditions: drop the lines that are only a date, or "label: date"
    (registration deadline / payment date of a past edition), and a "label:"
    line whose date was on the next line."""
    out = []
    for line in lines:
        text = str(line or "")
        if _DATE_ONLY.match(text) or (_LABEL_DATE.match(text) and _HAS_YEAR.search(text)):
            if out and str(out[-1]).strip().endswith(":"):
                out.pop()
            continue
        out.append(line)
    return out


def strip_catalogue_text_dates(item: dict) -> dict:
    """Apply the rules to the free-text fields of a public trip payload."""
    if item.get("descriptionHtml"):
        item["descriptionHtml"] = strip_html_dates(item["descriptionHtml"])
    if isinstance(item.get("description"), list):
        item["description"] = [strip_text_dates(d) if isinstance(d, str) else d for d in item["description"]]
    if isinstance(item.get("customParagraphs"), list):
        paragraphs = []
        for p in item["customParagraphs"]:
            if isinstance(p, dict):
                p = {**p}
                for key in ("title", "content"):
                    if isinstance(p.get(key), str):
                        p[key] = strip_text_dates(p[key])
                if isinstance(p.get("contentHtml"), str):
                    p["contentHtml"] = strip_html_dates(p["contentHtml"])
            paragraphs.append(p)
        item["customParagraphs"] = paragraphs
    if isinstance(item.get("program"), list):
        days = []
        for d in item["program"]:
            if isinstance(d, dict):
                d = {**d}
                for key in ("title", "body"):
                    if isinstance(d.get(key), str):
                        d[key] = strip_heading_date(d[key])
            days.append(d)
        item["program"] = days
    if isinstance(item.get("highlights"), list):
        item["highlights"] = [h for h in (strip_text_dates(x) if isinstance(x, str) else x for x in item["highlights"]) if h]
    if isinstance(item.get("bookingConditions"), list):
        item["bookingConditions"] = strip_condition_lines(item["bookingConditions"])
    return item
