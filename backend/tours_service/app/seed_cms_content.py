import sys
import os
from pathlib import Path
from dotenv import load_dotenv

# Load root .env
root_env = Path(r"C:\Users\HP\Documents\GitHub\https-artchitectourstravel.com-architecture-travel-services-\.env")
if root_env.exists():
    load_dotenv(root_env)

# Add parent path
sys.path.insert(0, r"C:\Users\HP\Documents\GitHub\https-artchitectourstravel.com-architecture-travel-services-\backend\tours_service")

try:
    from .db_config import SessionLocal
    from . import models, translator
except ImportError:
    from app.db_config import SessionLocal
    from app import models, translator

CMS_SEED_DATA = {
    "home": [
        {
            "section_key": "hero",
            "sort_order": 0,
            "title": "Discover Cities\nThrough Architecture",
            "subtitle": "Private architecture tours, events, talks and workshops led by local architects.",
            "body": None,
        },
        {
            "section_key": "hero_videos",
            "sort_order": 1,
            # preserve existing
        },
        {
            "section_key": "events",
            "sort_order": 2,
            "title": "Architecture Events & Guided Talks",
            "subtitle": None,
            "body": "Our guides are professionals in the field of construction: urbanists, architects, landscapers, engineers… All residents of the cities of our tours and trips. Don't miss the opportunity to live this unique experience where you will enjoy the experience and professionalism of our guides.",
        },
        {
            "section_key": "tours",
            "sort_order": 3,
            "title": "Corporate Study Trips",
            "subtitle": None,
            "body": "Organize your study trip to update your team or as an incentive for your clients or suppliers. We adapt the contents according to the interests of your company or institution. Delegate the success of your trips to our professionals and get the best possible performance to your budget.",
        },
        {
            "section_key": "trips",
            "sort_order": 4,
            "title": "Congresses & Group Trips",
            "subtitle": None,
            "body": "As experts in architecture we will find the best location for your congress, hotels with an interest in design and architecture, the thematic activities best suited to your target or group, the best speakers, routes, guide-architects, services and caterings.",
        },
        {
            "section_key": "reviews_row",
            "sort_order": 5,
            "title": "Outstanding architecture tour in Barcelona. The architect-guide provided deep context on both Cerdà's urban plan and modern interventions.",
            "subtitle": "An exceptional experience in Tokyo. Exploring Omotesando's iconic architecture with a local practising architect made all the difference.",
            "body": None,
        },
        {
            "section_key": "instagram",
            "sort_order": 6,
            "title": "Artchitectours Instagram",
            "subtitle": None,
            "body": None,
        },
        {
            "section_key": "blog",
            "sort_order": 7,
            "title": "Discover the latest architectural stories, insights, and travel guides curated by our local architect network.",
            "subtitle": "Read about emerging architectural trends, city transformations, and contemporary building analyses across the globe.",
            "body": None,
        },
        {
            "section_key": "faq",
            "sort_order": 8,
            "title": "Frequently Asked Questions",
            "subtitle": None,
            "body": None,
            "items": [
                {"title": "What is an architecture tour?", "body": "An architecture tour is a guided visit focused on a city's buildings, urban design, and architectural history, led by a professional local architect."},
                {"title": "Who leads Artchitectours tours?", "body": "Our tours are led by local architects, urban planners, professors, designers, and other architecture professionals who live and work in the city you are visiting."},
                {"title": "Who can join an architecture tour?", "body": "Our architecture tours are open to anyone with an interest in architecture, design, urbanism, and the built environment. No professional background or previous knowledge is required."},
                {"title": "Which cities do you offer architecture tours in?", "body": "We run architecture tours in design-forward cities worldwide with new destinations added regularly. Check our list of destinations for more information."},
                {"title": "Do you offer scheduled tours?", "body": "No. All our tours are private and customized to each client’s interests, schedule, and level of knowledge. We can tailor the itinerary around specific architects, buildings, neighbourhoods, themes, or architectural periods, creating a unique experience for each group."},
                {"title": "How do I book an architecture tour?", "body": "Browse our tours page to see current itineraries or contact us directly to plan a custom architecture trip for your group."},
                {"title": "Why choose an architecture tour?", "body": "An architecture tour offers a different way to discover and understand a city through its buildings, spaces, history, and urban development. Rather than simply visiting landmarks, you gain insight into the ideas, people, and stories behind the places you see."},
                {"title": "What languages are your architecture tours available in?", "body": "The languages available depend on the destination and the availability of our local guides.\n\nWe offer tours in different languages depending on the city. If you have a specific language request, feel free to contact us and we’ll do our best to accommodate it."},
            ]
        },
    ],
    "about": [
        {
            "section_key": "hero",
            "sort_order": 0,
            "subtitle": "ABOUT US",
            "title": "A travel agency curated by architects",
            "body": "Artchitectours is the world's reference travel, tours and events agency related to architecture and urban planning worldwide. Our guides are practising architects, urbanists, landscapers and engineers - residents of the cities they show.",
        },
        {
            "section_key": "explain",
            "sort_order": 1,
            "title": "Artchitectours is the world's reference travel, tours and events agency related to architecture and urban planning worldwide.",
            "body": "We specialize in architecture tours and trips for groups and individuals, designed and led by local architect guides.\n\nOur team creates personalized itineraries tailored to the professional or cultural interests of each client, from architecture firms and universities to cultural associations.\n\nWith a network of over 150 local architect-guides worldwide, we provide insider access to buildings, construction sites, and urban development projects.\n\nEvery journey is designed to inspire, educate, and connect people through the power of architecture and urban design.",
        },
        {
            "section_key": "mission",
            "sort_order": 2,
            "title": "OUR MISSION",
            "body": None,
            "items": [
                {"title": "Continuous itinerary improvement"},
                {"title": "Specialized guides"},
                {"title": "Tailor-Made experiences"},
                {"title": "Expert local knowledge"},
                {"title": "Quality assurance"},
                {"title": "Personalized service"},
            ]
        },
        {
            "section_key": "gallery",
            "sort_order": 3,
            "title": "Gallery",
            "body": None,
        }
    ],
    "tours": [
        {
            "section_key": "hero",
            "sort_order": 0,
            "title": "Guided architecture tours in cities",
            "body": "A worldwide catalogue of architect-led routes: contemporary icons, modernist heritage, urbanist walks and design-focused itineraries.",
        },
        {
            "section_key": "tailor_made",
            "sort_order": 1,
            "title": "TAILOR MADE TOURS",
            "body": "Every project, group, and journey is unique. Share your interests, objectives, or the purpose of your visit, and we'll create a bespoke architecture or design tour with one of our expert local architects. Each itinerary is tailored to your goals, helping you make the most of your time.",
        },
        {
            "section_key": "packages",
            "sort_order": 2,
            "title": "TOUR CATALOGUE",
            "body": "Explore our curated catalogue of architectural routes and guided visits across more than 90 cities worldwide, carefully planned and led by local architects.",
        },
        {
            "section_key": "workshops",
            "sort_order": 3,
            "title": "ARCHITECTURE WORKSHOPS",
            "body": "Educational architecture workshops for students or for the general public to learn the basic fundamentals of architecture and capture the architectonic focus of each building or activity.",
        },
        {
            "section_key": "talks",
            "sort_order": 4,
            "title": "ARCHITECTURE TALKS",
            "body": "Do you want to add a high added value component to your architecture, urbanism or design trip or guided tour? Discover our architectural talks and conferences led by renowned professionals.",
        },
    ],
    "tailor-made": [
        {
            "section_key": "section1",
            "sort_order": 0,
            "title": "Explain Us",
            "body": "Explain us the idea or objective you want to obtain doing the guided tour with our architect guide depending on the city where you are travelling and we will create tailor made tours depending on the available time for the architecture or design guided tour.\n\nWe adapt the itinerary according to your schedule, group size, and specific architectural focus.",
        },
        {
            "section_key": "section2",
            "sort_order": 1,
            "title": "Our Tours & Agency",
            "body": "Our agency handles all details: coordination with building administrators, private transport, local reservations, and specialized architectural commentary.\n\nWhether you are a university group, corporate incentive, or curious travelers, our architect-guides ensure an enriching and memorable experience.",
        },
        {
            "section_key": "section3",
            "sort_order": 2,
            "title": "Architecture Competitions & Study Trips",
            "body": "We also design custom itineraries around international architecture competitions, biennales, and exhibitions worldwide.",
        },
        {
            "section_key": "section4",
            "sort_order": 3,
            "title": "Why choose a tailor made tour?",
            "items": [
                {"title": "Around your interests"},
                {"title": "Exclusive architecture access"},
                {"title": "Local architect guide"},
                {"title": "Flexible duration"},
                {"title": "Tailored for groups & institutions"},
                {"title": "Full logistics management"},
            ]
        },
    ],
    "workshops": [
        {
            "section_key": "section1",
            "sort_order": 0,
            "title": "Architecture Workshops Overview",
            "body": "Educational architecture workshops for students or for the general public to learn the basic fundamentals of architecture and capture the architectonic focus of each building or activity.\n\nParticipants engage directly with architectural concepts, sketching, model-making, and urban analysis under the guidance of experienced architects.",
        },
        {
            "section_key": "section2",
            "sort_order": 1,
            "title": "Teamwork & Daily Life",
            "body": "Our workshops foster teamwork, creative problem-solving, and practical understanding of how buildings and cities are shaped.\n\nWe collaborate with universities, schools, institutions, and companies to deliver customized educational programs.",
        },
        {
            "section_key": "testimonial",
            "sort_order": 2,
            "title": "Prof. David Miller — Faculty of Architecture",
            "body": "The workshop in Barcelona provided our students with profound architectural insights that simply cannot be learned in a classroom. Highly recommended!",
        },
    ],
    "talks": [
        {
            "section_key": "section1",
            "sort_order": 0,
            "title": "Architecture Talks Overview",
            "body": "Do you want to add a high added value component to your architecture, urbanism or design trip or guided tour?\n\nOur talks and conferences provide background, theory, and critical perspectives on local architectural movements and masterplans.",
        },
        {
            "section_key": "section2",
            "sort_order": 1,
            "title": "Seminar & Studio Rooms",
            "body": "Sessions take place in seminar rooms, architecture studios, or on-site at notable projects.\n\nWe feature guest architect speakers, urban planners, and historians who share firsthand experiences and current research.",
        },
        {
            "section_key": "testimonial1",
            "sort_order": 2,
            "title": "Elena Rostova — Design Director",
            "body": "The conference on sustainable urban development in Copenhagen set a new benchmark for our team's ongoing master-planning projects.",
        },
        {
            "section_key": "testimonial2",
            "sort_order": 3,
            "title": "Marc Dupont — Urbanism Society",
            "body": "An engaging and thought-provoking talk that gave our group an insider view into contemporary European architecture.",
        },
    ],
    "tour-packages": [
        {
            "section_key": "intro",
            "sort_order": 0,
            "title": "Tour Packages",
            "body": "We offer a selection of carefully curated architecture tour packages across leading architectural destinations. From half-day highlights to multi-day immersive programs, each package is led by a practicing local architect.",
        }
    ],
    "global-footer": [
        {
            "section_key": "copyright",
            "sort_order": 0,
            "title": "© 2026 Artchitectours. All rights reserved.",
        }
    ],
    "csr": [
        {
            "section_key": "intro",
            "sort_order": 0,
            "title": "Corporate Social Responsibility",
            "body": "At Artchitectours, we recognize travel's impact on communities and the environment. Read about our UNICEF Pymes Amigas partnership and CO2 offset program.",
        },
        {
            "section_key": "unicef_main",
            "sort_order": 1,
            "title": "Since 2021, Artchitectours has been an official partner of UNICEF's Pymes Amigas initiative, supporting programs that provide access to education, clean water, and healthcare for children in vulnerable regions.",
            "subtitle": "Every trip booked with Artchitectours directly contributes to sustainable community development and child welfare projects worldwide.",
            "body": "The CEO of Artchitectours, Mr. Jordi Puig, with the Member of the Board of Trustees of UNICEF Spanish Committee, Mrs. Anna Folch.",
        },
        {
            "section_key": "unicef_stat1",
            "sort_order": 2,
            "title": "28.5M",
            "subtitle": "Children reached since 2005 through UNICEF educational and emergency programs.",
        },
        {
            "section_key": "unicef_stat2",
            "sort_order": 3,
            "title": "13",
            "subtitle": "African countries supported with clean water and sanitation infrastructure.",
        },
        {
            "section_key": "co2_main",
            "sort_order": 4,
            "body": "Our commitment to the environment is a priority that guides all our actions. Through our partnership with Sustainable Travel International (STI) - an organization that has connected travelers and businesses with verified carbon-offset projects since 2002 - we offset 100% of the CO2 emissions generated by our trips, investing in audited international projects that protect vulnerable ecosystems and promote renewable energy.",
        },
        {
            "section_key": "co2_table",
            "sort_order": 5,
            "items": [
                {"title": "European Weekend Tour", "subtitle": "3 days", "body": "0.35 tonnes CO₂"},
                {"title": "Transatlantic Study Trip", "subtitle": "7 days", "body": "1.85 tonnes CO₂"},
                {"title": "Global Architecture Congress", "subtitle": "10 days", "body": "2.90 tonnes CO₂"},
            ]
        }
    ],
    "contact": [
        {
            "section_key": "hero",
            "sort_order": 0,
            "title": "Contact Artchitectours\nLet's Plan Your Architecture Tour",
            "body": "Whether you are organizing a private architectural excursion, a university study trip, or a corporate congress, our architect-guides are here to help.",
        },
        {
            "section_key": "exclusive_box",
            "sort_order": 1,
            "title": "EXCLUSIVE AND PRIVATE ARCHITECTURE TOURS",
            "body": "Our tours with architects are completely private and personalized. Contact our team to design an itinerary matched to your architectural interests, preferred travel dates, and group size.",
        },
        {
            "section_key": "contact_info",
            "sort_order": 2,
            "title": "info@artchitectours.com",
            "subtitle": "Artchitectourstravel",
            "body": "Mon–Fri, 9:30am–6pm CET",
        }
    ]
}

