import sys
import os

# Add the app module to the python path
sys.path.append(os.path.join(os.path.dirname(__file__), 'backend'))

from .app.db_config import SessionLocal, Base, engine
from .app.models import PipelineStage, Contact

def seed_db():
    db = SessionLocal()
    
    # Check if stages already exist
    if db.query(PipelineStage).count() == 0:
        stages = [
            PipelineStage(name="New", color_code="#E0F2FE", order_index=0),
            PipelineStage(name="Itinerary Shared", color_code="#FFEDD5", order_index=1),
            PipelineStage(name="Booked", color_code="#DCFCE7", order_index=2),
            PipelineStage(name="Lost", color_code="#FEE2E2", order_index=3),
        ]
        db.add_all(stages)
    
    # Check if contacts exist
    if db.query(Contact).count() == 0:
        contacts = [
            Contact(first_name="LUIS", last_name="SEGUNDO", email="lsegund01@gmail.com"),
            Contact(first_name="JOSE LUIS", last_name="SANCHEZ", email="arkisanchez1@gmail.com"),
            Contact(first_name="Test", last_name="User", email="test@example.com"),
        ]
        db.add_all(contacts)
        
    db.commit()
    db.close()
    print("Database seeded successfully!")

if __name__ == "__main__":
    Base.metadata.create_all(bind=engine)
    seed_db()
