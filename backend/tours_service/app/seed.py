"""
Seed script sourced from the real site content — not fabricated data.

Destinations, tours and the country/continent map live in app/seed_data.py,
a static fixture generated once from the frontend's former src/data/*.ts
files. This service no longer reads the frontend repository at seed time —
it is fully self-contained.

Reviews, testimonials, blog posts, tour news, events-info, tour packages and
about-page stats are hand-transcribed verbatim from the route components
(src/routes/reviews.tsx, architecture-talks.tsx, architecture-workshops.tsx,
events.tsx, blog.tsx, tours.tsx, tour-packages.tsx, about.tsx) since those
pages hardcode content directly in JSX rather than a shared data file.

Run with: python -m app.seed
"""

import datetime

from . import models
from .db_config import Base, SessionLocal, engine
from .seed_data import CONTINENT_BY_COUNTRY, DESTINATIONS

# ---------------------------------------------------------------------------
# Hand-transcribed content (verbatim from route components — no data file
# exists for these, they're hardcoded directly in JSX)
# ---------------------------------------------------------------------------

# src/routes/reviews.tsx — REVIEWS
REVIEWS = [
    (
        "Congress",
        "Barcelona",
        "Senior Director, AIA Meetings",
        "Thank you so much for making the CAE Conference in Barcelona so enjoyable and smooth. "
        "We could not have done it without you. You really helped me get up to speed quickly, and "
        "made the event meaningful and enjoyable for our attendees.",
    ),
    (
        "Congress",
        "London",
        "Senior Manager, Intbau U.K.",
        "Huge thanks to all of you for your fantastic work last week in London. It was a pleasure "
        "to collaborate with you again. A big improvement on last year's Congress, thanks to your efforts.",
    ),
    (
        "Study trip",
        "Madrid",
        "Ms Nadine Smeyers, Transportation Research Institute (IMOB), Hasselt University",
        "I would really like to thank you for preparing our study visit and presenting us through "
        "Madrid Río park and the M30 control centre. We really enjoyed it and so did our students — "
        "we are thinking of revisiting Madrid for our study visit in future years.",
    ),
    (
        "Workshop",
        "Barcelona",
        "Consultancy, German Firm",
        "Thank you for your workshop last week, we had a large group of 160 people and you did a "
        "great job with conceptualization, planning, logistics and then performing at the park in "
        "front of Sagrada Família — congratulations to all 4 architect-guides.",
    ),
    (
        "Seminar",
        "Málaga",
        "Administrasjonssjef, SPIR (Norway)",
        "We would like to thank you for organizing our study trip. We had a great time — nice "
        "guides, nice program and restaurants. We will gladly recommend you to other companies.",
    ),
    (
        "Seminar",
        "Barcelona",
        "IESE Continuous Education",
        "The feedback was great — from participants, the client and us! The session worked really "
        "well and was interesting. I also really liked our guide, she was very engaging. Thank you again!",
    ),
]

# src/routes/architecture-talks.tsx, architecture-workshops.tsx, events.tsx
TESTIMONIALS = [
    (
        "talks",
        "I would really like to thank you, as well as Ms. Concha, very much for preparing our study "
        "visit and presenting us through Madrid Río park and the M30 control centre last week. We "
        "really enjoyed it and so did our students.",
        "Ms Nadine Smeyers — Transportation Research Institute (IMOB), Hasselt University",
    ),
    (
        "talks",
        "Te escribo para agradecerte por todo el trabajo que habéis hecho en este grupo! El cliente "
        "y el grupo estaban muy contentos y satisfechos de la visita, ¡Natalia ha sido perfecta!",
        "Destination Management Company — Chile",
    ),
    (
        "workshops",
        "Thank you for your workshop last week, we had a large group of 160 people and you did a "
        "great job with conceptualization, planning, logistics and then performing at the park in "
        "front of Sagrada Família creating those 3 models by groups under the Barcelona sun… "
        "fantastic… and thanks for the umbrellas!! The interior special visit to Sagrada Família "
        "combined excellently, congratulations to all 4 architect-guides.",
        "Workshop in Barcelona — Consultancy, German Firm",
    ),
    (
        "events",
        "Muchas gracias por el buen servicio que nos diste en la fira. Me parece muy interesante "
        "que ofrezcan turismo de arquitectura.",
        "Jesús Campos Ángeles, General Manager — Hydrex Ingenieros SAC",
    ),
    (
        "events",
        "Les visites que vam fer ens van agradar molt. Us felicito per la iniciativa, la bona tria "
        "dels edificis i la professionalitat de tot l'equip.",
        "Pich-Aguilera Studio — Construmat",
    ),
    (
        "events",
        "Pues ya regresando de la convención en USA. Nada mas darte las gracias porque todo salió "
        "perfecto. Sin contratiempos y la verdad los chicos quedaron fascinados, realmente superó "
        "las expectativas de varios.",
        "Profesor de Arquitectura — Univ. Anáhuac México",
    ),
    (
        "events",
        "Nous sommes bien rentrés, avec regrets de quitter cette ville fascinante Berlin. Je voulais "
        "une fois de plus te remercier de dire combien nous avions apprécié ces deux jours de "
        "séminaire avec ton assistance, le groupe était ravi.",
        "Client — Berlin seminar",
    ),
]

