"""Shared blocks of the Tours city pages (client feedback "Tours website —
comments 2/12", Admin Portal §1.1).

Every city page shows these blocks unless the city has its own version
(Admin → Content → City Pages → <city> → the same section): "Features of our
tours", "What makes our tours different?", "Pros and cons" and "Tips for
enjoying your tour". They live on the CMS page `city-pages-shared` next to the
"Our guides" block and are edited in Admin → City Pages → Shared blocks.

`seed_city_shared_blocks()` runs at startup and is idempotent: it only fills a
section that does not exist yet or has no English text and no rows, so text
edited in the Admin Portal is never overwritten. English only — the page is a
city page, never machine translated; other languages show the English text
until they get their own.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from . import crud, models

log = logging.getLogger(__name__)

PAGE_SLUG = "city-pages-shared"


def _paragraphs(*texts: str) -> str:
    return "".join(f"<p>{t}</p>" for t in texts)


# (section_key, section fields, items) — texts exactly as in the client's brief.
SHARED_BLOCKS: list[tuple[str, dict, list[dict]]] = [
    (
        "features",
        {"title": "Features of our tours"},
        [
            {"title": "Guides", "body": "Professional architects who explain buildings in their urban context."},
            {"title": "Format", "body": "Private, customized tours for you or your group; no scheduled public departures."},
            {"title": "Duration", "body": "Our tours typically last either 4 or 8 hours. Changes and transfer arrangements are agreed in the proposal."},
            {"title": "Languages", "body": "We can offer the tour in different languages, subject to the availability of our guides."},
            {"title": "Group size", "body": "We offer tours for groups of all sizes, from individuals to large groups. We recommend a maximum of 25 participants per guide. Please discuss your requirements with us when requesting a quotation."},
            {"title": "Transport", "body": "The need for walking, public transport or private transportation will be determined based on the final route."},
            {"title": "Accessibility", "body": "Tell us your requirements so distances, steps and building access can be checked."},
        ],
    ),
    (
        "unique",
        {
            "title": "What makes our tours different?",
            "body": _paragraphs(
                "With Artchitectours, every tour is led by a professional architect or local architecture expert and organised as a private experience. Go beyond the usual sightseeing and discover the stories, ideas and design decisions behind the buildings and urban spaces you visit.",
                "Explore how architectural styles, construction techniques, materials, natural light and urban planning shape each destination. Ask questions, exchange ideas and gain insights tailored to your professional, academic or personal interests.",
                "Our private architecture tours are customised to your preferences rather than following fixed itineraries or scheduled group departures. We work with you and our local experts to create a personalised experience, selecting the buildings, areas and themes that best match your interests.",
            ),
        },
        [],
    ),
    (
        "pros",
        {"title": "Pros and cons", "subtitle": "Pros"},
        [
            {"title": "Expert-led explanations provide insights into architecture, construction, urban planning and the local context."},
            {"title": "Private tours can be tailored to your professional, academic or personal interests."},
            {"title": "Different itineraries and thematic approaches offer a variety of perspectives on each destination."},
            {"title": "The tour can be adapted to focus on specific buildings, architectural movements, urban developments or case studies."},
            {"title": "The pace and content can be adjusted to suit your group's interests and needs."},
        ],
    ),
    (
        "cons",
        {"subtitle": "Cons"},
        [
            {"title": "These are specialist architecture tours rather than general sightseeing experiences designed to cover everything in a short time."},
            {"title": "Advance planning is recommended to ensure the best possible itinerary and guide availability."},
            {"title": "Visiting multiple areas or locations may require additional travel time and a longer tour duration."},
            {"title": "Access to building interiors, admission fees and transportation arrangements must be confirmed in advance and are not automatically included."},
            {"title": "The availability of specific buildings, sites and local experts may vary depending on the destination and date."},
        ],
    ),
    (
        "tips",
        {"title": "Tips for enjoying your tour"},
        [
            {"title": "Define your interests and objectives.", "body": "Let us know which architectural styles, buildings, urban planning topics or themes you would like to explore. For student groups, sharing the course brief or learning objectives helps us tailor the itinerary accordingly."},
            {"title": "Prioritise the buildings and locations you want to visit.", "body": "Identify any must-see buildings or interiors when requesting your quotation. Focusing on a selection of relevant sites allows more time for explanations, discussion and observation."},
            {"title": "Dress comfortably and check the weather.", "body": "Wear comfortable footwear and bring appropriate clothing for the local climate, especially if the tour includes outdoor visits or walking between locations. Consider seasonal weather conditions and daylight hours when planning your itinerary."},
            {"title": "Book your tour in advance.", "body": "When enquiring, please include your preferred dates, group size, language and any specific requirements, such as accessibility or mobility needs. This will help us plan the most suitable itinerary and check the availability of our local guides."},
        ],
    ),
]


def _has_content(db: Session, section: models.CmsSection) -> bool:
    if db.query(models.CmsSectionItem).filter(models.CmsSectionItem.section_id == section.id).count():
        return True
    texts = [section.title, section.subtitle, section.body]
    trans = (
        db.query(models.CmsSectionTranslation)
        .filter_by(section_id=section.id, language="ENG")
        .first()
    )
    if trans is not None:
        texts += [trans.title, trans.subtitle, trans.body]
    return any((t or "").strip() for t in texts)


def seed_city_shared_blocks(db: Session) -> list[str]:
    """Create the missing shared blocks. Returns the section keys it filled."""
    page = db.query(models.CmsPage).filter(models.CmsPage.slug == PAGE_SLUG).first()
    if page is None:
        page = models.CmsPage(slug=PAGE_SLUG, title="City pages — shared blocks")
        db.add(page)
        db.commit()
        db.refresh(page)

    filled = []
    for key, fields, items in SHARED_BLOCKS:
        section = (
            db.query(models.CmsSection)
            .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == key)
            .first()
        )
        if section is not None and _has_content(db, section):
            continue
        section = crud.upsert_cms_section(db, page, key, dict(fields), lang="ENG", translate=False)
        for i, item in enumerate(items):
            crud.create_cms_section_item(db, section, {**item, "sort_order": i}, lang="ENG")
        filled.append(key)
    if filled:
        log.info("Seeded city-page shared blocks: %s", ", ".join(filled))
    return filled
