import os
import sys
import json
from datetime import datetime

backend_dir = r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\ATAT_backend\backend"
sys.path.append(backend_dir)

from we_travel_service.app.db_config import SessionLocal
from we_travel_service.app import models

def seed_single_block():
    db = SessionLocal()
    try:
        # First, delete all existing library blocks
        print("Deleting all existing library blocks...")
        db.query(models.LibraryBlock).delete()
        
        # Define the new block data exactly as shown in the user's screenshots
        block_data = {
            "name": "Booking Your Trip",
            "block_type": "information",
            "content": {
                "title": "Booking Your Trip",
                "subtitle": "Costs & Inclusions",
                "headline": "You are one click away from the vacation of a lifetime!",
                "image": "https://images.unsplash.com/photo-1436491865332-7a61a109cc05",
                "items": [
                    {
                        "id": "item-payment",
                        "type": "information",
                        "title": "Trip Payment - $7,995 per person",
                        "icon": "pricing",
                        "description": "Secure your booking with a 30% deposit. The balance payment is due 120 days prior to your trip departure.",
                        "images": [],
                        "highlightText": "This quote is based on today's hotel rates and pricing could change at any moment. No reservations have been made at this point. In order to secure your trip, please proceed wtih a refundable deposit.",
                        "linkTitle": "Deposit payment link",
                        "linkUrl": "https://example.com/deposit"
                    },
                    {
                        "id": "item-inclusions",
                        "type": "information",
                        "title": "Inclusions",
                        "icon": "activity",
                        "description": "- Accommodation on a Bed and Breakfast Basis\n- Meals and Activities as outlined in the itinerary\n- Airport Transfers\n- Local Transfers\n- Domestic Flights",
                        "images": []
                    },
                    {
                        "id": "item-exclusions",
                        "type": "information",
                        "title": "Exclusions",
                        "icon": "info",
                        "description": "- International Flights\n- Guide Gratuities\n- Meals or Alcohol that is not mentioned in the itinerary\n- Travel Insurance\n- Hotel Incedentials",
                        "images": []
                    }
                ]
            }
        }
        
        content_json = json.dumps(block_data["content"], ensure_ascii=False)
        
        print(f"Creating block: {block_data['name']}")
        block = models.LibraryBlock(
            name=block_data["name"],
            block_type=block_data["block_type"],
            content=content_json,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(block)
        db.commit()
        print("Successfully seeded the 'Booking Your Trip' block!")
    except Exception as e:
        db.rollback()
        print("Error seeding block:", e)
        raise e
    finally:
        db.close()

if __name__ == "__main__":
    seed_single_block()
