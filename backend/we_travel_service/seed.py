import json
import os
import secrets

from .app.db_config import SessionLocal
from .app.models import (
    User, UserRole, CmsPage, CmsSection, CmsSectionItem, CmsSectionTranslation,
    CmsSectionItemTranslation, CmsForm, CmsFormField,
)
from .app.utils.security import hash_password

ADMIN_EMAIL = "admin@artchitectourstravel.com"


def seed_admin_password() -> tuple[str, bool]:
    """cf261126 users (U6): the first Master User's password comes from the
    SEED_ADMIN_PASSWORD env var. Without it a random one is generated and
    printed once in the startup log. Returns (password, generated)."""
    configured = (os.getenv("SEED_ADMIN_PASSWORD") or "").strip()
    if configured:
        return configured, False
    return secrets.token_urlsafe(16), True


def _get_or_create_page(db, slug, title):
    page = db.query(CmsPage).filter(CmsPage.slug == slug).first()
    if not page:
        page = CmsPage(slug=slug, title=title)
        db.add(page)
        db.commit()
        db.refresh(page)
    return page


def _seed_section_if_missing(db, page, section_key, items=None, **fields):
    existing = db.query(CmsSection).filter(CmsSection.page_id == page.id, CmsSection.section_key == section_key).first()
    if existing:
        return False
    section = CmsSection(page_id=page.id, section_key=section_key, **fields)
    db.add(section)
    db.commit()
    db.refresh(section)
    for i, title in enumerate(items or []):
        db.add(CmsSectionItem(section_id=section.id, title=title, sort_order=i))
    if items:
        db.commit()
    return True


def _get_or_create_section(db, page, section_key, **fields):
    section = db.query(CmsSection).filter(CmsSection.page_id == page.id, CmsSection.section_key == section_key).first()
    if section:
        return section
    section = CmsSection(page_id=page.id, section_key=section_key, **fields)
    db.add(section)
    db.commit()
    db.refresh(section)
    return section


def _seed_item_rows_if_empty(db, section, rows):
    """rows: list of dicts with any of title/subtitle/body/image_url/link_url."""
    if db.query(CmsSectionItem).filter(CmsSectionItem.section_id == section.id).count() > 0:
        return False
    for i, row in enumerate(rows):
        r = dict(row)
        so = r.pop("sort_order", i)
        db.add(CmsSectionItem(section_id=section.id, sort_order=so, **r))
    db.commit()
    return True


# Homepage "Build Your Trip" block (sits under Scheduled Open Travel Packages).
# ESP/FRA rows are written up-front so the public sites show reviewed copy
# instead of a first-fetch machine translation.
_BUILD_YOUR_TRIP = {
    "ENG": {
        "title": "Build Your Trip",
        "subtitle": "Your dates, your hotels, your architecture route",
        "body": "Can't find a scheduled departure that fits? Start from one of our routes and tailor it.",
        "cta": "Build Your Trip",
        "steps": [
            ("Choose your route", "Start from one of our architecture itineraries and pick your travel dates."),
            ("Select your hotels", "Pick the hotel tier and room setup that suits you and your group."),
            ("Add extras", "Tailor the trip with optional add-ons and set the number of travellers."),
            ("Book online", "Confirm your custom trip online with a deposit — no back-and-forth."),
        ],
    },
    "ESP": {
        "title": "Crea Tu Viaje",
        "subtitle": "Tus fechas, tus hoteles, tu ruta de arquitectura",
        "body": "¿No encuentras una salida programada que te encaje? Parte de una de nuestras rutas y adáptala.",
        "cta": "Crea Tu Viaje",
        "steps": [
            ("Elige tu ruta", "Parte de uno de nuestros itinerarios de arquitectura y elige tus fechas de viaje."),
            ("Selecciona tus hoteles", "Elige la categoría de hotel y las habitaciones que mejor se adapten a ti y a tu grupo."),
            ("Añade extras", "Personaliza el viaje con extras opcionales e indica el número de viajeros."),
            ("Reserva en línea", "Confirma tu viaje personalizado en línea con un depósito."),
        ],
    },
    "FRA": {
        "title": "Composez Votre Voyage",
        "subtitle": "Vos dates, vos hôtels, votre itinéraire d'architecture",
        "body": "Aucun départ programmé ne vous convient ? Partez de l'un de nos itinéraires et personnalisez-le.",
        "cta": "Composez Votre Voyage",
        "steps": [
            ("Choisissez votre itinéraire", "Partez de l'un de nos itinéraires d'architecture et choisissez vos dates de voyage."),
            ("Sélectionnez vos hôtels", "Choisissez la catégorie d'hôtel et les chambres adaptées à vous et à votre groupe."),
            ("Ajoutez des options", "Personnalisez le voyage avec des options et indiquez le nombre de voyageurs."),
            ("Réservez en ligne", "Confirmez votre voyage sur mesure en ligne avec un acompte."),
        ],
    },
}


def _seed_build_your_trip(db, home):
    """Create the `build_your_trip` (+ `build_your_trip_cta`) home sections with
    ENG/ESP/FRA content. Only runs when the section is missing, so it never
    overwrites what an admin has edited or deleted since."""
    eng = _BUILD_YOUR_TRIP["ENG"]
    if not _seed_section_if_missing(
        db, home, "build_your_trip",
        title=eng["title"], subtitle=eng["subtitle"], body=eng["body"], sort_order=5,
    ):
        return
    section = _get_or_create_section(db, home, "build_your_trip")
    for lang, c in _BUILD_YOUR_TRIP.items():
        db.add(CmsSectionTranslation(
            section_id=section.id, language=lang, title=c["title"], subtitle=c["subtitle"], body=c["body"],
        ))
    for i, (title, body) in enumerate(eng["steps"]):
        item = CmsSectionItem(section_id=section.id, title=title, body=body, sort_order=i)
        db.add(item)
        db.flush()
        for lang, c in _BUILD_YOUR_TRIP.items():
            step_title, step_body = c["steps"][i]
            db.add(CmsSectionItemTranslation(item_id=item.id, language=lang, title=step_title, body=step_body))
    db.commit()

    if _seed_section_if_missing(db, home, "build_your_trip_cta", title=eng["cta"], sort_order=6):
        cta = _get_or_create_section(db, home, "build_your_trip_cta")
        for lang, c in _BUILD_YOUR_TRIP.items():
            db.add(CmsSectionTranslation(section_id=cta.id, language=lang, title=c["cta"]))
        db.commit()
    print("Seeded Trips homepage 'Build Your Trip' CMS section.")


