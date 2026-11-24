"""Itinerary day text clean-up (client feedback 27/10 #2.3–2.4).

The WordPress import stored each day's *title* as the first ~80 characters of
the day's text ("INTRODUCTION TO MARSEILLE Arrival in Marseille in the morning
or afternoon."), so the heading swallowed part of the body. ``split_day_heading``
recovers the real heading and removes it from the start of the body. It only
acts when the title is a copy of the start of the body, so titles written in
the Admin are never touched.

Used live by crud._trip_program and, to fix the stored rows, by
scripts/fix_itinerary_text.py.
"""
from __future__ import annotations

import html
import re
from typing import Optional, Tuple

_WS = re.compile(r"\s+")
_TIME = re.compile(r"^\d{1,2}[:.h]\d{2}(\s*[-–]\s*\d{1,2}[:.h]\d{2})?$")
_ORDINAL = re.compile(r"^\d+(st|nd|rd|th|er|º|ª)?[,.]?$", re.I)
_LABEL = re.compile(r"^(MORNING|AFTERNOON|EVENING|NIGHT|MAÑANA|TARDE|NOCHE|MATIN|APRÈS-MIDI|APRES-MIDI|SOIR)\s*:?$", re.I)
_CONNECTORS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with", "from", "by",
    "y", "e", "de", "del", "la", "el", "los", "las", "en", "et", "du", "des", "le", "les", "à", "au", "aux",
    "&", "&amp;", "+", "–", "-", "/", "|",
}


def _norm(text: str) -> str:
    return _WS.sub(" ", html.unescape(text or "").replace("\xa0", " ")).strip()


def _is_caps_token(tok: str) -> bool:
    letters = [c for c in tok if c.isalpha()]
    if not letters:
        return True  # digits, punctuation, "&", "-", "/", dates
    if _ORDINAL.match(tok):
        return True
    return all(not c.islower() for c in letters)


def _caps_heading(words: list) -> int:
    """Number of leading words forming an ALL-CAPS heading (0 if none)."""
    if len(words) < 2 or not (_is_caps_token(words[0]) and any(c.isalpha() for c in words[0])):
        return 0
    n = 0
    i = 0
    while i < len(words):
        w = words[i]
        if _is_caps_token(w):
            i += 1
            n = i
            continue
        # One mixed-case word inside a caps heading ("BIENNALE Arsenale, SCARPA …")
        nxt = words[i + 1:i + 3]
        if len(nxt) == 2 and all(_is_caps_token(x) and any(c.isalpha() for c in x) for x in nxt):
            i += 1
            continue
        break
    # Trailing times / "MORNING:" labels belong to the body.
    while n > 1 and (_TIME.match(words[n - 1].strip(",;")) or _LABEL.match(words[n - 1])):
        n -= 1
    while n > 1 and words[n - 1] in (":", "-", "–"):
        n -= 1
    if n > 1 and _LABEL.match(words[n - 1].rstrip(":")):
        n -= 1
    caps_letters = sum(1 for w in words[:n] if any(c.isalpha() for c in w))
    return n if caps_letters >= 2 else 0


_SENTENCE_VERBS = {
    "after", "arrival", "breakfast", "check", "departure", "dinner", "early", "free", "guided",
    "in", "lunch", "meet", "meeting", "morning", "participants", "return", "transfer", "visit",
    "we", "welcome", "today", "tour", "this", "you",
}


def _sentence_start(words: list, start: int = 2) -> int:
    """Index of the first word that starts a sentence after a Title Case heading
    ("… Masterpieces In the morning, walking …" → index of "In")."""
    for i in range(start, len(words) - 2):
        w = words[i].strip("(\"'")
        if not (w[:1].isupper() and w[1:].islower() and w.isalpha()):
            continue
        nxt = words[i + 1].strip(".,;:!?()")
        if not (nxt.isalpha() and nxt.islower()):
            continue
        following = [x.strip(".,;:!?()") for x in words[i + 1:i + 4]]
        lower_words = [x for x in following if x and x.isalpha() and x.islower()]
        content = any(x not in _CONNECTORS for x in lower_words)
        if not (content and len(lower_words) >= 2) and w.lower() not in _SENTENCE_VERBS:
            continue
        heading = words[:i]
        last = heading[-1].strip()
        if last[-1:] in "-–:,/&+" or last.lower() in _CONNECTORS or len([x for x in heading if any(c.isalpha() for c in x)]) < 2:
            continue
        caps = sum(1 for x in heading if x[:1].isupper() or not x[:1].isalpha())
        if caps / max(len(heading), 1) >= 0.6:
            return i
    return 0


def split_day_heading(title: Optional[str], body: Optional[str]) -> Tuple[str, str, bool]:
    """(title, body, changed). Only acts when the title is a copy of the start
    of the body (the import artefact)."""
    t = _norm(title)
    b_raw = body or ""
    b = _norm(b_raw)
    if not t or not b:
        return title or "", body or "", False
    probe = re.sub(r"\s", "", t.rstrip(" .…"))[:32]
    if len(probe) < 10 or not re.sub(r"\s", "", b).startswith(probe):
        return title or "", body or "", False
    words = b.split(" ")
    n = _caps_heading(words)
    if not n:
        n = _sentence_start(words)
    if not n:
        # "Lunch at Café Batavia: Dine in an iconic …" → heading before the colon
        m = re.match(r"^(.{6,80}?):\s+([A-Z][a-z]+ \w+)", b)
        if m and len(m.group(1).split()) <= 8:
            heading = m.group(1).strip()
            rest = b[len(m.group(1)) + 1:].strip()
            return heading, _strip_prefix(b_raw, b, rest), True
        return title or "", body or "", False
    heading = " ".join(words[:n]).strip(" -–:,")
    rest = " ".join(words[n:]).strip()
    if len(heading) < 4 or not rest:
        return title or "", body or "", False
    return heading, _strip_prefix(b_raw, b, rest), True


def _strip_prefix(raw: str, normalized: str, rest: str) -> str:
    """The body without the heading, keeping the original line breaks."""
    probe = rest[:30]
    flat = raw.replace("\xa0", " ")
    idx = _WS.sub(" ", html.unescape(flat)).find(probe)
    if idx < 0:
        return rest
    # Map the position in the normalized text back onto the raw text.
    count = 0
    unescaped = html.unescape(flat)
    for pos in range(len(unescaped)):
        if count >= idx:
            return unescaped[pos:].lstrip(" -–:,\n")
        if not (unescaped[pos].isspace() and pos > 0 and unescaped[pos - 1].isspace()):
            count += 1
    return rest


_SPACE_BEFORE_PUNCT = re.compile(r"[ \t\xa0]+([,.])(?=\s|$)")


def tidy_spacing(text: Optional[str]) -> str:
    """"Habous District , an exceptional" → "Habous District, an exceptional"."""
    if not text:
        return text or ""
    return _SPACE_BEFORE_PUNCT.sub(r"\1", text).replace("´s", "'s")
