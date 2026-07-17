from dotenv import load_dotenv
load_dotenv()
from backend.database import engine
from sqlalchemy import text

def add_wetravel_column():
    with engine.connect() as conn:
        conn.execute(text("ALTER TABLE trip.trips ADD COLUMN wetravel_uuid VARCHAR;"))
        conn.commit()
        print("Successfully added wetravel_uuid column.")

if __name__ == "__main__":
    add_wetravel_column()
