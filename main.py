import os
import importlib
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.database import init_db, SessionLocal, get_db

auth_service = importlib.import_module("backend.auth-service.app.main")
booking_service = importlib.import_module("backend.booking-service.app.main")
catalogue_service = importlib.import_module("backend.catalogue-service.app.main")
crm_service = importlib.import_module("backend.crm-service.app.main")
operations_service = importlib.import_module("backend.operations-service.app.main")
tours_service = importlib.import_module("backend.tours_service.app.app")
we_travel_service = importlib.import_module("backend.we_travel_service.app.app")
trip_service = importlib.import_module("backend.trip-service.app.main")
brevo_services = importlib.import_module("backend.brevo_services.app.app")


class PrefixRestorerMiddleware:
    """Restores the prefix Starlette strips on mount so the sub-app's own
    hardcoded absolute paths (e.g. "/api/v1/trip/inquiries") still match."""
    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope["path"] = self.prefix + scope["path"]
            if "raw_path" in scope:
                scope["raw_path"] = self.prefix.encode("utf-8") + scope["raw_path"]
        await self.app(scope, receive, send)


class SiteStatsRedirectMiddleware:
    """Redirects/rewrites incoming requests for we-travel site-stats path
    to call the trip-service endpoints internally, keeping URLs intact."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope["path"]
            if path in ("/we-travel/api/v1/site-stats", "/we-travel/api/v1/site-stats/"):
                scope["path"] = "/api/v1/trip/site-stats"
                if "raw_path" in scope:
                    scope["raw_path"] = b"/api/v1/trip/site-stats"
        await self.app(scope, receive, send)


def ensure_postgres_db_exists(db_name: str):
    import psycopg2
    import re
    from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
    
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        m = re.match(r"postgresql(?:\+psycopg2)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", db_url)
        if m:
            user = m.group(1)
            password = m.group(2)
            host = m.group(3)
            port = m.group(4)
        else:
            user = os.getenv("POSTGRES_USER", "postgres")
            password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
            host = os.getenv("POSTGRES_HOST", "localhost")
            port = os.getenv("POSTGRES_PORT", "5432")
    else:
        user = os.getenv("POSTGRES_USER", "postgres")
        password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5432")

    try:
        conn = psycopg2.connect(
            dbname="postgres",
            user=user,
            password=password,
            host=host,
            port=port
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cursor = conn.cursor()
        cursor.execute(f"SELECT 1 FROM pg_catalog.pg_database WHERE datname = '{db_name}';")
        exists = cursor.fetchone()
        if not exists:
            print(f"Database '{db_name}' does not exist. Creating...")
            cursor.execute(f'CREATE DATABASE "{db_name}";')
            print(f"Database '{db_name}' created successfully.")
        else:
            print(f"Database '{db_name}' already exists.")
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"[Warning] Failed to check/create database '{db_name}': {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure central database exists
    db_name = os.getenv("POSTGRES_DB")
    if not db_name:
        db_url = os.getenv("DATABASE_URL")
        if db_url:
            db_name = db_url.split("/")[-1].split("?")[0]
        else:
            db_name = "ATT_DB"
    ensure_postgres_db_exists(db_name)

    # 1. Main Database Initialization
    init_db()
    db = SessionLocal()
    try:
        auth_service.seed_initial_data(db)
        catalogue_service.seed_initial_data(db)
    finally:
        db.close()

    # 2. Tours Service Initialization & Seeding
    try:
        from backend.tours_service.app.db_config import Base as ToursBase, engine as tours_engine
        from sqlalchemy import text as tours_text
        from backend.we_travel_service.app.startup_migrations import per_statement
        # per_statement: every statement commits on its own, so one failure
        # can't roll back the others (audit 30/11); failures are logged.
        try:
            with per_statement(tours_engine, "tours startup migration") as conn:
                for tours_tbl in ("testimonials", "event_offers", "event_categories", "event_process_steps"):
                    conn.execute(tours_text(f"ALTER TABLE tours.{tours_tbl} ADD COLUMN IF NOT EXISTS language VARCHAR(10) NOT NULL DEFAULT 'ENG'"))
                conn.execute(tours_text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS brevo_contact_id VARCHAR(64)"))
                # Inquiry model columns that older databases lack (GET /tours/api/inquiries 500'd without them).
                conn.execute(tours_text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE"))
                conn.execute(tours_text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS assigned_user_id VARCHAR(64)"))
                conn.execute(tours_text("ALTER TABLE tours.cms_sections ADD COLUMN IF NOT EXISTS media_json TEXT"))
                conn.execute(tours_text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS is_bookable BOOLEAN DEFAULT TRUE"))
                conn.execute(tours_text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS vat_rate DOUBLE PRECISION DEFAULT 0.0"))
                conn.execute(tours_text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS base_price_4h DOUBLE PRECISION DEFAULT 350.0"))
                conn.execute(tours_text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS base_price_8h DOUBLE PRECISION DEFAULT 700.0"))
        except Exception as migration_error:
            print(f"[Warning] Migration for tours.*.language failed: {migration_error}")
        # cf261126 contact-data: tours inquiries keep the visitor's language and
        # structured extra data (phone, country, newsletter, custom form fields).
        try:
            with per_statement(tours_engine, "tours startup migration (contact-data)") as conn:
                conn.execute(tours_text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS language VARCHAR(30)"))
                conn.execute(tours_text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS extra_fields TEXT"))
        except Exception as migration_error:
            print(f"[Warning] Migration for tours.inquiries (contact-data) failed: {migration_error}")
        ToursBase.metadata.create_all(bind=tours_engine)
        print("Tours database tables initialized.")
    except Exception as e:
        print(f"[Warning] Failed to initialize tours database tables: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal
        from backend.tours_service.app.models import Destination
        try:
            from backend.tours_service.app.seed import run as run_tours_seed
            tours_db = ToursSessionLocal()
            try:
                if tours_db.query(Destination).count() == 0:
                    print("Seeding tours database...")
                    run_tours_seed()
                else:
                    print("Tours database already seeded. Skipping.")
            finally:
                tours_db.close()
        except ModuleNotFoundError:
            pass
    except Exception as e:
        print(f"[Warning] Failed to seed tours database: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal2
        from backend.tours_service.app.models import CmsPage as ToursCmsPage, CmsSection as ToursCmsSection
        tours_db = ToursSessionLocal2()
        try:
            page = tours_db.query(ToursCmsPage).filter(ToursCmsPage.slug == "home").first()
            if not page:
                page = ToursCmsPage(slug="home", title="Tours Homepage")
                tours_db.add(page)
                tours_db.commit()
                tours_db.refresh(page)
            hero = tours_db.query(ToursCmsSection).filter(ToursCmsSection.page_id == page.id, ToursCmsSection.section_key == "hero").first()
            if not hero:
                tours_db.add(ToursCmsSection(
                    page_id=page.id,
                    section_key="hero",
                    title="Discover\nCities Through\nArchitecture",
                    subtitle="Private architecture tours, events, talks and workshops led by local architects",
                    sort_order=0,
                ))
                tours_db.commit()
                print("Seeded Tours homepage CMS hero section.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed tours CMS pages: {e}")

    try:
        import json as _json
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal3
        from backend.tours_service.app.models import CmsForm as ToursCmsForm, CmsFormField as ToursCmsFormField
        tours_db = ToursSessionLocal3()
        try:
            form = tours_db.query(ToursCmsForm).filter(ToursCmsForm.form_key == "contact").first()
            if not form:
                form = ToursCmsForm(form_key="contact", title="Contact Form")
                tours_db.add(form)
                tours_db.commit()
                tours_db.refresh(form)
            if tours_db.query(ToursCmsFormField).filter(ToursCmsFormField.form_id == form.id).count() == 0:
                contact_fields = [
                    ("firstName", "First name", "text", True, None),
                    ("lastName", "Last name", "text", True, None),
                    ("email", "Email", "email", True, None),
                    ("phone", "Phone", "tel", False, None),
                    ("destination", "Destination", "text", True, None),
                    ("groupSize", "Group size", "number", True, None),
                    ("inquiryType", "Inquiry type", "select", False, ["Tours", "Conferences", "Trips", "Events", "Presentations and workshops", "Collaboration", "Other"]),
                    ("message", "Message", "textarea", False, None),
                    ("subscribeNewsletter", "Newsletter", "select", True, ["true::Yes, I want to subscribe", "false::No"]),
                    ("language", "Language", "select", True, ["English", "Spanish", "French", "Portuguese", "Other"]),
                ]
                for i, (name, label, field_type, required, options) in enumerate(contact_fields):
                    tours_db.add(ToursCmsFormField(
                        form_id=form.id,
                        name=name,
                        label=label,
                        field_type=field_type,
                        required=required,
                        options_json=_json.dumps(options) if options else None,
                        sort_order=i,
                    ))
                tours_db.commit()
                print("Seeded Tours contact form fields.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed tours CMS forms: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal4
        from backend.tours_service.app.models import CmsPage as ToursCmsPage2, CmsSection as ToursCmsSection2, CmsSectionItem as ToursCmsSectionItem2
        tours_db = ToursSessionLocal4()
        try:
            footer_page = tours_db.query(ToursCmsPage2).filter(ToursCmsPage2.slug == "global-footer").first()
            if not footer_page:
                footer_page = ToursCmsPage2(slug="global-footer", title="Global Footer")
                tours_db.add(footer_page)
                tours_db.commit()
                tours_db.refresh(footer_page)
            if not tours_db.query(ToursCmsSection2).filter(ToursCmsSection2.page_id == footer_page.id, ToursCmsSection2.section_key == "copyright").first():
                tours_db.add(ToursCmsSection2(page_id=footer_page.id, section_key="copyright", sort_order=0))
                tours_db.commit()
                print("Seeded Tours global footer section (blank — falls back to dynamic year + i18n text).")

            contact_page = tours_db.query(ToursCmsPage2).filter(ToursCmsPage2.slug == "contact").first()
            if not contact_page:
                contact_page = ToursCmsPage2(slug="contact", title="Contact Page")
                tours_db.add(contact_page)
                tours_db.commit()
                tours_db.refresh(contact_page)

            if not tours_db.query(ToursCmsSection2).filter(ToursCmsSection2.page_id == contact_page.id, ToursCmsSection2.section_key == "exclusive_box").first():
                tours_db.add(ToursCmsSection2(
                    page_id=contact_page.id,
                    section_key="exclusive_box",
                    title="EXCLUSIVE AND PRIVATE ARCHITECTURE TOURS",
                    body="\n\n".join([
                        "Our tours with architects are private and customized for each client. We do not offer programmed tours.",
                        "The proposed itineraries are ideas for routes in each city; we will personalize everything according to your preferences and interests.",
                        "We kindly ask for advance notice, as we're unable to accommodate last-minute requests. This allows us to plan carefully and deliver the best possible experience.",
                        "Contact us to request a quote for your individual tour or for your group.",
                    ]),
                    sort_order=0,
                ))
                tours_db.commit()
                print("Seeded Tours contact page exclusive_box section.")

            contact_info_section = tours_db.query(ToursCmsSection2).filter(ToursCmsSection2.page_id == contact_page.id, ToursCmsSection2.section_key == "contact_info").first()
            if not contact_info_section:
                contact_info_section = ToursCmsSection2(
                    page_id=contact_page.id,
                    section_key="contact_info",
                    title="info@artchitectours.com",
                    subtitle="Artchitectourstravel",
                    body="Mon–Fri, 9:30am–6pm CET",
                    sort_order=1,
                )
                tours_db.add(contact_info_section)
                tours_db.commit()
                tours_db.refresh(contact_info_section)
                for i, (label, href, display) in enumerate([
                    ("Spain", "tel:+34935196690", "+34 935 196 690"),
                    ("U.S.", "tel:+16467412375", "+1 646 741 23 75"),
                    ("U.K.", "tel:+442033182153", "+44 20 33 18 21 53"),
                    ("France", "tel:+33184886993", "+33 184 886 993"),
                    ("Brazil", "tel:+55113958474", "+55 113 958 8474"),
                    ("Mexico", "tel:+525541614970", "+52 554 161 4970"),
                ]):
                    tours_db.add(ToursCmsSectionItem2(section_id=contact_info_section.id, title=label, link_url=href, body=display, sort_order=i))
                tours_db.commit()
                print("Seeded Tours contact page contact_info section.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed tours CMS contact page: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal5
        from backend.tours_service.app.models import CmsPage as ToursCmsPage3, CmsSection as ToursCmsSection3, CmsSectionItem as ToursCmsSectionItem3
        tours_db = ToursSessionLocal5()
        try:
            csr_page = tours_db.query(ToursCmsPage3).filter(ToursCmsPage3.slug == "csr").first()
            if not csr_page:
                csr_page = ToursCmsPage3(slug="csr", title="CSR Page")
                tours_db.add(csr_page)
                tours_db.commit()
                tours_db.refresh(csr_page)

            if not tours_db.query(ToursCmsSection3).filter(ToursCmsSection3.page_id == csr_page.id, ToursCmsSection3.section_key == "intro").first():
                tours_db.add(ToursCmsSection3(
                    page_id=csr_page.id,
                    section_key="intro",
                    title="Corporate Social Responsibility",
                    body="At Artchitectours, we recognize the profound impact of travel and architecture on local communities and the environment. Our commitment to CSR reflects our dedication to ethical and sustainable practices.",
                    sort_order=0,
                ))
                tours_db.commit()
                print("Seeded Tours CSR intro section.")

            principles_section = tours_db.query(ToursCmsSection3).filter(ToursCmsSection3.page_id == csr_page.id, ToursCmsSection3.section_key == "principles").first()
            if not principles_section:
                principles_section = ToursCmsSection3(page_id=csr_page.id, section_key="principles", sort_order=1)
                tours_db.add(principles_section)
                tours_db.commit()
                tours_db.refresh(principles_section)
                for i, (title, body) in enumerate([
                    ("Sustainable Travel", "We prioritize eco-friendly travel options and support local businesses to minimize our carbon footprint."),
                    ("Community Connection", "Our tours are designed to respect local cultures and foster genuine engagement with the communities we visit."),
                    ("Education & Awareness", "We raise awareness about architectural conservation and sustainable design through our travel programs."),
                    ("Local Partnerships", "A portion of our profits is allocated to local organizations focused on conservation, education and community development."),
                    ("Employee Development", "We invest in training our own team, so socially responsible practice runs through every trip we design."),
                ]):
                    tours_db.add(ToursCmsSectionItem3(section_id=principles_section.id, title=title, body=body, sort_order=i))
                tours_db.commit()
                print("Seeded Tours CSR principles section.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed tours CMS CSR page: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal6
        from backend.tours_service.app.models import CmsPage as ToursCmsPage4, CmsSection as ToursCmsSection4, CmsSectionItem as ToursCmsSectionItem4
        tours_db = ToursSessionLocal6()
        try:
            events_page = tours_db.query(ToursCmsPage4).filter(ToursCmsPage4.slug == "events").first()
            if not events_page:
                events_page = ToursCmsPage4(slug="events", title="Events Page")
                tours_db.add(events_page)
                tours_db.commit()
                tours_db.refresh(events_page)

            if not tours_db.query(ToursCmsSection4).filter(ToursCmsSection4.page_id == events_page.id, ToursCmsSection4.section_key == "intro").first():
                tours_db.add(ToursCmsSection4(
                    page_id=events_page.id,
                    section_key="intro",
                    body="\n\n".join([
                        "At Artchitectours, we organise professional events for the architecture and construction industry, including congresses, conventions, trade fairs, seminars, and presentations tailored to our clients' needs.",
                        "We provide end-to-end event management, taking care of every detail—from sourcing the most suitable speakers and developing the programme to arranging venues, accommodation, transportation, gala dinners, hostesses, gifts, and all event logistics and administration—ensuring a seamless experience from start to finish.",
                    ]),
                    sort_order=0,
                ))
                tours_db.commit()
                print("Seeded Tours events intro section.")

            timeline_section = tours_db.query(ToursCmsSection4).filter(ToursCmsSection4.page_id == events_page.id, ToursCmsSection4.section_key == "timeline").first()
            if not timeline_section:
                timeline_section = ToursCmsSection4(page_id=events_page.id, section_key="timeline", sort_order=1)
                tours_db.add(timeline_section)
                tours_db.commit()
                tours_db.refresh(timeline_section)
                timeline_data = [
                    ("Congresses", [
                        "We are an events agency formed by architects, specialized in construction, architecture, urbanism and design.",
                        "Trust in us and in our architects team to design, support, promote, quote, prepare and make possible your recurring architecture congress or conference for your company's members, association, organism, work mates...",
                        "Discuss the previously fixed issues to the best price, in the best location, with the best logistic team possible and in harmony with the architecture events agency focused in your profile, it is possible with an alliance with us.",
                        "From medium and small studios until big international associations have trusted in Artchitectours for their annual congresses organization in Nantes, London, Barcelona, Seville, San Petersburg, Moscow, etc., with guaranteed success.",
                    ]),
                    ("Conventions", [
                        "A successful convention is about more than bringing people together—it requires the right venue, seamless logistics, engaging speakers, and memorable experiences.",
                        "At Artchitectours, we specialise in conventions for the architecture, design, and construction industry. From venues, accommodation, and transportation to catering, speakers, workshops, technical visits, and on-site coordination, we manage every detail so you can focus on your attendees.",
                        "If your company, association, or organisation is planning a convention, get in touch with us. We'll deliver a tailored event with outstanding quality and excellent value.",
                    ]),
                    ("Seminars", [
                        "Bring out the best of your Company Seminar or teaching organism, even if it is your objective, the research and learning, professional actualization or a space to reflect.",
                        "By working together teachers and disciples, the last ones get trained in research or in the practice of any discipline.",
                        "In Artchitectours we help you with your Seminar's organization, taking part of your company's responsibility away. Our experience in events, conventions and architecture seminars will help your company to reach the suitable interaction between specialists and participants, favoring a stronger deepening in the desired field.",
                        "Our contact with specialists from the architectonic, urbanistic and design sector as well as our experience working together can be a good contribution in case of need of a specialist to develop the seminar.",
                    ]),
                    ("Fairs", [
                        "We support the organization of construction, design and architecture fairs with additional and complementary services to your sale stands and buyers.",
                        "We have introduced complementary services in some fairs of the sector, like Feria Construmat, Piscina and Wellness, Smart City Expo... Between them we can find:",
                        "Guided visits in the event host city, mobilize the exhibitors in the city, making their knowledge in architecture, urbanism and design of the city grow. It provides a high added value with exclusive visits with presentations done by experts in infrastructures and buildings with forbidden access.",
                        "Guided Itineraries inside the Fair are a win win formula in which the visitor has easy access to information, making the visitor reach all the corners of the fair. The visitor has also got distinguished access to key expositors depending on the tour's subject, they have access to special offers and discounts. On the other side the expositor assures the visit of potential groups of buyers to their stand, and also to stand out the rivals.",
                        "Organization of competitions related with the Fair. Competitions for students or for professionals from the creation, design, documents and materials, promotion, follow-up, present the awards...",
                        "Event's promotion supporting with the design, the social network, sending Newsletters...",
                        "After work events. It is about forming group and creating synergies for after the Fair, wine tasting, musical dinners, TED talks, group Runnings, etc. Any exhibitor travelling will like to participate in the group activities to discover the city and its residents.",
                    ]),
                ]
                for i, (label, paragraphs) in enumerate(timeline_data):
                    tours_db.add(ToursCmsSectionItem4(section_id=timeline_section.id, title=label, body="\n\n".join(paragraphs), sort_order=i))
                tours_db.commit()
                print("Seeded Tours events timeline section.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed tours CMS events page: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal7
        from backend.tours_service.app.models import CmsPage as ToursCmsPage5, CmsSection as ToursCmsSection5
        tours_db = ToursSessionLocal7()
        try:
            tp_page = tours_db.query(ToursCmsPage5).filter(ToursCmsPage5.slug == "tour-packages").first()
            if not tp_page:
                tp_page = ToursCmsPage5(slug="tour-packages", title="Tour Packages Page")
                tours_db.add(tp_page)
                tours_db.commit()
                tours_db.refresh(tp_page)
            if not tours_db.query(ToursCmsSection5).filter(ToursCmsSection5.page_id == tp_page.id, ToursCmsSection5.section_key == "intro").first():
                tours_db.add(ToursCmsSection5(
                    page_id=tp_page.id,
                    section_key="intro",
                    title="Tour Packages",
                    body="We offer a selection of carefully designed architecture tour itineraries with standard durations of 4 or 8 hours. Each tour can be tailored to your group's size, interests, and schedule, ensuring a personalized experience. For longer stays, our itineraries can also be combined to create multi-day architecture journeys.",
                    sort_order=0,
                ))
                tours_db.commit()
                print("Seeded Tours tour-packages intro section.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed tours CMS tour-packages page: {e}")

    # Client feedback 2/12 (city pages §1.1): shared blocks of every city page —
    # features, what makes our tours different, pros and cons, tips. Only fills
    # missing/empty sections; Admin Portal edits are never overwritten.
    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocalShared
        from backend.tours_service.app.city_shared_blocks import seed_city_shared_blocks
        tours_db = ToursSessionLocalShared()
        try:
            seed_city_shared_blocks(tours_db)
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed city-page shared blocks: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal8
        from backend.tours_service.app.models import CmsPage as ToursCmsPage6, CmsSection as ToursCmsSection6
        tours_db = ToursSessionLocal8()
        try:
            extra_pages = [
                ("about", "About Us Page", ["hero", "explain", "mission", "gallery"]),
                ("tailor-made", "Tailor Made Tours Page", ["section1", "section2", "section3", "section4"]),
                ("workshops", "Workshops Page", ["section1", "section2", "testimonial"]),
                ("talks", "Talks Page", ["section1", "section2", "testimonial1", "testimonial2"]),
                ("tours", "Tours Bento Page", ["hero", "tailor_made", "packages", "workshops", "talks"]),
            ]
            for p_slug, p_title, sec_keys in extra_pages:
                pg = tours_db.query(ToursCmsPage6).filter(ToursCmsPage6.slug == p_slug).first()
                if not pg:
                    pg = ToursCmsPage6(slug=p_slug, title=p_title)
                    tours_db.add(pg)
                    tours_db.commit()
                    tours_db.refresh(pg)
                for idx, skey in enumerate(sec_keys):
                    sec = tours_db.query(ToursCmsSection6).filter(ToursCmsSection6.page_id == pg.id, ToursCmsSection6.section_key == skey).first()
                    if not sec:
                        tours_db.add(ToursCmsSection6(page_id=pg.id, section_key=skey, sort_order=idx))
                tours_db.commit()
            print("Seeded remaining Tours CMS pages (about, tailor-made, workshops, talks, tours).")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to seed remaining tours CMS pages: {e}")

    # 3. We Travel Service Initialization & Seeding
    try:
        # Audit 30/11 B8: warn when TRIPS_SITE_URL / APP_URL are still localhost.
        from backend.we_travel_service.app.config import warn_if_localhost_urls
        warn_if_localhost_urls()
    except Exception as e:
        print(f"[Warning] URL settings check failed: {e}")
    try:
        from backend.we_travel_service.app.db_config import Base as WeTravelBase, engine as wetravel_engine
        from sqlalchemy import text
        from backend.we_travel_service.app.startup_migrations import per_statement
        try:
            with per_statement(wetravel_engine, "we_travel startup migration (destinations/payments)") as conn:
                conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS destination_type VARCHAR DEFAULT 'tours'"))
                conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION"))
                conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION"))
                # Client feedback 23/11 §5.3: blog posts tagged with Tours cities.
                # Only the we_travel sub-app lifespan added it, and that lifespan
                # never runs under this app, so every /cms/posts query 500'd.
                conn.execute(text("ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS cities TEXT"))
                conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS description TEXT"))
                conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS trip_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'EUR'"))
                conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS feedback_data TEXT"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS stripe_payment_intent_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS stripe_checkout_session_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS receipt_url VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS refund_status VARCHAR DEFAULT 'none'"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS refunded_amount DOUBLE PRECISION DEFAULT 0.0"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_name VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS raw_metadata TEXT"))
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS we_travel.payment_links (
                        id VARCHAR PRIMARY KEY,
                        token VARCHAR UNIQUE NOT NULL,
                        client_name VARCHAR NOT NULL,
                        client_email VARCHAR NOT NULL,
                        client_phone VARCHAR,
                        tour_reference VARCHAR,
                        description TEXT,
                        amount DOUBLE PRECISION NOT NULL,
                        currency VARCHAR NOT NULL DEFAULT 'EUR',
                        status VARCHAR NOT NULL DEFAULT 'pending',
                        expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
                        paid_at TIMESTAMP WITH TIME ZONE,
                        payment_method VARCHAR,
                        provider_ref VARCHAR,
                        stripe_payment_intent_id VARCHAR,
                        stripe_checkout_session_id VARCHAR,
                        paypal_order_id VARCHAR,
                        payment_id VARCHAR,
                        created_by VARCHAR,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                    CREATE INDEX IF NOT EXISTS idx_payment_links_token ON we_travel.payment_links(token);
                    CREATE INDEX IF NOT EXISTS idx_payment_links_status ON we_travel.payment_links(status);
                """))
        except Exception as migration_error:
            print(f"[Warning] Migration for destinations/payments failed: {migration_error}")
        WeTravelBase.metadata.create_all(bind=wetravel_engine)
        print("We Travel database tables initialized.")

        # ── Make Your Own Trip (MOT): standalone-entity columns ──────────────
        try:
            from backend.we_travel_service.app.mot_migrations import run_mot_migrations
            run_mot_migrations(wetravel_engine)
        except Exception as _mot_mig_err:
            print(f"[Warning] MOT schema migration failed: {_mot_mig_err}")

        # ── Client feedback 26/11 (Phase 0): preferences, payment ledger,
        # booking due dates, payment-method switches (idempotent) ──────────
        try:
            from backend.we_travel_service.app.feedback_261126_migrations import run_feedback_261126_migrations
            run_feedback_261126_migrations(wetravel_engine)
        except Exception as _fb_mig_err:
            print(f"[Warning] Feedback 26/11 schema migration failed: {_fb_mig_err}")

        # cf261126 users: legacy "manager" role -> "staff", users.invite_pending
        try:
            from backend.we_travel_service.app.users_roles_migrations import run_users_roles_migrations
            run_users_roles_migrations(wetravel_engine)
        except Exception as _users_mig_err:
            print(f"[Warning] cf261126 users migration failed: {_users_mig_err}")

        # cf261126 reports: refunds.created_at + lookup indexes for the reports.
        try:
            from backend.we_travel_service.app.reports_migrations import run_reports_migrations
            run_reports_migrations(wetravel_engine)
        except Exception as _rep_mig_err:
            print(f"[Warning] Reports schema migration failed: {_rep_mig_err}")

        # Form fields 01/12: every public form / payment form field gets its
        # own column (trip, tours and we_travel schemas; idempotent).
        try:
            from backend.we_travel_service.app.form_fields_migrations import run_form_fields_migrations
            run_form_fields_migrations(wetravel_engine)
        except Exception as _ff_mig_err:
            print(f"[Warning] Form fields schema migration failed: {_ff_mig_err}")

        # Migration to add new metadata columns to trips
        try:
            with per_statement(wetravel_engine, "we_travel startup migration (trips/CRM columns)") as conn:
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS customizable BOOLEAN DEFAULT FALSE"))
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS duration VARCHAR"))
                # Set true once the trip's ES/FR versions (we_travel.trip_translations)
                # have been generated; the publish flow refuses to go live without it.
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS translations_ready BOOLEAN DEFAULT FALSE"))

                # Trip ID (display) + waitlist-when-sold-out toggle, set from the
                # Create Trip wizard's Trip Basics step
                conn.execute(text("CREATE SEQUENCE IF NOT EXISTS we_travel.trip_ref_seq"))
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS trip_ref VARCHAR"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_we_travel_trips_trip_ref ON we_travel.trips (trip_ref)"))
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS waitlist_enabled BOOLEAN DEFAULT FALSE"))
                conn.execute(text(
                    "UPDATE we_travel.trips SET trip_ref = 'TRIP ' || LPAD(nextval('we_travel.trip_ref_seq')::text, 6, '0') "
                    "WHERE trip_ref IS NULL"
                ))

                # Manage Trip: bookings/participants enrichment
                conn.execute(text("ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS package_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS source_language VARCHAR(16)"))
                conn.execute(text("ALTER TABLE we_travel.booking_participants ADD COLUMN IF NOT EXISTS email VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.booking_participants ADD COLUMN IF NOT EXISTS phone VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.booking_participants ADD COLUMN IF NOT EXISTS extra_data TEXT"))

                # Trip packages: currency/deposit/installment fields written by the
                # Create Trip wizard's PackageForm but previously dropped on save
                conn.execute(text("ALTER TABLE we_travel.trip_packages ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'USD'"))
                conn.execute(text("ALTER TABLE we_travel.trip_packages ADD COLUMN IF NOT EXISTS deposit_amount DOUBLE PRECISION"))
                conn.execute(text("ALTER TABLE we_travel.trip_packages ADD COLUMN IF NOT EXISTS installment_count INTEGER"))

                # Global/trip-specific discount codes
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS trip_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS validity_type VARCHAR DEFAULT 'always'"))
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS valid_from TIMESTAMPTZ"))
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS valid_before_days_from_trip_start INTEGER"))
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS category VARCHAR DEFAULT 'discount'"))
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS description VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT now()"))
                conn.execute(text("ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS discount_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.cms_sections ADD COLUMN IF NOT EXISTS media_json TEXT"))
                conn.execute(text("ALTER TABLE we_travel.participant_tasks ADD COLUMN IF NOT EXISTS stage VARCHAR(50) DEFAULT 'registration'"))
                # Client feedback 02/11: participant task types (#4) and the
                # reviews carousel fields (#14).
                conn.execute(text("ALTER TABLE we_travel.participant_tasks ADD COLUMN IF NOT EXISTS task_type VARCHAR(30) DEFAULT 'text'"))
                conn.execute(text("ALTER TABLE we_travel.participant_tasks ADD COLUMN IF NOT EXISTS options TEXT"))
                # Platform tests 25/11 #2.1: drag & drop order of participant tasks inside a stage.
                conn.execute(text("ALTER TABLE we_travel.participant_tasks ADD COLUMN IF NOT EXISTS sort_order INTEGER DEFAULT 0"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS author_name VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS location VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS trip_slug VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS photo_url VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS rating INTEGER"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS sort_order INTEGER DEFAULT 0"))
                conn.execute(text("ALTER TABLE we_travel.site_reviews ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE"))
                conn.execute(text("ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS source_language VARCHAR(16)"))
                conn.execute(text("ALTER TABLE we_travel.cms_forms ADD COLUMN IF NOT EXISTS description TEXT"))
                conn.execute(text("ALTER TABLE we_travel.cms_forms ADD COLUMN IF NOT EXISTS button_text VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.cms_forms ADD COLUMN IF NOT EXISTS success_message TEXT"))
                conn.execute(text("ALTER TABLE we_travel.contacts ADD COLUMN IF NOT EXISTS crm_contact_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.contacts ADD COLUMN IF NOT EXISTS landline_phone VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.contacts ADD COLUMN IF NOT EXISTS company VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.contacts ADD COLUMN IF NOT EXISTS job_title VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.contacts ADD COLUMN IF NOT EXISTS address TEXT"))
                conn.execute(text("ALTER TABLE we_travel.contacts ADD COLUMN IF NOT EXISTS description TEXT"))
                # CRM (platform tests 25/11 §3.1–3.3): opportunity owner, task management,
                # activity/notes linked to an opportunity, mailbox token expiry.
                conn.execute(text("ALTER TABLE we_travel.opportunities ADD COLUMN IF NOT EXISTS assigned_to VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.notes ADD COLUMN IF NOT EXISTS opportunity_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.crm_tasks ADD COLUMN IF NOT EXISTS opportunity_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.crm_tasks ADD COLUMN IF NOT EXISTS created_by VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.crm_tasks ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE DEFAULT now()"))
                conn.execute(text("ALTER TABLE we_travel.crm_tasks ADD COLUMN IF NOT EXISTS completed_at TIMESTAMP WITH TIME ZONE"))
                conn.execute(text("ALTER TABLE we_travel.crm_tasks ADD COLUMN IF NOT EXISTS reminder_sent_on VARCHAR(10)"))
                conn.execute(text("ALTER TABLE we_travel.activity_logs ADD COLUMN IF NOT EXISTS opportunity_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.activity_logs ADD COLUMN IF NOT EXISTS user_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.crm_email_settings ADD COLUMN IF NOT EXISTS token_expires_at TIMESTAMP WITH TIME ZONE"))
                conn.execute(text("ALTER TABLE we_travel.crm_email_settings ADD COLUMN IF NOT EXISTS last_error TEXT"))

                # Base backfill updates
                conn.execute(text("UPDATE we_travel.trips SET customizable = TRUE WHERE customizable IS NULL OR customizable = FALSE"))
                conn.execute(text("UPDATE we_travel.trips SET min_pax = 1 WHERE min_pax IS NULL"))
                conn.execute(text("UPDATE we_travel.trips SET max_pax = 25 WHERE max_pax IS NULL"))
                conn.execute(text("UPDATE we_travel.trips SET duration = '4h' WHERE duration IS NULL AND (duration_days IS NULL OR duration_days <= 1)"))
        except Exception as migration_error:
            print(f"[Warning] Migration for trips columns failed: {migration_error}")

        # Email-gated PDF downloads store leads in trip.inquiries without a
        # phone number; the column was created NOT NULL (client feedback 02/11).
        try:
            with wetravel_engine.begin() as conn:
                conn.execute(text("ALTER TABLE trip.inquiries ALTER COLUMN phone DROP NOT NULL"))
        except Exception as phone_err:
            print(f"[Warning] trip.inquiries.phone DROP NOT NULL skipped: {phone_err}")

        # Description parsing backfill
        try:
            import re
            with wetravel_engine.connect() as conn:
                trips = conn.execute(text("SELECT id, description FROM we_travel.trips WHERE duration = '4h' OR min_pax = 1 OR max_pax = 25")).fetchall()
                for trip_id, desc in trips:
                    if not desc:
                        continue
                    
                    # Customizable
                    customizable = None
                    custom_match = re.search(r"Customizable\s+tour:\s*([Yy]es|[Nn]o)", desc, re.IGNORECASE)
                    if custom_match:
                        customizable = custom_match.group(1).strip().lower() == "yes"
                    
                    # Pax
                    min_pax = None
                    max_pax = None
                    min_match = re.search(r"Minimum\s+group\s+size:\s*(\d+)", desc, re.IGNORECASE)
                    if min_match:
                        min_pax = int(min_match.group(1))
                    max_match = re.search(r"Maximum\s+group\s+size:\s*(\d+)", desc, re.IGNORECASE)
                    if max_match:
                        max_pax = int(max_match.group(1))
                    if max_pax is None:
                        rec_match = re.search(r"(?:Max\.\s+)?recommended\s+group\s+size\s+per\s+guide:\s*(\d+)", desc, re.IGNORECASE)
                        if rec_match:
                            max_pax = int(rec_match.group(1))
                            if min_pax is None:
                                min_pax = 1
                    
                    # Duration
                    duration = None
                    duration_match = re.search(r"Duration:\s*([^\r\n]+?)(?=\s*(?:Languages|Customizable|Max\.|recommended|Minimum|Maximum|DESCRIPTION\s*-|$))", desc, re.IGNORECASE)
                    if duration_match:
                        raw_duration = duration_match.group(1).strip()
                        hour_match = re.search(r"(\d+)\s*(?:hour|hr)s?", raw_duration, re.IGNORECASE)
                        if hour_match:
                            duration = f"{hour_match.group(1)}h"
                        else:
                            day_match = re.search(r"(\d+)\s*days?", raw_duration, re.IGNORECASE)
                            if day_match:
                                duration = f"{day_match.group(1)} Days"
                            else:
                                duration = raw_duration
                    
                    update_parts = []
                    params = {"trip_id": trip_id}
                    if customizable is not None:
                        update_parts.append("customizable = :customizable")
                        params["customizable"] = customizable
                    if min_pax is not None:
                        update_parts.append("min_pax = :min_pax")
                        params["min_pax"] = min_pax
                    if max_pax is not None:
                        update_parts.append("max_pax = :max_pax")
                        params["max_pax"] = max_pax
                    if duration is not None:
                        update_parts.append("duration = :duration")
                        params["duration"] = duration
                    
                    if update_parts:
                        query = f"UPDATE we_travel.trips SET {', '.join(update_parts)} WHERE id = :trip_id"
                        conn.execute(text(query), params)
                conn.commit()
        except Exception as parse_err:
            print(f"[Warning] Failed to run trips description parsing migration: {parse_err}")
    except Exception as e:
        print(f"[Warning] Failed to initialize we_travel database tables: {e}")

    try:
        from backend.we_travel_service.seed import seed_db as seed_wetravel_db
        seed_wetravel_db()
    except Exception as e:
        print(f"[Warning] Failed to seed we_travel database: {e}")

    try:
        from backend.we_travel_service.seed import seed_mot_trips
        seed_mot_trips()
    except Exception as e:
        print(f"[Warning] Failed to seed Make Your Own Trip catalogue: {e}")

    try:
        from backend.we_travel_service.seed import seed_cms_pages, remove_sample_payment_links
        seed_cms_pages()
        # No invented payment links: remove the demo rows older starts created.
        remove_sample_payment_links()
    except Exception as e:
        print(f"[Warning] Failed to seed we_travel CMS pages/remove sample payment links: {e}")

    # Client feedback 05/12 (#9/#10): the ES/FR Trips menu sub-items had their
    # URLs machine translated (/viajes/próximas-salidas, /haz tu propio viaje…).
    # Copy to/hash/search from the English sub-menu by index and align each
    # translation's link with the item's. Idempotent; logs only, never raises.
    try:
        from backend.we_travel_service.app.cms_json_translation import run_main_menu_repair
        _menu_stats = run_main_menu_repair()
        if _menu_stats and (_menu_stats.get("bodies_fixed") or _menu_stats.get("links_fixed")):
            print(f"Trips menu URL repair applied: {_menu_stats}")
    except Exception as e:
        print(f"[Warning] Trips menu URL repair failed: {e}")

    # SEO Management Phase 1: copy the old per-page SEO entries (Trips CMS
    # "seo" paths, Tours city "seo" sections) into we_travel.seo_pages once
    # (marker site_settings.seo_imports). Never overwrites a row.
    try:
        from backend.we_travel_service.app.seo_pages import run_startup_import
        run_startup_import()
    except Exception as e:
        print(f"[Warning] SEO legacy import failed: {e}")

    # QA 12/12 batch 2: the Trips website shows only what Admin → Content
    # holds; put the texts it used to show by default into the CMS (EN/ES/FR),
    # once (marker site_settings.cms_seed_runs). Only fills empty fields.
    try:
        from backend.we_travel_service.app.cms_seed_121226 import run_cms_seed_121226
        _seed_stats = run_cms_seed_121226()
        if not _seed_stats.get("skipped"):
            _seed_stats.pop("log", None)
            print(f"Trips CMS content seed 12/12 applied: {_seed_stats}")
    except Exception as e:
        print(f"[Warning] Trips CMS content seed 12/12 failed: {e}")

    # 4. Brevo Services Initialization
    try:
        from backend.brevo_services.app.db_config import (
            Base as BrevoBase,
            engine as brevo_engine,
            ensure_schema as ensure_brevo_schema,
        )
        ensure_brevo_schema()
        BrevoBase.metadata.create_all(bind=brevo_engine)
        print("Brevo services database tables initialized.")

        # brevo_services.app's own lifespan (which also does this) never fires
        # here — it's mounted as a sub-app via app.mount(), and Starlette
        # doesn't forward the parent's lifespan to mounted sub-apps — so the
        # predefined transactional templates have to be ensured from this
        # startup block instead, same as the schema/table init just above.
        from backend.brevo_services.app.db_config import SessionLocal as BrevoSessionLocal
        from backend.brevo_services.seed import ensure_predefined_templates
        brevo_db = BrevoSessionLocal()
        try:
            ensure_predefined_templates(brevo_db)
            print("Brevo predefined transactional templates ensured.")
            # Client feedback 26/11: standard contact fields (field dictionary).
            from backend.brevo_services.app.contact_fields import ensure_contact_fields
            ensure_contact_fields(brevo_db)
            print("Brevo standard contact fields ensured.")
        finally:
            brevo_db.close()
    except Exception as e:
        print(f"[Warning] Failed to initialize brevo_services database tables: {e}")

    # Client feedback 02/12 §1.6 "unique, complete database": unique emails /
    # references / Trip IDs and the UNIQUEs the models declare but older tables
    # lack. Runs after EVERY create_all above (trip, tours, we_travel, brevo).
    # Each rule is checked against the live data first and skipped with a
    # warning when rows violate it — no row is ever changed (idempotent).
    try:
        from backend.we_travel_service.app.db_config import engine as _uq_engine
        from backend.we_travel_service.app.unique_constraints_021226 import run_unique_constraints_migrations
        run_unique_constraints_migrations(_uq_engine)
    except Exception as _uq_err:
        print(f"[Warning] Unique constraints 02/12 migration failed: {_uq_err}")

    # try:
    #     from backend.brevo_services.seed import seed_db as seed_brevo_db
    #     seed_brevo_db()
    # except Exception as e:
    #     print(f"[Warning] Failed to seed brevo_services database: {e}")

    # Trips-site scheduled jobs (client feedback 02/11): Open trips whose dates
    # have passed move to PAST automatically, participant task stages that
    # unlock get their email, and booking reminders go out. In-process because
    # the we_travel sub-app lifespan never runs here; idempotent, so it is safe
    # alongside Celery beat. Disable with INPROCESS_SCHEDULER=0.
    scheduler_task = None
    if os.getenv("INPROCESS_SCHEDULER", "1") != "0":
        import asyncio

        async def _scheduler_loop():
            from backend.we_travel_service.app.jobs import run_scheduled_jobs

            await asyncio.sleep(int(os.getenv("SCHEDULER_FIRST_RUN_DELAY", "90")))
            interval = int(os.getenv("SCHEDULER_INTERVAL_SECONDS", str(3 * 60 * 60)))
            while True:
                try:
                    result = await asyncio.to_thread(run_scheduled_jobs)
                    print(f"[Scheduler] Trips jobs: {result}")
                except Exception as exc:  # noqa: BLE001
                    print(f"[Scheduler] Trips jobs failed: {exc}")
                await asyncio.sleep(interval)

        scheduler_task = asyncio.create_task(_scheduler_loop())

    yield

    if scheduler_task is not None:
        scheduler_task.cancel()


