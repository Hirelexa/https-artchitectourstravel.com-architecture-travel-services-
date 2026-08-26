import os
import sys
import dotenv

# Ensure backend root is in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
dotenv.load_dotenv()

from backend.tours_service.app.db_config import SessionLocal
from backend.tours_service.app import models, crud

FAQS = [
    {
        "question": "What is an architecture tour?",
        "answer": "An architecture tour is a guided visit focused on a city's buildings, urban design, and architectural history, led by a professional local architect."
    },
    {
        "question": "Who leads Artchitectours tours?",
        "answer": "Our tours are led by local architects, urban planners, professors, designers, and other architecture professionals who live and work in the city you are visiting."
    },
    {
        "question": "Who can join an architecture tour?",
        "answer": "Our architecture tours are open to anyone with an interest in architecture, design, urbanism, and the built environment. No professional background or previous knowledge is required."
    },
    {
        "question": "Which cities do you offer architecture tours in?",
        "answer": "We run architecture tours in design-forward cities worldwide with new destinations added regularly. Check our list of destinations for more information."
    },
    {
        "question": "Do you offer scheduled tours?",
        "answer": "No. All our tours are private and customized to each client’s interests, schedule, and level of knowledge. We can tailor the itinerary around specific architects, buildings, neighbourhoods, themes, or architectural periods, creating a unique experience for each group."
    },
    {
        "question": "How do I book an architecture tour?",
        "answer": "Browse our tours page to see current itineraries or contact us directly to plan a custom architecture trip for your group."
    },
    {
        "question": "Why choose an architecture tour?",
        "answer": "An architecture tour offers a different way to discover and understand a city through its buildings, spaces, history, and urban development. Rather than simply visiting landmarks, you gain insight into the ideas, people, and stories behind the places you see."
    }
]

def import_faqs():
    db = SessionLocal()
    try:
        page = crud.get_or_create_cms_page(db, "home")
        section = crud.get_or_create_cms_section(db, page, "faq")
        
        # Upsert section translation
        crud.upsert_cms_section(
            db,
            page=page,
            section_key="faq",
            data={"title": "Frequently Asked Questions"},
            lang="ENG"
        )
        
        # Clear old items under section to replace with the 7 new FAQs
        existing_items = db.query(models.CmsSectionItem).filter(models.CmsSectionItem.section_id == section.id).all()
        for item in existing_items:
            db.delete(item)
        db.commit()
        
        # Insert 7 new FAQ items
        for idx, faq in enumerate(FAQS):
            crud.create_cms_section_item(
                db,
                section=section,
                data={
                    "title": faq["question"],
                    "body": faq["answer"],
                    "sort_order": idx
                },
                lang="ENG"
            )
            
        db.commit()
        print(f"Successfully imported {len(FAQS)} FAQs into home page 'faq' CMS section.")
    except Exception as e:
        db.rollback()
        print(f"Error importing FAQs: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    import_faqs()
