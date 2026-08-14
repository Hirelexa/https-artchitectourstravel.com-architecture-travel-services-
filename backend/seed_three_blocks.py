import os
import sys
import json
from datetime import datetime

backend_dir = r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\ATAT_backend\backend"
sys.path.append(backend_dir)

from we_travel_service.app.db_config import SessionLocal
from we_travel_service.app import models

def seed_blocks():
    db = SessionLocal()
    try:
        blocks_data = [
            {
                "name": "Standard Booking and Deposit Policy",
                "block_type": "pricing",
                "content": {
                    "title": "BOOKING YOUR TRIP",
                    "subtitle": "Costs & Inclusions",
                    "headline": "You are one click away from the vacation of a lifetime!",
                    "image": "/heroes/hero-booking.jpg",
                    "items": [
                        {
                            "title": "Trip Payment - $7,995 per person",
                            "icon": "pricing",
                            "description": "Secure your booking with a 30% deposit. The balance payment is due 120 days prior to your trip departure.",
                            "highlightText": "This quote is based on today's hotel rates and pricing could change at any moment. No reservations have been made at this point. In order to secure your trip, please proceed wtih a refundable deposit.",
                            "linkTitle": "Deposit payment link",
                            "linkUrl": "/deposit-link"
                        },
                        {
                            "title": "Inclusions",
                            "icon": "activity",
                            "description": "• Accommodation on a Bed and Breakfast Basis\n• Meals and Activities as outlined in the itinerary\n• Airport Transfers\n• Local Transfers\n• Domestic Flights"
                        },
                        {
                            "title": "Exclusions",
                            "icon": "info",
                            "description": "• International Flights\n• Guide Gratuities\n• Meals or Alcohol that is not mentioned in the itinerary\n• Travel Insurance\n• Hotel Incidentals"
                        }
                    ]
                }
            },
            {
                "name": "High Line & Hudson Yards Architecture Walking Tour",
                "block_type": "location",
                "content": {
                    "title": "HIGH LINE WALKING TOUR",
                    "subtitle": "Location Overview",
                    "headline": "Explore the architectural masterpiece of the High Line and Hudson Yards.",
                    "image": "/rotterdam-cube-houses.jpg",
                    "items": [
                        {
                            "title": "Tour Details",
                            "icon": "location",
                            "description": "• Meeting point: Gansevoort Street entrance\n• Duration: 2.5 hours\n• Local architect guide included"
                        }
                    ]
                }
            },
            {
                "name": "The Standard High Line, New York",
                "block_type": "accommodation",
                "content": {
                    "title": "THE STANDARD HIGH LINE",
                    "subtitle": "Accommodation",
                    "headline": "Enjoy standard luxury at one of New York's most iconic hotels.",
                    "image": "/csr/sustainable-travel-5.jpg",
                    "items": [
                        {
                            "title": "Room Amenities",
                            "icon": "hotel",
                            "description": "• Floor-to-ceiling windows with Hudson River views\n• Free high-speed Wi-Fi\n• 24-hour room service\n• Rain showers"
                        }
                    ]
                }
            }
        ]

        for block_info in blocks_data:
            name = block_info["name"]
            block = db.query(models.LibraryBlock).filter(models.LibraryBlock.name == name).first()
            content_json = json.dumps(block_info["content"], ensure_ascii=False)
            
            if block:
                print(f"Updating existing block: {name}")
                block.block_type = block_info["block_type"]
                block.content = content_json
                block.updated_at = datetime.utcnow()
            else:
                print(f"Creating new block: {name}")
                block = models.LibraryBlock(
                    name=name,
                    block_type=block_info["block_type"],
                    content=content_json,
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow()
                )
                db.add(block)
        
        db.commit()
        print("Successfully seeded all three blocks!")
    except Exception as e:
        db.rollback()
        print("Error seeding blocks:", e)
        raise e
    finally:
        db.close()

if __name__ == "__main__":
    seed_blocks()