def seed_tours_cms(db):
    print("Seeding Tours CMS sections...")
    for slug, sections in CMS_SEED_DATA.items():
        page = db.query(models.CmsPage).filter_by(slug=slug).first()
        if not page:
            page = models.CmsPage(slug=slug, title=f"{slug.capitalize()} Page")
            db.add(page)
            db.commit()
            db.refresh(page)

        for sec_data in sections:
            s_key = sec_data["section_key"]
            sec = db.query(models.CmsSection).filter_by(page_id=page.id, section_key=s_key).first()
            if not sec:
                sec = models.CmsSection(
                    page_id=page.id,
                    section_key=s_key,
                    sort_order=sec_data.get("sort_order", 0),
                    title=sec_data.get("title"),
                    subtitle=sec_data.get("subtitle"),
                    body=sec_data.get("body"),
                )
                db.add(sec)
                db.commit()
                db.refresh(sec)
                print(f"  Created section {slug}.{s_key}")
            else:
                # If existing section has empty text, populate with defaults
                updated = False
                if sec.title is None and sec_data.get("title") is not None:
                    sec.title = sec_data["title"]
                    updated = True
                if sec.subtitle is None and sec_data.get("subtitle") is not None:
                    sec.subtitle = sec_data["subtitle"]
                    updated = True
                if sec.body is None and sec_data.get("body") is not None:
                    sec.body = sec_data["body"]
                    updated = True
                if updated:
                    db.commit()
                    db.refresh(sec)
                    print(f"  Updated section {slug}.{s_key} with defaults")

            # Ensure English translation exists
            eng_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
            if not eng_trans:
                eng_trans = models.CmsSectionTranslation(
                    section_id=sec.id,
                    language="ENG",
                    title=sec.title,
                    subtitle=sec.subtitle,
                    body=sec.body,
                    image_url=sec.image_url,
                )
                db.add(eng_trans)
                db.commit()
            else:
                if (not eng_trans.title and sec.title) or (not eng_trans.body and sec.body):
                    eng_trans.title = eng_trans.title or sec.title
                    eng_trans.subtitle = eng_trans.subtitle or sec.subtitle
                    eng_trans.body = eng_trans.body or sec.body
                    db.commit()

            # Seed items if specified
            if "items" in sec_data:
                existing_items_count = db.query(models.CmsSectionItem).filter_by(section_id=sec.id).count()
                if existing_items_count == 0:
                    for i_idx, item_data in enumerate(sec_data["items"]):
                        item = models.CmsSectionItem(
                            section_id=sec.id,
                            title=item_data.get("title"),
                            subtitle=item_data.get("subtitle"),
                            body=item_data.get("body"),
                            image_url=item_data.get("image_url"),
                            link_url=item_data.get("link_url"),
                            sort_order=i_idx,
                        )
                        db.add(item)
                        db.commit()
                        db.refresh(item)
                        # Add ENG item translation
                        db.add(models.CmsSectionItemTranslation(
                            item_id=item.id,
                            language="ENG",
                            title=item.title,
                            subtitle=item.subtitle,
                            body=item.body,
                            image_url=item.image_url,
                            link_url=item.link_url,
                        ))
                    db.commit()
                    print(f"  Seeded {len(sec_data['items'])} items for {slug}.{s_key}")

    print("Finished seeding Tours CMS sections successfully!")

if __name__ == "__main__":
    db = SessionLocal()
    try:
        seed_tours_cms(db)
    finally:
        db.close()
