import json

from .app.db_config import SessionLocal
from .app.models import User, UserRole, CmsPage, CmsSection, CmsSectionItem, CmsForm, CmsFormField
from .app.utils.security import hash_password

ADMIN_EMAIL = "admin@artchitectourstravel.com"
ADMIN_PASSWORD = "Admin@123"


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
        db.add(CmsSectionItem(section_id=section.id, sort_order=i, **row))
    db.commit()
    return True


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
            {"title": "Image 1"}, {"title": "Image 2"}, {"title": "Image 3"}, {"title": "Image 4"},
        ])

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
        admin = User(
            email=ADMIN_EMAIL,
            hashed_password=hash_password(ADMIN_PASSWORD),
            full_name="Admin",
            role=UserRole.ADMIN,
            is_active=True,
        )
        db.add(admin)
        db.commit()
        print(f"Seeded We Travel admin user: {ADMIN_EMAIL}")
    finally:
        db.close()
