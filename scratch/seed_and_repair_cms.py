import sys
import json
from dotenv import load_dotenv
load_dotenv('C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/.env')
sys.path.insert(0, 'C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/backend/we_travel_service')
from app.db_config import SessionLocal
from app.models import (
    CmsPage, CmsSection, CmsSectionTranslation,
    CmsSectionItem, CmsSectionItemTranslation
)
from app import translator

db = SessionLocal()

def ensure_page(slug, title):
    p = db.query(CmsPage).filter_by(slug=slug).first()
    if not p:
        p = CmsPage(slug=slug, title=title, is_published=True)
        db.add(p)
        db.commit()
        db.refresh(p)
    return p

def upsert_section_with_translations(page, section_key, title, subtitle=None, body=None, image_url=None, media_json=None, sort_order=0):
    sec = db.query(CmsSection).filter_by(page_id=page.id, section_key=section_key).first()
    if not sec:
        sec = CmsSection(
            page_id=page.id,
            section_key=section_key,
            title=title,
            subtitle=subtitle,
            body=body,
            image_url=image_url,
            media_json=media_json,
            sort_order=sort_order
        )
        db.add(sec)
        db.commit()
        db.refresh(sec)
        print(f"Created section {page.slug}.{section_key}")
    else:
        # Update empty fields if needed
        if title and not sec.title:
            sec.title = title
        if subtitle and not sec.subtitle:
            sec.subtitle = subtitle
        if body and not sec.body:
            sec.body = body
        if image_url and not sec.image_url:
            sec.image_url = image_url
        if media_json and not sec.media_json:
            sec.media_json = media_json
        db.commit()

    # English translation
    eng_trans = db.query(CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
    if not eng_trans:
        eng_trans = CmsSectionTranslation(
            section_id=sec.id, language="ENG",
            title=sec.title, subtitle=sec.subtitle, body=sec.body, image_url=sec.image_url
        )
        db.add(eng_trans)
    else:
        if sec.title and not eng_trans.title: eng_trans.title = sec.title
        if sec.subtitle and not eng_trans.subtitle: eng_trans.subtitle = sec.subtitle
        if sec.body and not eng_trans.body: eng_trans.body = sec.body
        if sec.image_url and not eng_trans.image_url: eng_trans.image_url = sec.image_url
    db.commit()

    # ESP and FRA translations
    for lang in ["ESP", "FRA"]:
        t = db.query(CmsSectionTranslation).filter_by(section_id=sec.id, language=lang).first()
        if not t:
            t_title = translator.translate_text(sec.title, lang) if sec.title else None
            t_sub = translator.translate_text(sec.subtitle, lang) if sec.subtitle else None
            t_body = translator.translate_text(sec.body, lang) if sec.body else None
            t = CmsSectionTranslation(
                section_id=sec.id, language=lang,
                title=t_title, subtitle=t_sub, body=t_body, image_url=sec.image_url
            )
            db.add(t)
            print(f"  Added {lang} translation for {page.slug}.{section_key}")
        else:
            if sec.title and not t.title:
                t.title = translator.translate_text(sec.title, lang)
            if sec.subtitle and not t.subtitle:
                t.subtitle = translator.translate_text(sec.subtitle, lang)
            if sec.body and not t.body:
                t.body = translator.translate_text(sec.body, lang)
            if sec.image_url and not t.image_url:
                t.image_url = sec.image_url
    db.commit()
    return sec

def upsert_item_with_translations(sec, title, subtitle=None, body=None, image_url=None, link_url=None, sort_order=0):
    item = db.query(CmsSectionItem).filter_by(section_id=sec.id, title=title).first()
    if not item:
        item = CmsSectionItem(
            section_id=sec.id,
            title=title,
            subtitle=subtitle,
            body=body,
            image_url=image_url,
            link_url=link_url,
            sort_order=sort_order
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        print(f"  Created item '{title}' under {sec.section_key}")
    else:
        if subtitle and not item.subtitle: item.subtitle = subtitle
        if body and not item.body: item.body = body
        if image_url and not item.image_url: item.image_url = image_url
        if link_url and not item.link_url: item.link_url = link_url
        db.commit()

    # ENG item translation
    eng_t = db.query(CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
    if not eng_t:
        eng_t = CmsSectionItemTranslation(
            item_id=item.id, language="ENG",
            title=item.title, subtitle=item.subtitle, body=item.body, image_url=item.image_url, link_url=item.link_url
        )
        db.add(eng_t)
    db.commit()

    # ESP and FRA
    for lang in ["ESP", "FRA"]:
        it_t = db.query(CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang).first()
        if not it_t:
            t_title = translator.translate_text(item.title, lang) if item.title else None
            t_sub = translator.translate_text(item.subtitle, lang) if item.subtitle else None
            t_body = translator.translate_text(item.body, lang) if item.body else None
            it_t = CmsSectionItemTranslation(
                item_id=item.id, language=lang,
                title=t_title, subtitle=t_sub, body=t_body, image_url=item.image_url, link_url=item.link_url
            )
            db.add(it_t)
    db.commit()
    return item

print("=== STARTING CMS DATABASE SEED & REPAIR ===")

# 1. HOME PAGE
home = ensure_page("home", "Trips Homepage")

# header_marquee
header_page = db.query(CmsPage).filter_by(slug="global-header").first()
header_marquee_title = "ARTCHITECTURAL TRIPS · CURATED BY ARCHITECTS · ARCHITECTURAL, URBANISM AND DESIGN FOCUS · TRAVEL : LIVE THE ARCHITECTURE · TRAVEL AGENCY EXPERT IN ARTCHITECTURAL TRIPS"
if header_page:
    sec_m = db.query(CmsSection).filter_by(page_id=header_page.id, section_key="marquee").first()
    if sec_m and sec_m.title:
        header_marquee_title = sec_m.title
upsert_section_with_translations(
    home, "header_marquee",
    title=header_marquee_title,
    subtitle="animated",
    image_url="",
    sort_order=0
)

# newsletter
upsert_section_with_translations(
    home, "newsletter",
    title="Newsletter",
    subtitle="Subscribe to our Newsletter",
    body="Subscribe to our Newsletter to receive our latest architecture travel news, guides and private departure updates.",
    sort_order=12
)

# build_your_trip_cta
upsert_section_with_translations(
    home, "build_your_trip_cta",
    title="Build Your Trip",
    subtitle="/make-your-own-trip",
    body="Can't find a scheduled departure that fits? Start from one of our routes and tailor it.",
    sort_order=7
)

# hero section: ensure media_json has single image if items empty
hero_sec = db.query(CmsSection).filter_by(page_id=home.id, section_key="hero").first()
if hero_sec:
    if hero_sec.image_url and (not hero_sec.media_json or hero_sec.media_json == '{"mode":"videos","items":[]}'):
        hero_sec.media_json = json.dumps({"mode": "image", "items": [hero_sec.image_url], "links": []})
        db.commit()
        print("Updated home.hero media_json to use image_url.")

# 2. TRIPS PAGE
trips_page = ensure_page("trips", "Trips Page")
upsert_section_with_translations(
    trips_page, "map_marquee_top",
    title="DARE TO LIVE A DIFFERENT EXPERIENCE · YOU SEE THE WORLD DIFFERENTLY · ARCHITECTURE IS TO BE EXPERIENCED · EXPLORE THE WORLD'S ARCHITECTURE",
    subtitle="animated",
    sort_order=1
)
upsert_section_with_translations(
    trips_page, "map_marquee_bottom",
    title="· TRIPS DESIGNED BY ARCHITECTS FOR ARCHITECTS · THE WORLD IS NOT JUST TO BE VISITED; IT IS TO BE UNDERSTOOD, LIVED, AND ENVISIONED ·",
    subtitle="animated",
    sort_order=2
)

# 3. CLUB PAGE
club_page = ensure_page("club", "Architecture Trips CLUB")
club_hero = upsert_section_with_translations(
    club_page, "hero",
    subtitle="01 / TRAVEL CLUB",
    title="Architecture Trips CLUB",
    body="An exclusive private collective connecting architects, urbanists, and discerning cultural travellers with access to private masterpieces worldwide.",
    image_url="https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=1920&q=80",
    sort_order=0
)

club_privileges = upsert_section_with_translations(
    club_page, "privileges",
    title="Exclusive Privileges & Access",
    subtitle="Designed for architects, urbanists, and discerning cultural travellers",
    body="Step beyond public facades into private modernist residences, master archives, and working architecture studios normally closed to the public.",
    sort_order=1
)

upsert_item_with_translations(
    club_privileges,
    title="Private Curated Access",
    body="Step beyond public facades into private modernist residences, master archives, and working architecture studios normally closed to the public.",
    sort_order=0
)
upsert_item_with_translations(
    club_privileges,
    title="Architect-Led Salons",
    body="Intimate dinners, keynote conversations, and private vernissages hosted by leading architects, historians, and urbanists in each host city.",
    sort_order=1
)
upsert_item_with_translations(
    club_privileges,
    title="Priority Booking & Bespoke Advisory",
    body="Guaranteed access and first-call status on strictly limited departures (max 12-16 participants), plus tailored travel advisory for your private trips.",
    sort_order=2
)
upsert_item_with_translations(
    club_privileges,
    title="Biennale & VIP Accreditation",
    body="Exclusive member access and curated tours during preview days at the Venice Biennale of Architecture, Milan Salone del Mobile, and Chicago Biennial.",
    sort_order=3
)

upsert_section_with_translations(
    club_page, "membership_cta",
    title="Apply For Membership",
    subtitle="Request an Invitation",
    body="/contact",
    sort_order=2
)

# 4. SERVICES PAGE: populate card image_urls if empty
services_page = ensure_page("services", "Services Page")
service_images = {
    "group-trips": "https://images.unsplash.com/photo-1523240795612-9a054b0db644?auto=format&fit=crop&w=1200&q=80",
    "custom-itineraries": "https://images.unsplash.com/photo-1486406146926-c627a92ad1ab?auto=format&fit=crop&w=1200&q=80",
    "corporate": "https://images.unsplash.com/photo-1497366216548-37526070297c?auto=format&fit=crop&w=1200&q=80",
}
for s_key, img_url in service_images.items():
    s_sec = db.query(CmsSection).filter_by(page_id=services_page.id, section_key=s_key).first()
    if s_sec:
        if not s_sec.image_url:
            s_sec.image_url = img_url
            db.commit()
            print(f"Set image_url for services.{s_key}")
        for lang in ["ENG", "ESP", "FRA"]:
            s_tr = db.query(CmsSectionTranslation).filter_by(section_id=s_sec.id, language=lang).first()
            if s_tr and not s_tr.image_url:
                s_tr.image_url = img_url
                db.commit()

print("=== CMS DATABASE SEED & REPAIR COMPLETE ===")
db.close()