# src/routes/blog.tsx — POSTS
BLOG_POSTS = [
    (
        "Why travelling with a group of architects changes the way you see architecture",
        "/src/assets/blog/group-architects.jpg",
        "Essay",
        "https://www.artchitectours.com/group-architecture-trip-benefits/",
    ),
    (
        "This is how our journey through the South of France unfolded: from the Cité Radieuse to "
        "Château La Coste",
        "/src/assets/blog/south-of-france.jpg",
        "Journal",
        "https://www.artchitectours.com/architecture-journey-south-france-may-2026/",
    ),
    (
        "Architecture trip to China: beyond tourist tours, closer to real architecture",
        "/src/assets/blog/china-real-architecture.jpg",
        "Journal",
        "https://www.artchitectours.com/architecture-trip-china-beyond-tourism/",
    ),
    (
        "The best time to travel to China if you are interested in architecture: why October makes "
        "all the difference",
        "/src/assets/blog/china-best-time.jpg",
        "Guide",
        "https://www.artchitectours.com/best-time-visit-china-architecture-october/",
    ),
    (
        "Alvar Aalto: the master of Nordic architecture and his legacy in Finland",
        "/src/assets/blog/alvar-aalto.jpg",
        "History",
        "https://www.artchitectours.com/alvar-aalto-architecture-finland-legacy/",
    ),
    (
        "Book your architecture tour in Berlin: the city that reinvented itself through design and "
        "urban renewal",
        "/src/assets/blog/berlin.jpg",
        "Guide",
        "https://www.artchitectours.com/berlin-architecture-tour-urban-renewal/",
    ),
]

# src/routes/tours.tsx — NEWS (feeds GET /api/news)
TOUR_NEWS = [
    (
        "https://images.unsplash.com/photo-1539037116277-4db20889f2d4?w=800&auto=format&fit=crop",
        "New booking tool for tours in Barcelona",
        "Try it and explore Barcelona's architecture with our architect guide.",
        "https://www.artchitectours.com/tours-in-barcelona-discover-city/",
    ),
    (
        "https://images.unsplash.com/photo-1503899036084-c55cdd92da26?w=800&auto=format&fit=crop",
        "Architectural tours in Tokyo, a success",
        "In 6 months we ran more than 70 architecture tours guided by expert architects in Tokyo — "
        "over 1,300 people in June alone.",
        "https://www.artchitectours.com/architectural-tours-in-tokyo-a-success/",
    ),
    (
        "https://images.unsplash.com/photo-1486406146926-c627a92ad1ab?w=800&auto=format&fit=crop",
        "Over 2,000 people worldwide in a single month",
        "A look back at one of our busiest months running architecture tours across our network of cities.",
        "https://www.artchitectours.com/in-september-we-host-over-2000-people-worldwide/",
    ),
]

# src/routes/events.tsx — CATEGORIES, OFFER, PROCESS
EVENT_CATEGORIES = [
    (
        "Congresses",
        "From medium and small studios to big international associations have trusted us for their "
        "annual congress organisation in Nantes, London, Barcelona, Seville, Saint Petersburg, "
        "Moscow and more.",
    ),
    (
        "Conventions",
        "Group meetings abroad or in your own city. Meeting rooms, briefing spaces, coffee breaks, "
        "transportation, contact with speakers, hotels, transfers, tours and workshops — all in one place.",
    ),
    (
        "Fairs",
        "Complementary services for construction, design and architecture fairs: guided visits in "
        "the host city, guided itineraries inside the fair, competitions and after-work events for "
        "exhibitors.",
    ),
    (
        "Seminars",
        "We help organise your company or teaching seminar end to end, connecting specialists from "
        "the architecture, urbanism and design sector with your participants.",
    ),
]

EVENT_OFFERS = [
    ("Congress locations", "Venues with a design and architecture point of view, hand-picked for your target audience."),
    ("Design-forward hotels", "Accommodation curated for architects, editors and industry delegations."),
    ("Thematic routes", "Half-day and full-day itineraries built around the event's programme."),
    ("Speakers", "Access to local practising architects, historians and critics."),
    ("Guide-architects", "Bilingual architect-guides briefed on your congress theme."),
    ("Services & catering", "On-site logistics, transfers and design-minded catering partners."),
]

EVENT_PROCESS_STEPS = [
    ("01", "Conceptualisation", "We contact the most suitable professional and share and prepare the syllabus with you."),
    ("02", "Budget", "A transparent budget covering the room, stewardesses, accommodation, transportation and every line item."),
    ("03", "Registers", "We handle attendee registration and the paperwork that comes with it."),
    ("04", "Preparation", "Gala dinners, gifts, receipts and the full logistics of your event, prepared in advance."),
    ("05", "Control", "On-site control throughout the event, so nothing is left to chance."),
]