_CUSTOMIZE_YOUR_TRIP = {
    "ENG": {
        "title": "Customize Your Trip Options",
        "subtitle": "Select an itinerary to begin",
        "body": "Choose an architectural route and customize your dates, hotels, flights, and activities.",
    },
    "ESP": {
        "title": "Opciones de Viajes Personalizados",
        "subtitle": "Selecciona un itinerario para empezar",
        "body": "Elige una ruta arquitectónica y personaliza tus fechas, hoteles, vuelos y actividades.",
    },
    "FRA": {
        "title": "Options de Voyages Personnalisés",
        "subtitle": "Sélectionnez un itinéraire pour commencer",
        "body": "Choisissez un itinéraire architectural et personnalisez vos dates, hôtels, vols et activités.",
    },
}

_FAQ_SECTION = {
    "ENG": {
        "title": "Frequently asked questions",
        "subtitle": "FAQ",
        "body": "Everything you need to know about booking and traveling with Artchitectours.",
        "faqs": [
            ("What is Artchitectours?", "Artchitectours is a travel agency specialized in architectural trips. Every itinerary is curated by architects and focuses on architecture, urbanism and design."),
            ("How are the trips curated?", "Trips are designed and led by architects who select buildings, studios and city routes with genuine architectural or urban-planning significance, rather than standard tourist stops."),
            ("Can I join a scheduled group trip or book a custom itinerary?", "Both are available. You can book a spot on a scheduled open departure, or contact Artchitectours to plan a custom architectural trip for your group."),
            ("Which destinations does Artchitectours cover?", "Artchitectours runs architectural trips across Europe, the Americas and Asia, including destinations such as Brazil, Japan, Spain, and the United States."),
            ("How do I book a trip?", "Open the Trips page, choose a scheduled or proposed trip, and follow the booking flow. For custom requests, use the Contact page to reach the team directly."),
        ],
    },
    "ESP": {
        "title": "Preguntas frecuentes",
        "subtitle": "FAQ",
        "body": "Todo lo que necesitas saber sobre cómo reservar y viajar con Artchitectours.",
        "faqs": [
            ("¿Qué es Artchitectours?", "Artchitectours es una agencia de viajes especializada en viajes de arquitectura. Cada itinerario está diseñado por arquitectos y se centra en la arquitectura, el urbanismo y el diseño."),
            ("¿Cómo se organizan los viajes?", "Los viajes son diseñados y guiados por arquitectos que seleccionan edificios, estudios y rutas urbanas de verdadero interés arquitectónico."),
            ("¿Puedo unirme a un viaje en grupo o reservar un itinerario a medida?", "Ambas opciones están disponibles. Puedes reservar plaza en una salida programada o contactarnos para organizar un viaje a medida."),
            ("¿Qué destinos cubre Artchitectours?", "Artchitectours organiza viajes de arquitectura en Europa, América y Asia, incluyendo destinos como Brasil, Japón, España y Estados Unidos."),
            ("¿Cómo reservo un viaje?", "Entra en la página de viajes, elige una salida programada o propuesta y sigue los pasos de reserva."),
        ],
    },
    "FRA": {
        "title": "Foire aux questions",
        "subtitle": "FAQ",
        "body": "Tout ce que vous devez savoir sur la réservation et les voyages avec Artchitectours.",
        "faqs": [
            ("Qu'est-ce qu'Artchitectours ?", "Artchitectours est une agence de voyages spécialisée dans les voyages d'architecture. Chaque itinéraire est conçu par des architectes."),
            ("Comment les voyages sont-ils conçus ?", "Les voyages sont conçus et guidés par des architectes qui sélectionnent des bâtiments et des visites d'exception."),
            ("Puis-je rejoindre un voyage en groupe ou réserver un itinéraire sur mesure ?", "Les deux sont possibles. Vous pouvez réserver un départ programmé ou planifier un voyage sur mesure."),
            ("Quelles sont les destinations couvertes par Artchitectours ?", "Artchitectours propose des voyages en Europe, en Amérique et en Asie."),
            ("Comment réserver un voyage ?", "Consultez la page des voyages, choisissez un voyage et suivez les étapes de réservation."),
        ],
    },
}


def _seed_customize_your_trip(db, home):
    eng = _CUSTOMIZE_YOUR_TRIP["ENG"]
    if not _seed_section_if_missing(
        db, home, "customize_your_trip",
        title=eng["title"], subtitle=eng["subtitle"], body=eng["body"], sort_order=7,
    ):
        return
    section = _get_or_create_section(db, home, "customize_your_trip")
    for lang, c in _CUSTOMIZE_YOUR_TRIP.items():
        db.add(CmsSectionTranslation(
            section_id=section.id, language=lang, title=c["title"], subtitle=c["subtitle"], body=c["body"],
        ))
    db.commit()


def _seed_faq_section(db, home):
    eng = _FAQ_SECTION["ENG"]
    if not _seed_section_if_missing(
        db, home, "faq",
        title=eng["title"], subtitle=eng["subtitle"], body=eng["body"], sort_order=8,
    ):
        return
    section = _get_or_create_section(db, home, "faq")
    for lang, c in _FAQ_SECTION.items():
        db.add(CmsSectionTranslation(
            section_id=section.id, language=lang, title=c["title"], subtitle=c["subtitle"], body=c["body"],
        ))
    for i, (q, a) in enumerate(eng["faqs"]):
        item = CmsSectionItem(section_id=section.id, title=q, body=a, sort_order=i)
        db.add(item)
        db.flush()
        for lang, c in _FAQ_SECTION.items():
            if i < len(c["faqs"]):
                fq, fa = c["faqs"][i]
                db.add(CmsSectionItemTranslation(item_id=item.id, language=lang, title=fq, body=fa))
    db.commit()


def _seed_form_if_missing(db, form_key, title, field_defs):
    """field_defs: list of (name, label, field_type, required, options|None)."""
    form = db.query(CmsForm).filter(CmsForm.form_key == form_key).first()
    if not form:
        form = CmsForm(form_key=form_key, title=title)
        db.add(form)
        db.commit()
        db.refresh(form)
    if db.query(CmsFormField).filter(CmsFormField.form_id == form.id).count() > 0:
        return False
    for i, (name, label, field_type, required, options) in enumerate(field_defs):
        db.add(CmsFormField(
            form_id=form.id, name=name, label=label, field_type=field_type,
            required=required, options_json=json.dumps(options) if options else None, sort_order=i,
        ))
    db.commit()
    print(f"Seeded Trips '{form_key}' form fields.")
    return True