app = FastAPI(title="Travel OS API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174,"
        "http://localhost:5175,http://127.0.0.1:5175,"
        "http://localhost:5180,"
        "http://localhost:8080,http://localhost:8081,http://localhost:8082,"
        "https://architectural-canvas-three.vercel.app,"
        "https://artchitectours.com,https://es.artchitectours.com,https://fr.artchitectours.com,https://3-111-170-250.sslip.io",
    ).split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(SiteStatsRedirectMiddleware)

# Legacy service routers (not used by the current websites or the Admin):
# writes need an Admin Portal login (client feedback 27/10 B1); auth stays open.
from fastapi import Depends as _Depends
from backend.we_travel_service.app.middleware.auth import staff_for_writes as _staff_for_writes

_LEGACY_WRITES = [_Depends(_staff_for_writes)]
app.include_router(auth_service.router, tags=["Auth"])
app.include_router(booking_service.router, tags=["Booking"], dependencies=_LEGACY_WRITES)
app.include_router(catalogue_service.router, tags=["Catalogue"], dependencies=_LEGACY_WRITES)
app.include_router(crm_service.router, tags=["CRM"], dependencies=_LEGACY_WRITES)
app.include_router(operations_service.router, tags=["Operations"], dependencies=_LEGACY_WRITES)

