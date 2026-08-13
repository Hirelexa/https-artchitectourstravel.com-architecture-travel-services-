import os
import sys

backend_dir = r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\ATAT_backend\backend"
sys.path.append(backend_dir)

from we_travel_service.app.db_config import SessionLocal
from we_travel_service.app import models

def clean():
    db = SessionLocal()
    try:
        deleted = db.query(models.ItineraryDoc).delete()
        db.commit()
        print(f"Successfully deleted {deleted} existing itineraries.")
    except Exception as e:
        db.rollback()
        print("Error cleaning itineraries:", e)
        raise e
    finally:
        db.close()

if __name__ == "__main__":
    clean()