def _seed_club_translations(db, club):
    from backend.we_travel_service.app.models import CmsSectionTranslation, CmsSectionItemTranslation
    sec_map = {s.section_key: s for s in club.sections}
    
    translations_data = {
        "ESP": {
            "sections": {
                "hero": {
                    "title": "CLUB Viajes de Arquitectura",
                    "subtitle": "Un colectivo privado exclusivo que conecta a arquitectos, urbanistas y viajeros culturales exigentes con acceso a obras maestras privadas de todo el mundo.",
                    "body": "Colectivo Exclusivo de Miembros"
                },
                "hero_cta": {
                    "title": "Solicitar Membresía",
                    "subtitle": "#join",
                    "body": "Privilegios de Miembro",
                    "image_url": "#privileges"
                },
                "privileges": {
                    "title": "Por Qué Unirse al Club",
                    "subtitle": "Privilegios y Beneficios",
                    "body": "Diseñado para arquitectos, diseñadores, coleccionistas y viajeros que entienden las ciudades no como itinerarios turísticos, sino como obras maestras vivas del ingenio humano."
                },
                "membership_cta": {
                    "title": "Solicitar Membresía del Club",
                    "subtitle": "Membresía por Solicitud",
                    "body": "La membresía en el CLUB Viajes de Arquitectura está seleccionada para garantizar salidas íntimas de alto nivel y una auténtica camaradería entre colegas. Las solicitudes se revisan en un plazo de 48 horas."
                },
                "membership_form": {
                    "title": "Enviar Solicitud de Membresía",
                    "subtitle": "Solicitud Recibida",
                    "body": "Gracias. Nuestro director de admisiones revisará sus datos y se pondrá en contacto con usted con su invitación personal.",
                    "image_url": "Enviar Otra Solicitud"
                }
            },
            "items": [
                {
                    "subtitle": "01",
                    "title": "Acceso Privado Comisariado",
                    "body": "Acceda más allá de las fachadas públicas a residencias modernistas privadas, archivos maestros y estudios de arquitectura en activo habitualmente cerrados al público."
                },
                {
                    "subtitle": "02",
                    "title": "Encuentros con Arquitectos",
                    "body": "Cenas íntimas, ponencias magistrales y vernissages privados organizados por destacados arquitectos, historiadores y urbanistas."
                },
                {
                    "subtitle": "03",
                    "title": "Reserva Prioritaria y Asesoría a Medida",
                    "body": "Acceso garantizado y trato preferente en salidas estrictamente limitadas (máx. 12-16 personas), además de asesoría personalizada para sus viajes privados."
                },
                {
                    "subtitle": "04",
                    "title": "Bienales y Acreditación VIP",
                    "body": "Acceso exclusivo para miembros y visitas guiadas durante las jornadas de inauguración de la Bienal de Venecia, Salone del Mobile de Milán y Bienal de Chicago."
                }
            ]
        },
        "FRA": {
            "sections": {
                "hero": {
                    "title": "CLUB Voyages d'Architecture",
                    "subtitle": "Un collectif privé exclusif reliant architectes, urbanistes et voyageurs passionnés aux chefs-d'œuvre architecturaux privés du monde entier.",
                    "body": "Cercle Privé de Membres"
                },
                "hero_cta": {
                    "title": "Demander l'Adhésion",
                    "subtitle": "#join",
                    "body": "Privilèges des Membres",
                    "image_url": "#privileges"
                },
                "privileges": {
                    "title": "Pourquoi Rejoindre le Club",
                    "subtitle": "Privilèges et Avantages",
                    "body": "Conçu pour les architectes, designers, collectionneurs et voyageurs qui considèrent les villes non comme de simples circuits touristiques, mais comme des chefs-d'œuvre vivants."
                },
                "membership_cta": {
                    "title": "Demander l'Adhésion au Club",
                    "subtitle": "Adhésion sur Candidature",
                    "body": "L'adhésion au CLUB Voyages d'Architecture est sélectionnée pour garantir des départs confidentiels de haut niveau et une réelle émulation entre pairs. Les candidatures sont examinées sous 48 heures."
                },
                "membership_form": {
                    "title": "Envoyer la Candidature",
                    "subtitle": "Candidature Reçue",
                    "body": "Merci. Notre directeur des admissions examinera votre dossier et vous contactera avec votre invitation personnelle.",
                    "image_url": "Soumettre une Autre Demande"
                }
            },
            "items": [
                {
                    "subtitle": "01",
                    "title": "Accès Privé Curaté",
                    "body": "Franchissez les portes habituellement fermées : résidences modernistes privées, fonds d'archives rares et ateliers d'architectes renommés."
                },
                {
                    "subtitle": "02",
                    "title": "Salons avec Architectes",
                    "body": "Dîners d'exception, conférences privées et vernissages animés par des architectes, critiques et historiens éminents."
                },
                {
                    "subtitle": "03",
                    "title": "Réservations Prioritaires et Conciergerie",
                    "body": "Accès prioritaire garanti sur nos départs confidentiels en petits comités (12 à 16 voyageurs), et conseils sur mesure pour vos voyages privés."
                },
                {
                    "subtitle": "04",
                    "title": "Biennales et Accréditations VIP",
                    "body": "Accès réservé et visites exclusives pendant les journées d'inauguration de la Biennale de Venise, du Salone del Mobile de Milan et de la Biennale de Chicago."
                }
            ]
        }
    }

    for lang_code, ldata in translations_data.items():
        for skey, sfields in ldata["sections"].items():
            sec = sec_map.get(skey)
            if not sec:
                continue
            trans = db.query(CmsSectionTranslation).filter_by(section_id=sec.id, language=lang_code).first()
            if not trans:
                trans = CmsSectionTranslation(
                    section_id=sec.id,
                    language=lang_code,
                    title=sfields.get("title"),
                    subtitle=sfields.get("subtitle"),
                    body=sfields.get("body"),
                    image_url=sfields.get("image_url")
                )
                db.add(trans)
        
        priv_sec = sec_map.get("privileges")
        if priv_sec and priv_sec.items:
            sorted_items = sorted(priv_sec.items, key=lambda x: x.sort_order)
            for idx, item_data in enumerate(ldata["items"]):
                if idx < len(sorted_items):
                    item = sorted_items[idx]
                    it_trans = db.query(CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
                    if not it_trans:
                        it_trans = CmsSectionItemTranslation(
                            item_id=item.id,
                            language=lang_code,
                            title=item_data.get("title"),
                            subtitle=item_data.get("subtitle"),
                            body=item_data.get("body"),
                            image_url=item.image_url,
                            link_url=item.link_url
                        )
                        db.add(it_trans)
    db.commit()


def _seed_club_page(db):
    club = _get_or_create_page(db, "club", "Club Page")

    _seed_section_if_missing(
        db, club, "hero",
        title="Architecture Trips CLUB",
        subtitle="An exclusive private collective connecting architects, urbanists, and discerning cultural travellers with access to private masterpieces worldwide.",
        body="Private Members Collective",
        image_url="https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=1920&q=80",
        sort_order=0,
    )

    _seed_section_if_missing(
        db, club, "hero_cta",
        title="Apply for Membership",
        subtitle="#join",
        body="Member Privileges",
        image_url="#privileges",
        sort_order=1,
    )

    _seed_section_if_missing(
        db, club, "privileges",
        title="Why Join the Club",
        subtitle="Privileges & Benefits",
        body="Designed for architects, designers, collectors, and travellers who view cities not as tourist itineraries, but as living masterworks of human genius.",
        sort_order=2,
    )

    privileges_sec = _get_or_create_section(db, club, "privileges")
    _seed_item_rows_if_empty(db, privileges_sec, [
        {
            "subtitle": "01",
            "title": "Private Curated Access",
            "body": "Step beyond public facades into private modernist residences, master archives, and working architecture studios normally closed to the public.",
            "image_url": "Building2",
                    },
        {
            "subtitle": "02",
            "title": "Architect-Led Salons",
            "body": "Intimate dinners, keynote conversations, and private vernissages hosted by leading architects, historians, and urbanists in each host city.",
            "image_url": "Users",
                    },
        {
            "subtitle": "03",
            "title": "Priority Booking & Bespoke Advisory",
            "body": "Guaranteed access and first-call status on strictly limited departures (max 12-16 participants), plus tailored travel advisory for your private trips.",
            "image_url": "Compass",
                    },
        {
            "subtitle": "04",
            "title": "Biennale & VIP Accreditation",
            "body": "Exclusive member access and curated tours during preview days at the Venice Biennale of Architecture, Milan Salone del Mobile, and Chicago Biennial.",
            "image_url": "Award",
                    },
    ])

    _seed_section_if_missing(
        db, club, "membership_cta",
        title="Request Club Membership",
        subtitle="Membership by Application",
        body="Membership in the Architecture Trips CLUB is curated to ensure intimate, high-calibre departures and genuine peer camaraderie. Applications are reviewed within 48 hours.",
        sort_order=3,
    )

    _seed_section_if_missing(
        db, club, "membership_form",
        title="Submit Membership Application",
        subtitle="Application Received",
        body="Thank you. Our membership admissions director will review your details and reach out with your personal invitation.",
        image_url="Submit Another Inquiry",
        sort_order=4,
    )

    db.refresh(club)
    _seed_club_translations(db, club)

def seed_cms_pages():
    """Seed the Trips website's CMS content from today's hardcoded copy, so
    wiring the frontend to the CMS API causes no visual regression."""
    db = SessionLocal()
    try:
        home = _get_or_create_page(db, "home", "Trips Homepage")
        if _seed_section_if_missing(
            db, home, "hero",
            title="EXPLORE THE CLASSICS AND THE NEWEST IN ARCHITECTURE FROM ALL OVER THE WORLD.",
            sort_order=0,
        ):
            print("Seeded Trips homepage CMS hero section.")

        _seed_section_if_missing(
            db, home, "map_marquee_top",
            title="DARE TO LIVE A DIFFERENT EXPERIENCE · YOU SEE THE WORLD DIFFERENTLY · ARCHITECTURE IS TO BE EXPERIENCED · EXPLORE THE WORLD'S ARCHITECTURE",
            sort_order=1,
        )
        _seed_section_if_missing(
            db, home, "map_marquee_bottom",
            title="· TRIPS DESIGNED BY ARCHITECTS FOR ARCHITECTS · THE WORLD IS NOT JUST TO BE VISITED; IT IS TO BE UNDERSTOOD, LIVED, AND ENVISIONED ·",
            sort_order=2,
        )
        _seed_section_if_missing(
            db, home, "scheduled_packages",
            title="Scheduled Open Travel Packages",
            subtitle="The best architectural destinations worldwide",
            body="PLAN YOUR YEAR OF ARCHITECTURE TOURS · BOOK YOUR SPOT NOW · START DISCOVERING · PLAN YOUR YEAR OF ARCHITECTURE TOURS · BOOK YOUR SPOT NOW ·",
            sort_order=3,
        )
        _seed_section_if_missing(
            db, home, "proposed_trips",
            title="Proposed Architecture Trips",
            subtitle="Curated itineraries we're planning next",
            body="Your perspective is unique. Our tours are too · Travel with those who share your passion for lines, shapes, and spaces · Exclusive itineraries and technical access to the world's architectural masterpieces.",
            sort_order=4,
        )
        proposed_trips_section = _get_or_create_section(db, home, "proposed_trips")
        _seed_item_rows_if_empty(db, proposed_trips_section, [
            {"title": "Link 1"}, {"title": "Link 2"}, {"title": "Link 3"}, {"title": "Link 4"},
        ])
        _seed_build_your_trip(db, home)
        _seed_customize_your_trip(db, home)
        _seed_faq_section(db, home)

        trips = _get_or_create_page(db, "trips", "Trips Page")
        _seed_section_if_missing(
            db, trips, "map_labels",
            title="Filter / Zoom:",
            subtitle="Schedule Trip",
            body=json.dumps({
                "all": "All",
                "scheduleTrip": "Schedule Trip",
                "finish": "Finish",
                "otherTrips": "Other Trips",
                "customizeBook": "Customize & Book",
                "reset": "Reset Map"
            }),
            sort_order=0,
        )
        map_labels_sec = _get_or_create_section(db, trips, "map_labels")
        if not getattr(map_labels_sec, "media_json", None):
            map_labels_sec.media_json = json.dumps({
                "scheduleTrip": "#f05d3b",
                "finish": "#737373",
                "otherTrips": "#2563eb",
                "customizeBook": "#059669"
            })
            db.commit()

        _seed_section_if_missing(
            db, trips, "map_marquee_top",
            title="DARE TO LIVE A DIFFERENT EXPERIENCE · YOU SEE THE WORLD DIFFERENTLY · ARCHITECTURE IS TO BE EXPERIENCED · EXPLORE THE WORLD'S ARCHITECTURE",
            sort_order=1,
        )
        _seed_section_if_missing(
            db, trips, "map_marquee_bottom",
            title="· TRIPS DESIGNED BY ARCHITECTS FOR ARCHITECTS · THE WORLD IS NOT JUST TO BE VISITED; IT IS TO BE UNDERSTOOD, LIVED, AND ENVISIONED ·",
            sort_order=2,
        )

        header = _get_or_create_page(db, "global-header", "Global Header")
        if _seed_section_if_missing(
            db, header, "marquee",
            title="ARTCHITECTURAL TRIPS · CURATED BY ARCHITECTS · ARCHITECTURAL, URBANISM AND DESING FOCUS · TRAVEL : LIVE THE ARCHITECTURE · TRAVEL AGENCY EXPERT IN ARTCHITECTURAL TRIPS",
            sort_order=0,
        ):
            print("Seeded Trips global header marquee section.")

        footer = _get_or_create_page(db, "global-footer", "Global Footer")
        if _seed_section_if_missing(db, footer, "copyright", title="© Artchitectours, All rights reserved", sort_order=0):
            print("Seeded Trips global footer copyright section.")

        services = _get_or_create_page(db, "services", "Services Page")
        if _seed_section_if_missing(
            db, services, "hero",
            subtitle="Travel Services",
            title="Design your\nJourney",
            body="Artchitectours provides a wide range of services related to architecture tourism — always focused on customer satisfaction, whether we're organizing a tour, a trip, an event or a publication.",
            sort_order=0,
        ):
            print("Seeded Trips services hero section.")
        _seed_section_if_missing(
            db, services, "group-trips",
            title="Group Trips",
            body="Educational trips for students, run in collaboration with prestigious architecture universities worldwide — routes designed to be formative and fun, at a lower cost than our professional trips, with programs that qualify for university credits.",
            sort_order=1,
            items=[
                "Agreements with universities for travel programs valid as academic credits",
                "Planned side by side with the group's own teacher for a perfect itinerary",
                "Youth hostels or pensions used where possible, and coach travel over flights on long routes, to keep costs down",
                "Free to follow our proposed route or set your own, under our advice",
            ],
        )
        _seed_section_if_missing(
            db, services, "custom-itineraries",
            title="Custom Itineraries",
            body="Exclusive trips on a single theme — oenology, painting, sculpture, urban art, graffiti, blues and jazz, classical music — in the world's most relevant destination for that theme, without losing sight of the architecture, art and design in every city visited.",
            sort_order=2,
            items=[
                "Themes include oenology, painting, sculpture, urban art, graffiti, blues and jazz, and classical music",
                "Meetings with renowned professionals, artists and specialists — visiting their wineries, workshops and offices",
                "Join a scheduled departure or arrange your own route to suit you",
                "Local experts reserve tickets to museums and current events and handle the full itinerary",
            ],
        )
        _seed_section_if_missing(
            db, services, "corporate",
            title="Corporate Journeys",
            body="Travel and guided tours designed for professionals, in collaboration with architects' associations and private companies — configured as seminars-workshops for professional training, and as part of a company's own marketing and client-relations strategy.",
            sort_order=3,
            items=[
                "Tailor-made itineraries for architects' associations and private companies",
                "Seminars and workshops that update professionals' work systems, with meetings between experts",
                "Strengthens client relationships — a shared trip is part of a company's marketing strategy",
                "Built for groups from different fields starting to work together on a shared project",
            ],
        )
        _seed_section_if_missing(
            db, services, "what_we_handle",
            subtitle="What we handle",
            title="End‑to‑end, so you can focus on the architecture",
            sort_order=4,
            items=[
                "Itinerary advice tailored to the purpose of your trip or guided tour",
                "Room reservations and organization of presentations and seminars",
                "Contacts at destination with renowned architects and designers",
                "Research and documentation of the sites and cities to visit",
                "Full logistics management — transportation, accommodation, support, visas and more",
                "Ticket purchasing for museums and exhibitions",
            ],
        )

        about = _get_or_create_page(db, "about", "About Page")
        _seed_section_if_missing(
            db, about, "hero",
            subtitle="About us / Since 2005",
            title="Curated by\nArchitects",
            body="Trips, experiences, and places. All in one service.",
            sort_order=-1,
        )
        _seed_section_if_missing(
            db, about, "mission",
            title="Your travel & event partner around the world",
            body="\n\n".join([
                "Artchitectours is the world's reference travel, tours and events agency related to architecture and urban planning worldwide. We began in 2005 doing guided visits with architects in Barcelona, and since then our vocation has been to expand ourselves, covering new countries and cities all over the world.",
                "Our team, formed by local collaborator architects around the world, works to spread architecture, urbanism and design through their passion and knowledge. Our headquarters are in Barcelona, where our architects' team designs and prepares your tailor-made journey or event.",
                "We work with architecture firms, colleges and universities, and tourism and event agencies worldwide — building thematic trips around architecture, art and design.",
                "Every itinerary is designed and vetted by a practicing architect, not a generic tour operator — from the first site visit to the final published program, the goal is always the same: get closer to the buildings, the people who made them, and the cities that grew around them.",
                "Today that means a standing network of local collaborators on the ground across Europe, the Americas and beyond, so every trip we run — however far from Barcelona — still opens the doors a purely commercial tour never could.",
            ]),
            sort_order=0,
        )
        _seed_section_if_missing(
            db, about, "logo_marquee",
            subtitle="Trusted by architecture schools, firms and institutions worldwide",
            title=" · ".join(["COAC · Catalonia", "CTAV · Valencia", "ETSAB Barcelona", "UPC", "UIC Barcelona", "Mackenzie University", "American Institute of Architects", "Mies van der Rohe Foundation", "Boscolo Travel Inside", "American Express"]),
            sort_order=1,
        )
        _seed_section_if_missing(db, about, "network", title="Local architects, everywhere you land", sort_order=2)
        network_section = _get_or_create_section(db, about, "network")
        _seed_item_rows_if_empty(db, network_section, [
            {"title": "Brazil"}, {"title": "Morocco"}, {"title": "Japan"}, {"title": "Portugal"},
        ])
        network_links_section = _get_or_create_section(
            db, about, "network_links",
            subtitle="We also run dedicated local-language sites — each link below opens a separate Artchitectours website",
        )
        _seed_item_rows_if_empty(db, network_links_section, [
            {"title": "English", "link_url": "https://www.artchitectours.com/"},
            {"title": "Spain", "link_url": "https://artchitectours.es"},
            {"title": "France", "link_url": "https://artchitectours.fr"},
            {"title": "Catalonia", "link_url": "https://artchitectours.cat"},
            {"title": "Brazil", "link_url": "https://artchitectours.com.br"},
        ])
        _seed_section_if_missing(
            db, about, "csr_intro",
            title="Corporate Social Responsibility",
            subtitle="Our commitment",
            body="At Artchitectours, we recognize the profound impact of travel and architecture on local communities and the environment. Our commitment to CSR reflects our dedication to ethical and sustainable practices.",
            sort_order=3,
        )
        _seed_section_if_missing(
            db, about, "csr_unicef",
            title="UNICEF · Pymes Amigas",
            subtitle="Partner since 2021",
            sort_order=3,
        )
        unicef_images_section = _get_or_create_section(db, about, "csr_unicef_images", sort_order=3)
        _seed_item_rows_if_empty(db, unicef_images_section, [
            {"title": "Image 1"}, {"title": "Image 2"}, {"title": "Image 3"}, {"title": "Image 4"},
        ])
        unicef_stats_section = _get_or_create_section(db, about, "csr_unicef_stats", sort_order=3)
        _seed_item_rows_if_empty(db, unicef_stats_section, [
            {"title": "28.5M", "body": "Children reached since 2005"},
            {"title": "13", "body": "African countries, with a focus on children with disabilities"},
        ])
        _seed_section_if_missing(
            db, about, "csr_co2",
            title="CO₂ Footprint",
            subtitle="Carbon offsetting",
            body="Our commitment to the environment is a priority that guides all our actions. Through our partnership with Sustainable Travel International (STI) — an organization that has connected travelers and businesses with verified carbon-offset projects since 2002 — we offset 100% of the CO₂ emissions generated by our trips, investing in audited international projects that protect vulnerable ecosystems and promote renewable energy.\n\nBeyond offsetting, we choose hotels, restaurants and transport providers with responsible practices, favor walkable itineraries and paperless documentation, and build in visits to buildings certified LEED or BREEAM — exploring green architecture and urban regeneration first-hand in cities like Copenhagen, Vienna and Medellín.",
            sort_order=3,
        )
        co2_images_section = _get_or_create_section(db, about, "csr_co2_images", sort_order=3)
        _seed_item_rows_if_empty(db, co2_images_section, [{"title": f"Image {i}"} for i in range(1, 10)])
        co2_table_section = _get_or_create_section(db, about, "csr_co2_table", sort_order=3)
        _seed_item_rows_if_empty(db, co2_table_section, [
            {"title": "Finland · Alvar Aalto", "subtitle": "8", "body": "15.625 t"},
            {"title": "Barcelona · Legacy Architecture", "subtitle": "7", "body": "26.25 t"},
            {"title": "Japan", "subtitle": "15", "body": "580 t"},
        ])
        _seed_section_if_missing(
            db, about, "csr_principles",
            sort_order=4,
            items=None,
        )
        csr_principles_section = db.query(CmsSection).filter(CmsSection.page_id == about.id, CmsSection.section_key == "csr_principles").first()
        if csr_principles_section and db.query(CmsSectionItem).filter(CmsSectionItem.section_id == csr_principles_section.id).count() == 0:
            for i, (title, body) in enumerate([
                ("Sustainable travel", "We prioritize eco-friendly travel options and support local businesses to minimize our carbon footprint."),
                ("Community connection", "Our tours are designed to respect local cultures and foster genuine engagement with the communities we visit."),
                ("Education & awareness", "We raise awareness about architectural conservation and sustainable design through our travel programs."),
                ("Local partnerships", "A portion of our profits is allocated to local organizations focused on conservation, education and community development."),
                ("Employee development", "We invest in training our own team, so socially responsible practice runs through every trip we design."),
            ]):
                db.add(CmsSectionItem(section_id=csr_principles_section.id, title=title, body=body, sort_order=i))
            db.commit()

        contact = _get_or_create_page(db, "contact", "Contact Page")
        _seed_section_if_missing(
            db, contact, "hero",
            title="Say hello.\nStart planning.",
            sort_order=-1,
        )
        _seed_section_if_missing(
            db, contact, "info",
            title="Tell us about your trip",
            body="Do you want to receive information about one of our services or destinations? Contact us!",
            subtitle="\n".join([
                "Email · info@artchitectours.com",
                "Skype · Artchitectourstravel",
                "Spain · +34 935 196 690",
                "U.S. · +1 646 741 2375",
                "U.K. · +44 203 318 2153",
                "France · +33 184 886 993",
                "Mexico · +52 554 161 4970",
                "Brazil · +55 113 958 8474",
                "Headquarters · Barcelona · ES",
                "Mon–Fri · 9:30am–6pm CET",
                "Response within 24/48 hours, Mon–Fri.",
            ]),
            sort_order=0,
        )
        social_section = None
        if _seed_section_if_missing(db, contact, "social", sort_order=1):
            social_section = db.query(CmsSection).filter(CmsSection.page_id == contact.id, CmsSection.section_key == "social").first()
        if social_section:
            for i, (label, href) in enumerate([
                ("Facebook", "https://www.facebook.com/artchitectourstravel"),
                ("Google Reviews", "https://www.google.com/maps/search/?api=1&query=Artchitectours"),
                ("Instagram", "https://www.instagram.com/artchitectours/"),
                ("Youtube", "https://www.youtube.com/user/artchitectoursEsp"),
                ("Email", "mailto:info@artchitectours.com"),
                ("TripAdvisor", "https://www.tripadvisor.es/Attraction_Review-g187497-d3916526-Reviews-Artchitectours-Barcelona_Catalonia.html"),
            ]):
                db.add(CmsSectionItem(section_id=social_section.id, title=label, link_url=href, sort_order=i))
            db.commit()

        worldwide_section = None
        if _seed_section_if_missing(db, contact, "worldwide", subtitle="Also on the ground in Brazil", title="Local sites, everywhere we go", sort_order=2):
            worldwide_section = db.query(CmsSection).filter(CmsSection.page_id == contact.id, CmsSection.section_key == "worldwide").first()
        if worldwide_section:
            for i, (label, href) in enumerate([
                ("Spain", "https://viajesarquitectura.com"),
                ("France", "https://voyagesarchitecture.fr"),
                ("Catalonia", "https://artchitectours.cat"),
                ("Brazil", "https://artchitectours.com.br"),
            ]):
                db.add(CmsSectionItem(section_id=worldwide_section.id, title=label, link_url=href, sort_order=i))
            db.commit()

        _seed_section_if_missing(
            db, contact, "passport",
            title="Artchitectours Passport",
            body="Artchitectours wants to reward your loyalty — thank you for trusting us. Every trip or guided tour booked earns you a visa in your digital passport (delivered as a PDF); collect them to unlock better discounts on what comes next.",
            sort_order=3,
        )
        passport_trips_section = None
        if _seed_section_if_missing(db, contact, "passport_trips", sort_order=4):
            passport_trips_section = db.query(CmsSection).filter(CmsSection.page_id == contact.id, CmsSection.section_key == "passport_trips").first()
        if passport_trips_section:
            for i, (tier, discount) in enumerate([
                ("From 2 trips", "5% off"), ("From 3–4 trips", "10% off"), ("From 5–6 trips", "15% off"), ("From 7–8 trips", "20% off"),
            ]):
                db.add(CmsSectionItem(section_id=passport_trips_section.id, title=tier, body=discount, sort_order=i))
            db.commit()
        passport_visits_section = None
        if _seed_section_if_missing(db, contact, "passport_visits", sort_order=5):
            passport_visits_section = db.query(CmsSection).filter(CmsSection.page_id == contact.id, CmsSection.section_key == "passport_visits").first()
        if passport_visits_section:
            for i, (tier, discount) in enumerate([
                ("From 2 visits", "10% off"), ("From 3–4 visits", "20% off"), ("From 5–6 visits", "25% off"), ("From 7–8 visits", "Free tour"),
            ]):
                db.add(CmsSectionItem(section_id=passport_visits_section.id, title=tier, body=discount, sort_order=i))
            db.commit()

        _seed_section_if_missing(
            db, contact, "newsletter",
            title="Newsletter Subscription",
            subtitle="Subscribe to our Newsletter to receive our last news and updates",
            sort_order=6,
        )

        _seed_form_if_missing(db, "contact", "Contact Form", [
            ("firstName", "First name", "text", True, None),
            ("lastName", "Last name", "text", True, None),
            ("email", "Email", "email", True, None),
            ("phone", "Phone", "tel", False, None),
            ("destination", "Destination", "text", False, None),
            ("groupSize", "Group size", "number", False, None),
            ("inquiryType", "Inquiry type", "select", False, ["Tours", "Conferences", "Trips", "Events", "Presentations / Workshops", "Collaboration", "Other"]),
            ("message", "Message", "textarea", False, None),
            ("language", "Language", "select", False, ["English", "French", "Spanish", "Portuguese"]),
            ("subscribeNewsletter", "Subscribe to newsletter", "checkbox", False, None),
        ])

        _seed_form_if_missing(db, "newsletter", "Newsletter Form", [
            ("firstName", "First name", "text", True, None),
            ("lastName", "Last name", "text", True, None),
            ("email", "Email", "email", True, None),
            ("phone", "Phone", "tel", False, None),
            ("destination", "Destination", "text", True, None),
            ("groupSize", "Group size", "number", True, None),
            ("inquiryType", "Inquiry type", "select", True, ["Newsletter Subscription", "Tour Package", "Tailor Made Tour", "Architecture Workshop", "Architecture Talk", "Other"]),
            ("message", "Message", "textarea", False, None),
            ("subscribeNewsletter", "Subscribe to newsletter", "select", True, ["true::Yes, subscribe me", "false::No"]),
            ("language", "Preferred language", "select", True, ["English", "Spanish", "French", "Portuguese"]),
        ])
    finally:
        db.close()


def seed_db():
    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.email == ADMIN_EMAIL).first()
        if existing:
            print(f"We Travel admin user already exists: {ADMIN_EMAIL}")
            return
        password, generated = seed_admin_password()
        admin = User(
            email=ADMIN_EMAIL,
            hashed_password=hash_password(password),
            full_name="Admin",
            role=UserRole.ADMIN,
            is_active=True,
        )
        db.add(admin)
        db.commit()
        print(f"Seeded Master User: {ADMIN_EMAIL}")
        if generated:
            print(
                "SEED_ADMIN_PASSWORD is not set; generated password for "
                f"{ADMIN_EMAIL}: {password}  (shown once; change it after logging in)"
            )
    finally:
        db.close()