# Mount Tours & We Travel Sub-apps
app.mount("/tours", tours_service.app)
app.mount("/we-travel", we_travel_service.app)
app.mount("/brevo", brevo_services.app)

# Serve local uploads static files from root
os.makedirs("uploads", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

# Trip service defines its own routes with an absolute "/api/v1/trip/..." prefix
# already baked in, so restore that prefix after Starlette strips it on mount.
app.mount("/api/v1/trip", PrefixRestorerMiddleware(trip_service.app, "/api/v1/trip"))


@app.get("/health")
def health_check():
    return {"status": "ok"}

    try:
        for name, cmd in commands.items():
            if name == "celery-worker" and not redis_online:
                print("[Launcher] Redis is offline. Skipping celery-worker startup. (Background tasks will execute in-process/mock locally).")
                continue
            print(f"Launching {name}...")
            # Spawn service in the background
            p = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            processes[name] = p
            
            # Start background thread to read and print service logs
            t = threading.Thread(target=stream_logs, args=(name, p), daemon=True)
            t.start()
            threads.append(t)
            
            # Brief pause to ensure DB schemas compile before next service starts
            time.sleep(1.5)

        print("\n" + "="*60)
        print(" All services started successfully!")
        print(" Press Ctrl+C to terminate all services.")
        print("="*60)
        print("API Endpoints Mapping:")
        print(" - Gateway Entrypoint: http://localhost:8000")
        print(" - Auth & RBAC API   : http://localhost:8000/api/v1/auth")
        print(" - Catalogue API     : http://localhost:8000/api/v1/catalogue")
        print(" - Booking API       : http://localhost:8000/api/v1/bookings")
        print(" - CRM & leads API   : http://localhost:8000/api/v1/crm")
        print(" - Operations API    : http://localhost:8000/api/v1/operations")
        print(" - AI Vector API     : http://localhost:8000/api/v1/ai")
        print(" - Trip API          : http://localhost:8000/api/v1/trip")
        print("="*60 + "\n")

        # Keep parent script running to monitor status
        while True:
            for name, p in list(processes.items()):
                if p.poll() is not None:
                    print(f"\n[Warning] Service '{name}' shut down unexpectedly (code: {p.returncode}).")
                    del processes[name]
            time.sleep(2)

    except KeyboardInterrupt:
        print("\n" + "="*60)
        print(" KeyboardInterrupt detected! Cleaning up all background services...")
        print("="*60)
        for name, p in processes.items():
            print(f"Stopping '{name}'...")
            p.terminate()
            
        time.sleep(1)
        
        # Force terminate if any still running
        for name, p in processes.items():
            if p.poll() is None:
                p.kill()
        print("All processes stopped successfully.")

if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True, reload_dirs=["backend"])

# Force reload trigger 2026-07-20-blog-tag-fixed