# src/routes/tour-packages.tsx — PACKAGES
TOUR_PACKAGES = [
    ("4H", "Half-day essentials", "One neighborhood, one architect, one architectural theme. Perfect for a first taste of the city's design DNA."),
    ("8H", "Full-day deep dive", "Two contrasting districts, lunch stop at a design-forward venue, and a curated selection of contemporary and heritage buildings."),
    ("2D", "Weekend immersion", "A structured two-day route covering the city's canonical modernism and its most relevant contemporary interventions."),
    ("3D", "Long-weekend program", "Three days across the metro area, including studio visits and access to buildings otherwise closed to the public."),
]

# src/routes/about.tsx — STATS
COMPANY_STATS = [
    ("Collaborators", "80"),
    ("Cities", "90"),
    ("Countries", "50"),
    ("Persons per year", "20,000"),
    ("Clients", "200"),
]


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def clear_all(db):
    for model in [
        models.Inquiry,
        models.CompanyStat,
        models.EventProcessStep,
        models.EventOffer,
        models.EventCategory,
        models.NewsArticle,
        models.BlogPost,
        models.Testimonial,
        models.Review,
        models.TourPackage,
        models.Destination,
        models.Country,
        models.Continent,
    ]:
        db.query(model).delete()
    db.commit()


def seed_geography(db, destination_rows: list[dict]) -> dict[str, models.Country]:
    countries_used = sorted({d["country"] for d in destination_rows})

    continent_names = sorted({CONTINENT_BY_COUNTRY[c] for c in countries_used})
    continents = {name: models.Continent(name=name) for name in continent_names}
    db.add_all(continents.values())
    db.flush()

    countries = {
        name: models.Country(name=name, continent=continents[CONTINENT_BY_COUNTRY[name]])
        for name in countries_used
    }
    db.add_all(countries.values())
    db.flush()
    return countries


def seed_destinations(db, destination_rows: list[dict], countries: dict[str, models.Country]):
    destinations = {
        row["slug"]: models.Destination(
            slug=row["slug"],
            name=row["name"],
            country=countries[row["country"]],
            image_url=row["image_url"],
            description=row["description"],
            source_url=row["source_url"],
        )
        for row in destination_rows
    }
    db.add_all(destinations.values())
    db.flush()
    return destinations


def seed_tour_packages(db):
    db.add_all(
        models.TourPackage(duration_code=code, title=title, body=body, sort_order=i)
        for i, (code, title, body) in enumerate(TOUR_PACKAGES)
    )


def seed_reviews(db):
    db.add_all(
        models.Review(context_type=ctx, context_location=loc, author_name=author, body=body)
        for ctx, loc, author, body in REVIEWS
    )


def seed_testimonials(db):
    db.add_all(
        models.Testimonial(tag=tag, quote=quote, author_name=author, sort_order=i)
        for i, (tag, quote, author) in enumerate(TESTIMONIALS)
    )


def seed_blog_posts(db):
    base_date = datetime.datetime.now(datetime.timezone.utc)
    db.add_all(
        models.BlogPost(
            title=title,
            image_url=image_url,
            tag=tag,
            url=url,
            published_at=base_date - datetime.timedelta(days=i * 10),
        )
        for i, (title, image_url, tag, url) in enumerate(BLOG_POSTS)
    )


def seed_news(db):
    base_date = datetime.datetime.now(datetime.timezone.utc)
    db.add_all(
        models.NewsArticle(
            image_url=image_url,
            title=title,
            body=body,
            url=url,
            published_at=base_date - datetime.timedelta(days=i * 7),
        )
        for i, (image_url, title, body, url) in enumerate(TOUR_NEWS)
    )


def seed_events_info(db):
    db.add_all(
        models.EventCategory(title=title, body=body, sort_order=i)
        for i, (title, body) in enumerate(EVENT_CATEGORIES)
    )
    db.add_all(
        models.EventOffer(title=title, body=body, sort_order=i)
        for i, (title, body) in enumerate(EVENT_OFFERS)
    )
    db.add_all(
        models.EventProcessStep(step_number=step, title=title, body=body, sort_order=i)
        for i, (step, title, body) in enumerate(EVENT_PROCESS_STEPS)
    )


def seed_company_stats(db):
    db.add_all(
        models.CompanyStat(label=label, value=value, sort_order=i)
        for i, (label, value) in enumerate(COMPANY_STATS)
    )


def run():
    Base.metadata.create_all(bind=engine)

    destination_rows = DESTINATIONS

    db = SessionLocal()
    try:
        clear_all(db)
        countries = seed_geography(db, destination_rows)
        seed_destinations(db, destination_rows, countries)
        seed_tour_packages(db)
        seed_reviews(db)
        seed_testimonials(db)
        seed_blog_posts(db)
        seed_news(db)
        seed_events_info(db)
        seed_company_stats(db)
        db.commit()
        print(f"Seed complete. {len(destination_rows)} destinations.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run()