def seed_sample_payment_links():
    """Seed sample payment links (pending, paid, expired) idempotently for testing."""
    from .app.models import PaymentLink
    from datetime import datetime, timedelta, timezone
    db = SessionLocal()
    try:
        existing = db.query(PaymentLink).filter(PaymentLink.token == "sample-payment-link-demo").first()
        if not existing:
            now = datetime.now(timezone.utc)
            sample_links = [
                PaymentLink(
                    id="sample-link-active-001",
                    token="sample-payment-link-demo",
                    client_name="Claudia Vance",
                    client_email="claudia@example.com",
                    client_phone="+34 612 345 678",
                    tour_reference="BCN-GAUDI-2026",
                    description="Private Architectural Tour of Barcelona Modernism (2 Guests)",
                    amount=350.0,
                    currency="EUR",
                    status="pending",
                    expires_at=now + timedelta(days=7),
                    created_by="system",
                ),
                PaymentLink(
                    id="sample-link-paid-002",
                    token="sample-payment-link-paid",
                    client_name="Marcus Aurelius",
                    client_email="marcus@example.com",
                    tour_reference="ROM-CLASSIC-2026",
                    description="Roman Classical Architecture & Forum Guided Tour",
                    amount=520.0,
                    currency="EUR",
                    status="paid",
                    expires_at=now + timedelta(days=5),
                    paid_at=now - timedelta(hours=2),
                    payment_method="card",
                    provider_ref="pi_3N4DemoStripePaidRef123",
                    created_by="system",
                ),
                PaymentLink(
                    id="sample-link-expired-003",
                    token="sample-payment-link-expired",
                    client_name="Elena Rostova",
                    client_email="elena@example.com",
                    tour_reference="VEN-BIENNALE-2026",
                    description="Venice Biennale Architecture Preview Pass",
                    amount=280.0,
                    currency="EUR",
                    status="expired",
                    expires_at=now - timedelta(days=1),
                    created_by="system",
                ),
            ]
            for pl in sample_links:
                db.add(pl)
            db.commit()
            print("Seeded sample payment links (pending, paid, expired).")
    except Exception as e:
        db.rollback()
        print(f"[Warning] Failed to seed sample payment links: {e}")
    finally:
        db.close()


def seed_mot_trips():
    """Seed the standalone 'Make Your Own Trip' catalogue (idempotent by slug)."""
    from .app.models import (
        MOTTripConfig, MOTTripStatus, ActivityLevel, MOTTripAddon, AddonPricingType,
        AddonCategory, MOTItineraryDay, MOTHighlight,
    )

    catalogue = [
        {
            "slug": "lyon-and-basel",
            "title": "Lyon & Basel — Le Corbusier and the Rhine",
            "destination": "Lyon, La Tourette & Basel",
            "country": "France / Switzerland",
            "summary": "Five days between the Rhône and the Rhine: the Couvent Sainte-Marie "
                       "de la Tourette, Vitra Campus, and the museums of Basel.",
            "hero_image": "https://images.unsplash.com/photo-1527668752968-14dc70a27c95?auto=format&fit=crop&w=1600&q=80",
            "gallery_json": json.dumps([
                "https://images.unsplash.com/photo-1527668752968-14dc70a27c95?auto=format&fit=crop&w=1600&q=80",
                "https://images.unsplash.com/photo-1467269204594-9661b134dd2b?auto=format&fit=crop&w=1600&q=80",
            ]),
            "currency": "EUR",
            "status": MOTTripStatus.PUBLISHED,
            "min_days": 5,
            "starting_price": 1850.0,
            "season_months_json": json.dumps(["April", "May", "June", "July", "August", "September", "October"]),
            "start_weekdays_json": json.dumps(["Monday", "Wednesday", "Friday"]),
            "booking_lead_days": 21,
            "min_pax": 2,
            "max_pax": 12,
            "activity_level": ActivityLevel.MEDIUM,
            "city_nights_json": json.dumps([
                {"city": "Basel", "country": "Switzerland", "nights": 2},
                {"city": "La Tourette", "country": "France", "nights": 1},
                {"city": "Lyon", "country": "France", "nights": 2},
            ]),
            "deposit_per_person": 400.0,
            "pre_night_price_per_person": 120.0,
            "booking_conditions_json": json.dumps({"lines": [
                "Deposit per person is due at reservation.",
                "Flights and hotels are paid 100% at reservation.",
                "Final balance is due 30 days before the trip start.",
            ]}),
            "cancellation_terms_json": json.dumps({"policy_lines": [
                "The initial deposit is non-refundable.",
                "Flights are non-refundable.",
                "Hotel refunds follow each hotel's / Booking.com's own conditions.",
                "Other payments are 60% refundable until 30 days before the trip start.",
            ]}),
            "payment_schedule_template_json": json.dumps([
                {"name": "Hotels & flights", "kind": "at_reservation", "offset_days": 0},
                {"name": "Final balance", "kind": "final", "offset_days": 30},
            ]),
            "is_mot_enabled": True,
            "itinerary": [
                (1, "Arrival in Basel", "Settle into Basel's old town; evening walk along the Rhine."),
                (2, "Vitra Campus & Fondation Beyeler", "A full day of Vitra architecture and the Renzo Piano museum."),
                (3, "Couvent Sainte-Marie de la Tourette", "Transfer to Éveux for an overnight stay inside Le Corbusier's monastery."),
                (4, "La Tourette to Lyon", "Morning in the monastery, afternoon arrival in Lyon."),
                (5, "Lyon & departure", "Presqu'île and Confluence before departure."),
            ],
            "highlights": [
                ("A night at La Tourette", "Sleep in a cell of Le Corbusier's Dominican monastery."),
                ("Vitra Campus", "Zaha Hadid, SANAA, Herzog & de Meuron and more on one site."),
                ("Basel museums", "One of Europe's densest concentrations of art and architecture."),
            ],
            "addons": [
                ("Single room supplement", "Private single-occupancy room for the whole trip.", 320.0, AddonPricingType.PER_PERSON, AddonCategory.ROOM_UPGRADE),
                ("Airport transfer (Basel EuroAirport)", "Private car on arrival.", 75.0, AddonPricingType.PER_BOOKING, AddonCategory.TRANSFER),
                ("VIP dinner in Lyon", "Tasting menu at a Presqu'île bouchon.", 140.0, AddonPricingType.PER_PERSON, AddonCategory.DINNER),
                ("Travel insurance", "Trip cancellation & medical cover.", 55.0, AddonPricingType.PER_PERSON, AddonCategory.INSURANCE),
                ("eSIM data pack", "10 GB EU data for the trip.", 15.0, AddonPricingType.PER_PERSON, AddonCategory.ESIM),
            ],
        },
        {
            "slug": "southern-france",
            "title": "Southern France — Marseille to Firminy",
            "destination": "Marseille, Firminy & Ronchamp",
            "country": "France",
            "summary": "The Unité d'Habitation, the Site Le Corbusier at Firminy, and the "
                       "chapel of Notre-Dame du Haut at Ronchamp.",
            "hero_image": "https://images.unsplash.com/photo-1596895111956-bf1cf0599ce5?auto=format&fit=crop&w=1600&q=80",
            "gallery_json": json.dumps([
                "https://images.unsplash.com/photo-1596895111956-bf1cf0599ce5?auto=format&fit=crop&w=1600&q=80",
            ]),
            "currency": "EUR",
            "status": MOTTripStatus.PUBLISHED,
            "min_days": 4,
            "starting_price": 1490.0,
            "season_months_json": json.dumps(["April", "May", "June", "September", "October"]),
            "start_weekdays_json": json.dumps(["Tuesday", "Saturday"]),
            "booking_lead_days": 21,
            "min_pax": 2,
            "max_pax": 14,
            "activity_level": ActivityLevel.LOW,
            "city_nights_json": json.dumps([
                {"city": "Marseille", "country": "France", "nights": 2},
                {"city": "Firminy", "country": "France", "nights": 2},
            ]),
            "deposit_per_person": 350.0,
            "pre_night_price_per_person": 95.0,
            "booking_conditions_json": json.dumps({"lines": [
                "Deposit per person is due at reservation.",
                "Flights and hotels are paid 100% at reservation.",
                "Final balance is due 30 days before the trip start.",
            ]}),
            "cancellation_terms_json": json.dumps({"policy_lines": [
                "The initial deposit is non-refundable.",
                "Flights are non-refundable.",
                "Hotel refunds follow each hotel's / Booking.com's own conditions.",
                "Other payments are 60% refundable until 30 days before the trip start.",
            ]}),
            "payment_schedule_template_json": json.dumps([
                {"name": "Hotels & flights", "kind": "at_reservation", "offset_days": 0},
                {"name": "Final balance", "kind": "final", "offset_days": 30},
            ]),
            "is_mot_enabled": True,
            "itinerary": [
                (1, "Marseille — Unité d'Habitation", "Rooftop, interior street and a studio-type apartment visit."),
                (2, "MuCEM & Le Corbusier's Cité Radieuse", "Rudy Ricciotti's MuCEM and a second Unité day."),
                (3, "To Firminy", "Transfer north to the Site Le Corbusier — the largest Corbusier ensemble in Europe."),
                (4, "Ronchamp & departure", "Notre-Dame du Haut before departure."),
            ],
            "highlights": [
                ("Cité Radieuse rooftop", "The gymnasium, paddling pool and ventilation stacks."),
                ("Site Le Corbusier, Firminy", "Church, cultural centre, stadium and Unité together."),
                ("Notre-Dame du Haut", "The pilgrimage chapel at Ronchamp."),
            ],
            "addons": [
                ("Single room supplement", "Private single-occupancy room for the whole trip.", 260.0, AddonPricingType.PER_PERSON, AddonCategory.ROOM_UPGRADE),
                ("Airport transfer (Marseille MRS)", "Private car on arrival.", 70.0, AddonPricingType.PER_BOOKING, AddonCategory.TRANSFER),
                ("Travel insurance", "Trip cancellation & medical cover.", 50.0, AddonPricingType.PER_PERSON, AddonCategory.INSURANCE),
                ("eSIM data pack", "10 GB EU data for the trip.", 15.0, AddonPricingType.PER_PERSON, AddonCategory.ESIM),
            ],
        },
    ]

    db = SessionLocal()
    try:
        for spec in catalogue:
            if db.query(MOTTripConfig).filter(MOTTripConfig.slug == spec["slug"]).first():
                continue
            itinerary = spec.pop("itinerary", [])
            highlights = spec.pop("highlights", [])
            addons = spec.pop("addons", [])
            cfg = MOTTripConfig(**spec)
            db.add(cfg)
            db.flush()
            for i, (day, title, body) in enumerate(itinerary):
                db.add(MOTItineraryDay(config_id=cfg.id, day_number=day, title=title, body=body))
            for i, (title, desc) in enumerate(highlights):
                db.add(MOTHighlight(config_id=cfg.id, sort_order=i, title=title, description=desc))
            for i, (title, desc, price, unit, cat) in enumerate(addons):
                db.add(MOTTripAddon(
                    config_id=cfg.id, title=title, description=desc, price=price, currency="EUR",
                    pricing_type=unit, category=cat, sort_order=i, is_active=True,
                ))
            print(f"Seeded MOT trip: {spec['slug']}")
        db.commit()
    finally:
        db.close()
